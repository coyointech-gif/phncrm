"""Iter 165 — Operations · Field/Office Staff Assignment Matrix.

Persistent assignment model:
  customers.responsible_field_staff_id / name
  customers.responsible_office_staff_id / name
  customers.assigned_vehicle_id / no
  customers.service_days: ["mon","tue",...]

Temporary overrides live in `customer_assignments_temp` and take
precedence over the permanent fields for the covered service date.
A daily 00:05 sweep marks past overrides as expired.

Every change lands in `assignment_history` for the audit trail.
"""
from __future__ import annotations
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional, List, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import (db, new_id, now_iso, get_current_user, require_roles,
                    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR,
                    ROLE_OFFICE, ROLE_OFFICE_NEW)
from routing_service import road_route, haversine_km

log = logging.getLogger("rescigo.assignments")
router = APIRouter(tags=["assignments"])

OPS_ROLES = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
              ROLE_COORDINATOR, ROLE_OFFICE, ROLE_OFFICE_NEW)

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


# ─── Pydantic ────────────────────────────────────────────────────
class BulkAssignIn(BaseModel):
    customer_ids: List[str] = Field(min_length=1)
    responsible_field_staff_id: Optional[str] = None
    responsible_office_staff_id: Optional[str] = None
    assigned_vehicle_id: Optional[str] = None
    service_days: List[str] = []   # subset of DAYS
    reason: Optional[str] = None


class ReassignIn(BaseModel):
    customer_id: str
    kind: Literal["temporary", "permanent"]
    responsible_field_staff_id: Optional[str] = None
    responsible_office_staff_id: Optional[str] = None
    service_request_id: Optional[str] = None
    apply_date: Optional[str] = None  # YYYY-MM-DD, required for temp
    reason: str = Field(min_length=3)


class BuildRouteIn(BaseModel):
    field_staff_id: Optional[str] = None
    vehicle_id: Optional[str] = None
    day_of_week: Optional[str] = None
    date: str  # target date YYYY-MM-DD
    customer_ids: List[str] = Field(min_length=1)  # customer picks after uncheck
    # Iter 167 — also create Service Requests for every picked
    # customer so the field agent's queue reflects real SRs, not
    # just anonymous "visit tasks".
    create_service_requests: bool = False
    sr_category: Optional[str] = "route_visit"
    # Iter 168 — start location for the nearest-neighbour anchor.
    # If start_lat + start_lng are provided, they win over the field
    # staff's last GPS ping. `start_label` is stored on each task/SR
    # so the field agent sees "starts from Aluva godown" etc.
    start_lat: Optional[float] = None
    start_lng: Optional[float] = None
    start_label: Optional[str] = None


# ─── Helpers ─────────────────────────────────────────────────────
async def _log_history(tid: str, customer_id: str, actor: dict,
                        kind: str, before: dict, after: dict,
                        reason: str = None, sr_id: str = None,
                        apply_date: str = None):
    await db.assignment_history.insert_one({
        "id": new_id(), "tenant_id": tid,
        "customer_id": customer_id,
        "kind": kind,  # bulk_assign · permanent · temporary · temp_expired
        "before": before, "after": after,
        "reason": reason,
        "service_request_id": sr_id,
        "apply_date": apply_date,
        "changed_by": actor.get("id"),
        "changed_by_name": actor.get("name") or actor.get("email"),
        "ts": now_iso(),
    })


async def _snapshot_customer(cust: dict) -> dict:
    return {
        "field_staff_id": cust.get("responsible_field_staff_id"),
        "field_staff_name": cust.get("responsible_field_staff_name"),
        "office_staff_id": cust.get("responsible_office_staff_id"),
        "office_staff_name": cust.get("responsible_office_staff_name"),
        "vehicle_id": cust.get("assigned_vehicle_id"),
        "vehicle_no": cust.get("assigned_vehicle_no"),
        "service_days": cust.get("service_days") or [],
    }


# ─── Bulk assign ─────────────────────────────────────────────────
@router.post("/operations/assignments/bulk")
async def bulk_assign(body: BulkAssignIn,
                        user: dict = Depends(require_roles(*OPS_ROLES))):
    tid = user["tenant_id"]
    for d in body.service_days:
        if d not in DAYS:
            raise HTTPException(422, f"Invalid day: {d}")
    # Fetch names of staff/vehicle for denormalised storage.
    field_name = office_name = vehicle_no = None
    if body.responsible_field_staff_id:
        s = await db.field_staff.find_one(
            {"id": body.responsible_field_staff_id, "tenant_id": tid},
            {"_id": 0, "name": 1})
        if not s: raise HTTPException(404, "Field staff not found")
        field_name = s.get("name")
    if body.responsible_office_staff_id:
        s = await db.users.find_one(
            {"id": body.responsible_office_staff_id, "tenant_id": tid},
            {"_id": 0, "name": 1, "email": 1})
        if not s: raise HTTPException(404, "Office staff not found")
        office_name = s.get("name") or s.get("email")
    if body.assigned_vehicle_id:
        v = await db.vehicles.find_one(
            {"id": body.assigned_vehicle_id, "tenant_id": tid},
            {"_id": 0, "vehicle_no": 1, "registration_no": 1, "number": 1})
        if not v: raise HTTPException(404, "Vehicle not found")
        vehicle_no = v.get("vehicle_no") or v.get("registration_no") or v.get("number")

    # Build the $set dict — only include fields the caller actually
    # supplied so ops can bulk-set vehicle without wiping staff.
    set_doc = {"updated_at": now_iso()}
    if body.responsible_field_staff_id is not None:
        set_doc["responsible_field_staff_id"] = body.responsible_field_staff_id
        set_doc["responsible_field_staff_name"] = field_name
    if body.responsible_office_staff_id is not None:
        set_doc["responsible_office_staff_id"] = body.responsible_office_staff_id
        set_doc["responsible_office_staff_name"] = office_name
    if body.assigned_vehicle_id is not None:
        set_doc["assigned_vehicle_id"] = body.assigned_vehicle_id
        set_doc["assigned_vehicle_no"] = vehicle_no
    if body.service_days:
        set_doc["service_days"] = body.service_days

    # Snapshot BEFORE, write, then log.
    befores = {}
    async for c in db.customers.find(
        {"tenant_id": tid, "id": {"$in": body.customer_ids}},
        {"_id": 0, "id": 1, "responsible_field_staff_id": 1,
          "responsible_field_staff_name": 1,
          "responsible_office_staff_id": 1,
          "responsible_office_staff_name": 1,
          "assigned_vehicle_id": 1, "assigned_vehicle_no": 1,
          "service_days": 1},
    ):
        befores[c["id"]] = await _snapshot_customer(c)
    result = await db.customers.update_many(
        {"tenant_id": tid, "id": {"$in": body.customer_ids}},
        {"$set": set_doc},
    )
    # History rows (fire-and-forget style — one per customer).
    after = {
        "field_staff_id": body.responsible_field_staff_id,
        "field_staff_name": field_name,
        "office_staff_id": body.responsible_office_staff_id,
        "office_staff_name": office_name,
        "vehicle_id": body.assigned_vehicle_id,
        "vehicle_no": vehicle_no,
        "service_days": body.service_days,
    }
    for cid, before in befores.items():
        await _log_history(tid, cid, user, "bulk_assign", before, after,
                             reason=body.reason)
    return {"updated": result.modified_count, "customer_count": len(body.customer_ids)}


# ─── Matrix / filter list ────────────────────────────────────────
@router.get("/operations/assignments/matrix")
async def matrix(
    district_id: Optional[str] = None,
    lsgd_id: Optional[str] = None,
    ward_id: Optional[str] = None,
    health_zone_id: Optional[str] = None,
    field_staff_id: Optional[str] = None,
    office_staff_id: Optional[str] = None,
    vehicle_id: Optional[str] = None,
    day: Optional[str] = None,
    unassigned: bool = False,
    q: Optional[str] = None,
    limit: int = 5000,
    user: dict = Depends(require_roles(*OPS_ROLES)),
):
    tid = user["tenant_id"]
    # Iter 175 — cap raised from 500 → 5000 (max 20 000) so the
    # Assign-Staff module shows every registered customer instead of
    # silently truncating. `q` search / district / LSGD / ward filters
    # already keep result sets modest.
    limit = min(max(int(limit), 1), 20000)
    query: dict = {"tenant_id": tid}
    if district_id:      query["district_id"] = district_id
    if lsgd_id:          query["lsgd_id"] = lsgd_id
    if ward_id:          query["ward_id"] = ward_id
    if health_zone_id:   query["health_zone_id"] = health_zone_id
    if field_staff_id:   query["responsible_field_staff_id"] = field_staff_id
    if office_staff_id:  query["responsible_office_staff_id"] = office_staff_id
    if vehicle_id:       query["assigned_vehicle_id"] = vehicle_id
    if day:              query["service_days"] = day
    if unassigned:
        query["$or"] = [
            {"responsible_field_staff_id": {"$in": [None, ""]}},
            {"responsible_field_staff_id": {"$exists": False}},
        ]
    if q and q.strip():
        # Iter 167 — customer search across name / phone / code. Uses a
        # case-insensitive regex prefix so typing 3 chars is fast.
        import re
        rx = re.compile(re.escape(q.strip()), re.IGNORECASE)
        query["$and"] = query.get("$and", []) + [{"$or": [
            {"name": rx}, {"phone": rx},
            {"customer_code": rx}, {"code": rx},
        ]}]
    rows = await db.customers.find(
        query,
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1,
          "priority_tier": 1, "district_id": 1, "lsgd_id": 1, "ward_id": 1,
          "health_zone_id": 1, "responsible_field_staff_id": 1,
          "responsible_field_staff_name": 1, "responsible_office_staff_id": 1,
          "responsible_office_staff_name": 1, "assigned_vehicle_id": 1,
          "assigned_vehicle_no": 1, "service_days": 1, "location": 1,
          "last_location": 1, "lat": 1, "lng": 1},
    ).limit(limit).to_list(limit)
    return {"count": len(rows), "customers": rows, "limit": limit}


# ─── Summary counts ──────────────────────────────────────────────
@router.get("/operations/assignments/summary")
async def summary(user: dict = Depends(require_roles(*OPS_ROLES))):
    tid = user["tenant_id"]
    per_field: dict = {}
    per_office: dict = {}
    per_vehicle: dict = {}
    per_day: dict = {d: 0 for d in DAYS}
    unassigned = 0
    async for row in db.customers.find(
        {"tenant_id": tid},
        {"_id": 0, "responsible_field_staff_id": 1,
          "responsible_field_staff_name": 1,
          "responsible_office_staff_id": 1,
          "responsible_office_staff_name": 1,
          "assigned_vehicle_id": 1, "assigned_vehicle_no": 1,
          "service_days": 1},
    ):
        fsid = row.get("responsible_field_staff_id")
        if fsid:
            e = per_field.setdefault(fsid, {"id": fsid, "name": row.get("responsible_field_staff_name") or fsid, "count": 0})
            e["count"] += 1
        else:
            unassigned += 1
        osid = row.get("responsible_office_staff_id")
        if osid:
            e = per_office.setdefault(osid, {"id": osid, "name": row.get("responsible_office_staff_name") or osid, "count": 0})
            e["count"] += 1
        vid = row.get("assigned_vehicle_id")
        if vid:
            e = per_vehicle.setdefault(vid, {"id": vid, "no": row.get("assigned_vehicle_no") or vid, "count": 0})
            e["count"] += 1
        for d in (row.get("service_days") or []):
            if d in per_day:
                per_day[d] += 1
    return {
        "per_field_staff": sorted(per_field.values(), key=lambda x: -x["count"]),
        "per_office_staff": sorted(per_office.values(), key=lambda x: -x["count"]),
        "per_vehicle": sorted(per_vehicle.values(), key=lambda x: -x["count"]),
        "per_day": [{"day": d, "count": per_day[d]} for d in DAYS],
        "unassigned": unassigned,
    }


# ─── Effective assignment (with temp override) ───────────────────
@router.get("/operations/assignments/effective/{cid}")
async def effective_assignment(
    cid: str,
    date: Optional[str] = None,
    user: dict = Depends(require_roles(*OPS_ROLES)),
):
    tid = user["tenant_id"]
    cust = await db.customers.find_one(
        {"id": cid, "tenant_id": tid}, {"_id": 0})
    if not cust:
        raise HTTPException(404, "Customer not found")
    target = date or datetime.now(timezone.utc).date().isoformat()
    # Look for an active temp override for this date
    temp = await db.customer_assignments_temp.find_one({
        "tenant_id": tid, "customer_id": cid,
        "apply_date": target, "status": "active",
    }, {"_id": 0})
    permanent = {
        "field_staff_id": cust.get("responsible_field_staff_id"),
        "field_staff_name": cust.get("responsible_field_staff_name"),
        "office_staff_id": cust.get("responsible_office_staff_id"),
        "office_staff_name": cust.get("responsible_office_staff_name"),
    }
    if temp:
        return {
            "customer_id": cid, "date": target,
            "permanent": permanent,
            "override": {
                "field_staff_id": temp.get("field_staff_id") or permanent["field_staff_id"],
                "field_staff_name": temp.get("field_staff_name") or permanent["field_staff_name"],
                "office_staff_id": temp.get("office_staff_id") or permanent["office_staff_id"],
                "office_staff_name": temp.get("office_staff_name") or permanent["office_staff_name"],
                "reason": temp.get("reason"),
                "service_request_id": temp.get("service_request_id"),
            },
            "effective_kind": "temporary",
        }
    return {
        "customer_id": cid, "date": target,
        "permanent": permanent,
        "override": None,
        "effective_kind": "permanent",
    }


# ─── Reassign (temp / permanent) ─────────────────────────────────
@router.post("/operations/assignments/reassign")
async def reassign(body: ReassignIn,
                     user: dict = Depends(require_roles(*OPS_ROLES))):
    tid = user["tenant_id"]
    cust = await db.customers.find_one(
        {"id": body.customer_id, "tenant_id": tid}, {"_id": 0})
    if not cust:
        raise HTTPException(404, "Customer not found")
    if not body.responsible_field_staff_id and not body.responsible_office_staff_id:
        raise HTTPException(422, "At least one of field/office staff must change")
    # Resolve names
    fname = oname = None
    if body.responsible_field_staff_id:
        s = await db.field_staff.find_one(
            {"id": body.responsible_field_staff_id, "tenant_id": tid},
            {"_id": 0, "name": 1})
        if not s: raise HTTPException(404, "Field staff not found")
        fname = s.get("name")
    if body.responsible_office_staff_id:
        s = await db.users.find_one(
            {"id": body.responsible_office_staff_id, "tenant_id": tid},
            {"_id": 0, "name": 1, "email": 1})
        if not s: raise HTTPException(404, "Office staff not found")
        oname = s.get("name") or s.get("email")
    before = await _snapshot_customer(cust)
    if body.kind == "temporary":
        if not body.apply_date:
            raise HTTPException(422, "apply_date required for temporary reassignment")
        doc = {
            "id": new_id(), "tenant_id": tid, "customer_id": body.customer_id,
            "apply_date": body.apply_date, "status": "active",
            "field_staff_id": body.responsible_field_staff_id,
            "field_staff_name": fname,
            "office_staff_id": body.responsible_office_staff_id,
            "office_staff_name": oname,
            "service_request_id": body.service_request_id,
            "reason": body.reason,
            "created_by": user["id"], "created_by_name": user.get("name") or user.get("email"),
            "created_at": now_iso(),
        }
        await db.customer_assignments_temp.insert_one(doc)
        await _log_history(tid, body.customer_id, user, "temporary",
                             before, {
                                 "field_staff_id": doc["field_staff_id"],
                                 "field_staff_name": doc["field_staff_name"],
                                 "office_staff_id": doc["office_staff_id"],
                                 "office_staff_name": doc["office_staff_name"],
                             },
                             reason=body.reason,
                             sr_id=body.service_request_id,
                             apply_date=body.apply_date)
        return {"ok": True, "kind": "temporary", "id": doc["id"]}
    # Permanent
    set_doc = {"updated_at": now_iso()}
    if body.responsible_field_staff_id:
        set_doc["responsible_field_staff_id"] = body.responsible_field_staff_id
        set_doc["responsible_field_staff_name"] = fname
    if body.responsible_office_staff_id:
        set_doc["responsible_office_staff_id"] = body.responsible_office_staff_id
        set_doc["responsible_office_staff_name"] = oname
    await db.customers.update_one(
        {"id": body.customer_id, "tenant_id": tid}, {"$set": set_doc})
    after = {
        "field_staff_id": set_doc.get("responsible_field_staff_id") or before["field_staff_id"],
        "field_staff_name": set_doc.get("responsible_field_staff_name") or before["field_staff_name"],
        "office_staff_id": set_doc.get("responsible_office_staff_id") or before["office_staff_id"],
        "office_staff_name": set_doc.get("responsible_office_staff_name") or before["office_staff_name"],
        "vehicle_id": before["vehicle_id"], "vehicle_no": before["vehicle_no"],
        "service_days": before["service_days"],
    }
    await _log_history(tid, body.customer_id, user, "permanent", before, after,
                         reason=body.reason)
    return {"ok": True, "kind": "permanent"}


# ─── Assignment history ──────────────────────────────────────────
@router.get("/operations/assignments/history/{cid}")
async def history(cid: str,
                    user: dict = Depends(require_roles(*OPS_ROLES))):
    tid = user["tenant_id"]
    rows = await db.assignment_history.find(
        {"tenant_id": tid, "customer_id": cid},
        {"_id": 0},
    ).sort("ts", -1).limit(200).to_list(200)
    return {"count": len(rows), "history": rows}


# ─── Route builder: optimize + create tasks ──────────────────────
def _cust_coords(c: dict):
    ll = c.get("last_location") or c.get("location") or {}
    lat = ll.get("lat") or ll.get("latitude") or c.get("lat")
    lng = ll.get("lng") or ll.get("longitude") or c.get("lng")
    try:
        return float(lat), float(lng)
    except (TypeError, ValueError):
        return None


@router.post("/operations/assignments/build-route")
async def build_route(body: BuildRouteIn,
                        user: dict = Depends(require_roles(*OPS_ROLES))):
    """Build an optimized daily route from the picked customers,
    create field-staff tasks in the correct sequence."""
    tid = user["tenant_id"]
    # Iter 167 — the task/SR insertion block below runs only when
    # `field_staff_id` is set. Fail loudly instead of silently ignoring
    # `create_service_requests=true` so the operator knows nothing was
    # actually created.
    if body.create_service_requests and not body.field_staff_id:
        raise HTTPException(
            422,
            "Pick a field staff before creating SRs — SRs are tied to the assigned agent.",
        )
    custs = await db.customers.find(
        {"tenant_id": tid, "id": {"$in": body.customer_ids}},
        {"_id": 0},
    ).to_list(500)
    if not custs:
        raise HTTPException(404, "No customers found")
    # Nearest-neighbour sequence anchored at (in this order):
    #   1. explicit start_lat/start_lng from the caller (godown pin,
    #      browser GPS, or manual lat/lng),
    #   2. the field-staff's last known GPS ping,
    #   3. the first customer.
    start = None
    if body.start_lat is not None and body.start_lng is not None:
        try:
            start = (float(body.start_lat), float(body.start_lng))
        except Exception:
            start = None
    if start is None and body.field_staff_id:
        tr = await db.staff_tracking.find_one(
            {"tenant_id": tid, "staff_id": body.field_staff_id},
            {"_id": 0, "latitude": 1, "longitude": 1})
        if tr:
            try: start = (float(tr["latitude"]), float(tr["longitude"]))
            except Exception: pass
    if start is None:
        c0 = _cust_coords(custs[0])
        start = c0 or (0, 0)
    remaining = list(custs)
    ordered = []
    cur = start
    while remaining:
        best_i, best_d = None, None
        for i, c in enumerate(remaining):
            co = _cust_coords(c)
            if not co:
                continue
            d = haversine_km(cur[0], cur[1], co[0], co[1])
            if best_d is None or d < best_d:
                best_d, best_i = d, i
        if best_i is None:
            # No coords for any remaining — append as-is at end
            ordered.extend(remaining)
            break
        picked = remaining.pop(best_i)
        ordered.append(picked)
        pc = _cust_coords(picked)
        if pc: cur = pc
    # Total road km via chained road_route pairs — one call per hop.
    # Iter 166 — surface `total_traffic_min` when the provider (Google)
    # returns a live-traffic ETA; falls back gracefully to free-flow
    # `total_min` when OSRM is in use.
    total_km = None; total_min = None; total_traffic_min = None
    route_source = None
    if len(ordered) >= 2 and start != (0, 0):
        try:
            total_km = 0.0; total_min = 0.0; total_traffic_min = 0.0
            any_traffic = False
            first = _cust_coords(ordered[0]) or start
            r0 = await road_route(start[0], start[1], first[0], first[1])
            total_km += r0["distance_km"]; total_min += r0["duration_min"]
            if r0.get("duration_traffic_min") is not None:
                total_traffic_min += r0["duration_traffic_min"]; any_traffic = True
            route_source = r0.get("source")
            prev = first
            for nxt in ordered[1:]:
                nc = _cust_coords(nxt)
                if not nc: continue
                rn = await road_route(prev[0], prev[1], nc[0], nc[1])
                total_km += rn["distance_km"]; total_min += rn["duration_min"]
                if rn.get("duration_traffic_min") is not None:
                    total_traffic_min += rn["duration_traffic_min"]; any_traffic = True
                prev = nc
            total_km = round(total_km, 2)
            total_min = round(total_min, 1)
            total_traffic_min = round(total_traffic_min, 1) if any_traffic else None
        except Exception:
            total_km = total_min = total_traffic_min = None
    # Iter 168 · CRITICAL FIX — the field-staff app reads `db.tasks`
    # with `assigned_staff_id`, not `db.field_staff_tasks` with
    # `staff_id`. Previously route-builder tasks landed in an orphan
    # collection and never surfaced on the agent's phone. We now
    # upsert into `db.tasks` with the canonical shape used by
    # /service-requests → task creation so /staff-app/tasks picks
    # them up automatically.
    created = 0
    srs_created = 0
    field_staff_name = None
    vehicle_no = None
    if body.vehicle_id:
        _veh = await db.vehicles.find_one(
            {"id": body.vehicle_id, "tenant_id": tid},
            {"_id": 0, "vehicle_no": 1, "registration_no": 1, "number": 1}) or {}
        vehicle_no = _veh.get("vehicle_no") or _veh.get("registration_no") or _veh.get("number")
    if body.field_staff_id:
        _fs = await db.field_staff.find_one(
            {"id": body.field_staff_id, "tenant_id": tid},
            {"_id": 0, "name": 1}) or {}
        field_staff_name = _fs.get("name")
        for seq, c in enumerate(ordered, 1):
            # Iter 169 · IDEMPOTENT SR: look up an existing
            # assignment_route SR for this (customer, date). Re-pushing
            # the same route must NOT create a duplicate.
            sr_id = None
            sr_request_no = None
            existing_sr = None
            if body.create_service_requests:
                existing_sr = await db.service_requests.find_one(
                    {"tenant_id": tid, "customer_id": c["id"],
                     "scheduled_date": body.date,
                     "source": "assignment_route",
                     "status": {"$nin": ["COMPLETED", "CANCELLED", "REJECTED", "DELETED"]}},
                    {"_id": 0, "id": 1, "request_no": 1},
                )
                if existing_sr:
                    sr_id = existing_sr["id"]
                    sr_request_no = existing_sr.get("request_no")
                    # Refresh the mutable fields so re-push picks up
                    # new staff/vehicle/priority.
                    await db.service_requests.update_one(
                        {"id": sr_id, "tenant_id": tid},
                        {"$set": {
                            "assigned_staff_id": body.field_staff_id,
                            "assigned_staff_name": field_staff_name,
                            "assigned_vehicle_id": body.vehicle_id,
                            "status": "SCHEDULED",
                            "updated_at": now_iso(),
                        }},
                    )
                else:
                    sr_doc = {
                        "id": new_id(), "tenant_id": tid,
                        "customer_id": c["id"],
                        "customer_name": c.get("name"),
                        "customer_phone": c.get("phone"),
                        "service_category": body.sr_category or "route_visit",
                        "priority": "NORMAL",
                        "status": "SCHEDULED",
                        "source": "assignment_route",
                        "preferred_date": body.date,
                        "scheduled_date": body.date,
                        "assigned_staff_id": body.field_staff_id,
                        "assigned_staff_name": field_staff_name,
                        "assigned_vehicle_id": body.vehicle_id,
                        "latitude": (c.get("last_location") or c.get("location") or {}).get("lat") or c.get("latitude"),
                        "longitude": (c.get("last_location") or c.get("location") or {}).get("lng") or c.get("longitude"),
                        "ward_id": c.get("ward_id"),
                        "zone_id": c.get("health_zone_id"),
                        "created_by": user["id"],
                        "created_by_name": user.get("name") or user.get("email"),
                        "created_at": now_iso(),
                        "updated_at": now_iso(),
                    }
                    # Simple sequential request_no per tenant.
                    seq_count = await db.service_requests.count_documents(
                        {"tenant_id": tid})
                    sr_doc["request_no"] = f"SR-RT-{seq_count + 1:06d}"
                    sr_request_no = sr_doc["request_no"]
                    await db.service_requests.insert_one(sr_doc)
                    sr_id = sr_doc["id"]
                    srs_created += 1

            # Canonical task shape used by /staff-app/tasks. Key fields
            # that MUST match: collection = tasks, assigned_staff_id,
            # date, status, latitude/longitude for nav_url, vehicle_no.
            cust_coords = _cust_coords(c) or (None, None)
            existing = await db.tasks.find_one({
                "tenant_id": tid, "assigned_staff_id": body.field_staff_id,
                "customer_id": c["id"], "date": body.date,
                "source": "assignment_route",
            }, {"_id": 0, "id": 1})
            task_doc = {
                "tenant_id": tid,
                "assigned_staff_id": body.field_staff_id,
                "assigned_vehicle_id": body.vehicle_id,
                "vehicle_no": vehicle_no,
                "customer_id": c["id"],
                "customer_name": c.get("name"),
                "customer_phone": c.get("phone"),
                "latitude": cust_coords[0], "longitude": cust_coords[1],
                "ward_id": c.get("ward_id"),
                "zone_id": c.get("health_zone_id"),
                "date": body.date, "sequence": seq,
                "status": "pending",
                "source": "assignment_route",
                "service_request_id": sr_id,
                "service_request_no": sr_request_no,
                "priority": "NORMAL",
                "day_of_week": body.day_of_week,
                "route_start_lat": start[0] if start != (0, 0) else None,
                "route_start_lng": start[1] if start != (0, 0) else None,
                "route_start_label": body.start_label,
                "updated_at": now_iso(),
            }
            if existing:
                await db.tasks.update_one(
                    {"id": existing["id"]}, {"$set": task_doc})
                task_id_final = existing["id"]
            else:
                task_doc["id"] = new_id()
                task_doc["created_at"] = now_iso()
                await db.tasks.insert_one(task_doc)
                created += 1
                task_id_final = task_doc["id"]
            # Always back-link the SR to the (new or updated) task so
            # /me/service-requests can render the assigned agent context.
            if sr_id:
                await db.service_requests.update_one(
                    {"id": sr_id, "tenant_id": tid},
                    {"$set": {"task_id": task_id_final}})
    return {
        "ok": True, "ordered_customer_ids": [c["id"] for c in ordered],
        "sequence_count": len(ordered),
        "total_km": total_km,
        "total_min": total_min,
        "total_traffic_min": total_traffic_min,
        "route_source": route_source,
        "tasks_created": created,
        "srs_created": srs_created,
    }


# ─── Daily 00:05 sweep — expire temp overrides ────────────────────
async def _expire_temp_assignments_loop():
    """Runs at boot, then every 6h. Marks temp overrides whose
    apply_date < today as expired."""
    while True:
        try:
            today = datetime.now(timezone.utc).date().isoformat()
            r = await db.customer_assignments_temp.update_many(
                {"status": "active", "apply_date": {"$lt": today}},
                {"$set": {"status": "expired",
                            "expired_at": now_iso()}},
            )
            if r.modified_count:
                log.info("Expired %d temp assignments (< %s)",
                            r.modified_count, today)
        except Exception as e:  # noqa: BLE001
            log.exception("temp-expiry loop: %s", e)
        await asyncio.sleep(6 * 3600)


def start_expiry_loop():
    asyncio.create_task(_expire_temp_assignments_loop())
