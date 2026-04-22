"""Service Request Management — ad-hoc pickup/service intake with SLA tracking.

Workflow:  NEW → QUOTED → APPROVED → SCHEDULED → IN_PROGRESS → COMPLETED
                      → REJECTED
                      → CANCELLED (at any pre-completion state)

Created by: admin-panel (admin/manager/coordinator/office) OR customer self-service.
SLA: `response_sla_hours` (default 4 h) = NEW → QUOTED/SCHEDULED.
     `completion_sla_hours` (default 48 h) = APPROVED → COMPLETED.
Tenant can override via settings.default_response_sla_hours / default_completion_sla_hours.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import (
    db, get_current_user, get_current_customer, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR, ROLE_OFFICE,
    ROLE_OFFICE_NEW,
)

router = APIRouter(tags=["service-requests"])

_MANAGE = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR,
            ROLE_OFFICE, ROLE_OFFICE_NEW)

STATES = ["NEW", "QUOTED", "APPROVED", "REJECTED", "SCHEDULED",
           "IN_PROGRESS", "COMPLETED", "CANCELLED"]
PRIORITIES = ["LOW", "NORMAL", "HIGH", "URGENT"]
SOURCES = ["admin", "customer_app", "phone", "walkin", "email", "complaint"]
DEFAULT_RESPONSE_SLA_H = 4
DEFAULT_COMPLETION_SLA_H = 48


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse(v):
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except Exception:
        return None


async def _sla_cfg(tenant_id: str) -> dict:
    t = await db.tenants.find_one({"id": tenant_id}, {"_id": 0}) or {}
    return {
        "response_sla_hours": float(
            t.get("default_response_sla_hours") or DEFAULT_RESPONSE_SLA_H
        ),
        "completion_sla_hours": float(
            t.get("default_completion_sla_hours") or DEFAULT_COMPLETION_SLA_H
        ),
    }


async def _enrich(sr: dict) -> dict:
    sr.pop("_id", None)
    # compute SLA flags on the fly
    now = _utcnow()
    resp_due = _parse(sr.get("response_due_at"))
    comp_due = _parse(sr.get("completion_due_at"))
    sr["is_overdue_response"] = bool(
        resp_due and sr["status"] in ("NEW",) and now > resp_due
    )
    sr["is_overdue_completion"] = bool(
        comp_due and sr["status"] in ("APPROVED", "SCHEDULED", "IN_PROGRESS")
        and now > comp_due
    )
    # Response time (if acted on)
    created = _parse(sr.get("created_at"))
    responded = _parse(sr.get("responded_at"))
    sr["response_minutes"] = (
        int((responded - created).total_seconds() / 60)
        if created and responded else None
    )
    completed = _parse(sr.get("completed_at"))
    if created and completed:
        sr["completion_minutes"] = int((completed - created).total_seconds() / 60)
    return sr


# ============================================================
# Admin-side endpoints
# ============================================================

class ServiceRequestIn(BaseModel):
    customer_id: str
    service_category: str  # e.g., "bulk_pickup", "biomedical", "organic", ...
    preferred_date: Optional[str] = None  # YYYY-MM-DD — if omitted, computed from zone
    preferred_slot: Optional[str] = None  # "09:00-12:00"
    priority: str = "NORMAL"
    package_id: str  # mandatory per product spec
    description: Optional[str] = None
    photos: List[str] = Field(default_factory=list)
    estimated_weight_kg: Optional[float] = None
    source: str = "admin"
    override_date: bool = False  # admin-only override of system schedule


class QuoteIn(BaseModel):
    quote_amount: float = Field(ge=0)
    quote_notes: Optional[str] = None
    quote_valid_until: Optional[str] = None


class ScheduleIn(BaseModel):
    scheduled_date: str  # YYYY-MM-DD
    scheduled_slot: Optional[str] = None
    assigned_staff_id: Optional[str] = None
    assigned_vehicle_id: Optional[str] = None
    zone_id: Optional[str] = None
    auto_create_task: bool = False


class ReassignIn(BaseModel):
    assigned_staff_id: Optional[str] = None
    assigned_vehicle_id: Optional[str] = None
    reason: str = Field(min_length=3, max_length=500)


class WhatsAppIn(BaseModel):
    message: Optional[str] = None  # if not provided, use template


class CancelIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _weekday_name(d: datetime) -> str:
    return _WEEKDAYS[d.weekday()]


async def _next_collection_date(tid: str, customer: dict) -> Optional[str]:
    """Return next available collection date (YYYY-MM-DD) for the customer's zone/ward.

    Looks up collection_schedules for the customer's zone (and/or ward) and returns
    the next date on or after tomorrow whose weekday matches one of the schedule's days.
    """
    zone_id = customer.get("zone_id")
    ward_id = customer.get("ward_id")
    if not zone_id and not ward_id:
        return None
    q = {"tenant_id": tid}
    if zone_id and ward_id:
        q["$or"] = [{"zone_id": zone_id}, {"ward_id": ward_id}]
    elif zone_id:
        q["zone_id"] = zone_id
    else:
        q["ward_id"] = ward_id
    sched_days: set = set()
    async for s in db.collection_schedules.find(q, {"_id": 0, "days": 1}):
        for d in s.get("days", []):
            sched_days.add(str(d).strip().lower())
    if not sched_days:
        return None
    today = _utcnow().date()
    for i in range(1, 15):  # search 2 weeks ahead
        candidate = today + timedelta(days=i)
        if _WEEKDAYS[candidate.weekday()] in sched_days:
            return candidate.isoformat()
    return None


def _gmap_url(lat: Optional[float], lng: Optional[float]) -> Optional[str]:
    if lat is None or lng is None:
        return None
    return f"https://www.google.com/maps?q={lat},{lng}"


async def _validate_request(tid: str, body: ServiceRequestIn):
    if body.priority not in PRIORITIES:
        raise HTTPException(400, f"priority must be one of {PRIORITIES}")
    c = await db.customers.find_one(
        {"id": body.customer_id, "tenant_id": tid}, {"_id": 0}
    )
    if not c:
        raise HTTPException(404, "Customer not found")
    if c.get("status") not in ("active", "approved"):
        raise HTTPException(400, "Customer is not active")
    if not c.get("zone_id") and not c.get("ward_id"):
        raise HTTPException(400,
            "Customer has no health zone mapping — cannot create a service request.")
    pkg = await db.packages.find_one(
        {"id": body.package_id, "tenant_id": tid}, {"_id": 0}
    )
    if not pkg:
        raise HTTPException(404, "Package not found")
    return c, pkg


@router.post("/service-requests")
async def create_request(body: ServiceRequestIn,
                          user: dict = Depends(require_roles(*_MANAGE))):
    tid = user["tenant_id"]
    c, pkg = await _validate_request(tid, body)

    # ---- Auto-filled from customer — NO manual address allowed ----
    auto_address = c.get("address") or ""
    latitude = c.get("latitude")
    longitude = c.get("longitude")
    map_url = _gmap_url(latitude, longitude)
    vehicle_access = c.get("vehicle_access")
    ward_id = c.get("ward_id")
    zone_id = c.get("zone_id")

    # ---- Auto-compute collection date (with optional admin override) ----
    next_date = await _next_collection_date(tid, c)
    if body.preferred_date:
        if not body.override_date and next_date and body.preferred_date != next_date:
            # Non-admins cannot override; admins must set override_date=true
            if user["role"] not in (ROLE_SUPERADMIN, ROLE_ADMIN):
                raise HTTPException(400,
                    f"Preferred date must match next collection {next_date}. "
                    "Admin override required.")
        preferred_date = body.preferred_date
    else:
        if not next_date:
            raise HTTPException(400,
                "Cannot compute collection date — customer zone has no schedule.")
        preferred_date = next_date

    cfg = await _sla_cfg(tid)
    now = _utcnow()
    resp_due = now + timedelta(hours=cfg["response_sla_hours"])
    comp_due = now + timedelta(hours=cfg["completion_sla_hours"])
    doc = {
        "id": new_id(), "tenant_id": tid,
        "request_no": await _next_request_no(tid),
        "customer_id": body.customer_id,
        "customer_name": c.get("name"),
        "customer_code": c.get("customer_code"),
        "customer_phone": c.get("phone"),
        "service_category": body.service_category,
        "package_id": body.package_id, "package_name": pkg.get("name"),
        "preferred_date": preferred_date,
        "preferred_slot": body.preferred_slot,
        # ---- Auto-filled location fields (non-editable) ----
        "address": auto_address,
        "latitude": latitude,
        "longitude": longitude,
        "map_url": map_url,
        "vehicle_access": vehicle_access,
        "ward_id": ward_id,
        "zone_id": zone_id,
        "computed_collection_date": next_date,
        "date_override": bool(body.preferred_date and next_date and
                                body.preferred_date != next_date),
        "priority": body.priority,
        "description": body.description,
        "photos": body.photos,
        "estimated_weight_kg": body.estimated_weight_kg,
        "source": body.source if body.source in SOURCES else "admin",
        "status": "NEW",
        "quote_amount": None, "quote_notes": None,
        "quote_valid_until": None,
        "scheduled_date": None, "scheduled_slot": None,
        "assigned_staff_id": None, "assigned_staff_name": None,
        "assigned_vehicle_id": None, "assigned_vehicle_no": None,
        "task_id": None,
        "response_sla_hours": cfg["response_sla_hours"],
        "completion_sla_hours": cfg["completion_sla_hours"],
        "response_due_at": resp_due.isoformat(),
        "completion_due_at": comp_due.isoformat(),
        "responded_at": None, "completed_at": None, "cancelled_at": None,
        "cancel_reason": None,
        "whatsapp_sent_at": None, "whatsapp_count": 0,
        "created_at": now.isoformat(),
        "created_by": user["id"],
        "created_by_name": user.get("name"),
        "events": [{"ts": now.isoformat(), "type": "created",
                     "actor": user["id"], "actor_name": user.get("name")}],
    }
    await db.service_requests.insert_one(doc)
    await audit(tid, user["id"], "service_request.create", doc["id"],
                meta={"customer_id": body.customer_id, "priority": body.priority,
                       "date": preferred_date, "auto_filled": True})
    return await _enrich(doc)


async def _next_request_no(tid: str) -> str:
    y = _utcnow().strftime("%y")
    seq = await db.counters.find_one_and_update(
        {"_id": f"service_request_{tid}_{y}"},
        {"$inc": {"seq": 1}},
        upsert=True, return_document=True,
    )
    return f"SR{y}{(seq or {}).get('seq', 1):05d}"


@router.get("/service-requests")
async def list_requests(status: Optional[str] = None, priority: Optional[str] = None,
                         customer_id: Optional[str] = None,
                         from_date: Optional[str] = None, to_date: Optional[str] = None,
                         overdue: Optional[bool] = None,
                         user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if status:
        q["status"] = status
    if priority:
        q["priority"] = priority
    if customer_id:
        q["customer_id"] = customer_id
    if from_date or to_date:
        rng = {}
        if from_date:
            rng["$gte"] = from_date
        if to_date:
            rng["$lte"] = to_date
        q["preferred_date"] = rng
    rows = await db.service_requests.find(q, {"_id": 0}).sort(
        "created_at", -1
    ).to_list(2000)
    rows = [await _enrich(r) for r in rows]
    if overdue:
        rows = [r for r in rows if r["is_overdue_response"] or r["is_overdue_completion"]]
    return rows


@router.get("/service-requests/{rid}")
async def get_request(rid: str, user: dict = Depends(get_current_user)):
    sr = await db.service_requests.find_one(
        {"id": rid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not sr:
        raise HTTPException(404, "Not found")
    return await _enrich(sr)


async def _push_event(rid: str, event_type: str, *, actor: dict, extra: dict = None):
    ev = {"ts": _utcnow().isoformat(), "type": event_type,
          "actor": actor["id"], "actor_name": actor.get("name")}
    if extra:
        ev.update(extra)
    await db.service_requests.update_one({"id": rid}, {"$push": {"events": ev}})


def _assert_state(sr: dict, allowed: List[str]):
    if sr["status"] not in allowed:
        raise HTTPException(400,
            f"Cannot perform this action in state {sr['status']}. Expected: {allowed}")


@router.put("/service-requests/{rid}")
async def update_request(rid: str, body: ServiceRequestIn,
                          user: dict = Depends(require_roles(*_MANAGE))):
    tid = user["tenant_id"]
    sr = await db.service_requests.find_one({"id": rid, "tenant_id": tid}, {"_id": 0})
    if not sr:
        raise HTTPException(404, "Not found")
    _assert_state(sr, ["NEW", "QUOTED"])
    c, pkg = await _validate_request(tid, body)

    # Mirror create_request auto-fill — never accept manual address
    auto_address = c.get("address") or ""
    latitude = c.get("latitude")
    longitude = c.get("longitude")
    map_url = _gmap_url(latitude, longitude)

    # Recompute collection date with same override semantics as create
    next_date = await _next_collection_date(tid, c)
    if body.preferred_date:
        if not body.override_date and next_date and body.preferred_date != next_date:
            if user["role"] not in (ROLE_SUPERADMIN, ROLE_ADMIN):
                raise HTTPException(400,
                    f"Preferred date must match next collection {next_date}. "
                    "Admin override required.")
        preferred_date = body.preferred_date
    else:
        if not next_date:
            raise HTTPException(400,
                "Cannot compute collection date — customer zone has no schedule.")
        preferred_date = next_date

    upd = {
        "customer_id": body.customer_id, "customer_name": c.get("name"),
        "customer_code": c.get("customer_code"), "customer_phone": c.get("phone"),
        "service_category": body.service_category,
        "package_id": body.package_id, "package_name": pkg.get("name"),
        "preferred_date": preferred_date, "preferred_slot": body.preferred_slot,
        "address": auto_address,
        "latitude": latitude, "longitude": longitude, "map_url": map_url,
        "vehicle_access": c.get("vehicle_access"),
        "ward_id": c.get("ward_id"), "zone_id": c.get("zone_id"),
        "computed_collection_date": next_date,
        "date_override": bool(body.preferred_date and next_date and
                              body.preferred_date != next_date),
        "priority": body.priority,
        "description": body.description, "photos": body.photos,
        "estimated_weight_kg": body.estimated_weight_kg,
        "updated_at": now_iso(),
    }
    await db.service_requests.update_one({"id": rid}, {"$set": upd})
    await _push_event(rid, "updated", actor=user)
    await audit(tid, user["id"], "service_request.update", rid)
    return {"success": True}


@router.post("/service-requests/{rid}/quote")
async def set_quote(rid: str, body: QuoteIn,
                     user: dict = Depends(require_roles(*_MANAGE))):
    sr = await db.service_requests.find_one(
        {"id": rid, "tenant_id": user["tenant_id"]}, {"_id": 0}
    )
    if not sr:
        raise HTTPException(404, "Not found")
    _assert_state(sr, ["NEW", "QUOTED"])
    now = _utcnow()
    upd = {
        "status": "QUOTED",
        "quote_amount": body.quote_amount,
        "quote_notes": body.quote_notes,
        "quote_valid_until": body.quote_valid_until,
        "responded_at": sr.get("responded_at") or now.isoformat(),
    }
    await db.service_requests.update_one({"id": rid}, {"$set": upd})
    await _push_event(rid, "quoted", actor=user,
                      extra={"amount": body.quote_amount})
    await audit(user["tenant_id"], user["id"], "service_request.quote", rid,
                meta={"amount": body.quote_amount})
    return {"success": True}


@router.post("/service-requests/{rid}/approve")
async def approve_quote(rid: str,
                         user: dict = Depends(require_roles(*_MANAGE))):
    sr = await db.service_requests.find_one(
        {"id": rid, "tenant_id": user["tenant_id"]}, {"_id": 0}
    )
    if not sr:
        raise HTTPException(404, "Not found")
    _assert_state(sr, ["QUOTED"])
    await db.service_requests.update_one(
        {"id": rid}, {"$set": {"status": "APPROVED",
                                "approved_at": _utcnow().isoformat(),
                                "approved_by": user["id"]}},
    )
    await _push_event(rid, "approved", actor=user)
    await audit(user["tenant_id"], user["id"], "service_request.approve", rid)
    return {"success": True}


@router.post("/service-requests/{rid}/reject")
async def reject_quote(rid: str, body: CancelIn,
                        user: dict = Depends(require_roles(*_MANAGE))):
    sr = await db.service_requests.find_one(
        {"id": rid, "tenant_id": user["tenant_id"]}, {"_id": 0}
    )
    if not sr:
        raise HTTPException(404, "Not found")
    _assert_state(sr, ["QUOTED"])
    await db.service_requests.update_one(
        {"id": rid}, {"$set": {"status": "REJECTED",
                                "cancel_reason": body.reason,
                                "cancelled_at": _utcnow().isoformat()}},
    )
    await _push_event(rid, "rejected", actor=user, extra={"reason": body.reason})
    await audit(user["tenant_id"], user["id"], "service_request.reject", rid)
    return {"success": True}


async def _create_task_for_request(tid: str, sr: dict, body: ScheduleIn,
                                     user: dict) -> str:
    staff = None
    if body.assigned_staff_id:
        staff = await db.field_staff.find_one(
            {"id": body.assigned_staff_id, "tenant_id": tid}, {"_id": 0}
        )
        if not staff:
            raise HTTPException(404, "Assigned staff not found")
    vehicle = None
    if body.assigned_vehicle_id:
        vehicle = await db.vehicles.find_one(
            {"id": body.assigned_vehicle_id, "tenant_id": tid}, {"_id": 0}
        )
        if not vehicle:
            raise HTTPException(404, "Assigned vehicle not found")
    task = {
        "id": new_id(), "tenant_id": tid,
        "customer_id": sr["customer_id"],
        "customer_name": sr.get("customer_name"),
        "latitude": sr.get("latitude"), "longitude": sr.get("longitude"),
        "ward_id": sr.get("ward_id"), "zone_id": body.zone_id or sr.get("zone_id"),
        "date": body.scheduled_date,
        "schedule_id": None,
        "status": "pending",
        "assigned_staff_id": body.assigned_staff_id,
        "assigned_vehicle_id": body.assigned_vehicle_id,
        "vehicle_no": (vehicle or {}).get("vehicle_no"),
        "route_id": None, "sequence": None,
        "start_time": (body.scheduled_slot or "").split("-")[0] or None,
        "end_time": (body.scheduled_slot or "---").split("-")[-1] or None,
        "service_request_id": sr["id"],
        "service_request_no": sr.get("request_no"),
        "priority": sr.get("priority"),
        "created_at": now_iso(), "updated_at": now_iso(),
    }
    await db.tasks.insert_one(task)
    await audit(tid, user["id"], "service_request.task_created", sr["id"],
                meta={"task_id": task["id"]})
    return task["id"]


@router.post("/service-requests/{rid}/convert-to-task")
async def convert_to_task(rid: str, body: ScheduleIn,
                           user: dict = Depends(require_roles(*_MANAGE))):
    """Manual task creation (after SCHEDULED, if task not auto-created)."""
    tid = user["tenant_id"]
    sr = await db.service_requests.find_one({"id": rid, "tenant_id": tid}, {"_id": 0})
    if not sr:
        raise HTTPException(404, "Not found")
    _assert_state(sr, ["SCHEDULED", "APPROVED"])
    if sr.get("task_id"):
        raise HTTPException(400, "Task already created for this request")
    task_id = await _create_task_for_request(tid, sr, body, user)
    await db.service_requests.update_one(
        {"id": rid}, {"$set": {"task_id": task_id, "status": "SCHEDULED"}}
    )
    await _push_event(rid, "task_created", actor=user, extra={"task_id": task_id})
    return {"success": True, "task_id": task_id}


@router.post("/service-requests/{rid}/cancel")
async def cancel_request(rid: str, body: CancelIn,
                          user: dict = Depends(require_roles(*_MANAGE))):
    sr = await db.service_requests.find_one(
        {"id": rid, "tenant_id": user["tenant_id"]}, {"_id": 0}
    )
    if not sr:
        raise HTTPException(404, "Not found")
    if sr["status"] in ("COMPLETED", "CANCELLED", "REJECTED"):
        raise HTTPException(400, f"Cannot cancel in state {sr['status']}")
    await db.service_requests.update_one(
        {"id": rid},
        {"$set": {"status": "CANCELLED",
                   "cancel_reason": body.reason,
                   "cancelled_at": _utcnow().isoformat()}},
    )
    # If a task exists, cancel it too
    if sr.get("task_id"):
        await db.tasks.update_one(
            {"id": sr["task_id"]}, {"$set": {"status": "cancelled"}}
        )
    await _push_event(rid, "cancelled", actor=user, extra={"reason": body.reason})
    await audit(user["tenant_id"], user["id"], "service_request.cancel", rid)
    return {"success": True}


@router.post("/service-requests/{rid}/complete")
async def complete_request(rid: str,
                            user: dict = Depends(require_roles(*_MANAGE))):
    sr = await db.service_requests.find_one(
        {"id": rid, "tenant_id": user["tenant_id"]}, {"_id": 0}
    )
    if not sr:
        raise HTTPException(404, "Not found")
    _assert_state(sr, ["SCHEDULED", "IN_PROGRESS", "APPROVED"])
    await db.service_requests.update_one(
        {"id": rid},
        {"$set": {"status": "COMPLETED",
                   "completed_at": _utcnow().isoformat()}},
    )
    await _push_event(rid, "completed", actor=user)
    await audit(user["tenant_id"], user["id"], "service_request.complete", rid)
    return {"success": True}


@router.post("/service-requests/{rid}/schedule")
async def schedule_request(rid: str, body: ScheduleIn,
                            user: dict = Depends(require_roles(*_MANAGE))):
    tid = user["tenant_id"]
    sr = await db.service_requests.find_one({"id": rid, "tenant_id": tid}, {"_id": 0})
    if not sr:
        raise HTTPException(404, "Not found")
    _assert_state(sr, ["APPROVED", "QUOTED", "NEW"])  # allow skipping quote for zero-price
    staff_name, vehicle_no = None, None
    if body.assigned_staff_id:
        s = await db.field_staff.find_one(
            {"id": body.assigned_staff_id, "tenant_id": tid}, {"_id": 0, "name": 1}
        )
        if not s:
            raise HTTPException(404, "Assigned staff not found")
        staff_name = s["name"]
    if body.assigned_vehicle_id:
        v = await db.vehicles.find_one(
            {"id": body.assigned_vehicle_id, "tenant_id": tid},
            {"_id": 0, "vehicle_no": 1},
        )
        if not v:
            raise HTTPException(404, "Assigned vehicle not found")
        vehicle_no = v["vehicle_no"]
    upd = {
        "status": "SCHEDULED",
        "scheduled_date": body.scheduled_date,
        "scheduled_slot": body.scheduled_slot,
        "assigned_staff_id": body.assigned_staff_id,
        "assigned_staff_name": staff_name,
        "assigned_vehicle_id": body.assigned_vehicle_id,
        "assigned_vehicle_no": vehicle_no,
        "zone_id": body.zone_id or sr.get("zone_id"),
        "responded_at": sr.get("responded_at") or _utcnow().isoformat(),
    }
    task_id = None
    if body.auto_create_task:
        task_id = await _create_task_for_request(tid, sr, body, user)
        upd["task_id"] = task_id
    await db.service_requests.update_one({"id": rid}, {"$set": upd})
    await _push_event(rid, "scheduled", actor=user,
                      extra={"date": body.scheduled_date,
                              "staff_id": body.assigned_staff_id,
                              "vehicle_id": body.assigned_vehicle_id,
                              "auto_task": bool(task_id)})
    await audit(tid, user["id"], "service_request.schedule", rid,
                meta={"date": body.scheduled_date, "task_id": task_id,
                       "staff": body.assigned_staff_id, "vehicle": body.assigned_vehicle_id})
    return {"success": True, "task_id": task_id}


@router.post("/service-requests/{rid}/reassign")
async def reassign_request(rid: str, body: ReassignIn,
                            user: dict = Depends(require_roles(*_MANAGE))):
    """Change staff/vehicle after SCHEDULED; reason is mandatory and logged."""
    tid = user["tenant_id"]
    sr = await db.service_requests.find_one({"id": rid, "tenant_id": tid}, {"_id": 0})
    if not sr:
        raise HTTPException(404, "Not found")
    _assert_state(sr, ["SCHEDULED", "IN_PROGRESS", "APPROVED"])
    upd: dict = {"reassigned_at": _utcnow().isoformat(),
                  "last_reassign_reason": body.reason}
    if body.assigned_staff_id is not None:
        if body.assigned_staff_id:
            s = await db.field_staff.find_one(
                {"id": body.assigned_staff_id, "tenant_id": tid},
                {"_id": 0, "name": 1},
            )
            if not s:
                raise HTTPException(404, "Staff not found")
            upd["assigned_staff_id"] = body.assigned_staff_id
            upd["assigned_staff_name"] = s["name"]
        else:
            upd["assigned_staff_id"] = None
            upd["assigned_staff_name"] = None
    if body.assigned_vehicle_id is not None:
        if body.assigned_vehicle_id:
            v = await db.vehicles.find_one(
                {"id": body.assigned_vehicle_id, "tenant_id": tid},
                {"_id": 0, "vehicle_no": 1},
            )
            if not v:
                raise HTTPException(404, "Vehicle not found")
            upd["assigned_vehicle_id"] = body.assigned_vehicle_id
            upd["assigned_vehicle_no"] = v["vehicle_no"]
        else:
            upd["assigned_vehicle_id"] = None
            upd["assigned_vehicle_no"] = None
    await db.service_requests.update_one({"id": rid}, {"$set": upd})
    # Cascade to linked task
    if sr.get("task_id"):
        task_upd = {k: upd[k] for k in
                     ("assigned_staff_id", "assigned_vehicle_id", "assigned_vehicle_no")
                     if k in upd}
        if task_upd:
            task_upd["vehicle_no"] = upd.get("assigned_vehicle_no")
            task_upd["updated_at"] = now_iso()
            await db.tasks.update_one({"id": sr["task_id"]}, {"$set": task_upd})
    await _push_event(rid, "reassigned", actor=user,
                      extra={"staff_id": body.assigned_staff_id,
                              "vehicle_id": body.assigned_vehicle_id,
                              "reason": body.reason})
    await audit(tid, user["id"], "service_request.reassign", rid,
                meta={"reason": body.reason})
    return {"success": True}


@router.post("/service-requests/{rid}/mark-missed")
async def mark_missed(rid: str, body: CancelIn,
                       user: dict = Depends(require_roles(*_MANAGE))):
    """Field staff didn't complete — mark MISSED with reason."""
    sr = await db.service_requests.find_one(
        {"id": rid, "tenant_id": user["tenant_id"]}, {"_id": 0}
    )
    if not sr:
        raise HTTPException(404, "Not found")
    _assert_state(sr, ["SCHEDULED", "IN_PROGRESS"])
    await db.service_requests.update_one(
        {"id": rid},
        {"$set": {"status": "MISSED",
                   "missed_reason": body.reason,
                   "missed_at": _utcnow().isoformat()}},
    )
    if sr.get("task_id"):
        await db.tasks.update_one(
            {"id": sr["task_id"]}, {"$set": {"status": "missed"}}
        )
    await _push_event(rid, "missed", actor=user, extra={"reason": body.reason})
    await audit(user["tenant_id"], user["id"], "service_request.missed", rid)
    return {"success": True}


@router.get("/daily-service-requests")
async def daily_list(date: Optional[str] = None,
                      user: dict = Depends(get_current_user)):
    """Date-wise list grouped by health zone, sorted by route/location.

    Returns:  { date, zones: [ {zone_id, zone_name, count, rows:[...] } ] }
    """
    d = date or _utcnow().strftime("%Y-%m-%d")
    tid = user["tenant_id"]
    rows = await db.service_requests.find(
        {"tenant_id": tid,
         "$or": [{"scheduled_date": d}, {"preferred_date": d, "status": "NEW"}],
         "status": {"$nin": ["COMPLETED", "CANCELLED", "REJECTED", "MISSED"]}},
        {"_id": 0},
    ).to_list(5000)
    # Resolve zone names
    zids = {r.get("zone_id") for r in rows if r.get("zone_id")}
    znames: dict = {}
    if zids:
        async for z in db.zones.find({"tenant_id": tid, "id": {"$in": list(zids)}},
                                       {"_id": 0, "id": 1, "name": 1}):
            znames[z["id"]] = z["name"]
    groups: dict = {}
    for r in rows:
        zid = r.get("zone_id") or "__unassigned__"
        groups.setdefault(zid, []).append(r)
    out = []
    for zid, lst in groups.items():
        lst.sort(key=lambda x: (x.get("preferred_slot") or "",
                                   x.get("customer_name") or ""))
        out.append({
            "zone_id": None if zid == "__unassigned__" else zid,
            "zone_name": "Unassigned" if zid == "__unassigned__" else
                           znames.get(zid, "—"),
            "count": len(lst),
            "rows": [await _enrich(r) for r in lst],
        })
    out.sort(key=lambda x: x["zone_name"])
    return {"date": d, "zones": out,
             "total": sum(z["count"] for z in out)}


@router.post("/service-requests-auto-generate")
async def auto_generate(date: Optional[str] = None,
                         user: dict = Depends(require_roles(*_MANAGE))):
    """Daily scheduler — create service requests for every customer whose zone
    schedule matches the target date (default = tomorrow).

    Skips customers that already have a NEW/SCHEDULED request on that date.
    """
    tid = user["tenant_id"]
    target = _utcnow().date() + timedelta(days=1)
    if date:
        try:
            target = datetime.fromisoformat(date).date()
        except (ValueError, TypeError):
            raise HTTPException(400, "Invalid date — expected YYYY-MM-DD")
    day_name = _WEEKDAYS[target.weekday()]
    target_iso = target.isoformat()

    # Find schedules matching the target weekday
    zones_matching: set = set()
    wards_matching: set = set()
    async for s in db.collection_schedules.find(
        {"tenant_id": tid, "days": day_name}, {"_id": 0}
    ):
        if s.get("zone_id"):
            zones_matching.add(s["zone_id"])
        if s.get("ward_id"):
            wards_matching.add(s["ward_id"])

    if not zones_matching and not wards_matching:
        return {"date": target_iso, "created": 0, "skipped": 0,
                 "reason": "no schedules for this weekday"}

    cust_q = {"tenant_id": tid, "status": {"$in": ["active", "approved"]},
              "$or": []}
    if zones_matching:
        cust_q["$or"].append({"zone_id": {"$in": list(zones_matching)}})
    if wards_matching:
        cust_q["$or"].append({"ward_id": {"$in": list(wards_matching)}})

    cfg = await _sla_cfg(tid)
    created, skipped = 0, 0
    async for c in db.customers.find(cust_q, {"_id": 0}):
        # Skip if a live request already exists for this date
        exists = await db.service_requests.find_one(
            {"tenant_id": tid, "customer_id": c["id"],
             "preferred_date": target_iso,
             "status": {"$in": ["NEW", "QUOTED", "APPROVED", "SCHEDULED", "IN_PROGRESS"]}},
            {"_id": 0, "id": 1},
        )
        if exists:
            skipped += 1
            continue
        pkg_id = c.get("package_id")
        pkg_name = None
        if pkg_id:
            pkg = await db.packages.find_one(
                {"id": pkg_id, "tenant_id": tid}, {"_id": 0, "name": 1}
            )
            pkg_name = (pkg or {}).get("name")
        now = _utcnow()
        doc = {
            "id": new_id(), "tenant_id": tid,
            "request_no": await _next_request_no(tid),
            "customer_id": c["id"], "customer_name": c.get("name"),
            "customer_code": c.get("customer_code"),
            "customer_phone": c.get("phone"),
            "service_category": "scheduled_pickup",
            "package_id": pkg_id, "package_name": pkg_name,
            "preferred_date": target_iso, "preferred_slot": None,
            "address": c.get("address") or "",
            "latitude": c.get("latitude"), "longitude": c.get("longitude"),
            "map_url": _gmap_url(c.get("latitude"), c.get("longitude")),
            "vehicle_access": c.get("vehicle_access"),
            "ward_id": c.get("ward_id"), "zone_id": c.get("zone_id"),
            "computed_collection_date": target_iso,
            "date_override": False,
            "priority": "NORMAL",
            "description": None, "photos": [],
            "estimated_weight_kg": None,
            "source": "auto_scheduler",
            "status": "NEW",
            "quote_amount": None, "quote_notes": None, "quote_valid_until": None,
            "scheduled_date": None, "scheduled_slot": None,
            "assigned_staff_id": None, "assigned_staff_name": None,
            "assigned_vehicle_id": None, "assigned_vehicle_no": None,
            "task_id": None,
            "response_sla_hours": cfg["response_sla_hours"],
            "completion_sla_hours": cfg["completion_sla_hours"],
            "response_due_at": (now + timedelta(hours=cfg["response_sla_hours"])).isoformat(),
            "completion_due_at": (now + timedelta(hours=cfg["completion_sla_hours"])).isoformat(),
            "responded_at": None, "completed_at": None, "cancelled_at": None,
            "whatsapp_sent_at": None, "whatsapp_count": 0,
            "created_at": now.isoformat(),
            "created_by": "system",
            "created_by_name": "auto_scheduler",
            "events": [{"ts": now.isoformat(), "type": "auto_created",
                         "actor": "system", "actor_name": "auto_scheduler"}],
        }
        await db.service_requests.insert_one(doc)
        created += 1
    await audit(tid, user["id"], "service_request.auto_generate",
                meta={"date": target_iso, "created": created, "skipped": skipped})
    return {"date": target_iso, "created": created, "skipped": skipped}


@router.post("/service-requests/{rid}/whatsapp")
async def send_whatsapp(rid: str, body: WhatsAppIn,
                         user: dict = Depends(require_roles(*_MANAGE))):
    """Currently MANUAL: returns a wa.me link the admin can open.
    Future: trigger Twilio/WhatsApp Business API from this same endpoint.
    """
    tid = user["tenant_id"]
    sr = await db.service_requests.find_one({"id": rid, "tenant_id": tid}, {"_id": 0})
    if not sr:
        raise HTTPException(404, "Not found")
    phone = (sr.get("customer_phone") or "").lstrip("+").strip()
    if not phone:
        raise HTTPException(400, "Customer has no phone")
    date = sr.get("scheduled_date") or sr.get("preferred_date") or "—"
    slot = sr.get("scheduled_slot") or sr.get("preferred_slot") or "—"
    staff = sr.get("assigned_staff_name") or "Team"
    default_msg = (
        "Your waste pickup is scheduled.\n\n"
        f"Date: {date}\nTime: {slot}\nStaff: {staff}\n\n"
        "Please keep waste ready.\n\nThank you — Rescigo Health"
    )
    message = body.message or default_msg
    import urllib.parse
    wa_url = f"https://wa.me/{phone}?text={urllib.parse.quote(message)}"
    await db.service_requests.update_one(
        {"id": rid},
        {"$set": {"whatsapp_sent_at": _utcnow().isoformat()},
         "$inc": {"whatsapp_count": 1}},
    )
    await _push_event(rid, "whatsapp_sent", actor=user,
                      extra={"phone": phone})
    await audit(tid, user["id"], "service_request.whatsapp", rid)
    return {"success": True, "url": wa_url, "message": message, "phone": phone}


@router.get("/service-requests-autofill/{cid}")
async def autofill(cid: str, user: dict = Depends(get_current_user)):
    """Preview the data that will be auto-filled into a new service request."""
    c = await db.customers.find_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"_id": 0, "password_hash": 0},
    )
    if not c:
        raise HTTPException(404, "Customer not found")
    next_date = await _next_collection_date(user["tenant_id"], c)
    zone_name = None
    if c.get("zone_id"):
        z = await db.zones.find_one(
            {"id": c["zone_id"], "tenant_id": user["tenant_id"]},
            {"_id": 0, "name": 1},
        )
        zone_name = (z or {}).get("name")
    return {
        "customer_id": c["id"], "name": c.get("name"),
        "customer_code": c.get("customer_code"),
        "phone": c.get("phone"),
        "address": c.get("address") or "",
        "latitude": c.get("latitude"), "longitude": c.get("longitude"),
        "map_url": _gmap_url(c.get("latitude"), c.get("longitude")),
        "vehicle_access": c.get("vehicle_access"),
        "ward_id": c.get("ward_id"),
        "zone_id": c.get("zone_id"), "zone_name": zone_name,
        "next_collection_date": next_date,
        "package_id": c.get("package_id"),
        "status": c.get("status"),
    }


@router.get("/service-requests-stats/summary")
async def stats(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    pipeline = [
        {"$match": {"tenant_id": tid}},
        {"$group": {"_id": "$status", "count": {"$sum": 1}}},
    ]
    rows = {}
    async for r in db.service_requests.aggregate(pipeline):
        rows[r["_id"]] = r["count"]
    all_rows = await db.service_requests.find(
        {"tenant_id": tid,
         "status": {"$in": ["NEW", "APPROVED", "SCHEDULED", "IN_PROGRESS"]}},
        {"_id": 0, "status": 1, "response_due_at": 1, "completion_due_at": 1},
    ).to_list(5000)
    now = _utcnow()
    overdue_response = sum(
        1 for r in all_rows
        if r["status"] == "NEW" and (_parse(r.get("response_due_at")) or now) < now
    )
    overdue_completion = sum(
        1 for r in all_rows
        if r["status"] in ("APPROVED", "SCHEDULED", "IN_PROGRESS")
        and (_parse(r.get("completion_due_at")) or now) < now
    )
    return {"by_status": rows,
             "total": sum(rows.values()),
             "overdue_response": overdue_response,
             "overdue_completion": overdue_completion}


# ============================================================
# Customer self-service
# ============================================================

class CustomerRequestIn(BaseModel):
    service_category: str
    preferred_date: str
    preferred_slot: Optional[str] = None
    address: str
    priority: str = "NORMAL"
    package_id: str
    description: Optional[str] = None
    photos: List[str] = Field(default_factory=list)
    estimated_weight_kg: Optional[float] = None


async def _get_current_customer(request) -> dict:
    """Legacy helper — prefer core.get_current_customer dep."""
    return await get_current_customer(request)


@router.post("/me/service-requests")
async def me_create(body: CustomerRequestIn,
                     c: dict = Depends(get_current_customer)):
    tid = c["tenant_id"]
    pkg = await db.packages.find_one({"id": body.package_id, "tenant_id": tid}, {"_id": 0})
    if not pkg:
        raise HTTPException(404, "Package not found")
    cfg = await _sla_cfg(tid)
    now = _utcnow()
    doc = {
        "id": new_id(), "tenant_id": tid,
        "request_no": await _next_request_no(tid),
        "customer_id": c["id"], "customer_name": c.get("name"),
        "customer_code": c.get("customer_code"),
        "customer_phone": c.get("phone"),
        "service_category": body.service_category,
        "package_id": body.package_id, "package_name": pkg.get("name"),
        "preferred_date": body.preferred_date,
        "preferred_slot": body.preferred_slot,
        "address": body.address,
        "priority": body.priority if body.priority in PRIORITIES else "NORMAL",
        "description": body.description,
        "photos": body.photos,
        "estimated_weight_kg": body.estimated_weight_kg,
        "source": "customer_app",
        "status": "NEW",
        "quote_amount": None, "quote_notes": None,
        "quote_valid_until": None,
        "scheduled_date": None, "scheduled_slot": None,
        "assigned_staff_id": None, "assigned_staff_name": None,
        "zone_id": c.get("zone_id"),
        "task_id": None,
        "response_sla_hours": cfg["response_sla_hours"],
        "completion_sla_hours": cfg["completion_sla_hours"],
        "response_due_at": (now + timedelta(hours=cfg["response_sla_hours"])).isoformat(),
        "completion_due_at": (now + timedelta(hours=cfg["completion_sla_hours"])).isoformat(),
        "responded_at": None, "completed_at": None, "cancelled_at": None,
        "created_at": now.isoformat(),
        "created_by": c["id"],
        "created_by_name": c.get("name"),
        "events": [{"ts": now.isoformat(), "type": "created",
                     "actor": c["id"], "actor_name": c.get("name"),
                     "source": "customer_app"}],
    }
    await db.service_requests.insert_one(doc)
    return await _enrich(doc)


@router.get("/me/service-requests")
async def me_list(c: dict = Depends(get_current_customer)):
    rows = await db.service_requests.find(
        {"tenant_id": c["tenant_id"], "customer_id": c["id"]}, {"_id": 0},
    ).sort("created_at", -1).to_list(500)
    return [await _enrich(r) for r in rows]


@router.post("/me/service-requests/{rid}/approve")
async def me_approve(rid: str, c: dict = Depends(get_current_customer)):
    sr = await db.service_requests.find_one(
        {"id": rid, "tenant_id": c["tenant_id"], "customer_id": c["id"]},
        {"_id": 0},
    )
    if not sr:
        raise HTTPException(404, "Not found")
    if sr["status"] != "QUOTED":
        raise HTTPException(400, f"Cannot approve in state {sr['status']}")
    await db.service_requests.update_one(
        {"id": rid},
        {"$set": {"status": "APPROVED",
                   "approved_at": _utcnow().isoformat(),
                   "approved_by": c["id"]}},
    )
    await _push_event(rid, "approved_by_customer",
                      actor={"id": c["id"], "name": c.get("name")})
    return {"success": True}


@router.post("/me/service-requests/{rid}/reject")
async def me_reject(rid: str, body: CancelIn,
                     c: dict = Depends(get_current_customer)):
    sr = await db.service_requests.find_one(
        {"id": rid, "tenant_id": c["tenant_id"], "customer_id": c["id"]},
        {"_id": 0},
    )
    if not sr:
        raise HTTPException(404, "Not found")
    if sr["status"] != "QUOTED":
        raise HTTPException(400, f"Cannot reject in state {sr['status']}")
    await db.service_requests.update_one(
        {"id": rid},
        {"$set": {"status": "REJECTED",
                   "cancel_reason": body.reason,
                   "cancelled_at": _utcnow().isoformat()}},
    )
    await _push_event(rid, "rejected_by_customer",
                      actor={"id": c["id"], "name": c.get("name")},
                      extra={"reason": body.reason})
    return {"success": True}


@router.post("/me/service-requests/{rid}/cancel")
async def me_cancel(rid: str, body: CancelIn,
                     c: dict = Depends(get_current_customer)):
    sr = await db.service_requests.find_one(
        {"id": rid, "tenant_id": c["tenant_id"], "customer_id": c["id"]},
        {"_id": 0},
    )
    if not sr:
        raise HTTPException(404, "Not found")
    if sr["status"] in ("COMPLETED", "CANCELLED", "REJECTED", "IN_PROGRESS"):
        raise HTTPException(400, f"Cannot cancel in state {sr['status']}")
    await db.service_requests.update_one(
        {"id": rid},
        {"$set": {"status": "CANCELLED",
                   "cancel_reason": body.reason,
                   "cancelled_at": _utcnow().isoformat()}},
    )
    await _push_event(rid, "cancelled_by_customer",
                      actor={"id": c["id"], "name": c.get("name")},
                      extra={"reason": body.reason})
    return {"success": True}
