"""Danger-Zone double verification helper (Iter 178).

Any endpoint that performs a bulk-destructive action (`delete all`,
data-reset, tenant wipe, mass invoice delete, etc.) MUST go through
this two-step gate:

  Step 1  POST /api/admin/danger/request-otp
          Body: {password}          — the caller re-enters their own
                                       login password so a hijacked
                                       tab can't fire the request.
          Returns: {challenge_id, expires_in_seconds}
          Side effect: sends a 6-digit OTP to the caller's email.

  Step 2  The destructive endpoint receives {challenge_id, otp} in
          its body and calls `verify_danger_challenge(challenge_id,
          otp, user)` from this module. On success the challenge is
          marked consumed and the caller is allowed through.

Design notes:
  · Uses the SAME `db.login_otps` collection + hashing helpers as
    /auth/login/verify-otp, so all failed-attempt / expiry / rate
    limiting logic is battle-tested.
  · Superadmin-only — the endpoints below reject any other role.
  · Challenge TTL: 5 minutes. Max 5 attempts.
  · Marks the OTP purpose='danger_zone' so it can't be replayed on
    the login endpoint (and vice versa).
"""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import (
    db, audit, hash_password, verify_password, new_id, now_iso,
    require_roles, ROLE_SUPERADMIN,
)

logger = logging.getLogger("rescigo.danger")
router = APIRouter(tags=["admin-danger"])

_OTP_TTL_MIN = 5
_OTP_MAX_ATTEMPTS = 5
_OTP_LEN = 6


def _gen_otp() -> str:
    return "".join(secrets.choice("0123456789") for _ in range(_OTP_LEN))


class DangerRequestIn(BaseModel):
    password: str = Field(min_length=1, description="Caller's login password")
    # Free-text so the frontend can label WHY the OTP is being sent.
    # Landed in audit + email body for after-the-fact review.
    action: str = Field(default="destructive", min_length=1, max_length=80)


@router.post("/admin/danger/request-otp")
async def request_danger_otp(body: DangerRequestIn, request: Request,
                              user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    """Step 1 of the danger-zone gate. Verifies the caller's password
    (defence against a hijacked cookie) and emails a one-time code.
    Returns the challenge_id the caller must present with the code on
    the destructive endpoint."""
    # Iter 178 fix — get_current_user projects `password_hash` out, so
    # re-fetch it directly before verifying. Without this the gate
    # always 401s and Delete-All / Data-Reset are unreachable.
    _row = await db.users.find_one(
        {"id": user["id"], "tenant_id": user["tenant_id"]},
        {"_id": 0, "password_hash": 1},
    ) or {}
    if not verify_password(body.password, _row.get("password_hash", "")):
        # Log the failure but return 400 (not 401) so a wrong-password
        # attempt inside the modal doesn't trip the global axios 401
        # interceptor and log the superadmin out mid-flow.
        await audit(user["tenant_id"], user["id"],
                    "admin.danger.password_reject",
                    meta={"action": body.action})
        raise HTTPException(400, "Password verification failed")
    ip = (request.client.host if request.client else "0.0.0.0")
    ua = request.headers.get("user-agent", "")[:200]
    challenge_id = new_id()
    otp = _gen_otp()
    expires_at = (datetime.now(timezone.utc)
                    + timedelta(minutes=_OTP_TTL_MIN)).isoformat()
    await db.login_otps.insert_one({
        "id": challenge_id,
        "user_id": user["id"],
        "tenant_id": user["tenant_id"],
        "email": user["email"],
        "otp_hash": hash_password(otp),
        "expires_at": expires_at,
        "attempts": 0,
        "consumed": False,
        "purpose": "danger_zone",
        "action": body.action,
        "ip": ip,
        "user_agent": ua,
        "created_at": now_iso(),
    })
    # Best-effort email — the audit still fires even if SMTP is down.
    try:
        from email_service import send_email
        html = f"""
        <div style="font-family:system-ui,sans-serif;max-width:520px;margin:0 auto;padding:24px;">
          <h2 style="color:#B31A1A;">Danger-zone verification code</h2>
          <p>Hi {user.get('name') or user['email']},</p>
          <p>You (or someone using your account) requested a destructive
          action on <b>Rescigo Health</b>:</p>
          <p style="background:#FCE7E7;color:#B31A1A;padding:8px 12px;border-radius:6px;font-weight:600;">
            {body.action}
          </p>
          <p>Your one-time verification code is:</p>
          <div style="font-size:34px;font-weight:700;letter-spacing:0.28em;padding:14px 20px;background:#F7F6F2;border:1px solid #E5E2D9;border-radius:8px;text-align:center;color:#1A1A1A;">
            {otp[:3]} {otp[3:]}
          </div>
          <p style="color:#6B6963;font-size:13px;">
            This code expires in {_OTP_TTL_MIN} minutes and can only be
            used once. If you did not initiate this action, change your
            password immediately.
          </p>
          <hr style="border:0;border-top:1px solid #E5E2D9;margin:20px 0;"/>
          <p style="color:#8A8780;font-size:11px;">
            Requested from IP {ip}<br/>
            User agent: {ua[:120] or 'unknown'}
          </p>
        </div>
        """
        await send_email(
            to=user["email"],
            subject=f"Rescigo Health · Danger-zone code {otp[:3]} {otp[3:]}",
            html=html,
            template_kind="danger_zone_otp",
            tenant_id=user["tenant_id"],
            related_id=user["id"], related_kind="user",
            actor=user["id"], actor_name=user.get("name"),
            tags=[{"name": "kind", "value": "danger_zone_otp"},
                   {"name": "action", "value": body.action}],
        )
    except Exception:  # noqa: BLE001
        logger.exception("danger-zone OTP email failed")
    await audit(user["tenant_id"], user["id"], "admin.danger.otp_issued",
                meta={"action": body.action, "challenge_id": challenge_id})
    return {
        "challenge_id": challenge_id,
        "expires_in_seconds": _OTP_TTL_MIN * 60,
        "email": user["email"],
        "message": (
            f"A {_OTP_LEN}-digit code has been emailed to {user['email']}. "
            f"Enter it within {_OTP_TTL_MIN} minutes to proceed."
        ),
    }


async def verify_danger_challenge(challenge_id: str, otp: str,
                                    user: dict, action: str) -> None:
    """Called by any destructive endpoint AFTER role gating. Raises
    HTTPException on failure. On success, marks the challenge
    consumed so the same code can't fire a second destructive call."""
    if not challenge_id or not otp:
        raise HTTPException(422, "challenge_id and otp are required")
    ch = await db.login_otps.find_one({"id": challenge_id}, {"_id": 0})
    if not ch:
        raise HTTPException(404, "Invalid or expired challenge")
    if ch.get("purpose") != "danger_zone":
        raise HTTPException(400, "Wrong challenge type")
    if ch.get("consumed"):
        raise HTTPException(400, "Code already used — request a new code")
    if ch["user_id"] != user["id"]:
        # Prevents Alice from consuming Bob's OTP challenge.
        raise HTTPException(403, "Challenge does not belong to you")
    if ch.get("action") and ch["action"] != action:
        raise HTTPException(400, "Challenge was issued for a different action")
    if datetime.fromisoformat(ch["expires_at"]) <= datetime.now(timezone.utc):
        raise HTTPException(400, "Code has expired — request a new one")
    if ch.get("attempts", 0) >= _OTP_MAX_ATTEMPTS:
        await db.login_otps.update_one(
            {"id": challenge_id}, {"$set": {"consumed": True}},
        )
        raise HTTPException(429, "Too many attempts — request a new code")
    if not verify_password(otp.strip(), ch["otp_hash"]):
        await db.login_otps.update_one(
            {"id": challenge_id}, {"$inc": {"attempts": 1}},
        )
        await audit(user["tenant_id"], user["id"],
                    "admin.danger.otp_invalid",
                    meta={"action": action, "challenge_id": challenge_id})
        raise HTTPException(400, "Incorrect code")
    await db.login_otps.update_one(
        {"id": challenge_id},
        {"$set": {"consumed": True, "consumed_at": now_iso()}},
    )
    await audit(user["tenant_id"], user["id"], "admin.danger.otp_verified",
                meta={"action": action, "challenge_id": challenge_id})
