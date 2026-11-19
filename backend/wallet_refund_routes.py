"""Iter 259 · Customer wallet refunds (account stays active).

Admin/Finance raise a refund request with payout details; Superadmin approves
before the wallet balance is debited. Every step is audit-logged.
"""
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import audit, db, new_id, now_iso, require_roles
from customer_wallet_routes import _debit

router = APIRouter(tags=["wallet-refunds"])

INITIATORS = require_roles("superadmin", "admin", "manager", "finance", "accountant")
APPROVER = require_roles("superadmin")
REFUND_MODES = {"pg": "Payment gateway", "cash": "Cash", "upi": "UPI"}


class RefundIn(BaseModel):
    amount: int = Field(gt=0)
    refund_mode: Literal["pg", "cash", "upi"]
    transaction_id: str = Field(default="", max_length=120)
    payment_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    reason: str = Field(min_length=3, max_length=500)


class DecisionIn(BaseModel):
    note: str = Field(default="", max_length=500)


def _who(user: dict) -> str:
    return user.get("name") or user.get("email") or user["id"]


async def _pending_total(tid: str, cid: str) -> int:
    rows = await db.wallet_refund_requests.find(
        {"tenant_id": tid, "customer_id": cid, "status": "pending_approval"},
        {"_id": 0, "amount": 1}).to_list(200)
    return sum(int(r["amount"]) for r in rows)


@router.get("/crm/customers/{cid}/wallet/refunds")
async def list_refunds(cid: str, user: dict = Depends(INITIATORS)):
    return await db.wallet_refund_requests.find(
        {"tenant_id": user["tenant_id"], "customer_id": cid}, {"_id": 0},
    ).sort("created_at", -1).to_list(200)


@router.post("/crm/customers/{cid}/wallet/refunds")
async def create_refund(cid: str, body: RefundIn, user: dict = Depends(INITIATORS)):
    tid = user["tenant_id"]
    cust = await db.customers.find_one(
        {"id": cid, "tenant_id": tid},
        {"_id": 0, "name": 1, "customer_code": 1, "wallet_balance": 1, "wallet_closed": 1})
    if not cust:
        raise HTTPException(404, "Customer not found")
    if cust.get("wallet_closed"):
        raise HTTPException(400, "Wallet is closed for this customer")
    try:
        if date.fromisoformat(body.payment_date) > date.today():
            raise HTTPException(422, "Payment date cannot be in the future")
    except ValueError:
        raise HTTPException(422, "Invalid payment date")
    if body.refund_mode in ("pg", "upi") and not body.transaction_id.strip():
        raise HTTPException(422, "Transaction ID is required for gateway / UPI refunds")
    available = round(float(cust.get("wallet_balance") or 0), 2) - await _pending_total(tid, cid)
    if body.amount > available:
        raise HTTPException(400, f"Refund exceeds available wallet balance (₹{max(available, 0)})")
    doc = {
        "id": new_id(), "tenant_id": tid, "customer_id": cid,
        "customer_name": cust.get("name"), "customer_code": cust.get("customer_code"),
        **body.model_dump(), "transaction_id": body.transaction_id.strip(),
        "refund_mode_label": REFUND_MODES[body.refund_mode],
        "status": "pending_approval",
        "requested_by": user["id"], "requested_by_name": _who(user), "created_at": now_iso(),
    }
    await db.wallet_refund_requests.insert_one(doc)
    doc.pop("_id", None)
    await audit(tid, user["id"], "wallet_refund.requested", cid,
                {"refund_id": doc["id"], "amount": body.amount, "mode": body.refund_mode,
                 "transaction_id": doc["transaction_id"], "payment_date": body.payment_date,
                 "reason": body.reason})
    return doc


async def _load_pending(rid: str, tid: str) -> dict:
    req = await db.wallet_refund_requests.find_one({"id": rid, "tenant_id": tid}, {"_id": 0})
    if not req:
        raise HTTPException(404, "Refund request not found")
    if req["status"] != "pending_approval":
        raise HTTPException(400, f"Refund already {req['status']}")
    return req


@router.post("/crm/wallet/refunds/{rid}/approve")
async def approve_refund(rid: str, body: DecisionIn, user: dict = Depends(APPROVER)):
    tid = user["tenant_id"]
    req = await _load_pending(rid, tid)
    claimed = await db.wallet_refund_requests.update_one(
        {"id": rid, "tenant_id": tid, "status": "pending_approval"},
        {"$set": {"status": "processing"}})
    if claimed.modified_count == 0:
        raise HTTPException(409, "Refund is being processed")
    try:
        txn = await _debit({"tenant_id": tid, "customer_id": req["customer_id"]}, int(req["amount"]),
                           "refund", {
                               "notes": f"Wallet refund · {req['refund_mode_label']} · {req['reason']}",
                               "refund_request_id": rid, "refund_mode": req["refund_mode"],
                               "transaction_id": req["transaction_id"],
                               "payment_date": req["payment_date"],
                               "customer_name": req.get("customer_name"),
                               "requested_by_name": req.get("requested_by_name"),
                               "verified_by": user["id"], "verified_by_name": _who(user),
                               "verified_at": now_iso(),
                           })
    except HTTPException:
        await db.wallet_refund_requests.update_one(
            {"id": rid}, {"$set": {"status": "pending_approval"}})
        raise
    upd = {"status": "approved", "approved_by": user["id"], "approved_by_name": _who(user),
           "approved_at": now_iso(), "decision_note": body.note, "wallet_txn_id": txn["id"],
           "balance_after": txn["balance_after"]}
    await db.wallet_refund_requests.update_one({"id": rid}, {"$set": upd})
    await audit(tid, user["id"], "wallet_refund.approved", req["customer_id"],
                {"refund_id": rid, "amount": req["amount"], "wallet_txn_id": txn["id"],
                 "note": body.note})
    return {**req, **upd}


@router.post("/crm/wallet/refunds/{rid}/reject")
async def reject_refund(rid: str, body: DecisionIn, user: dict = Depends(APPROVER)):
    tid = user["tenant_id"]
    req = await _load_pending(rid, tid)
    if len(body.note.strip()) < 3:
        raise HTTPException(422, "Rejection reason is required")
    upd = {"status": "rejected", "approved_by": user["id"], "approved_by_name": _who(user),
           "approved_at": now_iso(), "decision_note": body.note.strip()}
    r = await db.wallet_refund_requests.update_one({"id": rid, "status": "pending_approval"}, {"$set": upd})
    if r.modified_count == 0:
        raise HTTPException(409, "Refund is already being processed")
    await audit(tid, user["id"], "wallet_refund.rejected", req["customer_id"],
                {"refund_id": rid, "amount": req["amount"], "note": body.note.strip()})
    return {**req, **upd}


@router.get("/crm/wallet/refunds")
async def all_refunds(status: Optional[str] = None, user: dict = Depends(INITIATORS)):
    q = {"tenant_id": user["tenant_id"]}
    if status:
        q["status"] = status
    return await db.wallet_refund_requests.find(q, {"_id": 0}).sort("created_at", -1).to_list(500)
