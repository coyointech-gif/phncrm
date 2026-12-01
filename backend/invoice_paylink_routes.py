"""Razorpay payment link + QR + WhatsApp share data for a single invoice."""
from __future__ import annotations

import asyncio
import time
import logging
import re

from fastapi import APIRouter, Depends, HTTPException, Request

from core import db, audit, now_iso, require_roles, get_current_staff
from finance_routes import FINANCE_OPERATORS, _public_base_url_for_tenant, _build_ebill_url
from invoice_prepaid import payable

router = APIRouter(tags=["invoice-paylink"])
log = logging.getLogger(__name__)


def _create_link(amount: float, inv: dict, cust: dict) -> dict | None:
    from payment_providers import _rzp_client
    rzp = _rzp_client()
    if rzp is None or amount <= 0:
        return None
    ref = f"{inv['invoice_no']}-{int(time.time())}"[:40]
    return rzp.payment_link.create({
        "amount": int(round(amount * 100)), "currency": "INR", "accept_partial": False,
        "description": f"Rescigo bill {inv['invoice_no']}"[:255], "reference_id": ref,
        "customer": {"name": cust.get("name") or "", "contact": cust.get("phone") or "",
                     "email": cust.get("email") or ""},
        "notify": {"sms": False, "email": False},
        "notes": {"invoice_id": inv["id"], "tenant_id": inv["tenant_id"], "kind": "invoice"},
    })


def _cancel_link(plid: str) -> None:
    from payment_providers import _rzp_client
    rzp = _rzp_client()
    if rzp is not None and plid:
        rzp.payment_link.cancel(plid)


def _wa_phone(phone: str) -> str:
    d = re.sub(r"\D", "", phone or "")
    return f"91{d}" if len(d) == 10 else d


async def _pay_link(request: Request, tid: str, inv: dict) -> dict:
    cust = inv.get("customer") or {}
    if inv.get("customer_id"):
        cust = (await db.customers.find_one(
            {"id": inv["customer_id"], "tenant_id": tid},
            {"_id": 0, "name": 1, "phone": 1, "email": 1})) or cust
    amount = round(payable(inv), 2)
    ebill = inv.get("ebill_url") or _build_ebill_url(
        await _public_base_url_for_tenant(request, tid), inv["invoice_no"])
    paid = inv.get("payment_status") == "paid" or amount <= 0
    link = None
    if not paid:
        if inv.get("payment_link_url") and float(inv.get("payment_link_amount") or -1) == amount:
            link = inv["payment_link_url"]
        else:
            try:
                pl = await asyncio.wait_for(asyncio.to_thread(_create_link, amount, inv, cust), timeout=15)
            except Exception as e:  # noqa: BLE001
                log.warning("invoice pay link failed %s: %s", inv["invoice_no"], e)
                pl = None
            if pl and pl.get("short_url"):
                link = pl["short_url"]
                if inv.get("rzp_payment_link_id"):
                    try:
                        await asyncio.wait_for(asyncio.to_thread(_cancel_link, inv["rzp_payment_link_id"]), timeout=10)
                    except Exception as e:  # noqa: BLE001
                        log.warning("cancel old pay link failed %s: %s", inv["invoice_no"], e)
                await db.invoices.update_one({"id": inv["id"], "tenant_id": tid}, {"$set": {
                    "payment_link_url": link, "rzp_payment_link_id": pl.get("id"),
                    "payment_link_amount": amount, "payment_link_created_at": now_iso()}})
    staff = inv.get("field_staff_name") or "Rescigo team"
    sdate = inv.get("service_date") or inv.get("date") or ""
    msg = (f"Dear {cust.get('name') or 'Customer'},\n"
           f"Thank you for choosing Rescigo Health. Your bill {inv['invoice_no']} is ready.\n"
           f"Service date: {sdate}\nServiced by: {staff}\nBill amount: ₹{amount:.2f}\n"
           f"E-bill: {ebill}\n" + (f"Pay securely online: {link}\n" if link else "")
           + "Thank you.")
    return {
        "invoice_id": inv["id"], "invoice_no": inv["invoice_no"], "amount": amount,
        "paid": paid, "payment_link_url": link, "ebill_url": ebill,
        "qr_url": link or ebill, "link_mode": "razorpay" if link else "ebill",
        "customer_name": cust.get("name"), "customer_phone": cust.get("phone"),
        "wa_phone": _wa_phone(cust.get("phone")), "service_date": sdate,
        "served_by": staff, "whatsapp_text": msg,
    }


@router.post("/finance/invoices/{iid}/pay-link")
async def office_pay_link(iid: str, request: Request,
                          user: dict = Depends(require_roles(*FINANCE_OPERATORS))):
    tid = user["tenant_id"]
    inv = await db.invoices.find_one({"id": iid, "tenant_id": tid}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv.get("status") == "draft":
        raise HTTPException(400, "Approve the draft before collecting payment")
    out = await _pay_link(request, tid, inv)
    await audit(tid, user["id"], "finance.invoice.pay_link", inv["invoice_no"], meta={"mode": out["link_mode"]})
    return out


@router.post("/staff-app/invoices/{iid}/pay-link")
async def staff_pay_link(iid: str, request: Request, staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    inv = await db.invoices.find_one({"id": iid, "tenant_id": tid, "created_by": staff["id"]}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv.get("status") == "draft":
        raise HTTPException(400, "This invoice is waiting for office verification")
    return await _pay_link(request, tid, inv)


async def handle_payment_link_paid(payload: dict) -> bool:
    """Webhook `payment_link.paid` → mark the linked invoice paid."""
    ple = (payload.get("payload", {}).get("payment_link", {}) or {}).get("entity", {}) or {}
    pe = (payload.get("payload", {}).get("payment", {}) or {}).get("entity", {}) or {}
    iid = (ple.get("notes") or {}).get("invoice_id")
    if not iid:
        return False
    inv = await db.invoices.find_one({"id": iid}, {"_id": 0})
    if not inv:
        return False
    paid_amt = round(int(ple.get("amount_paid") or pe.get("amount") or 0) / 100, 2)
    stale = inv.get("rzp_payment_link_id") and ple.get("id") and ple["id"] != inv["rzp_payment_link_id"]
    if stale or paid_amt + 0.5 < round(payable(inv), 2):
        await db.invoices.update_one({"id": iid}, {"$push": {"payment_link_mismatches": {
            "link_id": ple.get("id"), "payment_id": pe.get("id"), "amount": paid_amt, "at": now_iso()}}})
        await audit(inv["tenant_id"], "razorpay_webhook", "finance.invoice.pay_link_mismatch",
                    inv["invoice_no"], meta={"amount": paid_amt, "link_id": ple.get("id")})
        return False
    from payment_routes import _mark_invoice_paid
    await _mark_invoice_paid(inv["tenant_id"], iid, {
        "customer_id": inv.get("customer_id"),
        "amount": paid_amt,
        "razorpay_order_id": pe.get("order_id") or ple.get("order_id"),
        "razorpay_payment_id": pe.get("id"),
    })
    return True
