"""EagleEye · Live map of every user in the tenant.

Aggregates the most-recent known geolocation of every actor category —
office/manager/HR staff, field staff, gov users, customers, and service
partners (+ any in-flight ambulances they operate) — into a single feed
the superadmin dashboard can render on a Leaflet map.

Design notes
------------
* Read-only; no PII beyond name/phone/role. Callers must be superadmin
  or admin.
* Every collection has a different "last location" shape so we normalise
  everything into a single people row: ``{id, name, role, group, lat,
  lng, updated_at, meta}``. `group` is the top-level filter chip on the
  UI (`office`, `field`, `gov`, `customer`, `partner`, `ambulance`).
* Endpoint is intentionally light-weight: no polylines, no historical
  aggregation. The frontend polls this every 15-30s and separately hits
  the per-actor track endpoint when the operator clicks a marker.
"""
from datetime import datetime, timezone, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from core import db, get_current_user, require_roles, ROLE_SUPERADMIN, ROLE_ADMIN


router = APIRouter(tags=["eagleeye"])


# ── helpers ─────────────────────────────────────────────────────────
def _has_gps(lat, lng) -> bool:
    try:
        return (lat is not None and lng is not None
                and -90 <= float(lat) <= 90
                and -180 <= float(lng) <= 180)
    except (TypeError, ValueError):
        return False


def _iso_or_none(v):
    if not v:
        return None
    if isinstance(v, str):
        return v
    if isinstance(v, datetime):
        return v.isoformat()
    return None


# ── main endpoint ───────────────────────────────────────────────────
@router.get("/admin/eagleeye/live")
async def eagleeye_live(
    since_hours: int = 24,
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN)),
):
    """Return every actor with a known recent location, one flat list."""
    tid = user["tenant_id"]
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=max(1, since_hours))).isoformat()
    people: list[dict] = []

    # ─── 1. Field staff ── from `staff_tracking` (last GPS ping) ─────
    trackings = await db.staff_tracking.find(
        {"tenant_id": tid}, {"_id": 0},
    ).to_list(2000)
    staff_ids = list({t["staff_id"] for t in trackings if t.get("staff_id")})
    staff_docs = {
        s["id"]: s
        for s in await db.field_staff.find(
            {"tenant_id": tid, "id": {"$in": staff_ids}},
            {"_id": 0, "id": 1, "name": 1, "phone": 1, "role": 1, "status": 1, "zone_id": 1},
        ).to_list(2000)
    }
    for t in trackings:
        if not _has_gps(t.get("latitude"), t.get("longitude")):
            continue
        if _iso_or_none(t.get("updated_at")) and t["updated_at"] < cutoff:
            continue
        sd = staff_docs.get(t.get("staff_id")) or {}
        people.append({
            "id":         f"field:{t['staff_id']}",
            "actor_id":   t["staff_id"],
            "name":       sd.get("name") or t.get("staff_id"),
            "role":       sd.get("role") or "field_staff",
            "group":      "field",
            "phone":      sd.get("phone"),
            "lat":        float(t["latitude"]),
            "lng":        float(t["longitude"]),
            "updated_at": _iso_or_none(t.get("updated_at")),
            "meta":       {"activity": t.get("activity"),
                            "duty_status": sd.get("status"),
                            "zone_id": sd.get("zone_id")},
        })

    # ─── 2. Office / manager / gov / HR staff — pulled from the most
    #     recent `staff_duty_sessions` doc whose latest event carries GPS.
    duty_query = {"tenant_id": tid, "started_at": {"$gte": cutoff}}
    async for s in db.staff_duty_sessions.find(duty_query, {"_id": 0}).sort("started_at", -1):
        events = s.get("events") or []
        gps_evt = next((e for e in reversed(events) if (e.get("gps") or {}).get("latitude")), None)
        if not gps_evt:
            continue
        g = gps_evt["gps"]
        if not _has_gps(g.get("latitude"), g.get("longitude")):
            continue
        u = await db.users.find_one(
            {"id": s.get("user_id")},
            {"_id": 0, "id": 1, "name": 1, "email": 1, "phone": 1, "role": 1},
        ) or {}
        role = u.get("role") or s.get("role") or "office_staff"
        group = "gov" if "gov" in role else "office"
        people.append({
            "id":         f"{group}:{s.get('user_id')}",
            "actor_id":   s.get("user_id"),
            "name":       u.get("name") or u.get("email") or s.get("user_id"),
            "role":       role,
            "group":      group,
            "phone":      u.get("phone"),
            "lat":        float(g["latitude"]),
            "lng":        float(g["longitude"]),
            "updated_at": _iso_or_none(gps_evt.get("ts")) or _iso_or_none(s.get("started_at")),
            "meta":       {"status": s.get("status"), "session_id": s.get("id")},
        })

    # ─── 3. Customers ── two sources, most recent wins ────────────────
    # 3a) Live foreground pings from the customer app (Iter 153).
    cust_live = await db.gps_pings.find(
        {"tenant_id": tid, "group": "customer", "ts": {"$gte": cutoff}},
        {"_id": 0, "actor_id": 1, "lat": 1, "lng": 1, "ts": 1},
    ).sort("ts", -1).to_list(2000)
    seen_cust: set[str] = set()
    for r in cust_live:
        cid = r.get("actor_id")
        if not cid or cid in seen_cust:
            continue
        seen_cust.add(cid)
        c = await db.customers.find_one(
            {"id": cid}, {"_id": 0, "name": 1, "phone": 1},
        ) or {}
        people.append({
            "id":         f"customer:{cid}",
            "actor_id":   cid,
            "name":       c.get("name") or "Customer",
            "role":       "customer",
            "group":      "customer",
            "phone":      c.get("phone"),
            "lat":        float(r["lat"]),
            "lng":        float(r["lng"]),
            "updated_at": _iso_or_none(r.get("ts")),
            "meta":       {"source": "live-ping"},
        })

    # 3b) Fallback — customers with no live ping today but a recent
    # geolocated booking. Adds those to the map so ops still sees them.
    cust_locs = await db.health_bookings.find(
        {"tenant_id": tid, "details.pickup_lat": {"$exists": True, "$ne": None},
         "created_at": {"$gte": cutoff}},
        {"_id": 0, "customer_id": 1, "details.pickup_lat": 1,
         "details.pickup_lng": 1, "created_at": 1},
    ).sort("created_at", -1).to_list(1000)
    for r in cust_locs:
        cid = r.get("customer_id")
        if not cid or cid in seen_cust:
            continue
        lat = (r.get("details") or {}).get("pickup_lat")
        lng = (r.get("details") or {}).get("pickup_lng")
        if not _has_gps(lat, lng):
            continue
        seen_cust.add(cid)
        c = await db.customers.find_one(
            {"id": cid}, {"_id": 0, "name": 1, "phone": 1},
        ) or {}
        people.append({
            "id":         f"customer:{cid}",
            "actor_id":   cid,
            "name":       c.get("name") or "Customer",
            "role":       "customer",
            "group":      "customer",
            "phone":      c.get("phone"),
            "lat":        float(lat),
            "lng":        float(lng),
            "updated_at": _iso_or_none(r.get("created_at")),
            "meta":       {"source": "booking-pickup"},
        })

    # ─── 4. Service partners ── static base lat/lng ──────────────────
    async for p in db.service_partners.find(
        {"tenant_id": tid, "lat": {"$exists": True, "$ne": None},
         "is_active": {"$ne": False}},
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "kinds": 1,
          "lat": 1, "lng": 1, "updated_at": 1, "address": 1},
    ):
        if not _has_gps(p.get("lat"), p.get("lng")):
            continue
        people.append({
            "id":         f"partner:{p['id']}",
            "actor_id":   p["id"],
            "name":       p.get("name") or "Partner",
            "role":       "service_partner",
            "group":      "partner",
            "phone":      p.get("phone"),
            "lat":        float(p["lat"]),
            "lng":        float(p["lng"]),
            "updated_at": _iso_or_none(p.get("updated_at")),
            "meta":       {"kinds": p.get("kinds") or [],
                            "address": p.get("address")},
        })

    # ─── 5. In-flight ambulances — vehicle_location on active bookings
    async for b in db.health_bookings.find(
        {"tenant_id": tid, "type": "ambulance",
         "status": {"$in": ["confirmed", "dispatched", "arriving", "in_progress"]},
         "vehicle_location.lat": {"$exists": True}},
        {"_id": 0, "id": 1, "no": 1, "partner_name": 1,
          "vehicle_location": 1, "status": 1, "customer_id": 1},
    ):
        v = b.get("vehicle_location") or {}
        if not _has_gps(v.get("lat"), v.get("lng")):
            continue
        people.append({
            "id":         f"ambulance:{b['id']}",
            "actor_id":   b["id"],
            "name":       f"{b.get('partner_name') or 'Ambulance'} · {b.get('no')}",
            "role":       "ambulance",
            "group":      "ambulance",
            "phone":      None,
            "lat":        float(v["lat"]),
            "lng":        float(v["lng"]),
            "updated_at": _iso_or_none(v.get("ts")),
            "meta":       {"booking_status": b.get("status"),
                            "heading": v.get("heading")},
        })

    # ── Group totals for filter chips on the frontend ────────────────
    counts: dict[str, int] = {}
    for p in people:
        counts[p["group"]] = counts.get(p["group"], 0) + 1

    return {"generated_at": datetime.now(timezone.utc).isoformat(),
            "counts": counts, "people": people}


# ── Per-actor short track — polyline of last N points ────────────────
@router.get("/admin/eagleeye/replay")
async def eagleeye_replay(
    since_hours: int = 24,
    step_minutes: int = 5,
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN)),
):
    """Time-lapse feed for the EagleEye slider.

    Returns every `gps_pings` row from the last `since_hours` bucketed
    into `step_minutes` frames. The frontend scrubs through frames to
    replay the day's activity. Frame `t` contains only the LAST known
    position of each actor at-or-before that moment — so scrubbing
    doesn't strobe when the actor stops moving.
    """
    now = datetime.now(timezone.utc)
    hrs = max(1, min(since_hours, 24 * 7))          # cap at TTL window
    step = max(1, min(step_minutes, 60))
    tid = user["tenant_id"]
    start = now - timedelta(hours=hrs)

    pings = await db.gps_pings.find(
        {"tenant_id": tid, "ts": {"$gte": start.isoformat()}},
        {"_id": 0, "actor_id": 1, "group": 1, "lat": 1, "lng": 1, "ts": 1},
    ).sort("ts", 1).to_list(length=50_000)

    # Batch-fetch display metadata per group so frames stay lightweight.
    metas: dict[str, dict] = {}
    for group_key, coll, id_field, extra in (
        ("field",    "field_staff",     "id", {"name": 1, "role": 1}),
        ("customer", "customers",       "id", {"name": 1, "phone": 1}),
        ("office",   "users",           "id", {"name": 1, "email": 1, "role": 1}),
        ("gov",      "users",           "id", {"name": 1, "email": 1, "role": 1}),
    ):
        ids = list({p["actor_id"] for p in pings if p["group"] == group_key})
        if not ids:
            continue
        async for d in db[coll].find(
            {id_field: {"$in": ids}}, {"_id": 0, id_field: 1, **extra},
        ):
            metas[f"{group_key}:{d[id_field]}"] = d

    # Bucket into frames.
    total_frames = (hrs * 60 // step) + 1
    frames: list[dict] = [{"t": (start + timedelta(minutes=i * step)).isoformat(),
                             "people": {}} for i in range(total_frames)]
    for p in pings:
        try:
            ts = datetime.fromisoformat(p["ts"].replace("Z", "+00:00"))
        except Exception:  # noqa: BLE001
            continue
        idx = int((ts - start).total_seconds() // (step * 60))
        if 0 <= idx < total_frames:
            key = f"{p['group']}:{p['actor_id']}"
            m = metas.get(key) or {}
            frames[idx]["people"][key] = {
                "id":    key,
                "name":  m.get("name") or "—",
                "group": p["group"],
                "lat":   float(p["lat"]),
                "lng":   float(p["lng"]),
                "ts":    p["ts"],
            }

    # Forward-fill: if an actor didn't ping in this frame, carry the
    # previous frame's position forward so the marker "holds".
    carry: dict[str, dict] = {}
    for f in frames:
        # advance carry with new positions
        for k, v in f["people"].items():
            carry[k] = v
        # emit as list — carry over
        f["people"] = list(carry.values())

    return {
        "generated_at": now.isoformat(),
        "start": start.isoformat(),
        "end":   now.isoformat(),
        "step_minutes": step,
        "frames": frames,
    }


@router.get("/admin/eagleeye/track/{actor_key}")
async def eagleeye_track(
    actor_key: str,
    since_hours: int = 24,
    limit: int = 500,
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN)),
):
    """Return recent GPS points for a single actor so the map can draw a
    breadcrumb polyline. `actor_key` is the composite id we ship in the
    /live payload — e.g. `field:<id>`, `customer:<id>`, `ambulance:<id>`.
    Iter 153: reads primarily from the unified `gps_pings` feed and
    falls back to legacy per-collection stores for ambulance track."""
    tid = user["tenant_id"]
    if ":" not in actor_key:
        raise HTTPException(400, "actor_key must be `group:id`")
    group, aid = actor_key.split(":", 1)

    # ── Preferred path: unified gps_pings (field/office/gov/customer)
    if group in {"field", "office", "gov", "customer"}:
        from gps_pings_service import actor_track
        points = await actor_track(actor_id=aid, tenant_id=tid,
                                       since_hours=since_hours, limit=limit)
        # Legacy fallback for office/gov if no pings yet — read
        # `staff_duty_sessions.events[].gps`.
        if not points and group in {"office", "gov"}:
            s = await db.staff_duty_sessions.find_one(
                {"tenant_id": tid, "user_id": aid},
                {"_id": 0, "events": 1},
                sort=[("started_at", -1)],
            ) or {}
            for e in (s.get("events") or []):
                g = e.get("gps") or {}
                if _has_gps(g.get("latitude"), g.get("longitude")):
                    points.append({"lat": g["latitude"], "lng": g["longitude"],
                                     "ts": _iso_or_none(e.get("ts")),
                                     "type": e.get("type")})
        # Legacy fallback for field — the single most-recent tracking row.
        if not points and group == "field":
            row = await db.staff_tracking.find_one(
                {"tenant_id": tid, "staff_id": aid}, {"_id": 0},
            )
            if row and _has_gps(row.get("latitude"), row.get("longitude")):
                points = [{"lat": row["latitude"], "lng": row["longitude"],
                            "ts": _iso_or_none(row.get("updated_at"))}]
        return {"actor": actor_key, "points": points}

    if group == "ambulance":
        b = await db.health_bookings.find_one(
            {"tenant_id": tid, "id": aid},
            {"_id": 0, "vehicle_track": 1},
        ) or {}
        points = []
        for t in (b.get("vehicle_track") or []):
            if _has_gps(t.get("lat"), t.get("lng")):
                points.append({"lat": t["lat"], "lng": t["lng"],
                                 "ts": _iso_or_none(t.get("ts"))})
        return {"actor": actor_key, "points": points[-max(1, min(limit, 200)):]}

    # partners / everything else — single point today
    return {"actor": actor_key, "points": []}
