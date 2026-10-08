"""Iter 253 · SR revenue summary + payment CSV export for finance."""
from __future__ import annotations

from typing import Literal, Optional
from fastapi import APIRouter, Depends, HTTPException

from core import db, require_roles
from payment_summary import (attach_sr_payments, csv_response, ist_date,
                             payment_csv_cells, period_range)

router = APIRouter(tags=["payment-reports"])
ROLES = require_roles("superadmin", "admin", "manager", "service_coordinator",
                      "office_staff", "office", "finance")
SKIP_STATUS = {"CANCELLED", "REJECTED", "DELETED"}


def _range(period: str, from_date: Optional[str], to_date: Optional[str]) -> tuple:
    if from_date and to_date:
        if from_date > to_date:
            raise HTTPException(400, "from_date must be on or before to_date")
        return from_date, to_date
    return period_range(period)


async def _srs(tid: str) -> list:
    rows = await db.service_requests.find(
        {"tenant_id": tid, "status": {"$nin": list(SKIP_STATUS)}},
        {"_id": 0, "id": 1, "request_no": 1, "customer_name": 1, "customer_phone": 1,
         "service_category": 1, "status": 1, "preferred_date": 1, "scheduled_date": 1,
         "quote_amount": 1, "paid_upfront": 1, "prepaid": 1, "payment_status": 1,
         "paid_at": 1, "payment_source": 1, "razorpay_payment_id": 1,
         "razorpay_order_amount_paise": 1, "prepaid_amount": 1, "invoice_id": 1, "draft_invoice_id": 1},
    ).to_list(100000)
    return await attach_sr_payments(tid, rows)


def _in(d: Optional[str], lo: str, hi: str) -> bool:
    return bool(d) and lo <= d <= hi


@router.get("/service-requests-stats/payments")
async def payments_summary(period: Literal["today", "week", "month"] = "today",
                           from_date: Optional[str] = None, to_date: Optional[str] = None,
                           user: dict = Depends(ROLES)):
    lo, hi = _range(period, from_date, to_date)
    out = {k: {"amount": 0.0, "count": 0} for k in ("prepaid", "paid", "outstanding")}
    for r in await _srs(user["tenant_id"]):
        p = r["payment"]
        if p["state"] in ("prepaid", "paid"):
            if not _in(ist_date(p.get("paid_at")), lo, hi):
                continue
            bucket = out[p["state"]]
        else:
            if not _in(r.get("scheduled_date") or r.get("preferred_date"), lo, hi):
                continue
            bucket = out["outstanding"]
        bucket["count"] += 1
        bucket["amount"] += float(p.get("amount") or 0)
    for b in out.values():
        b["amount"] = round(b["amount"], 2)
    return {"period": period, "from_date": lo, "to_date": hi, **out}


@router.get("/service-requests-export/payments.csv")
async def export_payments(from_date: Optional[str] = None, to_date: Optional[str] = None,
                          period: Literal["today", "week", "month"] = "month",
                          user: dict = Depends(ROLES)):
    lo, hi = _range(period, from_date, to_date)
    rows = [r for r in await _srs(user["tenant_id"])
            if r["payment"]["state"] in ("prepaid", "paid")
            and _in(ist_date(r["payment"].get("paid_at")), lo, hi)]
    rows.sort(key=lambda r: r["payment"].get("paid_at") or "")
    header = ["SR No", "Customer", "Phone", "Service", "SR Status", "Payment", "Amount (INR)",
              "Payment Date", "Payment ID", "Source", "Invoice No"]
    data = [[r.get("request_no"), r.get("customer_name"), r.get("customer_phone"),
             r.get("service_category"), r.get("status"), *payment_csv_cells(r["payment"]),
             r["payment"].get("invoice_no")] for r in rows]
    return csv_response(f"sr-payments_{lo}_to_{hi}.csv", header, data)
