"""Iter 253 · Customer payments for health bookings (doctor / lab / ambulance).

Wallet: instant debit → booking paid. Razorpay: order → checkout →
signature + capture cross-check (webhook as backup) → booking paid.
Cancelling a paid booking refunds the amount to the wallet.
"""
from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from core import db, new_id, now_iso, get_current_customer

router = APIRouter(prefix="/me/health/bookings", tags=["health-booking-payments"])
CLOSED = {"cancelled", "no_show"}


async def _booking(bid: str, cust: dict) -> dict:
    b = await db.health_bookings.find_one(
        {"id": bid, "customer_id": cust["id"], "tenant_id": cust["tenant_id"]}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Booking not found")
    return b


def _payable(b: dict) -> float:
    if b.get("status") in CLOSED:
        raise HTTPException(400, f"Cannot pay for a {b['status']} booking")
    amount = round(float(b.get("amount") or 0), 2)
    if amount <= 0:
        raise HTTPException(400, "Nothing to pay for this booking")
    return amount


async def mark_booking_paid(b: dict, source: str, payment_id: str, amount: float, method: Optional[str] = None) -> bool:
    now = now_iso()
    r = await db.health_bookings.update_one(
        {"id": b["id"], "payment_status": {"$nin": ["paid", "refunded"]}},
        {"$set": {"payment_status": "paid", "updated_at": now,
                  "payment": {"id": new_id(), "amount": amount, "source": source, "method": method or ("wallet" if source == "wallet" else None),
                              "payment_id": payment_id, "paid_at": now,
                              "prepaid": b.get("status") != "completed",
                              "recorded_by": "auto", "recorded_by_name": "auto · customer payment",
                              "recorded_at": now}},
         "$push": {"timeline": {"at": now, "status": b.get("status"), "by": "system",
                                "note": f"Paid ₹{amount} via {source}"}}},
    )
    if r.modified_count == 1:
        await db.customer_alerts.update_many({"ref_id": b["id"], "event": "lab_booked", "read_at": None}, {"$set": {"read_at": now, "popup_shown_at": now}})
        from prepaid_sync import record_health_payment
        await record_health_payment(b["id"])
    return r.modified_count == 1


@router.post("/{bid}/pay/wallet")
async def pay_with_wallet(bid: str, cust: dict = Depends(get_current_customer)):
    from customer_wallet_routes import _debit
    b = await _booking(bid, cust)
    if b.get("payment_status") == "paid":
        return {"already_paid": True}
    amount = _payable(b)
    txn = await _debit({"tenant_id": cust["tenant_id"], "customer_id": cust["id"]},
                       int(round(amount)), "health_booking_pay",
                       {"booking_id": bid, "booking_no": b.get("no"),
                        "notes": f"Paid health booking {b.get('no')}"})
    if not await mark_booking_paid(b, "wallet", txn["id"], amount):
        from customer_wallet_routes import _credit
        await _credit({"tenant_id": cust["tenant_id"], "customer_id": cust["id"]},
                      int(round(amount)), "health_booking_refund",
                      {"booking_id": bid, "notes": "Auto-reversal: booking already paid"})
        return {"already_paid": True}
    return {"success": True, "payment_status": "paid", "payment_id": txn["id"],
            "balance_after": txn.get("balance_after")}


@router.post("/{bid}/pay/razorpay-order")
async def razorpay_order(bid: str, cust: dict = Depends(get_current_customer)):
    from payment_providers import get_provider
    b = await _booking(bid, cust)
    if b.get("payment_status") == "paid":
        return {"already_paid": True}
    paise = int(round(_payable(b) * 100))
    provider = get_provider("razorpay")
    if not provider:
        raise HTTPException(503, "Razorpay is not configured")
    prefill = {"name": cust.get("name"), "email": cust.get("email"), "contact": cust.get("phone")}
    if b.get("razorpay_order_id") and b.get("razorpay_order_amount_paise") == paise:
        return {"order_id": b["razorpay_order_id"], "amount": paise, "currency": "INR",
                "key_id": provider.key_id, "demo": provider.demo, "prefill": prefill, "reused": True}
    order = await provider.create_order(amount=paise, currency="INR", meta={
        "customer_id": cust["id"], "health_booking_id": bid,
        "order_no": b.get("no"), "purpose": "health_booking"})
    if not order or not order.get("order_id"):
        raise HTTPException(503, "Failed to create Razorpay order")
    await db.health_bookings.update_one({"id": bid}, {"$set": {
        "razorpay_order_id": order["order_id"], "razorpay_order_amount_paise": paise,
        "razorpay_order_created_at": now_iso()}})
    return {"order_id": order["order_id"], "amount": paise, "currency": "INR",
            "key_id": order.get("key_id"), "demo": order.get("demo", False), "prefill": prefill}


class VerifyIn(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


@router.post("/{bid}/pay/razorpay-verify")
async def razorpay_verify(bid: str, body: VerifyIn, cust: dict = Depends(get_current_customer)):
    from payment_providers import get_provider
    from me_service_requests_routes import _cross_check_payment
    b = await _booking(bid, cust)
    if b.get("payment_status") == "paid":
        return {"already_paid": True}
    if b.get("razorpay_order_id") != body.razorpay_order_id:
        raise HTTPException(400, "Razorpay order id mismatch")
    provider = get_provider("razorpay")
    if not provider or not provider.verify_payment_signature(body.model_dump()):
        raise HTTPException(400, "Payment signature verification failed")
    pay = await _cross_check_payment(provider, body.razorpay_payment_id, body.razorpay_order_id,
                                     b.get("razorpay_order_amount_paise"))
    await mark_booking_paid(b, "razorpay", body.razorpay_payment_id,
                            round(b["razorpay_order_amount_paise"] / 100, 2), (pay or {}).get("method"))
    return {"success": True, "payment_status": "paid"}


async def handle_booking_webhook(order_id: str, payment_id: str, event: str, pe: dict) -> bool:
    if event not in ("payment.captured", "order.paid"):
        return False
    b = await db.health_bookings.find_one(
        {"razorpay_order_id": order_id, "payment_status": {"$nin": ["paid", "refunded"]}}, {"_id": 0})
    if not b:
        return False
    expected = b.get("razorpay_order_amount_paise")
    if expected and pe.get("amount") and int(pe["amount"]) != int(expected):
        return False
    return await mark_booking_paid(b, "razorpay", payment_id, round(expected / 100, 2), pe.get("method"))


async def refund_if_paid(b: dict, reason: str) -> Optional[dict]:
    if b.get("payment_status") != "paid" or not b.get("customer_id"):
        return None
    from customer_wallet_routes import _credit
    amount = float((b.get("payment") or {}).get("amount") or b.get("amount") or 0)
    claimed = await db.health_bookings.update_one(
        {"id": b["id"], "payment_status": "paid"}, {"$set": {"payment_status": "refunded"}})
    if not claimed.modified_count:
        return None
    txn = await _credit({"tenant_id": b["tenant_id"], "customer_id": b["customer_id"]},
                        int(round(amount)), "health_booking_refund",
                        {"booking_id": b["id"], "booking_no": b.get("no"), "notes": reason})
    await db.health_bookings.update_one({"id": b["id"]}, {"$set": {
        "payment.refunded_at": now_iso(), "payment.refund_txn_id": txn["id"],
        "payment.refund_amount": amount}})
    return txn
