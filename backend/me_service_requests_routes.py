"""Customer self-service endpoints for Service Requests.

Split from `service_requests_routes.py`. All endpoints live under `/me/service-requests`
and require a customer JWT (via `core.get_current_customer`). Shares helpers with the
admin module to avoid duplication.
"""
from __future__ import annotations

from datetime import timedelta, datetime
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, get_current_customer, new_id

from service_requests_routes import (
    CancelIn, PRIORITIES, _enrich, _next_request_no, _push_event, _sla_cfg,
    _utcnow, _next_collection_date, _WEEKDAYS, _norm_day, _matches_today,
)

router = APIRouter(tags=["me-service-requests"])


class CustomerRequestIn(BaseModel):
    # New "Service Type" selector (Home / Drop) — overrides the package's default
    service_category_type: Optional[Literal["home_service", "drop"]] = None
    # Waste category drives the package filter
    waste_category: Optional[str] = None
    service_category: str = "bulk_pickup"  # legacy/back-compat
    preferred_date: Optional[str] = None  # auto-computed for NORMAL if missing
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
    priority = body.priority if body.priority in PRIORITIES else "NORMAL"

    # Date logic — strict per spec:
    #   NORMAL → preferred_date required (compute next available if missing)
    #   HIGH/URGENT → no date selection; admin schedules manually
    requires_admin_confirmation = priority in ("HIGH", "URGENT")
    if requires_admin_confirmation:
        preferred_date = None
    else:
        preferred_date = body.preferred_date
        if not preferred_date:
            preferred_date = await _next_collection_date(tid, c)
        if not preferred_date:
            raise HTTPException(
                400,
                "Cannot compute next collection date — no health-zone schedule mapped. "
                "Please contact support.",
            )

    # Auto-attach the priority-mapped extra charge, if one exists.
    auto_charge = await db.extra_charges.find_one(
        {"tenant_id": tid, "priority": priority}, {"_id": 0},
    )
    extra_charge_ids = [auto_charge["id"]] if auto_charge else []

    doc = {
        "id": new_id(), "tenant_id": tid,
        "request_no": await _next_request_no(tid),
        "customer_id": c["id"], "customer_name": c.get("name"),
        "customer_code": c.get("customer_code"),
        "customer_phone": c.get("phone"),
        "service_category": body.service_category,
        "service_category_type": body.service_category_type
                                  or pkg.get("service_category_type")
                                  or "home_service",
        "waste_category": body.waste_category,
        "package_id": body.package_id, "package_name": pkg.get("name"),
        "preferred_date": preferred_date,
        "preferred_slot": body.preferred_slot,
        "address": body.address,
        "priority": priority,
        "requires_admin_confirmation": requires_admin_confirmation,
        "extra_charge_ids": extra_charge_ids,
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


# --------------------------------------------------------------
# CUSTOMER-FACING HELPERS for the create-request flow
# --------------------------------------------------------------
@router.get("/me/next-collection-dates")
async def me_next_dates(c: dict = Depends(get_current_customer)):
    """Return up to 5 upcoming collection dates the customer can pick from
    based on their health-zone schedule. Used by the new request UI for
    NORMAL-priority requests."""
    tid = c["tenant_id"]
    zone_id = c.get("zone_id")
    ward_id = c.get("ward_id")
    if not zone_id and not ward_id:
        return {"dates": [], "warning": "No health zone mapped"}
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
            sched_days.add(_norm_day(d))
    if not sched_days:
        return {"dates": [], "warning": "Zone has no schedule"}
    today = _utcnow().date()
    dates = []
    for i in range(1, 30):
        candidate = today + timedelta(days=i)
        if _matches_today(candidate.weekday(), sched_days):
            dates.append(candidate.isoformat())
            if len(dates) >= 5:
                break
    return {"dates": dates, "schedule_days": sorted(sched_days)}


@router.get("/me/extra-charges")
async def me_extra_charges(c: dict = Depends(get_current_customer)):
    """Return tenant-wide extra charges grouped by priority — so the customer-app
    can show the user exactly what surcharge applies at each priority level."""
    rows = await db.extra_charges.find(
        {"tenant_id": c["tenant_id"]}, {"_id": 0},
    ).to_list(200)
    by_priority = {"NORMAL": None, "HIGH": None, "URGENT": None, "EMERGENCY": None}
    for r in rows:
        p = r.get("priority") or "NORMAL"
        if p in by_priority and by_priority[p] is None:
            by_priority[p] = {
                "id": r["id"], "type": r.get("type"),
                "amount": r.get("amount", 0),
                "description": r.get("description") or "",
            }
    # Mirror URGENT into EMERGENCY for the new UI naming.
    if not by_priority["EMERGENCY"] and by_priority["URGENT"]:
        by_priority["EMERGENCY"] = by_priority["URGENT"]
    return by_priority


@router.get("/me/extra-charges-list")
async def me_extra_charges_list(c: dict = Depends(get_current_customer)):
    """Flat list of optional add-on charges (those NOT mapped to a priority).
    Drives the 'Extra Charges' multi-select on the customer SR confirm step."""
    rows = await db.extra_charges.find(
        {"tenant_id": c["tenant_id"], "$or": [{"priority": None},
                                                {"priority": {"$exists": False}}]},
        {"_id": 0},
    ).sort("amount", 1).to_list(200)
    return rows


@router.get("/me/waste-categories")
async def me_waste_categories(c: dict = Depends(get_current_customer)):
    """Aggregate distinct waste categories from active waste-types under the tenant.
    Returns: [{category, types: [{id, name}]}, …]"""
    tid = c["tenant_id"]
    rows = await db.waste_types.find(
        {"tenant_id": tid}, {"_id": 0, "id": 1, "category": 1,
                              "subcategory": 1, "waste_name": 1, "name": 1},
    ).to_list(2000)
    out: dict = {}
    for r in rows:
        cat = (r.get("category") or "Other").strip() or "Other"
        out.setdefault(cat, []).append({
            "id": r["id"],
            "name": r.get("waste_name") or r.get("name") or r.get("subcategory") or cat,
        })
    return [{"category": k, "types": v} for k, v in sorted(out.items())]


@router.get("/me/packages")
async def me_packages(c: dict = Depends(get_current_customer),
                       waste_category: Optional[str] = None):
    """Return active packages, optionally filtered by waste_category.
    A package matches a category if:
      - any item in `items[]` has kind='waste' AND
      - that item's `category` (case-insensitive) equals the requested category
    If no `waste_category` is provided, all active packages are returned."""
    tid = c["tenant_id"]
    rows = await db.packages.find(
        {"tenant_id": tid, "status": {"$ne": "inactive"}}, {"_id": 0},
    ).sort("price", 1).to_list(500)
    if not waste_category:
        return rows
    needle = waste_category.strip().lower()
    matches = []
    for p in rows:
        for it in (p.get("items") or []):
            if (it.get("kind") == "waste"
                  and (it.get("category") or "").strip().lower() == needle):
                matches.append(p)
                break
    return matches


# Keep the rest of the module unchanged.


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



# ---------- Bill preview (full bill before customer confirms) ----------
class MeBillPreviewIn(BaseModel):
    package_id: str
    service_category_type: Literal["home_service", "drop"] = "home_service"
    priority: str = "NORMAL"
    extra_charge_ids: List[str] = Field(default_factory=list)


@router.post("/me/preview-bill")
async def me_preview_bill(body: MeBillPreviewIn,
                            c: dict = Depends(get_current_customer)):
    """Customer-facing bill preview — same shape as the admin endpoint."""
    tid = c["tenant_id"]
    pkg = await db.packages.find_one(
        {"id": body.package_id, "tenant_id": tid}, {"_id": 0},
    )
    if not pkg:
        raise HTTPException(404, "Package not found")

    is_drop = (body.service_category_type == "drop")
    priority = "NORMAL" if is_drop else (body.priority or "NORMAL")
    prio_match = "URGENT" if priority == "EMERGENCY" else priority

    auto_charge = await db.extra_charges.find_one(
        {"tenant_id": tid, "priority": prio_match}, {"_id": 0},
    )
    selected_ids = list(dict.fromkeys((body.extra_charge_ids or []) +
                                          ([auto_charge["id"]] if auto_charge else [])))
    charges = []
    if selected_ids:
        async for ec in db.extra_charges.find(
            {"tenant_id": tid, "id": {"$in": selected_ids}}, {"_id": 0},
        ):
            charges.append({
                "id": ec["id"], "type": ec.get("type"),
                "description": ec.get("description") or ec.get("type", ""),
                "amount": float(ec.get("amount") or 0),
                "auto": (ec.get("priority") == prio_match),
            })

    package_price = float(pkg.get("price") or 0)
    charges_total = sum(x["amount"] for x in charges)
    return {
        "package": {"id": pkg["id"], "name": pkg.get("name"),
                     "price": package_price,
                     "service_category_type": pkg.get("service_category_type")},
        "priority": priority, "is_drop": is_drop,
        "service_category_type": body.service_category_type,
        "charges": charges,
        "package_price": package_price,
        "charges_total": round(charges_total, 2),
        "total": round(package_price + charges_total, 2),
    }
