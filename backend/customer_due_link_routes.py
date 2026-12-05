"""One Razorpay payment link for a customer's full due (all unpaid bills, settled oldest first)."""
import asyncio
import logging
import time

from fastapi import APIRouter, Depends, HTTPException, Request

from core import db, audit, new_id, now_iso, require_roles
from finance_routes import FINANCE_OPERATORS
from invoice_prepaid import payable
from invoice_paylink_routes import _wa_phone, _notify, _cancel_link

router = APIRouter(tags=["customer-due-link"])
log = logging.getLogger(__name__)
_UNPAID = ["unpaid", "partial", "overdue"]
_DEAD = ["cancelled", "void", "voided", "draft", "deleted", "rejected"]
ROLES = FINANCE_OPERATORS


async def _unpaid(tid: str, cid: str) -> list:
    invs = await db.invoices.find({"tenant_id": tid, "customer_id": cid, "payment_status": {"$in": _UNPAID},
                                   "status": {"$nin": _DEAD}}, {"_id": 0}).sort("date", 1).to_list(300)
    return [i for i in invs if round(payable(i), 2) > 0]


def _create(amount: float, cust: dict, tid: str, ref: str) -> dict | None:
    from payment_providers import _rzp_client
    rzp = _rzp_client()
    if rzp is None:
        return None
    return rzp.payment_link.create({
        "amount": int(round(amount * 100)), "currency": "INR", "accept_partial": False,
        "description": f"Rescigo dues · {cust.get('name') or ''}"[:255], "reference_id": ref[:40],
        "customer": {"name": cust.get("name") or "", "contact": cust.get("phone") or "", "email": cust.get("email") or ""},
        "notify": {"sms": bool(cust.get("phone")), "email": bool(cust.get("email"))},
        "reminder_enable": True,
        "notes": {"kind": "customer_dues", "customer_id": cust["id"], "tenant_id": tid},
    })


@router.post("/customers/{cid}/due-pay-link")
async def due_pay_link(cid: str, request: Request, user: dict = Depends(require_roles(*ROLES))):
    tid = user["tenant_id"]
    cust = await db.customers.find_one({"id": cid, "tenant_id": tid}, {"_id": 0, "id": 1, "name": 1, "phone": 1, "email": 1})
    if not cust:
        raise HTTPException(404, "Customer not found")
    invs = await _unpaid(tid, cid)
    amount = round(sum(payable(i) for i in invs), 2)
    base = {"customer_name": cust.get("name"), "customer_phone": cust.get("phone"),
            "wa_phone": _wa_phone(cust.get("phone")), "invoice_no": f"{len(invs)} unpaid bill{'' if len(invs) == 1 else 's'}",
            "amount": amount, "served_by": "Rescigo team",
            "service_date": f"since {invs[0].get('date')}" if invs else ""}
    if amount <= 0:
        return {**base, "paid": True, "payment_link_url": None, "qr_url": None, "whatsapp_text": "", "link_mode": "none"}
    ids = [i["id"] for i in invs]
    prev = await db.due_pay_links.find_one({"tenant_id": tid, "customer_id": cid, "status": "created"}, {"_id": 0})
    link, err = None, None
    if prev and prev.get("amount") == amount and prev.get("invoice_ids") == ids:
        link = prev["short_url"]
    else:
        pl = None
        try:
            for attempt in range(3):
                try:
                    pl = await asyncio.wait_for(asyncio.to_thread(
                        _create, amount, cust, tid, f"DUE-{cust['id'][:8]}-{int(time.time())}"), timeout=15)
                    break
                except Exception as te:  # noqa: BLE001
                    if attempt == 2:
                        raise
                    log.info("due link retry %s: %s", cid, te)
                    await asyncio.sleep(1 + attempt)
        except Exception as e:  # noqa: BLE001
            err = str(e)[:200] or "Razorpay did not respond"
        if not pl and not err:
            err = "Razorpay is not configured on the server"
        if pl and pl.get("short_url"):
            link = pl["short_url"]
            if prev:
                try:
                    await asyncio.wait_for(asyncio.to_thread(_cancel_link, prev["link_id"]), timeout=10)
                except Exception as e:  # noqa: BLE001
                    log.warning("cancel old due link failed: %s", e)
                await db.due_pay_links.update_one({"id": prev["id"]}, {"$set": {"status": "replaced"}})
            await db.due_pay_links.insert_one({
                "id": new_id(), "tenant_id": tid, "customer_id": cid, "link_id": pl["id"], "short_url": link,
                "amount": amount, "invoice_ids": ids, "invoice_nos": [i.get("invoice_no") for i in invs],
                "status": "created", "created_by": user["id"], "created_at": now_iso()})
            await audit(tid, user["id"], "customer.due_pay_link", cid, meta={"amount": amount, "bills": len(ids)})
    bills = ", ".join(i.get("invoice_no") or "" for i in invs[:8]) + (" …" if len(invs) > 8 else "")
    msg = (f"Dear {cust.get('name') or 'Customer'},\nYour pending amount with Rescigo Health is ₹{amount:.2f} "
           f"for {len(invs)} bill{'' if len(invs) == 1 else 's'} ({bills}).\n"
           + (f"Pay securely online: {link}\n" if link else "") + "Thank you.")
    return {**base, "paid": False, "payment_link_url": link, "qr_url": link, "link_mode": "razorpay" if link else "none",
            "whatsapp_text": msg, "link_error": err if not link else None,
            "razorpay_notified": bool(link) and bool(cust.get("phone") or cust.get("email"))}


@router.post("/customers/{cid}/due-pay-link/notify")
async def due_pay_link_notify(cid: str, user: dict = Depends(require_roles(*ROLES))):
    tid = user["tenant_id"]
    dl = await db.due_pay_links.find_one({"tenant_id": tid, "customer_id": cid, "status": "created"}, {"_id": 0})
    if not dl:
        raise HTTPException(404, "Create the payment link first")
    sent = []
    for medium in ("sms", "email"):
        try:
            await asyncio.wait_for(asyncio.to_thread(_notify, dl["link_id"], medium), timeout=15)
            sent.append(medium)
        except Exception as e:  # noqa: BLE001
            log.info("due link notify %s failed: %s", medium, e)
    if not sent:
        raise HTTPException(400, "Razorpay could not send SMS or email for this customer — use WhatsApp or Copy link")
    return {"sent": sent}


async def settle_due_link(link_id: str, payment_id: str, order_id: str | None, amount: float, source: str,
                          method: str | None = None, vpa: str | None = None) -> bool:
    """Spread one customer-dues payment over the linked bills, oldest first."""
    from razorpay_reconcile import record_invoice_payment
    dl = await db.due_pay_links.find_one({"link_id": link_id}, {"_id": 0})
    if not dl or dl.get("status") == "paid":
        return bool(dl)
    left = round(amount, 2)
    settled = []
    invs = await db.invoices.find({"tenant_id": dl["tenant_id"], "id": {"$in": dl["invoice_ids"]}}, {"_id": 0}).to_list(300)
    for inv in sorted(invs, key=lambda i: str(i.get("date") or "")):
        due = round(payable(inv), 2)
        if inv.get("payment_status") == "paid" or due <= 0:
            continue
        if due > left + 0.5:
            break
        if await record_invoice_payment(inv, payment_id, order_id, due, source, link_id=link_id, method=method, vpa=vpa):
            settled.append(inv.get("invoice_no"))
            left = round(left - due, 2)
    await db.payments.update_one({"tenant_id": dl["tenant_id"], "razorpay_payment_id": payment_id}, {"$set": {
        "amount": round(amount, 2), "amount_paise": int(round(amount * 100)), "kind": "customer_dues",
        "invoice_ids": dl["invoice_ids"], "settled_invoices": settled, "invoice_no": ", ".join(settled)[:200],
        "customer_id": dl["customer_id"]}})
    if left > 0.5:
        await db.payment_alerts.insert_one({"id": new_id(), "tenant_id": dl["tenant_id"], "kind": "due_link_unallocated",
                                            "customer_id": dl["customer_id"], "payment_id": payment_id,
                                            "amount": round(left, 2), "at": now_iso()})
    await db.due_pay_links.update_one({"link_id": link_id}, {"$set": {
        "status": "paid", "paid_at": now_iso(), "payment_id": payment_id, "paid_amount": amount,
        "settled_invoices": settled, "unallocated": max(left, 0)}})
    await audit(dl["tenant_id"], "razorpay", "customer.due_link_paid", dl["customer_id"],
                meta={"amount": amount, "settled": settled, "unallocated": max(left, 0)})
    return True


def _fetch(link_id: str):
    from payment_providers import _rzp_client
    rzp = _rzp_client()
    return rzp.payment_link.fetch(link_id) if rzp else None


async def reconcile_due_links(tenant_id: str | None = None) -> int:
    q = {"status": "created"}
    if tenant_id:
        q["tenant_id"] = tenant_id
    n = 0
    for dl in await db.due_pay_links.find(q, {"_id": 0}).sort("created_at", -1).to_list(200):
        try:
            pl = await asyncio.wait_for(asyncio.to_thread(_fetch, dl["link_id"]), timeout=15)
        except Exception as e:  # noqa: BLE001
            log.warning("due link fetch failed: %s", e)
            continue
        if pl and pl.get("status") == "paid":
            caps = [p for p in (pl.get("payments") or []) if p.get("status") == "captured"]
            if caps and await settle_due_link(dl["link_id"], caps[0]["payment_id"], pl.get("order_id"),
                                              round(int(pl.get("amount_paid") or 0) / 100, 2), "reconcile_due_link",
                                              method=caps[0].get("method")):
                n += 1
    return n
