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
                    meta={"reason": reason, "total": inv.get("total"),
                          "customer_name": (inv.get("customer") or {}).get("name") or inv.get("customer_name")})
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
            await db.service_requests.update_one({"id": sr["id"], "tenant_id": tid},
                                                 {"$set": {"status_before_delete": "COMPLETED"}})
            await delete_request(sr["id"], DeleteIn(reason=reason), hard=False, user=user)
            deleted += 1
    return {"deleted": deleted, "skipped": len(otp["ids"]) - deleted}


RESTORE_DAYS = 30
_DELETE_ACTIONS = {"invoice.draft_bulk_delete": "draft", "sr.soft_delete": "sr", "sr.hard_delete": "sr"}
_RESTORE_ACTIONS = {"invoice.draft_restore", "sr.restore"}


def _since(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


@router.get("/finance/pending/deleted")
async def recently_deleted(user: dict = Depends(_admin)):
    tid = user["tenant_id"]
    since = _since(RESTORE_DAYS)
    drafts = await db.deleted_invoices.find(
        {"tenant_id": tid, "deleted_at": {"$gte": since}, "restored_at": None},
        {"_id": 0, "id": 1, "invoice_no": 1, "total": 1, "customer": 1, "customer_name": 1,
         "field_staff_name": 1, "created_by_name": 1, "deleted_at": 1, "deleted_by_name": 1, "delete_reason": 1},
    ).sort("deleted_at", -1).to_list(500)
    srs = await db.service_requests.find(
        {"tenant_id": tid, "status": "DELETED", "deleted_at": {"$gte": since},
         "invoice_id": {"$in": [None]},
         "$or": [{"status_before_delete": {"$ne": None}}, {"completed_at": {"$ne": None}}]},
        {"_id": 0, "id": 1, "request_no": 1, "customer_name": 1, "customer_code": 1, "assigned_staff_name": 1,
         "completed_at": 1, "deleted_at": 1, "deleted_by_name": 1, "delete_reason": 1},
    ).sort("deleted_at", -1).to_list(500)
    for d in drafts:
        d["customer_name"] = (d.pop("customer", None) or {}).get("name") or d.get("customer_name")
    return {"days": RESTORE_DAYS, "drafts": drafts, "service_requests": srs}


@router.post("/finance/pending/deleted/drafts/{iid}/restore")
async def restore_draft(iid: str, user: dict = Depends(_admin)):
    tid = user["tenant_id"]
    doc = await db.deleted_invoices.find_one({"tenant_id": tid, "id": iid, "restored_at": None},
                                             sort=[("deleted_at", -1)])
    if not doc or doc.get("deleted_at", "") < _since(RESTORE_DAYS):
        raise HTTPException(404, f"Not found or older than {RESTORE_DAYS} days")
    if await db.invoices.find_one({"tenant_id": tid, "$or": [{"id": iid}, {"invoice_no": doc.get("invoice_no")}]}, {"_id": 1}):
        raise HTTPException(409, "An invoice with this id / number already exists")
    reason = doc.get("delete_reason")
    inv = {k: v for k, v in doc.items()
           if k not in ("_id", "deleted_at", "deleted_by", "deleted_by_name", "delete_reason")}
    await db.invoices.insert_one(inv)
    now = now_iso()
    await db.deleted_invoices.update_one({"_id": doc["_id"]},
                                         {"$set": {"restored_at": now, "restored_by": user["id"],
                                                   "restored_by_name": user.get("name")}})
    sr_q = {"tenant_id": tid, "billing_closed": True, "$or": [{"draft_invoice_id": iid}]}
    if doc.get("service_request_id"):
        sr_q["$or"].append({"id": doc["service_request_id"]})
    await db.service_requests.update_many(sr_q, {
        "$unset": {"billing_closed": "", "billing_closed_at": "", "billing_closed_by": "", "billing_closed_reason": ""},
        "$set": {"draft_invoice_id": iid, "draft_invoice_no": doc.get("invoice_no")},
        "$push": {"events": {"ts": now, "type": "draft_invoice_restored", "actor": user["id"],
                             "actor_name": user.get("name"), "invoice_no": doc.get("invoice_no")}},
    })
    await audit(tid, user["id"], "invoice.draft_restore", doc.get("invoice_no") or iid, meta={"deleted_reason": reason})
    return {"restored": True, "invoice_no": doc.get("invoice_no")}


@router.post("/finance/pending/deleted/service-requests/{rid}/restore")
async def restore_sr(rid: str, user: dict = Depends(_admin)):
    tid = user["tenant_id"]
    sr = await db.service_requests.find_one({"tenant_id": tid, "id": rid, "status": "DELETED",
                                             "invoice_id": {"$in": [None]}}, {"_id": 0})
    if not sr or (sr.get("deleted_at") or "") < _since(RESTORE_DAYS):
        raise HTTPException(404, f"Not found or older than {RESTORE_DAYS} days")
    status = sr.get("status_before_delete") or ("COMPLETED" if sr.get("completed_at") else None)
    if not status:
        raise HTTPException(400, "This service request cannot be restored from here")
    now = now_iso()
    await db.service_requests.update_one({"tenant_id": tid, "id": rid}, {
        "$set": {"status": status, "restored_at": now, "restored_by": user["id"], "restored_by_name": user.get("name")},
        "$unset": {"deleted_at": "", "deleted_by": "", "deleted_by_name": "", "status_before_delete": ""},
        "$push": {"events": {"ts": now, "type": "restored", "actor": user["id"], "actor_name": user.get("name"),
                             "reason": sr.get("delete_reason")}},
    })
    await db.tasks.update_many({"tenant_id": tid, "service_request_id": rid, "sr_deleted": True},
                               {"$unset": {"sr_deleted": "", "sr_detached_at": ""}})
    await db.notifications.update_many(
        {"tenant_id": tid, "service_request_id": rid, "dismissed_reason": "sr_deleted"},
        {"$set": {"dismissed_at": None, "dismissed_reason": None}})
    await audit(tid, user["id"], "sr.restore", rid, meta={"deleted_reason": sr.get("delete_reason")})
    return {"restored": True, "request_no": sr.get("request_no"), "status": status}


@router.get("/finance/pending/deletion-report")
async def deletion_report(month: str, user: dict = Depends(_admin)):
    """Deletes of draft invoices and service requests in a calendar month (IST)."""
    try:
        y, mth = (int(x) for x in month.split("-"))
        ist = timezone(timedelta(hours=5, minutes=30))
        start = datetime(y, mth, 1, tzinfo=ist)
        end = datetime(y + (mth == 12), mth % 12 + 1, 1, tzinfo=ist)
    except ValueError:
        raise HTTPException(400, "month must be YYYY-MM")
    tid = user["tenant_id"]
    rng = {"$gte": start.astimezone(timezone.utc).isoformat(), "$lt": end.astimezone(timezone.utc).isoformat()}
    logs = await db.audit_logs.find(
        {"tenant_id": tid, "action": {"$in": list(_DELETE_ACTIONS)}, "timestamp": rng}, {"_id": 0},
    ).sort("timestamp", -1).to_list(5000)
    targets = list({lg["target"] for lg in logs})
    restores: dict = {}
    async for r in db.audit_logs.find({"tenant_id": tid, "action": {"$in": list(_RESTORE_ACTIONS)},
                                       "target": {"$in": targets}}, {"_id": 0}).sort("timestamp", 1):
        restores.setdefault((r["action"].split(".")[0], r["target"]), []).append(r)
    uids = {lg["user_id"] for lg in logs} | {r["user_id"] for rs in restores.values() for r in rs}
    names = {u["id"]: u.get("name") or u.get("email") async for u in
             db.users.find({"id": {"$in": list(uids)}}, {"_id": 0, "id": 1, "name": 1, "email": 1})}
    sr_ids = [lg["target"] for lg in logs if _DELETE_ACTIONS[lg["action"]] == "sr"]
    srs = {s["id"]: s async for s in db.service_requests.find(
        {"tenant_id": tid, "id": {"$in": sr_ids}}, {"_id": 0, "id": 1, "request_no": 1, "customer_name": 1})}
    inv_nos = [lg["target"] for lg in logs if _DELETE_ACTIONS[lg["action"]] == "draft"]
    invs = {}
    async for d in db.deleted_invoices.find({"tenant_id": tid, "invoice_no": {"$in": inv_nos}},
                                            {"_id": 0, "invoice_no": 1, "customer": 1, "customer_name": 1}):
        invs[d["invoice_no"]] = (d.get("customer") or {}).get("name") or d.get("customer_name")
    rows = []
    for lg in logs:
        kind = _DELETE_ACTIONS[lg["action"]]
        meta = lg.get("meta") or {}
        sr = srs.get(lg["target"]) or {}
        rs = next((r for r in restores.get(("invoice" if kind == "draft" else "sr", lg["target"]), [])
                   if r["timestamp"] > lg["timestamp"]), None)
        rows.append({
            "id": lg["id"], "at": lg["timestamp"], "kind": kind,
            "ref": lg["target"] if kind == "draft" else (sr.get("request_no") or meta.get("request_no") or lg["target"]),
            "customer_name": (invs.get(lg["target"]) if kind == "draft" else sr.get("customer_name")) or meta.get("customer_name"),
            "amount": meta.get("total"), "reason": meta.get("reason"),
            "permanent": lg["action"] == "sr.hard_delete",
            "deleted_by": names.get(lg["user_id"]) or lg["user_id"],
            "restored_at": rs["timestamp"] if rs else None,
            "restored_by": (names.get(rs["user_id"]) or rs["user_id"]) if rs else None,
        })
    return {"month": month, "rows": rows,
            "totals": {"drafts": sum(r["kind"] == "draft" for r in rows),
                       "service_requests": sum(r["kind"] == "sr" for r in rows),
                       "restored": sum(bool(r["restored_at"]) for r in rows)}}
