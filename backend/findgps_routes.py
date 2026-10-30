"""Universal Live GPS Tracker (/findgps) — superadmin-only.

Aggregates the latest known location for every actor currently logged
into the ecosystem:

  * `users`         (superadmin / admin / manager / coordinator / office / HR)
  * `field_staff`   (clocked-in field workers)
  * `training_partner_users` (partner admins/managers/learners)
  * `customers`     — surfaced ONLY while they have an active service
                      request / booking.

The map and side list are powered by one endpoint — `/findgps/overview` —
so the client doesn't have to stitch three streams together. Deep history
(`/findgps/entity/{kind}/{id}/history?date=`) reuses the same
`_segment_trail` helper already used by the staff Live Ops dashboard.

Universal ping endpoints:
  * `/findgps/ping/user`     — any logged-in `users` row (JWT)
  * `/findgps/ping/partner`  — any partner_user (partner JWT)
  Customers keep posting to `/me/location/ping`; field staff keep
  posting to `/staff-app/ping`. Every write funnels through
  `gps_pings_service.record_ping` so the 30-day retention + de-dup
  guards apply uniformly.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

import csv, io
from core import SafeCsvWriter

from core import (
    db, get_current_user, now_iso, require_roles,
    ROLE_SUPERADMIN,
)
from gps_pings_service import record_ping

router = APIRouter(prefix="/findgps", tags=["findgps"])

# Superadmin-only dashboard surface. The ping endpoints below use their
# own per-audience auth guards.
GPS_DEP = require_roles(ROLE_SUPERADMIN)

# A session is "online" if its last ping landed within this many seconds.
ONLINE_WINDOW_S = 120  # 2 minutes

# Active-booking statuses (SR + health bookings). A customer only lands
# on the FindGPS map while at least one of their rows sits in these.
ACTIVE_SR_STATUSES = ("NEW", "QUOTED", "APPROVED", "SCHEDULED", "IN_PROGRESS")
ACTIVE_BOOKING_STATUSES = ("pending", "confirmed", "in_progress", "scheduled")


class _PingIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: Optional[float] = None


def _reject_null_island(lat: float, lng: float) -> None:
    if abs(lat) < 0.0005 and abs(lng) < 0.0005:
        raise HTTPException(422, "GPS fix not ready")


# ---------------------------------------------------------------------
# Ping endpoints
# ---------------------------------------------------------------------
@router.post("/ping/user")
async def ping_user(body: _PingIn, user: dict = Depends(get_current_user)):
    """Any logged-in office/admin/manager/HR/coordinator session pings
    here every 30s. We funnel through `record_ping` so the gps_pings
    collection + TTL do the heavy lifting."""
    _reject_null_island(body.lat, body.lng)
    if body.accuracy_m is not None and body.accuracy_m > 200:
        # Looser cap than customer (50m) because desk sessions often sit
        # behind VPNs / corporate IPs with weaker fixes.
        raise HTTPException(422, f"GPS accuracy {body.accuracy_m}m exceeds 200m cap")
    await record_ping(
        tenant_id=user["tenant_id"], actor_id=user["id"], group="user",
        lat=body.lat, lng=body.lng, source="findgps_user",
    )
    # Also cache the latest point on the user row so the overview can
    # answer in a single query without aggregating pings per-user.
    await db.users.update_one(
        {"id": user["id"]},
        {"$set": {"last_location": {
            "lat": float(body.lat), "lng": float(body.lng),
            "accuracy_m": body.accuracy_m, "ts": now_iso(),
        }}},
    )
    return {"ok": True, "ts": now_iso()}


@router.post("/ping/partner")
async def ping_partner(body: _PingIn, authorization: str = Header(default="")):
    """Partner JWT ping. We lazily import `get_current_partner_user` to
    avoid a hard import cycle at module load (partner_routes imports
    things from core before findgps does)."""
    _reject_null_island(body.lat, body.lng)
    if body.accuracy_m is not None and body.accuracy_m > 200:
        raise HTTPException(422, f"GPS accuracy {body.accuracy_m}m exceeds 200m cap")
    from partner_routes import get_current_partner_user
    pu = await get_current_partner_user(authorization)
    await record_ping(
        tenant_id=pu["tenant_id"], actor_id=pu["id"], group="partner",
        lat=body.lat, lng=body.lng, source="findgps_partner",
    )
    await db.training_partner_users.update_one(
        {"id": pu["id"]},
        {"$set": {"last_location": {
            "lat": float(body.lat), "lng": float(body.lng),
            "accuracy_m": body.accuracy_m, "ts": now_iso(),
        }}},
    )
    return {"ok": True, "ts": now_iso()}


# ---------------------------------------------------------------------
# Overview — superadmin dashboard
# ---------------------------------------------------------------------
def _ts_online(ts: Optional[str]) -> bool:
    if not ts:
        return False
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:  # noqa: BLE001
        return False
    return (datetime.now(timezone.utc) - dt).total_seconds() <= ONLINE_WINDOW_S


def _pick_latlng(doc: dict) -> tuple[Optional[float], Optional[float], Optional[str]]:
    """Return (lat, lng, ts) from a doc's `last_location` sub-doc."""
    ll = doc.get("last_location") or {}
    lat = ll.get("lat")
    lng = ll.get("lng")
    ts = ll.get("ts")
    if lat is None or lng is None:
        return None, None, None
    try:
        lat = float(lat); lng = float(lng)
    except (TypeError, ValueError):
        return None, None, None
    if abs(lat) < 0.0005 and abs(lng) < 0.0005:
        return None, None, None
    return lat, lng, ts


async def _customer_active_set(tid: str) -> set[str]:
    """Return the set of customer IDs that have at least one active
    service request / health booking right now. Used to decide which
    customer markers land on the map (customers appear only while in
    an active flow)."""
    ids: set[str] = set()
    async for sr in db.service_requests.find(
        {"tenant_id": tid, "status": {"$in": list(ACTIVE_SR_STATUSES)}},
        {"_id": 0, "customer_id": 1},
    ):
        cid = sr.get("customer_id")
        if cid:
            ids.add(cid)
    # Health / airq bookings (both reuse the health_bookings collection)
    try:
        async for b in db.health_bookings.find(
            {"tenant_id": tid, "status": {"$in": list(ACTIVE_BOOKING_STATUSES)}},
            {"_id": 0, "customer_id": 1},
        ):
            cid = b.get("customer_id")
            if cid:
                ids.add(cid)
    except Exception:  # noqa: BLE001
        pass
    return ids


@router.get("/overview")
async def overview(
    role: Optional[str] = None,         # "staff" | "user" | "partner" | "customer" | "all"
    online: Optional[str] = None,       # "online" | "offline" | "all"
    q: Optional[str] = None,            # free-text match on name/phone/id/SR
    user: dict = Depends(GPS_DEP),
):
    """Universal live map data for superadmin.

    Returns `{entities, counts}`. Each entity is:
      {kind, id, name, role, phone, lat, lng, last_ts, online, activity}
    """
    tid = user["tenant_id"]
    role = (role or "all").lower()
    online = (online or "all").lower()
    needle = (q or "").strip().lower()

    entities: list[dict] = []

    # ---- Users (admin / manager / office / HR etc) ---------------
    if role in ("all", "user"):
        async for u in db.users.find(
            {"tenant_id": tid, "status": {"$ne": "deleted"},
             "last_location": {"$exists": True}},
            {"_id": 0, "id": 1, "name": 1, "phone": 1, "role": 1,
             "last_location": 1},
        ):
            lat, lng, ts = _pick_latlng(u)
            if lat is None:
                continue
            entities.append({
                "kind": "user",
                "id": u["id"],
                "name": u.get("name") or "User",
                "role": u.get("role") or "user",
                "phone": u.get("phone"),
                "lat": lat, "lng": lng, "last_ts": ts,
                "online": _ts_online(ts),
                "activity": "desk",
            })

    # ---- Field staff (via staff_tracking) ------------------------
    if role in ("all", "staff"):
        async for s in db.field_staff.find(
            {"tenant_id": tid},
            {"_id": 0, "id": 1, "name": 1, "phone": 1, "role": 1,
             "status": 1},
        ):
            track = await db.staff_tracking.find_one(
                {"tenant_id": tid, "staff_id": s["id"]},
                {"_id": 0, "latitude": 1, "longitude": 1,
                 "updated_at": 1, "activity": 1},
            )
            if not track:
                continue
            try:
                lat = float(track.get("latitude") or 0.0)
                lng = float(track.get("longitude") or 0.0)
            except (TypeError, ValueError):
                continue
            if abs(lat) < 0.0005 and abs(lng) < 0.0005:
                continue
            ts = track.get("updated_at")
            entities.append({
                "kind": "staff",
                "id": s["id"],
                "name": s.get("name") or "Field staff",
                "role": s.get("role") or "field_staff",
                "phone": s.get("phone"),
                "lat": lat, "lng": lng, "last_ts": ts,
                "online": _ts_online(ts) and (
                    (s.get("status") or "").lower() == "on_duty"),
                "activity": track.get("activity") or "idle",
            })

    # ---- Partner users --------------------------------------------
    if role in ("all", "partner"):
        async for p in db.training_partner_users.find(
            {"tenant_id": tid, "status": "active",
             "last_location": {"$exists": True}},
            {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1,
             "partner_id": 1, "last_location": 1},
        ):
            lat, lng, ts = _pick_latlng(p)
            if lat is None:
                continue
            entities.append({
                "kind": "partner",
                "id": p["id"],
                "name": p.get("name") or p.get("email") or "Partner",
                "role": p.get("role") or "partner_user",
                "phone": p.get("email"),
                "partner_id": p.get("partner_id"),
                "lat": lat, "lng": lng, "last_ts": ts,
                "online": _ts_online(ts),
                "activity": "partner",
            })

    # ---- Customers with an active flow ----------------------------
    if role in ("all", "customer"):
        active_ids = await _customer_active_set(tid)
        if active_ids:
            async for c in db.customers.find(
                {"tenant_id": tid, "id": {"$in": list(active_ids)}},
                {"_id": 0, "id": 1, "name": 1, "phone": 1,
                 "customer_code": 1, "last_location": 1},
            ):
                lat, lng, ts = _pick_latlng(c)
                if lat is None:
                    continue
                entities.append({
                    "kind": "customer",
                    "id": c["id"],
                    "name": c.get("name") or "Customer",
                    "role": "customer",
                    "phone": c.get("phone"),
                    "customer_code": c.get("customer_code"),
                    "lat": lat, "lng": lng, "last_ts": ts,
                    "online": _ts_online(ts),
                    "activity": "active_booking",
                })

    # ---- online / offline filter ---------------------------------
    if online == "online":
        entities = [e for e in entities if e["online"]]
    elif online == "offline":
        entities = [e for e in entities if not e["online"]]

    # ---- free-text search ----------------------------------------
    if needle:
        def _match(e: dict) -> bool:
            parts = [
                str(e.get("name") or ""),
                str(e.get("phone") or ""),
                str(e.get("id") or ""),
                str(e.get("customer_code") or ""),
                str(e.get("role") or ""),
            ]
            return any(needle in p.lower() for p in parts)
        entities = [e for e in entities if _match(e)]

    # ---- counts ---------------------------------------------------
    counts = {
        "total": len(entities),
        "online": sum(1 for e in entities if e["online"]),
        "offline": sum(1 for e in entities if not e["online"]),
        "staff": sum(1 for e in entities if e["kind"] == "staff"),
        "user": sum(1 for e in entities if e["kind"] == "user"),
        "partner": sum(1 for e in entities if e["kind"] == "partner"),
        "customer": sum(1 for e in entities if e["kind"] == "customer"),
    }

    return {
        "online_window_s": ONLINE_WINDOW_S,
        "generated_at": now_iso(),
        "counts": counts,
        "entities": entities,
    }


# ---------------------------------------------------------------------
# Per-entity history (reuses _segment_trail from live_routes)
# ---------------------------------------------------------------------
@router.get("/entity/{kind}/{eid}/history")
async def entity_history(kind: str, eid: str, date: str,
                           user: dict = Depends(GPS_DEP)):
    """Return the segmented GPS trail for a single actor on a given day.

    `kind` ∈ {"user", "staff", "partner", "customer"} — matches the
    `group` field on gps_pings. We delegate the heavy maths to
    `live_routes._segment_trail` so logic stays canonical."""
    kind = (kind or "").lower()
    group_map = {
        "user": "user",
        "staff": "field",
        "partner": "partner",
        "customer": "customer",
    }
    if kind not in group_map:
        raise HTTPException(400, "kind must be user|staff|partner|customer")
    try:
        anchor = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        raise HTTPException(400, "date must be YYYY-MM-DD")
    day_start = anchor.isoformat()
    day_end = (anchor + timedelta(days=1)).isoformat()

    rows = await db.gps_pings.find(
        {"tenant_id": user["tenant_id"],
         "group": group_map[kind], "actor_id": eid,
         "ts": {"$gte": day_start, "$lt": day_end}},
        {"_id": 0, "lat": 1, "lng": 1, "ts": 1, "source": 1},
    ).sort("ts", 1).to_list(50000)
    rows = [r for r in rows
            if not (abs(r.get("lat") or 0) < 0.0005
                    and abs(r.get("lng") or 0) < 0.0005)]

    from live_routes import _segment_trail
    stats = _segment_trail(rows)
    return {
        "kind": kind, "entity_id": eid, "date": date,
        "retention_days": 30,
        **stats,
    }


# ---------------------------------------------------------------------
# CSV export
# ---------------------------------------------------------------------
@router.get("/export.csv")
async def export_csv(
    role: Optional[str] = None,
    online: Optional[str] = None,
    q: Optional[str] = None,
    user: dict = Depends(GPS_DEP),
):
    """Export the current filtered FindGPS view as CSV."""
    data = await overview(role=role, online=online, q=q, user=user)
    buf = io.StringIO()
    w = SafeCsvWriter(buf)
    w.writerow(["kind", "id", "name", "role", "phone", "activity",
                "lat", "lng", "last_ts", "online"])
    for e in data["entities"]:
        w.writerow([
            e.get("kind"), e.get("id"), e.get("name"),
            e.get("role"), e.get("phone") or "",
            e.get("activity") or "",
            e.get("lat"), e.get("lng"), e.get("last_ts") or "",
            "yes" if e.get("online") else "no",
        ])
    buf.seek(0)
    fname = f"findgps-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M')}.csv"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
