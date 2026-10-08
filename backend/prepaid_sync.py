"""Iter 255 · Sync prepaid (pay-and-book) SR + health-booking payments into
the finance ledgers (`transactions` + `payments`) so they appear on the
Transactions and Razorpay Payments pages. Idempotent; also backfills
legacy rows on startup (incl. customer_id/type on manual txns).
"""
from __future__ import annotations

import logging

from core import db, new_id, now_iso

logger = logging.getLogger(__name__)


async def _customer(tid: str, cid: str | None) -> dict:
    if not cid:
        return {}
    return await db.customers.find_one({"tenant_id": tid, "id": cid},
                                       {"_id": 0, "name": 1, "phone": 1}) or {}


async def sr_prepaid_amount(sr: dict) -> float:
    if sr.get("prepaid_amount") is not None:
        return float(sr["prepaid_amount"])
    paise = sr.get("razorpay_order_amount_paise") or 0
    siblings = 1
    if sr.get("razorpay_order_id"):
        siblings = await db.service_requests.count_documents(
            {"tenant_id": sr["tenant_id"], "razorpay_order_id": sr["razorpay_order_id"]})
    if siblings > 1:
        from me_service_requests_routes import _sr_computed_total
        amount = float((await _sr_computed_total(sr))["grand_total"])
    else:
        amount = round(paise / 100, 2) if paise else float(sr.get("quote_amount") or 0)
    await db.service_requests.update_one({"id": sr["id"]}, {"$set": {"prepaid_amount": amount}})
    return amount


async def _ledger(tid: str, key: dict, txn: dict, pay: dict | None) -> bool:
    created = False
    if not await db.transactions.find_one({"tenant_id": tid, **key}, {"_id": 1}):
        await db.transactions.insert_one({"id": new_id(), "tenant_id": tid, **key, **txn})
        created = True
    if pay and not await db.payments.find_one({"tenant_id": tid, **key}, {"_id": 1}):
        await db.payments.insert_one({"id": new_id(), "tenant_id": tid, **key, **pay})
        created = True
    return created


async def record_sr_prepaid(sr_id: str) -> bool:
    sr = await db.service_requests.find_one({"id": sr_id}, {"_id": 0})
    if not sr or not sr.get("paid_upfront") or not sr.get("razorpay_payment_id"):
        return False
    tid = sr["tenant_id"]
    amount = await sr_prepaid_amount(sr)
    c = await _customer(tid, sr.get("customer_id"))
    name = c.get("name") or sr.get("customer_name")
    phone = c.get("phone") or sr.get("customer_phone")
    at = sr.get("paid_at") or now_iso()
    key = {"service_request_id": sr_id, "razorpay_payment_id": sr["razorpay_payment_id"]}
    common = {"customer_id": sr.get("customer_id"), "request_no": sr.get("request_no"),
              "invoice_no": sr.get("request_no"), "amount": amount, "created_at": at, "paid_at": at,
              "purpose": "sr_prepaid"}
    txn = {**common, "type": "payment", "provider": "razorpay", "method": "razorpay",
           "status": "captured", "txn_no": sr["razorpay_payment_id"],
           "razorpay_order_id": sr.get("razorpay_order_id"), "notes": "Pay & Book (prepaid SR)"}
    pay = {**common, "customer_name": name, "customer_phone": phone,
           "razorpay_order_id": sr.get("razorpay_order_id"), "amount_paise": int(round(amount * 100)),
           "currency": "INR", "status": "captured", "events": [{"event": "sr.prepaid.synced", "at": now_iso()}]}
    return await _ledger(tid, key, txn, pay)


async def record_health_payment(booking_id: str) -> bool:
    b = await db.health_bookings.find_one({"id": booking_id}, {"_id": 0, "timeline": 0})
    p = (b or {}).get("payment") or {}
    if not b or b.get("payment_status") not in ("paid", "refunded") or not p.get("payment_id"):
        return False
    tid = b["tenant_id"]
    c = await _customer(tid, b.get("customer_id"))
    key = {"health_booking_id": booking_id, "external_payment_id": p["payment_id"]}
    common = {"customer_id": b.get("customer_id"), "invoice_no": b.get("no"), "amount": p.get("amount"),
              "created_at": p.get("paid_at"), "paid_at": p.get("paid_at"), "purpose": "health_booking"}
    txn = {**common, "type": "payment", "provider": p.get("source"), "method": p.get("source"),
           "status": "captured" if p.get("source") == "razorpay" else "paid", "txn_no": p["payment_id"],
           "notes": f"Health booking {b.get('no')}"}
    pay = None
    if p.get("source") == "razorpay":
        pay = {**common, "customer_name": c.get("name"), "customer_phone": c.get("phone") or b.get("customer_phone"),
               "razorpay_payment_id": p["payment_id"], "razorpay_order_id": b.get("razorpay_order_id"),
               "amount_paise": int(round(float(p.get("amount") or 0) * 100)), "currency": "INR",
               "status": "captured", "events": [{"event": "health.paid.synced", "at": now_iso()}]}
    return await _ledger(tid, key, txn, pay)


async def backfill_all() -> dict:
    out = {"sr": 0, "health": 0, "manual_fixed": 0}
    try:
        async for sr in db.service_requests.find(
                {"paid_upfront": True, "razorpay_payment_id": {"$nin": [None, ""]}}, {"_id": 0, "id": 1}):
            out["sr"] += await record_sr_prepaid(sr["id"])
        async for b in db.health_bookings.find(
                {"payment_status": {"$in": ["paid", "refunded"]}}, {"_id": 0, "id": 1}):
            out["health"] += await record_health_payment(b["id"])
        async for t in db.transactions.find(
                {"invoice_id": {"$nin": [None, ""]},
                 "$or": [{"customer_id": {"$in": [None, ""]}}, {"type": {"$exists": False}}]},
                {"_id": 0, "id": 1, "tenant_id": 1, "invoice_id": 1, "customer_id": 1, "type": 1}):
            inv = await db.invoices.find_one({"id": t["invoice_id"], "tenant_id": t["tenant_id"]},
                                             {"_id": 0, "customer_id": 1})
            upd = {}
            if not t.get("customer_id") and (inv or {}).get("customer_id"):
                upd["customer_id"] = inv["customer_id"]
            if not t.get("type"):
                upd["type"] = "payment"
            if upd:
                await db.transactions.update_one({"id": t["id"]}, {"$set": upd})
                out["manual_fixed"] += 1
    except Exception:  # noqa: BLE001
        logger.exception("prepaid/ledger backfill failed")
    logger.info("ledger backfill: %s", out)
    return out
