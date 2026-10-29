"""Mobile auth · PIN + WebAuthn biometric quick-unlock.

Layered on top of the existing OTP / password flows for three user types
(customer · partner · field_staff). PIN and biometric are device-scoped
fast-unlock methods; the actual "root" login is still email/phone +
password/OTP. Once the user has authenticated once on a device, they can
set a 4-digit PIN and (optionally) enrol a platform biometric credential
so subsequent app opens don't need the full flow again.

Session persistence is client-controlled (sessionStorage → cleared on
browser close per the product spec).

Collections
-----------
`user_devices`:
    id, tenant_id, user_type, user_id, device_id, pin_hash,
    pin_created_at, biometric_credential_id, biometric_public_key,
    biometric_sign_count, created_at, updated_at, last_used_at
`webauthn_challenges`:
    id, tenant_id, challenge (b64u), user_type, user_id, device_id,
    kind ("register" | "assert"), expires_at (TTL 5 min)
"""

from __future__ import annotations
import base64
import os
import re
from datetime import datetime, timezone, timedelta
from typing import Optional, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from webauthn import (
    generate_registration_options, verify_registration_response,
    generate_authentication_options, verify_authentication_response,
    options_to_json,
)
from webauthn.helpers.cose import COSEAlgorithmIdentifier
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria, ResidentKeyRequirement,
    UserVerificationRequirement, PublicKeyCredentialDescriptor,
    AuthenticatorAttachment,
)

from core import (
    account_disabled,
    db, new_id, now_iso, audit, hash_password, verify_password,
    create_staff_token, create_customer_token, decode_token,
)


router = APIRouter()

UserType = Literal["staff", "customer", "partner"]
_VALID_USER_TYPES = {"staff", "customer", "partner"}


# ═════════════════════════════════════════════════════════════════════
# Helpers
# ═════════════════════════════════════════════════════════════════════
def _b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("utf-8").rstrip("=")


def _b64u_decode(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def _rp_id_and_origin(request: Request) -> tuple[str, str]:
    """Resolve RP ID + origin for WebAuthn ceremonies. Uses env override
    for production so a passkey created against `www.rescigo.in` keeps
    working even when the browser hits a preview host during testing.
    """
    origin = os.environ.get("WEBAUTHN_ORIGIN") or f"{request.url.scheme}://{request.url.hostname}"
    rp_id = os.environ.get("WEBAUTHN_RP_ID") or (request.url.hostname or "localhost")
    return rp_id, origin


async def _find_user(tid: str, user_type: str, identifier: str) -> Optional[dict]:
    """Look up a user by phone (staff), email (partner/customer), or id."""
    ident = (identifier or "").strip()
    if not ident:
        return None
    if user_type == "staff":
        q = {"tenant_id": tid, "$or": [{"phone": ident}, {"id": ident}]}
        return await db.field_staff.find_one(q, {"_id": 0})
    if user_type == "customer":
        q = {"tenant_id": tid, "$or": [{"phone": ident}, {"email": ident.lower()}, {"id": ident}]}
        return await db.customers.find_one(q, {"_id": 0})
    if user_type == "partner":
        q = {"tenant_id": tid, "$or": [{"email": ident.lower()}, {"id": ident}]}
        return await db.service_partners.find_one(q, {"_id": 0})
    return None


def _issue_token_for(user_type: str, user: dict, device_id: str) -> str:
    """Mint the correct JWT based on user_type. Reuses existing token
    helpers so the token surface stays identical to the OTP/password
    flows (client can just drop-in replace)."""
    tid = user["tenant_id"]
    if account_disabled("customer" if user_type == "customer" else "staff", user):
        raise HTTPException(403, "Account disabled — contact your administrator")
    if user_type == "staff":
        return create_staff_token(user["id"], user.get("phone", ""), tid, device_id)
    if user_type == "customer":
        return create_customer_token(user["id"], user.get("phone", ""), tid)
    if user_type == "partner":
        # Partners use their existing token minted via service_partners_routes.
        # Duplicate the shape so the token verifier accepts it.
        import jwt
        from core import JWT_ALGORITHM, _secret
        payload = {
            "sub": user["id"],
            "email": user.get("email", ""),
            "tenant_id": tid,
            "type": "partner",
            "exp": datetime.now(timezone.utc) + timedelta(hours=8),
        }
        return jwt.encode(payload, _secret(), algorithm=JWT_ALGORITHM)
    raise HTTPException(400, "Unknown user_type")


async def _current_user_from_token(request: Request) -> tuple[str, dict]:
    """Extract (user_type, user_doc) from Authorization header."""
    auth = request.headers.get("Authorization", "")
    token = auth[7:] if auth.startswith("Bearer ") else None
    if not token:
        raise HTTPException(401, "Not authenticated")
    try:
        payload = decode_token(token)
    except Exception:
        raise HTTPException(401, "Invalid token")
    utype = payload.get("type")
    if utype == "staff":
        u = await db.field_staff.find_one({"id": payload["sub"]}, {"_id": 0})
        if not u:
            raise HTTPException(401, "Staff not found")
        return "staff", u
    if utype == "customer":
        u = await db.customers.find_one({"id": payload["sub"]}, {"_id": 0})
        if not u:
            raise HTTPException(401, "Customer not found")
        return "customer", u
    if utype == "partner":
        u = await db.service_partners.find_one({"id": payload["sub"]}, {"_id": 0})
        if not u:
            raise HTTPException(401, "Partner not found")
        return "partner", u
    raise HTTPException(401, "Unsupported token type")


# ═════════════════════════════════════════════════════════════════════
# Password login (staff · customer · partner)
# ═════════════════════════════════════════════════════════════════════
class PasswordLoginIn(BaseModel):
    user_type: UserType
    identifier: str  # phone (staff) OR email (partner/customer)
    password: str = Field(min_length=1)
    device_id: str = Field(default="", max_length=128)
    tenant_id: Optional[str] = None  # falls back to default rescigo tenant


DEFAULT_TENANT = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")


@router.post("/mobile-auth/password-login")
async def password_login(body: PasswordLoginIn):
    """Root login for all three portals. On success, returns a JWT that
    the client stores in sessionStorage. The user can then set a PIN or
    enrol a biometric credential for faster subsequent unlocks."""
    if body.user_type not in _VALID_USER_TYPES:
        raise HTTPException(400, "Invalid user_type")
    tid = body.tenant_id or DEFAULT_TENANT
    user = await _find_user(tid, body.user_type, body.identifier)
    if not user:
        raise HTTPException(401, "Invalid credentials")
    pwd_hash = user.get("password_hash")
    if not pwd_hash:
        raise HTTPException(
            401,
            {"code": "no_password_set",
             "message": "No password configured for this account. Use OTP/email login first, then set a password from your profile."},
        )
    if not verify_password(body.password, pwd_hash):
        raise HTTPException(401, "Invalid credentials")
    # Update last_login on the user doc
    coll = {"staff": db.field_staff, "customer": db.customers,
             "partner": db.service_partners}[body.user_type]
    await coll.update_one({"id": user["id"]},
                            {"$set": {"last_login_at": now_iso()}})
    token = _issue_token_for(body.user_type, user, body.device_id)
    await audit(tid, user["id"], f"mobile_auth.{body.user_type}.password_login",
                target=body.device_id or "")
    # Also compute device status so the UI can prompt the user to set a PIN
    dev = await db.user_devices.find_one(
        {"tenant_id": tid, "user_type": body.user_type,
         "user_id": user["id"], "device_id": body.device_id},
        {"_id": 0},
    ) if body.device_id else None
    return {
        "token": token,
        "user": {
            "id": user["id"], "name": user.get("name"),
            "email": user.get("email"), "phone": user.get("phone"),
            "role": user.get("role"),
        },
        "user_type": body.user_type,
        "device": {
            "has_pin": bool(dev and dev.get("pin_hash")),
            "has_biometric": bool(dev and dev.get("biometric_credential_id")),
        },
    }


# ═════════════════════════════════════════════════════════════════════
# Set / update password (authenticated)
# ═════════════════════════════════════════════════════════════════════
class SetPasswordIn(BaseModel):
    new_password: str = Field(min_length=6, max_length=128)
    current_password: Optional[str] = None


@router.post("/mobile-auth/password/set")
async def set_password(body: SetPasswordIn, request: Request):
    utype, user = await _current_user_from_token(request)
    existing_hash = user.get("password_hash")
    if existing_hash and body.current_password is not None:
        if not verify_password(body.current_password, existing_hash):
            raise HTTPException(400, "Current password is incorrect")
    coll = {"staff": db.field_staff, "customer": db.customers,
             "partner": db.service_partners}[utype]
    await coll.update_one({"id": user["id"]},
                            {"$set": {"password_hash": hash_password(body.new_password),
                                       "password_updated_at": now_iso()}})
    await audit(user["tenant_id"], user["id"], f"mobile_auth.{utype}.password_set")
    return {"success": True}


# ═════════════════════════════════════════════════════════════════════
# PIN quick-unlock
# ═════════════════════════════════════════════════════════════════════
_PIN_RE = re.compile(r"^\d{4}$")


class SetPinIn(BaseModel):
    device_id: str = Field(min_length=1, max_length=128)
    pin: str


@router.post("/mobile-auth/pin/set")
async def pin_set(body: SetPinIn, request: Request):
    if not _PIN_RE.match(body.pin):
        raise HTTPException(400, "PIN must be exactly 4 digits")
    utype, user = await _current_user_from_token(request)
    tid = user["tenant_id"]
    now = now_iso()
    await db.user_devices.update_one(
        {"tenant_id": tid, "user_type": utype, "user_id": user["id"],
         "device_id": body.device_id},
        {"$set": {"pin_hash": hash_password(body.pin),
                    "pin_updated_at": now,
                    # Clear any prior lockout — the new PIN starts fresh.
                    "pin_failed_attempts": 0,
                    "pin_locked_until": None,
                    "updated_at": now,
                    "last_used_at": now},
         "$setOnInsert": {"id": new_id(), "created_at": now}},
        upsert=True,
    )
    await audit(tid, user["id"], f"mobile_auth.{utype}.pin_set", target=body.device_id)
    return {"success": True}


class PinUnlockIn(BaseModel):
    user_type: UserType
    identifier: str
    device_id: str = Field(min_length=1, max_length=128)
    pin: str
    tenant_id: Optional[str] = None


@router.post("/mobile-auth/pin/unlock")
async def pin_unlock(body: PinUnlockIn):
    if not _PIN_RE.match(body.pin):
        raise HTTPException(400, "PIN must be exactly 4 digits")
    tid = body.tenant_id or DEFAULT_TENANT
    user = await _find_user(tid, body.user_type, body.identifier)
    if not user:
        raise HTTPException(401, "Invalid credentials")
    dev = await db.user_devices.find_one(
        {"tenant_id": tid, "user_type": body.user_type,
         "user_id": user["id"], "device_id": body.device_id},
        {"_id": 0},
    )
    if not dev or not dev.get("pin_hash"):
        raise HTTPException(400, {"code": "no_pin_set",
                                       "message": "No PIN set on this device"})
    # Simple per-device rate limit: 5 wrong attempts → lock 15 min
    attempts = dev.get("pin_failed_attempts") or 0
    locked_until = dev.get("pin_locked_until")
    now_dt = datetime.now(timezone.utc)
    if locked_until:
        try:
            lu = datetime.fromisoformat(locked_until.replace("Z", "+00:00"))
            if lu > now_dt:
                raise HTTPException(429, "Too many attempts. Try later.")
        except ValueError:
            pass
    if not verify_password(body.pin, dev["pin_hash"]):
        new_attempts = attempts + 1
        upd = {"pin_failed_attempts": new_attempts}
        if new_attempts >= 5:
            upd["pin_locked_until"] = (now_dt + timedelta(minutes=15)).isoformat()
            upd["pin_failed_attempts"] = 0
        await db.user_devices.update_one({"id": dev["id"]}, {"$set": upd})
        raise HTTPException(401, "Incorrect PIN")
    await db.user_devices.update_one(
        {"id": dev["id"]},
        {"$set": {"pin_failed_attempts": 0, "pin_locked_until": None,
                    "last_used_at": now_iso()}},
    )
    token = _issue_token_for(body.user_type, user, body.device_id)
    await audit(tid, user["id"], f"mobile_auth.{body.user_type}.pin_unlock",
                target=body.device_id)
    return {
        "token": token,
        "user": {"id": user["id"], "name": user.get("name"),
                   "email": user.get("email"), "phone": user.get("phone"),
                   "role": user.get("role")},
        "user_type": body.user_type,
    }


# ═════════════════════════════════════════════════════════════════════
# WebAuthn (biometric) — platform authenticator only
# ═════════════════════════════════════════════════════════════════════
_CHALLENGE_TTL = 300  # 5 min


async def _stash_challenge(tid: str, challenge: bytes, user_type: str,
                              user_id: str, device_id: str, kind: str) -> str:
    exp = datetime.now(timezone.utc) + timedelta(seconds=_CHALLENGE_TTL)
    doc = {
        "id": new_id(), "tenant_id": tid,
        "challenge": _b64u(challenge),
        "user_type": user_type, "user_id": user_id, "device_id": device_id,
        "kind": kind, "created_at": now_iso(), "expires_at": exp,
    }
    await db.webauthn_challenges.insert_one(doc)
    return doc["id"]


async def _pop_challenge(challenge_id: str, kind: str) -> dict:
    doc = await db.webauthn_challenges.find_one({"id": challenge_id, "kind": kind},
                                                          {"_id": 0})
    if not doc:
        raise HTTPException(400, "Challenge not found or already used")
    await db.webauthn_challenges.delete_one({"id": challenge_id})
    exp = doc.get("expires_at")
    if isinstance(exp, str):
        try: exp = datetime.fromisoformat(exp.replace("Z", "+00:00"))
        except Exception: exp = None
    if isinstance(exp, datetime):
        # BSON datetimes come back tz-naive (UTC); make them tz-aware
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp < datetime.now(timezone.utc):
            raise HTTPException(400, "Challenge expired — please try again")
    return doc


class BiometricRegisterInitIn(BaseModel):
    device_id: str = Field(min_length=1, max_length=128)


@router.post("/mobile-auth/biometric/register/challenge")
async def biometric_register_challenge(body: BiometricRegisterInitIn, request: Request):
    utype, user = await _current_user_from_token(request)
    rp_id, _origin = _rp_id_and_origin(request)
    opts = generate_registration_options(
        rp_id=rp_id,
        rp_name="Rescigo Health",
        user_id=user["id"].encode("utf-8"),
        user_name=user.get("email") or user.get("phone") or user["id"],
        user_display_name=user.get("name") or user.get("email") or user.get("phone") or "User",
        authenticator_selection=AuthenticatorSelectionCriteria(
            authenticator_attachment=AuthenticatorAttachment.PLATFORM,
            resident_key=ResidentKeyRequirement.PREFERRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        supported_pub_key_algs=[
            COSEAlgorithmIdentifier.ECDSA_SHA_256,
            COSEAlgorithmIdentifier.RSASSA_PKCS1_v1_5_SHA_256,
        ],
        timeout=60_000,
    )
    challenge_id = await _stash_challenge(
        user["tenant_id"], opts.challenge, utype, user["id"], body.device_id, "register",
    )
    return {"challenge_id": challenge_id, "options": options_to_json(opts)}


class BiometricRegisterVerifyIn(BaseModel):
    challenge_id: str
    credential: dict  # raw response from @simplewebauthn/browser
    device_id: str = Field(min_length=1, max_length=128)


@router.post("/mobile-auth/biometric/register/verify")
async def biometric_register_verify(body: BiometricRegisterVerifyIn, request: Request):
    utype, user = await _current_user_from_token(request)
    doc = await _pop_challenge(body.challenge_id, "register")
    if doc["user_id"] != user["id"] or doc["user_type"] != utype:
        raise HTTPException(400, "Challenge / user mismatch")
    rp_id, origin = _rp_id_and_origin(request)
    try:
        result = verify_registration_response(
            credential=body.credential,
            expected_challenge=_b64u_decode(doc["challenge"]),
            expected_rp_id=rp_id,
            expected_origin=origin,
            require_user_verification=True,
        )
    except Exception as e:
        raise HTTPException(400, f"WebAuthn registration failed: {e}")
    now = now_iso()
    await db.user_devices.update_one(
        {"tenant_id": user["tenant_id"], "user_type": utype,
         "user_id": user["id"], "device_id": body.device_id},
        {"$set": {
            "biometric_credential_id": _b64u(result.credential_id),
            "biometric_public_key": _b64u(result.credential_public_key),
            "biometric_sign_count": int(result.sign_count or 0),
            "biometric_enrolled_at": now,
            "updated_at": now, "last_used_at": now,
        },
         "$setOnInsert": {"id": new_id(), "created_at": now}},
        upsert=True,
    )
    await audit(user["tenant_id"], user["id"],
                 f"mobile_auth.{utype}.biometric_register", target=body.device_id)
    return {"success": True}


class BiometricUnlockInitIn(BaseModel):
    user_type: UserType
    identifier: str
    device_id: str = Field(min_length=1, max_length=128)
    tenant_id: Optional[str] = None


@router.post("/mobile-auth/biometric/unlock/challenge")
async def biometric_unlock_challenge(body: BiometricUnlockInitIn, request: Request):
    tid = body.tenant_id or DEFAULT_TENANT
    user = await _find_user(tid, body.user_type, body.identifier)
    if not user:
        raise HTTPException(404, "User not found")
    dev = await db.user_devices.find_one(
        {"tenant_id": tid, "user_type": body.user_type,
         "user_id": user["id"], "device_id": body.device_id},
        {"_id": 0},
    )
    if not dev or not dev.get("biometric_credential_id"):
        raise HTTPException(400, {"code": "no_biometric",
                                       "message": "No biometric enrolled for this device"})
    rp_id, _origin = _rp_id_and_origin(request)
    opts = generate_authentication_options(
        rp_id=rp_id,
        allow_credentials=[PublicKeyCredentialDescriptor(
            id=_b64u_decode(dev["biometric_credential_id"]),
        )],
        user_verification=UserVerificationRequirement.REQUIRED,
        timeout=60_000,
    )
    challenge_id = await _stash_challenge(
        tid, opts.challenge, body.user_type, user["id"], body.device_id, "assert",
    )
    return {"challenge_id": challenge_id, "options": options_to_json(opts)}


class BiometricUnlockVerifyIn(BaseModel):
    challenge_id: str
    credential: dict
    user_type: UserType
    identifier: str
    device_id: str = Field(min_length=1, max_length=128)
    tenant_id: Optional[str] = None


@router.post("/mobile-auth/biometric/unlock/verify")
async def biometric_unlock_verify(body: BiometricUnlockVerifyIn, request: Request):
    tid = body.tenant_id or DEFAULT_TENANT
    doc = await _pop_challenge(body.challenge_id, "assert")
    user = await _find_user(tid, body.user_type, body.identifier)
    if not user or user["id"] != doc["user_id"]:
        raise HTTPException(401, "Invalid credentials")
    dev = await db.user_devices.find_one(
        {"tenant_id": tid, "user_type": body.user_type,
         "user_id": user["id"], "device_id": body.device_id},
        {"_id": 0},
    )
    if not dev or not dev.get("biometric_credential_id"):
        raise HTTPException(400, "No biometric enrolled")
    rp_id, origin = _rp_id_and_origin(request)
    try:
        result = verify_authentication_response(
            credential=body.credential,
            expected_challenge=_b64u_decode(doc["challenge"]),
            expected_rp_id=rp_id,
            expected_origin=origin,
            credential_public_key=_b64u_decode(dev["biometric_public_key"]),
            credential_current_sign_count=int(dev.get("biometric_sign_count") or 0),
            require_user_verification=True,
        )
    except Exception as e:
        raise HTTPException(401, f"Biometric verification failed: {e}")
    await db.user_devices.update_one(
        {"id": dev["id"]},
        {"$set": {"biometric_sign_count": int(result.new_sign_count or 0),
                    "last_used_at": now_iso()}},
    )
    token = _issue_token_for(body.user_type, user, body.device_id)
    await audit(tid, user["id"], f"mobile_auth.{body.user_type}.biometric_unlock",
                target=body.device_id)
    return {
        "token": token,
        "user": {"id": user["id"], "name": user.get("name"),
                   "email": user.get("email"), "phone": user.get("phone"),
                   "role": user.get("role")},
        "user_type": body.user_type,
    }


# ═════════════════════════════════════════════════════════════════════
# Device status probe (for the login UI to render the right unlock ways)
# ═════════════════════════════════════════════════════════════════════
class DeviceStatusIn(BaseModel):
    user_type: UserType
    identifier: str
    device_id: str = Field(min_length=1, max_length=128)
    tenant_id: Optional[str] = None


@router.post("/mobile-auth/device/status")
async def device_status(body: DeviceStatusIn):
    tid = body.tenant_id or DEFAULT_TENANT
    user = await _find_user(tid, body.user_type, body.identifier)
    if not user:
        # Purposely non-leaky — same shape regardless of user existence
        return {"user_exists": False, "has_password": False,
                "has_pin": False, "has_biometric": False}
    dev = await db.user_devices.find_one(
        {"tenant_id": tid, "user_type": body.user_type,
         "user_id": user["id"], "device_id": body.device_id},
        {"_id": 0, "pin_hash": 1, "biometric_credential_id": 1},
    )
    return {
        "user_exists": True,
        "has_password": bool(user.get("password_hash")),
        "has_pin": bool(dev and dev.get("pin_hash")),
        "has_biometric": bool(dev and dev.get("biometric_credential_id")),
    }


# ═════════════════════════════════════════════════════════════════════
# Logout (best-effort — server-side "invalidate" is a no-op since we use
# short-lived JWTs in sessionStorage; endpoint exists so the client can
# emit an audit trail).
# ═════════════════════════════════════════════════════════════════════
@router.post("/mobile-auth/logout")
async def logout(request: Request):
    try:
        utype, user = await _current_user_from_token(request)
        await audit(user["tenant_id"], user["id"], f"mobile_auth.{utype}.logout")
    except Exception:
        pass
    return {"success": True}


# ═════════════════════════════════════════════════════════════════════
# GET /mobile-auth/me  — whoami for any of the three token types
# ═════════════════════════════════════════════════════════════════════
@router.get("/mobile-auth/me")
async def me(request: Request):
    utype, user = await _current_user_from_token(request)
    return {
        "user_type": utype,
        "user": {"id": user["id"], "name": user.get("name"),
                   "email": user.get("email"), "phone": user.get("phone"),
                   "role": user.get("role"), "tenant_id": user["tenant_id"]},
    }
