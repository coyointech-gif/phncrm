"""Training & Certification LMS — unified routes.

Public surface:
  POST /api/training/public/partner-inquiry       — partner interest form (→ CRM)
  GET  /api/training/public/course-catalog        — published courses for the audience chip
  GET  /api/training/public/verify/{cert_no}      — cert verification page payload

Trainee (email OTP auth → trainee_token):
  POST /api/training/auth/login-otp               — issue 8-digit OTP
  POST /api/training/auth/login-verify            — verify + issue trainee_token
  GET  /api/training/me                           — whoami
  GET  /api/training/me/courses                   — my enrollments
  POST /api/training/me/enroll/{course_id}        — enrol (creates enrollment + Razorpay order if paid)
  POST /api/training/me/enroll/{enr_id}/paid      — mark paid (call after Razorpay verify)
  GET  /api/training/me/course/{course_id}        — course detail with locked/unlocked modules
  POST /api/training/me/video/{video_id}/progress — update progress; auto-mark complete at 100%
  GET  /api/training/me/exam/{course_id}          — randomly pick 5 of 10 questions for display
  POST /api/training/me/exam/{course_id}/submit   — score + maybe issue certificate
  GET  /api/training/me/certificates              — my certificates
  GET  /api/training/certificate/{cert_no}.pdf    — public PDF (cert_no is the auth)

Admin:
  /api/admin/training/categories          (CRUD)
  /api/admin/training/courses             (CRUD + publish)
  /api/admin/training/modules             (CRUD, nested under course)
  /api/admin/training/videos              (CRUD, nested under module)
  /api/admin/training/exam/{course_id}    (GET/PUT — 10-question bank)
  /api/admin/training/cert-design         (GET/PUT — per tenant)
  /api/admin/training/partners            (list + approve/reject)
  /api/admin/training/progress            (all enrollments overview)

Role/Audience matrix for enrolment eligibility:
    customer       → categories with audience in {customer}
    staff          → {customer, staff}
    govt           → {customer, govt, official}
"""
from __future__ import annotations

import logging
import os
import random
import re
import secrets
from datetime import datetime, timezone, timedelta
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Header
from pydantic import BaseModel, EmailStr

from core import (
    db, audit, new_id, now_iso, hash_password, verify_password,
    get_current_user, require_roles,  # noqa: F401
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW,
)
import jwt

JWT_ALGORITHM = "HS256"

def _jwt_secret() -> str:
    return os.environ["JWT_SECRET"]

logger = logging.getLogger("training")

public_router = APIRouter(prefix="/training", tags=["training"])
admin_router = APIRouter(prefix="/admin/training", tags=["training-admin"])

# -----------------------------------------------------------------------------
# Configuration & constants
# -----------------------------------------------------------------------------
TRAINEE_TOKEN_TTL_HOURS = 8
OTP_LENGTH = 8
OTP_TTL_MINUTES = 10
OTP_MAX_ATTEMPTS = 5

VALID_AUDIENCES = ("customer", "staff", "official", "govt")
USER_TYPE_TO_AUDIENCES = {
    "customer": {"customer"},
    "staff":    {"customer", "staff"},
    "govt":     {"customer", "govt", "official"},
}

ADMIN_FINANCE_ROLES = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
                       ROLE_OFFICE, ROLE_OFFICE_NEW)


# -----------------------------------------------------------------------------
# Pydantic models
# -----------------------------------------------------------------------------
class CategoryIn(BaseModel):
    name: str
    slug: Optional[str] = None
    audience: str
    description: Optional[str] = None
    order: int = 0
    is_active: bool = True


class CourseIn(BaseModel):
    category_id: str
    name: str
    description: Optional[str] = None
    audience: str
    duration_minutes: int = 0
    is_paid: bool = False
    price_paise: int = 0  # 0 for free
    pass_threshold: int = 100  # % required to pass the exam — default 100
    order: int = 0
    status: str = "draft"  # draft | published
    cover_image_url: Optional[str] = None


class ModuleIn(BaseModel):
    course_id: str
    name: str
    description: Optional[str] = None
    order: int = 0


class VideoIn(BaseModel):
    module_id: str
    title: str
    youtube_id: str  # 11-char YouTube video ID — accepts full URLs and strips them
    duration_seconds: int = 0
    order: int = 0


class ExamQuestion(BaseModel):
    question: str
    options: list[str]  # exactly 4
    correct_index: int  # 0..3


class ExamIn(BaseModel):
    questions: list[ExamQuestion]
    display_count: int = 5
    retake_allowed: bool = True


class CertDesignIn(BaseModel):
    brand_logo_url: Optional[str] = None
    authority_seal_url: Optional[str] = None
    partner_logo_1_url: Optional[str] = None
    partner_logo_2_url: Optional[str] = None
    signature_image_url: Optional[str] = None
    signature_name: Optional[str] = None
    signature_title: Optional[str] = None
    issuing_authority: Optional[str] = None
    accreditation_subtitle: Optional[str] = None
    numbering_format: Optional[str] = None     # e.g. "RSG-CERT-{YYYY}-{SEQ:06}"
    qr_verification_base: Optional[str] = None
    validity_period_years: int = 1
    title_customer: Optional[str] = None
    title_staff: Optional[str] = None
    title_govt: Optional[str] = None
    title_partner: Optional[str] = None
    title_franchise: Optional[str] = None
    primary_color: Optional[str] = None  # hex
    gold_accent_color: Optional[str] = None
    legal_statement: Optional[str] = None


class PartnerInquiryIn(BaseModel):
    name: str
    organization: str
    organization_type: str
    phone: str
    email: EmailStr
    region: Optional[str] = None
    interest_type: Optional[str] = None
    message: Optional[str] = None


class EnrollIn(BaseModel):
    pass  # currently just course path-param is enough; body reserved for future


class ProgressIn(BaseModel):
    watched_seconds: int
    completed: bool = False


class ExamSubmitIn(BaseModel):
    answers: dict[str, int]  # question_id -> selected option index


class TraineeLoginOtpIn(BaseModel):
    email: EmailStr
    user_type: str = "customer"  # customer | staff | govt


class TraineeLoginVerifyIn(BaseModel):
    challenge_id: str
    otp: str


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------
_YT_ID_RE = re.compile(r"(?:v=|youtu\.be/|/embed/|/shorts/)([A-Za-z0-9_-]{11})")


def _extract_youtube_id(s: str) -> str:
    s = s.strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", s):
        return s
    m = _YT_ID_RE.search(s)
    if m:
        return m.group(1)
    raise HTTPException(400, f"Not a valid YouTube URL or 11-char ID: {s!r}")


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s or f"cat-{new_id()[:6]}"


def _validate_audience(audience: str) -> None:
    if audience not in VALID_AUDIENCES:
        raise HTTPException(400, f"audience must be one of {VALID_AUDIENCES}")


def _tenant_of(user: dict) -> str:
    return user["tenant_id"]


def _serialize(doc: dict) -> dict:
    doc.pop("_id", None)
    return doc


# ---- Trainee auth ----
def _create_trainee_token(*, user_type: str, user_id: str, email: str,
                          tenant_id: str) -> str:
    payload = {
        "sub": user_id,
        "email": email,
        "tenant_id": tenant_id,
        "user_type": user_type,
        "scope": "trainee",
        "exp": datetime.now(timezone.utc)
               + timedelta(hours=TRAINEE_TOKEN_TTL_HOURS),
    }
    return jwt.encode(payload, _jwt_secret(), algorithm=JWT_ALGORITHM)


async def get_current_trainee(authorization: str = Header(default="")) -> dict:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Missing trainee token")
    token = authorization.split(" ", 1)[1].strip()
    try:
        payload = jwt.decode(token, _jwt_secret(), algorithms=[JWT_ALGORITHM])
    except Exception as e:  # noqa: BLE001
        raise HTTPException(401, f"Invalid token: {e}")
    if payload.get("scope") != "trainee":
        raise HTTPException(401, "Not a trainee token")
    return {
        "id": payload["sub"],
        "email": payload["email"],
        "tenant_id": payload["tenant_id"],
        "user_type": payload.get("user_type", "customer"),
    }


def _gen_numeric_otp(n: int = OTP_LENGTH) -> str:
    return "".join(secrets.choice("0123456789") for _ in range(n))


async def _resolve_trainee(tenant_id: str, user_type: str,
                           email: str) -> dict:
    """Look up the trainee user across the 3 origin collections; create a
    lightweight record in `training_users` if none exists so we have a stable id.
    """
    email = email.lower().strip()
    existing = await db.training_users.find_one(
        {"tenant_id": tenant_id, "email": email, "user_type": user_type},
        {"_id": 0},
    )
    if existing:
        return existing
    name = None
    if user_type == "customer":
        c = await db.customers.find_one({"email": email},
                                         {"_id": 0, "name": 1, "phone": 1})
        name = (c or {}).get("name")
    elif user_type in ("staff", "govt"):
        u = await db.users.find_one({"email": email, "tenant_id": tenant_id},
                                     {"_id": 0, "name": 1, "role": 1})
        name = (u or {}).get("name")
    doc = {
        "id": new_id(),
        "tenant_id": tenant_id,
        "email": email,
        "name": name or email.split("@")[0],
        "user_type": user_type,
        "created_at": now_iso(),
    }
    await db.training_users.insert_one(doc)
    doc.pop("_id", None)
    return doc


# ---- Certificate helpers ----
async def _next_certificate_no(tenant_id: str, fmt: str) -> str:
    """Generate a unique certificate_no using the pattern from cert design.
    Default fmt: RSG-CERT-{YYYY}-{SEQ:06}.
    """
    year = datetime.now(timezone.utc).year
    # Count existing for the year
    count = await db.certificates.count_documents({
        "tenant_id": tenant_id, "cert_year": year,
    })
    seq = count + 1
    pattern = fmt or "RSG-CERT-{YYYY}-{SEQ:06}"
    out = (pattern
           .replace("{YYYY}", str(year))
           .replace("{YY}", str(year)[-2:])
           .replace("{SEQ:06}", f"{seq:06d}")
           .replace("{SEQ:05}", f"{seq:05d}")
           .replace("{SEQ:04}", f"{seq:04d}")
           .replace("{SEQ}", str(seq)))
    # collision guard
    while await db.certificates.find_one({"tenant_id": tenant_id,
                                           "certificate_no": out}):
        seq += 1
        out = (pattern.replace("{YYYY}", str(year))
               .replace("{YY}", str(year)[-2:])
               .replace("{SEQ:06}", f"{seq:06d}")
               .replace("{SEQ:05}", f"{seq:05d}")
               .replace("{SEQ:04}", f"{seq:04d}")
               .replace("{SEQ}", str(seq)))
    return out


async def _get_cert_design(tenant_id: str) -> dict:
    doc = await db.certificate_designs.find_one({"tenant_id": tenant_id},
                                                  {"_id": 0})
    if not doc:
        return {
            "tenant_id": tenant_id,
            "issuing_authority": "Rescigo Health",
            "accreditation_subtitle": "CPCB-Compliant Biomedical Waste Partner",
            "numbering_format": "RSG-CERT-{YYYY}-{SEQ:06}",
            "qr_verification_base": os.environ.get(
                "PUBLIC_APP_URL", "https://rescigo.in") + "/verify/cert",
            "validity_period_years": 1,
            "title_customer": "CERTIFICATE OF TRAINING",
            "title_staff": "CERTIFICATE OF COMPLIANCE",
            "title_govt": "CERTIFICATE OF ACCREDITATION",
            "title_partner": "CERTIFICATE OF ACCREDITATION",
            "title_franchise": "CERTIFICATE OF AUTHORIZATION",
            "primary_color": "#0B2B66",
            "gold_accent_color": "#C9A227",
            "legal_statement": (
                "Issued under the Bio-Medical Waste Management Rules, 2016 "
                "as an official record of the holder's training and compliance."
            ),
        }
    return doc


async def _issue_certificate(*, tenant_id: str, cert_type: str,
                              recipient_name: str, recipient_email: Optional[str],
                              course_id: Optional[str], course_name: Optional[str],
                              enrollment_id: Optional[str],
                              issued_by_name: str = "",
                              partner_id: Optional[str] = None) -> dict:
    design = await _get_cert_design(tenant_id)
    cert_no = await _next_certificate_no(tenant_id,
                                          design.get("numbering_format") or "")
    valid_years = int(design.get("validity_period_years") or 1)
    issued_at = datetime.now(timezone.utc)
    valid_until = (issued_at + timedelta(days=365 * valid_years)).date().isoformat()
    verify_base = (design.get("qr_verification_base") or "").rstrip("/")
    verify_url = f"{verify_base}/{cert_no}" if verify_base else cert_no

    # Auto-attach partner_id if recipient is a registered partner user
    if not partner_id and recipient_email:
        pu = await db.training_partner_users.find_one(
            {"email": recipient_email.lower(), "tenant_id": tenant_id,
              "status": "active"},
            {"_id": 0, "partner_id": 1},
        )
        if pu:
            partner_id = pu["partner_id"]

    doc = {
        "id": new_id(),
        "tenant_id": tenant_id,
        "certificate_no": cert_no,
        "cert_year": issued_at.year,
        "cert_type": cert_type,
        "recipient_name": recipient_name,
        "recipient_email": recipient_email,
        "course_id": course_id,
        "course_name": course_name,
        "enrollment_id": enrollment_id,
        "partner_id": partner_id,
        "issued_at": issued_at.isoformat(),
        "valid_until": valid_until,
        "issued_by_name": issued_by_name,
        "verify_url": verify_url,
        "revoked": False,
        "created_at": now_iso(),
    }
    await db.certificates.insert_one(doc)
    _serialize(doc)
    return doc


# =============================================================================
# PUBLIC ROUTES
# =============================================================================
@public_router.post("/public/partner-inquiry")
async def submit_partner_inquiry(body: PartnerInquiryIn, request: Request):
    """Public form from /training/partner. Persists in `training_partner_inquiries`
    AND `leads` (CRM Contact Submissions) with lead_source=training_website."""
    tid = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
    partner_id = new_id()
    await db.training_partner_inquiries.insert_one({
        "id": partner_id,
        "tenant_id": tid,
        "name": body.name, "organization": body.organization,
        "organization_type": body.organization_type,
        "phone": body.phone, "email": body.email.lower(),
        "region": body.region, "interest_type": body.interest_type,
        "message": body.message, "status": "pending",
        "lead_source": "training_website",
        "created_at": now_iso(),
    })
    # Mirror into CRM leads so the Contact Submissions module sees it
    await db.leads.insert_one({
        "id": new_id(),
        "tenant_id": tid,
        "name": body.name, "email": body.email.lower(),
        "phone": body.phone, "organization": body.organization,
        "organization_type": body.organization_type,
        "message": body.message or "",
        "region": body.region,
        "interest_type": body.interest_type,
        "lead_source": "training_website",
        "status": "new", "source": "training_partner_form",
        "created_at": now_iso(),
        "training_partner_id": partner_id,
    })
    await audit(tid, "public", "training.partner_inquiry", partner_id,
                meta={"email": body.email, "org": body.organization})
    return {"ok": True, "id": partner_id}


@public_router.get("/public/course-catalog")
async def public_catalog(audience: Optional[str] = None):
    """Published courses for the marketing catalog. Limited to 50 per audience."""
    tid = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
    q: dict = {"tenant_id": tid, "status": "published"}
    if audience:
        q["audience"] = audience
    courses = await db.training_courses.find(q, {"_id": 0}).sort("order", 1).to_list(50)
    # Join category name
    cat_ids = list({c["category_id"] for c in courses})
    cats = {c["id"]: c for c in await db.training_categories.find(
        {"id": {"$in": cat_ids}}, {"_id": 0}).to_list(100)}
    for c in courses:
        c["category_name"] = (cats.get(c["category_id"]) or {}).get("name")
    return courses


@public_router.get("/public/verify/{cert_no}")
async def public_verify_cert(cert_no: str):
    cert = await db.certificates.find_one({"certificate_no": cert_no},
                                            {"_id": 0})
    if not cert:
        return {"valid": False, "reason": "Certificate not found"}
    if cert.get("revoked"):
        return {"valid": False, "reason": "Revoked",
                "revoked_at": cert.get("revoked_at")}
    # Expired?
    try:
        expired = cert.get("valid_until") and \
                  datetime.fromisoformat(cert["valid_until"]).date() \
                  < datetime.now(timezone.utc).date()
    except Exception:
        expired = False
    return {
        "valid": not expired,
        "expired": expired,
        "certificate_no": cert["certificate_no"],
        "cert_type": cert.get("cert_type"),
        "recipient_name": cert.get("recipient_name"),
        "course_name": cert.get("course_name"),
        "issued_at": cert.get("issued_at"),
        "valid_until": cert.get("valid_until"),
    }


# =============================================================================
# TRAINEE AUTH
# =============================================================================
@public_router.post("/auth/login-otp")
async def trainee_login_otp(body: TraineeLoginOtpIn, request: Request):
    if body.user_type not in ("customer", "staff", "govt"):
        raise HTTPException(400, "user_type must be customer/staff/govt")
    tid = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
    email = body.email.lower().strip()

    # Verification rule: must exist in the respective source collection
    allowed = False
    name = None
    if body.user_type == "customer":
        c = await db.customers.find_one({"email": email},
                                         {"_id": 0, "name": 1})
        if c:
            allowed = True
            name = c.get("name")
    else:
        u = await db.users.find_one({"email": email, "tenant_id": tid,
                                       "status": "active"},
                                      {"_id": 0, "name": 1, "role": 1})
        if u:
            if body.user_type == "govt" and u.get("role") != "govt":
                allowed = False
            elif body.user_type == "staff" and u.get("role") == "govt":
                allowed = False
            else:
                allowed = True
                name = u.get("name")
    if not allowed:
        # Generic error — do NOT leak whether the email exists.
        raise HTTPException(403,
            "This email is not recognised for the selected role. "
            "Only verified customers, staff and government officials can sign in.")

    trainee = await _resolve_trainee(tid, body.user_type, email)
    if name and name != trainee.get("name"):
        await db.training_users.update_one(
            {"id": trainee["id"]}, {"$set": {"name": name}},
        )
        trainee["name"] = name

    otp = _gen_numeric_otp()
    cid = new_id()
    await db.training_otps.insert_one({
        "id": cid, "trainee_id": trainee["id"], "tenant_id": tid,
        "email": email, "user_type": body.user_type,
        "otp_hash": hash_password(otp),
        "expires_at": (datetime.now(timezone.utc)
                        + timedelta(minutes=OTP_TTL_MINUTES)).isoformat(),
        "attempts": 0, "consumed": False,
        "ip": request.client.host if request.client else "?",
        "created_at": now_iso(),
    })
    # Best-effort email
    try:
        from email_service import send_email, render_login_otp_html
        html = render_login_otp_html(
            name=trainee.get("name") or email, otp=otp,
            expires_in_minutes=OTP_TTL_MINUTES,
            ip=request.client.host if request.client else "",
            user_agent=request.headers.get("user-agent", ""),
            brand_name="Rescigo Academy",
        )
        await send_email(
            to=email,
            subject=f"Rescigo Academy · {otp[:4]} {otp[4:]} is your verification code",
            html=html, template_kind="training_login_otp",
            tenant_id=tid, related_id=trainee["id"], related_kind="trainee",
        )
    except Exception:  # noqa: BLE001
        logger.exception("Training OTP email failed")
    return {"challenge_id": cid, "email": email,
            "ttl_seconds": OTP_TTL_MINUTES * 60,
            "message": f"An 8-digit verification code was sent to {email}."}


@public_router.post("/auth/login-verify")
async def trainee_login_verify(body: TraineeLoginVerifyIn):
    ch = await db.training_otps.find_one({"id": body.challenge_id}, {"_id": 0})
    if not ch:
        raise HTTPException(404, "Invalid or expired challenge")
    if ch.get("consumed"):
        raise HTTPException(400, "Code already used — please sign in again")
    if datetime.fromisoformat(ch["expires_at"]) <= datetime.now(timezone.utc):
        raise HTTPException(400, "Code expired — please sign in again")
    if ch.get("attempts", 0) >= OTP_MAX_ATTEMPTS:
        await db.training_otps.update_one({"id": ch["id"]},
                                            {"$set": {"consumed": True}})
        raise HTTPException(429, "Too many attempts")
    if not verify_password(body.otp.strip(), ch["otp_hash"]):
        await db.training_otps.update_one({"id": ch["id"]},
                                            {"$inc": {"attempts": 1}})
        raise HTTPException(401, "Incorrect code")
    await db.training_otps.update_one({"id": ch["id"]},
                                        {"$set": {"consumed": True,
                                                   "verified_at": now_iso()}})
    trainee = await db.training_users.find_one({"id": ch["trainee_id"]},
                                                 {"_id": 0})
    token = _create_trainee_token(
        user_type=ch["user_type"], user_id=trainee["id"],
        email=trainee["email"], tenant_id=trainee["tenant_id"],
    )
    return {"access_token": token, "trainee": trainee}


@public_router.get("/me")
async def trainee_me(me: dict = Depends(get_current_trainee)):
    doc = await db.training_users.find_one({"id": me["id"]}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Trainee not found")
    doc["audiences"] = sorted(USER_TYPE_TO_AUDIENCES.get(me["user_type"], set()))
    return doc


# =============================================================================
# TRAINEE COURSE & LEARNING
# =============================================================================
@public_router.get("/me/courses")
async def my_courses(me: dict = Depends(get_current_trainee)):
    """Return enrollments + the full published catalog the user is allowed to see."""
    tid = me["tenant_id"]
    audiences = list(USER_TYPE_TO_AUDIENCES.get(me["user_type"], set()))
    enrollments = await db.training_enrollments.find(
        {"tenant_id": tid, "trainee_id": me["id"]}, {"_id": 0},
    ).to_list(200)
    course_ids = list({e["course_id"] for e in enrollments})
    courses = await db.training_courses.find(
        {"tenant_id": tid, "id": {"$in": course_ids}}, {"_id": 0},
    ).to_list(200)
    course_map = {c["id"]: c for c in courses}
    for e in enrollments:
        e["course"] = course_map.get(e["course_id"])
    catalog = await db.training_courses.find(
        {"tenant_id": tid, "status": "published",
         "audience": {"$in": audiences}}, {"_id": 0},
    ).sort("order", 1).to_list(200)
    enrolled_ids = {e["course_id"] for e in enrollments}
    for c in catalog:
        c["enrolled"] = c["id"] in enrolled_ids
    return {"enrollments": enrollments, "catalog": catalog}


@public_router.post("/me/enroll/{course_id}")
async def enroll(course_id: str, me: dict = Depends(get_current_trainee)):
    tid = me["tenant_id"]
    course = await db.training_courses.find_one(
        {"id": course_id, "tenant_id": tid, "status": "published"}, {"_id": 0},
    )
    if not course:
        raise HTTPException(404, "Course not found or not published")
    allowed = USER_TYPE_TO_AUDIENCES.get(me["user_type"], set())
    if course.get("audience") not in allowed:
        raise HTTPException(403, "This course is not available for your role")
    existing = await db.training_enrollments.find_one(
        {"tenant_id": tid, "trainee_id": me["id"], "course_id": course_id},
        {"_id": 0},
    )
    if existing:
        return existing
    enr = {
        "id": new_id(),
        "tenant_id": tid,
        "trainee_id": me["id"],
        "trainee_email": me["email"],
        "trainee_user_type": me["user_type"],
        "course_id": course_id,
        "course_name": course["name"],
        "status": "in_progress" if not course.get("is_paid") else "awaiting_payment",
        "paid": not course.get("is_paid"),
        "price_paise": int(course.get("price_paise") or 0),
        "progress_pct": 0,
        "created_at": now_iso(),
    }
    await db.training_enrollments.insert_one(enr)
    _serialize(enr)
    return enr


@public_router.post("/me/enroll/{enr_id}/pay-order")
async def create_enrollment_payment_order(enr_id: str,
                                           me: dict = Depends(get_current_trainee)):
    """Creates a Razorpay order for a paid enrollment. Returns the order_id +
    key_id + prefill ready for the Razorpay Checkout JS SDK. The resulting
    `db.payments` row is tagged with related_kind=training_enrollment."""
    import hashlib as _hashlib  # noqa: F401
    from payment_providers import make_rzp_client, rzp_call
    tid = me["tenant_id"]
    enr = await db.training_enrollments.find_one(
        {"id": enr_id, "trainee_id": me["id"], "tenant_id": tid}, {"_id": 0},
    )
    if not enr:
        raise HTTPException(404, "Enrollment not found")
    if enr.get("paid"):
        raise HTTPException(400, "Enrollment is already paid")
    amount_paise = int(enr.get("price_paise") or 0)
    if amount_paise <= 0:
        raise HTTPException(400, "Enrollment has no payable amount")
    key = os.environ.get("RAZORPAY_KEY_ID", "")
    secret = os.environ.get("RAZORPAY_KEY_SECRET", "")
    if not key or not secret:
        raise HTTPException(503, "Razorpay is not configured on the server")
    client = make_rzp_client(key, secret)
    client.set_app_details({"title": "Rescigo Academy", "version": "1.0"})
    trainee = await db.training_users.find_one({"id": me["id"]}, {"_id": 0})
    notes = {
        "tenant_id": tid, "enrollment_id": enr_id,
        "course_id": enr.get("course_id"), "trainee_id": me["id"],
        "trainee_email": me["email"],
    }
    order = await rzp_call(client.order.create, {
        "amount": amount_paise, "currency": "INR",
        "receipt": f"TRN-{enr_id[:32]}", "payment_capture": 1, "notes": notes,
    })
    await db.payments.insert_one({
        "id": new_id(), "tenant_id": tid,
        "related_kind": "training_enrollment", "related_id": enr_id,
        "course_id": enr.get("course_id"),
        "trainee_id": me["id"], "trainee_email": me["email"],
        "razorpay_order_id": order["id"], "razorpay_payment_id": None,
        "amount": amount_paise / 100, "amount_paise": amount_paise,
        "currency": "INR", "status": "created",
        "mode": os.environ.get("RAZORPAY_MODE", "test"),
        "source": "training_enrollment",
        "events": [{"event": "order.created", "at": now_iso()}],
        "created_at": now_iso(), "updated_at": now_iso(),
    })
    await audit(tid, me["id"], "training.enrollment.pay_order", enr_id,
                meta={"order_id": order["id"], "amount_paise": amount_paise})
    return {
        "order_id": order["id"], "amount": amount_paise, "currency": "INR",
        "key_id": key, "enrollment_id": enr_id,
        "mode": os.environ.get("RAZORPAY_MODE", "test"),
        "prefill": {"name": (trainee or {}).get("name") or me["email"],
                     "email": me["email"], "contact": ""},
        "notes": notes,
    }


class TrainingVerifyIn(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str
    enrollment_id: str


@public_router.post("/me/enrollment-verify")
async def verify_enrollment_payment(body: TrainingVerifyIn,
                                      me: dict = Depends(get_current_trainee)):
    """HMAC-SHA256 verify for trainee payments. Flips payment to captured and
    marks enrollment paid in one hop. Webhook still acts as source-of-truth
    for asynchronous reconciliation — this is optimistic but signature-bound."""
    import hashlib
    import hmac
    secret = os.environ.get("RAZORPAY_KEY_SECRET", "")
    if not secret:
        raise HTTPException(503, "Razorpay not configured")
    expected = hmac.new(
        secret.encode(),
        f"{body.razorpay_order_id}|{body.razorpay_payment_id}".encode(),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, body.razorpay_signature):
        raise HTTPException(400, "Signature mismatch — payment not verified")
    pay = await db.payments.find_one(
        {"razorpay_order_id": body.razorpay_order_id,
         "related_kind": "training_enrollment",
         "related_id": body.enrollment_id,
         "trainee_id": me["id"]}, {"_id": 0},
    )
    if not pay:
        raise HTTPException(404, "Order not found for this enrollment")
    if pay.get("status") != "captured":
        await db.payments.update_one(
            {"razorpay_order_id": body.razorpay_order_id},
            {"$set": {
                "razorpay_payment_id": body.razorpay_payment_id,
                "razorpay_signature": body.razorpay_signature,
                "status": "captured", "captured_at": now_iso(),
                "updated_at": now_iso(),
            }, "$push": {"events": {"event": "verify.success",
                                     "at": now_iso()}}},
        )
    await db.training_enrollments.update_one(
        {"id": body.enrollment_id, "trainee_id": me["id"]},
        {"$set": {"paid": True, "status": "in_progress",
                   "razorpay_order_id": body.razorpay_order_id,
                   "razorpay_payment_id": body.razorpay_payment_id,
                   "paid_at": now_iso()}},
    )
    await audit(me["tenant_id"], me["id"],
                "training.enrollment.captured", body.enrollment_id,
                meta={"order_id": body.razorpay_order_id,
                       "payment_id": body.razorpay_payment_id})
    return {"success": True, "enrollment_id": body.enrollment_id}


@public_router.post("/me/enroll/{enr_id}/paid")
async def mark_enrollment_paid(enr_id: str, me: dict = Depends(get_current_trainee)):
    """Legacy/idempotent re-check — walks the payments table for a captured row
    tied to this enrollment and flips the enrollment state. Kept for webhook
    reconciliation retries."""
    enr = await db.training_enrollments.find_one(
        {"id": enr_id, "trainee_id": me["id"]}, {"_id": 0},
    )
    if not enr:
        raise HTTPException(404, "Enrollment not found")
    pay = await db.payments.find_one({
        "tenant_id": me["tenant_id"],
        "related_kind": "training_enrollment",
        "related_id": enr_id,
        "status": "captured",
    }, {"_id": 0})
    if not pay:
        raise HTTPException(400, "No captured payment found for this enrollment")
    await db.training_enrollments.update_one(
        {"id": enr_id},
        {"$set": {"paid": True, "status": "in_progress",
                   "razorpay_order_id": pay["razorpay_order_id"],
                   "razorpay_payment_id": pay.get("razorpay_payment_id"),
                   "paid_at": now_iso()}},
    )
    return {"ok": True}


@public_router.get("/me/course/{course_id}")
async def course_detail(course_id: str,
                         me: dict = Depends(get_current_trainee)):
    tid = me["tenant_id"]
    course = await db.training_courses.find_one(
        {"id": course_id, "tenant_id": tid}, {"_id": 0},
    )
    if not course:
        raise HTTPException(404, "Course not found")
    enr = await db.training_enrollments.find_one(
        {"tenant_id": tid, "trainee_id": me["id"], "course_id": course_id},
        {"_id": 0},
    )
    if not enr:
        raise HTTPException(403, "You are not enrolled in this course")
    modules = await db.training_modules.find(
        {"tenant_id": tid, "course_id": course_id}, {"_id": 0},
    ).sort("order", 1).to_list(200)
    # Videos per module
    module_ids = [m["id"] for m in modules]
    videos = await db.training_videos.find(
        {"tenant_id": tid, "module_id": {"$in": module_ids}}, {"_id": 0},
    ).sort("order", 1).to_list(500)
    # Progress lookup
    progress = {p["video_id"]: p for p in await db.training_progress.find(
        {"tenant_id": tid, "enrollment_id": enr["id"]}, {"_id": 0},
    ).to_list(500)}

    # Sequential unlock: a video is unlocked if every preceding video in course
    # order is completed. Easiest: flatten all videos in (module.order, video.order),
    # then walk the list — a video is unlocked iff index == 0 OR previous is completed.
    vid_by_module: dict[str, list[dict]] = {m["id"]: [] for m in modules}
    for v in videos:
        vid_by_module[v["module_id"]].append(v)
    flat: list[dict] = []
    for m in modules:
        for v in vid_by_module.get(m["id"], []):
            flat.append(v)

    unlocked = True
    completed_count = 0
    for v in flat:
        p = progress.get(v["id"]) or {}
        v["progress"] = {
            "watched_seconds": p.get("watched_seconds", 0),
            "completed": bool(p.get("completed")),
        }
        v["locked"] = not unlocked
        if v["progress"]["completed"]:
            completed_count += 1
        else:
            unlocked = False  # next ones are locked until this one completes
    total = len(flat)
    progress_pct = round(100 * completed_count / total, 1) if total else 0

    # Attach videos to modules and compute module-level locked flag
    for m in modules:
        m["videos"] = vid_by_module.get(m["id"], [])
        m["locked"] = all(v["locked"] for v in m["videos"]) if m["videos"] else False
        m["completed"] = all(v["progress"]["completed"] for v in m["videos"]) \
                         if m["videos"] else False

    exam_ready = total > 0 and completed_count == total
    # Update enrollment progress snapshot
    await db.training_enrollments.update_one(
        {"id": enr["id"]},
        {"$set": {"progress_pct": progress_pct,
                   "status": ("exam_ready" if exam_ready else enr.get("status", "in_progress"))}},
    )

    return {
        "course": course, "modules": modules, "enrollment": enr,
        "progress_pct": progress_pct, "exam_ready": exam_ready,
    }


@public_router.post("/me/video/{video_id}/progress")
async def update_video_progress(video_id: str, body: ProgressIn,
                                 me: dict = Depends(get_current_trainee)):
    tid = me["tenant_id"]
    video = await db.training_videos.find_one(
        {"id": video_id, "tenant_id": tid}, {"_id": 0},
    )
    if not video:
        raise HTTPException(404, "Video not found")
    # Find enrollment via the course chain
    module = await db.training_modules.find_one(
        {"id": video["module_id"]}, {"_id": 0, "course_id": 1},
    )
    enr = await db.training_enrollments.find_one(
        {"tenant_id": tid, "trainee_id": me["id"],
         "course_id": (module or {}).get("course_id")},
        {"_id": 0},
    )
    if not enr:
        raise HTTPException(403, "Not enrolled in the parent course")

    existing = await db.training_progress.find_one(
        {"tenant_id": tid, "enrollment_id": enr["id"], "video_id": video_id},
        {"_id": 0},
    )
    new_watched = max(int(body.watched_seconds),
                      int((existing or {}).get("watched_seconds", 0)))
    new_completed = bool(body.completed) or bool((existing or {}).get("completed"))
    if existing:
        await db.training_progress.update_one(
            {"id": existing["id"]},
            {"$set": {"watched_seconds": new_watched,
                       "completed": new_completed,
                       "updated_at": now_iso()}},
        )
    else:
        await db.training_progress.insert_one({
            "id": new_id(), "tenant_id": tid,
            "enrollment_id": enr["id"], "video_id": video_id,
            "watched_seconds": new_watched, "completed": new_completed,
            "created_at": now_iso(), "updated_at": now_iso(),
        })
    return {"ok": True, "watched_seconds": new_watched, "completed": new_completed}


@public_router.get("/me/exam/{course_id}")
async def get_exam(course_id: str, me: dict = Depends(get_current_trainee)):
    tid = me["tenant_id"]
    enr = await db.training_enrollments.find_one(
        {"tenant_id": tid, "trainee_id": me["id"], "course_id": course_id},
        {"_id": 0},
    )
    if not enr:
        raise HTTPException(403, "Not enrolled")
    if enr.get("status") == "passed":
        raise HTTPException(400, "You have already passed this course")
    # Enforce that all videos are completed
    modules = await db.training_modules.find(
        {"tenant_id": tid, "course_id": course_id}, {"_id": 0, "id": 1},
    ).to_list(200)
    video_ids = [v["id"] for v in await db.training_videos.find(
        {"tenant_id": tid, "module_id": {"$in": [m["id"] for m in modules]}},
        {"_id": 0, "id": 1}).to_list(500)]
    if video_ids:
        done = await db.training_progress.count_documents({
            "tenant_id": tid, "enrollment_id": enr["id"],
            "video_id": {"$in": video_ids}, "completed": True,
        })
        if done < len(video_ids):
            raise HTTPException(400,
                f"Complete all videos first ({done}/{len(video_ids)} done)")
    exam = await db.training_exams.find_one(
        {"tenant_id": tid, "course_id": course_id}, {"_id": 0},
    )
    if not exam or not exam.get("questions"):
        raise HTTPException(404, "Exam not configured for this course")
    display_count = min(int(exam.get("display_count", 5)),
                         len(exam["questions"]))
    picked = random.sample(exam["questions"], display_count)
    # Assign temp ids + strip correct_index before returning
    for i, q in enumerate(picked):
        q["qid"] = f"q{i+1}"
    attempt_id = new_id()
    await db.training_exam_attempts.insert_one({
        "id": attempt_id, "tenant_id": tid,
        "enrollment_id": enr["id"], "trainee_id": me["id"],
        "course_id": course_id,
        "shown_questions": picked,  # includes correct_index for scoring
        "submitted": False, "created_at": now_iso(),
    })
    safe = [{"qid": q["qid"], "question": q["question"], "options": q["options"]}
            for q in picked]
    return {"attempt_id": attempt_id, "display_count": display_count,
            "pass_threshold": (await db.training_courses.find_one(
                {"id": course_id}, {"_id": 0, "pass_threshold": 1}
            ) or {}).get("pass_threshold", 100),
            "questions": safe}


@public_router.post("/me/exam/{course_id}/submit")
async def submit_exam(course_id: str, body: ExamSubmitIn,
                       me: dict = Depends(get_current_trainee)):
    tid = me["tenant_id"]
    enr = await db.training_enrollments.find_one(
        {"tenant_id": tid, "trainee_id": me["id"], "course_id": course_id},
        {"_id": 0},
    )
    if not enr:
        raise HTTPException(403, "Not enrolled")
    attempt = await db.training_exam_attempts.find_one(
        {"enrollment_id": enr["id"], "course_id": course_id,
         "submitted": False}, {"_id": 0}, sort=[("created_at", -1)],
    )
    if not attempt:
        raise HTTPException(400, "No active exam attempt — request a new exam")
    questions = attempt["shown_questions"]
    correct = 0
    for q in questions:
        sel = body.answers.get(q["qid"])
        if sel is not None and int(sel) == int(q["correct_index"]):
            correct += 1
    total = len(questions)
    score_pct = round(100 * correct / total, 1) if total else 0
    course = await db.training_courses.find_one(
        {"id": course_id, "tenant_id": tid}, {"_id": 0},
    ) or {}
    # Certificate is issued ONLY on a perfect 100% score — strict rule so every
    # certificate holder has demonstrably answered every question correctly.
    # The course's `pass_threshold` is reported back to the trainee for UX but
    # is not used for certificate eligibility.
    threshold = 100
    passed = score_pct >= 100
    await db.training_exam_attempts.update_one(
        {"id": attempt["id"]},
        {"$set": {"submitted": True, "correct": correct, "total": total,
                   "score_pct": score_pct, "passed": passed,
                   "submitted_at": now_iso()}},
    )

    certificate = None
    if passed:
        trainee = await db.training_users.find_one({"id": me["id"]}, {"_id": 0})
        cert_type_map = {"customer": "customer", "staff": "staff",
                         "govt": "government"}
        cert = await _issue_certificate(
            tenant_id=tid,
            cert_type=cert_type_map.get(me["user_type"], "customer"),
            recipient_name=(trainee or {}).get("name") or me["email"],
            recipient_email=me["email"],
            course_id=course_id,
            course_name=course.get("name"),
            enrollment_id=enr["id"],
        )
        await db.training_enrollments.update_one(
            {"id": enr["id"]},
            {"$set": {"status": "passed", "certificate_id": cert["id"],
                       "certificate_no": cert["certificate_no"],
                       "completed_at": now_iso()}},
        )
        certificate = cert
        # Best-effort email
        try:
            from email_service import send_email, _wrap  # noqa: F401
            verify_url = cert["verify_url"]
            html = f"""
            <div style='font-family:serif;padding:32px;max-width:600px;margin:auto;'>
              <h2 style='color:#0B2B66;'>Congratulations, {cert['recipient_name']}!</h2>
              <p style='color:#2D2B26;'>You've passed <b>{course.get('name')}</b>
              with <b>{score_pct}%</b>.</p>
              <p>Your certificate number is <b style='font-family:monospace;'>{cert['certificate_no']}</b>.</p>
              <p><a href='{verify_url}' style='color:#0B2B66;'>Verify online →</a></p>
              <p>Download the PDF from your training dashboard.</p>
            </div>"""
            await send_email(
                to=me["email"],
                subject=f"🎓 You've earned: {course.get('name')}",
                html=html, template_kind="training_certificate",
                tenant_id=tid, related_id=cert["id"],
                related_kind="certificate",
            )
        except Exception:  # noqa: BLE001
            logger.exception("Cert email failed")
    else:
        await db.training_enrollments.update_one(
            {"id": enr["id"]},
            {"$set": {"status": "failed_attempt"}},
        )
    return {"passed": passed, "score_pct": score_pct,
            "correct": correct, "total": total, "threshold": threshold,
            "certificate": certificate}


@public_router.get("/me/certificates")
async def my_certs(me: dict = Depends(get_current_trainee)):
    certs = await db.certificates.find(
        {"tenant_id": me["tenant_id"], "recipient_email": me["email"]},
        {"_id": 0},
    ).sort("created_at", -1).to_list(100)
    return certs


@public_router.get("/certificate/{cert_no}.pdf")
async def certificate_pdf(cert_no: str):
    from fastapi.responses import StreamingResponse
    import io
    from training_cert_pdf import generate_certificate_pdf
    cert = await db.certificates.find_one({"certificate_no": cert_no},
                                            {"_id": 0})
    if not cert:
        raise HTTPException(404, "Certificate not found")
    design = await _get_cert_design(cert["tenant_id"])

    # Co-branding: prefer cert.partner_id, fall back to a partner_user
    # whose email matches the recipient (so any verified user who
    # logs in via the branded /training/hospital/<slug>/login URL and
    # finishes a course gets a co-branded certificate automatically).
    partner_id = cert.get("partner_id")
    if not partner_id and cert.get("recipient_email"):
        pu = await db.training_partner_users.find_one(
            {"email": (cert["recipient_email"] or "").lower(),
              "tenant_id": cert["tenant_id"], "status": "active"},
            {"_id": 0, "partner_id": 1},
        )
        if pu:
            partner_id = pu["partner_id"]
            # Stamp the cert so future renders skip the lookup
            await db.certificates.update_one(
                {"id": cert["id"]}, {"$set": {"partner_id": partner_id}},
            )
    if partner_id:
        partner = await db.training_partners.find_one(
            {"id": partner_id, "tenant_id": cert["tenant_id"]},
            {"_id": 0, "name": 1, "logo_url": 1, "primary_color": 1,
              "partner_logo_1_url": 1, "partner_logo_2_url": 1,
              "use_custom_cert": 1, "custom_issuing_authority": 1,
              "custom_authority_seal_url": 1},
        )
        if partner:
            design = dict(design)
            # When partner has opted into custom certs, flip the issuing
            # authority + seal to the partner identity (the partner becomes
            # the cert issuer instead of being a secondary co-brand mark).
            if partner.get("use_custom_cert"):
                ia = partner.get("custom_issuing_authority") or partner.get("name")
                seal = (partner.get("custom_authority_seal_url")
                          or partner.get("logo_url"))
                if ia:
                    design["issuing_authority"] = ia
                if seal:
                    design["authority_seal_url"] = seal
            else:
                # Default behaviour — keep Rescigo as authority, place
                # partner logo as co-brand mark 1.
                if partner.get("logo_url"):
                    design["partner_logo_1_url"] = partner["logo_url"]
                if partner.get("partner_logo_1_url"):
                    design["partner_logo_2_url"] = partner["partner_logo_1_url"]
                elif partner.get("partner_logo_2_url"):
                    design["partner_logo_2_url"] = partner["partner_logo_2_url"]
            if partner.get("primary_color"):
                design["primary_color"] = partner["primary_color"]
            design["co_branded_partner_name"] = partner.get("name")

    pdf_bytes = generate_certificate_pdf(cert, design)
    return StreamingResponse(
        io.BytesIO(pdf_bytes), media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{cert_no}.pdf"',
                  "Cache-Control": "no-store"},
    )


# =============================================================================
# ADMIN ROUTES
# =============================================================================
_ADMIN_DEP = require_roles(*ADMIN_FINANCE_ROLES)


# ---- Categories ----
@admin_router.get("/categories")
async def list_categories(user: dict = Depends(_ADMIN_DEP)):
    return await db.training_categories.find(
        {"tenant_id": _tenant_of(user)}, {"_id": 0},
    ).sort("order", 1).to_list(200)


@admin_router.post("/categories")
async def create_category(body: CategoryIn, user: dict = Depends(_ADMIN_DEP)):
    _validate_audience(body.audience)
    tid = _tenant_of(user)
    slug = body.slug or _slugify(body.name)
    doc = {
        "id": new_id(), "tenant_id": tid,
        "name": body.name, "slug": slug, "audience": body.audience,
        "description": body.description or "", "order": body.order,
        "is_active": body.is_active, "created_at": now_iso(),
    }
    await db.training_categories.insert_one(doc)
    _serialize(doc)
    await audit(tid, user["id"], "training.category.create", doc["id"])
    return doc


@admin_router.put("/categories/{cid}")
async def update_category(cid: str, body: CategoryIn,
                           user: dict = Depends(_ADMIN_DEP)):
    _validate_audience(body.audience)
    r = await db.training_categories.update_one(
        {"id": cid, "tenant_id": _tenant_of(user)},
        {"$set": {**body.dict(exclude_unset=True), "updated_at": now_iso()}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Category not found")
    return {"ok": True}


@admin_router.delete("/categories/{cid}")
async def delete_category(cid: str, user: dict = Depends(_ADMIN_DEP)):
    in_use = await db.training_courses.count_documents(
        {"tenant_id": _tenant_of(user), "category_id": cid},
    )
    if in_use:
        raise HTTPException(400, f"Cannot delete — {in_use} courses use this category")
    await db.training_categories.delete_one(
        {"id": cid, "tenant_id": _tenant_of(user)},
    )
    return {"ok": True}


# ---- Courses ----
@admin_router.get("/courses")
async def list_courses(category_id: Optional[str] = None,
                         user: dict = Depends(_ADMIN_DEP)):
    q = {"tenant_id": _tenant_of(user)}
    if category_id:
        q["category_id"] = category_id
    return await db.training_courses.find(q, {"_id": 0}).sort("order", 1).to_list(500)


@admin_router.post("/courses")
async def create_course(body: CourseIn, user: dict = Depends(_ADMIN_DEP)):
    _validate_audience(body.audience)
    tid = _tenant_of(user)
    if not await db.training_categories.find_one(
        {"id": body.category_id, "tenant_id": tid},
    ):
        raise HTTPException(400, "Invalid category_id")
    doc = {"id": new_id(), "tenant_id": tid, **body.dict(),
           "created_at": now_iso()}
    await db.training_courses.insert_one(doc)
    _serialize(doc)
    await audit(tid, user["id"], "training.course.create", doc["id"])
    return doc


@admin_router.put("/courses/{cid}")
async def update_course(cid: str, body: CourseIn,
                         user: dict = Depends(_ADMIN_DEP)):
    _validate_audience(body.audience)
    r = await db.training_courses.update_one(
        {"id": cid, "tenant_id": _tenant_of(user)},
        {"$set": {**body.dict(exclude_unset=True), "updated_at": now_iso()}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Course not found")
    return {"ok": True}


@admin_router.delete("/courses/{cid}")
async def delete_course(cid: str, user: dict = Depends(_ADMIN_DEP)):
    tid = _tenant_of(user)
    await db.training_videos.delete_many(
        {"tenant_id": tid,
         "module_id": {"$in": [m["id"] for m in
                                 await db.training_modules.find(
                                     {"tenant_id": tid, "course_id": cid},
                                     {"_id": 0, "id": 1}).to_list(500)]}},
    )
    await db.training_modules.delete_many({"tenant_id": tid, "course_id": cid})
    await db.training_exams.delete_many({"tenant_id": tid, "course_id": cid})
    await db.training_courses.delete_one({"id": cid, "tenant_id": tid})
    return {"ok": True}


# ---- Modules ----
@admin_router.get("/modules")
async def list_modules(course_id: str, user: dict = Depends(_ADMIN_DEP)):
    mods = await db.training_modules.find(
        {"tenant_id": _tenant_of(user), "course_id": course_id}, {"_id": 0},
    ).sort("order", 1).to_list(200)
    vids = await db.training_videos.find(
        {"tenant_id": _tenant_of(user),
         "module_id": {"$in": [m["id"] for m in mods]}}, {"_id": 0},
    ).sort("order", 1).to_list(500)
    for m in mods:
        m["videos"] = [v for v in vids if v["module_id"] == m["id"]]
    return mods


@admin_router.post("/modules")
async def create_module(body: ModuleIn, user: dict = Depends(_ADMIN_DEP)):
    tid = _tenant_of(user)
    doc = {"id": new_id(), "tenant_id": tid, **body.dict(),
           "created_at": now_iso()}
    await db.training_modules.insert_one(doc)
    _serialize(doc)
    return doc


@admin_router.put("/modules/{mid}")
async def update_module(mid: str, body: ModuleIn,
                         user: dict = Depends(_ADMIN_DEP)):
    r = await db.training_modules.update_one(
        {"id": mid, "tenant_id": _tenant_of(user)},
        {"$set": body.dict(exclude_unset=True)},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Module not found")
    return {"ok": True}


@admin_router.delete("/modules/{mid}")
async def delete_module(mid: str, user: dict = Depends(_ADMIN_DEP)):
    tid = _tenant_of(user)
    await db.training_videos.delete_many({"tenant_id": tid, "module_id": mid})
    await db.training_modules.delete_one({"id": mid, "tenant_id": tid})
    return {"ok": True}


# ---- Videos ----
@admin_router.post("/videos")
async def create_video(body: VideoIn, user: dict = Depends(_ADMIN_DEP)):
    tid = _tenant_of(user)
    yt_id = _extract_youtube_id(body.youtube_id)
    doc = {"id": new_id(), "tenant_id": tid,
           "module_id": body.module_id, "title": body.title,
           "youtube_id": yt_id, "duration_seconds": body.duration_seconds,
           "order": body.order, "created_at": now_iso()}
    await db.training_videos.insert_one(doc)
    _serialize(doc)
    return doc


@admin_router.put("/videos/{vid}")
async def update_video(vid: str, body: VideoIn,
                        user: dict = Depends(_ADMIN_DEP)):
    data = body.dict(exclude_unset=True)
    if "youtube_id" in data:
        data["youtube_id"] = _extract_youtube_id(data["youtube_id"])
    r = await db.training_videos.update_one(
        {"id": vid, "tenant_id": _tenant_of(user)}, {"$set": data},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Video not found")
    return {"ok": True}


@admin_router.delete("/videos/{vid}")
async def delete_video(vid: str, user: dict = Depends(_ADMIN_DEP)):
    await db.training_videos.delete_one(
        {"id": vid, "tenant_id": _tenant_of(user)},
    )
    return {"ok": True}


# ---- Exams ----
@admin_router.get("/exam/{course_id}")
async def get_exam_admin(course_id: str, user: dict = Depends(_ADMIN_DEP)):
    doc = await db.training_exams.find_one(
        {"tenant_id": _tenant_of(user), "course_id": course_id}, {"_id": 0},
    )
    if not doc:
        return {"course_id": course_id, "questions": [],
                "display_count": 5, "retake_allowed": True}
    return doc


@admin_router.put("/exam/{course_id}")
async def upsert_exam(course_id: str, body: ExamIn,
                        user: dict = Depends(_ADMIN_DEP)):
    tid = _tenant_of(user)
    if not await db.training_courses.find_one(
        {"id": course_id, "tenant_id": tid}, {"_id": 0, "id": 1},
    ):
        raise HTTPException(404, "Course not found")
    for i, q in enumerate(body.questions):
        if len(q.options) != 4:
            raise HTTPException(400, f"Question {i+1}: must have exactly 4 options")
        if not (0 <= q.correct_index < 4):
            raise HTTPException(400, f"Question {i+1}: correct_index must be 0..3")
    payload = {
        "tenant_id": tid, "course_id": course_id,
        "questions": [q.dict() for q in body.questions],
        "display_count": body.display_count,
        "retake_allowed": body.retake_allowed,
        "updated_at": now_iso(),
    }
    await db.training_exams.update_one(
        {"tenant_id": tid, "course_id": course_id},
        {"$set": payload, "$setOnInsert": {"id": new_id(),
                                              "created_at": now_iso()}},
        upsert=True,
    )
    return {"ok": True}


# ---- Certificate design ----
@admin_router.get("/cert-design")
async def get_cert_design(user: dict = Depends(_ADMIN_DEP)):
    return await _get_cert_design(_tenant_of(user))


@admin_router.put("/cert-design")
async def upsert_cert_design(body: CertDesignIn,
                              user: dict = Depends(_ADMIN_DEP)):
    tid = _tenant_of(user)
    payload = {k: v for k, v in body.dict(exclude_unset=True).items()
               if v is not None}
    payload["updated_at"] = now_iso()
    await db.certificate_designs.update_one(
        {"tenant_id": tid},
        {"$set": payload,
         "$setOnInsert": {"tenant_id": tid, "created_at": now_iso()}},
        upsert=True,
    )
    return await _get_cert_design(tid)


# ---- Partner Inquiries (public training website inquiries — distinct from institutional partners) ----
@admin_router.get("/partners")
async def list_partner_inquiries(status: Optional[str] = None,
                                   user: dict = Depends(_ADMIN_DEP)):
    q = {"tenant_id": _tenant_of(user)}
    if status:
        q["status"] = status
    return await db.training_partner_inquiries.find(q, {"_id": 0}).sort("created_at", -1).to_list(500)


@admin_router.put("/partners/{pid}/status")
async def update_partner_inquiry_status(pid: str, status: str,
                                           user: dict = Depends(_ADMIN_DEP)):
    if status not in ("pending", "approved", "rejected", "contacted"):
        raise HTTPException(400, "Invalid status")
    r = await db.training_partner_inquiries.update_one(
        {"id": pid, "tenant_id": _tenant_of(user)},
        {"$set": {"status": status, "updated_at": now_iso(),
                   "updated_by": user["id"]}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Partner not found")
    return {"ok": True}


# ---- Progress overview ----
@admin_router.get("/progress")
async def list_progress(course_id: Optional[str] = None,
                         status: Optional[str] = None,
                         user: dict = Depends(_ADMIN_DEP)):
    q = {"tenant_id": _tenant_of(user)}
    if course_id:
        q["course_id"] = course_id
    if status:
        q["status"] = status
    rows = await db.training_enrollments.find(q, {"_id": 0}).sort("created_at", -1).to_list(1000)
    return rows


# ---- Certificates management ----
@admin_router.get("/certificates")
async def admin_list_certs(cert_type: Optional[str] = None,
                             user: dict = Depends(_ADMIN_DEP)):
    q = {"tenant_id": _tenant_of(user)}
    if cert_type:
        q["cert_type"] = cert_type
    return await db.certificates.find(q, {"_id": 0}).sort("created_at", -1).to_list(1000)


class IssueCertIn(BaseModel):
    cert_type: str  # customer/staff/government/partner/franchise
    recipient_name: str
    recipient_email: Optional[EmailStr] = None
    course_name: Optional[str] = None


@admin_router.post("/certificates/manual")
async def admin_issue_cert(body: IssueCertIn,
                             user: dict = Depends(_ADMIN_DEP)):
    """Admin-issued certificate (e.g. partner accreditation, franchise cert)."""
    cert = await _issue_certificate(
        tenant_id=_tenant_of(user),
        cert_type=body.cert_type,
        recipient_name=body.recipient_name,
        recipient_email=body.recipient_email,
        course_id=None, course_name=body.course_name,
        enrollment_id=None,
        issued_by_name=user.get("name") or user["email"],
    )
    return cert


@admin_router.post("/certificates/{cert_id}/revoke")
async def admin_revoke_cert(cert_id: str,
                              user: dict = Depends(_ADMIN_DEP)):
    r = await db.certificates.update_one(
        {"id": cert_id, "tenant_id": _tenant_of(user)},
        {"$set": {"revoked": True, "revoked_at": now_iso(),
                   "revoked_by": user["id"]}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Certificate not found")
    return {"ok": True}
