"""Bulk delete on Invoice Pending (field-staff drafts / SR-pending) with an emailed one-time code."""
from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone
from html import escape
from typing import List, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import ROLE_ADMIN, ROLE_SUPERADMIN, audit, db, new_id, now_iso, require_roles
from mgmt_email import EmailError, send_email
from service_requests_routes import DeleteIn, delete_request

log = logging.getLogger(__name__)
router = APIRouter(tags=["pending-bulk-delete"])
Kind = Literal["drafts", "sr_pending"]
OTP_TTL_MIN = 10
MAX_ATTEMPTS = 5
_admin = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN)


class OtpRequestIn(BaseModel):
    kind: Kind
    ids: List[str] = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=3, max_length=500)


class ConfirmIn(BaseModel):
    otp_id: str
    code: str = Field(min_length=6, max_length=6)


def _hash(otp_id: str, code: str) -> str:
    return hashlib.sha256(f"{otp_id}:{code}".encode()).hexdigest()


async def _targets(tid: str, kind: str, ids: list[str]) -> list[dict]:
    if kind == "drafts":
        q = {"tenant_id": tid, "id": {"$in": ids},
             "$or": [{"payment_status": "draft"}, {"status": "draft"}]}
        proj = {"_id": 0, "id": 1, "invoice_no": 1, "total": 1, "customer_name": 1, "customer": 1}
        return await db.invoices.find(q, proj).to_list(200)
    q = {"tenant_id": tid, "id": {"$in": ids}, "status": "COMPLETED",
         "invoice_id": {"$in": [None]}, "draft_invoice_id": {"$in": [None]}}
    return await db.service_requests.find(
        q, {"_id": 0, "id": 1, "request_no": 1, "customer_name": 1}).to_list(200)


def _label(kind: str, t: dict) -> str:
    if kind == "drafts":
        name = (t.get("customer") or {}).get("name") or t.get("customer_name") or "—"
        return f"{t.get('invoice_no')} · {name} · Rs {float(t.get('total') or 0):.2f}"
    return f"{t.get('request_no')} · {t.get('customer_name') or '—'}"


@router.post("/finance/pending/bulk-delete/request-code")
async def request_code(body: OtpRequestIn, user: dict = Depends(_admin)):
    tid = user["tenant_id"]
    if not user.get("email"):
        raise HTTPException(400, "Your account has no email address to receive the code")
    recent = await db.bulk_delete_otps.find_one(
        {"tenant_id": tid, "user_id": user["id"],
         "created_at": {"$gt": (datetime.now(timezone.utc) - timedelta(seconds=60)).isoformat()}}, {"_id": 0, "id": 1})
    if recent:
        raise HTTPException(429, "A code was just sent. Please wait a minute before requesting another.")
    targets = await _targets(tid, body.kind, list(dict.fromkeys(body.ids)))
    if not targets:
        raise HTTPException(404, "None of the selected items can be deleted (already handled?)")
    code = f"{secrets.randbelow(1_000_000):06d}"
    otp_id = new_id()
    what = "field-staff draft invoice(s)" if body.kind == "drafts" else "service request(s)"
    lines = "".join(f"<li>{escape(_label(body.kind, t))}</li>" for t in targets[:50])
    more = f"<p>…and {len(targets) - 50} more.</p>" if len(targets) > 50 else ""
    html = (f"<p>Hi {escape(user.get('name') or '')},</p>"
            f"<p>A request was made from Invoice Pending to permanently delete {len(targets)} {what}:</p>"
            f"<ul>{lines}</ul>{more}"
            f"<p>Your confirmation code is:</p><p style='font-size:28px;letter-spacing:6px;font-weight:bold'>{code}</p>"
            f"<p>It expires in {OTP_TTL_MIN} minutes. If you did not start this, ignore this email and do not share the code.</p>")
    try:
        await send_email(to=user["email"], subject=f"Rescigo delete confirmation code: {code}", html=html)
    except (EmailError, ValueError) as e:
        log.warning("bulk-delete code email failed: %s", e)
        raise HTTPException(502, "Could not send the confirmation email. Please try again.")
    await db.bulk_delete_otps.insert_one({
        "id": otp_id, "tenant_id": tid, "user_id": user["id"], "kind": body.kind,
        "ids": [t["id"] for t in targets], "reason": body.reason.strip(),
        "code_hash": _hash(otp_id, code), "attempts": 0, "used": False,
        "created_at": now_iso(),
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=OTP_TTL_MIN)).isoformat(),
    })
    email = user["email"]
    masked = email[0] + "***" + email[email.index("@"):] if "@" in email else email
    return {"otp_id": otp_id, "sent_to": masked, "count": len(targets),
            "items": [_label(body.kind, t) for t in targets], "expires_in_min": OTP_TTL_MIN}


async def _delete_drafts(tid: str, ids: list[str], reason: str, user: dict) -> int:
    n = 0
    now = now_iso()
    for inv in await db.invoices.find(
        {"tenant_id": tid, "id": {"$in": ids}, "$or": [{"payment_status": "draft"}, {"status": "draft"}]},
        {"_id": 0},
    ).to_list(200):
        await db.deleted_invoices.insert_one({**inv, "deleted_at": now, "deleted_by": user["id"],
                                              "deleted_by_name": user.get("name"), "delete_reason": reason})
        await db.invoices.delete_one({"tenant_id": tid, "id": inv["id"]})
        sr_q = {"tenant_id": tid, "$or": [{"draft_invoice_id": inv["id"]}]}
        if inv.get("service_request_id"):
            sr_q["$or"].append({"id": inv["service_request_id"]})
        await db.service_requests.update_many(sr_q, {
            "$set": {"billing_closed": True, "billing_closed_at": now, "billing_closed_by": user["id"],
                     "billing_closed_reason": f"Draft {inv.get('invoice_no')} deleted: {reason}"},
            "$push": {"events": {"ts": now, "type": "draft_invoice_deleted", "actor": user["id"],
                                 "actor_name": user.get("name"), "reason": reason,
                                 "invoice_no": inv.get("invoice_no")}},
        })
        await audit(tid, user["id"], "invoice.draft_bulk_delete", inv.get("invoice_no") or inv["id"],
                    meta={"reason": reason, "total": inv.get("total")})
        n += 1
    return n


@router.post("/finance/pending/bulk-delete/confirm")
async def confirm(body: ConfirmIn, user: dict = Depends(_admin)):
    tid = user["tenant_id"]
    otp = await db.bulk_delete_otps.find_one({"id": body.otp_id, "tenant_id": tid, "user_id": user["id"]}, {"_id": 0})
    if not otp or otp.get("used"):
        raise HTTPException(400, "This code is no longer valid. Request a new one.")
    if otp["expires_at"] < datetime.now(timezone.utc).isoformat():
        raise HTTPException(400, "Code expired. Request a new one.")
    if otp["attempts"] >= MAX_ATTEMPTS:
        raise HTTPException(429, "Too many wrong attempts. Request a new code.")
    if not secrets.compare_digest(otp["code_hash"], _hash(otp["id"], body.code.strip())):
        await db.bulk_delete_otps.update_one({"id": otp["id"]}, {"$inc": {"attempts": 1}})
        left = MAX_ATTEMPTS - otp["attempts"] - 1
        raise HTTPException(400, f"Wrong code. {left} attempt(s) left.")
    claimed = await db.bulk_delete_otps.update_one({"id": otp["id"], "used": False},
                                                   {"$set": {"used": True, "used_at": now_iso()}})
    if not claimed.modified_count:
        raise HTTPException(400, "This code was already used.")
    reason = otp["reason"]
    if otp["kind"] == "drafts":
        deleted = await _delete_drafts(tid, otp["ids"], reason, user)
    else:
        deleted = 0
        for sr in await _targets(tid, "sr_pending", otp["ids"]):
            await delete_request(sr["id"], DeleteIn(reason=reason), hard=False, user=user)
            deleted += 1
    return {"deleted": deleted, "skipped": len(otp["ids"]) - deleted}
