"""Customer self-service endpoints for Service Requests.

Split from `service_requests_routes.py`. All endpoints live under `/me/service-requests`
and require a customer JWT (via `core.get_current_customer`). Shares helpers with the
admin module to avoid duplication.
"""
from __future__ import annotations

import logging
from datetime import timedelta, datetime
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, get_current_customer, new_id

logger = logging.getLogger(__name__)

from service_requests_routes import (
    CancelIn, PRIORITIES, _enrich, _next_request_no, _push_event, _sla_cfg,
    _utcnow, _next_collection_date, _WEEKDAYS, _norm_day, _matches_today,
    _drop_date_active,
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
    # Iter 199 · Optional add-on extra charges the customer confirmed on the
    # Confirm step. Merged with the priority-mapped auto charge on the SR.
    extra_charge_ids: List[str] = Field(default_factory=list)
    # Iter 199 · Signals the customer chose "Pay & Book Now" — stamps
    # `paid_upfront=True` on the SR so the invoice generated later can be
    # marked payment_status=paid automatically.
    paid_upfront: bool = False


@router.post("/me/service-requests")
async def me_create(body: CustomerRequestIn,
                     c: dict = Depends(get_current_customer)):
    if c.get("status") == "health_only":
        raise HTTPException(403, "Complete your profile to book waste-management services")
    tid = c["tenant_id"]
    if not c.get("package_id") or not await db.packages.find_one(
            {"id": c["package_id"], "tenant_id": tid, "status": {"$ne": "inactive"}}, {"_id": 1}):
        raise HTTPException(400, "Package assignment pending — our team will assign your package shortly. Please contact us if it's urgent.")
    if body.package_id != c["package_id"]:
        raise HTTPException(400, "You can only book with the package assigned to your account.")
    # Iter 161 — Hard block if wallet < ₹1000
    cust_wallet = await db.customers.find_one(
        {"id": c["id"], "tenant_id": tid}, {"wallet_balance": 1},
    )
    _bal = round(float((cust_wallet or {}).get("wallet_balance") or 0), 2)
    if _bal < 1000:
        raise HTTPException(
            402,
            f"Minimum wallet balance ₹1000 required to book. Your balance: ₹{_bal}. "
            f"Please recharge (min ₹500) from your Wallet.",
        )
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
        # Holiday block — reject if the customer picked (or we auto-picked)
        # a date that falls on a holiday scoped to their zone/LSGD/district.
        from master_routes import is_customer_holiday
        if await is_customer_holiday(tid, c["id"], preferred_date):
            raise HTTPException(
                400,
                f"{preferred_date} is a holiday for your area. Please pick a different date.",
            )
        from booking_rules_routes import check_booking
        await check_booking(tid, c["id"], preferred_date, staff=False)

    # Auto-attach the priority-mapped extra charge, if one exists. Merge
    # with customer-selected add-ons (Iter 199) so the SR stores every
    # charge the customer actually confirmed in the wizard.
    auto_charge = await db.extra_charges.find_one(
        {"tenant_id": tid, "priority": priority}, {"_id": 0},
    )
    extra_charge_ids = list(dict.fromkeys(
        list(body.extra_charge_ids or [])
        + ([auto_charge["id"]] if auto_charge else [])
    ))

    # Iter 75 — duplicate guard: block a second SR for the same
    # customer + package + preferred_date while an earlier one is
    # still live (NEW / QUOTED / APPROVED / SCHEDULED / IN_PROGRESS).
    # Skipped for high/urgent (no date) or when there's no date yet.
    if preferred_date:
        dup = await db.service_requests.find_one(
            {"tenant_id": tid, "customer_id": c["id"],
              "package_id": body.package_id,
              "preferred_date": preferred_date,
              "status": {"$in": ["NEW", "QUOTED", "APPROVED",
                                  "SCHEDULED", "IN_PROGRESS"]}},
            {"_id": 0, "request_no": 1, "status": 1},
        )
        if dup:
            raise HTTPException(
                409,
                f"You already have a request ({dup['request_no']}, "
                f"{dup['status']}) for the same package on "
                f"{preferred_date}. Please wait for it to be completed "
                f"or pick a different date.",
            )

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
        # Iter 200 · Client can only signal INTENT to pay upfront. The
        # actual `paid_upfront` flag is flipped by
        # /me/service-requests/{id}/razorpay-verify after the server
        # verifies the Razorpay signature. Never trust the client here.
        "paid_upfront": False,
        "payment_status": "unpaid",
        "pay_and_book_intent": bool(body.paid_upfront),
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
    # Iter 163 — instant push to the top nearby field agent for URGENT
    # / EMERGENCY customer SRs. Fire-and-forget so it never blocks the
    # customer's create response.
    if (priority or "").upper() in ("URGENT", "EMERGENCY"):
        try:
            from sr_alert_routes import notify_urgent_sr
            import asyncio as _asyncio
            _asyncio.create_task(notify_urgent_sr(doc))
        except Exception:  # noqa: BLE001
            pass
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
    # Fetch holidays for a 60-day window so we can filter candidates.
    from master_routes import get_holiday_dates_for_customer
    from_iso = today.isoformat()
    to_iso = (today + timedelta(days=60)).isoformat()
    holidays = await get_holiday_dates_for_customer(tid, c, from_iso, to_iso)
    dates = []
    for i in range(1, 30):
        candidate = today + timedelta(days=i)
        if _matches_today(candidate.weekday(), sched_days):
            iso = candidate.isoformat()
            if iso in holidays:
                continue
            dates.append(iso)
            if len(dates) >= 5:
                break
    return {"dates": dates, "schedule_days": sorted(sched_days),
              "holidays": sorted(holidays)}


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


# Iter 198 · Customer-visible feature flags. Currently only surfaces
# the pay_and_book toggle so the new-SR wizard can show / hide the
# Razorpay "Confirm & Pay Now" button.
@router.get("/me/feature-flags")
async def me_feature_flags(c: dict = Depends(get_current_customer)):
    doc = await db.feature_flags.find_one(
        {"tenant_id": c["tenant_id"]}, {"_id": 0, "features": 1},
    )
    features = (doc or {}).get("features") or {}
    return {"pay_and_book": bool(features.get("pay_and_book", False))}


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
        {"status": {"$ne": "inactive"}, "tenant_id": tid}, {"_id": 0, "id": 1, "category": 1,
                              "subcategory": 1, "waste_name": 1, "name": 1},
    ).to_list(2000)
    out: dict = {}
    for r in rows:
        cat = (r.get("category") or "Other").strip() or "Other"
        out.setdefault(cat, []).append({
            "id": r["id"],
            "name": r.get("waste_name") or r.get("name") or r.get("subcategory") or cat,
        })
    if c.get("package_id"):
        pkg = await db.packages.find_one({"id": c["package_id"], "tenant_id": tid}, {"_id": 0, "items": 1})
        mine = {(it.get("category") or "").strip().lower() for it in (pkg or {}).get("items") or [] if it.get("kind") == "waste"}
        out = {k: v for k, v in out.items() if k.strip().lower() in mine}
    return [{"category": k, "types": v} for k, v in sorted(out.items())]


@router.get("/me/packages")
async def me_packages(c: dict = Depends(get_current_customer),
                       waste_category: Optional[str] = None,
                       service_category_type: Optional[Literal["home_service", "drop"]] = None):
    """Return active packages, optionally filtered by waste_category and/or
    service_category_type. Service-type filtering happens server-side so the
    customer SR form can never see mixed package visibility. Packages that
    declare `lsgd_ids` are further restricted to the customer's own LSGD —
    a package without lsgd_ids is treated as "available everywhere"."""
    tid = c["tenant_id"]
    q: dict = {"tenant_id": tid, "status": {"$ne": "inactive"}}
    if service_category_type:
        if service_category_type == "home_service":
            q["$or"] = [
                {"service_category_type": "home_service"},
                {"service_category_type": {"$in": [None, ""]}},
                {"service_category_type": {"$exists": False}},
            ]
        else:
            q["service_category_type"] = service_category_type
    rows = await db.packages.find(q, {"_id": 0}).sort("price", 1).to_list(500)
    # Customer-scoped visibility (iter 39): a subscribed customer must only
    # see THEIR package on the SR form. Falls back to LSGD scope for the
    # legacy set of customers who don't yet have a package_id.
    cust_lsgd = c.get("lsgd_id")
    cust_pkg = c.get("package_id")
    if cust_pkg:
        rows = [p for p in rows if p.get("id") == cust_pkg]
    else:
        rows = [
            p for p in rows
            if not p.get("lsgd_ids") or (cust_lsgd and cust_lsgd in p["lsgd_ids"])
        ]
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


# ---------- Default zone snapshot + alternate locations (customer side) ----------
@router.get("/me/zone-snapshot")
async def me_zone_snapshot(c: dict = Depends(get_current_customer)):
    """Default zone-based service info for the SR form's primary panel.
    Returns customer's mapped zone + drop point (if any) + next 5 zone-schedule
    dates so the UI can render: zone name, location label, next 3+ dates."""
    tid = c["tenant_id"]
    zone_id = c.get("zone_id")
    ward_id = c.get("ward_id")
    lsgd_id = c.get("lsgd_id")
    out = {
        "zone_id": zone_id, "zone_name": None,
        "ward_id": ward_id, "ward_name": None,
        "lsgd_id": lsgd_id, "lsgd_name": None,
        "default_drop_location": None,
        "home_service_dates": [],
        "drop_dates": [],
    }
    if zone_id:
        z = await db.health_zones.find_one(
            {"tenant_id": tid, "id": zone_id}, {"_id": 0, "name": 1},
        )
        out["zone_name"] = (z or {}).get("name")
    # Resolve ward + lsgd names in one batch
    loc_ids = [x for x in (ward_id, lsgd_id) if x]
    if loc_ids:
        async for r in db.locations.find(
            {"tenant_id": tid, "id": {"$in": loc_ids}},
            {"_id": 0, "id": 1, "name": 1},
        ):
            if r["id"] == ward_id:
                out["ward_name"] = r.get("name")
            if r["id"] == lsgd_id:
                out["lsgd_name"] = r.get("name")
    # Default drop point: first drop location matching customer's zone
    if zone_id:
        d = await db.drop_locations.find_one(
            {"tenant_id": tid, "$or": [{"zone_id": zone_id},
                                          {"zone_ids": zone_id}]},
            {"_id": 0},
        )
        if d:
            out["default_drop_location"] = {
                "id": d["id"], "name": d.get("name"),
                "available_days": d.get("available_days") or [],
                "start_time": d.get("start_time"),
                "end_time": d.get("end_time"),
                "schedule_type": d.get("schedule_type") or "weekly",
            }
    # Home-service dates from zone schedule
    sched_days_home: set = set()
    if zone_id or ward_id:
        q: dict = {"tenant_id": tid}
        if zone_id and ward_id:
            q["$or"] = [{"zone_id": zone_id}, {"ward_id": ward_id}]
        elif zone_id:
            q["zone_id"] = zone_id
        else:
            q["ward_id"] = ward_id
        async for s in db.collection_schedules.find(q, {"_id": 0, "days": 1}):
            for d in s.get("days", []):
                sched_days_home.add(_norm_day(d))
    today = _utcnow().date()
    if sched_days_home:
        for i in range(1, 30):
            cand = today + timedelta(days=i)
            if _matches_today(cand.weekday(), sched_days_home):
                out["home_service_dates"].append(cand.isoformat())
                if len(out["home_service_dates"]) >= 5:
                    break
    # Drop dates from default drop point (respects schedule_type)
    dl_full = None
    if zone_id:
        dl_full = await db.drop_locations.find_one(
            {"tenant_id": tid, "$or": [{"zone_id": zone_id},
                                          {"zone_ids": zone_id}]},
            {"_id": 0},
        )
    if dl_full:
        for i in range(1, 60):  # alternate-week needs a longer search window
            cand = today + timedelta(days=i)
            if _drop_date_active(cand, dl_full):
                out["drop_dates"].append(cand.isoformat())
                if len(out["drop_dates"]) >= 5:
                    break
    return out


@router.get("/me/alternate-locations")
async def me_alternate_locations(c: dict = Depends(get_current_customer),
                                   days: int = 14):
    """Other available drop locations (excluding customer's default zone) over
    the next `days` window — sorted chronologically. Drives the
    'Other Available Locations' section of the customer SR form."""
    tid = c["tenant_id"]
    customer_zone = c.get("zone_id")
    locations = await db.drop_locations.find(
        {"tenant_id": tid}, {"_id": 0},
    ).to_list(500)
    today = _utcnow().date()
    # Resolve LSGD + zone names
    loc_ids = list({L for d in locations
                       for L in [d.get("lsgd_id"), d.get("zone_id"),
                                  d.get("district_id")] if L})
    name_by_id: dict = {}
    if loc_ids:
        async for r in db.locations.find(
            {"tenant_id": tid, "id": {"$in": loc_ids}},
            {"_id": 0, "id": 1, "name": 1},
        ):
            name_by_id[r["id"]] = r.get("name")
        async for z in db.health_zones.find(
            {"tenant_id": tid, "id": {"$in": loc_ids}},
            {"_id": 0, "id": 1, "name": 1},
        ):
            name_by_id[z["id"]] = z.get("name")
    items: list = []
    for d in locations:
        # Exclude the customer's primary zone — those go in the "default" panel.
        if customer_zone and (d.get("zone_id") == customer_zone or
                                customer_zone in (d.get("zone_ids") or [])):
            continue
        for i in range(days):
            cand = today + timedelta(days=i)
            if not _drop_date_active(cand, d):
                continue
            items.append({
                "drop_location_id": d["id"],
                "name": d.get("name"),
                "zone_name": name_by_id.get(d.get("zone_id")),
                "lsgd_name": name_by_id.get(d.get("lsgd_id")),
                "date": cand.isoformat(),
                "weekday": _WEEKDAYS[cand.weekday()],
                "start_time": d.get("start_time"),
                "end_time": d.get("end_time"),
                "schedule_type": d.get("schedule_type") or "weekly",
                "service_type": "drop",
            })
    items.sort(key=lambda x: (x["date"], x["name"] or ""))
    return {"items": items, "days": days}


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


# ══════════════════════════════════════════════════════════════════════
# Iter 200 · Pay & Book Now — real Razorpay Orders flow
# ══════════════════════════════════════════════════════════════════════
# 1. Customer submits the SR normally (paid_upfront intent only).
# 2. Client calls POST /me/service-requests/{id}/razorpay-order → we
#    RE-COMPUTE the total server-side from package + confirmed extra
#    charges, create a Razorpay Order, persist it on the SR, and hand
#    back {order_id, key_id, amount, currency, prefill} for React
#    Standard Checkout.
# 3. Razorpay Checkout returns razorpay_payment_id + signature.
# 4. Client calls POST /me/service-requests/{id}/razorpay-verify with
#    the three signed fields; we verify the HMAC-SHA256 signature
#    server-side and ONLY THEN flip `paid_upfront=true` and
#    `payment_status=paid` on the SR.
# 5. Reusing the endpoint is idempotent — an already-paid SR returns
#    204 No-Change without charging again.
# ---------------------------------------------------------------------

async def _sr_computed_total(sr: dict) -> dict:
    """Recompute the SR bill server-side. Never trust client-side totals."""
    tid = sr["tenant_id"]
    pkg = await db.packages.find_one(
        {"tenant_id": tid, "id": sr.get("package_id")},
        {"_id": 0, "price": 1, "name": 1},
    ) or {}
    pkg_price = float(pkg.get("price") or 0)
    charges = []
    ids = sr.get("extra_charge_ids") or []
    if ids:
        async for ec in db.extra_charges.find(
            {"tenant_id": tid, "id": {"$in": ids}}, {"_id": 0},
        ):
            charges.append({
                "id": ec["id"],
                "label": ec.get("description") or ec.get("type") or "Extra",
                "amount": float(ec.get("amount") or 0),
                "priority": ec.get("priority"),
            })
    charges_total = round(sum(c["amount"] for c in charges), 2)
    return {
        "package_price": pkg_price,
        "package_name": pkg.get("name") or sr.get("package_name"),
        "charges": charges,
        "charges_total": charges_total,
        "grand_total": round(pkg_price + charges_total, 2),
    }


async def _mark_sr_paid_upfront(sr: dict, payment_id: str,
                                  source: str = "pay_and_book_razorpay",
                                  actor: Optional[dict] = None) -> bool:
    """Iter 202 · Idempotent SR pay-and-book flip. Reused by:
    - /razorpay-verify (customer completes checkout inline)
    - /razorpay/webhook (Razorpay POSTs `payment.captured`)
    - /refresh-payment (customer polls after closing the checkout tab)
    Returns True if the SR was newly flipped, False if it was already
    paid or not eligible.
    """
    if sr.get("paid_upfront"):
        return False
    tid = sr["tenant_id"]
    rid = sr["id"]
    now = _utcnow().isoformat()
    upd = await db.service_requests.update_one(
        {"id": rid, "tenant_id": tid, "paid_upfront": {"$ne": True}},
        {"$set": {
            "paid_upfront": True,
            "payment_status": "paid",
            "paid_at": now,
            "payment_source": source,
            "razorpay_payment_id": payment_id,
            "razorpay_signature_ok_at": now,
        }},
    )
    if upd.modified_count:
        # Iter 202 · Event push must never abort the sibling loop —
        # a raise here would leave the group only partially reconciled.
        try:
            await _push_event(rid, "customer_paid_upfront",
                               actor=actor,
                               extra={"razorpay_payment_id": payment_id,
                                        "amount_paise": sr.get("razorpay_order_amount_paise"),
                                        "source": source})
        except Exception:  # noqa: BLE001
            logger.exception("push_event failed for SR %s (non-fatal)", rid)
        try:
            from prepaid_sync import record_sr_prepaid
            await record_sr_prepaid(rid)
        except Exception:  # noqa: BLE001
            logger.exception("ledger sync failed for SR %s (non-fatal)", rid)
        return True
    return False


async def _cross_check_payment(provider, payment_id: str, order_id: str,
                                 expected_paise: Optional[int]) -> dict:
    """Verify a Razorpay payment id: fetched, captured, on the right
    order, and (when known) at the right amount. Raises HTTPException
    when something looks off; returns the payment dict on success."""
    payment = await provider.fetch_payment(payment_id)
    if not payment:
        raise HTTPException(400, "Payment fetch failed — unable to verify capture")
    if payment.get("demo"):
        return payment
    if payment.get("status") != "captured":
        raise HTTPException(
            400,
            f"Payment not captured (status={payment.get('status')}). Please retry.",
        )
    if payment.get("order_id") != order_id:
        raise HTTPException(400, "Payment order_id mismatch")
    if expected_paise and int(payment.get("amount") or 0) != int(expected_paise):
        raise HTTPException(
            400,
            f"Payment amount mismatch — expected {expected_paise} paise, "
            f"received {payment.get('amount')} paise",
        )
    return payment


@router.post("/me/service-requests/{rid}/razorpay-order")
async def me_sr_razorpay_order(rid: str,
                                c: dict = Depends(get_current_customer)):
    """Create a Razorpay Order for this SR. Idempotent — if an order was
    already created for this SR and it's not paid yet, return the same
    order so the customer can retry Checkout without a duplicate charge."""
    from payment_providers import get_provider  # local import — avoids cycle
    tid = c["tenant_id"]
    sr = await db.service_requests.find_one(
        {"id": rid, "tenant_id": tid, "customer_id": c["id"]}, {"_id": 0},
    )
    if not sr:
        raise HTTPException(404, "Request not found")
    if sr.get("paid_upfront"):
        return {"already_paid": True, "order_id": sr.get("razorpay_order_id")}
    if sr.get("status") in ("CANCELLED", "REJECTED"):
        raise HTTPException(400, f"Cannot pay for a {sr['status']} request")

    totals = await _sr_computed_total(sr)
    amount_inr = totals["grand_total"]
    if amount_inr <= 0:
        raise HTTPException(400, "Total payable is zero — nothing to charge")
    amount_paise = int(round(amount_inr * 100))

    provider = get_provider("razorpay")
    if not provider:
        raise HTTPException(503, "Razorpay is not configured")

    # Idempotency: if a still-open order matches the current amount, reuse it.
    existing = sr.get("razorpay_order_id")
    existing_amount = sr.get("razorpay_order_amount_paise")
    if existing and existing_amount == amount_paise:
        return {
            "order_id": existing,
            "amount": amount_paise,
            "currency": "INR",
            "key_id": provider.key_id,
            "demo": provider.demo,
            "prefill": {
                "name": c.get("name"), "email": c.get("email"),
                "contact": c.get("phone"),
            },
            "reused": True,
            "totals": totals,
        }

    order = await provider.create_order(
        amount=amount_paise, currency="INR",
        meta={
            "customer_id": c["id"], "sr_id": sr["id"],
            "request_no": sr.get("request_no"), "purpose": "pay_and_book",
        },
    )
    if not order or not order.get("order_id"):
        raise HTTPException(503, "Failed to create Razorpay order")
    await db.service_requests.update_one(
        {"id": rid, "tenant_id": tid},
        {"$set": {
            "razorpay_order_id": order["order_id"],
            "razorpay_order_amount_paise": amount_paise,
            "razorpay_order_created_at": _utcnow().isoformat(),
            "razorpay_order_totals": totals,
        }},
    )
    return {
        "order_id": order["order_id"],
        "amount": amount_paise,
        "currency": "INR",
        "key_id": order.get("key_id"),
        "demo": order.get("demo", False),
        "checkout_url": order.get("checkout_url"),
        "prefill": {
            "name": c.get("name"), "email": c.get("email"),
            "contact": c.get("phone"),
        },
        "totals": totals,
    }


class SrRazorpayVerifyIn(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


@router.post("/me/service-requests/{rid}/razorpay-verify")
async def me_sr_razorpay_verify(rid: str, body: SrRazorpayVerifyIn,
                                  c: dict = Depends(get_current_customer)):
    """Verify Razorpay signature and mark SR as paid_upfront. Only after
    a successful HMAC-SHA256 match do we flip the flag."""
    from payment_providers import get_provider
    tid = c["tenant_id"]
    sr = await db.service_requests.find_one(
        {"id": rid, "tenant_id": tid, "customer_id": c["id"]}, {"_id": 0},
    )
    if not sr:
        raise HTTPException(404, "Request not found")
    if sr.get("paid_upfront"):
        return {"already_paid": True, "request_no": sr.get("request_no")}
    if sr.get("razorpay_order_id") != body.razorpay_order_id:
        raise HTTPException(400, "Razorpay order id mismatch")

    provider = get_provider("razorpay")
    if not provider or not provider.verify_payment_signature(body.model_dump()):
        raise HTTPException(400, "Payment signature verification failed")

    await _cross_check_payment(
        provider, body.razorpay_payment_id, body.razorpay_order_id,
        sr.get("razorpay_order_amount_paise"),
    )
    # Group-booking flip: propagate paid_upfront across every sibling SR
    # that shares this razorpay order (booking_group_id + razorpay_order_id).
    gid = sr.get("booking_group_id")
    if gid:
        siblings = await db.service_requests.find(
            {"tenant_id": tid, "booking_group_id": gid,
             "razorpay_order_id": body.razorpay_order_id},
            {"_id": 0},
        ).to_list(50)
        flipped = 0
        for sib in siblings:
            flipped += 1 if await _mark_sr_paid_upfront(
                sib, body.razorpay_payment_id,
                actor={"id": c["id"], "name": c.get("name")},
            ) else 0
        return {"success": True, "booking_group_id": gid,
                 "sr_count": len(siblings), "flipped": flipped,
                 "payment_status": "paid"}
    await _mark_sr_paid_upfront(
        sr, body.razorpay_payment_id,
        actor={"id": c["id"], "name": c.get("name")},
    )
    return {"success": True, "request_no": sr.get("request_no"),
             "payment_status": "paid"}


@router.post("/me/service-requests/{rid}/refresh-payment")
async def me_sr_refresh_payment(rid: str,
                                  c: dict = Depends(get_current_customer)):
    """Iter 202 · Reconciliation poll for the "customer closed tab
    before verify landed" edge case. We ask Razorpay for the payments
    against this SR's order; if a captured one exists, we flip the SR
    (and every group sibling) to paid_upfront=true. Safe to call any
    number of times."""
    from payment_providers import get_provider
    tid = c["tenant_id"]
    sr = await db.service_requests.find_one(
        {"id": rid, "tenant_id": tid, "customer_id": c["id"]}, {"_id": 0},
    )
    if not sr:
        raise HTTPException(404, "Request not found")
    if sr.get("paid_upfront"):
        return {"already_paid": True}
    order_id = sr.get("razorpay_order_id")
    if not order_id:
        return {"already_paid": False, "reason": "no_order"}
    provider = get_provider("razorpay")
    if not provider:
        raise HTTPException(503, "Razorpay is not configured")
    payments = await provider.fetch_order_payments(order_id)
    captured = next((p for p in payments if p.get("status") == "captured"), None)
    if not captured:
        return {"already_paid": False,
                "attempted_payments": len(payments)}
    # Amount safety-net — must match the order the SR was priced for.
    expected_paise = sr.get("razorpay_order_amount_paise")
    if expected_paise and int(captured.get("amount") or 0) != int(expected_paise):
        return {"already_paid": False, "reason": "amount_mismatch"}
    payment_id = captured.get("id")
    gid = sr.get("booking_group_id")
    if gid:
        siblings = await db.service_requests.find(
            {"tenant_id": tid, "booking_group_id": gid,
             "razorpay_order_id": order_id},
            {"_id": 0},
        ).to_list(50)
        flipped = 0
        for sib in siblings:
            flipped += 1 if await _mark_sr_paid_upfront(
                sib, payment_id,
                source="pay_and_book_razorpay_reconciled",
                actor={"id": c["id"], "name": c.get("name")},
            ) else 0
        return {"success": True, "reconciled": True,
                 "flipped": flipped, "sr_count": len(siblings)}
    flipped = await _mark_sr_paid_upfront(
        sr, payment_id,
        source="pay_and_book_razorpay_reconciled",
        actor={"id": c["id"], "name": c.get("name")},
    )
    return {"success": True, "reconciled": True,
             "flipped": 1 if flipped else 0}


# ══════════════════════════════════════════════════════════════════════
# Iter 202 · Multi-date Pay & Book
# ══════════════════════════════════════════════════════════════════════
# The customer picks 2-4 preferred dates in one go. The endpoint creates
# an SR per date, links them via `booking_group_id`, and returns the
# group so the wizard can call the group-order endpoint next. Wallet
# guard, duplicate guard and priority rules from single-date booking
# still apply per SR.

class MultiBookIn(BaseModel):
    service_category_type: Optional[Literal["home_service", "drop"]] = None
    waste_category: Optional[str] = None
    service_category: str = "bulk_pickup"
    dates: List[str] = Field(min_length=2, max_length=6)
    preferred_slot: Optional[str] = None
    address: str
    package_id: str
    description: Optional[str] = None
    photos: List[str] = Field(default_factory=list)
    extra_charge_ids: List[str] = Field(default_factory=list)


@router.post("/me/service-requests/multi-book")
async def me_multi_book(body: MultiBookIn,
                          c: dict = Depends(get_current_customer)):
    """Create N SRs (one per date) sharing a `booking_group_id`. Only
    supports NORMAL priority — HIGH/URGENT need admin scheduling and
    can't be pre-booked. Wallet & duplicate guards inherited from
    `me_create` are honoured — we call it in a loop to reuse them."""
    from customer_wallet_routes import MIN_BOOKING_BALANCE  # local import
    tid = c["tenant_id"]
    # Wallet guard up-front (single check — the inner calls will all
    # pass through the same guard, but this gives a clearer error).
    cust_row = await db.customers.find_one(
        {"id": c["id"]}, {"_id": 0, "wallet_balance": 1},
    )
    if float((cust_row or {}).get("wallet_balance") or 0) < MIN_BOOKING_BALANCE:
        raise HTTPException(
            402,
            f"Minimum wallet balance of ₹{int(MIN_BOOKING_BALANCE)} required "
            f"to book. Please top up from Wallet.",
        )
    # Dedupe dates while preserving order.
    dates = list(dict.fromkeys([d for d in body.dates if d]))
    if len(dates) < 2:
        raise HTTPException(400, "Pick at least 2 different dates for multi-booking")

    booking_group_id = new_id()
    created: list = []
    errors: list = []
    for d in dates:
        try:
            single = CustomerRequestIn(
                service_category_type=body.service_category_type,
                waste_category=body.waste_category,
                service_category=body.service_category,
                preferred_date=d,
                preferred_slot=body.preferred_slot,
                address=body.address,
                priority="NORMAL",
                package_id=body.package_id,
                description=body.description,
                photos=body.photos,
                extra_charge_ids=body.extra_charge_ids,
                paid_upfront=True,  # intent-only, honored by me_create
            )
            sr = await me_create(single, c)
            sr["booking_group_id"] = booking_group_id
            created.append(sr)
        except HTTPException as he:
            errors.append({"date": d, "error": he.detail, "code": he.status_code})
    if not created:
        # Iter 202 fix · return a plain-string detail so customerApi's
        # formatErr renders the first blocker (not "[object Object]").
        summary = ", ".join(f"{e['date']}: {e['error']}" for e in errors[:3])
        raise HTTPException(400,
            f"Multi-date booking failed. {summary}"
            + ("" if len(errors) <= 3 else f" (+{len(errors) - 3} more)"))
    # Iter 202 fix · booking_group_size reflects what was ACTUALLY
    # created, not what was requested — the group Razorpay order will
    # only bill for the surviving SRs.
    await db.service_requests.update_many(
        {"id": {"$in": [s["id"] for s in created]}, "tenant_id": tid},
        {"$set": {"booking_group_id": booking_group_id,
                    "booking_group_size": len(created)}},
    )
    for s in created:
        s["booking_group_size"] = len(created)
    return {
        "booking_group_id": booking_group_id,
        "requested_dates": dates,
        "created_count": len(created),
        "failed_count": len(errors),
        "errors": errors,
        "service_requests": [
            {"id": s["id"], "request_no": s.get("request_no"),
              "preferred_date": s.get("preferred_date")}
            for s in created
        ],
    }


@router.post("/me/service-requests/group/{gid}/razorpay-order")
async def me_group_razorpay_order(gid: str,
                                    c: dict = Depends(get_current_customer)):
    """Create ONE Razorpay Order for the combined total of every SR in
    a booking group. Idempotent — reuses the same order if the total
    is unchanged and no SR has already been paid."""
    from payment_providers import get_provider
    tid = c["tenant_id"]
    srs = await db.service_requests.find(
        {"tenant_id": tid, "customer_id": c["id"], "booking_group_id": gid},
        {"_id": 0},
    ).to_list(50)
    if not srs:
        raise HTTPException(404, "Booking group not found")
    if any(s.get("paid_upfront") for s in srs):
        return {"already_paid": True,
                 "order_id": srs[0].get("razorpay_order_id")}

    totals_per_sr: list = []
    grand_total = 0.0
    for sr in srs:
        t = await _sr_computed_total(sr)
        grand_total += t["grand_total"]
        totals_per_sr.append({
            "id": sr["id"], "request_no": sr.get("request_no"),
            "preferred_date": sr.get("preferred_date"),
            "grand_total": t["grand_total"],
        })
    if grand_total <= 0:
        raise HTTPException(400, "Total payable is zero — nothing to charge")
    amount_paise = int(round(grand_total * 100))

    provider = get_provider("razorpay")
    if not provider:
        raise HTTPException(503, "Razorpay is not configured")

    # Idempotency — if every SR already carries the same order_id and
    # amount, reuse it.
    existing_ids = {s.get("razorpay_order_id") for s in srs}
    existing_amounts = {s.get("razorpay_order_amount_paise") for s in srs}
    if len(existing_ids) == 1 and existing_amounts == {amount_paise}:
        existing = next(iter(existing_ids))
        if existing:
            return {
                "order_id": existing, "amount": amount_paise, "currency": "INR",
                "key_id": provider.key_id, "demo": provider.demo,
                "prefill": {"name": c.get("name"), "email": c.get("email"),
                              "contact": c.get("phone")},
                "reused": True,
                "booking_group_id": gid,
                "grand_total": grand_total,
                "per_sr": totals_per_sr,
            }

    order = await provider.create_order(
        amount=amount_paise, currency="INR",
        meta={"customer_id": c["id"], "booking_group_id": gid,
                "purpose": "pay_and_book_multi_date",
                "sr_count": len(srs)},
    )
    if not order or not order.get("order_id"):
        raise HTTPException(503, "Failed to create Razorpay order")
    await db.service_requests.update_many(
        {"tenant_id": tid, "booking_group_id": gid,
          "customer_id": c["id"]},
        {"$set": {
            "razorpay_order_id": order["order_id"],
            "razorpay_order_amount_paise": amount_paise,
            "razorpay_order_created_at": _utcnow().isoformat(),
        }},
    )
    for t in totals_per_sr:
        await db.service_requests.update_one(
            {"tenant_id": tid, "id": t["id"]}, {"$set": {"prepaid_amount": round(t["grand_total"], 2)}})
    return {
        "order_id": order["order_id"], "amount": amount_paise, "currency": "INR",
        "key_id": order.get("key_id"), "demo": order.get("demo", False),
        "checkout_url": order.get("checkout_url"),
        "prefill": {"name": c.get("name"), "email": c.get("email"),
                      "contact": c.get("phone")},
        "booking_group_id": gid,
        "grand_total": grand_total,
        "per_sr": totals_per_sr,
    }


@router.post("/me/service-requests/group/{gid}/refresh-payment")
async def me_group_refresh_payment(gid: str,
                                     c: dict = Depends(get_current_customer)):
    """Group-level reconciliation. Same semantics as the per-SR poll
    but reuses the SR-level helper against ONE unpaid member of the
    group (the flip helper propagates across siblings)."""
    tid = c["tenant_id"]
    # Iter 202 fix · pick an unpaid sibling so we actually reconcile the
    # remainder of the group. Falls back to any member if none unpaid.
    sr = await db.service_requests.find_one(
        {"tenant_id": tid, "customer_id": c["id"],
          "booking_group_id": gid,
          "paid_upfront": {"$ne": True}},
        {"_id": 0, "id": 1},
    ) or await db.service_requests.find_one(
        {"tenant_id": tid, "customer_id": c["id"], "booking_group_id": gid},
        {"_id": 0, "id": 1},
    )
    if not sr:
        raise HTTPException(404, "Booking group not found")
    return await me_sr_refresh_payment(sr["id"], c)


# ---------- Customer Bag Requests + Summary ----------
# Iter 57 — customer must acknowledge the Chain-of-Custody declaration
# before submitting a bag request. We bump the version whenever the
# legal wording changes so old acknowledgements can be re-consented.
BAG_REQUEST_ACK_VERSION = "2026-07-11-v1"
# Iter 58 — bag-request pricing + Razorpay flow. When no matching batch
# has ever been priced for this category+colour combo we fall back to
# this default so the customer always sees a live bill preview.
BAG_REQUEST_DEFAULT_UNIT_PRICE = 18.0


async def _bag_request_unit_price(tid: str, category: str,
                                    colour: Optional[str]) -> float:
    """Return the current unit price for a bag request. Uses the latest
    matching qr_batches (by category + optional colour) that still has
    stock; falls back to BAG_REQUEST_DEFAULT_UNIT_PRICE."""
    q: dict = {"tenant_id": tid, "waste_category": category, "stock_only": {"$ne": True}}
    if colour:
        q["colour_code"] = colour
    row = await db.qr_batches.find_one(q, {"_id": 0, "price_per_bag": 1},
                                          sort=[("created_at", -1)])
    if row and row.get("price_per_bag") is not None:
        return float(row["price_per_bag"])
    return BAG_REQUEST_DEFAULT_UNIT_PRICE


@router.get("/me/bag-requests/pricing")
async def me_bag_request_pricing(
    waste_category: str = "BMW",
    colour_code: Optional[str] = None,
    quantity: int = 10,
    c: dict = Depends(get_current_customer),
):
    """Live bill preview endpoint — the customer modal calls this every
    time the category, colour or quantity changes so the amount shown
    matches what will be billed on submit."""
    from qr_routes import _canonical_waste_category, _allowed_colours
    category = _canonical_waste_category(waste_category)
    if category not in ("BMW", "GENERAL"):
        raise HTTPException(400, "waste_category must be BMW or GENERAL")
    colour = (colour_code or "").strip().lower() or None
    if colour and colour not in _allowed_colours(category):
        raise HTTPException(
            400,
            f"colour_code for {category} must be one of {_allowed_colours(category)}",
        )
    if quantity < 1 or quantity > 500:
        raise HTTPException(400, "quantity out of range")
    unit = await _bag_request_unit_price(c["tenant_id"], category, colour)
    _bq = {"tenant_id": c["tenant_id"], "waste_category": category, "stock_only": {"$ne": True}}
    if colour:
        _bq["colour_code"] = colour
    _b = await db.qr_batches.find_one(_bq, {"_id": 0, "gst_rate": 1, "gst_inclusive": 1}, sort=[("created_at", -1)]) or {}
    from qr_billing import batch_gst, gst_split
    sp = gst_split(unit, quantity, *batch_gst(_b))
    return {"waste_category": category, "colour_code": colour,
            "quantity": quantity, "unit_price": unit,
            "subtotal": sp["taxable"], "gst_amount": sp["gst_amount"], "total": sp["total"],
            "gst_rate": sp["gst_rate"], "price_includes_gst": sp["gst_inclusive"],
            "currency": "INR"}


class MeBagRequestIn(BaseModel):
    waste_category: str = "BMW"
    colour_code: Optional[str] = "yellow"
    quantity: int = Field(ge=1, le=500)
    notes: Optional[str] = None
    acknowledged: bool = False
    acknowledgement_version: Optional[str] = None
    # Iter 58 — payment mode is now mandatory at request time.
    #  * "online" → Razorpay payment_link is generated; customer opens
    #    the hosted page (UPI apps, cards, netbanking, wallets).
    #  * "cod"    → paid to field staff on delivery; invoice stays
    #    `payment_status=unpaid` until office marks it collected.
    payment_mode: Literal["online"] = "online"


@router.post("/me/bag-requests")
async def me_create_bag_request(body: MeBagRequestIn,
                                  c: dict = Depends(get_current_customer)):
    """Customer-facing: 'Request New Bags' CTA on the dashboard.

    Enforces the Chain-of-Custody acknowledgement — front-end pre-ticks
    the checkbox but a hostile client could unset it, so we reject any
    submission that omits `acknowledged=True`.
    """
    if c.get("status") == "health_only":
        raise HTTPException(403, "Complete your profile to use waste-management services")
    if not body.acknowledged:
        raise HTTPException(
            400,
            "You must accept the QR-Coded Bag Request & Delivery "
            "Acknowledgement before submitting the request.",
        )
    # Canonicalise category + validate colour palette (mirrors qr_routes).
    from qr_routes import _canonical_waste_category, _allowed_colours
    category = _canonical_waste_category(body.waste_category)
    if category not in ("BMW", "GENERAL"):
        raise HTTPException(400, "waste_category must be BMW or GENERAL")
    allowed = _allowed_colours(category)
    colour = (body.colour_code or "").strip().lower()
    if colour and colour not in allowed:
        raise HTTPException(
            400, f"colour_code for {category} must be one of {allowed}",
        )
    if body.quantity not in (10, 20, 50, 100):
        # Soft guardrail — UI only exposes these four but keep the
        # backend permissive within the 1-500 range for legacy scripts.
        pass

    # Iter 67 — same-colour re-order guard: customer cannot request the
    # same colour while an in-flight request (pending/approved) or an
    # undelivered challan (assigned / out_for_delivery) still exists.
    inflight_req = await db.bag_requests.find_one(
        {"tenant_id": c["tenant_id"], "customer_id": c["id"],
          "waste_category": category, "colour_code": colour or None,
          "status": {"$in": ["pending", "approved", "awaiting_payment"]}},
        {"_id": 0, "id": 1, "request_no": 1},
    )
    if inflight_req:
        raise HTTPException(
            409,
            f"You already have a pending bag request "
            f"({inflight_req.get('request_no') or inflight_req.get('id')}) "
            f"for {category} · {(colour or '').upper()}. Please wait for it "
            f"to be delivered before requesting the same colour again.",
        )
    inflight_ch = await db.delivery_challans.find_one(
        {"tenant_id": c["tenant_id"], "customer_id": c["id"],
          "waste_category": category, "colour_code": colour or None,
          "status": {"$in": ["assigned", "out_for_delivery"]}},
        {"_id": 0, "challan_no": 1, "status": 1},
    )
    if inflight_ch:
        raise HTTPException(
            409,
            f"An undelivered challan ({inflight_ch['challan_no']}, "
            f"{inflight_ch['status']}) already covers {category} · "
            f"{(colour or '').upper()} for you. Wait for delivery before "
            f"re-ordering the same colour.",
        )

    # Iter 58 — compute the live bill + payment link at submit time.
    unit_price = await _bag_request_unit_price(c["tenant_id"], category, colour or None)
    _bq = {"tenant_id": c["tenant_id"], "waste_category": category, "stock_only": {"$ne": True}}
    if colour:
        _bq["colour_code"] = colour
    _b = await db.qr_batches.find_one(_bq, {"_id": 0, "gst_rate": 1, "gst_inclusive": 1}, sort=[("created_at", -1)]) or {}
    from qr_billing import batch_gst, gst_split
    total_amount = gst_split(unit_price, body.quantity, *batch_gst(_b))["total"]
    payment_link_url: Optional[str] = None
    rzp_payment_link_id: Optional[str] = None
    if body.payment_mode == "online" and total_amount > 0:
        try:
            from payment_providers import _rzp_client
            rzp = _rzp_client()
            if rzp is not None:
                plink = rzp.payment_link.create({
                    "amount": int(round(total_amount * 100)),
                    "currency": "INR",
                    "accept_partial": False,
                    "description":
                        f"Bag request · {category} · "
                        f"{(colour or '').upper()} · {body.quantity} bags",
                    "customer": {
                        "name": c.get("name") or "",
                        "contact": c.get("phone") or "",
                        "email": c.get("email") or "",
                    },
                    "notify": {"sms": bool(c.get("phone")),
                                "email": bool(c.get("email"))},
                    "reminder_enable": True,
                    "notes": {"kind": "bag_request",
                               "customer_id": c["id"],
                               "waste_category": category,
                               "colour_code": colour or ""},
                })
                payment_link_url = plink.get("short_url")
                rzp_payment_link_id = plink.get("id")
        except Exception as e:  # noqa: BLE001 — never fail the request submit
            import logging
            logging.getLogger(__name__).warning(
                "rzp payment_link failed for bag request: %s", e,
            )

    from qr_routes import qr_settings
    prepay = (await qr_settings(c["tenant_id"]))["require_prepaid_bag_request"] and total_amount > 0
    if prepay and not payment_link_url:
        raise HTTPException(503, "Online payment is unavailable right now. Please try again in a few minutes.")
    rid = new_id()
    now_iso = _utcnow().isoformat()
    # Iter 67 — public request number + 6-digit delivery PIN.
    from qr_routes import _next_bag_request_no, _new_delivery_pin
    request_no = await _next_bag_request_no(c["tenant_id"])
    delivery_pin = _new_delivery_pin()
    doc = {
        "id": rid, "tenant_id": c["tenant_id"], "customer_id": c["id"],
        "request_no": request_no,
        "customer_name": c.get("name"), "customer_phone": c.get("phone"),
        "customer_code": c.get("customer_code"),
        "waste_category": category,
        "colour_code": colour or None,
        "quantity": body.quantity,
        "notes": body.notes,
        "status": "awaiting_payment" if prepay else "pending",
        "prepay_required": prepay,
        "acknowledged": True,
        "acknowledgement_version": (
            body.acknowledgement_version or BAG_REQUEST_ACK_VERSION
        ),
        "acknowledged_at": now_iso,
        # payment
        "unit_price": unit_price,
        "total_amount": total_amount,
        "payment_mode": body.payment_mode,
        "payment_status": "unpaid",
        "payment_link_url": payment_link_url,
        "rzp_payment_link_id": rzp_payment_link_id,
        # Iter 67 — delivery PIN (visible to customer, office, and the
        # assigned field staff). Regenerable by office.
        "delivery_pin": delivery_pin,
        "delivery_pin_generated_at": now_iso,
        "created_at": now_iso,
    }
    await db.bag_requests.insert_one(doc)
    return {"id": rid, "request_no": request_no, "status": doc["status"], "prepay_required": prepay,
            "acknowledgement_version": doc["acknowledgement_version"],
            "unit_price": unit_price, "total_amount": total_amount,
            "payment_mode": body.payment_mode,
            "payment_status": "unpaid",
            "payment_link_url": payment_link_url,
            "delivery_pin": delivery_pin}


@router.post("/me/bag-requests/{rid}/refresh-payment")
async def me_refresh_bag_request_payment(rid: str,
                                            c: dict = Depends(get_current_customer)):
    """Poll Razorpay for the current status of the payment_link tied to
    the bag request. Called by the customer app after they close/return
    from the Razorpay hosted page. Flips `payment_status` → `paid` when
    the link is fully paid (webhook is authoritative but polling covers
    users who close the tab before the webhook lands)."""
    doc = await db.bag_requests.find_one(
        {"id": rid, "tenant_id": c["tenant_id"], "customer_id": c["id"]},
        {"_id": 0},
    )
    if not doc:
        raise HTTPException(404, "Request not found")
    if doc.get("payment_status") == "paid":
        return {"payment_status": "paid", "checked_at": _utcnow().isoformat()}
    plid = doc.get("rzp_payment_link_id")
    if not plid:
        return {"payment_status": doc.get("payment_status") or "unpaid"}
    try:
        from payment_providers import _rzp_client
        rzp = _rzp_client()
        if rzp is None:
            return {"payment_status": doc.get("payment_status") or "unpaid"}
        link = rzp.payment_link.fetch(plid)
        rzp_status = (link or {}).get("status")  # created|partially_paid|paid|expired|cancelled
        if rzp_status == "paid":
            await db.bag_requests.update_one(
                {"id": rid, "tenant_id": c["tenant_id"]},
                {"$set": {"payment_status": "paid",
                            "paid_at": _utcnow().isoformat(),
                            "rzp_payment_link_status": rzp_status,
                            **({"status": "pending"} if doc.get("status") == "awaiting_payment" else {})}},
            )
            return {"payment_status": "paid",
                    "checked_at": _utcnow().isoformat()}
        if rzp_status in ("expired", "cancelled") and doc.get("status") == "awaiting_payment":
            await db.bag_requests.update_one({"id": rid, "status": "awaiting_payment"},
                                             {"$set": {"status": "payment_failed", "rzp_payment_link_status": rzp_status}})
        return {"payment_status": doc.get("payment_status") or "unpaid",
                "rzp_status": rzp_status,
                "checked_at": _utcnow().isoformat()}
    except Exception as e:  # noqa: BLE001
        import logging
        logging.getLogger(__name__).warning(
            "rzp payment_link.fetch failed: %s", e,
        )
        return {"payment_status": doc.get("payment_status") or "unpaid"}


@router.get("/me/bag-requests")
async def me_list_bag_requests(c: dict = Depends(get_current_customer)):
    return await db.bag_requests.find(
        {"tenant_id": c["tenant_id"], "customer_id": c["id"]},
        {"_id": 0},
    ).sort("created_at", -1).to_list(200)


@router.get("/me/bags/summary")
async def me_bag_summary(c: dict = Depends(get_current_customer)):
    """Bag balance widget for the customer dashboard."""
    tid = c["tenant_id"]
    pipeline = [
        {"$match": {"tenant_id": tid, "customer_id": c["id"]}},
        {"$group": {"_id": "$status", "count": {"$sum": 1}}},
    ]
    by_status: dict = {"generated": 0, "assigned": 0, "delivered": 0,
                         "collected": 0, "missing": 0}
    async for r in db.qr_bags.aggregate(pipeline):
        by_status[r["_id"]] = r["count"]
    assigned = by_status["assigned"] + by_status["delivered"]
    pending = await db.bag_requests.count_documents(
        {"tenant_id": tid, "customer_id": c["id"], "status": "pending"},
    )
    return {
        "available_bags": assigned,        # not yet collected
        "total_assigned": assigned + by_status["collected"],
        "total_collected": by_status["collected"],
        "pending_requests": pending,
        # Iter 60 — pending bag deliveries (challans assigned to a field
        # staff but not yet handed over). Surfaced separately so the
        # customer dashboard can nudge them when a service is scheduled
        # and there are bags in-transit that must arrive first.
        "pending_deliveries": await db.delivery_challans.count_documents(
            {"tenant_id": tid, "customer_id": c["id"],
              "status": {"$in": ["assigned", "draft"]}},
        ),
    }


@router.get("/me/bags/delivery-alerts")
async def me_bag_delivery_alerts(c: dict = Depends(get_current_customer)):
    """Iter 60 — banner data for the customer dashboard/services pages.

    Returns a payload the UI can render as a warning strip whenever the
    customer has an upcoming/ongoing service request AND at least one
    delivery challan still in `draft`/`assigned` (i.e. bags haven't
    physically arrived yet). Keeps them from being surprised when the
    field staff shows up to collect and they don't have the QR bags.
    """
    tid = c["tenant_id"]
    today = _utcnow().date().isoformat()
    upcoming = await db.service_requests.count_documents({
        "tenant_id": tid, "customer_id": c["id"],
        "status": {"$in": ["APPROVED", "SCHEDULED", "IN_PROGRESS"]},
        "$or": [
            {"scheduled_date": {"$gte": today}},
            {"scheduled_date": None},
        ],
    })
    pending_challans = await db.delivery_challans.find(
        {"tenant_id": tid, "customer_id": c["id"],
          "status": {"$in": ["draft", "assigned"]}},
        {"_id": 0, "bag_ids": 0},
    ).sort("delivery_date", 1).to_list(20)
    return {
        "upcoming_service_count": upcoming,
        "pending_delivery_count": len(pending_challans),
        "should_alert": upcoming > 0 and len(pending_challans) > 0,
        "pending_deliveries": pending_challans,
    }


@router.get("/me/bags/history")
async def me_bag_history(c: dict = Depends(get_current_customer)):
    """List all challans + their bag QR ranges for the Bag History tab."""
    return await db.delivery_challans.find(
        {"tenant_id": c["tenant_id"], "customer_id": c["id"]},
        {"_id": 0, "bag_ids": 0},
    ).sort("created_at", -1).to_list(200)
