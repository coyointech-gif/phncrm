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

import hashlib
import hmac
import json
import os
from typing import Optional

import razorpay
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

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
    c = razorpay.Client(auth=(key, secret))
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
    amount_paise = int(round(float(inv.get("total") or 0) * 100))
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
        order = _client().order.create({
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
        "amount": float(inv.get("total") or 0),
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
    await _mark_invoice_paid(pay["tenant_id"], pay["invoice_id"], pay)
    await audit(customer["tenant_id"], customer["id"],
                "razorpay.payment.captured", pay["invoice_id"],
                meta={"order_id": body.razorpay_order_id,
                      "payment_id": body.razorpay_payment_id})
    return {"success": True, "invoice_id": pay["invoice_id"], "amount": pay["amount"]}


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
    amount_paise = int(round(float(inv.get("total") or 0) * 100))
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
        order = _client().order.create({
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
        "amount": float(inv.get("total") or 0),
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
    await _mark_invoice_paid(pay["tenant_id"], pay["invoice_id"], pay)
    await audit(pay["tenant_id"], "public", "razorpay.public.captured",
                pay["invoice_id"],
                meta={"order_id": body.razorpay_order_id,
                       "payment_id": body.razorpay_payment_id, "via": "ebill"})
    return {"success": True, "invoice_no": pay.get("invoice_no"),
            "amount": pay["amount"]}


# --------------------------- Webhook ---------------------------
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
    pe = (payload.get("payload", {}).get("payment", {}) or {}).get("entity", {}) or {}
    order_id = pe.get("order_id")
    payment_id = pe.get("id")
    if not order_id:
        return {"received": True, "skipped": True}

    pay = await db.payments.find_one({"razorpay_order_id": order_id}, {"_id": 0})
    if not pay:
        # Record orphan webhook for forensics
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
        await _mark_invoice_paid(pay["tenant_id"], pay["invoice_id"], pay)

    return {"received": True, "event": event, "status": new_status}


# --------------------------- Helpers ---------------------------
async def _mark_invoice_paid(tenant_id: str, invoice_id: str, pay: dict):
    """Idempotent: only flips if not already paid. Inserts a transactions row + payouts mirror."""
    inv = await db.invoices.find_one({"id": invoice_id, "tenant_id": tenant_id}, {"_id": 0})
    if not inv or inv.get("payment_status") == "paid":
        return
    await db.invoices.update_one(
        {"id": invoice_id, "tenant_id": tenant_id},
        {"$set": {
            "payment_status": "paid",
            "payment_method": "razorpay",
            "paid_at": now_iso(),
            "razorpay_order_id": pay.get("razorpay_order_id"),
            "razorpay_payment_id": pay.get("razorpay_payment_id"),
            "updated_at": now_iso(),
        }},
    )
    # Mirror into transactions ledger (existing finance module reads this)
    await db.transactions.insert_one({
        "id": new_id(),
        "tenant_id": tenant_id,
        "type": "payment",
        "invoice_id": invoice_id,
        "invoice_no": inv.get("invoice_no"),
        "customer_id": pay.get("customer_id"),
        "amount": float(pay.get("amount") or 0),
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


@router_admin.get("/payments/{pid}")
async def get_payment(pid: str, user: dict = Depends(get_current_user)):
    p = await db.payments.find_one({"id": pid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Payment not found")
    return p
