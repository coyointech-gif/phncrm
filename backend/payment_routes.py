"""Razorpay payment integration.

Public surface:
- POST /api/payments/razorpay/order              (auth: customer) — create order from invoice_id
- POST /api/payments/razorpay/verify             (auth: customer) — verify post-checkout signature
- POST /api/payments/razorpay/webhook            (no-auth, signature-validated)
- GET  /api/payments/razorpay/config             (no-auth) — public publishable key + mode
- GET  /api/payments                             (auth: admin)  — list payments

DESIGN NOTES
- Amounts are stored in **paise** in the order/payment payloads (Razorpay convention).
- Every charge produces a row in db.payments with a unique compound (tenant_id, razorpay_order_id, razorpay_payment_id) so the webhook is idempotent.
- The webhook is the source of truth for `invoice.payment_status='paid'`. The /verify endpoint flips it
  optimistically too, so the customer sees instant success even if the webhook is delayed.
- Switching to TEST keys is a config-only change (RAZORPAY_MODE + RAZORPAY_KEY_ID/SECRET in .env). No code change.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
from datetime import datetime, timezone
from typing import List, Optional

import razorpay
from payment_providers import make_rzp_client, rzp_call
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from invoice_prepaid import payable
from core import (
    db, audit, new_id, now_iso,
    get_current_user, require_roles, get_current_customer,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW,
)

router = APIRouter(prefix="/payments/razorpay", tags=["payments"])
router_admin = APIRouter(tags=["payments"])  # admin listing


def _client() -> razorpay.Client:
    key = os.environ.get("RAZORPAY_KEY_ID", "")
    secret = os.environ.get("RAZORPAY_KEY_SECRET", "")
    if not key or not secret:
        raise HTTPException(503, "Razorpay is not configured on the server")
    c = make_rzp_client(key, secret)
    c.set_app_details({"title": "Rescigo Health", "version": "1.0"})
    return c


# --------------------------- Public config ---------------------------
@router.get("/config")
async def razorpay_config():
    """Returns the Razorpay publishable key + mode for the React frontend.
    Secret is NEVER exposed."""
    return {
        "key_id": os.environ.get("RAZORPAY_KEY_ID", ""),
        "mode": os.environ.get("RAZORPAY_MODE", "test"),
        "currency": "INR",
    }


# --------------------------- Order creation ---------------------------
class OrderIn(BaseModel):
    invoice_id: str


@router.post("/order")
async def create_order(body: OrderIn, customer: dict = Depends(get_current_customer)):
    """Customer-side: creates a Razorpay order for the given invoice.
    Returns order_id + amount in paise + currency, ready to feed into the JS SDK."""
    tid = customer["tenant_id"]
    inv = await db.invoices.find_one(
        {"id": body.invoice_id, "tenant_id": tid, "customer_id": customer["id"]},
        {"_id": 0},
    )
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv.get("payment_status") == "paid":
        raise HTTPException(400, "Invoice is already paid")
    if inv.get("payment_status") == "draft":
        raise HTTPException(400, "Invoice is awaiting admin approval")
    amount_paise = int(round(payable(inv) * 100))
    if amount_paise <= 0:
        raise HTTPException(400, "Invoice has no payable amount")

    receipt = f"INV-{inv['invoice_no']}"[:40]  # Razorpay limit is 40 chars
    notes = {
        "tenant_id": tid,
        "invoice_id": inv["id"],
        "invoice_no": inv.get("invoice_no", ""),
        "customer_id": customer["id"],
        "customer_name": (customer.get("name") or "")[:80],
    }
    try:
        order = await rzp_call(_client().order.create, {
            "amount": amount_paise,
            "currency": "INR",
            "receipt": receipt,
            "payment_capture": 1,  # auto-capture
            "notes": notes,
        })
    except razorpay.errors.BadRequestError as e:
        raise HTTPException(400, f"Razorpay rejected the order: {e}")
    except Exception as e:  # network etc.
        raise HTTPException(502, f"Razorpay unavailable: {e}")

    # Persist the order locally so the webhook + verify can find it
    await db.payments.insert_one({
        "id": new_id(),
        "tenant_id": tid,
        "invoice_id": inv["id"],
        "invoice_no": inv.get("invoice_no"),
        "customer_id": customer["id"],
        "customer_name": customer.get("name"),
        "customer_phone": customer.get("phone"),
        "razorpay_order_id": order["id"],
        "razorpay_payment_id": None,
        "razorpay_signature": None,
        "amount": payable(inv),
        "amount_paise": amount_paise,
        "currency": "INR",
        "status": "created",  # created → captured | failed | refunded
        "mode": os.environ.get("RAZORPAY_MODE", "test"),
        "events": [{"event": "order.created", "at": now_iso()}],
        "created_at": now_iso(),
        "updated_at": now_iso(),
    })
    await audit(
        tid, customer["id"], "razorpay.order.create", inv["id"],
        meta={"order_id": order["id"], "amount_paise": amount_paise},
    )
    return {
        "order_id": order["id"],
        "amount": amount_paise,
        "currency": "INR",
        "key_id": os.environ.get("RAZORPAY_KEY_ID", ""),
        "invoice_no": inv.get("invoice_no"),
        "prefill": {
            "name": customer.get("name", ""),
            "email": customer.get("email", ""),
            "contact": customer.get("phone", ""),
        },
        "notes": notes,
    }


# --------------------------- Verify signature ---------------------------
class VerifyIn(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


@router.post("/verify")
async def verify_payment(body: VerifyIn, customer: dict = Depends(get_current_customer)):
    """Called by the React handler immediately after Razorpay's modal returns success.
    HMAC-SHA256 of `<order_id>|<payment_id>` keyed with the SECRET must match the signature."""
    secret = os.environ.get("RAZORPAY_KEY_SECRET", "")
    if not secret:
        raise HTTPException(503, "Razorpay not configured")

    expected = hmac.new(
        secret.encode(),
        f"{body.razorpay_order_id}|{body.razorpay_payment_id}".encode(),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, body.razorpay_signature):
        await audit(customer["tenant_id"], customer["id"],
                    "razorpay.verify.failed", body.razorpay_order_id)
        raise HTTPException(400, "Signature mismatch — payment not verified")

    pay = await db.payments.find_one(
        {"razorpay_order_id": body.razorpay_order_id,
         "tenant_id": customer["tenant_id"]}, {"_id": 0},
    )
    if not pay:
        raise HTTPException(404, "Order not found")
    # Only the owning customer may finalise
    if pay.get("customer_id") != customer["id"]:
        raise HTTPException(403, "Not your order")

    # Idempotent: if the webhook already captured, just return success
    if pay.get("status") == "captured":
        return {"success": True, "already_captured": True}

    await db.payments.update_one(
        {"razorpay_order_id": body.razorpay_order_id, "tenant_id": customer["tenant_id"]},
        {"$set": {
            "razorpay_payment_id": body.razorpay_payment_id,
            "razorpay_signature": body.razorpay_signature,
            "status": "captured",
            "captured_at": now_iso(),
            "updated_at": now_iso(),
        }, "$push": {"events": {"event": "verify.success", "at": now_iso()}}},
    )
    # A single Razorpay order can settle multiple invoices (bundle "Pay
    # full amount" flow). We stored the bundle list under `invoice_ids`.
    invoice_ids = pay.get("invoice_ids") or [pay["invoice_id"]]
    for iid in invoice_ids:
        await _mark_invoice_paid(pay["tenant_id"], iid, pay)
    await audit(customer["tenant_id"], customer["id"],
                "razorpay.payment.captured", pay["invoice_id"],
                meta={"order_id": body.razorpay_order_id,
                      "payment_id": body.razorpay_payment_id,
                      "invoice_ids": invoice_ids})
    return {"success": True, "invoice_ids": invoice_ids, "amount": pay["amount"]}


# --------------------------- Bundle "Pay full amount" ---------------------------
class PayAllIn(BaseModel):
    pass  # no body — server sums all unpaid invoices for the customer


@router.post("/pay-all-order")
async def create_pay_all_order(customer: dict = Depends(get_current_customer)):
    """Create a single Razorpay order that settles ALL of the customer's
    unpaid invoices in one payment. On verify, every listed invoice is
    marked paid."""
    tid = customer["tenant_id"]
    invs = await db.invoices.find(
        {"tenant_id": tid, "customer_id": customer["id"], "payment_status": "unpaid"},
        {"_id": 0},
    ).to_list(500)
    if not invs:
        raise HTTPException(400, "No unpaid invoices")
    total = sum(payable(i) for i in invs)
    amount_paise = int(round(total * 100))
    if amount_paise <= 0:
        raise HTTPException(400, "No payable amount")

    receipt = f"BUNDLE-{customer['id'][:8]}-{int(datetime.now(timezone.utc).timestamp())}"[:40]
    notes = {
        "tenant_id": tid,
        "customer_id": customer["id"],
        "customer_name": (customer.get("name") or "")[:80],
        "bundle": "true",
        "invoice_count": str(len(invs)),
    }
    try:
        order = await rzp_call(_client().order.create, {
            "amount": amount_paise, "currency": "INR",
            "receipt": receipt, "payment_capture": 1, "notes": notes,
        })
    except razorpay.errors.BadRequestError as e:
        raise HTTPException(400, f"Razorpay rejected the order: {e}")
    except Exception as e:
        raise HTTPException(502, f"Razorpay unavailable: {e}")

    invoice_ids = [i["id"] for i in invs]
    # Store the bundle payment. `invoice_id` = first for backwards compat,
    # `invoice_ids` = full list.
    await db.payments.insert_one({
        "id": new_id(), "tenant_id": tid,
        "invoice_id": invoice_ids[0],
        "invoice_ids": invoice_ids,
        "invoice_no": "BUNDLE",
        "customer_id": customer["id"],
        "customer_name": customer.get("name"),
        "customer_phone": customer.get("phone"),
        "razorpay_order_id": order["id"],
        "razorpay_payment_id": None, "razorpay_signature": None,
        "amount": total, "amount_paise": amount_paise, "currency": "INR",
        "status": "created", "kind": "bundle",
        "mode": os.environ.get("RAZORPAY_MODE", "test"),
        "events": [{"event": "bundle.order.created", "at": now_iso(),
                     "count": len(invs)}],
        "created_at": now_iso(), "updated_at": now_iso(),
    })
    await audit(tid, customer["id"], "razorpay.bundle.create", "",
                meta={"order_id": order["id"], "invoice_count": len(invs),
                       "amount": total})
    return {
        "order_id": order["id"], "amount": amount_paise, "currency": "INR",
        "key_id": os.environ.get("RAZORPAY_KEY_ID", ""),
        "invoice_no": f"{len(invs)} invoices",
        "invoice_ids": invoice_ids,
        "prefill": {
            "name": customer.get("name", ""),
            "email": customer.get("email", ""),
            "contact": customer.get("phone", ""),
        },
        "notes": notes,
    }


# --------------------------- Manual UPI / off-line payment ---------------------------
class ManualPayIn(BaseModel):
    invoice_ids: List[str] = Field(default_factory=list,
                                    description="Invoices this UPI txn settles. Empty = all unpaid.")
    amount: float
    upi_txn_id: str = Field(..., min_length=6, max_length=40,
                             description="UPI reference / transaction ID printed on payment app")
    upi_app: Optional[str] = Field(None, description="gpay | phonepe | paytm | bhim | other")
    payer_upi_id: Optional[str] = None
    note: Optional[str] = None


@router.post("/manual-upi")
async def submit_manual_upi(body: ManualPayIn,
                             customer: dict = Depends(get_current_customer)):
    """Customer submits a UPI transaction ID for offline payment. We record
    it as `pending_verification` — an admin must approve before the invoice
    is marked paid. Prevents double-payments by locking those invoices."""
    tid = customer["tenant_id"]

    # Resolve invoice list — either the one(s) chosen or every unpaid invoice
    q: dict = {"tenant_id": tid, "customer_id": customer["id"],
                "payment_status": "unpaid"}
    if body.invoice_ids:
        q["id"] = {"$in": body.invoice_ids}
    invs = await db.invoices.find(q, {"_id": 0}).to_list(500)
    if not invs:
        raise HTTPException(400, "No matching unpaid invoices")
    total = sum(payable(i) for i in invs)
    if abs(total - body.amount) > 1.0:
        raise HTTPException(
            400,
            f"Amount ₹{body.amount:.2f} does not match invoice total ₹{total:.2f} "
            "(± ₹1 tolerance)."
        )

    # Idempotency — one active pending submission per txn ID
    dup = await db.manual_payments.find_one(
        {"tenant_id": tid, "upi_txn_id": body.upi_txn_id.strip(),
          "status": {"$ne": "rejected"}}, {"_id": 0},
    )
    if dup:
        raise HTTPException(
            409, "That transaction ID has already been submitted — an admin will review shortly.",
        )

    doc = {
        "id": new_id(), "tenant_id": tid,
        "customer_id": customer["id"],
        "customer_name": customer.get("name"),
        "customer_phone": customer.get("phone"),
        "invoice_ids": [i["id"] for i in invs],
        "invoice_nos": [i.get("invoice_no") for i in invs],
        "amount": total,
        "upi_txn_id": body.upi_txn_id.strip(),
        "upi_app": body.upi_app,
        "payer_upi_id": body.payer_upi_id,
        "note": body.note,
        "status": "pending_verification",
        "submitted_at": now_iso(),
        "created_at": now_iso(),
    }
    await db.manual_payments.insert_one(doc)
    # Mark invoices as awaiting verification (soft lock) so the customer
    # doesn't see the Pay button and try to double-pay.
    await db.invoices.update_many(
        {"id": {"$in": doc["invoice_ids"]}, "tenant_id": tid},
        {"$set": {"payment_status": "pending_verification",
                   "manual_payment_id": doc["id"],
                   "updated_at": now_iso()}},
    )
    await audit(tid, customer["id"], "manual_upi.submit", doc["id"],
                meta={"amount": total, "txn": doc["upi_txn_id"]})
    doc.pop("_id", None)
    return doc


@router.get("/manual-upi/mine")
async def my_manual_payments(customer: dict = Depends(get_current_customer)):
    """Customer sees status of their pending / verified UPI submissions."""
    return await db.manual_payments.find(
        {"tenant_id": customer["tenant_id"], "customer_id": customer["id"]},
        {"_id": 0},
    ).sort("submitted_at", -1).to_list(100)


@router.get("/upi-details")
async def get_upi_details(customer: dict = Depends(get_current_customer)):
    """Public — customer needs the VPA + name to construct a UPI deep link
    or paste into any UPI app.

    Iter 135 — reads the UPI ID + payee name from tenant `finance_settings`
    first, falling back to the process-wide env vars for backward
    compatibility. Saving `upi_id` in Finance Settings now actually
    reaches the customer's Pay screen.
    """
    tid = customer.get("tenant_id")
    fs = await db.finance_settings.find_one(
        {"tenant_id": tid},
        {"_id": 0, "upi_id": 1, "business_name_for_upi": 1},
    ) if tid else None
    return {
        "vpa": (fs or {}).get("upi_id")
            or os.environ.get("MERCHANT_UPI_ID", ""),
        "payee_name": (fs or {}).get("business_name_for_upi")
            or os.environ.get("MERCHANT_UPI_NAME", "Rescigo Health"),
    }


# --------------------------- Admin: verify / reject manual payment ---------------------------
@router_admin.get("/manual-payments")
async def list_manual_payments(status: Optional[str] = None,
                                user: dict = Depends(require_roles(
                                    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
                                    ROLE_OFFICE, ROLE_OFFICE_NEW))):
    q = {"tenant_id": user["tenant_id"]}
    if status:
        q["status"] = status
    return await db.manual_payments.find(q, {"_id": 0}).sort(
        "submitted_at", -1,
    ).to_list(500)


class ManualVerifyIn(BaseModel):
    admin_note: Optional[str] = None


@router_admin.post("/manual-payments/{mid}/approve")
async def approve_manual_payment(mid: str, body: ManualVerifyIn,
                                   user: dict = Depends(require_roles(
                                       ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    doc = await db.manual_payments.find_one(
        {"id": mid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not doc:
        raise HTTPException(404, "Not found")
    if doc["status"] == "verified":
        return {"success": True, "already_verified": True}
    await db.manual_payments.update_one(
        {"id": mid, "tenant_id": user["tenant_id"]},
        {"$set": {"status": "verified",
                   "verified_by": user["id"],
                   "verified_at": now_iso(),
                   "admin_note": body.admin_note}},
    )
    # Mark each linked invoice as paid via manual UPI
    for iid in doc["invoice_ids"]:
        inv = await db.invoices.find_one(
            {"id": iid, "tenant_id": user["tenant_id"]}, {"_id": 0},
        )
        if not inv:
            continue
        await db.invoices.update_one(
            {"id": iid, "tenant_id": user["tenant_id"]},
            {"$set": {"payment_status": "paid",
                       "payment_method": "manual_upi",
                       "paid_at": now_iso(),
                       "manual_payment_id": mid,
                       "upi_txn_id": doc["upi_txn_id"],
                       "updated_at": now_iso()}},
        )
        await db.transactions.insert_one({
            "id": new_id(),
            "tenant_id": user["tenant_id"],
            "type": "payment",
            "invoice_id": iid,
            "invoice_no": inv.get("invoice_no"),
            "customer_id": doc["customer_id"],
            "amount": payable(inv),
            "method": "manual_upi",
            "upi_txn_id": doc["upi_txn_id"],
            "status": "captured",
            "created_at": now_iso(),
        })
        if inv.get("service_request_id"):
            await db.service_requests.update_one(
                {"id": inv["service_request_id"], "tenant_id": user["tenant_id"]},
                {"$set": {"payment_status": "paid", "paid_at": now_iso()}},
            )
    await audit(user["tenant_id"], user["id"], "manual_upi.approve", mid,
                meta={"amount": doc.get("amount"),
                       "invoice_count": len(doc["invoice_ids"])})
    return {"success": True, "invoice_ids": doc["invoice_ids"]}


@router_admin.post("/manual-payments/{mid}/reject")
async def reject_manual_payment(mid: str, body: ManualVerifyIn,
                                  user: dict = Depends(require_roles(
                                      ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    doc = await db.manual_payments.find_one(
        {"id": mid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not doc:
        raise HTTPException(404, "Not found")
    if doc["status"] == "verified":
        raise HTTPException(400, "Already verified — cannot reject")
    await db.manual_payments.update_one(
        {"id": mid, "tenant_id": user["tenant_id"]},
        {"$set": {"status": "rejected",
                   "verified_by": user["id"],
                   "verified_at": now_iso(),
                   "admin_note": body.admin_note}},
    )
    # Unlock the invoices so the customer can retry
    await db.invoices.update_many(
        {"id": {"$in": doc["invoice_ids"]}, "tenant_id": user["tenant_id"],
          "payment_status": "pending_verification"},
        {"$set": {"payment_status": "unpaid",
                   "manual_payment_id": None,
                   "updated_at": now_iso()}},
    )
    await audit(user["tenant_id"], user["id"], "manual_upi.reject", mid,
                meta={"note": body.admin_note})
    return {"success": True}


# --------------------------- Public e-bill payment (no auth) ---------------------------
class PublicOrderIn(BaseModel):
    invoice_no: str


@router.post("/public-order")
async def create_public_order(body: PublicOrderIn):
    """Public no-auth endpoint — creates a Razorpay order from the e-bill share
    link. Locked to the invoice in the URL (the share link IS the auth token)."""
    inv = await db.invoices.find_one({"invoice_no": body.invoice_no}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv.get("payment_status") == "paid":
        raise HTTPException(400, "Invoice is already paid")
    if inv.get("payment_status") == "draft":
        raise HTTPException(400, "Invoice is awaiting admin approval")
    amount_paise = int(round(payable(inv) * 100))
    if amount_paise <= 0:
        raise HTTPException(400, "Invoice has no payable amount")
    tid = inv["tenant_id"]
    cust = inv.get("customer") or {}
    receipt = f"INV-{inv['invoice_no']}"[:40]
    notes = {
        "tenant_id": tid,
        "invoice_id": inv["id"],
        "invoice_no": inv["invoice_no"],
        "customer_id": inv.get("customer_id") or "",
        "customer_name": (cust.get("name") or "")[:80],
        "source": "ebill_public",
    }
    try:
        order = await rzp_call(_client().order.create, {
            "amount": amount_paise,
            "currency": "INR",
            "receipt": receipt,
            "payment_capture": 1,
            "notes": notes,
        })
    except razorpay.errors.BadRequestError as e:
        raise HTTPException(400, f"Razorpay rejected the order: {e}")
    except Exception as e:
        raise HTTPException(502, f"Razorpay unavailable: {e}")

    await db.payments.insert_one({
        "id": new_id(),
        "tenant_id": tid,
        "invoice_id": inv["id"],
        "invoice_no": inv["invoice_no"],
        "customer_id": inv.get("customer_id"),
        "customer_name": cust.get("name"),
        "customer_phone": cust.get("phone"),
        "razorpay_order_id": order["id"],
        "razorpay_payment_id": None,
        "razorpay_signature": None,
        "amount": payable(inv),
        "amount_paise": amount_paise,
        "currency": "INR",
        "status": "created",
        "mode": os.environ.get("RAZORPAY_MODE", "test"),
        "source": "ebill_public",
        "events": [{"event": "order.created", "at": now_iso(), "via": "ebill"}],
        "created_at": now_iso(),
        "updated_at": now_iso(),
    })
    await audit(tid, "public", "razorpay.public_order.create", inv["id"],
                meta={"order_id": order["id"], "amount_paise": amount_paise,
                       "via": "ebill"})
    return {
        "order_id": order["id"],
        "amount": amount_paise,
        "currency": "INR",
        "key_id": os.environ.get("RAZORPAY_KEY_ID", ""),
        "invoice_no": inv["invoice_no"],
        "prefill": {
            "name": cust.get("name") or "",
            "email": cust.get("email") or "",
            "contact": cust.get("phone") or "",
        },
        "notes": notes,
    }


@router.post("/public-verify")
async def public_verify(body: VerifyIn):
    """No-auth verify for the public e-bill flow. HMAC-SHA256 signature is the
    sole source of trust — the order_id is locked at creation time to a specific
    invoice in db.payments, so a forged invoice_no can't be used here."""
    secret = os.environ.get("RAZORPAY_KEY_SECRET", "")
    if not secret:
        raise HTTPException(503, "Razorpay not configured")
    expected = hmac.new(
        secret.encode(),
        f"{body.razorpay_order_id}|{body.razorpay_payment_id}".encode(),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, body.razorpay_signature):
        raise HTTPException(400, "Signature mismatch — payment not verified")

    pay = await db.payments.find_one(
        {"razorpay_order_id": body.razorpay_order_id}, {"_id": 0},
    )
    if not pay:
        raise HTTPException(404, "Order not found")
    if pay.get("status") == "captured":
        return {"success": True, "already_captured": True,
                "invoice_no": pay.get("invoice_no")}

    await db.payments.update_one(
        {"razorpay_order_id": body.razorpay_order_id},
        {"$set": {
            "razorpay_payment_id": body.razorpay_payment_id,
            "razorpay_signature": body.razorpay_signature,
            "status": "captured",
            "captured_at": now_iso(),
            "updated_at": now_iso(),
        }, "$push": {"events": {"event": "verify.success", "at": now_iso(),
                                "via": "ebill_public"}}},
    )
    pay = {**pay, "razorpay_payment_id": body.razorpay_payment_id, "razorpay_signature": body.razorpay_signature}
    for iid in pay.get("invoice_ids") or [pay["invoice_id"]]:
        await _mark_invoice_paid(pay["tenant_id"], iid, pay)
    await audit(pay["tenant_id"], "public", "razorpay.public.captured",
                pay["invoice_id"],
                meta={"order_id": body.razorpay_order_id,
                       "payment_id": body.razorpay_payment_id, "via": "ebill"})
    return {"success": True, "invoice_no": pay.get("invoice_no"),
            "amount": pay["amount"]}


# --------------------------- Webhook ---------------------------
async def _handle_sr_payment_webhook(order_id: str, payment_id: str,
                                       event: str, pe: dict) -> int:
    """Iter 202 · Flip pay-and-book SR(s) when Razorpay confirms
    capture via webhook. Handles both single-SR and multi-date group
    bookings — the SR-side helper walks siblings when a
    `booking_group_id` is present. Returns the number of SRs flipped.
    """
    if event not in ("payment.captured", "order.paid"):
        return 0
    srs = await db.service_requests.find(
        {"razorpay_order_id": order_id, "paid_upfront": {"$ne": True}},
        {"_id": 0},
    ).to_list(50)
    if not srs:
        return 0
    # Late-import to avoid a routing cycle
    from me_service_requests_routes import _mark_sr_paid_upfront
    flipped = 0
    for sr in srs:
        # Amount safety-net: only auto-flip when the paid amount
        # matches what the SR was priced for.
        expected = sr.get("razorpay_order_amount_paise")
        if expected and int(pe.get("amount") or 0) != int(expected):
            continue
        ok = await _mark_sr_paid_upfront(
            sr, payment_id,
            source="pay_and_book_razorpay_webhook",
        )
        if ok:
            flipped += 1
    return flipped


async def _handle_wallet_recharge_webhook(order_id: str, payment_id: str,
                                            event: str, pe: dict) -> bool:
    """Iter 220d · Finalise a pending customer wallet recharge from the
    signed Razorpay webhook so wallets can never be captured-but-not-credited.

    Looks up `customer_wallet_txns` by `razorpay_order_id`. If a pending
    row exists and the event is a capture, credit the wallet atomically
    (`_credit`) and delete the placeholder — same outcome as the
    client-side `/me/wallet/recharge/verify` path. Idempotent: a second
    webhook call finds no pending row and returns False without
    double-crediting.
    """
    if event not in ("payment.captured", "order.paid"):
        return False
    pending = await db.customer_wallet_txns.find_one(
        {"razorpay_order_id": order_id, "status": "pending"}, {"_id": 0},
    )
    if not pending:
        return False
    # Amount safety-net — refuse to credit if captured paise don't match
    # the expected recharge amount. If paid amount is missing (rare on
    # order.paid payloads) trust the pending row.
    captured_paise = int(pe.get("amount") or 0)
    if captured_paise and captured_paise != int(pending["amount"]) * 100:
        return False
    from customer_wallet_routes import _credit  # noqa: WPS433
    scope = {"tenant_id": pending["tenant_id"], "customer_id": pending["customer_id"]}
    try:
        await _credit(scope, int(pending["amount"]), "recharge_gateway", {
            "razorpay_order_id": order_id,
            "razorpay_payment_id": payment_id,
            "source": "razorpay_webhook",
        })
    except HTTPException:
        # Wallet closed — leave the pending row for staff to reconcile.
        return False
    await db.customer_wallet_txns.delete_one(
        {"tenant_id": pending["tenant_id"], "id": pending["id"]},
    )
    await db.audit_logs.insert_one({
        "id": new_id(), "tenant_id": pending["tenant_id"],
        "action": "wallet.recharge.webhook_credited",
        "actor": "razorpay_webhook",
        "customer_id": pending["customer_id"],
        "meta": {
            "razorpay_order_id": order_id,
            "razorpay_payment_id": payment_id,
            "amount": int(pending["amount"]),
        },
        "timestamp": now_iso(),
    })
    return True



@router.post("/webhook")
async def razorpay_webhook(request: Request):
    """Razorpay POSTs here on payment.captured / payment.failed / order.paid.
    Verifies HMAC-SHA256 against RAZORPAY_WEBHOOK_SECRET and idempotently
    flips the payment + invoice state. Returns 200 quickly per Razorpay's contract."""
    secret = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")
    if not secret:
        # Webhook not configured — accept to avoid Razorpay disabling the URL,
        # but do nothing. Configure RAZORPAY_WEBHOOK_SECRET via System Settings.
        return {"received": True, "configured": False}
    body_bytes = await request.body()
    sig = request.headers.get("X-Razorpay-Signature", "")
    expected = hmac.new(secret.encode(), body_bytes, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        # Don't reveal mismatch reason to attackers; quietly 200.
        await db.audit.insert_one({
            "id": new_id(), "tenant_id": "*", "action": "razorpay.webhook.bad_sig",
            "actor": "razorpay", "timestamp": now_iso(),
        })
        raise HTTPException(400, "bad signature")

    payload = json.loads(body_bytes)
    event = payload.get("event", "")
    from membership_routes import handle_webhook as _membership_webhook
    if await _membership_webhook(event, payload):
        return {"received": True, "membership": True}
    if event in ("payment_link.expired", "payment_link.cancelled"):
        ple = (payload.get("payload", {}).get("payment_link", {}) or {}).get("entity", {}) or {}
        if ple.get("id"):
            await db.bag_requests.update_many({"rzp_payment_link_id": ple["id"], "status": "awaiting_payment"},
                                              {"$set": {"status": "payment_failed",
                                                        "rzp_payment_link_status": event.split(".")[-1]}})
        return {"received": True}
    if event == "payment_link.paid":
        ple = (payload.get("payload", {}).get("payment_link", {}) or {}).get("entity", {}) or {}
        if (ple.get("notes") or {}).get("kind") == "customer_dues":
            from customer_due_link_routes import settle_due_link
            pe = (payload.get("payload", {}).get("payment", {}) or {}).get("entity", {}) or {}
            ok = await settle_due_link(ple.get("id"), pe.get("id"), pe.get("order_id") or ple.get("order_id"),
                                       round(int(ple.get("amount_paid") or pe.get("amount") or 0) / 100, 2),
                                       "payment_link.paid", method=pe.get("method"), vpa=pe.get("vpa"))
            return {"received": True, "dues_settled": ok}
        from invoice_paylink_routes import handle_payment_link_paid
        return {"received": True, "invoice_paid": await handle_payment_link_paid(payload)}
    pe = (payload.get("payload", {}).get("payment", {}) or {}).get("entity", {}) or {}
    order_id = pe.get("order_id")
    payment_id = pe.get("id")
    # Iter 202 fix · order.paid payloads carry ONLY payload.order.entity
    # (no payment.entity). Fall back to the order entity + resolve the
    # captured payment id via SDK so the SR still reconciles.
    if not order_id:
        oe = (payload.get("payload", {}).get("order", {}) or {}).get("entity", {}) or {}
        order_id = oe.get("id")
        if order_id:
            # Trust the signed order-entity amount — Razorpay signed the
            # whole payload, so we don't need `fetch_order_payments` to
            # know the paid total. Payment id can still be resolved via
            # SDK when available.
            if oe.get("amount") is not None:
                pe = dict(pe or {})
                pe.setdefault("amount", oe.get("amount"))
            if not payment_id:
                try:
                    from payment_providers import get_provider
                    provider = get_provider("razorpay")
                    if provider:
                        payments = await provider.fetch_order_payments(order_id)
                        captured = next((p for p in payments if p.get("status") == "captured"), None)
                        if captured:
                            payment_id = captured.get("id")
                            pe["amount"] = pe.get("amount") or captured.get("amount")
                            pe["status"] = captured.get("status")
                except Exception:  # noqa: BLE001
                    pass
            # Synthesise a payment_id if the SDK didn't help — the webhook
            # only fires for genuine order.paid events, so the DB flip is
            # still safe (idempotent via SR.paid_upfront guard).
            if not payment_id:
                payment_id = f"order_paid:{order_id}"
    if not order_id:
        return {"received": True, "skipped": True}

    # Iter 202 · Route the webhook to the correct handler. An order can
    # belong to an invoice (`db.payments` row) OR a pay-and-book SR
    # (`db.service_requests.razorpay_order_id`). Handle both paths so a
    # webhook arriving while the customer is still on Razorpay's page
    # can reconcile either flow.
    sr_hits = await _handle_sr_payment_webhook(order_id, payment_id, event, pe)
    from health_booking_payments import handle_booking_webhook
    if await handle_booking_webhook(order_id, payment_id, event, pe):
        sr_hits += 1

    # Iter 220d · Wallet recharge reconciliation.
    # `customer_wallet_txns` stores a `pending` placeholder when the
    # customer creates a recharge order. Previously we relied entirely
    # on the client posting `/me/wallet/recharge/verify` after Razorpay's
    # success callback — but users who close the app mid-checkout, use
    # UPI intents, or lose network never fire that. This block finalises
    # the wallet credit directly from the signed Razorpay webhook so the
    # money can't be captured without ever landing in the wallet.
    wallet_hit = await _handle_wallet_recharge_webhook(
        order_id, payment_id, event, pe,
    )

    pay = await db.payments.find_one({"razorpay_order_id": order_id}, {"_id": 0})
    notes = pe.get("notes") or {}
    if not pay and event in ("payment.captured", "order.paid") and notes.get("kind") == "customer_dues" \
            and pe.get("status", "captured") == "captured":
        dl = await db.due_pay_links.find_one({"tenant_id": notes.get("tenant_id"), "customer_id": notes.get("customer_id"),
                                              "status": "created", "amount": round(int(pe.get("amount") or 0) / 100, 2)},
                                             {"_id": 0, "link_id": 1}, sort=[("created_at", -1)])
        if dl:
            from customer_due_link_routes import settle_due_link
            ok = await settle_due_link(dl["link_id"], payment_id, order_id, round(int(pe.get("amount") or 0) / 100, 2),
                                       f"webhook.{event}", method=pe.get("method"), vpa=pe.get("vpa"))
            return {"received": True, "dues_settled": ok}
    if not pay and not sr_hits and not wallet_hit and event in ("payment.captured", "order.paid") \
            and notes.get("invoice_id") and pe.get("status", "captured") == "captured":
        # Hosted payment-link / QR payments carry the invoice in notes but have no db.payments row.
        inv = await db.invoices.find_one({"id": notes["invoice_id"], "tenant_id": notes.get("tenant_id")}, {"_id": 0})
        if inv:
            from razorpay_reconcile import record_invoice_payment
            ok = await record_invoice_payment(inv, payment_id, order_id, round(int(pe.get("amount") or 0) / 100, 2),
                                              f"webhook.{event}", method=pe.get("method"), vpa=pe.get("vpa"))
            return {"received": True, "invoice_paid": ok, "event": event}
    if not pay:
        if sr_hits or wallet_hit:
            return {"received": True, "sr_hits": sr_hits,
                    "wallet_credited": wallet_hit, "event": event}
        # Orphan — no invoice payment row AND no SR / wallet match. Save
        # for forensics.
        await db.payments.insert_one({
            "id": new_id(), "tenant_id": (pe.get("notes") or {}).get("tenant_id", "*"),
            "razorpay_order_id": order_id,
            "razorpay_payment_id": payment_id,
            "status": "orphan",
            "events": [{"event": event, "at": now_iso(), "raw": pe}],
            "created_at": now_iso(),
        })
        return {"received": True, "orphan": True}

    new_status = pay["status"]
    if event in ("payment.captured", "order.paid"):
        new_status = "captured"
    elif event == "payment.failed":
        new_status = "failed"

    await db.payments.update_one(
        {"razorpay_order_id": order_id},
        {"$set": {
            "razorpay_payment_id": payment_id,
            "status": new_status,
            "method": pe.get("method"),
            "vpa": pe.get("vpa"),
            "card_last4": (pe.get("card") or {}).get("last4"),
            "wallet": pe.get("wallet"),
            "bank": pe.get("bank"),
            "updated_at": now_iso(),
        }, "$push": {"events": {"event": event, "at": now_iso()}}},
    )
    if new_status == "captured":
        # Re-read the payment row so _mark_invoice_paid sees the just-stamped payment_id
        pay = await db.payments.find_one({"razorpay_order_id": order_id}, {"_id": 0}) or pay
        # Iter 202 · Only orchestrate invoice flip when this payment row
        # is actually linked to an invoice. Pay-and-book SR rows are
        # already handled by `_handle_sr_payment_webhook` above.
        if pay.get("invoice_id"):
            for iid in pay.get("invoice_ids") or [pay["invoice_id"]]:
                await _mark_invoice_paid(pay["tenant_id"], iid, pay)

    return {"received": True, "event": event, "status": new_status}


# --------------------------- Helpers ---------------------------
async def _mark_invoice_paid(tenant_id: str, invoice_id: str, pay: dict):
    """Idempotent: only flips if not already paid. Inserts a transactions row + payouts mirror."""
    inv = await db.invoices.find_one({"id": invoice_id, "tenant_id": tenant_id}, {"_id": 0})
    if not inv or inv.get("payment_status") == "paid":
        return
    bundle = len(pay.get("invoice_ids") or []) > 1
    inv_amount = round(payable(inv), 2) if bundle else float(pay.get("amount") or 0)
    flipped = await db.invoices.update_one(
        {"id": invoice_id, "tenant_id": tenant_id, "payment_status": {"$ne": "paid"}},
        {"$set": {
            "payment_status": "paid",
            "balance_due": 0.0,
            "payment_method": "razorpay",
            "paid_at": now_iso(),
            "razorpay_order_id": pay.get("razorpay_order_id"),
            "razorpay_payment_id": pay.get("razorpay_payment_id"),
            "updated_at": now_iso(),
        }},
    )
    if not flipped.modified_count:
        return
    # Mirror into transactions ledger (existing finance module reads this)
    await db.transactions.insert_one({
        "id": new_id(),
        "tenant_id": tenant_id,
        "type": "payment",
        "invoice_id": invoice_id,
        "invoice_no": inv.get("invoice_no"),
        "customer_id": pay.get("customer_id"),
        "amount": inv_amount,
        "bundle_order": bundle or None,
        "method": "razorpay",
        "razorpay_order_id": pay.get("razorpay_order_id"),
        "razorpay_payment_id": pay.get("razorpay_payment_id"),
        "status": "captured",
        "created_at": now_iso(),
    })
    # If this invoice was tied to a service request, mark the SR as paid too
    if inv.get("service_request_id"):
        await db.service_requests.update_one(
            {"id": inv["service_request_id"], "tenant_id": tenant_id},
            {"$set": {"payment_status": "paid", "paid_at": now_iso()}},
        )


# --------------------------- Admin listing ---------------------------
@router_admin.get("/payments")
async def list_payments(
    status: Optional[str] = None,
    limit: int = 500,
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW)),
):
    q = {"tenant_id": user["tenant_id"]}
    if status:
        q["status"] = status
    rows = await db.payments.find(q, {"_id": 0}).sort("created_at", -1).to_list(limit)
    return rows


@router_admin.post("/payments/reconcile-links")
async def reconcile_links_now(
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW)),
):
    """Ask Razorpay for every recent unpaid invoice's payment-link status and record any missed payments."""
    from razorpay_reconcile import reconcile_invoice_links
    stats = await reconcile_invoice_links(user["tenant_id"])
    await audit(user["tenant_id"], user["id"], "finance.razorpay.reconcile_links", "", meta=stats)
    return stats


@router.post("/cron/razorpay-reconcile")
async def cron_razorpay_reconcile(request: Request):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    secret = os.environ.get("WEBHOOK_CRON_SECRET") or ""
    hdr = request.headers.get("Authorization", "")
    if not secret or not hdr.startswith("Bearer ") or not hmac.compare_digest(hdr[7:], secret):
        raise HTTPException(401, "Unauthorized")
    run_key = request.headers.get("X-Webhook-Id") or now_iso()
    if await db.cron_runs.find_one({"key": f"rzp-reconcile:{run_key}"}):
        return {"accepted": True, "duplicate": True}
    await db.cron_runs.insert_one({"key": f"rzp-reconcile:{run_key}", "at": now_iso()})
    from razorpay_reconcile import reconcile_invoice_links
    t = asyncio.create_task(reconcile_invoice_links())
    _RECON_BG.add(t)
    t.add_done_callback(_RECON_BG.discard)
    return {"accepted": True}


_RECON_BG: set = set()


@router_admin.get("/payments/{pid}")
async def get_payment(pid: str, user: dict = Depends(get_current_user)):
    p = await db.payments.find_one({"id": pid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Payment not found")
    return p



# =====================================================================
# QuickPay (public, no-auth) — Iter 219
# ---------------------------------------------------------------------
# Anyone with the URL can look up their outstanding invoices by phone or
# customer code and pay them via Razorpay. There is no login and no
# wallet option. Reuses the existing bundle-payment pipeline so the
# webhook + verify already know how to flip every invoice to `paid`.
# =====================================================================
import re as _re

_PHONE10 = _re.compile(r"^[6-9]\d{9}$")


def _normalise_phone10(s: str) -> Optional[str]:
    if not s: return None
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) >= 10 and _PHONE10.match(digits[-10:]):
        return digits[-10:]
    return None


def _mask_name(n):
    parts = (n or "").split()
    return " ".join(p[0] + "*" * max(1, len(p) - 2) + (p[-1] if len(p) > 2 else "") for p in parts) or None


def _mask_phone(p):
    d = "".join(ch for ch in (p or "") if ch.isdigit())
    return ("•" * 6 + d[-4:]) if len(d) >= 4 else None


@router.get("/public/quickpay/lookup")
async def quickpay_lookup(q: str, request: Request):
    """Search customers globally by phone number OR customer_code and
    return every match with their outstanding balance. Cross-tenant on
    purpose — QuickPay is a walk-up flow, we don't know which tenant
    the caller belongs to."""
    q = (q or "").strip()
    if len(q) < 4:
        raise HTTPException(400, "Enter at least 4 characters")

    # per-IP throttle: 20 lookups / 10 min (anti-enumeration)
    ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "")).split(",")[0].strip()
    bucket = f"quickpay:{ip}:{datetime.now(timezone.utc).strftime('%Y%m%d%H')}{datetime.now(timezone.utc).minute // 10}"
    hit = await db.rate_limits.find_one_and_update({"_id": bucket}, {"$inc": {"n": 1}, "$setOnInsert": {"at": datetime.now(timezone.utc)}},
                                                   upsert=True, return_document=True)
    if hit["n"] > 20:
        raise HTTPException(429, "Too many lookups — please try again in a few minutes")

    # exact matches only: full 10-digit phone or full customer code
    phone10 = _normalise_phone10(q)
    conds: list = [{"customer_code": q.upper()}]
    if phone10 and len(phone10) == 10:
        conds.append({"phone_normalized": phone10})
        conds.append({"phone": {"$regex": "^(\\+?91)?" + phone10 + "$"}})

    matches = await db.customers.find(
        {"$or": conds, "status": {"$ne": "archived"}, "deleted_at": None},
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1, "tenant_id": 1},
    ).limit(3).to_list(3)

    out = []
    for c in matches:
        invs = await db.invoices.find(
            {"tenant_id": c["tenant_id"], "customer_id": c["id"],
              "payment_status": "unpaid"},
            {"_id": 0, "id": 1, "invoice_no": 1, "total": 1,
              "invoice_date": 1, "due_date": 1},
        ).sort("invoice_date", 1).to_list(200)
        due = round(sum(float(i.get("total") or 0) for i in invs), 2)
        # Fetch tenant display name (from settings, best-effort).
        tenant = await db.tenants.find_one(
            {"id": c["tenant_id"]}, {"_id": 0, "name": 1},
        ) if hasattr(db, "tenants") else None
        out.append({
            "customer_id":   c["id"],
            "name":          _mask_name(c.get("name")),
            "phone":         _mask_phone(c.get("phone")),
            "customer_code": c.get("customer_code"),
            "tenant_id":     c["tenant_id"],
            "tenant_name":   (tenant or {}).get("name"),
            "unpaid_count":  len(invs),
            "due":           due,
            "invoices":      invs[:20],  # cap for payload size
        })
    # Sort matches by due desc so the most useful row is first.
    out.sort(key=lambda x: -x["due"])
    return {"query": q, "matches": out}


class QuickpayOrderIn(BaseModel):
    customer_id: str = Field(..., min_length=6, max_length=64)
    provider:    Optional[str] = Field("razorpay", description="Payment gateway to route through")


@router.post("/public/quickpay/order")
async def quickpay_order(body: QuickpayOrderIn):
    """Create a Razorpay order that settles ALL unpaid invoices for the
    given customer_id. On webhook / verify, every invoice flips to
    `paid`. Right now only `razorpay` is supported; the `provider`
    param is there so the frontend can offer a chooser once we plug in
    PhonePe / Cashfree without another API change."""
    provider = (body.provider or "razorpay").strip().lower()
    if provider != "razorpay":
        raise HTTPException(400, f"Provider '{provider}' not enabled yet")

    cust = await db.customers.find_one({"id": body.customer_id}, {"_id": 0})
    if not cust:
        raise HTTPException(404, "Customer not found")
    tid = cust["tenant_id"]

    invs = await db.invoices.find(
        {"tenant_id": tid, "customer_id": body.customer_id,
          "payment_status": "unpaid"},
        {"_id": 0},
    ).to_list(500)
    if not invs:
        raise HTTPException(400, "No unpaid invoices")
    total = round(sum(payable(i) for i in invs), 2)
    amount_paise = int(round(total * 100))
    if amount_paise <= 0:
        raise HTTPException(400, "No payable amount")

    receipt = f"QP-{body.customer_id[:8]}-{int(datetime.now(timezone.utc).timestamp())}"[:40]
    notes = {
        "tenant_id":     tid,
        "customer_id":   body.customer_id,
        "customer_name": (cust.get("name") or "")[:80],
        "source":        "quickpay",
        "invoice_count": str(len(invs)),
    }
    try:
        order = await rzp_call(_client().order.create, {
            "amount": amount_paise, "currency": "INR",
            "receipt": receipt, "payment_capture": 1, "notes": notes,
        })
    except razorpay.errors.BadRequestError as e:
        raise HTTPException(400, f"Razorpay rejected the order: {e}")
    except Exception as e:
        raise HTTPException(502, f"Razorpay unavailable: {e}")

    invoice_ids = [i["id"] for i in invs]
    await db.payments.insert_one({
        "id": new_id(), "tenant_id": tid,
        "invoice_id":  invoice_ids[0],
        "invoice_ids": invoice_ids,
        "invoice_no":  "QUICKPAY",
        "customer_id": body.customer_id,
        "customer_name":  cust.get("name"),
        "customer_phone": cust.get("phone"),
        "razorpay_order_id":   order["id"],
        "razorpay_payment_id": None,
        "razorpay_signature":  None,
        "amount": total, "amount_paise": amount_paise, "currency": "INR",
        "status": "created", "kind": "quickpay",
        "provider": provider,
        "mode": os.environ.get("RAZORPAY_MODE", "test"),
        "events": [{"event": "quickpay.order.created", "at": now_iso(),
                     "count": len(invs)}],
        "created_at": now_iso(), "updated_at": now_iso(),
    })
    await audit(tid, body.customer_id, "razorpay.quickpay.create", "",
                 meta={"order_id": order["id"], "invoice_count": len(invs),
                        "amount": total})
    return {
        "order_id":     order["id"],
        "amount":       amount_paise,
        "currency":     "INR",
        "key_id":       os.environ.get("RAZORPAY_KEY_ID", ""),
        "invoice_no":   f"{len(invs)} invoices",
        "invoice_ids":  invoice_ids,
        "prefill": {
            "name":    cust.get("name", ""),
            "email":   cust.get("email", ""),
            "contact": cust.get("phone", ""),
        },
        "notes": notes,
    }


@router.get("/public/quickpay/gateways")
async def quickpay_gateways():
    """Report which payment gateways are configured. The frontend uses
    this to render the provider chooser (or skip it if only one is on)."""
    razor = bool(os.environ.get("RAZORPAY_KEY_ID"))
    return {
        "providers": [
            {"key": "razorpay",  "name": "Razorpay",  "enabled": razor,
              "logo": "https://razorpay.com/favicon.png"},
            {"key": "phonepe",   "name": "PhonePe",   "enabled": False,
              "note": "Coming soon"},
            {"key": "cashfree",  "name": "Cashfree",  "enabled": False,
              "note": "Coming soon"},
        ],
    }
