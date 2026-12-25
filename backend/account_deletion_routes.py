"""Customer account deletion requests (Google Play requirement): in-app, public web form, and admin review."""
from __future__ import annotations

import re
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, get_current_customer, get_current_user

router = APIRouter(tags=["account-deletion"])


class ReqBody(BaseModel):
    reason: Optional[str] = Field(None, max_length=500)


class PublicBody(BaseModel):
    phone: str
    name: Optional[str] = Field(None, max_length=80)
    reason: Optional[str] = Field(None, max_length=500)


async def _open(cid: str) -> Optional[dict]:
    return await db.account_deletion_requests.find_one({"customer_id": cid, "status": "pending"}, {"_id": 0})


@router.get("/me/account/deletion")
async def my_request(cust: dict = Depends(get_current_customer)):
    return {"request": await _open(cust["id"])}


@router.post("/me/account/deletion")
async def request_deletion(body: ReqBody, cust: dict = Depends(get_current_customer)):
    if await _open(cust["id"]):
        raise HTTPException(400, "A deletion request is already pending")
    doc = {"id": new_id(), "tenant_id": cust["tenant_id"], "customer_id": cust["id"], "customer_name": cust.get("name"),
           "phone": cust.get("phone"), "reason": body.reason, "source": "app", "status": "pending", "created_at": now_iso()}
    await db.account_deletion_requests.insert_one(doc)
    doc.pop("_id", None)
    return {"request": doc}


@router.delete("/me/account/deletion")
async def withdraw(cust: dict = Depends(get_current_customer)):
    await db.account_deletion_requests.update_one({"customer_id": cust["id"], "status": "pending"},
                                                  {"$set": {"status": "withdrawn", "closed_at": now_iso()}})
    return {"ok": True}


@router.post("/public/account-deletion")
async def public_request(body: PublicBody, request: Request):
    phone = re.sub(r"\D", "", body.phone)[-10:]
    if len(phone) != 10:
        raise HTTPException(422, "Enter your 10-digit mobile number")
    ip = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() or (request.client.host if request.client else "")
    if await db.account_deletion_requests.count_documents({"ip": ip, "source": "web", "created_at": {"$gte": now_iso()[:10]}}) >= 5:
        raise HTTPException(429, "Too many requests today. Please contact support.")
    cust = await db.customers.find_one({"phone": {"$regex": f"{phone}$"}, "deleted_at": None}, {"_id": 0, "id": 1, "tenant_id": 1, "name": 1})
    if cust and not await _open(cust["id"]):
        await db.account_deletion_requests.insert_one({
            "id": new_id(), "tenant_id": cust["tenant_id"], "customer_id": cust["id"], "customer_name": cust.get("name"),
            "phone": phone, "given_name": body.name, "reason": body.reason, "source": "web", "ip": ip,
            "status": "pending", "created_at": now_iso()})
    return {"ok": True, "message": "Request received. If an account exists for this number, our team will verify it by phone and delete it within 7 days."}


def _admin(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") not in ("superadmin", "admin"):
        raise HTTPException(403, "Only admins can review deletion requests")
    return user


@router.get("/crm/account-deletions")
async def list_requests(user: dict = Depends(_admin)):
    rows = await db.account_deletion_requests.find({"tenant_id": user["tenant_id"]}, {"_id": 0, "ip": 0}).sort("created_at", -1).limit(100).to_list(100)
    return {"items": rows}


class Decision(BaseModel):
    action: Literal["approve", "reject"]
    note: Optional[str] = Field(None, max_length=300)


@router.post("/crm/account-deletions/{rid}")
async def decide(rid: str, body: Decision, user: dict = Depends(_admin)):
    r = await db.account_deletion_requests.find_one({"id": rid, "tenant_id": user["tenant_id"], "status": "pending"}, {"_id": 0})
    if not r:
        raise HTTPException(404, "Pending request not found")
    now = now_iso()
    if body.action == "approve":
        await db.customers.update_one({"id": r["customer_id"]}, {"$set": {
            "deleted_at": now, "status": "inactive", "deleted_by": user.get("id"), "deletion_reason": "customer_request", "updated_at": now}})
        await db.fcm_tokens.delete_many({"customer_id": r["customer_id"]})
        await db.webpush_subscriptions.delete_many({"customer_id": r["customer_id"]})
    await db.account_deletion_requests.update_one({"id": rid}, {"$set": {
        "status": "approved" if body.action == "approve" else "rejected", "note": body.note,
        "decided_by": user.get("id"), "decided_by_name": user.get("name") or user.get("email"), "closed_at": now}})
    return {"ok": True}
