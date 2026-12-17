"""Iter 161 — Operations · SR Inbox (customer-created service requests).

A new "SR requests from customers" panel that sits *above* the weekly
schedules strip in `/operations/service-requests`. Only ingests SRs
whose `source == "customer_app"` (self-service intake from the /me
app). Everything else is a staff-created SR and lives in the existing
weekly grid untouched.

For every customer-created SR, this endpoint enriches the row with:
  • Customer GPS (from `customers.location.{lat,lng}` — the field we
    already store during onboarding, plus the latest live ping from
    `gps_pings` if any).
  • Nearby active field agents — top 5 within 10 km, ordered by ROAD
    distance (OSRM), not haversine, so ops sees the truthful travel
    picture. Each agent carries `road_km`, `eta_min`, and the routing
    `source` ("osrm" | "fallback").
  • Weather at the customer location (Open-Meteo free API, no key).
    Cached in-memory per tenant × (lat,lng rounded 2dp) for 10 min
    because weather doesn't change every second.

The `is_urgent` flag drives the frontend blink animation.
"""

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException

from core import (db, get_current_user, require_roles, ROLE_SUPERADMIN,
                    ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR, ROLE_OFFICE,
                    ROLE_OFFICE_NEW)
from routing_service import road_route, haversine_km
from payment_summary import attach_sr_payments

log = logging.getLogger("rescigo.sr_inbox")
router = APIRouter(tags=["sr-inbox"])

STAFF_ROLES = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
                ROLE_COORDINATOR, ROLE_OFFICE, ROLE_OFFICE_NEW)

URGENT_PRIORITIES = {"URGENT", "EMERGENCY"}
NEARBY_RADIUS_KM = 10.0
NEARBY_TOP_N = 5

# ─────────────────── weather cache (10-min TTL) ──────────────────
_WEATHER_CACHE: dict = {}  # key: (lat, lng, hour_bucket) → {"data": dict, "expires_at": ts}
_WEATHER_TTL = 600  # 10 minutes
_WEATHER_SEM = asyncio.Semaphore(3)
_WEATHER_COOLDOWN_UNTIL = 0.0

# Open-Meteo WMO code → short label. Covers the codes we render in
# ops; anything outside falls back to the numeric code.
_WMO = {
    0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Rime fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle",
    56: "Freezing drizzle", 57: "Freezing drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain",
    66: "Freezing rain", 67: "Freezing rain",
    71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
    80: "Rain showers", 81: "Heavy showers", 82: "Violent showers",
    85: "Snow showers", 86: "Heavy snow showers",
    95: "Thunderstorm", 96: "Thunder + hail", 99: "Severe thunder",
}


async def _fetch_weather(lat: float, lng: float) -> Optional[dict]:
    """Open-Meteo current-weather. Free, no key. Never raises — returns
    None on failure so the SR row still renders."""
    global _WEATHER_COOLDOWN_UNTIL
    key = (round(lat, 1), round(lng, 1))
    now = time.time()
    cached = _WEATHER_CACHE.get(key)
    if cached and cached["expires_at"] > now:
        return cached["data"]
    if now < _WEATHER_COOLDOWN_UNTIL:
        return (cached or {}).get("data")
    url = ("https://api.open-meteo.com/v1/forecast"
            f"?latitude={key[0]}&longitude={key[1]}"
            "&current_weather=true"
            "&timezone=auto")
    try:
        async with _WEATHER_SEM:
            async with httpx.AsyncClient(timeout=3.0) as client:
                r = await client.get(url)
        if r.status_code == 429:
            _WEATHER_COOLDOWN_UNTIL = now + 900
            log.warning("open-meteo 429 — pausing weather fetches for 15 min")
            return (cached or {}).get("data")
        r.raise_for_status()
        cur = r.json().get("current_weather") or {}
        if not cur:
            return None
        data = {
            "temp_c": cur.get("temperature"),
            "wind_kph": cur.get("windspeed"),
            "wind_dir_deg": cur.get("winddirection"),
            "condition_code": cur.get("weathercode"),
            "condition": _WMO.get(int(cur.get("weathercode") or -1), None)
                            or f"WMO {cur.get('weathercode')}",
            "is_day": bool(cur.get("is_day", 1)),
            "fetched_at": datetime.now(timezone.utc).isoformat(),
        }
        _WEATHER_CACHE[key] = {"data": data, "expires_at": now + _WEATHER_TTL}
        return data
    except Exception as e:  # noqa: BLE001
        log.warning("weather fetch failed for %s: %s", key, e)
        _WEATHER_CACHE[key] = {"data": (cached or {}).get("data"), "expires_at": now + _WEATHER_TTL}
        return (cached or {}).get("data")


def _extract_customer_location(cust: dict) -> Optional[dict]:
    """Iter 162 — pick the freshest customer GPS we can find. Priority:
      1. `customers.last_location` (Iter 153 live ping — freshest, most
         accurate).
      2. `customers.location` in any of the shapes we've ever used
         (`{lat,lng}`, `{latitude,longitude}`, `{coords:[lng,lat]}`).
      3. Flat `customer.lat / lng`.
      4. `customers.home_location` / `pickup_location` (older schemas
         that appear in some production tenants).

    Returning None means "we truly have no GPS" — the UI will then
    show the fallback "customer has no saved GPS" chip. Previously
    only step 2 was implemented, which is why the production panel
    reported no GPS even though live pings were populating."""
    # 1. Freshest live ping
    ll = cust.get("last_location") or {}
    lat = ll.get("lat") or ll.get("latitude")
    lng = ll.get("lng") or ll.get("longitude")
    # 2. Onboarding-form saved location
    if lat is None or lng is None:
        loc = cust.get("location") or {}
        lat = loc.get("lat") or loc.get("latitude")
        lng = loc.get("lng") or loc.get("longitude")
        if lat is None or lng is None:
            coords = loc.get("coords") or loc.get("coordinates")
            if isinstance(coords, (list, tuple)) and len(coords) >= 2:
                # GeoJSON stores [lng, lat]
                try:
                    lng, lat = float(coords[0]), float(coords[1])
                except (TypeError, ValueError):
                    lat = lng = None
    # 3. Flat top-level lat/lng
    if lat is None or lng is None:
        lat = cust.get("lat"); lng = cust.get("lng")
    if lat is None or lng is None:
        lat = cust.get("latitude"); lng = cust.get("longitude")
    # 4. Legacy home_location / pickup_location
    if lat is None or lng is None:
        for k in ("home_location", "pickup_location", "gps"):
            v = cust.get(k) or {}
            if v:
                lat = v.get("lat") or v.get("latitude")
                lng = v.get("lng") or v.get("longitude")
                if lat is not None and lng is not None:
                    break
    try:
        lat = float(lat); lng = float(lng)
    except (TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90) or not (-180 <= lng <= 180):
        return None
    if abs(lat) < 1 and abs(lng) < 1:  # blank (0,0) placeholder
        return None
    return {"lat": lat, "lng": lng}


async def _hydrate_missing_gps(cust_ids: list, tid: str, cust_map: dict) -> None:
    """Iter 162 — for any customer without a saved GPS in the doc,
    look up the newest row in `gps_pings` (group="customer") and
    inject it as `last_location` so `_extract_customer_location` picks
    it up. Batch-friendly — one aggregate per call."""
    need = [cid for cid in cust_ids
             if not _extract_customer_location(cust_map.get(cid) or {})]
    if not need:
        return
    async for row in db.gps_pings.aggregate([
        {"$match": {"tenant_id": tid, "group": "customer",
                     "entity_id": {"$in": need}}},
        {"$sort": {"ts": -1}},
        {"$group": {"_id": "$entity_id", "lat": {"$first": "$lat"},
                     "lng": {"$first": "$lng"}, "ts": {"$first": "$ts"}}},
    ]):
        cid = row["_id"]
        c = cust_map.get(cid) or {}
        c["last_location"] = {"lat": row["lat"], "lng": row["lng"],
                                "ts": row.get("ts"), "source": "gps_pings"}
        cust_map[cid] = c


async def _fetch_active_field_agents(tid: str, since_hours: int = 6) -> list[dict]:
    """Return every field staff with a GPS ping in the last N hours."""
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=since_hours)).isoformat()
    tracks = await db.staff_tracking.find(
        {"tenant_id": tid, "updated_at": {"$gte": cutoff}},
        {"_id": 0, "staff_id": 1, "latitude": 1, "longitude": 1, "updated_at": 1},
    ).to_list(500)
    if not tracks:
        return []
    ids = [t["staff_id"] for t in tracks if t.get("staff_id")]
    staff = {
        s["id"]: s
        for s in await db.field_staff.find(
            {"tenant_id": tid, "id": {"$in": ids}},
            {"_id": 0, "id": 1, "name": 1, "phone": 1, "status": 1, "role": 1},
        ).to_list(500)
    }
    # Iter 185 — enrich each agent with current duty context so the FE
    # can render an accurate 'On task' / 'On break · N min' chip and
    # ops don't dispatch someone who can't respond.
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    on_task_map: dict = {}
    async for t in db.tasks.find(
        {"tenant_id": tid, "assigned_staff_id": {"$in": ids},
          "status": "in_progress"},
        {"_id": 0, "assigned_staff_id": 1, "id": 1, "start_time": 1},
    ):
        on_task_map[t["assigned_staff_id"]] = t
    break_map: dict = {}
    async for att in db.attendance.find(
        {"tenant_id": tid, "staff_id": {"$in": ids}, "date": today},
        {"_id": 0, "staff_id": 1, "break_events": 1, "end_at": 1},
    ):
        # Open break = last break_events entry with start but no end.
        evts = att.get("break_events") or []
        open_evt = next((e for e in reversed(evts) if e.get("start") and not e.get("end")), None)
        break_map[att["staff_id"]] = {"open_break": open_evt, "off_duty": bool(att.get("end_at"))}

    now = datetime.now(timezone.utc)
    agents: list[dict] = []
    for t in tracks:
        try:
            lat = float(t["latitude"]); lng = float(t["longitude"])
        except (TypeError, ValueError, KeyError):
            continue
        sid = t.get("staff_id")
        s = staff.get(sid) or {}
        att_ctx = break_map.get(sid) or {}
        duty = "idle"
        break_mins = None
        if att_ctx.get("open_break"):
            duty = "on_break"
            try:
                bstart = datetime.fromisoformat(
                    att_ctx["open_break"]["start"].replace("Z", "+00:00"))
                break_mins = round((now - bstart).total_seconds() / 60.0)
            except (TypeError, ValueError, KeyError):
                break_mins = None
        elif att_ctx.get("off_duty"):
            duty = "off_duty"
        elif sid in on_task_map:
            duty = "on_task"
        agents.append({
            "id": sid,
            "name": s.get("name") or sid,
            "phone": s.get("phone"),
            "role": s.get("role") or "field_staff",
            "duty_status": duty,
            "employee_status": s.get("status") or "unknown",
            "break_minutes": break_mins,
            "current_task_id": (on_task_map.get(sid) or {}).get("id"),
            "lat": lat,
            "lng": lng,
            "last_seen_at": t.get("updated_at"),
        })
    return agents


async def _nearby_agents_with_road(
    customer_loc: dict, agents: list[dict],
) -> list[dict]:
    """Filter to `NEARBY_RADIUS_KM` via haversine (cheap), take top N,
    then run OSRM in parallel to get road distance + ETA for each."""
    if not agents:
        return []
    cand = []
    for a in agents:
        d = haversine_km(customer_loc["lat"], customer_loc["lng"], a["lat"], a["lng"])
        if d <= NEARBY_RADIUS_KM:
            cand.append((d, a))
    cand.sort(key=lambda p: p[0])
    cand = cand[:NEARBY_TOP_N]
    if not cand:
        return []
    routes = await asyncio.gather(*[
        road_route(a["lat"], a["lng"], customer_loc["lat"], customer_loc["lng"])
        for _, a in cand
    ], return_exceptions=True)
    out: list[dict] = []
    for (radial_km, a), route in zip(cand, routes):
        if isinstance(route, Exception) or not isinstance(route, dict):
            route = {
                "distance_km": round(radial_km * 1.25, 2),
                "duration_min": round((radial_km * 1.25) / 40.0 * 60.0, 1),
                "source": "fallback",
            }
        out.append({
            **a,
            "radial_km": round(radial_km, 2),
            "road_km": route["distance_km"],
            "eta_min": route["duration_min"],
            "eta_traffic_min": route.get("duration_traffic_min"),
            "route_source": route["source"],
        })
    # Final ordering by road distance (more truthful than radial).
    out.sort(key=lambda x: x["road_km"])
    return out


ON_PREMISES_KEYWORDS = ("on-premises", "on_premises", "on premises",
                          "onsite", "on-site")


def _compute_delay(sr: dict) -> dict:
    """Iter 162 — how overdue is this SR? Returns hours + a tier the
    frontend maps to a blink colour:
        yellow  → 2-8 h overdue
        amber   → 8-24 h overdue
        orange  → 24-48 h overdue
        red     → 48 h+ overdue
        none    → not started yet OR still within SLA.
    We measure from `response_due_at` if present, else `preferred_date`
    at 08:00 local (so a NEW SR scheduled for today doesn't scream
    "delayed 8h" at 09:00 — SLA hours apply)."""
    if sr.get("status") in ("COMPLETED", "CANCELLED", "REJECTED"):
        return {"hours": 0.0, "tier": "none"}
    now = datetime.now(timezone.utc)
    due_iso = sr.get("response_due_at") or sr.get("completion_due_at")
    if not due_iso and sr.get("preferred_date"):
        try:
            due_iso = sr["preferred_date"] + "T08:00:00+00:00"
        except Exception:
            due_iso = None
    if not due_iso:
        return {"hours": 0.0, "tier": "none"}
    try:
        due = datetime.fromisoformat(due_iso.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return {"hours": 0.0, "tier": "none"}
    hours = (now - due).total_seconds() / 3600
    if hours < 2:
        return {"hours": round(max(hours, 0), 1), "tier": "none"}
    if hours < 8:
        tier = "yellow"
    elif hours < 24:
        tier = "amber"
    elif hours < 48:
        tier = "orange"
    else:
        tier = "red"
    return {"hours": round(hours, 1), "tier": tier}


def _is_on_premises(sr: dict) -> bool:
    """Iter 162 — flag SRs that are for on-premises / on-site
    packages. Frontend blinks these in pink."""
    hay = " ".join(str(sr.get(k) or "") for k in (
        "service_category", "service_category_type", "package_name",
        "waste_category", "description",
    )).lower()
    return any(k in hay for k in ON_PREMISES_KEYWORDS)


@router.get("/operations/sr-inbox")
async def sr_inbox(
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    view: str = "week",
    lite: bool = False,
    include_completed: bool = True,
    source: str = "customer",
    user: dict = Depends(require_roles(*STAFF_ROLES)),
):
    """Customer-created SRs, grouped by date, enriched with nearby-
    agent + weather intel. Parameters:
      • `from_date`, `to_date` — YYYY-MM-DD (inclusive). If omitted,
        derived from `view`: today / current week (Mon-Sun) / month.
      • `view` ∈ {day, week, month} — used only when dates are omitted."""
    tid = user["tenant_id"]
    today = datetime.now(timezone.utc).date()
    view = (view or "week").lower()
    if not from_date or not to_date:
        if view == "day":
            from_date = to_date = today.isoformat()
        elif view == "month":
            from_date = today.replace(day=1).isoformat()
            # Simplest month-end: 31 days forward then truncate to
            # month; we'll just slide 40 days to cover 28-31 day months.
            end = (today.replace(day=1) + timedelta(days=40)).replace(day=1) - timedelta(days=1)
            to_date = end.isoformat()
        else:  # week
            dow = (today.weekday())  # Mon=0
            week_start = today - timedelta(days=dow)
            from_date = week_start.isoformat()
            to_date = (week_start + timedelta(days=6)).isoformat()
    # Iter 184.1 — only include undated open SRs when the requested
    # range contains today (they otherwise get counted but rendered
    # under a day that's not in the response window, which confuses
    # the chime + counter).
    include_undated = from_date <= today.isoformat() <= to_date
    # ─── 1. Pull customer-created SRs in range ──────────────────────
    q: dict = {
        "tenant_id": tid,
        "deleted_at": {"$in": [None, ""]},
        "status": {"$ne": "DELETED"},
        # We want either scheduled_date or preferred_date to fall
        # inside the range. Simplest: OR on both.
        # Iter 184 — ALSO include open SRs that carry no date at all
        # (customer created an emergency/high-priority request without
        # picking a date). We bucket them under `today` so ops see them
        # at the top of the current day.
        "$or": [
            {"scheduled_date": {"$gte": from_date, "$lte": to_date}},
            {"preferred_date": {"$gte": from_date, "$lte": to_date}},
        ],
    }
    if source == "customer":
        q["source"] = "customer_app"
    elif source == "staff":
        q["source"] = {"$ne": "customer_app"}
    if include_undated:
        q["$or"].append({"$and": [
            {"$or": [{"scheduled_date": {"$in": [None, ""]}},
                      {"scheduled_date": {"$exists": False}}]},
            {"$or": [{"preferred_date": {"$in": [None, ""]}},
                      {"preferred_date": {"$exists": False}}]},
            {"status": {"$nin": ["COMPLETED", "CANCELLED", "REJECTED"]}},
        ]})
    # Iter 196 — push invoice + terminal-status filter into the Mongo
    # query so the .to_list(500) cap never truncates open rows when
    # the tenant has a lot of already-billed customer SRs. We keep the
    # in-memory guard below as a defensive net.
    open_q = {"invoice_id": {"$in": [None, ""]}, "invoice_no": {"$in": [None, ""]},
              "status": {"$nin": ["COMPLETED", "CANCELLED", "REJECTED", "DELETED"]}}
    if include_completed:
        q["$or"].append({"status": "COMPLETED", "completed_at": {
            "$gte": from_date, "$lt": (datetime.fromisoformat(to_date) + timedelta(days=1)).date().isoformat()}})
        q = {"$and": [q, {"$or": [open_q, {"status": "COMPLETED"}]}]}
    else:
        q.update(open_q)
    srs = await db.service_requests.find(q, {"_id": 0}).to_list(2000)
    # Iter 196 — hide SRs that already have an invoice generated.
    # The customer request lifecycle is: created → scheduled → in
    # progress → invoice drafted / issued. Once an invoice exists, ops
    # doesn't need to see the SR in the "customer requests" inbox any
    # more (it has moved to the finance queue). Also drop anything
    # whose backend status has already been marked COMPLETED /
    # CANCELLED / REJECTED so a stale sr row can't linger.
    srs = [
        sr for sr in srs
        if sr.get("status") == "COMPLETED" and include_completed
        or (not sr.get("invoice_id") and not sr.get("invoice_no")
            and sr.get("status") not in ("COMPLETED", "CANCELLED", "REJECTED", "DELETED"))
    ]
    await attach_sr_payments(tid, srs)
    # ─── 2. Prefetch customers + agents (one Mongo hit each) ────────
    cust_ids = list({sr.get("customer_id") for sr in srs if sr.get("customer_id")})
    cust_map: dict = {}
    if cust_ids:
        async for c in db.customers.find(
            {"tenant_id": tid, "id": {"$in": cust_ids}},
            {"_id": 0, "id": 1, "name": 1, "phone": 1, "priority_tier": 1,
              "location": 1, "lat": 1, "lng": 1, "latitude": 1, "longitude": 1,
              "code": 1, "customer_code": 1,
              # Iter 162 — production customers store their live GPS
              # here (Iter 153 pings); include legacy fallbacks too.
              "last_location": 1, "home_location": 1, "pickup_location": 1,
              "gps": 1,
              # Iter 183 — surface the customer's fixed assignment so
              # ops can see who owns the customer alongside the SR-
              # level assignment.
              "responsible_field_staff_id": 1,
              "responsible_field_staff_name": 1,
              "responsible_office_staff_id": 1,
              "responsible_office_staff_name": 1,
              "vehicle_access": 1, "vehicle_type": 1, "package_id": 1,
              "district_id": 1, "lsgd_id": 1, "zone_id": 1, "ward_id": 1},
        ):
            cust_map[c["id"]] = c
        # Iter 162 — for customers still missing a location on the
        # profile doc, hydrate from the gps_pings collection.
        await _hydrate_missing_gps(cust_ids, tid, cust_map)
    agents = await _fetch_active_field_agents(tid, since_hours=6)
    ref_ids = set()
    for c in cust_map.values():
        ref_ids |= {c.get(k) for k in ("package_id", "district_id", "lsgd_id", "zone_id", "ward_id")}
    for sr in srs:
        ref_ids |= {sr.get("assigned_staff_id"), sr.get("assigned_vehicle_id")}
    ref_ids.discard(None)
    names: dict = {}
    for coll, fld in (("packages", "name"), ("locations", "name"), ("zones", "name"),
                      ("health_zones", "name"), ("field_staff", "name"), ("vehicles", "vehicle_no")):
        async for d in db[coll].find({"tenant_id": tid, "id": {"$in": list(ref_ids)}}, {"_id": 0, "id": 1, fld: 1}):
            names[d["id"]] = d.get(fld)
    from service_delay import waste_last_dates, delay_info, dues_by_customer, due_info
    _wl = await waste_last_dates(tid, cust_ids)
    _du = await dues_by_customer(tid)
    # ─── 3. Enrich each SR — nearby agents + weather in parallel ────
    async def _enrich(sr: dict) -> dict:
        cust = cust_map.get(sr.get("customer_id")) or {}
        loc = _extract_customer_location(cust)
        done = sr.get("status") == "COMPLETED"
        near_task = _nearby_agents_with_road(loc, agents) if loc and not lite and not done else None
        wx_task = _fetch_weather(loc["lat"], loc["lng"]) if loc and not lite and not done else None
        near, wx = await asyncio.gather(
            near_task or _noop_list(),
            wx_task or _noop_none(),
        )
        return {
            "id": sr.get("id"),
            "request_no": sr.get("request_no"),
            "source": sr.get("source"),
            "customer_id": sr.get("customer_id"),
            "customer_name": sr.get("customer_name") or cust.get("name"),
            "customer_phone": sr.get("customer_phone") or cust.get("phone"),
            "customer_code": cust.get("customer_code") or cust.get("code"),
            "customer_priority_tier": cust.get("priority_tier") or "regular",
            "priority": sr.get("priority") or "NORMAL",
            "status": sr.get("status") or "NEW",
            "service_category": sr.get("service_category"),
            "description": sr.get("description"),
            "preferred_date": sr.get("preferred_date"),
            "scheduled_date": sr.get("scheduled_date"),
            # Iter 184 — flag SRs the customer created without a date
            # so the FE can badge them "NEEDS SCHEDULING".
            "is_undated": not (sr.get("scheduled_date")
                                or sr.get("preferred_date")),
            "preferred_slot": sr.get("preferred_slot"),
            "scheduled_slot": sr.get("scheduled_slot"),
            "created_at": sr.get("created_at"),
            "is_urgent": (sr.get("priority") or "").upper() in URGENT_PRIORITIES,
            "assigned_staff_id": sr.get("assigned_staff_id"),
            "assigned_staff_name": sr.get("assigned_staff_name") or names.get(sr.get("assigned_staff_id")),
            "assigned_vehicle_id": sr.get("assigned_vehicle_id"),
            "assigned_vehicle_no": names.get(sr.get("assigned_vehicle_id")),
            "completed_at": sr.get("completed_at"),
            "invoice_no": sr.get("invoice_no"),
            "vehicle_access": cust.get("vehicle_access"),
            "vehicle_type": cust.get("vehicle_type"),
            "package_id": cust.get("package_id"),
            "package_name": names.get(cust.get("package_id")),
            "district_id": cust.get("district_id"), "district_name": names.get(cust.get("district_id")),
            "lsgd_id": cust.get("lsgd_id"), "lsgd_name": names.get(cust.get("lsgd_id")),
            "zone_id": cust.get("zone_id"), "zone_name": names.get(cust.get("zone_id")),
            "ward_name": names.get(cust.get("ward_id")),
            "responsible_field_staff_id": cust.get("responsible_field_staff_id"),
            "responsible_office_staff_id": cust.get("responsible_office_staff_id"),
            # Iter 183 — customer's fixed assignment (from Operations ·
            # Assign Field & Office Staff). Useful for ops even when the
            # SR itself isn't scheduled yet.
            "responsible_field_staff_name": cust.get("responsible_field_staff_name"),
            "responsible_office_staff_name": cust.get("responsible_office_staff_name"),
            "customer_location": loc,
            "nearby_agents": near,
            "weather": wx,
            # Iter 162 — delay tier for the blink animation
            "delay": _compute_delay(sr),
            "service_delay": delay_info(_wl.get(sr.get("customer_id"))),
            "customer_due": due_info(_du.get(sr.get("customer_id"))),
            "is_on_premises": _is_on_premises(sr),
            "payment": sr.get("payment"),
            "prepaid": (sr.get("payment") or {}).get("prepaid", False),
            "gig_dispatch_state": sr.get("gig_dispatch_state"),
        }
    enriched = await asyncio.gather(*[_enrich(s) for s in srs])
    # ─── 4. Group by date ───────────────────────────────────────────
    today_iso = today.isoformat()
    by_date: dict = {}
    for r in enriched:
        # Iter 184 — undated open SRs bubble to today so ops see them
        # immediately (badge in the FE row identifies them).
        key = r.get("scheduled_date") or r.get("preferred_date") or (r.get("completed_at") or today_iso)[:10]
        by_date.setdefault(key, []).append(r)
    days = []
    d = datetime.fromisoformat(from_date).date()
    end = datetime.fromisoformat(to_date).date()
    while d <= end:
        iso = d.isoformat()
        rows = by_date.get(iso, [])
        # Sort urgent first, then undated (needs scheduling), then by
        # preferred_slot then created_at.
        rows.sort(key=lambda r: (
            0 if r["is_urgent"] else 1,
            0 if r.get("is_undated") else 1,
            r.get("preferred_slot") or r.get("scheduled_slot") or "",
            r.get("created_at") or "",
        ))
        days.append({
            "date": iso,
            "urgent_count": sum(1 for r in rows if r["is_urgent"]),
            "total_count": len(rows),
            "requests": rows,
        })
        d += timedelta(days=1)
    return {
        "view": view,
        "from_date": from_date,
        "to_date": to_date,
        "days": days,
        "active_agents": len(agents),
        "total_requests": len(enriched),
        "open_requests": sum(1 for r in enriched if r["status"] != "COMPLETED"),
    }


async def _noop_list():
    return []


async def _noop_none():
    return None


# Iter 184 — Global "live agents radar" panel used by the SR inbox
# and (later) other ops screens. Returns every field staff with a
# GPS ping in the last N hours, plus a friendly "minutes ago".
@router.get("/operations/live-agents")
async def live_agents(
    since_hours: int = 6,
    user: dict = Depends(require_roles(*STAFF_ROLES)),
):
    tid = user["tenant_id"]
    agents = await _fetch_active_field_agents(tid, since_hours=max(1, min(since_hours, 24)))
    now = datetime.now(timezone.utc)
    out = []
    for a in agents:
        mins = None
        if a.get("last_seen_at"):
            try:
                seen = datetime.fromisoformat(a["last_seen_at"].replace("Z", "+00:00"))
                mins = round((now - seen).total_seconds() / 60.0)
            except (TypeError, ValueError):
                mins = None
        out.append({**a, "minutes_ago": mins})
    # Freshest ping first.
    out.sort(key=lambda x: x.get("minutes_ago") if x.get("minutes_ago") is not None else 9999)
    return {"count": len(out), "agents": out}


@router.get("/operations/sr-inbox/{sr_id}/staff-distances")
async def sr_staff_distances(sr_id: str, user: dict = Depends(require_roles(*STAFF_ROLES))):
    """Every active field staff with straight-line distance to the SR's customer.
    Uses the live ping (last 6 h) when present, else the last known ping."""
    tid = user["tenant_id"]
    sr = await db.service_requests.find_one({"id": sr_id, "tenant_id": tid}, {"_id": 0, "customer_id": 1})
    if not sr:
        raise HTTPException(404, "Service request not found")
    cust = await db.customers.find_one({"id": sr.get("customer_id"), "tenant_id": tid}, {"_id": 0}) or {}
    cmap = {cust["id"]: cust} if cust.get("id") else {}
    if cust.get("id"):
        await _hydrate_missing_gps([cust["id"]], tid, cmap)
    loc = _extract_customer_location(cmap.get(cust.get("id")) or cust)
    staff = await db.field_staff.find(
        {"tenant_id": tid, "status": "active", "deleted_at": {"$in": [None, ""]}},
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "role": 1}).to_list(500)
    tracks = {t["staff_id"]: t async for t in db.staff_tracking.find(
        {"tenant_id": tid, "staff_id": {"$in": [s["id"] for s in staff]}},
        {"_id": 0, "staff_id": 1, "latitude": 1, "longitude": 1, "updated_at": 1})}
    live_cut = (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat()
    out = []
    for s in staff:
        t = tracks.get(s["id"]) or {}
        km = None
        if loc and t.get("latitude") is not None and t.get("longitude") is not None:
            km = round(haversine_km(loc["lat"], loc["lng"], float(t["latitude"]), float(t["longitude"])), 1)
        out.append(s | {"distance_km": km, "location_source": (
            "live" if (t.get("updated_at") or "") >= live_cut else "last_known") if t else None,
            "location_at": t.get("updated_at")})
    out.sort(key=lambda r: (r["distance_km"] is None, r["distance_km"] or 0, r.get("name") or ""))
    return {"customer_location": loc, "vehicle_type": cust.get("vehicle_type"),
            "vehicle_access": cust.get("vehicle_access"), "staff": out}
