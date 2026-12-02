"""Iter 134 — Expense module (under Risk & Finance).

Adds full expense lifecycle:
  * CRUD with approval workflow
  * Filters (date presets + department / type / staff / vehicle / payment /
    approval status)
  * Dashboard aggregates (today / week / month / dept / type / vehicle /
    staff / top 10 / monthly trend / pending approval)
  * Fleet auto-link — when Fleet Management inserts a Fuel or
    Maintenance row it also creates a linked expense here. Deleting/
    updating the fleet row keeps the expense in sync via
    `sync_fleet_expense()` helpers exposed to fleet_routes.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta, date
from typing import Optional, List, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
    ROLE_COORDINATOR, ROLE_OFFICE, ROLE_OFFICE_NEW,
)

router = APIRouter(tags=["expenses"])

EXPENSE_TYPES = [
    "Fuel", "Maintenance", "Office", "Travel", "Salary Advance",
    "Stationery", "Utilities", "Marketing", "Miscellaneous", "QR bag purchase",
]
PAYMENT_METHODS = ["Cash", "UPI", "Bank Transfer", "Card"]
APPROVAL_STATUSES = ["Pending", "Approved", "Rejected"]

_MANAGE = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
           ROLE_COORDINATOR, ROLE_OFFICE, ROLE_OFFICE_NEW)
_APPROVE = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)


# ------------------------- Models -------------------------
class ExpenseIn(BaseModel):
    expense_date: str  # YYYY-MM-DD
    expense_type: str
    department: Optional[str] = None
    staff_id: Optional[str] = None
    vehicle_id: Optional[str] = None
    description: Optional[str] = ""
    amount: float = Field(gt=0, le=10_000_000)
    payment_method: str
    vendor: Optional[str] = None
    remarks: Optional[str] = ""
    # Iter 134 — bill upload deferred, kept as an optional URL for now
    # so a future upload endpoint doesn't require schema migration.
    bill_url: Optional[str] = None


class ExpenseUpdateIn(BaseModel):
    expense_date: Optional[str] = None
    expense_type: Optional[str] = None
    department: Optional[str] = None
    staff_id: Optional[str] = None
    vehicle_id: Optional[str] = None
    description: Optional[str] = None
    amount: Optional[float] = Field(default=None, gt=0, le=10_000_000)
    payment_method: Optional[str] = None
    vendor: Optional[str] = None
    remarks: Optional[str] = None
    bill_url: Optional[str] = None


class ApprovalIn(BaseModel):
    status: Literal["Approved", "Rejected"]
    note: Optional[str] = None


def _validate_enums(exp_type: Optional[str], pay: Optional[str]) -> None:
    if exp_type is not None and exp_type not in EXPENSE_TYPES:
        raise HTTPException(400, f"Invalid expense_type. Must be one of {EXPENSE_TYPES}")
    if pay is not None and pay not in PAYMENT_METHODS:
        raise HTTPException(400, f"Invalid payment_method. Must be one of {PAYMENT_METHODS}")


def _validate_date_iso(d: Optional[str]) -> None:
    """Iter 134 fix — reject malformed dates so lexicographic month filters
    and dashboard month-substr aggregations stay accurate."""
    if d is None:
        return
    try:
        date.fromisoformat(d)
    except (TypeError, ValueError):
        raise HTTPException(400, f"expense_date must be YYYY-MM-DD (got {d!r})")


async def _resolve_names(tid: str, staff_id: Optional[str],
                            vehicle_id: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    staff_name = vehicle_no = None
    if staff_id:
        s = await db.field_staff.find_one({"id": staff_id, "tenant_id": tid},
                                            {"_id": 0, "name": 1})
        if not s:
            s = await db.users.find_one({"id": staff_id, "tenant_id": tid},
                                          {"_id": 0, "name": 1})
        staff_name = (s or {}).get("name")
    if vehicle_id:
        v = await db.vehicles.find_one({"id": vehicle_id, "tenant_id": tid},
                                          {"_id": 0, "vehicle_no": 1})
        vehicle_no = (v or {}).get("vehicle_no")
    return staff_name, vehicle_no


# ------------------------- CRUD -------------------------
@router.post("/expenses")
async def create_expense(body: ExpenseIn,
                           user: dict = Depends(require_roles(*_MANAGE))):
    _validate_enums(body.expense_type, body.payment_method)
    _validate_date_iso(body.expense_date)
    tid = user["tenant_id"]
    staff_name, vehicle_no = await _resolve_names(tid, body.staff_id, body.vehicle_id)

    # Iter 134 — duplicate guard for same (date, type, amount, vehicle,
    # staff, vendor) tuple. Fleet auto-linked entries carry a unique
    # `linked_source_id` so they cannot collide with a manual entry.
    dup = await db.expenses.find_one({
        "tenant_id": tid, "expense_date": body.expense_date,
        "expense_type": body.expense_type,
        "amount": body.amount,
        "vehicle_id": body.vehicle_id,
        "staff_id": body.staff_id,
        "vendor": body.vendor,
        "linked_source": None,
    })
    if dup:
        raise HTTPException(409, f"Duplicate expense — see {dup.get('id')} on {body.expense_date}")

    doc = {
        "id": new_id(),
        "tenant_id": tid,
        **body.model_dump(),
        "staff_name": staff_name,
        "vehicle_no": vehicle_no,
        "approval_status": "Pending",
        "approval_actor_id": None,
        "approval_actor_name": None,
        "approval_at": None,
        "approval_note": None,
        "linked_source": None,       # "fleet_fuel" or "fleet_maintenance"
        "linked_source_id": None,
        "created_by": user["id"],
        "created_by_name": user.get("name") or user.get("email"),
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    await db.expenses.insert_one(doc)
    await audit(tid, user["id"], "expense.create", doc["id"],
                meta={"type": body.expense_type, "amount": body.amount})
    doc.pop("_id", None)
    return doc


@router.get("/expenses")
async def list_expenses(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    department: Optional[str] = None,
    expense_type: Optional[str] = None,
    staff_id: Optional[str] = None,
    vehicle_id: Optional[str] = None,
    payment_method: Optional[str] = None,
    approval_status: Optional[str] = None,
    limit: int = Query(default=500, ge=1, le=5000),
    user: dict = Depends(require_roles(*_MANAGE)),
):
    q: dict = {"tenant_id": user["tenant_id"]}
    if date_from and date_to:
        q["expense_date"] = {"$gte": date_from, "$lte": date_to}
    elif date_from:
        q["expense_date"] = {"$gte": date_from}
    elif date_to:
        q["expense_date"] = {"$lte": date_to}
    if department:
        q["department"] = department
    if expense_type:
        q["expense_type"] = expense_type
    if staff_id:
        q["staff_id"] = staff_id
    if vehicle_id:
        q["vehicle_id"] = vehicle_id
    if payment_method:
        q["payment_method"] = payment_method
    if approval_status:
        q["approval_status"] = approval_status
    rows = await db.expenses.find(q, {"_id": 0}) \
        .sort([("expense_date", -1), ("created_at", -1)]).to_list(limit)
    return rows


@router.get("/expenses/{eid}")
async def get_expense(eid: str,
                        user: dict = Depends(require_roles(*_MANAGE))):
    row = await db.expenses.find_one({"id": eid, "tenant_id": user["tenant_id"]},
                                        {"_id": 0})
    if not row:
        raise HTTPException(404, "Not found")
    return row


@router.put("/expenses/{eid}")
async def update_expense(eid: str, body: ExpenseUpdateIn,
                           user: dict = Depends(require_roles(*_MANAGE))):
    row = await db.expenses.find_one({"id": eid, "tenant_id": user["tenant_id"]},
                                        {"_id": 0})
    if not row:
        raise HTTPException(404, "Not found")
    # Fleet-linked rows are read-only from this side to keep the source
    # of truth in Fleet Management; changes come via sync_fleet_expense().
    if row.get("linked_source"):
        raise HTTPException(
            400, f"This expense is linked to {row['linked_source']}. "
                 "Edit the source record in Fleet Management instead.",
        )
    _validate_enums(body.expense_type, body.payment_method)
    _validate_date_iso(body.expense_date)
    patch = {k: v for k, v in body.model_dump().items() if v is not None}
    if patch.get("staff_id") is not None or patch.get("vehicle_id") is not None:
        staff_name, vehicle_no = await _resolve_names(
            user["tenant_id"],
            patch.get("staff_id", row.get("staff_id")),
            patch.get("vehicle_id", row.get("vehicle_id")),
        )
        patch["staff_name"] = staff_name
        patch["vehicle_no"] = vehicle_no
    patch["updated_at"] = now_iso()
    await db.expenses.update_one({"id": eid, "tenant_id": user["tenant_id"]},
                                    {"$set": patch})
    await audit(user["tenant_id"], user["id"], "expense.update", eid)
    return {"success": True}


@router.delete("/expenses/{eid}")
async def delete_expense(eid: str,
                           user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    row = await db.expenses.find_one({"id": eid, "tenant_id": user["tenant_id"]},
                                        {"_id": 0, "linked_source": 1})
    if not row:
        raise HTTPException(404, "Not found")
    if row.get("linked_source"):
        raise HTTPException(
            400, "Delete the linked Fleet record instead — the expense will follow.",
        )
    await db.expenses.delete_one({"id": eid, "tenant_id": user["tenant_id"]})
    await audit(user["tenant_id"], user["id"], "expense.delete", eid)
    return {"success": True}


@router.post("/expenses/{eid}/approve")
async def approve_expense(eid: str, body: ApprovalIn,
                            user: dict = Depends(require_roles(*_APPROVE))):
    row = await db.expenses.find_one({"id": eid, "tenant_id": user["tenant_id"]},
                                        {"_id": 0, "approval_status": 1})
    if not row:
        raise HTTPException(404, "Not found")
    if row.get("approval_status") in ("Approved", "Rejected"):
        raise HTTPException(400, f"Already {row['approval_status'].lower()}")
    await db.expenses.update_one(
        {"id": eid, "tenant_id": user["tenant_id"]},
        {"$set": {
            "approval_status": body.status,
            "approval_actor_id": user["id"],
            "approval_actor_name": user.get("name") or user.get("email"),
            "approval_at": now_iso(),
            "approval_note": body.note,
            "updated_at": now_iso(),
        }},
    )
    await audit(user["tenant_id"], user["id"], f"expense.{body.status.lower()}", eid,
                meta={"note": body.note})
    return {"success": True, "status": body.status}


# ------------------------- Dashboard -------------------------
def _today_iso() -> str:
    return datetime.now(timezone.utc).astimezone(
        timezone(timedelta(hours=5, minutes=30))).date().isoformat()


@router.get("/expenses-dashboard")
async def expenses_dashboard(user: dict = Depends(require_roles(*_MANAGE))):
    tid = user["tenant_id"]
    today = date.fromisoformat(_today_iso())
    week_start = (today - timedelta(days=today.weekday())).isoformat()  # Monday
    month_start = today.replace(day=1).isoformat()
    today_iso = today.isoformat()

    # Small helper — sum-only aggregation.
    async def _sum(q: dict) -> float:
        pipe = [{"$match": {"tenant_id": tid, **q}},
                {"$group": {"_id": None, "s": {"$sum": "$amount"}}}]
        async for r in db.expenses.aggregate(pipe):
            return float(r.get("s") or 0)
        return 0.0

    today_total = await _sum({"expense_date": today_iso})
    week_total = await _sum({"expense_date": {"$gte": week_start,
                                                "$lte": today_iso}})
    month_total = await _sum({"expense_date": {"$gte": month_start,
                                                 "$lte": today_iso}})
    pending_total = await _sum({"approval_status": "Pending"})

    async def _group(field: str, extra: dict | None = None,
                       limit: int = 12) -> list[dict]:
        pipe = [
            {"$match": {"tenant_id": tid,
                          "expense_date": {"$gte": month_start,
                                              "$lte": today_iso},
                          **(extra or {})}},
            {"$group": {"_id": f"${field}", "amount": {"$sum": "$amount"},
                         "count": {"$sum": 1}}},
            {"$sort": {"amount": -1}}, {"$limit": limit},
        ]
        out = []
        async for r in db.expenses.aggregate(pipe):
            out.append({"key": r["_id"] or "—",
                          "amount": float(r["amount"]), "count": r["count"]})
        return out

    by_department = await _group("department")
    by_type = await _group("expense_type")
    by_vehicle = await _group("vehicle_no", extra={"vehicle_id": {"$ne": None}})
    by_staff = await _group("staff_name", extra={"staff_id": {"$ne": None}})

    # Top 10 highest expenses (any time)
    top10 = await db.expenses.find(
        {"tenant_id": tid},
        {"_id": 0, "id": 1, "expense_date": 1, "expense_type": 1,
          "department": 1, "amount": 1, "vendor": 1, "staff_name": 1,
          "vehicle_no": 1, "approval_status": 1},
    ).sort("amount", -1).to_list(10)

    # Monthly trend — last 6 calendar months.
    six_months_ago = (today.replace(day=1) - timedelta(days=170)).isoformat()
    trend_pipe = [
        {"$match": {"tenant_id": tid,
                      "expense_date": {"$gte": six_months_ago}}},
        {"$group": {
            "_id": {"$substr": ["$expense_date", 0, 7]},
            "amount": {"$sum": "$amount"}}},
        {"$sort": {"_id": 1}},
    ]
    trend = []
    async for r in db.expenses.aggregate(trend_pipe):
        trend.append({"month": r["_id"], "amount": float(r["amount"])})

    return {
        "today": today_total,
        "week": week_total,
        "month": month_total,
        "pending_approval": pending_total,
        "by_department": by_department,
        "by_type": by_type,
        "by_vehicle": by_vehicle,
        "by_staff": by_staff,
        "top10": top10,
        "monthly_trend": trend,
        "as_of": now_iso(),
    }


# ---------------------------------------------------------
# Fleet auto-link helpers (imported by fleet_routes.py)
# ---------------------------------------------------------
async def sync_fleet_expense(*, kind: Literal["fleet_fuel", "fleet_maintenance"],
                                source_id: str, tenant_id: str,
                                expense_date: str, amount: float,
                                vehicle_id: Optional[str],
                                description: str,
                                created_by: dict) -> Optional[dict]:
    """Idempotent upsert used by fleet_routes.create_fuel / create_maint.
    Amount<=0 (e.g., non-billable maintenance) skips creation."""
    if amount is None or amount <= 0:
        return None
    _, vehicle_no = await _resolve_names(tenant_id, None, vehicle_id)
    expense_type = "Fuel" if kind == "fleet_fuel" else "Maintenance"
    existing = await db.expenses.find_one(
        {"tenant_id": tenant_id, "linked_source": kind,
          "linked_source_id": source_id}, {"_id": 0},
    )
    if existing:
        # Sync any changed fields.
        await db.expenses.update_one(
            {"id": existing["id"], "tenant_id": tenant_id},
            {"$set": {"expense_date": expense_date, "amount": amount,
                        "vehicle_id": vehicle_id, "vehicle_no": vehicle_no,
                        "description": description,
                        "updated_at": now_iso()}},
        )
        return await db.expenses.find_one({"id": existing["id"]}, {"_id": 0})
    doc = {
        "id": new_id(), "tenant_id": tenant_id,
        "expense_date": expense_date,
        "expense_type": expense_type,
        "department": "Fleet",
        "staff_id": None, "staff_name": None,
        "vehicle_id": vehicle_id, "vehicle_no": vehicle_no,
        "description": description,
        "amount": amount,
        "payment_method": "Cash",  # sensible default; ops can edit? No —
                                    # linked entries are read-only.
        "vendor": None, "remarks": None, "bill_url": None,
        "approval_status": "Pending",
        "approval_actor_id": None, "approval_actor_name": None,
        "approval_at": None, "approval_note": None,
        "linked_source": kind, "linked_source_id": source_id,
        "created_by": created_by.get("id"),
        "created_by_name": created_by.get("name") or created_by.get("email"),
        "created_at": now_iso(), "updated_at": now_iso(),
    }
    await db.expenses.insert_one(doc)
    doc.pop("_id", None)
    return doc


async def unlink_fleet_expense(*, kind: str, source_id: str,
                                  tenant_id: str) -> None:
    """Called when a fleet row is deleted — removes the linked expense."""
    await db.expenses.delete_one(
        {"tenant_id": tenant_id, "linked_source": kind,
          "linked_source_id": source_id},
    )
