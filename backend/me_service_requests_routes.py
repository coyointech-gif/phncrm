"""Customer self-service endpoints for Service Requests.

Split from `service_requests_routes.py`. All endpoints live under `/me/service-requests`
and require a customer JWT (via `core.get_current_customer`). Shares helpers with the
admin module to avoid duplication.
"""
from __future__ import annotations

from datetime import timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, get_current_customer, new_id

from service_requests_routes import (
    CancelIn, PRIORITIES, _enrich, _next_request_no, _push_event, _sla_cfg,
    _utcnow,
)

router = APIRouter(tags=["me-service-requests"])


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
