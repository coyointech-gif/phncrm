"""Phase 4.1 — Mobile delivery-staff portal.

Lets the partner's couriers run deliveries from their own phone without ever
seeing the partner's admin screen. Auth is by partner-issued magic link
(secure random token, 24h TTL, single staff binding). Once consumed, a
30-day staff JWT is issued so the device stays signed in.

Why magic-link (not SMS+OTP)?  The partner already has the courier's
phone number — they just need a one-tap action to share a link. When SMS
(Twilio) is later wired, the magic-link endpoint will just additionally
fire an SMS. Zero changes to the staff portal flow.
"""
import logging
import secrets
import os
from datetime import datetime, timezone, timedelta
from typing import Optional, List
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Header
from pydantic import BaseModel, Field
import jwt

from core import (
    db, new_id, now_iso, audit,
    _secret as _jwt_secret, JWT_ALGORITHM,
)
from service_partners_routes import get_current_partner

logger = logging.getLogger("staff_portal")

# Partner-side router: issue magic links
partner_router = APIRouter(prefix="/service-partners/me",
                            tags=["staff-portal-partner"])

# Public courier-app router: token exchange + courier-scoped actions
staff_router = APIRouter(prefix="/delivery-app", tags=["staff-portal"])

STAFF_JWT_TTL_DAYS = 30
MAGIC_TOKEN_TTL_HOURS = 24
TASK_STATUSES = ["pending", "assigned", "picked_up", "out_for_delivery",
                 "delivered", "failed"]


# ============================================================
# Models
# ============================================================
class MagicLinkOut(BaseModel):
    token: str
    expires_at: str
    auth_url: str
    whatsapp_share_url: str
    sms_share_url: str


class TokenIn(BaseModel):
    token: str


class GpsIn(BaseModel):
    lat: float
    lng: float
    note: Optional[str] = None


class CompleteIn(BaseModel):
    otp: str
    lat: Optional[float] = None
    lng: Optional[float] = None


class FailIn(BaseModel):
    reason: str
    note: Optional[str] = None


# ============================================================
# Auth helpers
# ============================================================
def _public_base_url() -> str:
    """Pick the canonical URL the courier will tap.

    Production URL > preview URL > localhost. The user has confirmed
    deployment at https://wastecertify.com — we honour it when set."""
    return (os.environ.get("PUBLIC_BASE_URL")
            or "https://wastecertify.com")


def _gen_magic_token() -> str:
    """43-char URL-safe random token. Stored as-is (single-use, short TTL)."""
    return secrets.token_urlsafe(32)


def _create_staff_token(staff_id: str, partner_id: str,
                          tenant_id: str) -> str:
    payload = {
        "sub": staff_id, "partner_id": partner_id,
        "tenant_id": tenant_id, "type": "delivery_staff",
        "exp": datetime.now(timezone.utc)
                + timedelta(days=STAFF_JWT_TTL_DAYS),
    }
    return jwt.encode(payload, _jwt_secret(), algorithm=JWT_ALGORITHM)


async def get_current_courier(authorization: str = Header(default="")) -> dict:
    """JWT dep for delivery-staff portal routes."""
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "Not authenticated")
    token = authorization[7:]
    try:
        payload = jwt.decode(token, _jwt_secret(), algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Login link expired — ask your partner for a new one")
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Invalid session")
    if payload.get("type") != "delivery_staff":
        raise HTTPException(401, "Invalid token type")
    staff = await db.partner_delivery_staff.find_one(
        {"id": payload["sub"], "is_active": True}, {"_id": 0},
    )
    if not staff:
        raise HTTPException(403, "Account disabled — contact your partner")
    partner = await db.service_partners.find_one(
        {"id": staff["partner_id"], "is_active": True}, {"_id": 0},
    )
    if not partner:
        raise HTTPException(403, "Partner account inactive")
    return {"staff": staff, "partner": partner}


# ============================================================
# Partner — issue magic links
# ============================================================
@partner_router.post("/delivery/staff/{sid}/magic-link",
                       response_model=MagicLinkOut)
async def issue_magic_link(sid: str,
                                ctx: dict = Depends(get_current_partner)):
    """Issue a fresh 24h magic-link for this courier. Any older un-consumed
    links for the same staff are invalidated so a leaked token can be
    rotated trivially."""
    staff = await db.partner_delivery_staff.find_one(
        {"id": sid, "partner_id": ctx["partner"]["id"]}, {"_id": 0},
    )
    if not staff:
        raise HTTPException(404, "Staff not found")
    if not staff.get("is_active", True):
        raise HTTPException(400, "Reactivate the staff member first")

    # Invalidate any previous active links for this staff
    await db.delivery_staff_magic_links.update_many(
        {"staff_id": sid, "consumed": False},
        {"$set": {"consumed": True, "consumed_at": now_iso(),
                    "consumed_reason": "rotated"}},
    )

    token = _gen_magic_token()
    expires_at = (datetime.now(timezone.utc)
                   + timedelta(hours=MAGIC_TOKEN_TTL_HOURS)).isoformat()
    await db.delivery_staff_magic_links.insert_one({
        "id": new_id(),
        "token": token,
        "staff_id": sid,
        "partner_id": ctx["partner"]["id"],
        "tenant_id": ctx["partner"]["tenant_id"],
        "issued_by": ctx["user"]["id"],
        "expires_at": expires_at,
        "consumed": False,
        "created_at": now_iso(),
    })
    base = _public_base_url().rstrip("/")
    auth_url = f"{base}/delivery-app/auth#token={token}"

    # Pre-baked share strings for one-tap WhatsApp / SMS handoff
    partner_name = ctx["partner"]["name"]
    msg = (f"Hi {staff['name']}, you've been added as a delivery person for "
           f"{partner_name}.\nTap this link from your phone to start "
           f"accepting deliveries:\n{auth_url}\n\n"
           f"This link expires in 24 hours.")
    wa_phone = staff["phone"].lstrip("+").replace(" ", "")
    whatsapp_share_url = f"https://wa.me/{wa_phone}?text={quote(msg)}"
    sms_share_url = f"sms:{staff['phone']}?body={quote(msg)}"

    await audit(ctx["partner"]["tenant_id"], ctx["user"]["id"],
                "delivery_staff.magic_link.issued", sid)
    return {
        "token": token, "expires_at": expires_at,
        "auth_url": auth_url,
        "whatsapp_share_url": whatsapp_share_url,
        "sms_share_url": sms_share_url,
    }


# ============================================================
# Staff — token exchange + scoped task ops
# ============================================================
@staff_router.post("/auth")
async def exchange_magic_token(body: TokenIn):
    rec = await db.delivery_staff_magic_links.find_one(
        {"token": body.token}, {"_id": 0},
    )
    if not rec:
        raise HTTPException(404, "Invalid or expired link")
    if rec.get("consumed"):
        raise HTTPException(400, "Link already used — ask your partner for a new one")
    if datetime.fromisoformat(rec["expires_at"]) <= datetime.now(timezone.utc):
        raise HTTPException(400, "Link expired — ask your partner for a new one")
    staff = await db.partner_delivery_staff.find_one(
        {"id": rec["staff_id"], "is_active": True}, {"_id": 0},
    )
    if not staff:
        raise HTTPException(403, "Account disabled — contact your partner")
    partner = await db.service_partners.find_one(
        {"id": staff["partner_id"]}, {"_id": 0},
    )
    if not partner or not partner.get("is_active", True):
        raise HTTPException(403, "Partner is inactive")
    now = now_iso()
    await db.delivery_staff_magic_links.update_one(
        {"id": rec["id"]},
        {"$set": {"consumed": True, "consumed_at": now,
                    "consumed_reason": "authenticated"}},
    )
    await db.partner_delivery_staff.update_one(
        {"id": staff["id"]}, {"$set": {"last_login_at": now}},
    )
    token = _create_staff_token(staff["id"], partner["id"],
                                  partner["tenant_id"])
    await audit(partner["tenant_id"], staff["id"],
                "delivery_staff.magic_link.consumed", staff["id"])
    safe_staff = {k: v for k, v in staff.items() if k != "_id"}
    safe_partner = {"id": partner["id"], "name": partner["name"],
                     "category": partner["category"],
                     "subcategory": partner["subcategory"],
                     "phone": partner.get("phone")}
    return {"access_token": token, "staff": safe_staff,
             "partner": safe_partner}


@staff_router.get("/me")
async def courier_me(ctx: dict = Depends(get_current_courier)):
    return {"staff": ctx["staff"],
             "partner": {"id": ctx["partner"]["id"],
                          "name": ctx["partner"]["name"],
                          "phone": ctx["partner"].get("phone")}}


@staff_router.get("/tasks")
async def courier_tasks(status: Optional[str] = None,
                            ctx: dict = Depends(get_current_courier)):
    q = {"staff_id": ctx["staff"]["id"]}
    if status:
        q["status"] = status
    else:
        # Default: hide closed tasks from the active list
        q["status"] = {"$in": ["assigned", "picked_up", "out_for_delivery"]}
    rows = await db.delivery_tasks.find(q, {"_id": 0, "gps_pings": 0}).sort(
        "created_at", -1).to_list(200)
    return {"tasks": rows}


@staff_router.get("/tasks/{tid}")
async def courier_task(tid: str,
                          ctx: dict = Depends(get_current_courier)):
    t = await db.delivery_tasks.find_one(
        {"id": tid, "staff_id": ctx["staff"]["id"]}, {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found or not assigned to you")
    return t


async def _push_task_event(tid: str, set_doc: dict, event: dict,
                             order_patch: dict | None = None,
                             order_event: dict | None = None):
    """Helper to update a delivery task + matching partner_order atomically
    enough for our purposes (no transactions in single-node Mongo)."""
    t = await db.delivery_tasks.find_one({"id": tid}, {"_id": 0, "order_id": 1})
    set_doc["updated_at"] = now_iso()
    await db.delivery_tasks.update_one(
        {"id": tid},
        {"$set": set_doc, "$push": {"events": event}},
    )
    if order_patch and t:
        order_patch["updated_at"] = now_iso()
        await db.partner_orders.update_one(
            {"id": t["order_id"]},
            {"$set": order_patch,
              "$push": {"events": order_event} if order_event else {}},
        )


@staff_router.post("/tasks/{tid}/picked-up")
async def courier_picked_up(tid: str, body: GpsIn,
                                 ctx: dict = Depends(get_current_courier)):
    t = await db.delivery_tasks.find_one(
        {"id": tid, "staff_id": ctx["staff"]["id"]}, {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t["status"] not in ("assigned",):
        raise HTTPException(409, f"Task is {t['status']}, not 'assigned'")
    now = now_iso()
    await db.delivery_tasks.update_one(
        {"id": tid},
        {"$set": {"status": "picked_up", "picked_up_at": now,
                    "current_lat": body.lat, "current_lng": body.lng,
                    "updated_at": now},
          "$push": {"events": {"status": "picked_up", "at": now,
                                 "by": ctx["staff"]["id"],
                                 "by_kind": "courier",
                                 "note": body.note or "Picked up from store"},
                     "gps_pings": {"lat": body.lat, "lng": body.lng,
                                     "at": now, "note": "pickup"}}},
    )
    return await db.delivery_tasks.find_one({"id": tid}, {"_id": 0})


@staff_router.post("/tasks/{tid}/out-for-delivery")
async def courier_out_for_delivery(tid: str, body: GpsIn,
                                          ctx: dict = Depends(get_current_courier)):
    t = await db.delivery_tasks.find_one(
        {"id": tid, "staff_id": ctx["staff"]["id"]}, {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t["status"] not in ("assigned", "picked_up"):
        raise HTTPException(409, "Task already past dispatch")
    now = now_iso()
    await db.delivery_tasks.update_one(
        {"id": tid},
        {"$set": {"status": "out_for_delivery", "dispatched_at": now,
                    "current_lat": body.lat, "current_lng": body.lng,
                    "updated_at": now},
          "$push": {"events": {"status": "out_for_delivery", "at": now,
                                 "by": ctx["staff"]["id"],
                                 "by_kind": "courier",
                                 "note": body.note or "On the way"},
                     "gps_pings": {"lat": body.lat, "lng": body.lng,
                                     "at": now, "note": "dispatch"}}},
    )
    await db.partner_orders.update_one(
        {"id": t["order_id"]},
        {"$set": {"status": "in_progress", "updated_at": now},
          "$push": {"events": {"status": "in_progress", "at": now,
                                 "by": ctx["staff"]["id"],
                                 "by_kind": "courier",
                                 "note": "Out for delivery"}}},
    )
    return await db.delivery_tasks.find_one({"id": tid}, {"_id": 0})


@staff_router.post("/tasks/{tid}/gps")
async def courier_gps_ping(tid: str, body: GpsIn,
                                 ctx: dict = Depends(get_current_courier)):
    t = await db.delivery_tasks.find_one(
        {"id": tid, "staff_id": ctx["staff"]["id"]}, {"_id": 0, "id": 1},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    now = now_iso()
    await db.delivery_tasks.update_one(
        {"id": tid},
        {"$set": {"current_lat": body.lat, "current_lng": body.lng,
                    "updated_at": now},
          "$push": {"gps_pings": {"lat": body.lat, "lng": body.lng,
                                     "at": now, "note": body.note}}},
    )
    return {"ok": True}


@staff_router.post("/tasks/{tid}/complete")
async def courier_complete(tid: str, body: CompleteIn,
                                 ctx: dict = Depends(get_current_courier)):
    t = await db.delivery_tasks.find_one(
        {"id": tid, "staff_id": ctx["staff"]["id"]}, {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t["status"] in ("delivered", "failed"):
        raise HTTPException(409, "Task already closed")
    if t.get("otp_attempts", 0) >= 3:
        raise HTTPException(429, "Too many wrong OTPs — call your partner manager")
    if body.otp.strip() != t["otp"]:
        await db.delivery_tasks.update_one(
            {"id": tid}, {"$inc": {"otp_attempts": 1}},
        )
        raise HTTPException(401, "Incorrect OTP")
    now = now_iso()
    await db.delivery_tasks.update_one(
        {"id": tid},
        {"$set": {"status": "delivered", "delivered_at": now,
                    "delivery_lat": body.lat, "delivery_lng": body.lng,
                    "updated_at": now},
          "$push": {"events": {"status": "delivered", "at": now,
                                 "by": ctx["staff"]["id"],
                                 "by_kind": "courier",
                                 "note": "OTP verified at door"}}},
    )
    order_patch = {"status": "delivered", "updated_at": now}
    if t.get("amount_to_collect", 0) > 0:
        order_patch["payment_status"] = "paid"
        order_patch["paid_at"] = now
    await db.partner_orders.update_one(
        {"id": t["order_id"]},
        {"$set": order_patch,
          "$push": {"events": {"status": "delivered", "at": now,
                                 "by": ctx["staff"]["id"],
                                 "by_kind": "courier",
                                 "note": "Delivered · OTP verified"}}},
    )
    await audit(ctx["partner"]["tenant_id"], ctx["staff"]["id"],
                "delivery_task.completed_by_courier", tid)
    return await db.delivery_tasks.find_one({"id": tid}, {"_id": 0})


@staff_router.post("/tasks/{tid}/fail")
async def courier_fail(tid: str, body: FailIn,
                            ctx: dict = Depends(get_current_courier)):
    t = await db.delivery_tasks.find_one(
        {"id": tid, "staff_id": ctx["staff"]["id"]}, {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t["status"] in ("delivered", "failed"):
        raise HTTPException(409, "Task already closed")
    now = now_iso()
    await db.delivery_tasks.update_one(
        {"id": tid},
        {"$set": {"status": "failed", "failed_at": now,
                    "failure_reason": body.reason, "updated_at": now},
          "$push": {"events": {"status": "failed", "at": now,
                                 "by": ctx["staff"]["id"],
                                 "by_kind": "courier",
                                 "note": body.note or body.reason}}},
    )
    await db.partner_orders.update_one(
        {"id": t["order_id"]},
        {"$set": {"status": "confirmed", "updated_at": now},
          "$push": {"events": {"status": "confirmed", "at": now,
                                 "by": ctx["staff"]["id"],
                                 "by_kind": "courier",
                                 "note": f"Delivery failed — {body.reason}"}}},
    )
    return await db.delivery_tasks.find_one({"id": tid}, {"_id": 0})
