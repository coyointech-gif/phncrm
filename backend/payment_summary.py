"""Iter 252 · Payment summaries for SR / HSR / health-booking list rows.

Every list row gets `payment = {state, prepaid, amount, paid_at,
payment_id, source}` so ops can see payment status without opening the
request. `state` ∈ prepaid | paid | unpaid.
"""
from __future__ import annotations

from typing import Literal, Optional
from datetime import datetime, timedelta, timezone
import csv
import io
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from core import db, new_id, now_iso
from core import SafeCsvWriter

IST = timezone(timedelta(hours=5, minutes=30))


def ist_date(iso: Optional[str]) -> Optional[str]:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(IST).date().isoformat()
    except ValueError:
        return iso[:10]


def period_range(period: str) -> tuple:
    today = datetime.now(IST).date()
    if period == "week":
        start = today - timedelta(days=today.weekday())
        return start.isoformat(), (start + timedelta(days=6)).isoformat()
    if period == "month":
        start = today.replace(day=1)
        nxt = (start + timedelta(days=32)).replace(day=1)
        return start.isoformat(), (nxt - timedelta(days=1)).isoformat()
    return today.isoformat(), today.isoformat()


def csv_response(filename: str, header: list, rows: list) -> StreamingResponse:
    buf = io.StringIO()
    w = SafeCsvWriter(buf)
    w.writerow(header)
    for r in rows:
        w.writerow(["" if v is None else v for v in r])
    return StreamingResponse(iter(["\ufeff" + buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def payment_csv_cells(p: dict) -> list:
    return [(p.get("state") or "").title(), p.get("amount"), p.get("paid_at"),
            p.get("payment_id"), p.get("source")]


def _source(raw: Optional[str]) -> Optional[str]:
    s = (raw or "").lower()
    if not s:
        return None
    if "wallet" in s:
        return "wallet"
    if "razorpay" in s or s in ("ebill_public", "quickpay", "online"):
        return "razorpay"
    if "upi" in s:
        return "upi"
    if s in ("cash", "card", "bank_transfer", "cheque", "neft"):
        return s
    return "manual"


def _invoice_payment_id(inv: dict) -> Optional[str]:
    return (inv.get("razorpay_payment_id") or inv.get("upi_txn_id")
            or inv.get("payment_txn_no") or inv.get("wallet_txn_id")
            or inv.get("paid_txn_id"))


def sr_payment(sr: dict, inv: Optional[dict]) -> dict:
    if sr.get("paid_upfront") or sr.get("prepaid"):
        paise = sr.get("razorpay_order_amount_paise")
        amount = sr.get("prepaid_amount")
        if amount is None:
            amount = round(paise / 100, 2) if paise else (inv or {}).get("total") or sr.get("quote_amount")
        return {"state": "prepaid", "prepaid": True, "amount": amount,
                "paid_at": sr.get("paid_at"),
                "payment_id": sr.get("razorpay_payment_id"),
                "source": _source(sr.get("payment_source")) or "razorpay"}
    if inv and inv.get("payment_status") == "paid":
        return {"state": "paid", "prepaid": False, "amount": inv.get("total"),
                "paid_at": inv.get("paid_at"),
                "payment_id": _invoice_payment_id(inv),
                "source": _source(inv.get("payment_method") or inv.get("payment_source")),
                "invoice_no": inv.get("invoice_no")}
    if sr.get("payment_status") == "paid":
        return {"state": "paid", "prepaid": False, "amount": sr.get("quote_amount"),
                "paid_at": sr.get("paid_at"), "payment_id": sr.get("razorpay_payment_id"),
                "source": _source(sr.get("payment_source"))}
    return {"state": "unpaid", "prepaid": False,
            "amount": (inv or {}).get("total") or sr.get("quote_amount"),
            "paid_at": None, "payment_id": None, "source": None,
            "invoice_no": (inv or {}).get("invoice_no")}


_INV_FIELDS = {"_id": 0, "id": 1, "invoice_no": 1, "total": 1, "payment_status": 1,
               "paid_at": 1, "payment_method": 1, "payment_source": 1,
               "service_request_id": 1, "razorpay_payment_id": 1, "upi_txn_id": 1,
               "payment_txn_no": 1, "wallet_txn_id": 1, "paid_txn_id": 1}


async def attach_sr_payments(tenant_id: str, rows: list) -> list:
    if not rows:
        return rows
    inv_ids = {r.get("invoice_id") or r.get("draft_invoice_id") for r in rows} - {None, ""}
    sr_ids = [r["id"] for r in rows if r.get("id")]
    by_id, by_sr = {}, {}
    async for inv in db.invoices.find(
        {"tenant_id": tenant_id,
         "$or": [{"id": {"$in": list(inv_ids)}}, {"service_request_id": {"$in": sr_ids}}]},
        _INV_FIELDS,
    ):
        by_id[inv["id"]] = inv
        sid = inv.get("service_request_id")
        if sid and (sid not in by_sr or inv.get("payment_status") == "paid"):
            by_sr[sid] = inv
    for r in rows:
        inv = by_id.get(r.get("invoice_id") or r.get("draft_invoice_id") or "") or by_sr.get(r.get("id"))
        r["payment"] = sr_payment(r, inv)
    return rows


def recorded_payment(doc: dict, default_amount=None) -> dict:
    p = doc.get("payment") or {}
    if doc.get("payment_status") == "refunded" and p:
        return {"state": "refunded", "prepaid": bool(p.get("prepaid")), "amount": p.get("amount"),
                "paid_at": p.get("paid_at"), "payment_id": p.get("payment_id"),
                "source": p.get("source"), "refunded_at": p.get("refunded_at")}
    if doc.get("payment_status") == "paid" and p:
        return {"state": "paid", "prepaid": bool(p.get("prepaid")), "amount": p.get("amount"),
                "paid_at": p.get("paid_at"), "payment_id": p.get("payment_id"),
                "source": p.get("source")}
    return {"state": "unpaid", "prepaid": False, "amount": default_amount,
            "paid_at": None, "payment_id": None, "source": None,
            "expected_source": (doc.get("details") or {}).get("payment_method")}


class RecordPaymentIn(BaseModel):
    amount: float = Field(gt=0, le=10_000_000)
    source: Literal["wallet", "razorpay", "cash", "upi", "card", "bank_transfer"]
    payment_id: Optional[str] = Field(default=None, max_length=120)
    paid_at: Optional[str] = Field(default=None, max_length=40)
    prepaid: bool = False
    note: Optional[str] = Field(default=None, max_length=500)


def payment_patch(body: RecordPaymentIn, user: dict) -> dict:
    return {
        "payment_status": "paid",
        "payment": {"id": new_id(), "amount": round(body.amount, 2), "source": body.source,
                    "payment_id": (body.payment_id or "").strip() or None,
                    "paid_at": body.paid_at or now_iso(), "prepaid": body.prepaid,
                    "note": body.note, "recorded_by": user["id"],
                    "recorded_by_name": user.get("name") or user.get("email"),
                    "recorded_at": now_iso()},
        "updated_at": now_iso(),
    }
