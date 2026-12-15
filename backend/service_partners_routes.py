"""Service Partners Module (Phase 1 of the integrated ecosystem).

Manages partners for Retail / Health / Delivery services — the foundation
on which the multi-vendor commerce, rental, health-booking, and delivery
modules will hang. Out of scope here:
  • catalog (Phase 3)  • bookings (Phase 5)  • billing rollup (Phase 6)

Two collections:
  • service_partners       — one document per partner business
  • service_partner_users  — login credentials (1+ per partner)

Auth model mirrors the existing admin pattern:
  POST /api/service-partners/login           → returns challenge_id, emails OTP
  POST /api/service-partners/login/verify    → returns JWT
JWT `type` is "service_partner" so it can't be confused with admin tokens.
"""
import re
import logging
import secrets
from datetime import datetime, timezone, timedelta
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, Request, Header
from pydantic import BaseModel, EmailStr, Field
import jwt

from core import (
    db, new_id, now_iso, audit, hash_password, verify_password,
    require_roles, get_current_user, _secret as _jwt_secret,
    JWT_ALGORITHM, ACCESS_TOKEN_MINUTES,
)

logger = logging.getLogger("service_partners")

admin_router = APIRouter(prefix="/admin/service-partners",
                          tags=["service-partners-admin"])
partner_router = APIRouter(prefix="/service-partners",
                            tags=["service-partners"])

ADMIN_DEP = require_roles("superadmin", "admin")

# OTP config — match the admin auth surface
OTP_LENGTH = 8
OTP_TTL_MINUTES = 10
OTP_MAX_ATTEMPTS = 5

# ---------- Taxonomy ----------
CATEGORIES = {"retail", "health", "delivery"}
SUBCATEGORIES = {
    # Retail
    "pharmacy", "equipment_sale", "equipment_rental", "biohazard_store",
    # Health
    "doctor", "lab", "ambulance", "home_nursing", "home_diagnosis",
    # Delivery
    "medicine_delivery", "rental_delivery", "transport_logistics",
}
CATEGORY_OF_SUB = {
    "pharmacy": "retail", "equipment_sale": "retail",
    "equipment_rental": "retail", "biohazard_store": "retail",
    "doctor": "health", "lab": "health", "ambulance": "health",
    "home_nursing": "health", "home_diagnosis": "health",
    "medicine_delivery": "delivery", "rental_delivery": "delivery",
    "transport_logistics": "delivery",
}
SERVICE_MODES = {"on_premise", "doorstep", "both"}


# ============================================================
# Models
# ============================================================
class PartnerCreate(BaseModel):
    # Basic
    name: str = Field(..., min_length=2, max_length=120)
    business_name: Optional[str] = None
    phone: str = Field(..., min_length=8, max_length=20)
    email: EmailStr
    gst_no: Optional[str] = None
    address: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    # Taxonomy
    category: str
    subcategory: str
    # Operational
    service_radius_km: float = Field(default=10, ge=0, le=500)
    service_mode: str = "both"          # on_premise / doorstep / both
    appointment_slot_minutes: int = 30
    commission_pct: float = Field(default=10.0, ge=0, le=100)
    hours_open: Optional[str] = None    # "09:00"
    hours_close: Optional[str] = None   # "21:00"
    days_open: List[str] = Field(default_factory=list)  # ["mon","tue",...]
    # Account
    subscription_plan_id: Optional[str] = None
    # Delivery / doorstep pricing (Feb 2026)
    delivery_rate_per_km: Optional[float] = Field(default=30.0, ge=0, le=500)
    min_order_amount: Optional[float] = Field(default=500.0, ge=0)
    convenience_charge: Optional[float] = Field(default=100.0, ge=0)
    # Ambulance-specific (Feb 2026)
    attached_hospital_ids: Optional[List[str]] = None
    any_hospital: Optional[bool] = False
    vehicle_class: Optional[str] = None   # e.g. BLS / ALS / ACLS / Air Ambulance
    equipment_list: Optional[List[str]] = None
    # Iter 264 — customer card highlights
    home_delivery: Optional[bool] = None
    delivery_time_text: Optional[str] = Field(default=None, max_length=40)
    offer_text: Optional[str] = Field(default=None, max_length=80)
    highlight_text: Optional[str] = Field(default=None, max_length=80)
    branding_mode: str = Field(default="co_brand", pattern="^(co_brand|partner_footer)$")
    # Initial login user
    admin_login_email: Optional[EmailStr] = None  # default = partner email
    admin_login_name: Optional[str] = None


class PartnerUpdate(BaseModel):
    branding_mode: Optional[str] = Field(default=None, pattern="^(co_brand|partner_footer)$")
    name: Optional[str] = None
    business_name: Optional[str] = None
    phone: Optional[str] = None
    gst_no: Optional[str] = None
    address: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    service_radius_km: Optional[float] = None
    service_mode: Optional[str] = None
    appointment_slot_minutes: Optional[int] = None
    commission_pct: Optional[float] = None
    hours_open: Optional[str] = None
    hours_close: Optional[str] = None
    days_open: Optional[List[str]] = None
    subscription_plan_id: Optional[str] = None
    is_active: Optional[bool] = None
    force_logout: Optional[bool] = None
    delivery_rate_per_km: Optional[float] = Field(default=None, ge=0, le=500)
    min_order_amount: Optional[float] = Field(default=None, ge=0)
    convenience_charge: Optional[float] = Field(default=None, ge=0)
    attached_hospital_ids: Optional[List[str]] = None
    any_hospital: Optional[bool] = None
    vehicle_class: Optional[str] = None
    equipment_list: Optional[List[str]] = None
    # Iter 264 — customer card highlights
    home_delivery: Optional[bool] = None
    delivery_time_text: Optional[str] = Field(default=None, max_length=40)
    offer_text: Optional[str] = Field(default=None, max_length=80)
    highlight_text: Optional[str] = Field(default=None, max_length=80)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class VerifyOtpIn(BaseModel):
    challenge_id: str
    otp: str


# ============================================================
# Helpers
# ============================================================
def _validate_taxonomy(category: str, subcategory: str):
    if category not in CATEGORIES:
        raise HTTPException(400, f"category must be one of {sorted(CATEGORIES)}")
    if subcategory not in SUBCATEGORIES:
        raise HTTPException(400,
                              f"subcategory must be one of {sorted(SUBCATEGORIES)}")
    if CATEGORY_OF_SUB[subcategory] != category:
        raise HTTPException(400,
            f"subcategory '{subcategory}' belongs to "
            f"'{CATEGORY_OF_SUB[subcategory]}', not '{category}'")


def _gen_temp_password(n: int = 14) -> str:
    """User-friendly temporary password — generated server side. The plain
    value is returned ONCE on the create response so an admin can hand it
    over; the DB only stores the bcrypt hash."""
    alphabet = "ABCDEFGHJKMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"
    return "".join(secrets.choice(alphabet) for _ in range(n))


def _gen_otp() -> str:
    return "".join(secrets.choice("0123456789") for _ in range(OTP_LENGTH))


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() if fwd else (
        request.client.host if request.client else "")


def _public_partner(p: dict) -> dict:
    """Strip sensitive fields before returning a partner record."""
    return {k: v for k, v in p.items() if k not in ("_id",)}


STAY_LOGGED_IN_DAYS = 30


def create_service_partner_token(user_id: str, partner_id: str,
                                   email: str, tenant_id: str, force_logout: bool = True) -> str:
    payload = {
        "sub": user_id,
        "partner_id": partner_id,
        "email": email,
        "tenant_id": tenant_id,
        "type": "service_partner",
        "exp": datetime.now(timezone.utc)
                + (timedelta(minutes=ACCESS_TOKEN_MINUTES) if force_logout else timedelta(days=STAY_LOGGED_IN_DAYS)),
    }
    if not force_logout:
        payload["long"] = True
    return jwt.encode(payload, _jwt_secret(), algorithm=JWT_ALGORITHM)


async def get_current_partner(request: Request, authorization: str = Header(default="")) -> dict:
    """JWT dep for partner-scoped routes. Returns {user, partner}."""
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "Not authenticated")
    token = authorization[7:]
    try:
        payload = jwt.decode(token, _jwt_secret(), algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Invalid token")
    if payload.get("type") != "service_partner":
        raise HTTPException(401, "Invalid token type")
    pu = await db.service_partner_users.find_one(
        {"id": payload["sub"], "is_active": {"$ne": False}},
        {"_id": 0, "password_hash": 0},
    )
    if not pu:
        raise HTTPException(401, "Partner user not found")
    partner = await db.service_partners.find_one(
        {"id": pu["partner_id"]}, {"_id": 0},
    )
    if not partner:
        raise HTTPException(401, "Partner not found")
    if not partner.get("is_active", True):
        raise HTTPException(403, "Partner deactivated")
    if partner.get("force_logout") and payload.get("long"):
        raise HTTPException(401, "Session ended by admin — please log in again")
    if pu.get("must_change_password") and not request.url.path.endswith(("/service-partners/me", "/service-partners/me/change-password")):
        raise HTTPException(403, "PASSWORD_CHANGE_REQUIRED: Set a new password to continue")
    return {"user": pu, "partner": partner}


# ============================================================
# Admin routes (superadmin/admin only)
# ============================================================
@admin_router.get("")
async def admin_list_partners(category: Optional[str] = None,
                                subcategory: Optional[str] = None,
                                is_active: Optional[bool] = None,
                                q: Optional[str] = None,
                                user: dict = Depends(ADMIN_DEP)):
    q_doc: dict = {"tenant_id": user["tenant_id"]}
    if category:
        q_doc["category"] = category
    if subcategory:
        q_doc["subcategory"] = subcategory
    if is_active is not None:
        q_doc["is_active"] = is_active
    if q:
        q_doc["$or"] = [
            {"name": {"$regex": re.escape(q), "$options": "i"}},
            {"business_name": {"$regex": re.escape(q), "$options": "i"}},
            {"email": {"$regex": re.escape(q), "$options": "i"}},
            {"phone": {"$regex": re.escape(q), "$options": "i"}},
        ]
    rows = await db.service_partners.find(
        q_doc, {"_id": 0}).sort("created_at", -1).to_list(2000)
    # Group counts for quick header tiles
    stats = {"total": len(rows),
              "active": sum(1 for r in rows if r.get("is_active", True)),
              "by_category": {}}
    for r in rows:
        c = r.get("category", "?")
        stats["by_category"][c] = stats["by_category"].get(c, 0) + 1
    return {"partners": rows, "stats": stats}


@admin_router.get("/taxonomy")
async def admin_taxonomy(user: dict = Depends(ADMIN_DEP)):
    """Returns the canonical category/subcategory map for UI dropdowns."""
    out: dict = {}
    for sub, cat in CATEGORY_OF_SUB.items():
        out.setdefault(cat, []).append(sub)
    return {"categories": sorted(CATEGORIES),
            "subcategories": sorted(SUBCATEGORIES),
            "category_of": CATEGORY_OF_SUB,
            "by_category": out,
            "service_modes": sorted(SERVICE_MODES)}


@admin_router.post("")
async def admin_create_partner(body: PartnerCreate,
                                request: Request,
                                user: dict = Depends(ADMIN_DEP)):
    _validate_taxonomy(body.category, body.subcategory)
    if body.service_mode not in SERVICE_MODES:
        raise HTTPException(400, "service_mode invalid")
    # Uniqueness: email per tenant
    if await db.service_partners.find_one(
        {"tenant_id": user["tenant_id"], "email": body.email.lower()}
    ):
        raise HTTPException(409, "A partner with this email already exists")

    partner_id = new_id()
    partner_doc = {
        "id": partner_id,
        "tenant_id": user["tenant_id"],
        "name": body.name.strip(),
        "business_name": (body.business_name or "").strip() or None,
        "phone": body.phone.strip(),
        "email": body.email.lower(),
        "gst_no": (body.gst_no or "").strip() or None,
        "address": body.address,
        "lat": body.lat, "lng": body.lng,
        "category": body.category,
        "subcategory": body.subcategory,
        "service_radius_km": body.service_radius_km,
        "service_mode": body.service_mode,
        "appointment_slot_minutes": body.appointment_slot_minutes,
        "commission_pct": body.commission_pct,
        "hours_open": body.hours_open,
        "hours_close": body.hours_close,
        "days_open": body.days_open,
        "subscription_plan_id": body.subscription_plan_id,
        "branding_mode": body.branding_mode,
        "delivery_rate_per_km": body.delivery_rate_per_km if body.delivery_rate_per_km is not None else 30.0,
        "min_order_amount": body.min_order_amount if body.min_order_amount is not None else 500.0,
        "convenience_charge": body.convenience_charge if body.convenience_charge is not None else 100.0,
        "attached_hospital_ids": body.attached_hospital_ids or [],
        "any_hospital": bool(body.any_hospital),
        "vehicle_class": body.vehicle_class,
        "equipment_list": body.equipment_list or [],
        "home_delivery": bool(body.home_delivery),
        "delivery_time_text": body.delivery_time_text,
        "offer_text": body.offer_text,
        "highlight_text": body.highlight_text,
        "is_active": True,
        "created_at": now_iso(),
        "created_by": user["id"],
        "updated_at": now_iso(),
    }
    await db.service_partners.insert_one(partner_doc)
    partner_doc.pop("_id", None)  # mongo mutates input — strip before return

    # Seed an initial login user with a temp password. Plain password is
    # returned in this response (and only this response) so the operator
    # can hand it over to the partner.
    login_email = (body.admin_login_email or body.email).lower()
    temp_pwd = _gen_temp_password()
    pu_id = new_id()
    await db.service_partner_users.insert_one({
        "id": pu_id,
        "partner_id": partner_id,
        "tenant_id": user["tenant_id"],
        "email": login_email,
        "name": body.admin_login_name or body.name,
        "password_hash": hash_password(temp_pwd),
        "must_change_password": False,
        "is_active": True,
        "created_at": now_iso(),
        "created_by": user["id"],
    })
    await audit(user["tenant_id"], user["id"], "service_partner.create",
                partner_id,
                meta={"category": body.category,
                       "subcategory": body.subcategory,
                       "login_email": login_email},
                ip=_client_ip(request))
    return {"partner": partner_doc,
             "initial_login": {"email": login_email,
                                 "temporary_password": temp_pwd}}


@admin_router.get("/{pid}")
async def admin_get_partner(pid: str, user: dict = Depends(ADMIN_DEP)):
    p = await db.service_partners.find_one(
        {"id": pid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not p:
        raise HTTPException(404, "Partner not found")
    users = await db.service_partner_users.find(
        {"partner_id": pid},
        {"_id": 0, "password_hash": 0},
    ).to_list(50)
    return {"partner": p, "users": users}


@admin_router.put("/{pid}")
async def admin_update_partner(pid: str, body: PartnerUpdate,
                                 request: Request,
                                 user: dict = Depends(ADMIN_DEP)):
    p = await db.service_partners.find_one(
        {"id": pid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not p:
        raise HTTPException(404, "Partner not found")
    patch = {k: v for k, v in body.model_dump(exclude_unset=True).items()
              if v is not None}
    if "service_mode" in patch and patch["service_mode"] not in SERVICE_MODES:
        raise HTTPException(400, "service_mode invalid")
    patch["updated_at"] = now_iso()
    await db.service_partners.update_one({"id": pid}, {"$set": patch})
    await audit(user["tenant_id"], user["id"], "service_partner.update",
                pid, meta={"fields": list(patch.keys())},
                ip=_client_ip(request))
    fresh = await db.service_partners.find_one({"id": pid}, {"_id": 0})
    return fresh


@admin_router.post("/{pid}/reset-password")
async def admin_reset_partner_password(pid: str, request: Request,
                                          user: dict = Depends(ADMIN_DEP)):
    """Generates a fresh temp password for the partner's PRIMARY login user
    (the first one ever created for this partner). Returns the plain
    password ONCE so the admin can hand it over."""
    p = await db.service_partners.find_one(
        {"id": pid, "tenant_id": user["tenant_id"]}, {"_id": 0, "id": 1},
    )
    if not p:
        raise HTTPException(404, "Partner not found")
    pu = await db.service_partner_users.find_one(
        {"partner_id": pid}, sort=[("created_at", 1)],
    )
    if not pu:
        raise HTTPException(404, "No login user — recreate partner")
    new_pwd = _gen_temp_password()
    await db.service_partner_users.update_one(
        {"id": pu["id"]},
        {"$set": {"password_hash": hash_password(new_pwd),
                   "must_change_password": True,
                   "password_reset_at": now_iso()}},
    )
    await audit(user["tenant_id"], user["id"],
                "service_partner.reset_password", pid,
                meta={"login_email": pu["email"]}, ip=_client_ip(request))
    return {"email": pu["email"], "temporary_password": new_pwd}


# ============================================================
# Partner public auth (no admin auth) — login + OTP verify
# ============================================================
@partner_router.post("/login")
async def partner_login(body: LoginIn, request: Request):
    email = body.email.lower().strip()
    pu = await db.service_partner_users.find_one({"email": email})
    if not pu or not verify_password(body.password,
                                       pu.get("password_hash", "")):
        # Constant-ish response shape; do NOT leak which side failed
        raise HTTPException(401, "Invalid email or password")
    if not pu.get("is_active", True):
        raise HTTPException(403, "Account deactivated")
    partner = await db.service_partners.find_one({"id": pu["partner_id"]})
    if not partner or not partner.get("is_active", True):
        raise HTTPException(403, "Partner deactivated — contact administrator")

    # Always require OTP (matches default "2FA on" admin posture)
    challenge_id = new_id()
    otp = _gen_otp()
    await db.service_partner_login_otps.insert_one({
        "id": challenge_id,
        "partner_user_id": pu["id"],
        "partner_id": partner["id"],
        "tenant_id": pu["tenant_id"],
        "email": email,
        "otp_hash": hash_password(otp),
        "expires_at": (datetime.now(timezone.utc)
                        + timedelta(minutes=OTP_TTL_MINUTES)).isoformat(),
        "attempts": 0,
        "consumed": False,
        "ip": _client_ip(request),
        "created_at": now_iso(),
    })
    # Best-effort email
    try:
        from email_service import send_email, render_login_otp_html
        html = render_login_otp_html(
            name=pu.get("name") or email, otp=otp,
            expires_in_minutes=OTP_TTL_MINUTES,
            ip=_client_ip(request),
            user_agent=request.headers.get("user-agent", ""),
        )
        await send_email(
            to=email,
            subject=f"Rescigo Partner · {otp[:4]} {otp[4:]} verification code",
            html=html, template_kind="service_partner_login_otp",
            tenant_id=pu["tenant_id"],
            related_id=partner["id"], related_kind="service_partner",
            tags=[{"name": "kind", "value": "service_partner_login_otp"}],
        )
    except Exception:  # noqa: BLE001
        logger.exception("partner OTP email send failed")
    await audit(pu["tenant_id"], pu["id"],
                "service_partner.login.otp_issued",
                partner["id"], ip=_client_ip(request))
    return {"requires_otp": True, "challenge_id": challenge_id,
             "email": email, "ttl_seconds": OTP_TTL_MINUTES * 60}


@partner_router.post("/login/verify-otp")
async def partner_login_verify(body: VerifyOtpIn, request: Request):
    ch = await db.service_partner_login_otps.find_one(
        {"id": body.challenge_id}, {"_id": 0},
    )
    if not ch:
        raise HTTPException(404, "Invalid or expired challenge")
    if ch.get("consumed"):
        raise HTTPException(400, "Code already used — please log in again")
    if datetime.fromisoformat(ch["expires_at"]) <= datetime.now(timezone.utc):
        raise HTTPException(400, "Code expired — please log in again")
    if ch.get("attempts", 0) >= OTP_MAX_ATTEMPTS:
        await db.service_partner_login_otps.update_one(
            {"id": body.challenge_id}, {"$set": {"consumed": True}})
        raise HTTPException(429, "Too many attempts — please log in again")
    if not verify_password(body.otp.strip(), ch["otp_hash"]):
        await db.service_partner_login_otps.update_one(
            {"id": body.challenge_id}, {"$inc": {"attempts": 1}})
        raise HTTPException(401, "Incorrect code")
    # Success
    pu = await db.service_partner_users.find_one(
        {"id": ch["partner_user_id"]}, {"_id": 0, "password_hash": 0},
    )
    if not pu:
        raise HTTPException(404, "Partner user not found")
    partner = await db.service_partners.find_one(
        {"id": pu["partner_id"]}, {"_id": 0},
    )
    await db.service_partner_login_otps.update_one(
        {"id": body.challenge_id},
        {"$set": {"consumed": True, "verified_at": now_iso()}},
    )
    await db.service_partner_users.update_one(
        {"id": pu["id"]}, {"$set": {"last_login_at": now_iso()}},
    )
    token = create_service_partner_token(
        pu["id"], partner["id"], pu["email"], pu["tenant_id"], bool(partner.get("force_logout")),
    )
    await audit(pu["tenant_id"], pu["id"],
                "service_partner.login.otp_verified", partner["id"],
                ip=_client_ip(request))
    return {"access_token": token, "user": pu,
             "partner": _public_partner(partner),
             "must_change_password": bool(pu.get("must_change_password"))}


# ============================================================
# Partner-scoped routes
# ============================================================
@partner_router.get("/me")
async def partner_me(ctx: dict = Depends(get_current_partner)):
    return {"user": ctx["user"], "partner": _public_partner(ctx["partner"])}


@partner_router.get("/me/dashboard")
async def partner_dashboard(ctx: dict = Depends(get_current_partner)):
    """Phase 1 dashboard — stub KPIs. Real values land as commerce/booking
    modules go live in later phases."""
    partner = ctx["partner"]
    return {
        "partner": _public_partner(partner),
        "user": {"role": ctx["user"].get("role") or "owner", "name": ctx["user"].get("name")},
        "kpis": {
            "orders_today": 0,
            "orders_this_month": 0,
            "revenue_this_month": 0.0,
            "active_listings": 0,
            "open_appointments": 0,
            "pending_deliveries": 0,
        },
        "next_steps": [
            "Add your product or service catalog",
            "Confirm your operating hours and service radius",
            "Invite your team to access the partner portal",
        ],
    }


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=8, max_length=120)


@partner_router.post("/me/change-password")
async def partner_change_password(body: ChangePasswordIn,
                                     ctx: dict = Depends(get_current_partner)):
    pu_full = await db.service_partner_users.find_one(
        {"id": ctx["user"]["id"]})
    if not verify_password(body.current_password,
                            pu_full.get("password_hash", "")):
        raise HTTPException(401, "Current password is incorrect")
    await db.service_partner_users.update_one(
        {"id": pu_full["id"]},
        {"$set": {"password_hash": hash_password(body.new_password),
                   "must_change_password": False,
                   "password_changed_at": now_iso()}},
    )
    await audit(pu_full["tenant_id"], pu_full["id"],
                "service_partner.password_changed",
                ctx["partner"]["id"])
    return {"ok": True}


@partner_router.post("/me/session-refresh")
async def partner_session_refresh(ctx: dict = Depends(get_current_partner)):
    """Sliding session: partners with force-logout off stay signed in while they use the app."""
    p, pu = ctx["partner"], ctx["user"]
    if p.get("force_logout"):
        return {"access_token": None, "force_logout": True}
    return {"access_token": create_service_partner_token(pu["id"], p["id"], pu["email"], pu["tenant_id"], False), "force_logout": False}
