"""Reconcile Razorpay hosted payment-link payments with invoices (webhook + periodic backstop)."""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone

from core import db, new_id, now_iso, audit
from invoice_prepaid import payable

log = logging.getLogger(__name__)
_pay_locks: dict = {}


async def record_invoice_payment(inv: dict, payment_id: str, order_id: str | None, amount: float,
                                 source: str, link_id: str | None = None, method: str | None = None,
                                 vpa: str | None = None) -> bool:
    """Idempotently record a captured Razorpay payment for an invoice and mark it paid."""
    if not payment_id:
        return False
    lock = _pay_locks.setdefault(payment_id, asyncio.Lock())
    async with lock:
        try:
            return await _record(inv, payment_id, order_id, amount, source, link_id, method, vpa)
        finally:
            if not lock._waiters:
                _pay_locks.pop(payment_id, None)


async def _record(inv, payment_id, order_id, amount, source, link_id, method, vpa) -> bool:
    from payment_routes import _mark_invoice_paid
    fresh = await db.invoices.find_one({"id": inv["id"], "tenant_id": inv["tenant_id"]},
                                       {"_id": 0, "payment_status": 1, "razorpay_payment_id": 1}) or {}
    if fresh.get("payment_status") == "paid" and fresh.get("razorpay_payment_id") not in (None, payment_id):
        if not await db.payment_alerts.find_one({"tenant_id": inv["tenant_id"], "payment_id": payment_id}):
            await db.payment_alerts.insert_one({"id": new_id(), "tenant_id": inv["tenant_id"], "kind": "possible_double_payment",
                                                "invoice_id": inv["id"], "invoice_no": inv.get("invoice_no"),
                                                "payment_id": payment_id, "amount": amount, "source": source, "at": now_iso()})
            await audit(inv["tenant_id"], "razorpay", "finance.invoice.possible_double_payment", inv.get("invoice_no", ""),
                        meta={"payment_id": payment_id, "amount": amount})
        return False
    if amount + 0.5 < round(payable(inv), 2) and inv.get("payment_status") != "paid":
        if await db.invoices.count_documents({"id": inv["id"], "payment_link_mismatches.payment_id": payment_id}):
            return False
        await db.invoices.update_one({"id": inv["id"], "tenant_id": inv["tenant_id"]}, {"$push": {
            "payment_link_mismatches": {"link_id": link_id, "payment_id": payment_id,
                                        "amount": amount, "at": now_iso()}}})
        await audit(inv["tenant_id"], "razorpay", "finance.invoice.pay_link_mismatch", inv["invoice_no"],
                    meta={"amount": amount, "payment_id": payment_id, "source": source})
        return False
    pay = {
        "tenant_id": inv["tenant_id"], "invoice_id": inv["id"], "invoice_no": inv.get("invoice_no"),
        "customer_id": inv.get("customer_id"),
        "customer_name": (inv.get("customer") or {}).get("name"),
        "customer_phone": (inv.get("customer") or {}).get("phone"),
        "razorpay_order_id": order_id, "razorpay_payment_id": payment_id,
        "razorpay_payment_link_id": link_id, "amount": amount, "amount_paise": int(round(amount * 100)),
        "currency": "INR", "status": "captured", "kind": "payment_link", "source": source,
        "method": method, "vpa": vpa, "mode": os.environ.get("RAZORPAY_MODE", "live"),
        "captured_at": now_iso(), "updated_at": now_iso(),
    }
    await db.payments.update_one(
        {"tenant_id": inv["tenant_id"], "razorpay_payment_id": payment_id},
        {"$setOnInsert": {**pay, "id": new_id(), "created_at": now_iso()},
         "$push": {"events": {"event": source, "at": now_iso()}}}, upsert=True)
    await _mark_invoice_paid(inv["tenant_id"], inv["id"], pay)
    from whatsapp_core import on_invoice_paid
    on_invoice_paid(inv["tenant_id"], inv["id"], amount)
    from service_delay import invalidate
    invalidate(inv["tenant_id"])
    return True


def _fetch_link(link_id: str) -> dict | None:
    from payment_providers import _rzp_client
    rzp = _rzp_client()
    return rzp.payment_link.fetch(link_id) if rzp is not None else None


async def reconcile_invoice_links(tenant_id: str | None = None, days: int = 45, limit: int = 400) -> dict:
    """Ask Razorpay for the status of every payment link on recent unpaid invoices."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"payment_status": {"$in": ["unpaid", "partial", "overdue"]},
         "status": {"$nin": ["cancelled", "void", "draft"]},
         "$or": [{"rzp_payment_link_id": {"$nin": [None, ""]}}, {"rzp_payment_link_ids_old.0": {"$exists": True}}],
         "created_at": {"$gte": since}}
    if tenant_id:
        q["tenant_id"] = tenant_id
    invs = await db.invoices.find(q, {"_id": 0}).sort("created_at", -1).to_list(limit)
    sem = asyncio.Semaphore(6)
    stats = {"checked": 0, "paid": 0, "errors": 0}

    async def one(inv: dict):
        ids = [i for i in [inv.get("rzp_payment_link_id"), *(inv.get("rzp_payment_link_ids_old") or [])] if i]
        for lid in dict.fromkeys(ids):
            async with sem:
                try:
                    pl = await asyncio.wait_for(asyncio.to_thread(_fetch_link, lid), timeout=15)
                except Exception as e:  # noqa: BLE001
                    stats["errors"] += 1
                    log.warning("rzp link fetch failed %s: %s", lid, e)
                    continue
            stats["checked"] += 1
            if not pl or pl.get("status") != "paid":
                continue
            if (pl.get("notes") or {}).get("invoice_id") not in (None, inv["id"]):
                continue
            caps = [p for p in (pl.get("payments") or []) if p.get("status") == "captured"]
            pid = caps[0].get("payment_id") if caps else None
            amt = round(int(pl.get("amount_paid") or 0) / 100, 2)
            if pid and await record_invoice_payment(inv, pid, pl.get("order_id"), amt, "reconcile_payment_link",
                                                    link_id=lid, method=caps[0].get("method")):
                stats["paid"] += 1
                break

    await asyncio.gather(*(one(i) for i in invs))
    stats["invoices"] = len(invs)
    try:
        from customer_due_link_routes import reconcile_due_links
        stats["paid"] += await reconcile_due_links(tenant_id)
    except Exception as e:  # noqa: BLE001
        log.warning("due link reconcile failed: %s", e)
    if stats["paid"]:
        log.info("razorpay link reconcile: %s", stats)
    return stats
