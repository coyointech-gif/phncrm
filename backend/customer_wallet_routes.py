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
import re
import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from invoice_prepaid import payable
from core import db, new_id, now_iso, get_current_customer, get_current_user
from payment_providers import get_provider

logger = logging.getLogger("rescigo")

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
    flt = {"id": cust_scope["customer_id"], "tenant_id": cust_scope["tenant_id"],
           "$or": [{"wallet_closed": {"$ne": True}}, {"wallet_closed": {"$exists": False}}]}
    if amount < 0:
        flt["wallet_balance"] = {"$gte": -amount}
    r = await db.customers.find_one_and_update(
        flt, {"$inc": {"wallet_balance": amount}}, return_document=True,
    )
    if r is None:
        raise HTTPException(400, "Insufficient wallet balance" if amount < 0
                            else "Wallet is closed for this customer")
    balance = r.get("wallet_balance", amount)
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
    bal = round(float((r or {}).get("wallet_balance") or 0), 2)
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
    bal = round(float((row or {}).get("wallet_balance") or 0), 2)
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
# Pay invoices FROM wallet balance
# ══════════════════════════════════════════════════════════════════
class InvoiceWalletPayIn(BaseModel):
    invoice_ids: List[str] = Field(..., min_length=1)


@router.post("/me/invoices/pay-from-wallet")
async def pay_invoices_from_wallet(body: InvoiceWalletPayIn,
                                       cust: dict = Depends(get_current_customer)):
    """Debit the customer's wallet to settle one or more unpaid invoices.
    Fails atomically if balance is insufficient; the client is expected to
    prompt a recharge in that case."""
    invs = await db.invoices.find(
        {"tenant_id": cust["tenant_id"], "customer_id": cust["id"],
         "id": {"$in": body.invoice_ids}, "payment_status": "unpaid"},
        {"_id": 0},
    ).to_list(length=len(body.invoice_ids))
    if not invs:
        raise HTTPException(404, "No unpaid invoices found for this customer")
    if len(invs) != len(body.invoice_ids):
        raise HTTPException(400, "Some invoices are already paid or not yours")

    total = round(sum(payable(i) for i in invs), 2)
    if total <= 0:
        raise HTTPException(400, "Invoice total is zero — nothing to pay")

    row = await db.customers.find_one(
        {"id": cust["id"]}, {"wallet_balance": 1, "wallet_closed": 1},
    )
    if (row or {}).get("wallet_closed"):
        raise HTTPException(400, "Wallet is closed")
    bal = round(float((row or {}).get("wallet_balance") or 0), 2)
    if bal < total:
        raise HTTPException(
            402,
            f"Insufficient wallet balance. Available ₹{bal}, need ₹{total}. "
            f"Please recharge by ₹{total - bal} and try again.",
        )

    # Debit + ledger row
    invoice_nos = [i.get("invoice_no") for i in invs]
    txn = await _debit(_scope(cust), total, "debit_service", {
        "invoice_ids": body.invoice_ids,
        "invoice_nos": invoice_nos,
        "source": "wallet_invoice_pay",
        "notes": f"Paid {len(invs)} invoice(s) from wallet",
    })

    # Mark invoices paid
    for inv in invs:
        await db.invoices.update_one(
            {"id": inv["id"], "tenant_id": cust["tenant_id"]},
            {"$set": {
                "payment_status": "paid",
                "balance_due": 0.0,
                "payment_method": "wallet",
                "paid_at": now_iso(),
                "wallet_txn_id": txn["id"],
                "updated_at": now_iso(),
            }},
        )
        await db.transactions.insert_one({
            "id": new_id(),
            "tenant_id": cust["tenant_id"],
            "type": "payment",
            "invoice_id": inv["id"],
            "invoice_no": inv.get("invoice_no"),
            "customer_id": cust["id"],
            "amount": payable(inv),
            "method": "wallet",
            "wallet_txn_id": txn["id"],
            "status": "captured",
            "created_at": now_iso(),
        })
        if inv.get("service_request_id"):
            await db.service_requests.update_one(
                {"id": inv["service_request_id"], "tenant_id": cust["tenant_id"]},
                {"$set": {"payment_status": "paid", "paid_at": now_iso()}},
            )

    return {
        "success": True,
        "invoice_ids": body.invoice_ids,
        "amount": total,
        "balance": txn["balance_after"],
        "txn_id": txn["id"],
    }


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
    return {"customer": cust, "balance": round(float(cust.get("wallet_balance") or 0), 2), "txns": txns}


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
    bal = round(float(cust.get("wallet_balance") or 0), 2)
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


# ─── CRM · Wallet directory + reporting ────────────────────────────────────

@router.get("/crm/wallet/customers")
async def crm_wallet_customers(
    q: Optional[str] = None,
    district_id: Optional[str] = None,
    lsgd_id: Optional[str] = None,
    ward_id: Optional[str] = None,
    status: Optional[str] = None,           # active | pending | rejected | closed
    wallet_state: Optional[str] = None,     # below_min | positive | zero | closed
    sort_by: str = "balance_desc",          # balance_desc | balance_asc | name | updated_at
    user: dict = Depends(get_current_user),
):
    """List all customers with their wallet balance for the wallet console.

    Filters mirror the customer list plus a wallet_state filter so admins can
    surface below-min / zero / closed wallets. Returns lightweight rows.
    """
    tid = user["tenant_id"]
    query: dict = {"tenant_id": tid}

    # Status — mirror the /customers canonicalisation
    if status:
        wanted = {status}
        if status == "active":
            wanted.add("approved")
        elif status == "pending":
            wanted.add("pending_verification")
        elif status == "pending_verification":
            wanted.add("pending")
        elif status == "approved":
            wanted.add("active")
        query["status"] = {"$in": list(wanted)}

    if district_id:
        query["district_id"] = district_id
    if lsgd_id:
        query["lsgd_id"] = lsgd_id
    if ward_id:
        query["ward_id"] = ward_id

    if wallet_state == "closed":
        query["wallet_closed"] = True
    elif wallet_state == "below_min":
        query["$and"] = query.get("$and", []) + [
            {"$or": [
                {"wallet_balance": {"$lt": MIN_BOOKING_BALANCE}},
                {"wallet_balance": {"$exists": False}},
            ]},
            {"$or": [{"wallet_closed": {"$ne": True}}, {"wallet_closed": {"$exists": False}}]},
        ]
    elif wallet_state == "positive":
        query["wallet_balance"] = {"$gt": 0}
    elif wallet_state == "zero":
        query["$or"] = [
            {"wallet_balance": {"$in": [0, None]}},
            {"wallet_balance": {"$exists": False}},
        ]

    if q:
        query.setdefault("$and", []).append({"$or": [
            {"name": {"$regex": re.escape(q), "$options": "i"}},
            {"phone": {"$regex": re.escape(q), "$options": "i"}},
            {"customer_code": {"$regex": re.escape(q), "$options": "i"}},
        ]})

    projection = {
        "_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1,
        "customer_type": 1, "status": 1,
        "district_id": 1, "lsgd_id": 1, "ward_id": 1,
        "wallet_balance": 1, "wallet_closed": 1,
        "updated_at": 1, "created_at": 1,
    }

    if sort_by == "balance_asc":
        sort_spec = [("wallet_balance", 1), ("name", 1)]
    elif sort_by == "name":
        sort_spec = [("name", 1)]
    elif sort_by == "updated_at":
        sort_spec = [("updated_at", -1)]
    else:  # balance_desc (default)
        sort_spec = [("wallet_balance", -1), ("updated_at", -1)]

    rows = await db.customers.find(query, projection).sort(sort_spec).to_list(5000)

    # Enrich with location names (single batched fetch)
    loc_ids = set()
    for r in rows:
        for k in ("district_id", "lsgd_id", "ward_id"):
            if r.get(k):
                loc_ids.add(r[k])
    loc_names: dict = {}
    if loc_ids:
        async for l in db.locations.find(
            {"tenant_id": tid, "id": {"$in": list(loc_ids)}},
            {"_id": 0, "id": 1, "name": 1},
        ):
            loc_names[l["id"]] = l.get("name")

    for r in rows:
        r["wallet_balance"] = round(float(r.get("wallet_balance") or 0), 2)
        r["wallet_closed"] = bool(r.get("wallet_closed") or False)
        r["district_name"] = loc_names.get(r.get("district_id")) or ""
        r["lsgd_name"] = loc_names.get(r.get("lsgd_id")) or ""
        r["ward_name"] = loc_names.get(r.get("ward_id")) or ""
        r["below_min"] = (not r["wallet_closed"]) and (r["wallet_balance"] < MIN_BOOKING_BALANCE)

    totals = {
        "count": len(rows),
        "total_balance": sum(r["wallet_balance"] for r in rows),
        "below_min_count": sum(1 for r in rows if r["below_min"]),
        "closed_count": sum(1 for r in rows if r["wallet_closed"]),
    }

    return {"customers": rows, "totals": totals}


@router.get("/crm/wallet/monthly-report")
async def crm_wallet_monthly_report(
    year: int,
    month: int,
    district_id: Optional[str] = None,
    lsgd_id: Optional[str] = None,
    ward_id: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    """Monthly wallet usage report — credits vs debits per kind + per-customer rows.

    Designed for print/export. Returns:
      • window_start / window_end
      • totals per kind
      • rows: [{ customer, credits, debits, net, ending_balance }]
    """
    if month < 1 or month > 12 or year < 2000 or year > 2999:
        raise HTTPException(422, "Invalid year/month")
    tid = user["tenant_id"]

    start = f"{year:04d}-{month:02d}-01T00:00:00"
    # Compute month end (naive) — 1st of next month
    if month == 12:
        end = f"{year + 1:04d}-01-01T00:00:00"
    else:
        end = f"{year:04d}-{month + 1:02d}-01T00:00:00"

    tx_match: dict = {
        "tenant_id": tid,
        "created_at": {"$gte": start, "$lt": end},
        "status": {"$ne": "pending_verification"},  # only realized entries
    }

    # Restrict by geography via customer filter if provided
    cust_ids: Optional[List[str]] = None
    if district_id or lsgd_id or ward_id:
        cq: dict = {"tenant_id": tid}
        if district_id:
            cq["district_id"] = district_id
        if lsgd_id:
            cq["lsgd_id"] = lsgd_id
        if ward_id:
            cq["ward_id"] = ward_id
        cust_ids = [c["id"] async for c in db.customers.find(cq, {"_id": 0, "id": 1})]
        tx_match["customer_id"] = {"$in": cust_ids}

    # Kind-level totals
    kind_totals: dict = {}
    async for g in db.customer_wallet_txns.aggregate([
        {"$match": tx_match},
        {"$group": {"_id": "$kind",
                     "credit": {"$sum": {"$cond": [{"$gt": ["$amount", 0]}, "$amount", 0]}},
                     "debit":  {"$sum": {"$cond": [{"$lt": ["$amount", 0]}, {"$abs": "$amount"}, 0]}},
                     "count": {"$sum": 1}}},
    ]):
        kind_totals[g["_id"]] = {
            "credit": int(g.get("credit") or 0),
            "debit": int(g.get("debit") or 0),
            "count": int(g.get("count") or 0),
        }

    total_credits = sum(k["credit"] for k in kind_totals.values())
    total_debits = sum(k["debit"] for k in kind_totals.values())

    # Per-customer rollup
    per_cust: list = []
    async for g in db.customer_wallet_txns.aggregate([
        {"$match": tx_match},
        {"$group": {"_id": "$customer_id",
                     "credits": {"$sum": {"$cond": [{"$gt": ["$amount", 0]}, "$amount", 0]}},
                     "debits":  {"$sum": {"$cond": [{"$lt": ["$amount", 0]}, {"$abs": "$amount"}, 0]}},
                     "txn_count": {"$sum": 1}}},
        {"$sort": {"credits": -1}},
        {"$limit": 500},
    ]):
        per_cust.append({
            "customer_id": g["_id"],
            "credits": int(g.get("credits") or 0),
            "debits": int(g.get("debits") or 0),
            "net": int((g.get("credits") or 0) - (g.get("debits") or 0)),
            "txn_count": int(g.get("txn_count") or 0),
        })

    # Enrich with customer name & current balance
    ids = [r["customer_id"] for r in per_cust]
    name_map: dict = {}
    if ids:
        async for c in db.customers.find(
            {"tenant_id": tid, "id": {"$in": ids}},
            {"_id": 0, "id": 1, "name": 1, "phone": 1, "wallet_balance": 1,
             "customer_code": 1},
        ):
            name_map[c["id"]] = c
    for r in per_cust:
        c = name_map.get(r["customer_id"]) or {}
        r["customer_name"] = c.get("name") or r["customer_id"]
        r["customer_code"] = c.get("customer_code") or ""
        r["phone"] = c.get("phone") or ""
        r["ending_balance"] = round(float(c.get("wallet_balance") or 0), 2)

    return {
        "year": year,
        "month": month,
        "window_start": start,
        "window_end": end,
        "totals": {
            "credits": total_credits,
            "debits": total_debits,
            "net": total_credits - total_debits,
            "by_kind": kind_totals,
        },
        "rows": per_cust,
        "filters": {
            "district_id": district_id,
            "lsgd_id": lsgd_id,
            "ward_id": ward_id,
        },
    }


@router.post("/crm/customers/{cid}/wallet/close")
async def close_customer_wallet(cid: str,
                                  user: dict = Depends(get_current_user)):
    """Close a customer's wallet — blocks all future credits/debits.
    Balance must be zero before closing (refund-cancel first if needed).
    """
    cust = await db.customers.find_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"_id": 0, "wallet_balance": 1, "wallet_closed": 1},
    )
    if not cust:
        raise HTTPException(404, "Customer not found")
    if cust.get("wallet_closed"):
        raise HTTPException(400, "Wallet already closed")
    if round(float(cust.get("wallet_balance") or 0), 2) != 0:
        raise HTTPException(400, "Refund the balance to zero before closing")
    await db.customers.update_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"$set": {"wallet_closed": True,
                   "wallet_closed_at": now_iso(),
                   "wallet_closed_by": user["id"]}},
    )
    return {"closed": True}


@router.post("/crm/customers/{cid}/wallet/reopen")
async def reopen_customer_wallet(cid: str,
                                   user: dict = Depends(get_current_user)):
    r = await db.customers.update_one(
        {"id": cid, "tenant_id": user["tenant_id"], "wallet_closed": True},
        {"$set": {"wallet_closed": False},
         "$unset": {"wallet_closed_at": "", "wallet_closed_by": ""}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "No closed wallet found for this customer")
    return {"reopened": True}



# ══════════════════════════════════════════════════════════════════
# Iter 220d — Admin: Wallet Transactions module + Recharge Reconciler
# ══════════════════════════════════════════════════════════════════

@router.get("/admin/wallet/txns")
async def admin_wallet_txns(
    q: Optional[str] = None,          # free-text (customer name / phone / order id)
    kind: Optional[str] = None,       # e.g. "recharge_gateway"
    status: Optional[str] = None,     # e.g. "pending" / "completed"
    date_from: Optional[str] = None,  # ISO date (inclusive)
    date_to: Optional[str] = None,    # ISO date (inclusive)
    sort: str = "-created_at",        # `created_at` / `-created_at`
    limit: int = 200,
    user: dict = Depends(get_current_user),
):
    """List every wallet transaction across customers — the source of
    truth behind the new "Wallet Transactions" module. Includes joined
    customer name / phone so the UI doesn't have to lookup each row."""
    match: dict = {"tenant_id": user["tenant_id"]}
    if kind:
        match["kind"] = kind
    if status:
        match["status"] = status
    if date_from:
        match.setdefault("created_at", {})["$gte"] = date_from
    if date_to:
        match.setdefault("created_at", {})["$lte"] = date_to + "T23:59:59"

    direction = -1 if sort.startswith("-") else 1
    key = sort.lstrip("-") or "created_at"

    rows = await db.customer_wallet_txns.find(match, {"_id": 0}) \
        .sort(key, direction).to_list(length=max(1, min(limit, 2000)))

    cust_ids = list({r.get("customer_id") for r in rows if r.get("customer_id")})
    lookup = {}
    if cust_ids:
        async for c in db.customers.find(
            {"tenant_id": user["tenant_id"], "id": {"$in": cust_ids}},
            {"_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1},
        ):
            lookup[c["id"]] = c
    ql = (q or "").strip().lower()
    for r in rows:
        c = lookup.get(r.get("customer_id")) or {}
        r["customer_name"] = c.get("name")
        r["customer_phone"] = c.get("phone")
        r["customer_code"] = c.get("customer_code")
    if ql:
        rows = [r for r in rows if
                ql in (r.get("customer_name") or "").lower()
                or ql in (r.get("customer_phone") or "").lower()
                or ql in (r.get("razorpay_order_id") or "").lower()
                or ql in (r.get("razorpay_payment_id") or "").lower()
                or ql in (r.get("kind") or "").lower()]
    return {"txns": rows, "count": len(rows)}


async def _reconcile_pending_recharges(tenant_id: Optional[str] = None,
                                        actor: str = "cron") -> dict:
    """Re-check pending Razorpay wallet recharges and:
      • credit wallets whose orders are now captured;
      • expire rows older than 24 h that are still not captured.

    Scope is optionally limited to one tenant (used by the sync
    endpoint); a `None` tenant sweeps every tenant (used by the cron).
    Safe to run repeatedly — the underlying `_credit` is atomic and the
    pending placeholder is deleted after a successful credit."""
    p = get_provider("razorpay")
    if not p:
        return {"checked": 0, "credited": 0, "expired": 0,
                "still_pending": 0, "errors": [{"error": "razorpay not configured"}]}

    query: dict = {"kind": "recharge_gateway", "status": "pending"}
    if tenant_id:
        query["tenant_id"] = tenant_id
    pending = await db.customer_wallet_txns.find(query, {"_id": 0}).to_list(length=2000)

    credited = 0
    still_pending = 0
    expired = 0
    errors: List[dict] = []

    now = datetime.now(timezone.utc)
    for row in pending:
        oid = row.get("razorpay_order_id")
        if not oid:
            continue
        try:
            payments = await p.fetch_order_payments(oid) or []
        except Exception as e:  # noqa: BLE001
            errors.append({"order_id": oid, "error": str(e)})
            continue
        captured = next(
            (pay for pay in payments if pay.get("status") == "captured"),
            None,
        )
        if captured:
            scope = {"tenant_id": row["tenant_id"], "customer_id": row["customer_id"]}
            try:
                await _credit(scope, int(row["amount"]), "recharge_gateway", {
                    "razorpay_order_id": oid,
                    "razorpay_payment_id": captured.get("id"),
                    "source": "razorpay_reconciler",
                    "reconciled_by": actor,
                    "reconciled_at": now_iso(),
                })
                await db.customer_wallet_txns.delete_one(
                    {"tenant_id": row["tenant_id"], "id": row["id"]},
                )
                await db.audit_logs.insert_one({
                    "id": new_id(), "tenant_id": row["tenant_id"],
                    "action": "wallet.recharge.reconciled",
                    "actor_id": actor, "customer_id": row["customer_id"],
                    "meta": {"razorpay_order_id": oid,
                             "razorpay_payment_id": captured.get("id"),
                             "amount": int(row["amount"])},
                    "timestamp": now_iso(),
                })
                credited += 1
            except HTTPException as he:
                errors.append({"order_id": oid, "error": he.detail})
            continue

        # Not captured yet — expire after 24 h so the queue can't grow forever.
        try:
            created = datetime.fromisoformat(row["created_at"].replace("Z", "+00:00"))
        except Exception:
            created = now
        if (now - created).total_seconds() > 24 * 3600:
            await db.customer_wallet_txns.update_one(
                {"tenant_id": row["tenant_id"], "id": row["id"]},
                {"$set": {"status": "expired", "expired_at": now_iso()}},
            )
            expired += 1
        else:
            still_pending += 1

    return {"checked": len(pending), "credited": credited,
            "expired": expired, "still_pending": still_pending,
            "errors": errors}


@router.post("/admin/wallet/reconcile")
async def reconcile_pending_recharges(user: dict = Depends(get_current_user)):
    """Admin trigger — reconciles pending recharges scoped to the caller's
    tenant. Also runs on a 15-minute background cron (`_reconcile_loop`)
    so most captures self-heal without operator intervention."""
    return await _reconcile_pending_recharges(
        tenant_id=user["tenant_id"], actor=user["id"],
    )


# ══════════════════════════════════════════════════════════════════
# Iter 220e — Background cron: reconcile every 15 minutes
# ══════════════════════════════════════════════════════════════════
_reconcile_task = None
RECONCILE_INTERVAL_SECONDS = 15 * 60   # 15 minutes


async def _reconcile_loop():
    """Sweep every tenant every 15 min so a captured-but-unverified
    Razorpay recharge lands in the wallet without an operator having to
    click the admin button. First run waits 60 s so the API is warm."""
    await asyncio.sleep(60)
    while True:
        try:
            result = await _reconcile_pending_recharges(actor="cron")
            if result.get("credited") or result.get("expired") or result.get("errors"):
                logger.info(
                    "[wallet-reconcile] checked=%s credited=%s expired=%s "
                    "still_pending=%s errors=%s",
                    result.get("checked"), result.get("credited"),
                    result.get("expired"), result.get("still_pending"),
                    len(result.get("errors") or []),
                )
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[wallet-reconcile] loop error: {e}")
        await asyncio.sleep(RECONCILE_INTERVAL_SECONDS)


def start_reconcile_loop():
    global _reconcile_task
    if _reconcile_task is None or _reconcile_task.done():
        _reconcile_task = asyncio.create_task(_reconcile_loop())


def stop_reconcile_loop():
    global _reconcile_task
    if _reconcile_task and not _reconcile_task.done():
        _reconcile_task.cancel()
