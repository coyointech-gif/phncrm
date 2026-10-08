"""Iter 249 · /partner · Partner-with-us contact enquiries.

Public POST writes to the `partner_enquiries` collection, admin GET
lists them in /superadmin so the ops team can follow up. No email
sending wired up — enquiries sit on the admin dashboard which already
has a daily digest in place.
"""
from __future__ import annotations

from typing import Optional, Literal
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, EmailStr

from core import (
    db, new_id, now_iso, audit, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
)

public_router = APIRouter(prefix="/public/partner-enquiry",
                            tags=["partner-enquiry-public"])
admin_router  = APIRouter(prefix="/admin/partner-enquiries",
                            tags=["partner-enquiry-admin"])

ADMIN_DEP = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)


class EnquiryIn(BaseModel):
    name:     str = Field(min_length=2, max_length=120)
    email:    EmailStr
    phone:    str = Field(min_length=6, max_length=20)
    company:  Optional[str] = Field(default=None, max_length=160)
    category: Literal[
        "pharmacy", "diagnostic_lab", "ambulance", "hospital_clinic",
        "hygiene", "biomedical_waste", "other",
    ] = "other"
    city:     Optional[str] = Field(default=None, max_length=80)
    message:  str = Field(min_length=5, max_length=2000)
    # Honeypot — bots fill it, humans don't see it.
    website:  Optional[str] = Field(default=None, max_length=120)


@public_router.post("")
async def submit_enquiry(body: EnquiryIn, request: Request):
    if body.website:
        # Spam honeypot tripped — pretend success, don't persist.
        return {"ok": True}
    doc = {
        "id": new_id(),
        "tenant_id": "tenant_rescigo_default",
        "status": "new",
        **body.model_dump(exclude={"website"}),
        "ip": request.client.host if request.client else None,
        "user_agent": request.headers.get("user-agent", "")[:280],
        "created_at": now_iso(),
    }
    await db.partner_enquiries.insert_one(doc)
    return {"ok": True, "id": doc["id"]}


@admin_router.get("")
async def list_enquiries(status: Optional[str] = None,
                            user: dict = Depends(ADMIN_DEP)):
    q = {"tenant_id": user["tenant_id"]}
    if status:
        q["status"] = status
    rows = await db.partner_enquiries.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(2000)
    return rows


class StatusPatch(BaseModel):
    status: Literal["new", "contacted", "qualified", "won", "lost"]
    note: Optional[str] = Field(default=None, max_length=1000)


@admin_router.patch("/{eid}")
async def update_enquiry(eid: str, body: StatusPatch,
                            user: dict = Depends(ADMIN_DEP)):
    r = await db.partner_enquiries.update_one(
        {"id": eid, "tenant_id": user["tenant_id"]},
        {"$set": {"status": body.status, "note": body.note,
                   "updated_at": now_iso(), "updated_by": user["id"]}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Enquiry not found")
    await audit(user["tenant_id"], user["id"], "partner_enquiry.update",
                 eid, meta={"status": body.status})
    return {"ok": True}
