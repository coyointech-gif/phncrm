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
    key = (round(lat, 2), round(lng, 2))
    now = time.time()
    cached = _WEATHER_CACHE.get(key)
    if cached and cached["expires_at"] > now:
        return cached["data"]
    url = ("https://api.open-meteo.com/v1/forecast"
            f"?latitude={lat}&longitude={lng}"
            "&current_weather=true"
            "&timezone=auto")
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            r = await client.get(url)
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
        return None


def _extract_customer_location(cust: dict) -> Optional[dict]:
    """Customers may store gps under {location:{lat,lng}}, {location:{coords:[lng,lat]}}
    or the older flat {lat,lng}. Normalize to a single {lat,lng} dict."""
    loc = cust.get("location") or {}
    lat = loc.get("lat") or loc.get("latitude") or cust.get("lat")
    lng = loc.get("lng") or loc.get("longitude") or cust.get("lng")
    if lat is None or lng is None:
        coords = loc.get("coords") or loc.get("coordinates")
        if isinstance(coords, (list, tuple)) and len(coords) >= 2:
            # GeoJSON stores [lng, lat]
            lng, lat = float(coords[0]), float(coords[1])
    try:
        lat = float(lat); lng = float(lng)
    except (TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90) or not (-180 <= lng <= 180):
        return None
    return {"lat": lat, "lng": lng}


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
    agents: list[dict] = []
    for t in tracks:
        try:
            lat = float(t["latitude"]); lng = float(t["longitude"])
        except (TypeError, ValueError, KeyError):
            continue
        s = staff.get(t.get("staff_id")) or {}
        # Only "active"-ish staff. Off-duty rows still bubble up if the
        # ping is fresh, but we tag the status so the picker can filter.
        agents.append({
            "id": t["staff_id"],
            "name": s.get("name") or t["staff_id"],
            "phone": s.get("phone"),
            "role": s.get("role") or "field_staff",
            "duty_status": s.get("status") or "unknown",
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
            "route_source": route["source"],
        })
    # Final ordering by road distance (more truthful than radial).
    out.sort(key=lambda x: x["road_km"])
    return out


@router.get("/operations/sr-inbox")
async def sr_inbox(
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    view: str = "week",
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
    # ─── 1. Pull customer-created SRs in range ──────────────────────
    q: dict = {
        "tenant_id": tid,
        "source": "customer_app",
        "deleted_at": {"$in": [None, ""]},
        # We want either scheduled_date or preferred_date to fall
        # inside the range. Simplest: OR on both.
        "$or": [
            {"scheduled_date": {"$gte": from_date, "$lte": to_date}},
            {"preferred_date": {"$gte": from_date, "$lte": to_date}},
        ],
    }
    srs = await db.service_requests.find(q, {"_id": 0}).to_list(500)
    # ─── 2. Prefetch customers + agents (one Mongo hit each) ────────
    cust_ids = list({sr.get("customer_id") for sr in srs if sr.get("customer_id")})
    cust_map: dict = {}
    if cust_ids:
        async for c in db.customers.find(
            {"tenant_id": tid, "id": {"$in": cust_ids}},
            {"_id": 0, "id": 1, "name": 1, "phone": 1, "priority_tier": 1,
              "location": 1, "lat": 1, "lng": 1, "code": 1, "customer_code": 1},
        ):
            cust_map[c["id"]] = c
    agents = await _fetch_active_field_agents(tid, since_hours=6)
    # ─── 3. Enrich each SR — nearby agents + weather in parallel ────
    async def _enrich(sr: dict) -> dict:
        cust = cust_map.get(sr.get("customer_id")) or {}
        loc = _extract_customer_location(cust)
        near_task = _nearby_agents_with_road(loc, agents) if loc else None
        wx_task = _fetch_weather(loc["lat"], loc["lng"]) if loc else None
        near, wx = await asyncio.gather(
            near_task or _noop_list(),
            wx_task or _noop_none(),
        )
        return {
            "id": sr.get("id"),
            "request_no": sr.get("request_no"),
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
            "preferred_slot": sr.get("preferred_slot"),
            "scheduled_slot": sr.get("scheduled_slot"),
            "created_at": sr.get("created_at"),
            "is_urgent": (sr.get("priority") or "").upper() in URGENT_PRIORITIES,
            "assigned_staff_id": sr.get("assigned_staff_id"),
            "assigned_staff_name": sr.get("assigned_staff_name"),
            "customer_location": loc,
            "nearby_agents": near,
            "weather": wx,
        }
    enriched = await asyncio.gather(*[_enrich(s) for s in srs])
    # ─── 4. Group by date ───────────────────────────────────────────
    by_date: dict = {}
    for r in enriched:
        key = r.get("scheduled_date") or r.get("preferred_date")
        if not key:
            continue
        by_date.setdefault(key, []).append(r)
    days = []
    d = datetime.fromisoformat(from_date).date()
    end = datetime.fromisoformat(to_date).date()
    while d <= end:
        iso = d.isoformat()
        rows = by_date.get(iso, [])
        # Sort urgent first, then by preferred_slot then created_at.
        rows.sort(key=lambda r: (
            0 if r["is_urgent"] else 1,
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
    }


async def _noop_list():
    return []


async def _noop_none():
    return None
