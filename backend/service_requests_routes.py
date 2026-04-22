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
    preferred_date: str  # YYYY-MM-DD
    preferred_slot: Optional[str] = None  # "09:00-12:00"
    address: str = Field(min_length=1)
    priority: str = "NORMAL"
    package_id: str  # mandatory per product spec
    description: Optional[str] = None
    photos: List[str] = Field(default_factory=list)
    estimated_weight_kg: Optional[float] = None
    source: str = "admin"


class QuoteIn(BaseModel):
    quote_amount: float = Field(ge=0)
    quote_notes: Optional[str] = None
    quote_valid_until: Optional[str] = None


class ScheduleIn(BaseModel):
    scheduled_date: str  # YYYY-MM-DD
    scheduled_slot: Optional[str] = None
    assigned_staff_id: Optional[str] = None
    zone_id: Optional[str] = None
    auto_create_task: bool = False


class CancelIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


async def _validate_request(tid: str, body: ServiceRequestIn):
    if body.priority not in PRIORITIES:
        raise HTTPException(400, f"priority must be one of {PRIORITIES}")
    c = await db.customers.find_one(
        {"id": body.customer_id, "tenant_id": tid}, {"_id": 0}
    )
    if not c:
        raise HTTPException(404, "Customer not found")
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
        "preferred_date": body.preferred_date,
        "preferred_slot": body.preferred_slot,
        "address": body.address,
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
        "zone_id": c.get("zone_id"),
        "task_id": None,
        "response_sla_hours": cfg["response_sla_hours"],
        "completion_sla_hours": cfg["completion_sla_hours"],
        "response_due_at": resp_due.isoformat(),
        "completion_due_at": comp_due.isoformat(),
        "responded_at": None, "completed_at": None, "cancelled_at": None,
        "cancel_reason": None,
        "created_at": now.isoformat(),
        "created_by": user["id"],
        "created_by_name": user.get("name"),
        "events": [{"ts": now.isoformat(), "type": "created",
                     "actor": user["id"], "actor_name": user.get("name")}],
    }
    await db.service_requests.insert_one(doc)
    await audit(tid, user["id"], "service_request.create", doc["id"],
                meta={"customer_id": body.customer_id, "priority": body.priority})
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
    upd = {
        "customer_id": body.customer_id, "customer_name": c.get("name"),
        "customer_code": c.get("customer_code"), "customer_phone": c.get("phone"),
        "service_category": body.service_category,
        "package_id": body.package_id, "package_name": pkg.get("name"),
        "preferred_date": body.preferred_date, "preferred_slot": body.preferred_slot,
        "address": body.address, "priority": body.priority,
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
    task = {
        "id": new_id(), "tenant_id": tid,
        "customer_id": sr["customer_id"],
        "customer_name": sr.get("customer_name"),
        "latitude": None, "longitude": None,
        "ward_id": None, "zone_id": body.zone_id or sr.get("zone_id"),
        "date": body.scheduled_date,
        "schedule_id": None,
        "status": "pending",
        "assigned_staff_id": body.assigned_staff_id,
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


@router.post("/service-requests/{rid}/schedule")
async def schedule_request(rid: str, body: ScheduleIn,
                            user: dict = Depends(require_roles(*_MANAGE))):
    tid = user["tenant_id"]
    sr = await db.service_requests.find_one({"id": rid, "tenant_id": tid}, {"_id": 0})
    if not sr:
        raise HTTPException(404, "Not found")
    _assert_state(sr, ["APPROVED", "QUOTED", "NEW"])  # allow skipping quote for zero-price
    staff_name = None
    if body.assigned_staff_id:
        s = await db.field_staff.find_one(
            {"id": body.assigned_staff_id, "tenant_id": tid}, {"_id": 0, "name": 1}
        )
        if s:
            staff_name = s["name"]
    upd = {
        "status": "SCHEDULED",
        "scheduled_date": body.scheduled_date,
        "scheduled_slot": body.scheduled_slot,
        "assigned_staff_id": body.assigned_staff_id,
        "assigned_staff_name": staff_name,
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
                              "auto_task": bool(task_id)})
    await audit(tid, user["id"], "service_request.schedule", rid,
                meta={"date": body.scheduled_date, "task_id": task_id})
    return {"success": True, "task_id": task_id}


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
