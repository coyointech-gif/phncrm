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

from datetime import datetime, timezone, timedelta, date
from typing import Optional, List, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from payment_summary import attach_sr_payments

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
SOURCES = ["admin", "customer_app", "phone", "walkin", "email", "complaint", "service_due"]
DEFAULT_RESPONSE_SLA_H = 4
DEFAULT_COMPLETION_SLA_H = 48


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse(v):
    if not v:
        return None
    try:
        dt = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except Exception:
        return None
    # Iter 203 fix · normalise naive timestamps to UTC-aware so
    # subtraction against `_utcnow()` (tz-aware) never raises
    # "can't subtract offset-naive and offset-aware datetimes".
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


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


_TASK_FIELDS = {"_id": 0, "id": 1, "status": 1, "start_time": 1,
                "started_at": 1, "started_by_staff_name": 1,
                "started_by_staff_id": 1, "assigned_staff_name": 1,
                "assigned_vehicle_id": 1, "route_id": 1, "date": 1,
                "sequence": 1, "end_time": 1, "completed_at": 1,
                "arrival_time": 1}
_SR_INV_FIELDS = {"_id": 0, "id": 1, "invoice_no": 1, "status": 1,
                  "payment_status": 1, "total": 1, "subtotal": 1,
                  "tax_total": 1, "issued_at": 1, "issued_date": 1,
                  "issued_on": 1, "paid_at": 1, "excess_kg": 1,
                  "excess_total": 1, "excess_lines": 1,
                  "prepaid": 1, "payment_source": 1,
                  "pdf_url": 1, "public_pay_url": 1,
                  "auto_from_request": 1}


async def _id_map(coll, tid: str, ids: set, proj: dict) -> dict:
    ids = [i for i in ids if i]
    if not ids:
        return {}
    return {d["id"]: d async for d in coll.find({"tenant_id": tid, "id": {"$in": ids}}, proj)}


async def _enrich_many(tid: str, rows: list) -> list:
    """Batch version of _enrich — one query per lookup type instead of per row."""
    pre = {
        "extras": await _id_map(db.extra_charges, tid,
                                {x for r in rows for x in (r.get("extra_charge_ids") or [])},
                                {"_id": 0, "id": 1, "type": 1, "amount": 1, "description": 1, "priority": 1}),
        "pkgs": await _id_map(db.packages, tid,
                              {r.get("package_id") for r in rows if not r.get("package_price")},
                              {"_id": 0, "id": 1, "price": 1, "name": 1, "billing_cycle": 1}),
        "tasks": await _id_map(db.tasks, tid, {r.get("task_id") for r in rows}, _TASK_FIELDS),
        "invs": await _id_map(db.invoices, tid,
                              {r.get("invoice_id") or r.get("draft_invoice_id") for r in rows}, _SR_INV_FIELDS),
    }
    return [await _enrich(r, pre) for r in rows]


async def _enrich(sr: dict, pre: Optional[dict] = None) -> dict:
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
    # Iter 199 — extra_charges summary (name + amount) for the operations
    # SR-detail view so the office can see exactly what the customer
    # confirmed at booking time.
    extra_ids = sr.get("extra_charge_ids") or []
    if extra_ids:
        if pre is not None:
            rows = [pre["extras"][i] for i in extra_ids if i in pre["extras"]]
        else:
            rows = await db.extra_charges.find(
                {"tenant_id": sr.get("tenant_id"), "id": {"$in": extra_ids}},
                {"_id": 0, "id": 1, "type": 1, "amount": 1,
                 "description": 1, "priority": 1},
            ).to_list(len(extra_ids) + 5)
        sr["extra_charges"] = [{
            "id": r["id"],
            "label": r.get("description") or r.get("type") or "Extra",
            "amount": float(r.get("amount") or 0),
            "priority": r.get("priority"),
        } for r in rows]
        sr["extra_charges_total"] = round(
            sum(x["amount"] for x in sr["extra_charges"]), 2,
        )
    else:
        sr["extra_charges"] = []
        sr["extra_charges_total"] = 0.0
    # Iter 199 — package snapshot (name + price) already stored on SR, but
    # expose the current package price for the "Confirmed package" panel.
    if sr.get("package_id") and not sr.get("package_price"):
        pkg = pre["pkgs"].get(sr["package_id"]) if pre is not None else await db.packages.find_one(
            {"tenant_id": sr.get("tenant_id"), "id": sr["package_id"]},
            {"_id": 0, "price": 1, "name": 1, "billing_cycle": 1},
        )
        if pkg:
            sr["package_price"] = float(pkg.get("price") or 0)
            if not sr.get("package_name"):
                sr["package_name"] = pkg.get("name")
            sr["package_billing_cycle"] = pkg.get("billing_cycle")
    # Iter 200 — pre-service payable summary + task-start snapshot +
    # after-service invoice snapshot. Powers the Operations SR detail
    # panels: total payable before schedule, live "job started" details
    # from the field-staff app, and the resulting invoice once billed.
    # Iter 203 fix · payable_total = null when neither package nor
    # extras nor quote present — prevents misleading ₹0 on list cards.
    _pkg_price = sr.get("package_price")
    _extras_total = sr.get("extra_charges_total") or 0
    if _pkg_price is None and not _extras_total and not sr.get("quote_amount"):
        sr["payable_total"] = None
    else:
        sr["payable_total"] = round(
            float(_pkg_price or 0) + float(_extras_total), 2,
        )
    if sr.get("task_id"):
        task = pre["tasks"].get(sr["task_id"]) if pre is not None else await db.tasks.find_one(
            {"tenant_id": sr.get("tenant_id"), "id": sr["task_id"]}, _TASK_FIELDS)
        if task:
            sr["task"] = {
                "id": task.get("id"),
                "status": task.get("status"),
                "started_at": task.get("started_at") or task.get("start_time"),
                "started_by_staff_name": task.get("started_by_staff_name")
                                              or task.get("assigned_staff_name"),
                "arrival_time": task.get("arrival_time"),
                "completed_at": task.get("completed_at") or task.get("end_time"),
                "date": task.get("date"),
                "sequence": task.get("sequence"),
            }
    # Invoice snapshot — prefer finalised invoice_id, fall back to draft.
    inv_id = sr.get("invoice_id") or sr.get("draft_invoice_id")
    if inv_id:
        inv = pre["invs"].get(inv_id) if pre is not None else await db.invoices.find_one(
            {"tenant_id": sr.get("tenant_id"), "id": inv_id}, _SR_INV_FIELDS)
        if inv:
            sr["invoice"] = inv
    return sr


# ============================================================
# Admin-side endpoints
# ============================================================

class ServiceRequestIn(BaseModel):
    customer_id: str
    service_category: str  # e.g., "bulk_pickup", "biomedical", "organic", ...
    service_category_type: Literal["home_service", "drop"] = "home_service"
    waste_category: Optional[str] = None
    preferred_date: Optional[str] = None  # YYYY-MM-DD — if omitted, computed from zone
    preferred_slot: Optional[str] = None  # "09:00-12:00"
    priority: str = "NORMAL"
    package_id: str  # mandatory per product spec
    description: Optional[str] = None
    photos: List[str] = Field(default_factory=list)
    estimated_weight_kg: Optional[float] = None
    extra_charge_ids: List[str] = Field(default_factory=list)
    source: str = "admin"
    override_date: bool = False  # admin-only override of system schedule
    override_booking_limit: bool = False
    # Iter 243 · Gig-partner marketplace
    allow_partners: Optional[bool] = None   # None → use tenant default
    is_urgent: bool = False                  # medical / urgent (gig dispatch)
    package_change_reason: Optional[str] = None  # required when office picks a non-assigned package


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
    # Iter 220h — an office staff can be assigned to SUPERVISE this SR.
    # Different from Fixed Responsibility (which lives on the customer);
    # this is per-SR and shown in the SR list + detail views.
    supervising_office_staff_id: Optional[str] = None


class ReassignIn(BaseModel):
    assigned_staff_id: Optional[str] = None
    assigned_vehicle_id: Optional[str] = None
    collection_team_id: Optional[str] = None
    reason: str = Field(min_length=3, max_length=500)


class RescheduleIn(BaseModel):
    """New date + time + reason. Notifies customer (in-app + email) and
    both the previous and any newly-assigned staff."""
    new_date: str = Field(min_length=1)      # YYYY-MM-DD
    new_slot: Optional[str] = None            # e.g. "09:00-11:00"
    reason: str = Field(min_length=3, max_length=500)
    notify_customer: bool = True
    notify_staff: bool = True


class DeleteIn(BaseModel):
    """Reason is now mandatory (user request iter 39). Recorded on the doc
    AND in a durable audit row so a deleted SR always tells its own story."""
    reason: str = Field(min_length=3, max_length=500)


class WhatsAppIn(BaseModel):
    message: Optional[str] = None  # if not provided, use template
    mode: str = "manual"  # "manual" = agent opens wa.me | "api" = backend simulates API send


class CancelIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _norm_day(s: str) -> str:
    """Normalise any weekday string ('Mon', 'mon', 'monday', 'MONDAY') to a
    3-letter lowercase code so DB-stored schedule days match runtime checks
    regardless of how they were saved historically."""
    return (s or "").strip().lower()[:3]


def _matches_today(weekday_idx: int, sched_days: set) -> bool:
    """True if today's weekday (0=Mon..6=Sun) appears in `sched_days`,
    where sched_days entries are normalised via `_norm_day` already."""
    return _WEEKDAYS[weekday_idx][:3] in sched_days


def _drop_date_active(cand_date, drop_loc: dict) -> bool:
    """Check if `cand_date` is a valid pickup date at the given `drop_loc` —
    enforces:
      • cand_date >= start_date (when set)
      • cand_date.weekday() ∈ available_days
      • cand_date NOT in blocked_dates
      • for schedule_type == 'alternate_week': cand_date sits on an "on" week
        anchored at start_date (every 2nd matching weekday).
      • for schedule_type == 'weekly' (or anything else): every matching
        weekday inside the window is valid.
    `cand_date` is a `datetime.date` and `drop_loc` is the raw mongo dict.
    """
    avail = {_norm_day(x) for x in (drop_loc.get("available_days") or [])}
    if not avail or not _matches_today(cand_date.weekday(), avail):
        return False
    if cand_date.isoformat() in (drop_loc.get("blocked_dates") or []):
        return False
    start_iso = drop_loc.get("start_date")
    start_d = None
    if start_iso:
        try:
            start_d = datetime.fromisoformat(start_iso).date()
        except Exception:
            start_d = None
    if start_d and cand_date < start_d:
        return False
    if (drop_loc.get("schedule_type") or "weekly") == "alternate_week" and start_d:
        # On-week iff full-week-offset is even.
        weeks = (cand_date - start_d).days // 7
        if weeks < 0 or weeks % 2 != 0:
            return False
    return True


def _to_ts(s: Optional[str]) -> int:
    """Parse ISO timestamp → unix epoch (int). Returns 0 on failure."""
    try:
        if not s:
            return 0
        return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
    except Exception:
        return 0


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
            sched_days.add(_norm_day(d))
    if not sched_days:
        return None
    today = _utcnow().date()
    for i in range(1, 15):  # search 2 weeks ahead
        candidate = today + timedelta(days=i)
        if _matches_today(candidate.weekday(), sched_days):
            return candidate.isoformat()
    return None


def _gmap_url(lat: Optional[float], lng: Optional[float]) -> Optional[str]:
    if lat is None or lng is None:
        return None
    return f"https://www.google.com/maps?q={lat},{lng}"


async def _validate_request(tid: str, body: ServiceRequestIn):
    if body.priority not in PRIORITIES + ["EMERGENCY"]:
        raise HTTPException(400, f"priority must be one of {PRIORITIES + ['EMERGENCY']}")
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


# ---------- Bill preview (full bill before confirm) ----------
class BillPreviewIn(BaseModel):
    customer_id: Optional[str] = None
    package_id: str
    service_category_type: Literal["home_service", "drop"] = "home_service"
    priority: str = "NORMAL"
    extra_charge_ids: List[str] = Field(default_factory=list)


@router.post("/service-requests/preview-bill")
async def preview_bill(body: BillPreviewIn, user: dict = Depends(get_current_user)):
    """Return a full bill breakdown for the SR confirm step:
       package_price, charge lines (priority-mapped + manual selections), total.
       Customer-side and admin both call this before confirming."""
    tid = user["tenant_id"]
    pkg = await db.packages.find_one(
        {"id": body.package_id, "tenant_id": tid}, {"_id": 0},
    )
    if not pkg:
        raise HTTPException(404, "Package not found")

    is_drop = (body.service_category_type == "drop")
    priority = "NORMAL" if is_drop else (body.priority or "NORMAL")
    prio_match = "URGENT" if priority == "EMERGENCY" else priority

    # Auto-charge mapped to priority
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
                "id": ec["id"],
                "type": ec.get("type"),
                "description": ec.get("description") or ec.get("type", ""),
                "amount": float(ec.get("amount") or 0),
                "auto": (ec.get("priority") == prio_match),
            })

    package_price = float(pkg.get("price") or 0)
    charges_total = sum(c["amount"] for c in charges)
    total = round(package_price + charges_total, 2)
    return {
        "package": {"id": pkg["id"], "name": pkg.get("name"),
                     "price": package_price,
                     "service_category_type": pkg.get("service_category_type")},
        "priority": priority,
        "service_category_type": body.service_category_type,
        "is_drop": is_drop,
        "charges": charges,
        "package_price": package_price,
        "charges_total": round(charges_total, 2),
        "total": total,
    }


@router.post("/service-requests")
async def create_request(body: ServiceRequestIn,
                          user: dict = Depends(require_roles(*_MANAGE))):
    tid = user["tenant_id"]
    c, pkg = await _validate_request(tid, body)
    assigned_pkg = c.get("package_id") or None
    if assigned_pkg and not await db.packages.find_one({"id": assigned_pkg, "tenant_id": tid}, {"_id": 1}):
        assigned_pkg = None  # dangling reference to a deleted package
    pkg_changed = bool(assigned_pkg and body.package_id != assigned_pkg)
    change_reason = (body.package_change_reason or "").strip() or None
    if pkg_changed and body.source == "admin" and not (change_reason and len(change_reason) >= 3):
        raise HTTPException(400, "Give a reason for choosing a different package than the customer's assigned one")

    # ---- Business rules ---------------------------------------------------
    # DROP service has no priority → coerce to NORMAL.
    is_drop = (body.service_category_type == "drop")
    priority = "NORMAL" if is_drop else (body.priority or "NORMAL")
    needs_admin_confirm = priority in ("HIGH", "URGENT", "EMERGENCY")

    # Auto-attach the priority's mapped extra charge (idempotent).
    extra_charge_ids = list(body.extra_charge_ids or [])
    prio_match = "URGENT" if priority == "EMERGENCY" else priority
    prio_charge = await db.extra_charges.find_one(
        {"tenant_id": tid, "priority": prio_match}, {"_id": 0, "id": 1},
    )
    if prio_charge and prio_charge["id"] not in extra_charge_ids:
        extra_charge_ids.append(prio_charge["id"])

    # ---- Auto-filled from customer — NO manual address allowed ----
    auto_address = c.get("address") or ""
    latitude = c.get("latitude")
    longitude = c.get("longitude")
    map_url = _gmap_url(latitude, longitude)
    vehicle_access = c.get("vehicle_access")
    ward_id = c.get("ward_id")
    zone_id = c.get("zone_id")

    # ---- Auto-compute collection date ----
    next_date = await _next_collection_date(tid, c)
    if needs_admin_confirm:
        # HIGH / EMERGENCY → date is decided by admin later.
        preferred_date = None
    elif body.preferred_date:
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

    # Holiday block — reject if the picked/auto-picked date is a holiday
    # for this customer's zone/LSGD/district. Superadmin/admin can bypass
    # by passing `override_date=true` (reusing the existing override lever).
    if preferred_date and not (body.override_date and user["role"] in (ROLE_SUPERADMIN, ROLE_ADMIN)):
        from master_routes import is_customer_holiday
        if await is_customer_holiday(tid, body.customer_id, preferred_date):
            raise HTTPException(
                400,
                f"{preferred_date} is a holiday for this customer's area. "
                "Pick a different date, or admin can pass override_date=true to force.",
            )
    from booking_rules_routes import check_booking
    booking_override = await check_booking(tid, body.customer_id, preferred_date, staff=True, override=body.override_booking_limit)

    cfg = await _sla_cfg(tid)
    now = _utcnow()
    resp_due = now + timedelta(hours=cfg["response_sla_hours"])
    comp_due = now + timedelta(hours=cfg["completion_sla_hours"])

    # Iter 132 — widened duplicate guard. Rule: a customer can't have
    # more than ONE open waste-collection SR on the same day, regardless
    # of package. Previously the guard was per (customer, package, date)
    # which let staff accidentally create two collection SRs for the
    # same customer under different packages. Drop-mode SRs are exempt
    # because a customer may drop different waste categories at
    # different drop points on the same day.
    # Iter 132 fix — only admin/superadmin can force via override_date;
    # office/coordinator/manager cannot bypass the same-day rule.
    can_force = user.get("role") in ("admin", "superadmin")
    force_bypass = body.override_date and can_force
    if preferred_date and not force_bypass and not is_drop:
        dup = await db.service_requests.find_one(
            {"tenant_id": tid, "customer_id": body.customer_id,
              "preferred_date": preferred_date,
              "service_category_type": {"$ne": "drop"},
              "status": {"$in": ["NEW", "QUOTED", "APPROVED",
                                  "SCHEDULED", "IN_PROGRESS"]}},
            {"_id": 0, "request_no": 1, "status": 1, "package_name": 1},
        )
        if dup:
            raise HTTPException(
                409,
                f"Duplicate SR: {dup['request_no']} ({dup['status']}) "
                f"already has this customer scheduled for a "
                f"collection on {preferred_date}"
                + (f" [{dup.get('package_name')}]" if dup.get("package_name") else "")
                + ". Set override_date=true to force.",
            )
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
        "priority": priority,
        "service_category_type": body.service_category_type or "home_service",
        "waste_category": body.waste_category,
        "extra_charge_ids": extra_charge_ids,
        "requires_admin_confirmation": needs_admin_confirm,
        "description": body.description,
        "photos": body.photos,
        "estimated_weight_kg": body.estimated_weight_kg,
        "assigned_package_id": assigned_pkg,
        "package_changed": pkg_changed,
        "package_change_reason": change_reason if pkg_changed else None,
        "source": body.source if body.source in SOURCES else "admin",
        "booking_override": booking_override,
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
    # Iter 243 · Gig-partner marketplace defaults
    try:
        from gig_partners_routes import get_settings as _gig_settings
        gig_s = await _gig_settings(tid)
        doc["allow_partners"] = (gig_s.get("default_allow_partners", True)
                                   if body.allow_partners is None
                                   else bool(body.allow_partners))
    except Exception:  # noqa: BLE001
        doc["allow_partners"] = bool(body.allow_partners) if body.allow_partners is not None else True
    doc["is_urgent"] = bool(body.is_urgent)
    doc["gig_dispatch_state"] = None
    doc["gig_partner_id"] = None
    await db.service_requests.insert_one(doc)
    await audit(tid, user["id"], "service_request.create", doc["id"],
                meta={"customer_id": body.customer_id, "priority": body.priority,
                       "date": preferred_date, "auto_filled": True})
    return await _enrich(doc)


async def _next_request_no(tid: str) -> str:
    y = _utcnow().strftime("%y")
    counter_id = f"service_request_{tid}_{y}"
    # Iter 199 fix — seed the counter from max(existing SRnnnnn) the first
    # time we run this year, so freshly-issued numbers can never collide
    # with legacy/seeded request_nos inserted outside this counter. After
    # the first successful seed we go straight to the incremental $inc.
    existing = await db.counters.find_one({"_id": counter_id}, {"_id": 0, "seq": 1})
    if not existing:
        prefix = f"SR{y}"
        top = await db.service_requests.find_one(
            {"tenant_id": tid, "request_no": {"$regex": f"^{prefix}\\d{{5}}$"}},
            {"_id": 0, "request_no": 1},
            sort=[("request_no", -1)],
        )
        seed_from = 0
        if top and top.get("request_no", "").startswith(prefix):
            try:
                seed_from = int(top["request_no"][len(prefix):])
            except ValueError:
                seed_from = 0
        # upsert-only when missing; ignore races.
        await db.counters.update_one(
            {"_id": counter_id},
            {"$setOnInsert": {"seq": seed_from}},
            upsert=True,
        )
    seq_doc = await db.counters.find_one_and_update(
        {"_id": counter_id},
        {"$inc": {"seq": 1}},
        upsert=True, return_document=True,
    )
    return f"SR{y}{(seq_doc or {}).get('seq', 1):05d}"


@router.get("/service-requests")
async def list_requests(status: Optional[str] = None, priority: Optional[str] = None,
                         customer_id: Optional[str] = None,
                         from_date: Optional[str] = None, to_date: Optional[str] = None,
                         overdue: Optional[bool] = None,
                         include_deleted: bool = False,
                         prepaid_first: bool = True,
                         payment: Optional[Literal["prepaid", "paid", "unpaid"]] = None,
                         user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if status:
        q["status"] = status
    elif not include_deleted:
        # Hide soft-deleted SRs from the default list view
        q["status"] = {"$ne": "DELETED"}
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
        # A request belongs in the date window if EITHER its preferred date OR
        # its locked scheduled date falls inside the range — that way the week
        # strip in Operations shows requests bucketed by whichever date ops
        # cares about for that row.
        q["$or"] = [{"preferred_date": rng}, {"scheduled_date": rng}]
    # Iter 91 — cap raised from 2000 → 100000 so busy tenants never truncate.
    rows = await db.service_requests.find(q, {"_id": 0}).sort(
        "created_at", -1
    ).to_list(100000)
    rows = await _enrich_many(user["tenant_id"], rows)
    # Iter 74 — attach each customer's declared primary_waste_types (as
    # display names) so the office SR list can render a chip row next
    # to the customer name. Batch-fetched to keep this O(1) not O(N).
    tid = user["tenant_id"]
    cust_ids = list({r.get("customer_id") for r in rows if r.get("customer_id")})
    if cust_ids:
        cust_pw = {}
        async for c in db.customers.find(
            {"tenant_id": tid, "id": {"$in": cust_ids}},
            {"_id": 0, "id": 1, "primary_waste_types": 1,
              "auto_schedule_frequency": 1,
              # Iter 220h — join Fixed Responsibility (Assign Field &
              # Office Staff) so the SR list can show the customer's
              # assigned staff even when the SR itself hasn't been
              # scheduled yet.
              "responsible_field_staff_id": 1,
              "responsible_field_staff_name": 1,
              "responsible_office_staff_id": 1,
              "responsible_office_staff_name": 1},
        ):
            cust_pw[c["id"]] = {
                "pw": c.get("primary_waste_types") or [],
                "freq": c.get("auto_schedule_frequency") or "on_demand",
                "rf_id": c.get("responsible_field_staff_id"),
                "rf_name": c.get("responsible_field_staff_name"),
                "ro_id": c.get("responsible_office_staff_id"),
                "ro_name": c.get("responsible_office_staff_name"),
            }
        all_pw_ids = {pw for v in cust_pw.values() for pw in v["pw"]}
        pw_names = {}
        if all_pw_ids:
            async for wt in db.waste_types.find(
                {"status": {"$ne": "inactive"}, "tenant_id": tid, "id": {"$in": list(all_pw_ids)}},
                {"_id": 0, "id": 1, "waste_name": 1, "name": 1, "subcategory": 1},
            ):
                pw_names[wt["id"]] = (wt.get("waste_name") or wt.get("name")
                                        or wt.get("subcategory"))
        for r in rows:
            cinfo = cust_pw.get(r.get("customer_id")) or {"pw": [], "freq": "on_demand"}
            r["primary_waste_names"] = [
                pw_names[pw] for pw in cinfo["pw"] if pw in pw_names
            ]
            r["customer_auto_schedule_frequency"] = cinfo["freq"]
            # Iter 220h — surface Fixed Responsibility on every SR row.
            r.setdefault("responsible_field_staff_id", cinfo.get("rf_id"))
            r.setdefault("responsible_field_staff_name", cinfo.get("rf_name"))
            r.setdefault("responsible_office_staff_id", cinfo.get("ro_id"))
            r.setdefault("responsible_office_staff_name", cinfo.get("ro_name"))
    if overdue:
        rows = [r for r in rows if r["is_overdue_response"] or r["is_overdue_completion"]]
    from service_delay import waste_last_dates, delay_info, dues_by_customer, due_info
    _wl = await waste_last_dates(tid, cust_ids)
    _du = await dues_by_customer(tid)
    for r in rows:
        r["service_delay"] = delay_info(_wl.get(r.get("customer_id")))
        r["customer_due"] = due_info(_du.get(r.get("customer_id")))
    await attach_sr_payments(tid, rows)
    if payment == "paid":
        rows = [r for r in rows if r["payment"]["state"] in ("paid", "prepaid")]
    elif payment:
        rows = [r for r in rows if r["payment"]["state"] == payment]
    for r in rows:
        r["prepaid"] = r["payment"]["prepaid"]
    # Spec: HIGH/URGENT pinned to top until completed
    _PRIO = {"URGENT": 0, "HIGH": 1, "NORMAL": 2, "LOW": 3}
    _STATUS_RANK = {"NEW": 0, "QUOTED": 0, "APPROVED": 0, "SCHEDULED": 0,
                     "IN_PROGRESS": 0, "COMPLETED": 1,
                     "CANCELLED": 1, "REJECTED": 1}
    # Iter 243 · Prepaid-first — when enabled, every prepaid SR floats
    # to the top of its status bucket, sorted by paid_at / created_at
    # (oldest paid at the top so ops can clear the queue FIFO). Toggle
    # off via ?prepaid_first=false for the legacy flat view.
    def _paid_ts(r):
        return _to_ts(r.get("paid_at") or r.get("created_at"))
    rows.sort(key=lambda r: (
        _STATUS_RANK.get(r.get("status"), 0),
        0 if (prepaid_first and bool(r.get("prepaid"))) else 1,
        _PRIO.get(r.get("priority"), 9),
        -(_to_ts(r.get("created_at"))) if not (prepaid_first and bool(r.get("prepaid"))) else _paid_ts(r),
    ))
    return rows


@router.get("/service-requests/{rid}")
async def get_request(rid: str, user: dict = Depends(get_current_user)):
    sr = await db.service_requests.find_one(
        {"id": rid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not sr:
        raise HTTPException(404, "Not found")
    return await _enrich(sr)


@router.delete("/service-requests/{rid}")
async def delete_request(rid: str, body: DeleteIn, hard: bool = False,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    """Delete a service request. Soft-delete by default (status → DELETED,
    hidden from lists). Super-admin can hard-delete with `?hard=true`
    but only when the SR is in a terminal state (COMPLETED / CANCELLED /
    REJECTED) — active SRs must be cancelled first to preserve
    downstream billing / task references.

    `reason` is now REQUIRED (iter 39 spec) and recorded on the doc, the
    events stream, and the audit collection so the SR always tells its
    own story.
    """
    sr = await db.service_requests.find_one(
        {"id": rid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not sr:
        raise HTTPException(404, "Not found")

    if hard:
        if user["role"] != ROLE_SUPERADMIN:
            raise HTTPException(403, "Only super-admin can hard-delete")
        if sr.get("status") not in ("COMPLETED", "CANCELLED", "REJECTED", "DELETED"):
            raise HTTPException(
                400,
                f"Cannot hard-delete an active request (state={sr.get('status')}). "
                "Cancel it first.",
            )
        # cascade-safe cleanup — detach linked tasks (don't purge them)
        await db.tasks.update_many(
            {"tenant_id": user["tenant_id"], "service_request_id": rid},
            {"$set": {"service_request_id": None, "sr_detached_at": now_iso()}},
        )
        await db.service_requests.delete_one({"id": rid, "tenant_id": user["tenant_id"]})
        # Purge dangling references so customer dashboard + notifications
        # never surface a hard-deleted SR.
        await db.notifications.delete_many(
            {"tenant_id": user["tenant_id"], "service_request_id": rid},
        )
        await audit(user["tenant_id"], user["id"], "sr.hard_delete", rid,
                    meta={"reason": body.reason, "request_no": sr.get("request_no"),
                          "customer_name": sr.get("customer_name")})
        return {"success": True, "hard_deleted": True}

    # Soft-delete + detach linked tasks so downstream dashboards don't
    # display a dangling reference to a DELETED SR.
    now = now_iso()
    await db.service_requests.update_one(
        {"id": rid, "tenant_id": user["tenant_id"]},
        {"$set": {
            "status": "DELETED",
            "deleted_at": now,
            "deleted_by": user["id"],
            "deleted_by_name": user.get("name") or user.get("email"),
            "delete_reason": body.reason,
        }, "$push": {"events": {
            "ts": _utcnow().isoformat(), "type": "deleted",
            "actor": user["id"], "actor_name": user.get("name"),
            "reason": body.reason,
        }}},
    )
    await db.tasks.update_many(
        {"tenant_id": user["tenant_id"], "service_request_id": rid,
          "status": {"$in": ["pending", "scheduled"]}},
        {"$set": {"sr_detached_at": now, "sr_deleted": True}},
    )
    # Mark related notifications as dismissed so they drop off the customer
    # dashboard / bell menu — cheaper than deleting and preserves history.
    await db.notifications.update_many(
        {"tenant_id": user["tenant_id"], "service_request_id": rid,
          "dismissed_at": None},
        {"$set": {"dismissed_at": now, "dismissed_reason": "sr_deleted"}},
    )
    await audit(user["tenant_id"], user["id"], "sr.soft_delete", rid,
                meta={"reason": body.reason, "request_no": sr.get("request_no"),
                      "customer_name": sr.get("customer_name")})
    return {"success": True, "soft_deleted": True}


async def _push_event(rid: str, event_type: str, *, actor: Optional[dict] = None, extra: dict = None):
    # Iter 202 · actor-safe fallback so webhook / system flows can push
    # events without carrying a user dict.
    actor = actor or {"id": "system", "name": "System"}
    ev = {"ts": _utcnow().isoformat(), "type": event_type,
          "actor": actor.get("id", "system"), "actor_name": actor.get("name")}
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
    booking_override = sr.get("booking_override", False)
    if preferred_date != sr.get("preferred_date"):
        from booking_rules_routes import check_booking
        booking_override = await check_booking(tid, body.customer_id, preferred_date, staff=True, override=body.override_booking_limit)

    upd = {
        "customer_id": body.customer_id, "customer_name": c.get("name"),
        "booking_override": booking_override,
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
        "service_category_type": body.service_category_type or "home_service",
        "waste_category": body.waste_category,
        "extra_charge_ids": body.extra_charge_ids or [],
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
    # Cascade cancel to every open task linked to this SR — not just
    # the primary task_id back-ref. Otherwise auto-scheduled clones or
    # older linked tasks stay "pending" and pollute the backlog.
    if sr.get("task_id"):
        await db.tasks.update_one(
            {"id": sr["task_id"]},
            {"$set": {"status": "cancelled", "sr_status": "CANCELLED"}},
        )
    await db.tasks.update_many(
        {"tenant_id": user["tenant_id"], "service_request_id": rid,
         "status": {"$in": ["pending", "in_progress"]}},
        {"$set": {"status": "cancelled", "sr_status": "CANCELLED"}},
    )
    await _push_event(rid, "cancelled", actor=user, extra={"reason": body.reason})
    await audit(user["tenant_id"], user["id"], "service_request.cancel", rid)
    return {"success": True}


async def _auto_schedule_next_sr(sr: dict, actor: dict = None):
    """Iter 75 — if the customer opted into a recurring pickup
    (weekly/alt_weekly/monthly), clone this just-completed SR onto the
    next cycle. No-ops for `on_demand` customers or if the customer has
    since disabled the preference. Idempotent — if a live SR already
    exists on the target date+package (thanks to the duplicate guard),
    we skip silently."""
    from datetime import datetime, timedelta, timezone
    try:
        cust = await db.customers.find_one(
            {"id": sr.get("customer_id"), "tenant_id": sr.get("tenant_id")},
            {"_id": 0, "id": 1, "name": 1, "customer_code": 1, "phone": 1,
              "address": 1, "latitude": 1, "longitude": 1, "ward_id": 1,
              "zone_id": 1, "vehicle_access": 1,
              "auto_schedule_frequency": 1, "auto_schedule_package_id": 1},
        )
        if not cust:
            return None
        freq = (cust.get("auto_schedule_frequency") or "on_demand").lower()
        if freq == "on_demand":
            return None
        pkg_id = cust.get("auto_schedule_package_id") or sr.get("package_id")
        if not pkg_id:
            return None
        # Compute the next date. Base off preferred_date/scheduled_date;
        # fallback to today so we never crash.
        base = sr.get("scheduled_date") or sr.get("preferred_date")
        try:
            base_d = datetime.strptime(base, "%Y-%m-%d") if base else datetime.now(timezone.utc)
        except ValueError:
            base_d = datetime.now(timezone.utc)
        delta_days = {"weekly": 7, "alt_weekly": 14, "monthly": 30}.get(freq, 0)
        if delta_days == 0:
            return None
        next_date = (base_d + timedelta(days=delta_days)).strftime("%Y-%m-%d")
        pkg = await db.packages.find_one(
            {"id": pkg_id, "tenant_id": sr["tenant_id"]}, {"_id": 0},
        )
        if not pkg:
            return None
        # Guard: skip if a live SR already covers this date+package.
        existing = await db.service_requests.find_one(
            {"tenant_id": sr["tenant_id"], "customer_id": cust["id"],
              "package_id": pkg_id, "preferred_date": next_date,
              "status": {"$in": ["NEW", "QUOTED", "APPROVED",
                                  "SCHEDULED", "IN_PROGRESS"]}},
            {"_id": 0, "id": 1},
        )
        if existing:
            return None
        new_sr = {
            "id": new_id(), "tenant_id": sr["tenant_id"],
            "request_no": await _next_request_no(sr["tenant_id"]),
            "customer_id": cust["id"], "customer_name": cust.get("name"),
            "customer_code": cust.get("customer_code"),
            "customer_phone": cust.get("phone"),
            "service_category": sr.get("service_category"),
            "service_category_type": sr.get("service_category_type") or "home_service",
            "waste_category": sr.get("waste_category"),
            "package_id": pkg_id, "package_name": pkg.get("name"),
            "preferred_date": next_date,
            "preferred_slot": sr.get("preferred_slot"),
            "address": sr.get("address") or cust.get("address"),
            "customer_address": cust.get("address"),
            "customer_latitude": cust.get("latitude"),
            "customer_longitude": cust.get("longitude"),
            "priority": "NORMAL",
            "requires_admin_confirmation": False,
            "extra_charge_ids": [],
            "description": f"Auto-scheduled ({freq}) — parent SR {sr.get('request_no')}",
            "photos": [],
            "estimated_weight_kg": sr.get("estimated_weight_kg"),
            "source": "auto_schedule",
            "status": "NEW",
            "quote_amount": None, "quote_notes": None,
            "quote_valid_until": None,
            "ward_id": cust.get("ward_id"),
            "zone_id": cust.get("zone_id"),
            "vehicle_access": cust.get("vehicle_access"),
            "auto_parent_sr_id": sr.get("id"),
            "auto_schedule_frequency": freq,
            "created_at": _utcnow().isoformat(),
        }
        await db.service_requests.insert_one(new_sr)
        await audit(sr["tenant_id"],
                     (actor or {}).get("id") or "system",
                     "service_request.auto_schedule",
                     new_sr["id"],
                     meta={"parent_sr": sr.get("id"),
                            "frequency": freq,
                            "next_date": next_date})
        return new_sr["id"]
    except Exception as e:  # noqa: BLE001 — never fail parent completion
        import logging
        logging.getLogger(__name__).warning(
            "auto_schedule_next_sr failed for %s: %s", sr.get("id"), e,
        )
        return None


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
    # Iter 85 — cascade to linked tasks so backlog doesn't keep a
    # completed job "pending" on the field-staff's screen.
    now_ts = _utcnow().isoformat()
    if sr.get("task_id"):
        await db.tasks.update_one(
            {"id": sr["task_id"]},
            {"$set": {"status": "completed",
                       "completed_at": now_ts,
                       "sr_status": "COMPLETED"}},
        )
    await db.tasks.update_many(
        {"tenant_id": user["tenant_id"], "service_request_id": rid,
         "status": {"$in": ["pending", "in_progress"]}},
        {"$set": {"status": "completed",
                   "completed_at": now_ts,
                   "sr_status": "COMPLETED"}},
    )
    await _push_event(rid, "completed", actor=user)
    await audit(user["tenant_id"], user["id"], "service_request.complete", rid)
    # Iter 75 — trigger recurring auto-schedule if customer opted in.
    sr["completed_at"] = _utcnow().isoformat()
    next_sr_id = await _auto_schedule_next_sr(sr, actor=user)
    return {"success": True, "auto_scheduled_next_id": next_sr_id}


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
    # Iter 220h — persist the supervising office staff (per-SR). Name
    # is joined for the UI to render without a second lookup.
    supervisor_notify_id = None
    supervisor_notify_name = None
    if body.supervising_office_staff_id:
        os_user = await db.users.find_one(
            {"id": body.supervising_office_staff_id, "tenant_id": tid},
            {"_id": 0, "name": 1, "email": 1},
        )
        if not os_user:
            raise HTTPException(404, "Supervising office staff not found")
        upd["supervising_office_staff_id"] = body.supervising_office_staff_id
        upd["supervising_office_staff_name"] = os_user.get("name") or os_user.get("email")
        supervisor_notify_id = body.supervising_office_staff_id
        supervisor_notify_name = upd["supervising_office_staff_name"]
    task_id = None
    if body.auto_create_task:
        task_id = await _create_task_for_request(tid, sr, body, user)
        upd["task_id"] = task_id
    await db.service_requests.update_one({"id": rid}, {"$set": upd})
    from whatsapp_core import on_pickup_scheduled
    on_pickup_scheduled(rid)
    await _push_event(rid, "scheduled", actor=user,
                      extra={"date": body.scheduled_date,
                              "staff_id": body.assigned_staff_id,
                              "vehicle_id": body.assigned_vehicle_id,
                              "auto_task": bool(task_id)})
    await audit(tid, user["id"], "service_request.schedule", rid,
                meta={"date": body.scheduled_date, "task_id": task_id,
                       "staff": body.assigned_staff_id, "vehicle": body.assigned_vehicle_id})
    # Auto-WhatsApp when staff is assigned (fire-and-log; never raises)
    wa_result = {"sent": False}
    if body.assigned_staff_id:
        merged = {**sr, **upd, "id": rid}
        wa_result = await _send_whatsapp(tid, merged, actor=user,
                                           trigger="auto_schedule")
    # Iter 220i — in-app push to the supervising office staff so they
    # don't have to poll the dashboard. Uses the shared `notifications`
    # collection with `recipient_type="user"` (new bell in the admin
    # topbar reads this). Non-blocking; log-and-swallow.
    if supervisor_notify_id:
        try:
            slot_txt = f" · {body.scheduled_slot}" if body.scheduled_slot else ""
            await db.notifications.insert_one({
                "id": new_id(), "tenant_id": tid,
                "recipient_type": "user",
                "recipient_id": supervisor_notify_id,
                "kind": "sr_supervisor_assigned",
                "subject": f"You’re supervising {sr.get('customer_name') or 'a pickup'}",
                "body": (
                    f"{sr.get('request_no') or ''} — "
                    f"{sr.get('service_category') or 'Service request'} scheduled for "
                    f"{body.scheduled_date}{slot_txt}."
                ),
                "service_request_id": rid,
                "customer_id": sr.get("customer_id"),
                "created_at": _utcnow().isoformat(),
                "read_at": None, "dismissed_at": None,
            })
        except Exception as e:  # noqa: BLE001
            import logging as _l
            _l.getLogger("rescigo").warning(f"[sr_supervisor_notify] failed: {e}")
    return {"success": True, "task_id": task_id, "whatsapp": wa_result,
            "supervisor_notified": bool(supervisor_notify_id)}


@router.post("/service-requests/{rid}/reschedule")
async def reschedule_request(rid: str, body: RescheduleIn,
                              user: dict = Depends(require_roles(*_MANAGE))):
    """Move a SCHEDULED request to a new date/time with a mandatory reason.
    Writes a durable history row (`sr_reschedule_history`) capturing prev
    → new date/slot, actor, and reason, and can notify customer + assigned
    staff (in-app notification + email — no WhatsApp per user preference).
    """
    tid = user["tenant_id"]
    sr = await db.service_requests.find_one({"id": rid, "tenant_id": tid}, {"_id": 0})
    if not sr:
        raise HTTPException(404, "Not found")
    _assert_state(sr, ["SCHEDULED", "APPROVED", "IN_PROGRESS"])

    prev_date = sr.get("scheduled_date")
    prev_slot = sr.get("scheduled_slot")
    now = now_iso()

    # Update SR
    upd = {
        "scheduled_date": body.new_date,
        "scheduled_slot": body.new_slot,
        "rescheduled_at": now,
        "last_reschedule_reason": body.reason,
        # Keep status SCHEDULED — a reschedule doesn't revert workflow.
        "status": "SCHEDULED",
    }
    await db.service_requests.update_one({"id": rid}, {"$set": upd})

    # Cascade to linked task(s). Task's date column is `date` (NOT
    # `scheduled_date`) — that's what /staff-app/tasks filters on. If the
    # SR's `task_id` back-reference is missing we fall back to matching
    # every task linked via `service_request_id` so rescheduled jobs
    # always appear on the new date in the staff app.
    task_upd = {"date": body.new_date, "updated_at": now}
    if body.new_slot is not None:
        task_upd["scheduled_slot"] = body.new_slot
    match: dict = {"tenant_id": tid, "service_request_id": rid,
                    "status": {"$in": ["pending", "in_progress"]}}
    if sr.get("task_id"):
        # Prefer the explicit link but keep the safety net below.
        await db.tasks.update_one({"id": sr["task_id"]},
                                    {"$set": task_upd})
    await db.tasks.update_many(match, {"$set": task_upd})

    # Durable history row (separate collection so it survives SR deletion)
    await db.sr_reschedule_history.insert_one({
        "id": new_id(),
        "tenant_id": tid,
        "service_request_id": rid,
        "prev_date": prev_date,
        "prev_slot": prev_slot,
        "new_date": body.new_date,
        "new_slot": body.new_slot,
        "reason": body.reason,
        "actor_id": user["id"],
        "actor_name": user.get("name") or user.get("email"),
        "created_at": now,
    })

    await _push_event(rid, "rescheduled", actor=user,
                      extra={"prev_date": prev_date, "new_date": body.new_date,
                              "prev_slot": prev_slot, "new_slot": body.new_slot,
                              "reason": body.reason})
    await audit(tid, user["id"], "service_request.reschedule", rid,
                meta={"prev_date": prev_date, "new_date": body.new_date,
                       "reason": body.reason})

    # ---- Notifications (in-app + email; NO WhatsApp per user preference) ----
    notify_summary = {"customer_notified": False, "staff_notified": False,
                       "prev_staff_notified": False}
    prev_staff_id = sr.get("assigned_staff_id")

    async def _push_notif(recipient_type: str, recipient_id: str, subject: str, body_txt: str):
        await db.notifications.insert_one({
            "id": new_id(),
            "tenant_id": tid,
            "service_request_id": rid,
            "recipient_type": recipient_type,   # "customer" | "staff"
            "recipient_id": recipient_id,
            "subject": subject,
            "body": body_txt,
            "kind": "sr_rescheduled",
            "created_at": now,
            "read_at": None,
            "dismissed_at": None,
        })

    def _fmt_slot(d, s):
        return f"{d}" + (f" · {s}" if s else "")

    if body.notify_customer and sr.get("customer_id"):
        subject = "Your service pickup has been rescheduled"
        body_txt = (
            f"Hi {sr.get('customer_name', '')}, your Rescigo pickup has been "
            f"rescheduled from {_fmt_slot(prev_date, prev_slot)} to "
            f"{_fmt_slot(body.new_date, body.new_slot)}. Reason: {body.reason}."
        )
        await _push_notif("customer", sr["customer_id"], subject, body_txt)
        notify_summary["customer_notified"] = True
        # Iter 54 — email was previously called with an incorrect signature
        # (positional `tid`, plain `text_body`/list-of-str `tags`, missing
        # `html`/`template_kind`) → TypeError swallowed by the bare-except
        # so customers were never emailed while the API returned
        # customer_notified=True. Now we call `send_email` with the real
        # kwargs and set `email_sent` only when the persisted row's status
        # is `sent`.
        try:
            from email_service import send_email
            cust = await db.customers.find_one(
                {"id": sr["customer_id"], "tenant_id": tid},
                {"_id": 0, "email": 1, "name": 1},
            )
            if cust and cust.get("email"):
                html_body = (
                    f"<p>Hi {cust.get('name') or ''},</p>"
                    f"<p>Your Rescigo pickup has been rescheduled from "
                    f"<b>{_fmt_slot(prev_date, prev_slot)}</b> to "
                    f"<b>{_fmt_slot(body.new_date, body.new_slot)}</b>.</p>"
                    f"<p><b>Reason:</b> {body.reason}</p>"
                    f"<p>Thanks,<br/>Rescigo team</p>"
                )
                rec = await send_email(
                    to=cust["email"],
                    subject=subject,
                    html=html_body,
                    text=body_txt,
                    template_kind="sr_rescheduled",
                    tenant_id=tid,
                    related_id=rid,
                    related_kind="service_request",
                    tags=[{"name": "kind", "value": "sr_rescheduled"}],
                )
                notify_summary["customer_email_status"] = rec.get("status")
        except Exception as e:  # noqa: BLE001 — never break the RPC on send failure
            import logging
            logging.getLogger(__name__).exception("reschedule email failed: %s", e)
            notify_summary["customer_email_status"] = "failed"

    if body.notify_staff and prev_staff_id:
        subject = f"Job #{rid[-6:]} rescheduled — please confirm"
        body_txt = (
            f"Service Request rescheduled from {_fmt_slot(prev_date, prev_slot)} "
            f"to {_fmt_slot(body.new_date, body.new_slot)}. Reason: {body.reason}."
        )
        await _push_notif("staff", prev_staff_id, subject, body_txt)
        notify_summary["staff_notified"] = True

    return {"success": True, "notifications": notify_summary}


@router.post("/service-requests/{rid}/reassign")
async def reassign_request(rid: str, body: ReassignIn,
                            user: dict = Depends(require_roles(*_MANAGE))):
    """Change staff/vehicle/collection-team after SCHEDULED; reason is
    mandatory. Writes to a durable `sr_reassign_history` collection AND
    notifies both the previous and any newly-assigned staff (in-app +
    email, no WhatsApp per user preference)."""
    tid = user["tenant_id"]
    sr = await db.service_requests.find_one({"id": rid, "tenant_id": tid}, {"_id": 0})
    if not sr:
        raise HTTPException(404, "Not found")
    _assert_state(sr, ["SCHEDULED", "IN_PROGRESS", "APPROVED"])
    now = now_iso()
    prev_staff_id = sr.get("assigned_staff_id")
    prev_staff_name = sr.get("assigned_staff_name")
    prev_vehicle_id = sr.get("assigned_vehicle_id")
    prev_vehicle_no = sr.get("assigned_vehicle_no")
    prev_team_id = sr.get("collection_team_id")
    upd: dict = {"reassigned_at": now,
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
    if body.collection_team_id is not None:
        upd["collection_team_id"] = body.collection_team_id or None
    await db.service_requests.update_one({"id": rid}, {"$set": upd})

    # Durable history row (separate collection so it survives SR deletion)
    await db.sr_reassign_history.insert_one({
        "id": new_id(),
        "tenant_id": tid,
        "service_request_id": rid,
        "prev_staff_id": prev_staff_id,
        "prev_staff_name": prev_staff_name,
        "prev_vehicle_id": prev_vehicle_id,
        "prev_vehicle_no": prev_vehicle_no,
        "prev_team_id": prev_team_id,
        "new_staff_id": upd.get("assigned_staff_id", prev_staff_id),
        "new_staff_name": upd.get("assigned_staff_name", prev_staff_name),
        "new_vehicle_id": upd.get("assigned_vehicle_id", prev_vehicle_id),
        "new_vehicle_no": upd.get("assigned_vehicle_no", prev_vehicle_no),
        "new_team_id": upd.get("collection_team_id", prev_team_id),
        "reason": body.reason,
        "actor_id": user["id"],
        "actor_name": user.get("name") or user.get("email"),
        "created_at": now,
    })
    # Cascade to linked task(s). Use the explicit `task_id` link when
    # present, but ALWAYS also cascade to any pending/in-progress task
    # linked via `service_request_id` — otherwise a job reassigned to a
    # new field staff never shows up in their My Tasks list.
    task_upd = {k: upd[k] for k in
                 ("assigned_staff_id", "assigned_vehicle_id", "assigned_vehicle_no")
                 if k in upd}
    if task_upd:
        task_upd["vehicle_no"] = upd.get("assigned_vehicle_no")
        task_upd["updated_at"] = now_iso()
        if sr.get("task_id"):
            await db.tasks.update_one({"id": sr["task_id"]}, {"$set": task_upd})
        await db.tasks.update_many(
            {"tenant_id": tid, "service_request_id": rid,
             "status": {"$in": ["pending", "in_progress"]}},
            {"$set": task_upd},
        )
    await _push_event(rid, "reassigned", actor=user,
                      extra={"staff_id": body.assigned_staff_id,
                              "vehicle_id": body.assigned_vehicle_id,
                              "reason": body.reason})
    await audit(tid, user["id"], "service_request.reassign", rid,
                meta={"reason": body.reason})
    # Auto-WhatsApp when a (new) staff is assigned on reassign
    wa_result = {"sent": False}
    new_staff_id = upd.get("assigned_staff_id")
    if new_staff_id and new_staff_id != prev_staff_id:
        merged = {**sr, **upd, "id": rid}
        wa_result = await _send_whatsapp(tid, merged, actor=user,
                                           trigger="auto_reassign")

    # In-app notifications for previous + new staff (iter 39)
    async def _notif(recipient_id: str, subject: str, body_txt: str):
        await db.notifications.insert_one({
            "id": new_id(), "tenant_id": tid, "service_request_id": rid,
            "recipient_type": "staff", "recipient_id": recipient_id,
            "subject": subject, "body": body_txt, "kind": "sr_reassigned",
            "created_at": now, "read_at": None, "dismissed_at": None,
        })
    if prev_staff_id and prev_staff_id != new_staff_id:
        await _notif(prev_staff_id,
                      f"Job #{rid[-6:]} reassigned away",
                      f"You are no longer assigned to this job. Reason: {body.reason}.")
    if new_staff_id and new_staff_id != prev_staff_id:
        await _notif(new_staff_id,
                      f"New job assigned — #{rid[-6:]}",
                      f"Please review the job details. Reason for reassignment: {body.reason}.")

    return {"success": True, "whatsapp": wa_result}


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


@router.post("/service-requests/{rid}/whatsapp")
async def send_whatsapp(rid: str, body: WhatsAppIn,
                         user: dict = Depends(require_roles(*_MANAGE))):
    """Manual WhatsApp — returns a wa.me link the admin can open.
    Future: trigger Twilio/WhatsApp Business API from this same endpoint.
    """
    tid = user["tenant_id"]
    sr = await db.service_requests.find_one({"id": rid, "tenant_id": tid}, {"_id": 0})
    if not sr:
        raise HTTPException(404, "Not found")
    phone = (sr.get("customer_phone") or "").lstrip("+").strip()
    if not phone:
        raise HTTPException(400, "Customer has no phone")
    result = await _send_whatsapp(tid, sr, actor=user,
                                   trigger="api_send" if body.mode == "api" else "manual",
                                   override_message=body.message)
    result["mode"] = body.mode
    return {"success": True, **result}


def _build_whatsapp_message(sr: dict) -> str:
    date = sr.get("scheduled_date") or sr.get("preferred_date") or "—"
    slot = sr.get("scheduled_slot") or sr.get("preferred_slot") or "—"
    staff = sr.get("assigned_staff_name") or "Team"
    return (
        "Your waste pickup is scheduled.\n\n"
        f"Date: {date}\nTime: {slot}\nStaff: {staff}\n\n"
        "Please keep waste ready.\n\nThank you — Rescigo Health"
    )


async def _send_whatsapp(tid: str, sr: dict, *, actor: dict,
                          trigger: str = "manual",
                          override_message: Optional[str] = None) -> dict:
    """Internal WhatsApp dispatcher. Returns {url, message, phone, sent: bool}.
    `trigger` is one of: manual, auto_schedule, auto_reassign. MOCKED — future Twilio hook.
    Never raises for missing phone on auto triggers — just returns sent=false.
    """
    import urllib.parse
    phone = (sr.get("customer_phone") or "").lstrip("+").strip()
    rid = sr["id"]
    if not phone:
        return {"sent": False, "url": None, "message": None, "phone": None,
                "reason": "no_phone"}
    message = override_message or _build_whatsapp_message(sr)
    if len(message) > 1000:
        message = message[:997] + "..."
    wa_url = f"https://wa.me/{phone}?text={urllib.parse.quote(message)}"
    event_type = "whatsapp_sent" if trigger == "manual" else "whatsapp_auto_sent"
    await db.service_requests.update_one(
        {"id": rid},
        {"$set": {"whatsapp_sent_at": _utcnow().isoformat(),
                   "last_whatsapp_trigger": trigger},
         "$inc": {"whatsapp_count": 1}},
    )
    await _push_event(rid, event_type, actor=actor,
                      extra={"phone": phone, "trigger": trigger})
    await audit(tid, actor["id"], f"service_request.whatsapp.{trigger}", rid)
    return {"sent": True, "url": wa_url, "message": message, "phone": phone,
            "trigger": trigger}


async def _assigned_package(tid: str, pid: Optional[str]) -> Optional[dict]:
    if not pid:
        return None
    p = await db.packages.find_one({"id": pid, "tenant_id": tid}, {"_id": 0, "id": 1, "name": 1, "price": 1,
                                                                   "service_category_type": 1, "items": 1, "status": 1})
    if not p:
        return None
    cat = next((it.get("category") for it in p.get("items") or [] if it.get("kind") == "waste" and it.get("category")), None)
    return {"id": p["id"], "name": p.get("name"), "price": p.get("price"), "status": p.get("status"),
            "service_category_type": p.get("service_category_type") or "home_service", "waste_category": cat}


@router.get("/service-requests-autofill/{cid}")
async def autofill(cid: str, user: dict = Depends(get_current_user)):
    """Preview the data that will be auto-filled into a new service request.
    Includes resolved location names + the next 5 collection dates based on
    the customer's zone / ward collection schedule."""
    tid = user["tenant_id"]
    c = await db.customers.find_one(
        {"id": cid, "tenant_id": tid},
        {"_id": 0, "password_hash": 0},
    )
    if not c:
        raise HTTPException(404, "Customer not found")
    # Resolve ward / lsgd / district names in a single batched lookup.
    loc_ids = [c.get(k) for k in ("state_id", "district_id", "lsgd_id", "ward_id")
                 if c.get(k)]
    name_by_id: dict = {}
    if loc_ids:
        async for r in db.locations.find(
            {"tenant_id": tid, "id": {"$in": loc_ids}},
            {"_id": 0, "id": 1, "name": 1},
        ):
            name_by_id[r["id"]] = r.get("name")
    zone_name = None
    if c.get("zone_id"):
        z = await db.health_zones.find_one(
            {"id": c["zone_id"], "tenant_id": tid},
            {"_id": 0, "name": 1},
        )
        zone_name = (z or {}).get("name")
    # Gather next 5 collection dates from schedules that match zone OR ward.
    zone_id = c.get("zone_id")
    ward_id = c.get("ward_id")
    sched_days: set = set()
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
                sched_days.add(_norm_day(d))
    next_dates: list = []
    today = _utcnow().date()
    from master_routes import get_holiday_dates_for_customer
    from_iso = today.isoformat()
    to_iso = (today + timedelta(days=60)).isoformat()
    holidays = await get_holiday_dates_for_customer(tid, c, from_iso, to_iso)
    if sched_days:
        for i in range(1, 30):
            cand = today + timedelta(days=i)
            if _matches_today(cand.weekday(), sched_days):
                iso = cand.isoformat()
                if iso in holidays:
                    continue
                next_dates.append(iso)
                if len(next_dates) >= 5:
                    break
    # Drop-mode dates from the customer's default drop point (respects
    # schedule_type=alternate_week + start_date + blocked_dates).
    drop_dates: list = []
    drop_location = None
    if c.get("zone_id"):
        dl = await db.drop_locations.find_one(
            {"tenant_id": tid, "$or": [{"zone_id": c["zone_id"]},
                                          {"zone_ids": c["zone_id"]}]},
            {"_id": 0},
        )
        if dl:
            drop_location = {
                "id": dl["id"], "name": dl.get("name"),
                "schedule_type": dl.get("schedule_type") or "weekly",
                "start_time": dl.get("start_time"),
                "end_time": dl.get("end_time"),
                "available_days": dl.get("available_days") or [],
            }
            for i in range(1, 60):
                cand = today + timedelta(days=i)
                if _drop_date_active(cand, dl):
                    drop_dates.append(cand.isoformat())
                    if len(drop_dates) >= 5:
                        break
    # Iter 132 — "days since last service" for the customer picker chip.
    # Prefer last COMPLETED SR completion date; fall back to last invoice
    # date so newly-migrated tenants without SR history still get a signal.
    last_service_date = None
    last_completed_sr = await db.service_requests.find_one(
        {"tenant_id": tid, "customer_id": c["id"], "status": "COMPLETED"},
        {"_id": 0, "completed_at": 1, "scheduled_date": 1, "preferred_date": 1},
        sort=[("completed_at", -1)],
    )
    if last_completed_sr:
        raw = (last_completed_sr.get("completed_at")
                or last_completed_sr.get("scheduled_date")
                or last_completed_sr.get("preferred_date"))
        if isinstance(raw, str) and len(raw) >= 10:
            last_service_date = raw[:10]
    last_invoice_date = None
    last_inv = await db.invoices.find_one(
        {"tenant_id": tid, "customer_id": c["id"]},
        # Iter 132 fix — canonical invoice date field is `date`; keep
        # invoice_date / created_at as fallbacks for legacy rows.
        {"_id": 0, "date": 1, "invoice_date": 1, "created_at": 1},
        sort=[("date", -1)],
    )
    if last_inv:
        raw = (last_inv.get("date") or last_inv.get("invoice_date")
                or last_inv.get("created_at"))
        if isinstance(raw, str) and len(raw) >= 10:
            last_invoice_date = raw[:10]
    ref_iso = last_service_date or last_invoice_date
    days_since_last_service = None
    if ref_iso:
        try:
            days_since_last_service = (today - date.fromisoformat(ref_iso)).days
        except (TypeError, ValueError):
            days_since_last_service = None

    return {
        "customer_id": c["id"], "name": c.get("name"),
        "customer_code": c.get("customer_code"),
        "phone": c.get("phone"),
        "address": c.get("address") or "",
        "latitude": c.get("latitude"), "longitude": c.get("longitude"),
        "map_url": _gmap_url(c.get("latitude"), c.get("longitude")),
        "vehicle_access": c.get("vehicle_access"),
        "ward_id": c.get("ward_id"),
        "ward_name": name_by_id.get(c.get("ward_id")),
        "lsgd_id": c.get("lsgd_id"),
        "lsgd_name": name_by_id.get(c.get("lsgd_id")),
        "district_name": name_by_id.get(c.get("district_id")),
        "zone_id": c.get("zone_id"), "zone_name": zone_name,
        "next_collection_date": next_dates[0] if next_dates else None,
        "next_5_dates": next_dates,
        "drop_dates": drop_dates,
        "drop_location": drop_location,
        "collection_days": sorted(sched_days),
        "holidays": sorted(holidays),
        "package_id": c.get("package_id"),
        "assigned_package": await _assigned_package(tid, c.get("package_id")),
        "status": c.get("status"),
        "last_service_date": last_service_date,
        "last_invoice_date": last_invoice_date,
        "days_since_last_service": days_since_last_service,
    }


@router.get("/service-request-helpers/customer-last-service")
async def customer_last_service_bulk(user: dict = Depends(get_current_user)):
    """Iter 132 — bulk map of {customer_id: days_since_last_service} for
    the SR create form's customer picker. Aggregates the max
    completion date (SR) and invoice date per customer in one call.
    Kept as a helper so the /customers list stays lean for the many other
    consumers that don't need this signal."""
    tid = user["tenant_id"]
    today = _utcnow().date()

    # Latest COMPLETED SR per customer.
    sr_pipe = [
        {"$match": {"tenant_id": tid, "status": "COMPLETED"}},
        {"$group": {"_id": "$customer_id",
                     "last_at": {"$max": {"$ifNull": [
                         "$completed_at",
                         {"$ifNull": ["$scheduled_date", "$preferred_date"]}]}}}},
    ]
    sr_map: dict[str, str] = {}
    async for r in db.service_requests.aggregate(sr_pipe):
        raw = r.get("last_at")
        if isinstance(raw, str) and len(raw) >= 10:
            sr_map[r["_id"]] = raw[:10]

    # Latest invoice per customer (fallback). Canonical field is `date`;
    # legacy rows may have `invoice_date` or only `created_at`.
    inv_pipe = [
        {"$match": {"tenant_id": tid}},
        {"$group": {"_id": "$customer_id",
                     "last_at": {"$max": {"$ifNull": [
                         "$date",
                         {"$ifNull": ["$invoice_date", "$created_at"]}]}}}},
    ]
    inv_map: dict[str, str] = {}
    async for r in db.invoices.aggregate(inv_pipe):
        raw = r.get("last_at")
        if isinstance(raw, str) and len(raw) >= 10:
            inv_map[r["_id"]] = raw[:10]

    out: dict[str, dict] = {}
    cust_ids = set(sr_map.keys()) | set(inv_map.keys())
    for cid in cust_ids:
        last_service = sr_map.get(cid)
        last_invoice = inv_map.get(cid)
        ref = last_service or last_invoice
        days = None
        if ref:
            try:
                days = (today - date.fromisoformat(ref)).days
            except (TypeError, ValueError):
                days = None
        out[cid] = {
            "last_service_date": last_service,
            "last_invoice_date": last_invoice,
            "days_since_last_service": days,
        }
    return out


@router.get("/service-request-helpers/waste-categories")
async def admin_waste_categories(user: dict = Depends(get_current_user)):
    """Return distinct waste categories (+type hints) for the tenant —
    drives the 'Waste Category' chip picker in the admin SR form."""
    tid = user["tenant_id"]
    rows = await db.waste_types.find(
        {"status": {"$ne": "inactive"}, "tenant_id": tid}, {"_id": 0, "id": 1, "category": 1,
                              "subcategory": 1, "waste_name": 1, "name": 1},
    ).to_list(2000)
    out: dict = {}
    for r in rows:
        cat = (r.get("category") or "Other").strip() or "Other"
        out.setdefault(cat, []).append({
            "id": r["id"],
            "name": r.get("waste_name") or r.get("name") or
                      r.get("subcategory") or cat,
        })
    return [{"category": k, "types": v} for k, v in sorted(out.items())]


@router.get("/service-request-helpers/packages")
async def admin_packages_by_category(
    waste_category: Optional[str] = None,
    service_category_type: Optional[Literal["home_service", "drop"]] = None,
    customer_id: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    """Active packages, optionally filtered by waste category and/or
    service type (home_service vs drop). Filtering happens server-side so
    the SR form can never see mixed package visibility. When `customer_id`
    is provided, packages with a non-empty `lsgd_ids` scope are restricted
    to the customer's LSGD; legacy packages (no scope) always shown."""
    tid = user["tenant_id"]
    q: dict = {"tenant_id": tid, "status": {"$ne": "inactive"}}
    if service_category_type:
        # A package without an explicit service_category_type is treated as
        # `home_service` — match that bucket too when the request asks for it.
        if service_category_type == "home_service":
            q["$or"] = [
                {"service_category_type": "home_service"},
                {"service_category_type": {"$in": [None, ""]}},
                {"service_category_type": {"$exists": False}},
            ]
        else:
            q["service_category_type"] = service_category_type
    rows = await db.packages.find(q, {"_id": 0}).sort("price", 1).to_list(500)
    # Customer-scoped visibility (iter 39): when a customer is provided we
    # ONLY show the package(s) the customer is actually subscribed to.
    # LSGD scoping still applies as a fallback (legacy customers without a
    # package_id can still see LSGD-scoped packages).
    if customer_id:
        cust = await db.customers.find_one(
            {"id": customer_id, "tenant_id": tid},
            {"_id": 0, "lsgd_id": 1, "package_id": 1},
        )
        cust_lsgd = (cust or {}).get("lsgd_id")
        cust_pkg = (cust or {}).get("package_id")
        if cust_pkg:
            # Strict — subscribed customers can only request THEIR package.
            rows = [p for p in rows if p.get("id") == cust_pkg]
        else:
            # Fallback — no active subscription; fall back to LSGD scope.
            rows = [
                p for p in rows
                if not p.get("lsgd_ids") or (cust_lsgd and cust_lsgd in p["lsgd_ids"])
            ]
    if not waste_category:
        return rows
    needle = waste_category.strip().lower()
    out = []
    for p in rows:
        for it in (p.get("items") or []):
            if (it.get("kind") == "waste"
                  and (it.get("category") or "").strip().lower() == needle):
                out.append(p)
                break
    return out


@router.get("/service-request-helpers/alternate-locations")
async def alternate_locations(
    days: int = 14,
    service_category_type: Optional[Literal["home_service", "drop"]] = "drop",
    user: dict = Depends(get_current_user),
):
    """Return all available drop locations + their available dates within the
    next `days` window — sorted chronologically. Drives the
    'Other Available Locations' card on the customer SR form."""
    tid = user["tenant_id"]
    if service_category_type != "drop":
        return {"items": [], "days": days}
    locations = await db.drop_locations.find(
        {"tenant_id": tid}, {"_id": 0},
    ).to_list(500)
    today = _utcnow().date()
    items: list = []
    # Resolve LSGD + zone names for the labels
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
    for d in locations:
        for i in range(days):
            cand = today + timedelta(days=i)
            if not _drop_date_active(cand, d):
                continue
            items.append({
                "drop_location_id": d["id"],
                "name": d.get("name"),
                "zone_id": d.get("zone_id"),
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

