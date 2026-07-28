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
    return doc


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
