"""Customer-made SR route planner: saved start points, road-optimized route,
bulk schedule / reschedule of selected SRs to one staff + one date."""
from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta
from typing import List, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, require_roles, audit, new_id, now_iso
from routing_service import OSRM_BASE
from service_requests_routes import (
    _MANAGE, ScheduleIn, RescheduleIn, ReassignIn, _create_task_for_request,
    schedule_request, reschedule_request, reassign_request,
)
from sr_inbox_routes import _extract_customer_location, _hydrate_missing_gps

router = APIRouter(tags=["sr-route-planner"])
log = logging.getLogger(__name__)
MANAGE = require_roles(*_MANAGE)
OPEN_STATES = ("NEW", "QUOTED", "APPROVED")
SCHEDULED_STATES = ("SCHEDULED", "IN_PROGRESS")


class Pt(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    label: Optional[str] = Field(default=None, max_length=120)


class DepotIn(Pt):
    name: str = Field(min_length=2, max_length=80)


class OptimizeIn(BaseModel):
    start: Pt
    sr_ids: List[str] = Field(min_length=1, max_length=60)
    start_time: str = Field(default="08:00", pattern=r"^\d{2}:\d{2}$")
    service_min: int = Field(default=15, ge=0, le=180)


class PlanScheduleIn(BaseModel):
    sr_ids: List[str] = Field(min_length=1, max_length=60)  # optimized order
    etas: List[Optional[str]] = Field(default_factory=list)
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    staff_id: str = Field(min_length=1)
    start: Optional[Pt] = None
    distance_km: Optional[float] = None
    duration_min: Optional[float] = None
    reason: Optional[str] = Field(default=None, max_length=500)


# ---------------- saved start points ----------------
@router.get("/operations/route-depots")
async def list_depots(user: dict = Depends(MANAGE)):
    saved = await db.route_depots.find({"tenant_id": user["tenant_id"], "deleted_at": None},
                                       {"_id": 0}).sort("name", 1).to_list(100)
    for d in saved:
        d["source"] = "saved"
    drops = []
    async for d in db.drop_locations.find({"tenant_id": user["tenant_id"]},
                                          {"_id": 0, "id": 1, "name": 1, "latitude": 1, "longitude": 1}).sort("name", 1):
        try:
            drops.append({"id": d["id"], "name": d.get("name") or "Drop location", "source": "drop",
                          "lat": float(d["latitude"]), "lng": float(d["longitude"])})
        except (KeyError, TypeError, ValueError):
            continue
    return saved + drops


@router.post("/operations/route-depots")
async def add_depot(body: DepotIn, user: dict = Depends(MANAGE)):
    doc = {"id": new_id(), "tenant_id": user["tenant_id"], "name": body.name.strip(),
           "lat": body.lat, "lng": body.lng, "created_by": user["id"], "created_at": now_iso(), "deleted_at": None}
    await db.route_depots.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.delete("/operations/route-depots/{did}")
async def delete_depot(did: str, user: dict = Depends(MANAGE)):
    r = await db.route_depots.update_one({"id": did, "tenant_id": user["tenant_id"], "deleted_at": None},
                                         {"$set": {"deleted_at": now_iso(), "deleted_by": user["id"]}})
    if not r.modified_count:
        raise HTTPException(404, "Saved location not found")
    return {"ok": True}


@router.get("/operations/sr-route/staff-location/{staff_id}")
async def staff_location(staff_id: str, user: dict = Depends(MANAGE)):
    t = await db.staff_tracking.find_one({"tenant_id": user["tenant_id"], "staff_id": staff_id},
                                         {"_id": 0, "latitude": 1, "longitude": 1, "updated_at": 1},
                                         sort=[("updated_at", -1)])
    if not t or t.get("latitude") is None:
        raise HTTPException(404, "No live location from this staff yet — ask them to open the staff app")
    return {"lat": float(t["latitude"]), "lng": float(t["longitude"]), "updated_at": t.get("updated_at")}


# ---------------- optimization ----------------
def _hav(a, b) -> float:
    lat1, lng1, lat2, lng2 = map(math.radians, [a[0], a[1], b[0], b[1]])
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def _open_path_order(start, pts: list) -> list:
    """Nearest-neighbour + 2-opt for an open path starting at `start`. Returns indexes into pts."""
    rem, cur, order = list(range(len(pts))), start, []
    while rem:
        nxt = min(rem, key=lambda i: _hav(cur, pts[i]))
        order.append(nxt)
        rem.remove(nxt)
        cur = pts[nxt]
    node = lambda k: start if k < 0 else pts[order[k]]  # noqa: E731
    improved = True
    while improved:
        improved = False
        for i in range(len(order) - 1):
            for j in range(i + 1, len(order)):
                a, b = node(i - 1), node(i)
                c, d = node(j), (pts[order[j + 1]] if j + 1 < len(order) else None)
                old = _hav(a, b) + (_hav(c, d) if d else 0)
                new = _hav(a, c) + (_hav(b, d) if d else 0)
                if new < old - 1e-9:
                    order[i:j + 1] = reversed(order[i:j + 1])
                    improved = True
    return order


async def _osrm(path: str, params: dict) -> Optional[dict]:
    try:
        async with httpx.AsyncClient(timeout=15) as hx:
            r = await hx.get(f"{OSRM_BASE}/{path}", params=params)
        r.raise_for_status()
        data = r.json()
        return data if data.get("code") == "Ok" else None
    except Exception as e:  # noqa: BLE001
        log.warning("OSRM %s failed: %s", path.split("/")[0], e)
        return None


async def _road_plan(start, pts: list):
    """Returns (order, legs[(km,min)], geometry[[lat,lng]], source)."""
    coords = ";".join(f"{p[1]},{p[0]}" for p in [start, *pts])
    geo = {"overview": "full", "geometries": "geojson"}
    trip = await _osrm(f"trip/v1/driving/{coords}",
                       {"source": "first", "destination": "any", "roundtrip": "false", **geo})
    if trip and trip.get("trips"):
        wps = trip["waypoints"]
        order = sorted(range(len(pts)), key=lambda i: wps[i + 1]["waypoint_index"])
        t = trip["trips"][0]
        legs = [(lg["distance"] / 1000, lg["duration"] / 60) for lg in t["legs"]]
        return order, legs, [[c[1], c[0]] for c in t["geometry"]["coordinates"]], "road"
    order = _open_path_order(start, pts)
    seq = [start, *[pts[i] for i in order]]
    coords = ";".join(f"{p[1]},{p[0]}" for p in seq)
    route = await _osrm(f"route/v1/driving/{coords}", geo)
    if route and route.get("routes"):
        r0 = route["routes"][0]
        legs = [(lg["distance"] / 1000, lg["duration"] / 60) for lg in r0["legs"]]
        return order, legs, [[c[1], c[0]] for c in r0["geometry"]["coordinates"]], "road"
    legs = []
    for a, b in zip(seq, seq[1:]):
        km = _hav(a, b) * 1.3
        legs.append((km, km / 25 * 60))
    return order, legs, [list(p) for p in seq], "straight_line"


def _cust_loc(c: dict) -> Optional[dict]:
    loc = _extract_customer_location(c)
    if loc:
        return loc
    try:
        lat, lng = float(c.get("latitude")), float(c.get("longitude"))
        return None if abs(lat) < 1 and abs(lng) < 1 else {"lat": lat, "lng": lng}
    except (TypeError, ValueError):
        return None


async def _load_srs(tid: str, ids: List[str]) -> tuple[list, list]:
    srs = await db.service_requests.find(
        {"tenant_id": tid, "id": {"$in": ids}, "deleted_at": {"$in": [None, ""]}},
        {"_id": 0, "id": 1, "request_no": 1, "customer_id": 1, "customer_name": 1, "customer_phone": 1,
         "status": 1, "scheduled_date": 1, "scheduled_slot": 1, "assigned_staff_id": 1,
         "assigned_staff_name": 1, "service_category": 1, "priority": 1}).to_list(len(ids))
    cids = list({s["customer_id"] for s in srs if s.get("customer_id")})
    cmap = {c["id"]: c async for c in db.customers.find(
        {"tenant_id": tid, "id": {"$in": cids}},
        {"_id": 0, "id": 1, "name": 1, "address": 1, "house_name": 1, "landmark": 1, "latitude": 1,
         "longitude": 1, "location": 1, "lat": 1, "lng": 1, "last_location": 1, "home_location": 1,
         "pickup_location": 1, "gps": 1})}
    await _hydrate_missing_gps(cids, tid, cmap)
    ok, skipped = [], []
    for s in sorted(srs, key=lambda x: ids.index(x["id"])):
        c = cmap.get(s.get("customer_id")) or {}
        loc = _cust_loc(c)
        s["address"] = c.get("address") or ", ".join(x for x in (c.get("house_name"), c.get("landmark")) if x)
        s["customer_name"] = s.get("customer_name") or c.get("name")
        (ok if loc else skipped).append({**s, **(loc or {})})
    return ok, skipped


def _clock(start_time: str, minutes: float) -> str:
    t = datetime.strptime(start_time, "%H:%M") + timedelta(minutes=round(minutes))
    return t.strftime("%H:%M")


@router.post("/operations/sr-route/optimize")
async def optimize(body: OptimizeIn, user: dict = Depends(MANAGE)):
    stops, skipped = await _load_srs(user["tenant_id"], body.sr_ids)
    if not stops:
        raise HTTPException(400, "None of the selected requests has a customer location")
    start = (body.start.lat, body.start.lng)
    order, legs, geometry, source = await _road_plan(start, [(s["lat"], s["lng"]) for s in stops])
    out, elapsed, km_total = [], 0.0, 0.0
    for seq, (i, (km, mins)) in enumerate(zip(order, legs), start=1):
        elapsed += mins
        km_total += km
        out.append({**stops[i], "seq": seq, "leg_km": round(km, 2), "leg_min": round(mins, 1),
                    "eta": _clock(body.start_time, elapsed)})
        elapsed += body.service_min
    return {"stops": out, "skipped": [{"id": s["id"], "request_no": s.get("request_no"),
                                       "customer_name": s.get("customer_name")} for s in skipped],
            "distance_km": round(km_total, 2), "duration_min": round(sum(m for _, m in legs), 1),
            "finish_eta": _clock(body.start_time, elapsed), "source": source,
            "geometry": geometry[::max(1, len(geometry) // 1500)] + geometry[-1:],
            "start": body.start.model_dump()}


# ---------------- bulk schedule / reschedule ----------------
async def _popup(tid: str, sr: dict, date: str, eta: Optional[str], staff_name: str, resched: bool):
    if not sr.get("customer_id"):
        return
    when = datetime.strptime(date, "%Y-%m-%d").strftime("%d-%m-%Y") + (f" around {eta}" if eta else "")
    await db.customer_popups.update_many(
        {"tenant_id": tid, "customer_id": sr["customer_id"], "kind": "sr_scheduled",
         "service_request_id": sr["id"], "dismissed_at": None}, {"$set": {"dismissed_at": now_iso()}})
    await db.customer_popups.insert_one({
        "id": new_id(), "tenant_id": tid, "customer_id": sr["customer_id"], "kind": "sr_scheduled",
        "service_request_id": sr["id"],
        "title": "Pickup rescheduled" if resched else "Pickup scheduled",
        "body": f"Your request {sr.get('request_no') or ''} is {'now ' if resched else ''}scheduled for {when}. "
                f"{staff_name} will visit you.",
        "date": date, "eta": eta, "created_at": now_iso(), "seen_at": None, "dismissed_at": None})


@router.post("/operations/sr-route/schedule")
async def schedule_plan(body: PlanScheduleIn, user: dict = Depends(MANAGE)):
    tid = user["tenant_id"]
    staff = await db.field_staff.find_one({"id": body.staff_id, "tenant_id": tid}, {"_id": 0, "name": 1})
    if not staff:
        raise HTTPException(404, "Field staff not found")
    srs = {s["id"]: s for s in await db.service_requests.find(
        {"tenant_id": tid, "id": {"$in": body.sr_ids}, "deleted_at": {"$in": [None, ""]}},
        {"_id": 0}).to_list(len(body.sr_ids))}
    needs_reason = [s for s in srs.values() if s.get("status") in SCHEDULED_STATES]
    reason = (body.reason or "").strip()
    if needs_reason and len(reason) < 3:
        raise HTTPException(400, "A reason is required to reschedule requests that are already scheduled")
    plan_id = new_id()
    results = []
    for seq, rid in enumerate(body.sr_ids, start=1):
        sr = srs.get(rid)
        eta = body.etas[seq - 1] if seq - 1 < len(body.etas) else None
        res = {"id": rid, "request_no": (sr or {}).get("request_no"), "seq": seq}
        try:
            if not sr:
                raise HTTPException(404, "Request not found")
            st = sr.get("status")
            if st in OPEN_STATES:
                await schedule_request(rid, ScheduleIn(scheduled_date=body.date, scheduled_slot=eta,
                                                       assigned_staff_id=body.staff_id, auto_create_task=True), user)
                res["action"] = "scheduled"
            elif st in SCHEDULED_STATES:
                await reschedule_request(rid, RescheduleIn(new_date=body.date, new_slot=eta, reason=reason,
                                                           notify_customer=False, notify_staff=True), user)
                if sr.get("assigned_staff_id") != body.staff_id:
                    await reassign_request(rid, ReassignIn(assigned_staff_id=body.staff_id, reason=reason), user)
                if not await db.tasks.count_documents({"tenant_id": tid, "service_request_id": rid,
                                                        "status": {"$in": ["pending", "in_progress"]}}):
                    fresh = await db.service_requests.find_one({"id": rid}, {"_id": 0})
                    task_id = await _create_task_for_request(tid, fresh, ScheduleIn(
                        scheduled_date=body.date, scheduled_slot=eta, assigned_staff_id=body.staff_id,
                        auto_create_task=True), user)
                    await db.service_requests.update_one({"id": rid}, {"$set": {"task_id": task_id}})
                res["action"] = "rescheduled"
            else:
                raise HTTPException(400, f"Cannot schedule a {st} request")
            await db.service_requests.update_one({"id": rid}, {"$set": {
                "route_plan_id": plan_id, "route_seq": seq, "route_eta": eta}})
            await db.tasks.update_many({"tenant_id": tid, "service_request_id": rid,
                                        "status": {"$in": ["pending", "in_progress"]}},
                                       {"$set": {"sequence": seq}})
            await _popup(tid, sr, body.date, eta, staff["name"], res["action"] == "rescheduled")
            res["ok"] = True
        except HTTPException as e:
            res.update(ok=False, error=str(e.detail))
        results.append(res)
    done = [r["id"] for r in results if r.get("ok")]
    await db.sr_route_plans.insert_one({
        "id": plan_id, "tenant_id": tid, "date": body.date, "staff_id": body.staff_id,
        "staff_name": staff["name"], "start": body.start.model_dump() if body.start else None, "sr_ids": done,
        "etas": body.etas, "distance_km": body.distance_km, "duration_min": body.duration_min,
        "reason": reason or None, "created_by": user["id"], "created_at": now_iso()})
    await audit(tid, user["id"], "service_request.route_plan", plan_id,
                meta={"date": body.date, "staff": body.staff_id, "count": len(done)})
    return {"plan_id": plan_id, "ok_count": len(done), "failed": [r for r in results if not r.get("ok")],
            "results": results}


class BulkActionIn(BaseModel):
    action: str = Field(pattern=r"^(schedule|reschedule|assign|reassign)$")
    sr_ids: List[str] = Field(min_length=1, max_length=200)
    date: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    slot: Optional[str] = Field(default=None, max_length=40)
    staff_id: Optional[str] = None
    reason: Optional[str] = Field(default=None, max_length=500)
    etas: List[Optional[str]] = Field(default_factory=list)


@router.post("/operations/sr-route/bulk-action")
async def bulk_action(body: BulkActionIn, user: dict = Depends(MANAGE)):
    """Schedule / reschedule / assign / reassign many SRs; returns per-row results with skip reasons."""
    tid = user["tenant_id"]
    reason = (body.reason or "").strip()
    if body.action in ("schedule", "reschedule", "assign") and not body.date:
        raise HTTPException(400, "Choose a date")
    if body.action in ("assign", "reassign") and not body.staff_id:
        raise HTTPException(400, "Choose the field staff")
    if body.action in ("reschedule", "reassign") and len(reason) < 3:
        raise HTTPException(400, "Enter a reason (at least 3 characters)")
    srs = {s["id"]: s for s in await db.service_requests.find(
        {"tenant_id": tid, "id": {"$in": body.sr_ids}, "deleted_at": {"$in": [None, ""]}},
        {"_id": 0}).to_list(len(body.sr_ids))}
    eligible, skipped = [], []
    for rid in body.sr_ids:
        sr = srs.get(rid)
        st = (sr or {}).get("status")
        why = None
        if not sr:
            why = "not found"
        elif st not in OPEN_STATES + SCHEDULED_STATES:
            why = (st or "unknown").lower().replace("_", " ")
        elif body.action == "schedule" and st not in OPEN_STATES:
            why = "already scheduled — use Reschedule"
        elif body.action in ("reschedule", "reassign") and st not in SCHEDULED_STATES:
            why = "not scheduled yet — use Schedule or Assign"
        elif body.action == "reassign" and sr.get("assigned_staff_id") == body.staff_id:
            why = "already assigned to this staff"
        if why:
            skipped.append({"id": rid, "request_no": (sr or {}).get("request_no"), "reason": why})
        else:
            eligible.append(rid)
    if body.action == "assign" and eligible:
        if any(srs[r].get("status") in SCHEDULED_STATES for r in eligible) and len(reason) < 3:
            reason = "Assigned from Map & route"
        etas = body.etas if len(body.etas) == len(body.sr_ids) else []
        eta_by = dict(zip(body.sr_ids, etas)) if etas else {}
        res = await schedule_plan(PlanScheduleIn(
            sr_ids=eligible[:60], etas=[eta_by.get(r) or body.slot for r in eligible[:60]],
            date=body.date, staff_id=body.staff_id, reason=reason), user)
        for r in eligible[60:]:
            skipped.append({"id": r, "request_no": srs[r].get("request_no"), "reason": "over 60 per route"})
        for f in res["failed"]:
            skipped.append({"id": f["id"], "request_no": f.get("request_no"), "reason": f.get("error")})
        return {"action": body.action, "ok_count": res["ok_count"], "skipped": skipped}
    ok = 0
    for rid in eligible:
        try:
            if body.action == "schedule":
                await schedule_request(rid, ScheduleIn(scheduled_date=body.date, scheduled_slot=body.slot), user)
            elif body.action == "reschedule":
                await reschedule_request(rid, RescheduleIn(new_date=body.date,
                                                           new_slot=body.slot or srs[rid].get("scheduled_slot"),
                                                           reason=reason, notify_customer=True, notify_staff=True), user)
            else:
                await reassign_request(rid, ReassignIn(assigned_staff_id=body.staff_id, reason=reason), user)
                if body.date and body.date != srs[rid].get("scheduled_date"):
                    await reschedule_request(rid, RescheduleIn(new_date=body.date, new_slot=body.slot, reason=reason,
                                                               notify_customer=True, notify_staff=True), user)
                if not await db.tasks.count_documents({"tenant_id": tid, "service_request_id": rid,
                                                        "status": {"$in": ["pending", "in_progress"]}}):
                    fresh = await db.service_requests.find_one({"id": rid, "tenant_id": tid}, {"_id": 0})
                    task_id = await _create_task_for_request(tid, fresh, ScheduleIn(
                        scheduled_date=fresh.get("scheduled_date") or body.date,
                        scheduled_slot=fresh.get("scheduled_slot"), assigned_staff_id=body.staff_id,
                        auto_create_task=True), user)
                    await db.service_requests.update_one({"id": rid, "tenant_id": tid}, {"$set": {"task_id": task_id}})
            ok += 1
        except HTTPException as e:
            skipped.append({"id": rid, "request_no": srs[rid].get("request_no"), "reason": str(e.detail)})
    await audit(tid, user["id"], f"service_request.bulk_{body.action}", "",
                meta={"count": ok, "skipped": len(skipped), "date": body.date, "staff": body.staff_id})
    return {"action": body.action, "ok_count": ok, "skipped": skipped}
