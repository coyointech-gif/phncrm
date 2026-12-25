"""Auth endpoints: login, logout, me, refresh, register."""
import logging
import os
import secrets
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Request, Response, HTTPException, Depends
from pydantic import BaseModel, EmailStr

from core import (
    account_disabled,
    db, hash_password, verify_password, create_access_token, create_refresh_token,
    decode_token, set_auth_cookies, clear_auth_cookies, get_current_user,
    audit, new_id, now_iso, ROLE_ADMIN, ALL_ROLES,
)

logger = logging.getLogger("auth")

router = APIRouter(prefix="/auth", tags=["auth"])

# 2FA OTP config
OTP_LENGTH = 8
OTP_TTL_MINUTES = 10
OTP_MAX_ATTEMPTS = 5


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class RegisterIn(BaseModel):
    email: EmailStr
    password: str
    name: str
    role: str = ROLE_ADMIN
    # Government jurisdiction (only relevant when role=govt)
    gov_state_id: str | None = None
    gov_district_id: str | None = None
    gov_lsgd_id: str | None = None
    gov_department: str | None = None
    phone: str | None = None


def _sanitize_user(user: dict) -> dict:
    user = {k: v for k, v in user.items() if k not in ("_id", "password_hash", "phone_crm_passcode_hash", "phone_crm_passcode_failed_attempts", "last_location")}
    return user


async def _sanitize_with_perms(user: dict) -> dict:
    """Same as _sanitize_user but also attaches the effective permission
    wildcards for the user's role (built-in override → default → custom).
    Called from login flows so the frontend can hide/show modules on the
    very first render, without an extra /auth/me round-trip."""
    from permissions_service import effective_permissions
    clean = _sanitize_user(user)
    clean["permissions"] = await effective_permissions(user)
    return clean


async def _brute_force_guard(identifier: str):
    now = datetime.now(timezone.utc)
    doc = await db.login_attempts.find_one({"identifier": identifier})
    if doc:
        locked_until = doc.get("locked_until")
        if locked_until:
            locked_dt = datetime.fromisoformat(locked_until)
            if locked_dt > now:
                raise HTTPException(status_code=429, detail="Too many attempts. Try later.")


async def _record_failed(identifier: str):
    now = datetime.now(timezone.utc)
    doc = await db.login_attempts.find_one({"identifier": identifier})
    attempts = (doc.get("attempts", 0) if doc else 0) + 1
    update = {"identifier": identifier, "attempts": attempts, "last_attempt": now.isoformat()}
    if attempts >= 5:
        update["locked_until"] = (now + timedelta(minutes=15)).isoformat()
    await db.login_attempts.update_one({"identifier": identifier}, {"$set": update}, upsert=True)


async def _clear_attempts(identifier: str):
    await db.login_attempts.delete_one({"identifier": identifier})


def _client_ip(request: Request) -> str:
    """Extract real client IP behind reverse proxy / k8s ingress."""
    xff = request.headers.get("x-forwarded-for", "")
    if xff:
        return xff.split(",")[0].strip()
    xri = request.headers.get("x-real-ip", "")
    if xri:
        return xri.strip()
    return request.client.host if request.client else "?"


def _user_requires_2fa(user: dict) -> bool:
    """2FA gate.
    - Required for ALL admin-panel roles (every role in ALL_ROLES) so admins,
      managers, office staff, HR, service coordinators and govt users always
      verify a one-time code on login.
    - A user can opt out only by an explicit `two_factor_enabled=False` flag
      (allows targeted exceptions, e.g. break-glass automation).
    - Field staff log in through the staff app (phone OTP) — not this gate.
    """
    if user.get("two_factor_enabled") is False:
        return False  # explicit opt-out
    if user.get("two_factor_enabled") is True:
        return True
    return user.get("role") in ALL_ROLES


def _gen_otp(length: int = OTP_LENGTH) -> str:
    """Cryptographically random N-digit OTP."""
    return "".join(secrets.choice("0123456789") for _ in range(length))


def _otp_phone(user: dict) -> str:
    if user.get("role") != "superadmin":
        return ""
    return user.get("phone") or os.environ.get("SUPERADMIN_OTP_PHONE", "")


async def _sms_login_otp(user: dict, otp: str) -> str:
    """Best-effort SMS copy of the login code for the superadmin. Returns masked phone when sent."""
    phone = _otp_phone(user)
    if not phone:
        return ""
    from sms_gateway import _cfg, _send, PROVIDERS, mask_phone
    cfg = await _cfg(user["tenant_id"])
    prov = cfg.get("provider")
    err = None
    if cfg.get("enabled") and prov in PROVIDERS:
        try:
            await _send(prov, cfg.get(prov) or {}, phone, otp)
        except Exception as e:  # noqa: BLE001
            err = str(e)[:200]
    else:
        err = "SMS gateway not enabled"
    await db.sms_logs.insert_one({"tenant_id": user["tenant_id"], "provider": prov, "phone": mask_phone(phone),
                                  "purpose": "admin_login", "sent_via": [] if err else ["sms"], "error": err,
                                  "created_at": now_iso()})
    if err:
        logger.warning("Superadmin login SMS failed: %s", err)
        return ""
    return mask_phone(phone)


async def _issue_login_otp(user: dict, ip: str, ua: str) -> tuple[str, str]:
    """Generate, persist, email (and SMS for superadmin) a fresh OTP. Returns (challenge_id, sent_to_phone)."""
    challenge_id = new_id()
    otp = _gen_otp()
    expires_at = (datetime.now(timezone.utc)
                  + timedelta(minutes=OTP_TTL_MINUTES)).isoformat()
    await db.login_otps.insert_one({
        "id": challenge_id,
        "user_id": user["id"],
        "tenant_id": user["tenant_id"],
        "email": user["email"],
        "otp_hash": hash_password(otp),  # never store the plain code
        "expires_at": expires_at,
        "attempts": 0,
        "consumed": False,
        "ip": ip,
        "user_agent": ua[:200] if ua else "",
        "created_at": now_iso(),
    })
    # Best-effort email — never blocks login flow
    try:
        from email_service import send_email, render_login_otp_html
        html = render_login_otp_html(
            name=user.get("name") or user["email"], otp=otp,
            expires_in_minutes=OTP_TTL_MINUTES, ip=ip, user_agent=ua,
        )
        await send_email(
            to=user["email"],
            subject=f"Rescigo Health · {otp[:4]} {otp[4:]} is your verification code",
            html=html,
            template_kind="login_otp",
            tenant_id=user["tenant_id"],
            related_id=user["id"], related_kind="user",
            actor=user["id"], actor_name=user.get("name"),
            tags=[{"name": "kind", "value": "login_otp"}],
        )
    except Exception:  # noqa: BLE001
        logger.exception("OTP email send failed")
    return challenge_id, await _sms_login_otp(user, otp)


@router.post("/login")
async def login(body: LoginIn, request: Request, response: Response):
    email = body.email.lower().strip()
    ip = _client_ip(request)
    ua = request.headers.get("user-agent", "")
    identifier = f"{ip}:{email}"
    await _brute_force_guard(identifier)
    user = await db.users.find_one({"email": email})
    if not user or not verify_password(body.password, user.get("password_hash", "")):
        await _record_failed(identifier)
        raise HTTPException(status_code=401, detail="Invalid credentials")
    await _clear_attempts(identifier)
    if account_disabled("user", user):
        raise HTTPException(status_code=403, detail="Account disabled — contact your administrator")

    # 2-step verification gate
    if _user_requires_2fa(user):
        challenge_id, sms_to = await _issue_login_otp(user, ip, ua)
        await audit(user["tenant_id"], user["id"], "auth.login.otp_issued",
                    user["email"], ip=ip)
        return {
            "requires_otp": True,
            "challenge_id": challenge_id,
            "email": user["email"],
            "ttl_seconds": OTP_TTL_MINUTES * 60,
            "message": (
                f"A {OTP_LENGTH}-digit verification code has been emailed to "
                f"{user['email']}" + (f" and sent by SMS to {sms_to}" if sms_to else "")
                + f". Enter it within {OTP_TTL_MINUTES} minutes."
            ),
        }

    access = create_access_token(user["id"], user["email"], user["role"], user["tenant_id"])
    refresh = create_refresh_token(user["id"], user["tenant_id"])
    set_auth_cookies(response, access, refresh)
    await audit(user["tenant_id"], user["id"], "auth.login", user["email"], ip=ip)
    return {"user": await _sanitize_with_perms(user), "access_token": access}


class VerifyOtpIn(BaseModel):
    challenge_id: str
    otp: str


@router.post("/login/verify-otp")
async def verify_login_otp(body: VerifyOtpIn, request: Request, response: Response):
    """Second factor: completes a 2FA-gated login by validating the emailed OTP."""
    ip = _client_ip(request)
    challenge = await db.login_otps.find_one(
        {"id": body.challenge_id}, {"_id": 0},
    )
    if not challenge:
        raise HTTPException(404, "Invalid or expired challenge")
    if challenge.get("consumed"):
        raise HTTPException(400, "Code already used — please request a new login")
    expires_dt = datetime.fromisoformat(challenge["expires_at"])
    if expires_dt <= datetime.now(timezone.utc):
        raise HTTPException(400, "Code has expired — please log in again")
    if challenge.get("attempts", 0) >= OTP_MAX_ATTEMPTS:
        await db.login_otps.update_one(
            {"id": body.challenge_id}, {"$set": {"consumed": True}},
        )
        raise HTTPException(429, "Too many attempts — please log in again")
    if not verify_password(body.otp.strip(), challenge["otp_hash"]):
        await db.login_otps.update_one(
            {"id": body.challenge_id}, {"$inc": {"attempts": 1}},
        )
        await audit(challenge.get("tenant_id"), challenge.get("user_id"),
                    "auth.login.otp_invalid", challenge.get("email"), ip=ip)
        raise HTTPException(401, "Incorrect code")

    # Success — finalize login
    user = await db.users.find_one({"id": challenge["user_id"]})
    if not user:
        raise HTTPException(404, "User not found")
    if account_disabled("user", user):
        raise HTTPException(403, "Account disabled — contact your administrator")
    await db.login_otps.update_one(
        {"id": body.challenge_id},
        {"$set": {"consumed": True, "verified_at": now_iso()}},
    )
    access = create_access_token(user["id"], user["email"], user["role"], user["tenant_id"])
    refresh = create_refresh_token(user["id"], user["tenant_id"])
    set_auth_cookies(response, access, refresh)
    await audit(user["tenant_id"], user["id"], "auth.login.otp_verified",
                user["email"], ip=ip)
    return {"user": await _sanitize_with_perms(user), "access_token": access}


@router.post("/login/resend-otp")
async def resend_login_otp(body: VerifyOtpIn, request: Request):
    """Resend the OTP using the same challenge_id (rate-limited via attempts)."""
    challenge = await db.login_otps.find_one({"id": body.challenge_id}, {"_id": 0})
    if not challenge:
        raise HTTPException(404, "Invalid challenge")
    if challenge.get("consumed"):
        raise HTTPException(400, "Challenge already used")
    if challenge.get("resend_count", 0) >= 3:
        raise HTTPException(429, "Resend limit reached — please log in again")
    user = await db.users.find_one({"id": challenge["user_id"]})
    if not user:
        raise HTTPException(404, "User not found")
    new_challenge_id, sms_to = await _issue_login_otp(
        user, _client_ip(request), request.headers.get("user-agent", ""),
    )
    await db.login_otps.update_one(
        {"id": body.challenge_id},
        {"$set": {"consumed": True}, "$inc": {"resend_count": 1}},
    )
    msg = "A new code has been emailed to you" + (f" and sent by SMS to {sms_to}" if sms_to else "") + "."
    return {"challenge_id": new_challenge_id, "ttl_seconds": OTP_TTL_MINUTES * 60, "message": msg}


@router.post("/logout")
async def logout(response: Response, user: dict = Depends(get_current_user), request: Request = None):
    # Auto-stop any active duty session so the user isn't marked on-duty
    # while offline.
    try:
        from office_staff_routes import _end_active_session
        from core import DUTY_TRACKED_ROLES
        if user.get("role") in DUTY_TRACKED_ROLES:
            await _end_active_session(user["tenant_id"], user["id"], reason="logout")
    except Exception:  # noqa: BLE001 — never block logout
        logger.exception("failed to auto-stop duty on logout")
    clear_auth_cookies(response)
    ip = _client_ip(request) if request else "?"
    await audit(user["tenant_id"], user["id"], "auth.logout", user["email"], ip=ip)
    return {"success": True}


@router.get("/me")
async def me(user: dict = Depends(get_current_user)):
    from permissions_service import effective_permissions
    perms = await effective_permissions(user)
    safe = {k: v for k, v in user.items() if not k.startswith("phone_crm_passcode")}
    return {**safe, "permissions": perms}


@router.post("/refresh")
async def refresh_token(request: Request, response: Response):
    token = request.cookies.get("refresh_token")
    if not token:
        raise HTTPException(status_code=401, detail="No refresh token")
    try:
        payload = decode_token(token)
        if payload.get("type") != "refresh":
            raise HTTPException(status_code=401, detail="Invalid token type")
        user = await db.users.find_one({"id": payload["sub"]}, {"_id": 0})
        if not user or account_disabled("user", user):
            raise HTTPException(status_code=401, detail="User not found")
        access = create_access_token(user["id"], user["email"], user["role"], user["tenant_id"])
        refresh = create_refresh_token(user["id"], user["tenant_id"])
        set_auth_cookies(response, access, refresh)
        return {"success": True}
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid refresh token")


@router.post("/register")
async def register(body: RegisterIn, request: Request, response: Response,
                   actor: dict = Depends(get_current_user)):
    """Only admins can register new users within their tenant."""
    if actor["role"] not in ("superadmin", "admin"):
        raise HTTPException(status_code=403, detail="Only admin can register users")
    if body.role not in ALL_ROLES:
        raise HTTPException(status_code=400, detail="Invalid role")
    if body.role in ("superadmin", "admin") and actor["role"] != "superadmin":
        raise HTTPException(status_code=403, detail="Only superadmin can create admin or superadmin accounts")
    email = body.email.lower().strip()
    if await db.users.find_one({"email": email}):
        raise HTTPException(status_code=400, detail="Email already registered")
    user = {
        "id": new_id(),
        "tenant_id": actor["tenant_id"],
        "email": email,
        "password_hash": hash_password(body.password),
        "name": body.name,
        "role": body.role,
        "gov_state_id": body.gov_state_id,
        "gov_district_id": body.gov_district_id,
        "gov_lsgd_id": body.gov_lsgd_id,
        "gov_department": body.gov_department,
        "phone": body.phone,
        "created_at": now_iso(),
    }
    await db.users.insert_one(user)
    ip = request.client.host if request.client else "?"
    await audit(actor["tenant_id"], actor["id"], "auth.register_user", email, ip=ip)

    # Best-effort welcome email with login credentials.
    # Never fail user creation if email infra is down.
    try:
        from email_service import send_email, render_login_credentials_html
        from public_urls import login_url_for_role
        login_url = await login_url_for_role(body.role, actor["tenant_id"])
        html = render_login_credentials_html(
            name=body.name, email=email, password=body.password,
            login_url=login_url, role=body.role,
        )
        await send_email(
            to=email,
            subject=f"Your Rescigo Health account is ready ({body.role})",
            html=html,
            template_kind="login_credentials",
            tenant_id=actor["tenant_id"],
            related_id=user["id"], related_kind="user",
            actor=actor["id"], actor_name=actor.get("name") or actor["email"],
            tags=[{"name": "kind", "value": "welcome"},
                  {"name": "role", "value": body.role}],
        )
    except Exception:  # noqa: BLE001
        # email failures are logged inside send_email; never block registration
        pass

    return _sanitize_user(user)


@router.get("/users")
async def list_users(user: dict = Depends(get_current_user)):
    users = await db.users.find(
        {"tenant_id": user["tenant_id"]},
        {"_id": 0, "password_hash": 0},
    ).to_list(1000)
    return users
