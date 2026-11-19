"""Staff-side 'Deduct from wallet' on an invoice (full or partial) + admin reversal."""
from __future__ import annotations

import logging
from html import escape
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import ROLE_ADMIN, ROLE_MANAGER, ROLE_SUPERADMIN, audit, db, new_id, now_iso, require_roles
from customer_wallet_routes import _credit
from invoice_prepaid import payable

log = logging.getLogger(__name__)
router = APIRouter(tags=["invoice-wallet"])


def _r2(v) -> float:
    return round(float(v or 0), 2)


async def _load(tid: str, iid: str) -> dict:
    inv = await db.invoices.find_one({"id": iid, "tenant_id": tid}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    return inv


@router.get("/finance/invoices/{iid}/wallet-info")
async def wallet_info(iid: str, user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    inv = await _load(user["tenant_id"], iid)
    cust = await db.customers.find_one({"id": inv.get("customer_id"), "tenant_id": user["tenant_id"]},
                                       {"_id": 0, "wallet_balance": 1, "wallet_closed": 1}) if inv.get("customer_id") else None
    due = 0.0 if inv.get("payment_status") == "paid" else _r2(payable(inv))
    return {"has_customer": bool(cust), "balance": _r2((cust or {}).get("wallet_balance")),
            "wallet_closed": bool((cust or {}).get("wallet_closed")), "due": due,
            "wallet_paid_amount": _r2(inv.get("wallet_paid_amount")),
            "deductions": inv.get("wallet_deductions") or []}


class DeductIn(BaseModel):
    amount: float = Field(gt=0, le=1_000_000)
    notes: Optional[str] = Field(default=None, max_length=300)


async def _notify(request: Request, tid: str, inv: dict, amount: float, due: float, balance: float):
    from finance_routes import _build_ebill_url, _public_base_url_for_tenant
    from mgmt_email import send_email
    cid = inv.get("customer_id")
    base = await _public_base_url_for_tenant(request, tid)
    link = _build_ebill_url(base, inv["invoice_no"])
    msg = (f"₹{amount:,.2f} was paid from your wallet for bill {inv['invoice_no']}. "
           + (f"Balance due on the bill: ₹{due:,.2f}." if due > 0 else "The bill is fully paid.")
           + f" Wallet balance now: ₹{balance:,.2f}.")
    await db.customer_popups.insert_one({
        "id": new_id(), "tenant_id": tid, "customer_id": cid, "kind": "wallet_debit",
        "title": "Paid from wallet", "body": msg, "amount": amount, "balance_due": due,
        "invoices": [{"invoice_no": inv["invoice_no"], "date": inv.get("date"), "due": due, "ebill_url": link}],
        "created_at": now_iso(), "seen_at": None, "dismissed_at": None})
    email = (inv.get("customer") or {}).get("email")
    if not email:
        c = await db.customers.find_one({"id": cid, "tenant_id": tid}, {"_id": 0, "email": 1})
        email = (c or {}).get("email")
    if not email:
        return "no email"
    name = (inv.get("customer") or {}).get("name") or "Customer"
    html = (f"<p>Dear {escape(name)},</p><p>{escape(msg)}</p>"
            f"<p><a href='{escape(link)}' style='display:inline-block;padding:10px 18px;background:#D71920;color:#fff;"
            f"border-radius:999px;text-decoration:none;font-weight:700'>View bill"
            f"{' &amp; pay balance' if due > 0 else ''}</a></p>"
            "<p style='color:#717782;font-size:12px'>You can pay any balance by UPI / online on the bill page, "
            "or recharge your wallet in the app.</p>")
    try:
        await send_email(to=email, subject=f"Wallet payment for bill {inv['invoice_no']}", html=html)
        return "sent"
    except Exception as e:  # noqa: BLE001 — notification must never undo the payment
        log.warning("wallet debit email failed for %s: %s", inv["invoice_no"], e)
        return "failed"


@router.post("/finance/invoices/{iid}/wallet-deduct")
async def wallet_deduct(iid: str, body: DeductIn, request: Request,
                        user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    tid = user["tenant_id"]
    inv = await _load(tid, iid)
    if "draft" in (inv.get("status"), inv.get("payment_status")):
        raise HTTPException(400, "Approve the draft before collecting payment")
    if inv.get("payment_status") == "paid":
        raise HTTPException(400, "Invoice already paid")
    if not inv.get("customer_id"):
        raise HTTPException(400, "Walk-in bill has no customer wallet")
    due = _r2(payable(inv))
    amount = _r2(body.amount)
    if amount > due + 0.001:
        raise HTTPException(400, f"Amount is more than the amount due (₹{due:,.2f})")
    now = now_iso()
    lock = await db.invoices.update_one(
        {"id": iid, "tenant_id": tid, "payment_status": {"$ne": "paid"}, "wallet_lock": {"$in": [None, False]},
         "updated_at": inv.get("updated_at")},
        {"$set": {"wallet_lock": True}})
    if not lock.modified_count:
        raise HTTPException(409, "This bill was just updated by someone else — reopen it and try again")
    try:
        return await _do_deduct(request, tid, iid, inv, user, body, due, amount, now)
    finally:
        await db.invoices.update_one({"id": iid, "tenant_id": tid}, {"$unset": {"wallet_lock": ""}})


async def _do_deduct(request, tid, iid, inv, user, body, due, amount, now):
    scope = {"tenant_id": tid, "customer_id": inv["customer_id"]}
    wtx = await _credit(scope, -amount, "debit_service", {
        "invoice_ids": [iid], "invoice_nos": [inv["invoice_no"]], "source": "invoice_staff_deduct",
        "notes": body.notes or f"Bill {inv['invoice_no']} paid from wallet by staff",
        "staff_id": user["id"], "staff_name": user.get("name")})
    new_due = _r2(max(due - amount, 0))
    paid_now = new_due <= 0.009
    pay_txn_id = new_id()
    await db.transactions.insert_one({
        "id": pay_txn_id, "tenant_id": tid, "type": "payment", "customer_id": inv["customer_id"],
        "invoice_id": iid, "invoice_no": inv["invoice_no"], "amount": amount, "method": "wallet",
        "provider": "wallet", "wallet_txn_id": wtx["id"], "status": "captured",
        "verified_by_id": user["id"], "verified_by_name": user.get("name"), "verified_at": now,
        "partial": not paid_now, "notes": body.notes, "created_at": now, "paid_at": now})
    upd = {"balance_due": 0.0 if paid_now else new_due, "partially_paid": not paid_now, "updated_at": now}
    if paid_now:
        upd.update({"payment_status": "paid", "paid_at": now, "paid_txn_id": pay_txn_id,
                    "payment_method": "wallet",
                    "payment_verified_by_id": user["id"], "payment_verified_by": user.get("name") or user.get("email"),
                    "payment_verified_at": now})
    await db.invoices.update_one({"id": iid, "tenant_id": tid}, {
        "$set": upd, "$inc": {"wallet_paid_amount": amount},
        "$push": {"wallet_deductions": {"wallet_txn_id": wtx["id"], "payment_txn_id": pay_txn_id, "amount": amount,
                                        "at": now, "by_id": user["id"], "by_name": user.get("name"), "notes": body.notes,
                                        "completed_bill": paid_now}}})
    if paid_now and inv.get("service_request_id"):
        await db.service_requests.update_one({"id": inv["service_request_id"], "tenant_id": tid},
                                             {"$set": {"payment_status": "paid", "paid_at": now}})
    await audit(tid, user["id"], "finance.payment.wallet_deduct", inv["invoice_no"],
                meta={"amount": amount, "balance_due": upd["balance_due"], "wallet_after": wtx["balance_after"]})
    if paid_now:
        inv_after = await db.invoices.find_one({"id": iid, "tenant_id": tid}, {"_id": 0})
        from referral_routes import maybe_credit_partner_commission, maybe_credit_referral
        await maybe_credit_referral(tid, inv_after)
        await maybe_credit_partner_commission(tid, inv_after)
    email = await _notify(request, tid, inv, amount, upd["balance_due"], _r2(wtx["balance_after"]))
    return {"success": True, "deducted": amount, "balance_due": upd["balance_due"], "paid": paid_now,
            "wallet_balance": _r2(wtx["balance_after"]), "email": email}


@router.post("/finance/invoices/{iid}/wallet-deductions/{wtid}/reverse")
async def reverse_deduction(iid: str, wtid: str, user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    tid = user["tenant_id"]
    inv = await _load(tid, iid)
    d = next((x for x in inv.get("wallet_deductions") or [] if x["wallet_txn_id"] == wtid and not x.get("reversed_at")), None)
    if not d:
        raise HTTPException(404, "Deduction not found or already reversed")
    if inv.get("payment_status") == "paid" and inv.get("paid_txn_id") not in (None, d["payment_txn_id"]) \
            and not str(inv.get("payment_method") or "").startswith("wallet"):
        raise HTTPException(400, "Bill was settled by another payment; reverse that payment first")
    now = now_iso()
    amount = _r2(d["amount"])
    wtx = await _credit({"tenant_id": tid, "customer_id": inv["customer_id"]}, amount, "refund", {
        "invoice_ids": [iid], "invoice_nos": [inv["invoice_no"]], "source": "invoice_wallet_reverse",
        "reversal_of": wtid, "notes": f"Reversed wallet payment on bill {inv['invoice_no']}",
        "staff_id": user["id"], "staff_name": user.get("name")})
    was_paid = inv.get("payment_status") == "paid"
    cur_due = 0.0 if was_paid else _r2(payable(inv))
    upd = {"balance_due": _r2(cur_due + amount), "partially_paid": bool(
        float(inv.get("prepaid_amount") or 0) or _r2(inv.get("wallet_paid_amount")) - amount > 0.009),
        "payment_status": "unpaid", "updated_at": now,
        "wallet_deductions.$[d].reversed_at": now, "wallet_deductions.$[d].reversed_by": user.get("name")}
    unset = {"paid_at": "", "paid_txn_id": "", "payment_method": "", "payment_verified_by_id": "",
             "payment_verified_by": "", "payment_verified_at": ""} if was_paid else {}
    await db.invoices.update_one({"id": iid, "tenant_id": tid},
                                 {"$set": upd, "$inc": {"wallet_paid_amount": -amount}, **({"$unset": unset} if unset else {})},
                                 array_filters=[{"d.wallet_txn_id": wtid}])
    await db.transactions.update_one({"id": d["payment_txn_id"], "tenant_id": tid},
                                     {"$set": {"status": "reversed", "reversed_at": now, "reversed_by": user["id"]}})
    if was_paid and inv.get("service_request_id"):
        await db.service_requests.update_one({"id": inv["service_request_id"], "tenant_id": tid},
                                             {"$set": {"payment_status": "unpaid"}, "$unset": {"paid_at": ""}})
    await audit(tid, user["id"], "finance.payment.wallet_reverse", inv["invoice_no"],
                meta={"amount": amount, "wallet_after": wtx["balance_after"]})
    return {"success": True, "refunded": amount, "balance_due": upd["balance_due"], "wallet_balance": _r2(wtx["balance_after"])}
