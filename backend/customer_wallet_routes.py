"""Customer Prepaid Wallet — unified with referral credits.

Rules:
  • Min recharge   : ₹500
  • Min book bal   : ₹1000 (enforced elsewhere on SR create)
  • Two-staff verification for manual staff-credit (collected_by ≠ verified_by)
  • Razorpay recharges are auto-verified on signature check
  • Referral credits flow directly into the same balance

Storage:
  • `customers.wallet_balance` (numeric, atomic $inc)
  • `customer_wallet_txns` — full ledger
"""
from datetime import datetime, timezone
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, get_current_customer, get_current_user
from payment_providers import get_provider

router = APIRouter(tags=["customer-wallet"])

MIN_RECHARGE = 500
MIN_BOOKING_BALANCE = 1000
VALID_KINDS = {
    "recharge_gateway", "recharge_staff", "referral",
    "debit_service", "refund", "refund_cancel", "adjustment",
}
VALID_TX_MODES = {"cash", "upi", "card", "netbanking", "cheque", "neft", "other"}


def _scope(cust: dict) -> dict:
    return {"tenant_id": cust["tenant_id"], "customer_id": cust["id"]}


async def _credit(cust_scope: dict, amount: int, kind: str, doc_extra: dict) -> dict:
    """Atomically credit + insert ledger row. Returns the txn doc."""
    r = await db.customers.find_one_and_update(
        {"id": cust_scope["customer_id"], "tenant_id": cust_scope["tenant_id"]},
        {"$inc": {"wallet_balance": amount}},
        return_document=True,
    )
    balance = (r or {}).get("wallet_balance", amount)
    doc = {
        "id": new_id(), **cust_scope,
        "kind": kind, "amount": amount, "balance_after": balance,
        "status": "completed", "created_at": now_iso(),
        **doc_extra,
    }
    await db.customer_wallet_txns.insert_one(doc)
    doc.pop("_id", None)
    return doc


async def _debit(cust_scope: dict, amount: int, kind: str, doc_extra: dict) -> dict:
    r = await db.customers.find_one(
        {"id": cust_scope["customer_id"], "tenant_id": cust_scope["tenant_id"]},
        {"wallet_balance": 1},
    )
    bal = int((r or {}).get("wallet_balance") or 0)
    if bal < amount:
        raise HTTPException(400, f"Insufficient wallet balance. Have ₹{bal}, need ₹{amount}")
    return await _credit(cust_scope, -amount, kind, doc_extra)


# ══════════════════════════════════════════════════════════════════
# Customer endpoints
# ══════════════════════════════════════════════════════════════════
@router.get("/me/wallet")
async def wallet_home(cust: dict = Depends(get_current_customer)):
    row = await db.customers.find_one(
        {"id": cust["id"]}, {"wallet_balance": 1, "reward_wallet": 1},
    )
    bal = int((row or {}).get("wallet_balance") or 0)
    # Grandfather legacy reward_wallet — one-time merge if positive.
    legacy = int(((row or {}).get("reward_wallet") or {}).get("available") or 0)
    if legacy > 0:
        await db.customers.update_one(
            {"id": cust["id"]},
            {"$inc": {"wallet_balance": legacy}, "$set": {"reward_wallet.available": 0}},
        )
        await db.customer_wallet_txns.insert_one({
            "id": new_id(), **_scope(cust),
            "kind": "adjustment", "amount": legacy, "balance_after": bal + legacy,
            "status": "completed", "notes": "Merged legacy referral balance",
            "created_at": now_iso(),
        })
        bal += legacy

    recent = await db.customer_wallet_txns.find(_scope(cust), {"_id": 0}) \
        .sort("created_at", -1).to_list(length=20)
    return {
        "balance": bal,
        "min_recharge": MIN_RECHARGE,
        "min_booking_balance": MIN_BOOKING_BALANCE,
        "eligible_for_booking": bal >= MIN_BOOKING_BALANCE,
        "recent_txns": recent,
    }


class RechargeCreateIn(BaseModel):
    amount: int = Field(ge=MIN_RECHARGE, le=100000)


@router.post("/me/wallet/recharge/create-order")
async def create_recharge_order(payload: RechargeCreateIn,
                                  cust: dict = Depends(get_current_customer)):
    p = get_provider("razorpay")
    if not p:
        raise HTTPException(503, "Razorpay is not configured")
    order = await p.create_order(
        amount=payload.amount * 100, currency="INR",
        meta={"customer_id": cust["id"], "purpose": "wallet_recharge"},
    )
    if not order or not order.get("order_id"):
        raise HTTPException(503, "Failed to create Razorpay order")
    # Persist a PENDING txn placeholder for tracking
    await db.customer_wallet_txns.insert_one({
        "id": new_id(), **_scope(cust),
        "kind": "recharge_gateway", "amount": payload.amount,
        "status": "pending", "razorpay_order_id": order.get("order_id"),
        "created_at": now_iso(),
    })
    return {
        "order_id": order.get("order_id"),
        "amount": payload.amount * 100,
        "currency": "INR",
        "key_id": order.get("key_id"),
        "demo": order.get("demo", False),
        "checkout_url": order.get("checkout_url"),
        "customer": {"name": cust.get("name"), "email": cust.get("email"),
                      "contact": cust.get("phone")},
    }


class RechargeVerifyIn(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


@router.post("/me/wallet/recharge/verify")
async def verify_recharge(payload: RechargeVerifyIn,
                            cust: dict = Depends(get_current_customer)):
    p = get_provider("razorpay")
    if not p or not p.verify_payment_signature(payload.dict()):
        raise HTTPException(400, "Payment signature verification failed")
    pending = await db.customer_wallet_txns.find_one(
        {**_scope(cust), "razorpay_order_id": payload.razorpay_order_id,
         "status": "pending"}, {"_id": 0},
    )
    if not pending:
        raise HTTPException(404, "Pending order not found")
    doc = await _credit(_scope(cust), int(pending["amount"]), "recharge_gateway", {
        "razorpay_order_id": payload.razorpay_order_id,
        "razorpay_payment_id": payload.razorpay_payment_id,
        "source": "razorpay",
    })
    await db.customer_wallet_txns.delete_one(
        {**_scope(cust), "id": pending["id"]},
    )
    return {"credited": doc["amount"], "balance": doc["balance_after"], "txn": doc}


@router.get("/me/wallet/txns")
async def list_customer_txns(limit: int = 50,
                              cust: dict = Depends(get_current_customer)):
    rows = await db.customer_wallet_txns.find(_scope(cust), {"_id": 0}) \
        .sort("created_at", -1).to_list(length=max(1, min(limit, 200)))
    return {"txns": rows}


# ══════════════════════════════════════════════════════════════════
# Staff / Admin endpoints (CRM wallet management)
# ══════════════════════════════════════════════════════════════════
class StaffCreditIn(BaseModel):
    customer_id: str
    amount: int = Field(ge=1, le=100000)
    collection_date: str
    transaction_mode: str
    transaction_id: Optional[str] = None
    notes: Optional[str] = None


@router.post("/crm/wallet/staff-credit")
async def staff_credit(payload: StaffCreditIn,
                        user: dict = Depends(get_current_user)):
    mode = (payload.transaction_mode or "").lower()
    if mode not in VALID_TX_MODES:
        raise HTTPException(400, f"transaction_mode must be one of {sorted(VALID_TX_MODES)}")
    cust = await db.customers.find_one(
        {"id": payload.customer_id, "tenant_id": user["tenant_id"]}, {"_id": 0, "id": 1, "tenant_id": 1, "name": 1},
    )
    if not cust:
        raise HTTPException(404, "Customer not found")
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "customer_id": payload.customer_id,
        "customer_name": cust.get("name"),
        "kind": "recharge_staff",
        "amount": payload.amount,
        "status": "pending_verification",
        "collection_date": payload.collection_date,
        "transaction_mode": mode,
        "transaction_id": (payload.transaction_id or "").strip() or None,
        "notes": (payload.notes or "").strip() or None,
        "collected_by": user["id"],
        "collected_by_name": user.get("name") or user.get("email"),
        "verified_by": None,
        "verified_by_name": None,
        "verified_at": None,
        "created_at": now_iso(),
    }
    await db.customer_wallet_txns.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.get("/crm/wallet/pending")
async def pending_verifications(user: dict = Depends(get_current_user)):
    rows = await db.customer_wallet_txns.find(
        {"tenant_id": user["tenant_id"], "status": "pending_verification"},
        {"_id": 0},
    ).sort("created_at", -1).to_list(length=200)
    return {"pending": rows}


@router.post("/crm/wallet/{tid}/verify")
async def verify_staff_credit(tid: str,
                                user: dict = Depends(get_current_user)):
    tx = await db.customer_wallet_txns.find_one(
        {"id": tid, "tenant_id": user["tenant_id"],
         "status": "pending_verification"}, {"_id": 0},
    )
    if not tx:
        raise HTTPException(404, "Pending txn not found")
    if tx["collected_by"] == user["id"]:
        raise HTTPException(400, "Verifier must be different from collector (two-staff rule)")
    scope = {"tenant_id": user["tenant_id"], "customer_id": tx["customer_id"]}
    doc = await _credit(scope, int(tx["amount"]), "recharge_staff", {
        "collection_date": tx["collection_date"],
        "transaction_mode": tx["transaction_mode"],
        "transaction_id": tx["transaction_id"],
        "collected_by": tx["collected_by"],
        "collected_by_name": tx["collected_by_name"],
        "verified_by": user["id"],
        "verified_by_name": user.get("name") or user.get("email"),
        "verified_at": now_iso(),
        "customer_name": tx.get("customer_name"),
        "source": "staff",
    })
    await db.customer_wallet_txns.delete_one({"id": tid, "tenant_id": user["tenant_id"]})
    return doc


@router.post("/crm/wallet/{tid}/reject")
async def reject_staff_credit(tid: str,
                                user: dict = Depends(get_current_user)):
    r = await db.customer_wallet_txns.update_one(
        {"id": tid, "tenant_id": user["tenant_id"],
         "status": "pending_verification"},
        {"$set": {"status": "rejected", "verified_by": user["id"],
                  "verified_by_name": user.get("name") or user.get("email"),
                  "verified_at": now_iso()}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Pending txn not found")
    return {"ok": True}


class CustomerAdjustIn(BaseModel):
    amount: int   # can be negative for debit
    notes: str


@router.get("/crm/customers/{cid}/wallet")
async def crm_customer_wallet(cid: str,
                                user: dict = Depends(get_current_user)):
    cust = await db.customers.find_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "wallet_balance": 1},
    )
    if not cust:
        raise HTTPException(404, "Customer not found")
    txns = await db.customer_wallet_txns.find(
        {"tenant_id": user["tenant_id"], "customer_id": cid}, {"_id": 0},
    ).sort("created_at", -1).to_list(length=100)
    return {"customer": cust, "balance": int(cust.get("wallet_balance") or 0), "txns": txns}


@router.post("/crm/customers/{cid}/wallet/refund-cancel")
async def refund_on_cancel(cid: str,
                             user: dict = Depends(get_current_user)):
    """Wipe balance to zero and mark refund pending (staff completes offline)."""
    cust = await db.customers.find_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"_id": 0, "wallet_balance": 1, "name": 1},
    )
    if not cust:
        raise HTTPException(404, "Customer not found")
    bal = int(cust.get("wallet_balance") or 0)
    if bal <= 0:
        return {"refunded": 0, "balance": 0}
    scope = {"tenant_id": user["tenant_id"], "customer_id": cid}
    return await _debit(scope, bal, "refund_cancel", {
        "notes": "Refund on account cancellation",
        "verified_by": user["id"],
        "verified_by_name": user.get("name") or user.get("email"),
        "verified_at": now_iso(),
        "customer_name": cust.get("name"),
    })
