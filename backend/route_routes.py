"""Route Scheduling & Optimization Module.

Workflow:
  1. Filter customers (LSGD / health zones / wards / frequency / vehicle access / limit)
  2. Optimize route (Haversine nearest-neighbor OR Google Directions API)
  3. Create route_job (draft, ordered stops)
  4. Assign staff + vehicle → LOCK + auto-create tasks (sequence-indexed)
  5. Admin may reassign (staff/vehicle) or skip individual stops
  6. Staff app consumes tasks with sequence to navigate step-by-step

Rules:
  - No manual route ordering (optimizer only)
  - GPS required on every customer
  - Job locked after assignment (staff order immutable; admin can reassign only)
"""
from __future__ import annotations

import math
import os
from datetime import datetime, timezone
from typing import List, Literal, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR, ROLE_OFFICE,
    ROLE_OFFICE_NEW,
)

router = APIRouter(tags=["routes"])

_MANAGE = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR,
            ROLE_OFFICE, ROLE_OFFICE_NEW)

ENGINES = ("haversine", "google")
JOB_STATES = ("draft", "assigned", "in_progress", "completed", "cancelled")
STOP_STATES = ("pending", "completed", "skipped")


# ----------------------------- Models -----------------------------
class Point(BaseModel):
    lat: float
    lng: float
    label: Optional[str] = None


class FilterIn(BaseModel):
    lsgd_id: str
    zone_ids: List[str] = Field(default_factory=list)
    ward_ids: List[str] = Field(default_factory=list)
    service_frequency: Optional[Literal["weekly", "bi-weekly", "monthly", "on_demand"]] = None
    vehicle_access: Optional[Literal["any", "2_wheeler", "3_wheeler", "4_wheeler", "6_wheeler_truck"]] = "any"
    limit: int = Field(default=25, ge=1, le=200)


class OptimizeIn(BaseModel):
    start: Point
    end: Optional[Point] = None   # default = start (round trip)
    customer_ids: List[str] = Field(min_length=1, max_length=200)
    engine: Literal["haversine", "google"] = "haversine"


class RouteJobIn(BaseModel):
    name: Optional[str] = None
    scheduled_date: str  # YYYY-MM-DD
    filters: FilterIn
    start: Point
    end: Optional[Point] = None
    engine: Literal["haversine", "google"] = "haversine"
    customer_ids: List[str] = Field(min_length=1, max_length=200)
    # Iter 131 — inline assignment (Save & Assign path). When both are
    # provided, the job is created + locked + tasks generated in one call.
    assigned_staff_id: Optional[str] = None
    assigned_vehicle_id: Optional[str] = None
    # SR handling on save:
    #   "none"                — don't touch SR table
    #   "link_only"           — link customers' open SRs to the route
    #   "link_and_generate"   — link open SRs AND auto-create a stub SR
    #                            for customers without one
    sr_handling: Literal["none", "link_only", "link_and_generate"] = "link_only"


class AssignIn(BaseModel):
    assigned_staff_id: str
    assigned_vehicle_id: Optional[str] = None


class ReassignIn(BaseModel):
    assigned_staff_id: Optional[str] = None
    assigned_vehicle_id: Optional[str] = None
    reason: str = Field(min_length=3, max_length=500)


class SkipIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


# ----------------------------- Helpers -----------------------------
def _now() -> datetime:
    return datetime.now(timezone.utc)


def _gmap_url(lat: float, lng: float) -> str:
    return f"https://www.google.com/maps?q={lat},{lng}"


def _nav_url(lat: float, lng: float) -> str:
    """Google Maps deeplink that opens turn-by-turn navigation."""
    return f"https://www.google.com/maps/dir/?api=1&destination={lat},{lng}&travelmode=driving"


def _haversine(a: Point, b: Point) -> float:
    """Great-circle distance in km."""
    R = 6371.0
    lat1, lng1, lat2, lng2 = map(math.radians, [a.lat, a.lng, b.lat, b.lng])
    dlat = lat2 - lat1
    dlng = lng2 - lng1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def _nn_order(start: Point, stops: List[dict]) -> List[dict]:
    """Nearest-neighbor ordering — O(n^2). Good for <=50 stops."""
    remaining = list(stops)
    cur = start
    ordered: List[dict] = []
    while remaining:
        nxt = min(remaining,
                   key=lambda s: _haversine(cur, Point(lat=s["lat"], lng=s["lng"])))
        ordered.append(nxt)
        cur = Point(lat=nxt["lat"], lng=nxt["lng"])
        remaining.remove(nxt)
    return ordered


def _sum_distance(start: Point, ordered: List[dict], end: Point) -> float:
    total = 0.0
    prev = start
    for s in ordered:
        p = Point(lat=s["lat"], lng=s["lng"])
        total += _haversine(prev, p)
        prev = p
    total += _haversine(prev, end)
    return total


async def _google_optimize(start: Point, end: Point, stops: List[dict]) -> dict:
    """Call Google Directions API with `waypoints=optimize:true|...`.
    Returns {ordered: [...], distance_km, duration_min}.
    """
    key = os.environ.get("GOOGLE_MAPS_API_KEY")
    if not key:
        raise HTTPException(500, "GOOGLE_MAPS_API_KEY not configured")
    waypoints = "|".join(f"{s['lat']},{s['lng']}" for s in stops)
    params = {
        "origin": f"{start.lat},{start.lng}",
        "destination": f"{end.lat},{end.lng}",
        "waypoints": f"optimize:true|{waypoints}",
        "mode": "driving",
        "key": key,
    }
    url = "https://maps.googleapis.com/maps/api/directions/json"
    async with httpx.AsyncClient(timeout=30) as hx:
        r = await hx.get(url, params=params)
    data = r.json()
    status = data.get("status")
    if status != "OK" or not data.get("routes"):
        raise HTTPException(502,
            f"Google Directions failed: {status} — {data.get('error_message') or 'no route'}")
    route = data["routes"][0]
    order = route.get("waypoint_order") or list(range(len(stops)))
    ordered = [stops[i] for i in order]
    dist_m, dur_s = 0, 0
    for leg in route.get("legs", []):
        dist_m += (leg.get("distance") or {}).get("value", 0)
        dur_s += (leg.get("duration") or {}).get("value", 0)
    return {"ordered": ordered,
             "distance_km": round(dist_m / 1000.0, 2),
             "duration_min": round(dur_s / 60.0, 1)}


async def _apply_engine(engine: str, start: Point, end: Point,
                         stops: List[dict]) -> dict:
    if engine == "google":
        return await _google_optimize(start, end, stops)
    # Haversine NN + rough duration @ 25 km/h
    ordered = _nn_order(start, stops)
    dist_km = _sum_distance(start, ordered, end)
    return {"ordered": ordered,
             "distance_km": round(dist_km, 2),
             "duration_min": round(dist_km / 25.0 * 60.0, 1)}


async def _load_customer_stops(tid: str, customer_ids: List[str]) -> List[dict]:
    """Fetch + validate customers; return stop dicts with required GPS."""
    rows = await db.customers.find(
        {"tenant_id": tid, "id": {"$in": customer_ids}},
        {"_id": 0},
    ).to_list(len(customer_ids) + 1)
    found = {c["id"]: c for c in rows}
    missing = [cid for cid in customer_ids if cid not in found]
    if missing:
        raise HTTPException(404, f"Customer(s) not found: {missing[:3]}")
    stops = []
    for cid in customer_ids:  # preserve caller order before optimization
        c = found[cid]
        lat, lng = c.get("latitude"), c.get("longitude")
        if lat is None or lng is None:
            raise HTTPException(400,
                f"Customer {c.get('customer_code') or cid} has no GPS — cannot route")
        stops.append({
            "customer_id": c["id"],
            "customer_name": c.get("name"),
            "customer_code": c.get("customer_code"),
            "customer_phone": c.get("phone"),
            "address": c.get("address") or "",
            "lat": float(lat), "lng": float(lng),
            "ward_id": c.get("ward_id"), "zone_id": c.get("zone_id"),
            "vehicle_access": c.get("vehicle_access"),
            "service_frequency": c.get("service_frequency"),
        })
    return stops


# ----------------------------- Endpoints -----------------------------
@router.get("/routes/all-customers")
async def all_customers_with_gps(user: dict = Depends(require_roles(*_MANAGE))):
    """List every active/approved customer with GPS + the filter-relevant fields.

    Used by the Create Route Plan screen to drive its client-side filter
    (LSGD, zone, ward, service frequency, vehicle_type). The main
    `GET /customers` endpoint's projection is optimized for the customer
    list card and doesn't include lat/lng — hence a dedicated projection here.
    """
    tid = user["tenant_id"]
    q = {"tenant_id": tid, "status": {"$in": ["active", "approved"]},
         "latitude": {"$ne": None}, "longitude": {"$ne": None}}
    projection = {
        "_id": 0, "id": 1, "name": 1, "customer_code": 1, "phone": 1,
        "address": 1, "latitude": 1, "longitude": 1,
        "ward_id": 1, "zone_id": 1, "lsgd_id": 1,
        "vehicle_access": 1, "vehicle_type": 1,
        "service_frequency": 1, "auto_schedule_frequency": 1,
    }
    rows = await db.customers.find(q, projection).to_list(50000)

    # Iter 131 — pre-load "open" service requests for these customers so
    # the UI can flag them with an SR chip (drives the "SR gets priority"
    # rule + the auto-generate step at save time).
    cust_ids = [c["id"] for c in rows if c.get("id")]
    open_srs: dict[str, dict] = {}
    if cust_ids:
        async for sr in db.service_requests.find({
            "tenant_id": tid,
            "customer_id": {"$in": cust_ids},
            "status": {"$in": ["NEW", "QUOTED", "APPROVED", "SCHEDULED", "IN_PROGRESS"]},
        }, {"_id": 0, "id": 1, "customer_id": 1, "request_no": 1,
             "priority": 1, "status": 1, "preferred_date": 1}):
            cid = sr["customer_id"]
            # Keep the highest-priority / earliest-preferred entry
            prev = open_srs.get(cid)
            if not prev:
                open_srs[cid] = sr
            else:
                order = {"URGENT": 4, "HIGH": 3, "NORMAL": 2, "LOW": 1}
                if order.get(sr.get("priority"), 0) > order.get(prev.get("priority"), 0):
                    open_srs[cid] = sr

    out = []
    for c in rows:
        lat, lng = c.get("latitude"), c.get("longitude")
        if lat is None or lng is None:
            continue
        try:
            lat = float(lat)
            lng = float(lng)
        except (TypeError, ValueError):
            continue
        if lat == 0 and lng == 0:
            continue
        # Iter 130 — guard against malformed seeds (e.g., lat=7684389).
        # The Google/Leaflet fitBounds otherwise zooms out to world scale.
        if not (-90 <= lat <= 90) or not (-180 <= lng <= 180):
            continue
        sr = open_srs.get(c["id"])
        out.append({
            "id": c["id"], "name": c.get("name"),
            "customer_code": c.get("customer_code"),
            "phone": c.get("phone"),
            "address": c.get("address") or "",
            "lat": lat, "lng": lng,
            "has_gps": True,
            "ward_id": c.get("ward_id"),
            "zone_id": c.get("zone_id"),
            "lsgd_id": c.get("lsgd_id"),
            "vehicle_access": c.get("vehicle_access"),
            "vehicle_type": c.get("vehicle_type"),
            "service_frequency": c.get("service_frequency")
                or c.get("auto_schedule_frequency"),
            "has_open_sr": bool(sr),
            "open_sr_id": (sr or {}).get("id"),
            "open_sr_no": (sr or {}).get("request_no"),
            "open_sr_priority": (sr or {}).get("priority"),
            "open_sr_status": (sr or {}).get("status"),
        })
    return out


@router.post("/routes/filter-customers")
async def filter_customers(body: FilterIn,
                            user: dict = Depends(require_roles(*_MANAGE))):
    """Return customers matching filters — sorted by ward then name.
    Customers without GPS are flagged (`has_gps=false`) so admin can skip them.
    """
    tid = user["tenant_id"]
    q: dict = {"tenant_id": tid, "status": {"$in": ["active", "approved"]},
               "lsgd_id": body.lsgd_id}
    if body.zone_ids:
        q["zone_id"] = {"$in": body.zone_ids}
    if body.ward_ids:
        q["ward_id"] = {"$in": body.ward_ids}
    if body.service_frequency:
        q["service_frequency"] = body.service_frequency
    if body.vehicle_access and body.vehicle_access != "any":
        q["vehicle_type"] = body.vehicle_access
    rows = await db.customers.find(q, {"_id": 0}).sort("ward_id", 1).to_list(body.limit * 4)
    out = []
    for c in rows[:body.limit]:
        out.append({
            "id": c["id"], "name": c.get("name"),
            "customer_code": c.get("customer_code"),
            "phone": c.get("phone"),
            "address": c.get("address") or "",
            "lat": c.get("latitude"), "lng": c.get("longitude"),
            "has_gps": c.get("latitude") is not None and c.get("longitude") is not None,
            "ward_id": c.get("ward_id"), "zone_id": c.get("zone_id"),
            "vehicle_access": c.get("vehicle_access"),
            "vehicle_type": c.get("vehicle_type"),
            "service_frequency": c.get("service_frequency"),
        })
    return {"total_match": len(rows), "returned": len(out), "customers": out}


@router.post("/routes/optimize")
async def optimize_preview(body: OptimizeIn,
                            user: dict = Depends(require_roles(*_MANAGE))):
    """Preview an optimized route without creating a job."""
    tid = user["tenant_id"]
    stops = await _load_customer_stops(tid, body.customer_ids)
    end = body.end or body.start
    result = await _apply_engine(body.engine, body.start, end, stops)
    ordered = []
    for i, s in enumerate(result["ordered"], start=1):
        ordered.append({**s, "seq": i,
                         "map_url": _gmap_url(s["lat"], s["lng"]),
                         "nav_url": _nav_url(s["lat"], s["lng"]),
                         "status": "pending"})
    return {
        "engine": body.engine,
        "start": body.start.model_dump(),
        "end": end.model_dump(),
        "distance_km": result["distance_km"],
        "duration_min": result["duration_min"],
        "stops": ordered,
        "stop_count": len(ordered),
    }


async def _next_job_no(tid: str) -> str:
    yy = datetime.utcnow().strftime("%y")
    doc = await db.route_job_sequences.find_one_and_update(
        {"tenant_id": tid, "year": yy},
        {"$inc": {"n": 1}}, upsert=True, return_document=True,
    )
    return f"RJ{yy}{(doc.get('n', 1)):05d}"


@router.post("/routes/jobs")
async def create_job(body: RouteJobIn,
                      user: dict = Depends(require_roles(*_MANAGE))):
    """Create a DRAFT route job with optimized stops (unassigned).

    Any customer whose zone/LSGD/district falls on a holiday for the
    `scheduled_date` is dropped from the stop list — routes should not
    plan pickups on a no-service day. If the entire input becomes empty
    we return a 400 so the operator can pick another date."""
    tid = user["tenant_id"]

    # Iter 131 fix — validate inline assignment ids BEFORE any writes so a
    # bad staff/vehicle id doesn't leave an orphan route job in the DB.
    assign_staff = None
    assign_vehicle = None
    if body.assigned_staff_id or body.assigned_vehicle_id:
        # Both must be provided together for inline assign to trigger.
        if not (body.assigned_staff_id and body.assigned_vehicle_id):
            raise HTTPException(
                400, "Save & Assign requires both assigned_staff_id and "
                     "assigned_vehicle_id",
            )
        assign_staff = await db.field_staff.find_one(
            {"id": body.assigned_staff_id, "tenant_id": tid}, {"_id": 0},
        )
        if not assign_staff:
            raise HTTPException(404, "Staff not found")
        assign_vehicle = await db.vehicles.find_one(
            {"id": body.assigned_vehicle_id, "tenant_id": tid}, {"_id": 0},
        )
        if not assign_vehicle:
            raise HTTPException(404, "Vehicle not found")

    # Prefilter customer_ids against holidays for the scheduled date.
    from master_routes import is_customer_holiday
    filtered_ids: list = []
    skipped: list = []
    for cid in body.customer_ids:
        if await is_customer_holiday(tid, cid, body.scheduled_date):
            skipped.append(cid)
        else:
            filtered_ids.append(cid)
    if not filtered_ids:
        raise HTTPException(
            400,
            f"All selected customers are on a holiday for {body.scheduled_date}. "
            "Pick a different date or remove the holiday.",
        )
    stops = await _load_customer_stops(tid, filtered_ids)
    end = body.end or body.start
    result = await _apply_engine(body.engine, body.start, end, stops)
    ordered = []
    for i, s in enumerate(result["ordered"], start=1):
        ordered.append({**s, "seq": i,
                         "map_url": _gmap_url(s["lat"], s["lng"]),
                         "nav_url": _nav_url(s["lat"], s["lng"]),
                         "status": "pending",
                         "skip_reason": None,
                         "completed_at": None})
    job_no = await _next_job_no(tid)
    doc = {
        "id": new_id(), "tenant_id": tid,
        "job_no": job_no,
        "name": body.name or f"Route {job_no} · {body.scheduled_date}",
        "scheduled_date": body.scheduled_date,
        "filters": body.filters.model_dump(),
        "start": body.start.model_dump(),
        "end": end.model_dump(),
        "engine": body.engine,
        "stops": ordered,
        "stop_count": len(ordered),
        "distance_km": result["distance_km"],
        "duration_min": result["duration_min"],
        "skipped_holiday_customer_ids": skipped,
        "status": "draft",
        "locked": False,
        "assigned_staff_id": None, "assigned_staff_name": None,
        "assigned_vehicle_id": None, "assigned_vehicle_no": None,
        "assigned_at": None, "assigned_by": None,
        "task_ids": [],
        "events": [{"ts": now_iso(), "type": "created",
                     "actor": user["id"], "actor_name": user.get("name")}],
        "created_at": now_iso(),
        "created_by": user["id"],
        "created_by_name": user.get("name"),
    }
    await db.route_jobs.insert_one(doc)
    doc.pop("_id", None)
    await audit(tid, user["id"], "route_job.create", doc["id"],
                meta={"stops": len(ordered), "engine": body.engine,
                       "skipped_holiday": len(skipped)})

    # Iter 131 — SR linkage. For every stop, either link an existing open
    # SR OR (when requested) auto-generate a stub SR pointing back to the
    # route. The stub SR is intentionally lightweight — it captures who,
    # where, and when, and is tagged source="route_auto" so ops can tell
    # it apart from a customer-initiated request.
    sr_summary = {"linked": 0, "generated": 0}
    if body.sr_handling != "none":
        cust_ids_in_route = [s["customer_id"] for s in ordered]
        open_by_cid: dict = {}
        if cust_ids_in_route:
            async for sr in db.service_requests.find({
                "tenant_id": tid, "customer_id": {"$in": cust_ids_in_route},
                "status": {"$in": ["NEW", "QUOTED", "APPROVED",
                                     "SCHEDULED", "IN_PROGRESS"]},
            }, {"_id": 0, "id": 1, "request_no": 1, "customer_id": 1,
                 "priority": 1}):
                # Keep highest priority if a customer somehow has multiple.
                prev = open_by_cid.get(sr["customer_id"])
                order = {"URGENT": 4, "HIGH": 3, "NORMAL": 2, "LOW": 1}
                if not prev or order.get(sr.get("priority"), 0) > order.get(prev.get("priority"), 0):
                    open_by_cid[sr["customer_id"]] = sr

        stop_patches: dict[str, dict] = {}
        for stop in ordered:
            cid = stop["customer_id"]
            existing = open_by_cid.get(cid)
            if existing:
                # Link it
                await db.service_requests.update_one(
                    {"id": existing["id"], "tenant_id": tid},
                    {"$set": {
                        "route_id": doc["id"],
                        "route_job_no": doc["job_no"],
                        "route_seq": stop["seq"],
                        "scheduled_date": body.scheduled_date,
                    },
                     "$push": {"events": {"ts": now_iso(), "type": "linked_to_route",
                                            "actor": user["id"], "actor_name": user.get("name"),
                                            "route_job_no": doc["job_no"]}}},
                )
                stop_patches[str(stop["seq"])] = {
                    "sr_request_id": existing["id"],
                    "sr_request_no": existing["request_no"],
                    "sr_priority": existing.get("priority") or "NORMAL",
                }
                sr_summary["linked"] += 1
            elif body.sr_handling == "link_and_generate":
                # Lightweight stub SR — no package, no billing.
                sr_no = await _next_request_no_for_route(tid)
                stub = {
                    "id": new_id(), "tenant_id": tid,
                    "request_no": sr_no,
                    "customer_id": cid,
                    "customer_name": stop.get("customer_name"),
                    "customer_code": stop.get("customer_code"),
                    "customer_phone": stop.get("customer_phone"),
                    "service_category": "route_pickup",
                    "service_category_type": "home_service",
                    "waste_category": None,
                    "package_id": None, "package_name": None,
                    "priority": "NORMAL",
                    "preferred_date": body.scheduled_date,
                    "preferred_slot": None,
                    "scheduled_date": body.scheduled_date,
                    "scheduled_slot": None,
                    "address": stop.get("address"),
                    "latitude": stop.get("lat"),
                    "longitude": stop.get("lng"),
                    "map_url": _gmap_url(stop["lat"], stop["lng"]),
                    "ward_id": stop.get("ward_id"),
                    "zone_id": stop.get("zone_id"),
                    "vehicle_access": stop.get("vehicle_access"),
                    "status": "SCHEDULED",
                    "source": "route_auto",
                    "route_id": doc["id"],
                    "route_job_no": doc["job_no"],
                    "route_seq": stop["seq"],
                    "assigned_staff_id": None, "assigned_staff_name": None,
                    "assigned_vehicle_id": None, "assigned_vehicle_no": None,
                    "task_id": None,
                    "extra_charge_ids": [],
                    "quote_amount": None,
                    "responded_at": None,
                    "response_due_at": None, "completion_due_at": None,
                    "completed_at": None, "cancelled_at": None,
                    "created_at": now_iso(),
                    "created_by": user["id"], "created_by_name": user.get("name"),
                    "events": [{"ts": now_iso(), "type": "auto_created_from_route",
                                 "actor": user["id"], "actor_name": user.get("name"),
                                 "route_job_no": doc["job_no"]}],
                }
                await db.service_requests.insert_one(stub)
                stop_patches[str(stop["seq"])] = {
                    "sr_request_id": stub["id"],
                    "sr_request_no": sr_no,
                    "sr_priority": "NORMAL",
                }
                sr_summary["generated"] += 1

        if stop_patches:
            # Patch stops in-place so the route detail shows SR chips.
            for s in doc["stops"]:
                p = stop_patches.get(str(s["seq"]))
                if p:
                    s.update(p)
            await db.route_jobs.update_one({"id": doc["id"]},
                                              {"$set": {"stops": doc["stops"]}})
    doc["sr_summary"] = sr_summary

    # Iter 131 — inline Save & Assign. When both staff + vehicle are
    # provided in the create body, we immediately assign & lock so the
    # UI can skip the second round-trip. Staff/vehicle were already
    # validated at the top so this call cannot 404.
    if assign_staff and assign_vehicle:
        await _assign_and_lock(tid, doc, assign_staff, assign_vehicle, user)
        # Re-fetch the final state so response has task_ids etc.
        final = await db.route_jobs.find_one({"id": doc["id"]}, {"_id": 0})
        if final:
            final["sr_summary"] = sr_summary
            return final
    return doc


async def _next_request_no_for_route(tid: str) -> str:
    """Mirror service_requests_routes._next_request_no — kept local so we
    don't take on a circular import for one counter bump."""
    y = datetime.now(timezone.utc).strftime("%y")
    seq = await db.counters.find_one_and_update(
        {"_id": f"service_request_{tid}_{y}"},
        {"$inc": {"seq": 1}},
        upsert=True, return_document=True,
    )
    return f"SR{y}{(seq or {}).get('seq', 1):05d}"


async def _assign_and_lock(tid: str, job: dict, staff: dict,
                             vehicle: dict, user: dict) -> None:
    """Shared assign path — used by both /assign and inline create+assign.
    Both `staff` and `vehicle` must be pre-fetched tenant-scoped documents.
    """
    staff_id = staff["id"]
    vehicle_id = vehicle["id"]
    vehicle_no = vehicle.get("vehicle_no")
    task_ids: List[str] = []
    for stop in job["stops"]:
        task = {
            "id": new_id(), "tenant_id": tid,
            "customer_id": stop["customer_id"],
            "customer_name": stop["customer_name"],
            "latitude": stop["lat"], "longitude": stop["lng"],
            "ward_id": stop.get("ward_id"), "zone_id": stop.get("zone_id"),
            "date": job["scheduled_date"], "schedule_id": None,
            "status": "pending",
            "assigned_staff_id": staff_id,
            "assigned_staff_name": staff.get("name"),
            "assigned_vehicle_id": vehicle_id, "vehicle_no": vehicle_no,
            "route_id": job["id"], "route_job_no": job["job_no"],
            "sequence": stop["seq"], "nav_url": stop.get("nav_url"),
            "sr_request_id": stop.get("sr_request_id"),
            "sr_request_no": stop.get("sr_request_no"),
            "sr_priority": stop.get("sr_priority"),
            "start_time": None, "end_time": None,
            "created_at": now_iso(), "updated_at": now_iso(),
            "created_from": "route_job",
        }
        await db.tasks.insert_one(task)
        task_ids.append(task["id"])
        # Wire the SR back to the created task if one was linked.
        if stop.get("sr_request_id"):
            await db.service_requests.update_one(
                {"id": stop["sr_request_id"], "tenant_id": tid},
                {"$set": {"task_id": task["id"],
                          "assigned_staff_id": staff_id,
                          "assigned_staff_name": staff.get("name"),
                          "assigned_vehicle_id": vehicle_id,
                          "assigned_vehicle_no": vehicle_no}},
            )
    await db.route_jobs.update_one({"id": job["id"]}, {"$set": {
        "status": "assigned", "locked": True,
        "assigned_staff_id": staff_id, "assigned_staff_name": staff.get("name"),
        "assigned_vehicle_id": vehicle_id, "assigned_vehicle_no": vehicle_no,
        "assigned_at": now_iso(), "assigned_by": user["id"],
        "task_ids": task_ids,
    }, "$push": {"events": {"ts": now_iso(), "type": "assigned",
                              "actor": user["id"], "actor_name": user.get("name"),
                              "staff_id": staff_id, "vehicle_id": vehicle_id,
                              "inline": True}}})
    await audit(tid, user["id"], "route_job.assign", job["id"],
                meta={"staff": staff_id, "vehicle": vehicle_id,
                       "tasks": len(task_ids), "inline": True})


@router.get("/routes/jobs")
async def list_jobs(date: Optional[str] = None, status: Optional[str] = None,
                     staff_id: Optional[str] = None,
                     user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    q: dict = {"tenant_id": tid}
    if date:
        q["scheduled_date"] = date
    if status:
        q["status"] = status
    if staff_id:
        q["assigned_staff_id"] = staff_id
    rows = await db.route_jobs.find(q, {"_id": 0}).sort("scheduled_date", -1).to_list(500)
    return rows


@router.get("/routes/jobs/{rid}")
async def get_job(rid: str, user: dict = Depends(get_current_user)):
    j = await db.route_jobs.find_one({"id": rid, "tenant_id": user["tenant_id"]},
                                       {"_id": 0})
    if not j:
        raise HTTPException(404, "Route job not found")
    return j


@router.post("/routes/jobs/{rid}/assign")
async def assign_job(rid: str, body: AssignIn,
                      user: dict = Depends(require_roles(*_MANAGE))):
    """Assign staff + vehicle → LOCK job and create per-stop tasks."""
    tid = user["tenant_id"]
    j = await db.route_jobs.find_one({"id": rid, "tenant_id": tid}, {"_id": 0})
    if not j:
        raise HTTPException(404, "Route job not found")
    if j["status"] not in ("draft",):
        raise HTTPException(400, f"Cannot assign in state {j['status']}")
    staff = await db.field_staff.find_one(
        {"id": body.assigned_staff_id, "tenant_id": tid}, {"_id": 0},
    )
    if not staff:
        raise HTTPException(404, "Staff not found")
    vehicle_no = None
    if body.assigned_vehicle_id:
        v = await db.vehicles.find_one(
            {"id": body.assigned_vehicle_id, "tenant_id": tid}, {"_id": 0},
        )
        if not v:
            raise HTTPException(404, "Vehicle not found")
        vehicle_no = v.get("vehicle_no")
    # Create per-stop tasks
    task_ids: List[str] = []
    for stop in j["stops"]:
        task = {
            "id": new_id(), "tenant_id": tid,
            "customer_id": stop["customer_id"],
            "customer_name": stop["customer_name"],
            "latitude": stop["lat"], "longitude": stop["lng"],
            "ward_id": stop.get("ward_id"),
            "zone_id": stop.get("zone_id"),
            "date": j["scheduled_date"],
            "schedule_id": None,
            "status": "pending",
            "assigned_staff_id": body.assigned_staff_id,
            "assigned_staff_name": staff.get("name"),
            "assigned_vehicle_id": body.assigned_vehicle_id,
            "vehicle_no": vehicle_no,
            "route_id": rid,
            "route_job_no": j["job_no"],
            "sequence": stop["seq"],
            "nav_url": stop.get("nav_url"),
            "start_time": None, "end_time": None,
            "created_at": now_iso(), "updated_at": now_iso(),
            "created_from": "route_job",
        }
        await db.tasks.insert_one(task)
        task_ids.append(task["id"])
    await db.route_jobs.update_one({"id": rid}, {"$set": {
        "status": "assigned", "locked": True,
        "assigned_staff_id": body.assigned_staff_id,
        "assigned_staff_name": staff.get("name"),
        "assigned_vehicle_id": body.assigned_vehicle_id,
        "assigned_vehicle_no": vehicle_no,
        "assigned_at": now_iso(), "assigned_by": user["id"],
        "task_ids": task_ids,
    }, "$push": {"events": {"ts": now_iso(), "type": "assigned",
                              "actor": user["id"], "actor_name": user.get("name"),
                              "staff_id": body.assigned_staff_id,
                              "vehicle_id": body.assigned_vehicle_id}}})
    await audit(tid, user["id"], "route_job.assign", rid,
                meta={"staff": body.assigned_staff_id,
                       "vehicle": body.assigned_vehicle_id,
                       "tasks": len(task_ids)})
    return {"success": True, "locked": True, "task_ids": task_ids,
             "staff_name": staff.get("name"), "vehicle_no": vehicle_no}


@router.post("/routes/jobs/{rid}/reassign")
async def reassign_job(rid: str, body: ReassignIn,
                        user: dict = Depends(require_roles(*_MANAGE))):
    """Admin-only: swap staff and/or vehicle on a locked job.
    Cascades to all underlying tasks. Route order remains immutable.
    """
    tid = user["tenant_id"]
    j = await db.route_jobs.find_one({"id": rid, "tenant_id": tid}, {"_id": 0})
    if not j:
        raise HTTPException(404, "Route job not found")
    if j["status"] not in ("assigned", "in_progress"):
        raise HTTPException(400, f"Cannot reassign in state {j['status']}")
    upd: dict = {"last_reassign_reason": body.reason,
                  "reassigned_at": now_iso()}
    task_upd: dict = {}
    if body.assigned_staff_id is not None:
        s = await db.field_staff.find_one(
            {"id": body.assigned_staff_id, "tenant_id": tid}, {"_id": 0},
        )
        if not s:
            raise HTTPException(404, "Staff not found")
        upd["assigned_staff_id"] = body.assigned_staff_id
        upd["assigned_staff_name"] = s.get("name")
        task_upd["assigned_staff_id"] = body.assigned_staff_id
        task_upd["assigned_staff_name"] = s.get("name")
    if body.assigned_vehicle_id is not None:
        if body.assigned_vehicle_id:
            v = await db.vehicles.find_one(
                {"id": body.assigned_vehicle_id, "tenant_id": tid}, {"_id": 0},
            )
            if not v:
                raise HTTPException(404, "Vehicle not found")
            upd["assigned_vehicle_id"] = body.assigned_vehicle_id
            upd["assigned_vehicle_no"] = v.get("vehicle_no")
            task_upd["assigned_vehicle_id"] = body.assigned_vehicle_id
            task_upd["vehicle_no"] = v.get("vehicle_no")
        else:
            upd["assigned_vehicle_id"] = None
            upd["assigned_vehicle_no"] = None
            task_upd["assigned_vehicle_id"] = None
            task_upd["vehicle_no"] = None
    await db.route_jobs.update_one({"id": rid}, {"$set": upd,
        "$push": {"events": {"ts": now_iso(), "type": "reassigned",
                               "actor": user["id"], "actor_name": user.get("name"),
                               "reason": body.reason}}})
    if task_upd and j.get("task_ids"):
        task_upd["updated_at"] = now_iso()
        await db.tasks.update_many({"id": {"$in": j["task_ids"]},
                                     "status": {"$in": ["pending", "assigned"]}},
                                    {"$set": task_upd})
    await audit(tid, user["id"], "route_job.reassign", rid,
                meta={"reason": body.reason})
    return {"success": True}


@router.post("/routes/jobs/{rid}/stops/{seq}/skip")
async def skip_stop(rid: str, seq: int, body: SkipIn,
                     user: dict = Depends(require_roles(*_MANAGE))):
    """Admin marks a single stop as skipped (with reason). Underlying task → missed."""
    tid = user["tenant_id"]
    j = await db.route_jobs.find_one({"id": rid, "tenant_id": tid}, {"_id": 0})
    if not j:
        raise HTTPException(404, "Route job not found")
    stop = next((s for s in j["stops"] if s["seq"] == seq), None)
    if not stop:
        raise HTTPException(404, "Stop not found")
    if stop["status"] != "pending":
        raise HTTPException(400, f"Stop already {stop['status']}")
    await db.route_jobs.update_one(
        {"id": rid, "stops.seq": seq},
        {"$set": {"stops.$.status": "skipped",
                   "stops.$.skip_reason": body.reason,
                   "stops.$.skipped_at": now_iso()},
         "$push": {"events": {"ts": now_iso(), "type": "stop_skipped",
                                "actor": user["id"], "actor_name": user.get("name"),
                                "seq": seq, "reason": body.reason}}},
    )
    # Cascade to linked task (if any)
    await db.tasks.update_one(
        {"tenant_id": tid, "route_id": rid, "sequence": seq,
         "status": {"$in": ["pending", "assigned", "in_progress"]}},
        {"$set": {"status": "missed", "skip_reason": body.reason,
                   "updated_at": now_iso()}},
    )
    await audit(tid, user["id"], "route_job.skip_stop", rid,
                meta={"seq": seq, "reason": body.reason})
    return {"success": True}


@router.delete("/routes/jobs/{rid}")
async def delete_job(rid: str,
                      user: dict = Depends(require_roles(*_MANAGE))):
    j = await db.route_jobs.find_one({"id": rid, "tenant_id": user["tenant_id"]},
                                       {"_id": 0})
    if not j:
        raise HTTPException(404, "Route job not found")
    if j["status"] != "draft":
        raise HTTPException(400, "Only draft jobs can be deleted")
    await db.route_jobs.delete_one({"id": rid})
    await audit(user["tenant_id"], user["id"], "route_job.delete", rid)
    return {"success": True}



class WhatsAppBroadcastIn(BaseModel):
    message: Optional[str] = None   # if omitted, use default CPCB template
    only_pending: bool = True        # skip completed/skipped stops


@router.post("/routes/jobs/{rid}/whatsapp")
async def whatsapp_broadcast(rid: str, body: WhatsAppBroadcastIn,
                              user: dict = Depends(require_roles(*_MANAGE))):
    """Send a WhatsApp wa.me link for every eligible stop in the route.
    Currently MANUAL (admin clicks button). Future: auto-fire on assignment.
    """
    import urllib.parse
    tid = user["tenant_id"]
    j = await db.route_jobs.find_one({"id": rid, "tenant_id": tid}, {"_id": 0})
    if not j:
        raise HTTPException(404, "Route job not found")
    if j["status"] not in ("assigned", "in_progress", "completed"):
        raise HTTPException(400,
            "Assign the route before sending notifications")
    staff_name = j.get("assigned_staff_name") or "—"
    # Staff phone (if available)
    staff_phone = None
    if j.get("assigned_staff_id"):
        s = await db.field_staff.find_one(
            {"id": j["assigned_staff_id"], "tenant_id": tid},
            {"_id": 0, "phone": 1},
        )
        staff_phone = (s or {}).get("phone")
    date = j.get("scheduled_date") or "—"
    default_tpl = (
        "Dear {name},\n\n"
        "Your waste pickup is scheduled. Keep your waste properly packed as per "
        "CPCB 2026 instructions shared.\n\n"
        f"Date: {date}\n"
        f"Staff: {staff_name}\n"
        f"Staff Phone: {staff_phone or '—'}\n\n"
        "Please keep waste ready.\n\n"
        "— Rescigo Health"
    )
    sent, skipped = [], []
    for stop in j.get("stops", []):
        if body.only_pending and stop.get("status") != "pending":
            skipped.append({"seq": stop["seq"], "reason": f"status={stop.get('status')}"})
            continue
        phone = (stop.get("customer_phone") or "").lstrip("+").strip()
        if not phone:
            skipped.append({"seq": stop["seq"], "reason": "no phone"})
            continue
        msg = (body.message or default_tpl).replace("{name}", stop.get("customer_name") or "Customer")
        if len(msg) > 1000:
            msg = msg[:997] + "..."
        wa_url = f"https://wa.me/{phone}?text={urllib.parse.quote(msg)}"
        sent.append({"seq": stop["seq"], "customer_name": stop.get("customer_name"),
                      "phone": phone, "url": wa_url})
    now = _now().isoformat()
    await db.route_jobs.update_one({"id": rid}, {
        "$set": {"whatsapp_sent_at": now,
                  "whatsapp_last_count": len(sent)},
        "$inc": {"whatsapp_count": 1},
        "$push": {"events": {"ts": now, "type": "whatsapp_sent",
                               "actor": user["id"], "actor_name": user.get("name"),
                               "sent": len(sent), "skipped": len(skipped)}},
    })
    await audit(tid, user["id"], "route_job.whatsapp", rid,
                meta={"sent": len(sent), "skipped": len(skipped)})
    return {"success": True, "sent": sent, "skipped": skipped}


# =====================================================================
# Iter 131 — AI Auto Route Suggestion
# =====================================================================
# Given LSGD + optional zones + wards + a target customer count, generate
# ONE draft route per vehicle class (2W / 4W / 6W). Customers are first
# bucketed by their own vehicle_access field (respecting the physical
# access constraints), then the remaining "any-vehicle" pool is spread
# across the classes to fill the requested stop counts. Nearest-neighbour
# ordering per bucket keeps the plan drivable.
#
# The endpoint is deliberately deterministic (no LLM) so the same inputs
# always yield the same plan — the "AI" label refers to the constraint-
# solving + spatial-clustering intelligence, not a language model.

class VehicleCaps(BaseModel):
    two_wheeler: int = Field(default=15, ge=1, le=100)
    four_wheeler: int = Field(default=30, ge=1, le=100)
    six_wheeler: int = Field(default=50, ge=1, le=100)


class AISuggestIn(BaseModel):
    lsgd_id: Optional[str] = None
    zone_ids: List[str] = Field(default_factory=list)
    ward_ids: List[str] = Field(default_factory=list)
    total_count: int = Field(default=30, ge=1, le=300)
    vehicle_caps: VehicleCaps = Field(default_factory=VehicleCaps)
    scheduled_date: str  # YYYY-MM-DD
    start: Point
    end: Optional[Point] = None
    engine: Literal["haversine", "google"] = "haversine"
    prioritize_open_sr: bool = True


# Map customer.vehicle_access → suggested vehicle bucket.
# 2_wheeler-only lanes need the smallest vehicle; 4_wheeler & up can also
# fit smaller vehicles. "any" is a wildcard — spread it to fill caps.
_VEH_BUCKETS = ("two_wheeler", "four_wheeler", "six_wheeler")


def _bucket_for_access(access) -> Optional[str]:
    # Iter 131 fix — production data may have `vehicle_access` as a bool
    # (legacy column reused), so guard against non-string values instead
    # of crashing with AttributeError on .lower().
    if not access or not isinstance(access, str):
        return None
    a = access.lower()
    if a == "2_wheeler":
        return "two_wheeler"
    if a in ("4_wheeler", "3_wheeler"):
        return "four_wheeler"
    if a == "6_wheeler_truck":
        return "six_wheeler"
    return None  # "any" or unknown → flex pool


@router.post("/routes/ai-suggest")
async def ai_suggest_routes(body: AISuggestIn,
                             user: dict = Depends(require_roles(*_MANAGE))):
    """Cluster eligible customers into per-vehicle routes and return a
    preview. Nothing is persisted here — the caller either accepts each
    route via /routes/jobs individually or uses /routes/ai-suggest/save
    to bulk-save them all as drafts.
    """
    tid = user["tenant_id"]

    # ---- Load candidate customers with the same query as /routes/all-customers
    q: dict = {"tenant_id": tid, "status": {"$in": ["active", "approved"]},
                "latitude": {"$ne": None}, "longitude": {"$ne": None}}
    if body.lsgd_id:
        q["lsgd_id"] = body.lsgd_id
    if body.zone_ids:
        q["zone_id"] = {"$in": body.zone_ids}
    if body.ward_ids:
        q["ward_id"] = {"$in": body.ward_ids}
    projection = {
        "_id": 0, "id": 1, "name": 1, "customer_code": 1, "phone": 1,
        "address": 1, "latitude": 1, "longitude": 1,
        "ward_id": 1, "zone_id": 1, "lsgd_id": 1,
        "vehicle_access": 1, "vehicle_type": 1,
    }
    rows = await db.customers.find(q, projection).to_list(5000)
    candidates: list[dict] = []
    for c in rows:
        lat, lng = c.get("latitude"), c.get("longitude")
        if lat is None or lng is None:
            continue
        try:
            lat, lng = float(lat), float(lng)
        except (TypeError, ValueError):
            continue
        if not (-90 <= lat <= 90) or not (-180 <= lng <= 180):
            continue
        if lat == 0 and lng == 0:
            continue
        c["lat"], c["lng"] = lat, lng
        candidates.append(c)

    # ---- Prioritize open-SR customers if requested
    if body.prioritize_open_sr and candidates:
        cust_ids = [c["id"] for c in candidates]
        open_srs: dict[str, dict] = {}
        async for sr in db.service_requests.find({
            "tenant_id": tid, "customer_id": {"$in": cust_ids},
            "status": {"$in": ["NEW", "QUOTED", "APPROVED",
                                 "SCHEDULED", "IN_PROGRESS"]},
        }, {"_id": 0, "customer_id": 1, "priority": 1}):
            open_srs[sr["customer_id"]] = sr
        rank = {"URGENT": 4, "HIGH": 3, "NORMAL": 2, "LOW": 1}
        candidates.sort(key=lambda c: rank.get(
            (open_srs.get(c["id"]) or {}).get("priority"), 0), reverse=True)

    # Trim to the target count
    candidates = candidates[:body.total_count]
    if not candidates:
        raise HTTPException(400, "No customers match the given filters.")

    # ---- Bucket by vehicle_access first
    buckets: dict[str, list] = {k: [] for k in _VEH_BUCKETS}
    flex: list = []
    for c in candidates:
        b = _bucket_for_access(c.get("vehicle_access"))
        if b:
            buckets[b].append(c)
        else:
            flex.append(c)

    caps = {"two_wheeler": body.vehicle_caps.two_wheeler,
             "four_wheeler": body.vehicle_caps.four_wheeler,
             "six_wheeler": body.vehicle_caps.six_wheeler}

    # ---- Fill remaining capacity from the flex pool
    for name in _VEH_BUCKETS:
        while flex and len(buckets[name]) < caps[name]:
            buckets[name].append(flex.pop(0))
    # Any leftover flex customers get appended to the largest bucket
    # (6W absorbs overflow).
    if flex:
        buckets["six_wheeler"].extend(flex)

    # ---- Trim to caps
    for name in _VEH_BUCKETS:
        buckets[name] = buckets[name][:caps[name]]

    # ---- Build per-bucket preview using the requested engine
    end = body.end or body.start
    suggestions: list[dict] = []
    for name in _VEH_BUCKETS:
        stops_pool = buckets[name]
        if not stops_pool:
            continue
        stops_for_engine = [
            {"customer_id": c["id"], "customer_name": c.get("name"),
              "customer_code": c.get("customer_code"),
              "customer_phone": c.get("phone"),
              "address": c.get("address") or "",
              "lat": c["lat"], "lng": c["lng"],
              "ward_id": c.get("ward_id"), "zone_id": c.get("zone_id"),
              "vehicle_access": c.get("vehicle_access"),
              "service_frequency": None}
            for c in stops_pool
        ]
        try:
            result = await _apply_engine(body.engine, body.start, end, stops_for_engine)
        except HTTPException as e:
            # Fallback to haversine if google is misconfigured.
            if body.engine == "google":
                result = await _apply_engine("haversine", body.start, end, stops_for_engine)
            else:
                raise e
        ordered = []
        for i, s in enumerate(result["ordered"], start=1):
            ordered.append({**s, "seq": i,
                              "map_url": _gmap_url(s["lat"], s["lng"]),
                              "nav_url": _nav_url(s["lat"], s["lng"]),
                              "status": "pending"})
        suggestions.append({
            "vehicle_class": name,
            "vehicle_class_label": name.replace("_", " ").title(),
            "cap": caps[name],
            "stop_count": len(ordered),
            "distance_km": result["distance_km"],
            "duration_min": result["duration_min"],
            "stops": ordered,
            "customer_ids": [s["customer_id"] for s in ordered],
        })

    return {
        "engine": body.engine,
        "scheduled_date": body.scheduled_date,
        "start": body.start.model_dump(),
        "end": end.model_dump(),
        "total_selected": len(candidates),
        "suggestions": suggestions,
        "filters": {
            "lsgd_id": body.lsgd_id, "zone_ids": body.zone_ids,
            "ward_ids": body.ward_ids,
        },
    }


class AIBulkSaveIn(BaseModel):
    scheduled_date: str
    start: Point
    end: Optional[Point] = None
    engine: Literal["haversine", "google"] = "haversine"
    filters: FilterIn
    routes: List[dict] = Field(min_length=1, max_length=6)
    sr_handling: Literal["none", "link_only", "link_and_generate"] = "link_only"


@router.post("/routes/ai-suggest/save")
async def ai_suggest_save(body: AIBulkSaveIn,
                            user: dict = Depends(require_roles(*_MANAGE))):
    """Save every suggested route as a draft route job. Assignment is
    still manual — the ops user picks staff+vehicle per class from the
    normal route detail page."""
    tid = user["tenant_id"]
    saved: list[dict] = []
    for r in body.routes:
        cids = r.get("customer_ids") or [s.get("customer_id") for s in r.get("stops", [])]
        cids = [c for c in cids if c]
        if not cids:
            continue
        job_body = RouteJobIn(
            name=r.get("name") or f"AI · {r.get('vehicle_class_label') or 'Route'} · {body.scheduled_date}",
            scheduled_date=body.scheduled_date,
            filters=body.filters,
            start=body.start,
            end=body.end,
            engine=body.engine,
            customer_ids=cids,
            sr_handling=body.sr_handling,
        )
        try:
            doc = await create_job(job_body, user)  # reuse the create path
            saved.append({
                "vehicle_class": r.get("vehicle_class"),
                "job_id": doc["id"],
                "job_no": doc["job_no"],
                "stop_count": doc.get("stop_count", len(doc.get("stops") or [])),
                "sr_summary": doc.get("sr_summary"),
            })
        except HTTPException as e:
            saved.append({"vehicle_class": r.get("vehicle_class"),
                           "error": e.detail, "status": e.status_code})
    return {"success": True, "saved": saved}
