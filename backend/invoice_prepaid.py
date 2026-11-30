"""Iter 257 · Prepaid (Pay & Book) amounts applied to invoices + manual discounts.

- `sr_prepaid_info(tid, sr_id)` → what the customer already paid for an SR.
- `apply_prepaid(tid, invoice_id)` stamps prepaid_* + balance_due on the
  invoice. Fully covered → invoice paid (no extra ledger row: the prepaid
  payment is already in transactions). Otherwise balance_due is what the
  pay link / manual payment collects. Pricing is never changed.
- `discount_lines(...)` adds negative pre-GST lines grouped by GST rate.
"""
from __future__ import annotations

from typing import Optional

from core import db, now_iso


async def sr_prepaid_info(tid: str, sr_id: Optional[str]) -> Optional[dict]:
    if not sr_id:
        return None
    sr = await db.service_requests.find_one({"id": sr_id, "tenant_id": tid}, {"_id": 0})
    if not sr or not sr.get("paid_upfront"):
        return None
    from prepaid_sync import sr_prepaid_amount
    from payment_summary import _source
    return {"amount": round(await sr_prepaid_amount(sr), 2), "paid_at": sr.get("paid_at"),
            "payment_id": sr.get("razorpay_payment_id"),
            "source": _source(sr.get("payment_source")) or "razorpay", "request_no": sr.get("request_no")}


def merge_booked_extras(ids, booked):
    out = list(ids or [])
    for b in dict.fromkeys(booked or []):
        out += [b] * max((booked or []).count(b) - out.count(b), 0)
    return out


async def booking_warning(tid: str, inv: dict) -> Optional[str]:
    sr_id = inv.get("service_request_id")
    if not sr_id:
        return None
    sr = await db.service_requests.find_one(
        {"id": sr_id, "tenant_id": tid}, {"_id": 0, "extra_charge_ids": 1})
    booked = (sr or {}).get("extra_charge_ids") or []
    have = inv.get("extra_charge_ids") or []
    missing = [b for b in dict.fromkeys(booked) if have.count(b) < booked.count(b)]
    msgs = []
    if missing:
        names = [e.get("description") or e.get("type") or "Extra" async for e in db.extra_charges.find(
            {"tenant_id": tid, "id": {"$in": missing}}, {"_id": 0, "description": 1, "type": 1})]
        msgs.append("Booked charge missing: " + ", ".join(names))
    info = await sr_prepaid_info(tid, sr_id)
    total = float(inv.get("total") or 0)
    if info and abs(info["amount"] - total) >= 0.5:
        msgs.append(f"Prepaid ₹{info['amount']:.2f} ≠ bill ₹{total:.2f}")
    return " · ".join(msgs) or None


def settle(total: float, prepaid: Optional[dict]) -> dict:
    p = float((prepaid or {}).get("amount") or 0)
    covered = min(p, max(total, 0))
    return {"prepaid": prepaid, "prepaid_amount": round(p, 2), "balance_due": round(max(total - covered, 0), 2),
            "fully_prepaid": bool(prepaid) and total <= p}


async def apply_prepaid(tid: str, invoice_id: str) -> Optional[dict]:
    inv = await db.invoices.find_one({"id": invoice_id, "tenant_id": tid}, {"_id": 0})
    if not inv or inv.get("status") == "draft" or inv.get("payment_status") in ("paid", "refunded"):
        return None
    info = await sr_prepaid_info(tid, inv.get("prepaid_sr_id") or inv.get("service_request_id") or inv.get("source_sr_id"))
    if not info:
        return None
    s = settle(float(inv.get("total") or 0) - float(inv.get("wallet_paid_amount") or 0), info)
    upd = {"prepaid": True, "prepaid_amount": s["prepaid_amount"], "prepaid_paid_at": info["paid_at"],
           "prepaid_payment_id": info["payment_id"], "prepaid_source": info["source"],
           "balance_due": s["balance_due"], "updated_at": now_iso()}
    if s["fully_prepaid"]:
        upd.update({"payment_status": "paid", "paid_at": info["paid_at"] or now_iso(),
                    "payment_method": "prepaid", "razorpay_payment_id": info["payment_id"]})
    else:
        upd["payment_status"] = "unpaid"
        upd["partially_paid"] = True
    await db.invoices.update_one({"id": invoice_id, "tenant_id": tid}, {"$set": upd})
    return {**s, **upd}


def payable(inv: dict) -> float:
    """Amount still to collect on an invoice (balance after prepaid)."""
    if inv.get("balance_due") is not None:
        return float(inv["balance_due"])
    return float(inv.get("total") or 0)


def discount_lines(items: list, default_rate: float, dtype: Optional[str], value: float, reason: str) -> list:
    if not dtype or not value or value <= 0:
        return []
    groups: dict = {}
    for it in items:
        if it.get("section_header") or it.get("package_quota_summary") or it.get("package_covered") \
                or it.get("is_segment_header"):
            continue
        amt = float(it.get("amount") or 0)
        if amt <= 0:
            continue
        has = "line_gst_percent" in it
        k = (float(it.get("line_gst_percent") or 0) if has else float(default_rate or 0),
             bool(it.get("line_gst_inclusive", False)) if has else False)
        groups[k] = groups.get(k, 0.0) + amt
    base = sum(groups.values())
    if base <= 0:
        return []
    disc = min(base * value / 100 if dtype == "percent" else value, base)
    label = f"Discount ({value:g}%)" if dtype == "percent" else "Discount"
    out, left = [], round(disc, 2)
    keys = list(groups)
    for i, (pct, incl) in enumerate(keys):
        part = left if i == len(keys) - 1 else round(disc * groups[(pct, incl)] / base, 2)
        left = round(left - part, 2)
        out.append({"label": f"{label} · {reason}"[:120], "qty": 1, "rate": -part, "amount": -part,
                    "transaction_type": "DISCOUNT", "line_gst_percent": pct, "line_gst_inclusive": incl,
                    "is_discount": True})
    return out


async def unapplied_prepaid_srs(tid: str, customer_id: str) -> list:
    """Prepaid SRs of a customer whose prepayment isn't on any invoice yet."""
    srs = await db.service_requests.find(
        {"tenant_id": tid, "customer_id": customer_id, "paid_upfront": True,
         "status": {"$nin": ["CANCELLED", "REJECTED", "DELETED"]}},
        {"_id": 0, "id": 1}).sort("paid_at", -1).to_list(50)
    out = []
    for s_ in srs:
        used = await db.invoices.find_one(
            {"tenant_id": tid, "status": {"$ne": "draft"}, "prepaid_amount": {"$gt": 0},
             "$or": [{"prepaid_sr_id": s_["id"]}, {"service_request_id": s_["id"]}, {"source_sr_id": s_["id"]}]},
            {"_id": 1})
        if not used:
            info = await sr_prepaid_info(tid, s_["id"])
            if info:
                out.append({"sr_id": s_["id"], **info})
    return out
