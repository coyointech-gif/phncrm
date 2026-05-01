"""Training Partner infrastructure.

Multi-tier B2B layer on top of the LMS: partners onboard their users,
assign courses, run their own dashboard, and publish a co-branded landing
page under /training/hospital/{slug}.

Three logical routers:
  admin_router  — /api/admin/training-partners/*  (admin-only CRUD & wizard)
  partner_router — /api/partner/*                  (partner-scoped JWT)
  public_router — /api/public/partner/*            (unauthenticated)

Partner auth model: passwordless email-OTP (same as the trainee pattern)
for P1 to keep the onboarding frictionless. Partner admins receive the
welcome link with a `magic_token` that activates their account.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import secrets
from datetime import datetime, timezone, timedelta
from typing import Optional

import jwt
from fastapi import (APIRouter, Depends, File, Form, Header, HTTPException,
                     Request, UploadFile)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, EmailStr, Field

from core import (
    db, audit, new_id, now_iso,
    get_current_user, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
)

admin_router = APIRouter(prefix="/admin/training-partners", tags=["partners-admin"])
partner_router = APIRouter(prefix="/partner", tags=["partner"])
public_router = APIRouter(prefix="/public/partner", tags=["partner-public"])

JWT_ALGORITHM = "HS256"
TOKEN_TTL_HOURS = 8
OTP_TTL_MINUTES = 10
OTP_LENGTH = 8

TIERS = ("basic", "professional", "enterprise")
PARTNER_CATEGORIES = (
    "hospital", "clinic", "diagnostic_lab", "medical_college",
    "ngo", "government", "lsgd", "franchise", "waste_operator", "other",
)
PARTNER_USER_ROLES = ("partner_admin", "partner_manager", "partner_learner")

ADMIN_DEP = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)


def _jwt_secret() -> str:
    return os.environ.get("JWT_SECRET", "dev-secret-change-me")


# --------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------
def _slugify(s: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return s or f"partner-{secrets.token_hex(3)}"


async def _unique_slug(base: str) -> str:
    slug = _slugify(base)
    candidate = slug
    i = 1
    while await db.training_partners.find_one({"slug": candidate}):
        i += 1
        candidate = f"{slug}-{i}"
        if i > 50:
            candidate = f"{slug}-{secrets.token_hex(3)}"
            break
    return candidate


def _partner_token(pu: dict) -> str:
    return jwt.encode({
        "sub": pu["id"], "email": pu["email"], "scope": "partner",
        "partner_id": pu["partner_id"], "tenant_id": pu["tenant_id"],
        "role": pu.get("role", "partner_learner"),
        "exp": datetime.now(timezone.utc) + timedelta(hours=TOKEN_TTL_HOURS),
    }, _jwt_secret(), algorithm=JWT_ALGORITHM)


async def get_current_partner_user(authorization: str = Header(default="")) -> dict:
    if not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Missing partner token")
    try:
        payload = jwt.decode(authorization.split(" ", 1)[1].strip(),
                              _jwt_secret(), algorithms=[JWT_ALGORITHM])
    except Exception as e:  # noqa: BLE001
        raise HTTPException(401, f"Invalid token: {e}")
    if payload.get("scope") != "partner":
        raise HTTPException(401, "Not a partner token")
    pu = await db.training_partner_users.find_one(
        {"id": payload["sub"], "status": "active"}, {"_id": 0},
    )
    if not pu:
        raise HTTPException(401, "Partner user not found or inactive")
    return pu


def _otp() -> str:
    return "".join(secrets.choice("0123456789") for _ in range(OTP_LENGTH))


# ====================================================================
# ADMIN · Partner CRUD + onboarding wizard
# ====================================================================
class PartnerIn(BaseModel):
    name: str
    category: str = "hospital"          # one of PARTNER_CATEGORIES
    tier: str = "basic"                 # one of TIERS
    license_number: Optional[str] = None
    contact_person: Optional[str] = None
    contact_email: Optional[EmailStr] = None
    contact_phone: Optional[str] = None
    compliance_officer_name: Optional[str] = None
    compliance_officer_email: Optional[EmailStr] = None
    compliance_officer_phone: Optional[str] = None
    address: Optional[str] = None
    region: Optional[str] = None
    state_id: Optional[str] = None
    district_id: Optional[str] = None
    lsgd_id: Optional[str] = None
    # Branding
    logo_url: Optional[str] = None
    partner_logo_1_url: Optional[str] = None
    partner_logo_2_url: Optional[str] = None
    primary_color: str = "#0B2B66"
    banner_url: Optional[str] = None
    intro_message: Optional[str] = None
    website: Optional[str] = None
    # Course assignment
    assigned_course_ids: list[str] = Field(default_factory=list)
    # Custom certificate design (only 2 fields; the rest inherits from
    # the tenant's main LMS Configuration → Certificate Design)
    use_custom_cert: bool = False
    custom_issuing_authority: Optional[str] = None
    custom_authority_seal_url: Optional[str] = None
    # Status
    status: str = "active"               # active | inactive | onboarding


@admin_router.get("")
async def list_partners(user: dict = Depends(ADMIN_DEP),
                         category: Optional[str] = None,
                         tier: Optional[str] = None,
                         status: Optional[str] = None):
    q = {"tenant_id": user["tenant_id"],
         # Only institutional partner rows (skip legacy inquiry rows that lack slug/category)
         "slug": {"$exists": True, "$ne": None},
         "category": {"$exists": True, "$ne": None}}
    if category:
        q["category"] = category
    if tier:
        q["tier"] = tier
    if status:
        q["status"] = status
    rows = await db.training_partners.find(q, {"_id": 0}).sort("created_at", -1).to_list(500)
    # Attach user + cert counts
    ids = [r["id"] for r in rows]
    if ids:
        u_counts = {}
        async for r in db.training_partner_users.aggregate([
            {"$match": {"partner_id": {"$in": ids}}},
            {"$group": {"_id": "$partner_id", "n": {"$sum": 1}}},
        ]):
            u_counts[r["_id"]] = r["n"]
        c_counts = {}
        async for r in db.certificates.aggregate([
            {"$match": {"partner_id": {"$in": ids}}},
            {"$group": {"_id": "$partner_id", "n": {"$sum": 1}}},
        ]):
            c_counts[r["_id"]] = r["n"]
        for row in rows:
            row["user_count"] = u_counts.get(row["id"], 0)
            row["certificate_count"] = c_counts.get(row["id"], 0)
    return rows


@admin_router.get("/{pid}")
async def get_partner(pid: str, user: dict = Depends(ADMIN_DEP)):
    p = await db.training_partners.find_one(
        {"id": pid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not p:
        raise HTTPException(404, "Partner not found")
    return p


@admin_router.post("")
async def create_partner(body: PartnerIn, user: dict = Depends(ADMIN_DEP)):
    if body.tier not in TIERS:
        raise HTTPException(400, f"tier must be one of {TIERS}")
    if body.category not in PARTNER_CATEGORIES:
        raise HTTPException(400, f"category must be one of {PARTNER_CATEGORIES}")
    slug = await _unique_slug(body.name)
    pid = new_id()
    payload = body.dict()
    # When custom cert is enabled, default the 2 cert fields to the
    # institution's primary identity (name + logo) when not explicitly set.
    if payload.get("use_custom_cert"):
        if not payload.get("custom_issuing_authority"):
            payload["custom_issuing_authority"] = body.name
        if not payload.get("custom_authority_seal_url"):
            payload["custom_authority_seal_url"] = body.logo_url
    await db.training_partners.insert_one({
        "id": pid, "slug": slug, "tenant_id": user["tenant_id"],
        "created_at": now_iso(), "created_by": user["id"],
        **payload,
    })
    await audit(user["tenant_id"], user["id"], "partner.create", pid,
                meta={"slug": slug, "tier": body.tier})
    return await db.training_partners.find_one({"id": pid}, {"_id": 0})


@admin_router.put("/{pid}")
async def update_partner(pid: str, body: PartnerIn,
                          user: dict = Depends(ADMIN_DEP)):
    if body.tier not in TIERS:
        raise HTTPException(400, f"tier must be one of {TIERS}")
    payload = body.dict()
    if payload.get("use_custom_cert"):
        if not payload.get("custom_issuing_authority"):
            payload["custom_issuing_authority"] = body.name
        if not payload.get("custom_authority_seal_url"):
            payload["custom_authority_seal_url"] = body.logo_url
    r = await db.training_partners.update_one(
        {"id": pid, "tenant_id": user["tenant_id"]},
        {"$set": {**payload, "updated_at": now_iso(),
                   "updated_by": user["id"]}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Partner not found")
    await audit(user["tenant_id"], user["id"], "partner.update", pid)
    return await db.training_partners.find_one({"id": pid}, {"_id": 0})


@admin_router.delete("/{pid}")
async def deactivate_partner(pid: str, user: dict = Depends(ADMIN_DEP)):
    r = await db.training_partners.update_one(
        {"id": pid, "tenant_id": user["tenant_id"]},
        {"$set": {"status": "inactive", "deactivated_at": now_iso(),
                   "deactivated_by": user["id"]}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Partner not found")
    await audit(user["tenant_id"], user["id"], "partner.deactivate", pid)
    return {"ok": True}


# ---- Seed a partner-admin account + magic link ----
class SeedPartnerAdminIn(BaseModel):
    email: EmailStr
    name: str
    phone: Optional[str] = None
    role: str = "partner_admin"


@admin_router.post("/{pid}/seed-admin")
async def seed_partner_admin(pid: str, body: SeedPartnerAdminIn,
                               user: dict = Depends(ADMIN_DEP)):
    if body.role not in PARTNER_USER_ROLES:
        raise HTTPException(400, f"role must be one of {PARTNER_USER_ROLES}")
    partner = await db.training_partners.find_one(
        {"id": pid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not partner:
        raise HTTPException(404, "Partner not found")
    email = body.email.lower().strip()
    if await db.training_partner_users.find_one({"email": email, "partner_id": pid}):
        raise HTTPException(400, "This email is already on this partner")
    magic = secrets.token_urlsafe(24)
    uid = new_id()
    await db.training_partner_users.insert_one({
        "id": uid, "partner_id": pid, "tenant_id": user["tenant_id"],
        "email": email, "name": body.name, "phone": body.phone,
        "role": body.role, "status": "active",
        "magic_token": magic, "magic_expires_at": (
            datetime.now(timezone.utc) + timedelta(hours=72)
        ).isoformat(),
        "created_at": now_iso(), "created_by": user["id"],
    })
    # Best-effort welcome email
    base = os.environ.get("PUBLIC_APP_URL", "https://rescigo.in")
    activate_url = f"{base}/partner/login?magic={magic}"
    try:
        from email_service import send_email
        html = f"""
<div style="font-family:-apple-system,Segoe UI,Arial,sans-serif;max-width:600px;margin:auto">
  <h2 style="color:#0B2B66">Welcome to Rescigo Academy</h2>
  <p>Hello {body.name},</p>
  <p>You have been added as a <b>{body.role.replace('_', ' ').title()}</b> for
  <b>{partner.get('name')}</b> on the Rescigo Biomedical Compliance Academy.</p>
  <p style="margin:24px 0">
    <a href="{activate_url}" style="background:#0B2B66;color:#fff;padding:12px 24px;
      border-radius:6px;text-decoration:none;font-weight:600">Activate Account</a>
  </p>
  <p style="color:#5C5A55;font-size:12px">This one-time activation link is valid
  for 72 hours. Thereafter you can always log in with OTP at {base}/partner/login.</p>
</div>"""
        await send_email(to=email, subject="Activate your Rescigo Partner account",
                          html=html, template_kind="welcome",
                          tenant_id=user["tenant_id"], related_id=uid,
                          related_kind="partner_user")
    except Exception:  # noqa: BLE001
        pass
    await audit(user["tenant_id"], user["id"], "partner.user.seed", pid,
                meta={"email": email, "role": body.role})
    return {"id": uid, "email": email, "magic_token": magic,
             "activate_url": activate_url}


# ---- List / export partner users ----
@admin_router.get("/{pid}/users")
async def list_partner_users(pid: str, user: dict = Depends(ADMIN_DEP)):
    return await db.training_partner_users.find(
        {"partner_id": pid, "tenant_id": user["tenant_id"]},
        {"_id": 0, "magic_token": 0, "otp_hash": 0},
    ).sort("created_at", -1).to_list(2000)


# ---- Progress & Certificates per partner ----
@admin_router.get("/{pid}/progress")
async def admin_partner_progress(pid: str, user: dict = Depends(ADMIN_DEP)):
    """Return all training-partner users for this partner with their
    enrollment status + certificates earned. Includes both rows from
    `training_partner_users` (registered by the partner admin) and
    any `training_users` whose certificates were tagged with this
    partner_id (verified users who completed via the branded URL)."""
    partner = await db.training_partners.find_one(
        {"id": pid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not partner:
        raise HTTPException(404, "Partner not found")

    # 1) Partner-registered users
    pusers = await db.training_partner_users.find(
        {"partner_id": pid, "tenant_id": user["tenant_id"]},
        {"_id": 0, "magic_token": 0, "otp_hash": 0},
    ).to_list(2000)
    emails = {u["email"].lower() for u in pusers}

    # 2) Also include any external (training_users) trainees who earned
    #    a cert through this partner's branded flow (cert.partner_id == pid)
    extra_certs = await db.certificates.find(
        {"partner_id": pid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    ).to_list(5000)
    for c in extra_certs:
        em = (c.get("recipient_email") or "").lower()
        if em and em not in emails:
            emails.add(em)
            pusers.append({
                "id": f"ext-{em}",
                "email": em,
                "name": c.get("recipient_name") or em,
                "role": "external",
                "status": "external",
                "partner_id": pid,
                "tenant_id": user["tenant_id"],
                "external": True,
            })

    if not emails:
        return {"partner_id": pid, "partner_name": partner.get("name"),
                "rows": [], "totals": {"users": 0, "in_progress": 0,
                                         "passed": 0, "certs": 0}}

    email_list = list(emails)

    # Enrollments — group by trainee_email
    enr_rows = await db.training_enrollments.find(
        {"trainee_email": {"$in": email_list}}, {"_id": 0},
    ).to_list(10000)

    enr_by_email: dict = {}
    for e in enr_rows:
        enr_by_email.setdefault(e["trainee_email"].lower(), []).append(e)

    # Certificates — group by recipient_email AND scoped to partner OR no partner
    cert_rows = await db.certificates.find(
        {"recipient_email": {"$in": email_list}}, {"_id": 0},
    ).to_list(10000)
    cert_by_email: dict = {}
    for ct in cert_rows:
        cert_by_email.setdefault((ct.get("recipient_email") or "").lower(),
                                   []).append(ct)

    # Course-name lookup
    course_ids = list({e.get("course_id") for e in enr_rows
                        if e.get("course_id")})
    course_names = {}
    if course_ids:
        async for crs in db.training_courses.find(
            {"id": {"$in": course_ids}}, {"_id": 0, "id": 1, "name": 1}
        ):
            course_names[crs["id"]] = crs.get("name") or ""

    rows = []
    total_in_progress = total_passed = total_certs = 0
    for u in pusers:
        em = u["email"].lower()
        enrs = enr_by_email.get(em, [])
        crts = cert_by_email.get(em, [])
        in_prog = sum(1 for e in enrs if e.get("status") == "in_progress")
        passed = sum(1 for e in enrs if e.get("status") == "passed")
        total_in_progress += in_prog
        total_passed += passed
        total_certs += len(crts)
        rows.append({
            "user_id": u["id"],
            "email": em,
            "name": u.get("name") or em,
            "role": u.get("role") or "trainee",
            "status": u.get("status") or "active",
            "external": bool(u.get("external")),
            "enrollments": [{
                "id": e["id"],
                "course_id": e.get("course_id"),
                "course_name": course_names.get(e.get("course_id")) or e.get("course_name") or "",
                "status": e.get("status") or "in_progress",
                "started_at": e.get("started_at") or e.get("created_at"),
                "completed_at": e.get("completed_at"),
                "certificate_no": e.get("certificate_no"),
            } for e in enrs],
            "certificates": [{
                "certificate_no": c.get("certificate_no"),
                "course_name": c.get("course_name"),
                "cert_type": c.get("cert_type"),
                "issued_at": c.get("issued_at"),
                "valid_until": c.get("valid_until"),
                "verify_url": c.get("verify_url"),
                "partner_id": c.get("partner_id"),
            } for c in crts],
            "stats": {"in_progress": in_prog, "passed": passed,
                       "cert_count": len(crts)},
        })

    rows.sort(key=lambda r: (-r["stats"]["cert_count"],
                              -r["stats"]["passed"], r["email"]))
    return {
        "partner_id": pid,
        "partner_name": partner.get("name"),
        "partner_logo_url": partner.get("logo_url"),
        "rows": rows,
        "totals": {
            "users": len(rows),
            "in_progress": total_in_progress,
            "passed": total_passed,
            "certs": total_certs,
        },
    }




@admin_router.delete("/{pid}/users/{uid}")
async def deactivate_partner_user(pid: str, uid: str,
                                     user: dict = Depends(ADMIN_DEP)):
    r = await db.training_partner_users.update_one(
        {"id": uid, "partner_id": pid, "tenant_id": user["tenant_id"]},
        {"$set": {"status": "inactive", "deactivated_at": now_iso()}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "User not found")
    return {"ok": True}


# ---- CSV bulk upload trainees ----
@admin_router.post("/{pid}/users/csv")
async def upload_partner_users_csv(pid: str,
                                      file: UploadFile = File(...),
                                      default_role: str = Form("partner_learner"),
                                      user: dict = Depends(ADMIN_DEP)):
    """Accepts a strict CSV: name,email,phone,department,role.
    `role` column is optional — defaults to partner_learner."""
    partner = await db.training_partners.find_one(
        {"id": pid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not partner:
        raise HTTPException(404, "Partner not found")
    data = await file.read()
    text = data.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    required = {"name", "email"}
    if not required.issubset({(h or "").strip().lower() for h in reader.fieldnames or []}):
        raise HTTPException(400, "CSV must contain at least 'name' and 'email' columns")
    created, skipped, errors = 0, 0, []
    for i, row in enumerate(reader, start=2):
        try:
            name = (row.get("name") or "").strip()
            email = (row.get("email") or "").strip().lower()
            phone = (row.get("phone") or "").strip() or None
            dept = (row.get("department") or "").strip() or None
            role = (row.get("role") or default_role or "partner_learner").strip().lower()
            if role not in PARTNER_USER_ROLES:
                role = "partner_learner"
            if not name or not email:
                errors.append({"line": i, "error": "missing name or email"})
                continue
            if await db.training_partner_users.find_one({"email": email, "partner_id": pid}):
                skipped += 1
                continue
            await db.training_partner_users.insert_one({
                "id": new_id(), "partner_id": pid,
                "tenant_id": user["tenant_id"],
                "email": email, "name": name, "phone": phone,
                "department": dept, "role": role, "status": "active",
                "created_at": now_iso(), "created_by": user["id"],
                "source": "csv",
            })
            created += 1
        except Exception as e:  # noqa: BLE001
            errors.append({"line": i, "error": str(e)})
    await audit(user["tenant_id"], user["id"], "partner.users.csv", pid,
                meta={"created": created, "skipped": skipped,
                       "errors": len(errors)})
    return {"created": created, "skipped_existing": skipped,
             "errors": errors[:50], "error_count": len(errors)}


@admin_router.get("/{pid}/users/template.csv")
async def partner_csv_template(pid: str, user: dict = Depends(ADMIN_DEP)):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["name", "email", "phone", "department", "role"])
    w.writerow(["Dr. Asha K.", "asha.k@example.com", "9876543210",
                 "Pathology", "partner_learner"])
    return StreamingResponse(
        io.BytesIO(buf.getvalue().encode("utf-8")),
        media_type="text/csv",
        headers={"Content-Disposition":
                 'attachment; filename="rescigo-partner-users-template.csv"'},
    )


# ====================================================================
# PARTNER · Auth + portal endpoints (passwordless OTP)
# ====================================================================
class PartnerLoginIn(BaseModel):
    email: EmailStr
    magic: Optional[str] = None


@public_router.post("/auth/login-otp")
async def partner_login_otp(body: PartnerLoginIn):
    """Request OTP. Accepts optional ?magic= token from the onboarding email
    which bypasses OTP and returns the JWT directly."""
    email = body.email.lower().strip()
    pu = await db.training_partner_users.find_one(
        {"email": email, "status": "active"}, {"_id": 0},
    )
    if not pu:
        raise HTTPException(403,
                              "This email is not a registered partner user.")
    if body.magic:
        if pu.get("magic_token") == body.magic:
            # One-shot magic link → activate & issue
            await db.training_partner_users.update_one(
                {"id": pu["id"]},
                {"$set": {"magic_token": None, "magic_used_at": now_iso(),
                           "last_login_at": now_iso()}},
            )
            token = _partner_token(pu)
            return {"access_token": token, "token_type": "bearer",
                     "user": _partner_user_public(pu), "via": "magic"}
    otp = _otp()
    ch_id = new_id()
    from passlib.hash import bcrypt as _b
    await db.partner_login_otps.insert_one({
        "id": ch_id, "partner_user_id": pu["id"], "email": email,
        "otp_hash": _b.hash(otp),
        "expires_at": (datetime.now(timezone.utc)
                        + timedelta(minutes=OTP_TTL_MINUTES)).isoformat(),
        "created_at": now_iso(), "attempts": 0,
    })
    # Send via Resend (best-effort)
    try:
        from email_service import send_email
        html = (f"<div style='font-family:sans-serif'>Your Rescigo Partner "
                f"portal verification code is <h1 style='letter-spacing:8px;"
                f"color:#0B2B66'>{otp}</h1>Valid for "
                f"{OTP_TTL_MINUTES} minutes.</div>")
        await send_email(to=email,
                          subject=f"Rescigo Partner Portal · OTP {otp}",
                          html=html, template_kind="login_otp",
                          tenant_id=pu["tenant_id"], related_id=ch_id,
                          related_kind="partner_login_otp")
    except Exception:  # noqa: BLE001
        pass
    return {"challenge_id": ch_id, "email": email,
             "ttl_seconds": OTP_TTL_MINUTES * 60,
             "message": f"OTP sent to {email}"}


class PartnerVerifyIn(BaseModel):
    challenge_id: str
    otp: str


@public_router.post("/auth/login-verify")
async def partner_login_verify(body: PartnerVerifyIn):
    from passlib.hash import bcrypt as _b
    ch = await db.partner_login_otps.find_one({"id": body.challenge_id}, {"_id": 0})
    if not ch:
        raise HTTPException(401, "Invalid challenge")
    if datetime.fromisoformat(ch["expires_at"]) < datetime.now(timezone.utc):
        raise HTTPException(401, "OTP expired — request a new one")
    if ch.get("attempts", 0) >= 5:
        raise HTTPException(401, "Too many attempts")
    if not _b.verify(body.otp.strip(), ch["otp_hash"]):
        await db.partner_login_otps.update_one(
            {"id": body.challenge_id}, {"$inc": {"attempts": 1}},
        )
        raise HTTPException(401, "Incorrect OTP")
    pu = await db.training_partner_users.find_one(
        {"id": ch["partner_user_id"]}, {"_id": 0},
    )
    await db.training_partner_users.update_one(
        {"id": pu["id"]}, {"$set": {"last_login_at": now_iso()}},
    )
    await db.partner_login_otps.delete_one({"id": body.challenge_id})
    token = _partner_token(pu)
    return {"access_token": token, "token_type": "bearer",
             "user": _partner_user_public(pu)}


def _partner_user_public(pu: dict) -> dict:
    return {
        "id": pu["id"], "email": pu["email"], "name": pu.get("name"),
        "role": pu.get("role"), "partner_id": pu["partner_id"],
        "department": pu.get("department"),
    }


# -------------------------------- Partner portal --------------------------------
def _require_partner_admin(pu: dict):
    if pu.get("role") not in ("partner_admin", "partner_manager"):
        raise HTTPException(403, "Only partner admins/managers can perform this")


@partner_router.get("/me")
async def partner_me(pu: dict = Depends(get_current_partner_user)):
    partner = await db.training_partners.find_one(
        {"id": pu["partner_id"]}, {"_id": 0},
    )
    return {"user": _partner_user_public(pu), "partner": partner}


@partner_router.get("/dashboard")
async def partner_dashboard(pu: dict = Depends(get_current_partner_user)):
    pid = pu["partner_id"]
    total_users = await db.training_partner_users.count_documents(
        {"partner_id": pid}
    )
    active_users = await db.training_partner_users.count_documents(
        {"partner_id": pid, "status": "active"}
    )
    pending_users = await db.training_partner_users.count_documents(
        {"partner_id": pid, "status": "pending"}
    )
    # Enrolments linked to this partner's users
    emails = await db.training_partner_users.find(
        {"partner_id": pid}, {"_id": 0, "email": 1},
    ).to_list(5000)
    email_list = [e["email"] for e in emails]
    total_enrol = await db.training_enrollments.count_documents(
        {"trainee_email": {"$in": email_list}} if email_list else {"_id": None}
    )
    passed = await db.training_enrollments.count_documents(
        {"trainee_email": {"$in": email_list}, "status": "passed"}
        if email_list else {"_id": None}
    )
    in_progress = await db.training_enrollments.count_documents(
        {"trainee_email": {"$in": email_list}, "status": "in_progress"}
        if email_list else {"_id": None}
    )
    cert_count = await db.certificates.count_documents(
        {"recipient_email": {"$in": email_list}} if email_list else {"_id": None}
    )
    # Expiring in next 30d
    soon = (datetime.now(timezone.utc) + timedelta(days=30)).date().isoformat()
    expiring = await db.certificates.count_documents({
        "recipient_email": {"$in": email_list},
        "valid_until": {"$lte": soon, "$gte": datetime.now(timezone.utc).date().isoformat()},
    }) if email_list else 0
    completion_pct = round(100 * passed / max(total_enrol, 1), 1)
    return {
        "total_users": total_users, "active_users": active_users,
        "pending_users": pending_users,
        "total_enrollments": total_enrol,
        "in_progress": in_progress, "passed": passed,
        "completion_pct": completion_pct,
        "certificate_count": cert_count,
        "expiring_30d": expiring,
    }


@partner_router.get("/users")
async def partner_list_users(pu: dict = Depends(get_current_partner_user)):
    return await db.training_partner_users.find(
        {"partner_id": pu["partner_id"]},
        {"_id": 0, "magic_token": 0, "otp_hash": 0},
    ).sort("created_at", -1).to_list(2000)


class PartnerUserIn(BaseModel):
    name: str
    email: EmailStr
    phone: Optional[str] = None
    department: Optional[str] = None
    role: str = "partner_learner"


@partner_router.post("/users")
async def partner_add_user(body: PartnerUserIn,
                              pu: dict = Depends(get_current_partner_user)):
    _require_partner_admin(pu)
    if body.role not in PARTNER_USER_ROLES:
        raise HTTPException(400, f"role must be one of {PARTNER_USER_ROLES}")
    email = body.email.lower().strip()
    if await db.training_partner_users.find_one(
        {"email": email, "partner_id": pu["partner_id"]},
    ):
        raise HTTPException(400, "User already exists for this partner")
    uid = new_id()
    await db.training_partner_users.insert_one({
        "id": uid, "partner_id": pu["partner_id"],
        "tenant_id": pu["tenant_id"],
        "email": email, "name": body.name, "phone": body.phone,
        "department": body.department, "role": body.role,
        "status": "active", "created_at": now_iso(),
        "created_by": pu["id"], "source": "partner_admin",
    })
    return await db.training_partner_users.find_one({"id": uid}, {"_id": 0})


@partner_router.delete("/users/{uid}")
async def partner_deactivate_user(uid: str,
                                     pu: dict = Depends(get_current_partner_user)):
    _require_partner_admin(pu)
    r = await db.training_partner_users.update_one(
        {"id": uid, "partner_id": pu["partner_id"]},
        {"$set": {"status": "inactive", "deactivated_at": now_iso()}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "User not found")
    return {"ok": True}


@partner_router.get("/progress")
async def partner_progress(pu: dict = Depends(get_current_partner_user)):
    """Course progress for every learner under this partner."""
    emails = [e["email"] async for e in db.training_partner_users.find(
        {"partner_id": pu["partner_id"]}, {"_id": 0, "email": 1},
    )]
    if not emails:
        return []
    return await db.training_enrollments.find(
        {"trainee_email": {"$in": emails}}, {"_id": 0},
    ).sort("created_at", -1).to_list(5000)


@partner_router.get("/certificates")
async def partner_certificates(pu: dict = Depends(get_current_partner_user)):
    emails = [e["email"] async for e in db.training_partner_users.find(
        {"partner_id": pu["partner_id"]}, {"_id": 0, "email": 1},
    )]
    if not emails:
        return []
    return await db.certificates.find(
        {"recipient_email": {"$in": emails}}, {"_id": 0},
    ).sort("issued_at", -1).to_list(5000)


@partner_router.get("/branding")
async def partner_branding(pu: dict = Depends(get_current_partner_user)):
    p = await db.training_partners.find_one(
        {"id": pu["partner_id"]}, {"_id": 0},
    )
    if not p:
        raise HTTPException(404, "Partner not found")
    return {k: p.get(k) for k in (
        "name", "slug", "logo_url", "partner_logo_1_url", "partner_logo_2_url",
        "primary_color", "banner_url", "intro_message", "website", "region",
        "address", "contact_email", "contact_phone",
    )}


class PartnerBrandingIn(BaseModel):
    logo_url: Optional[str] = None
    partner_logo_1_url: Optional[str] = None
    partner_logo_2_url: Optional[str] = None
    primary_color: Optional[str] = None
    banner_url: Optional[str] = None
    intro_message: Optional[str] = None
    website: Optional[str] = None


@partner_router.put("/branding")
async def partner_branding_update(body: PartnerBrandingIn,
                                     pu: dict = Depends(get_current_partner_user)):
    _require_partner_admin(pu)
    up = {k: v for k, v in body.dict(exclude_unset=True).items() if v is not None}
    if up:
        up["updated_at"] = now_iso()
        await db.training_partners.update_one(
            {"id": pu["partner_id"]}, {"$set": up},
        )
    return await db.training_partners.find_one({"id": pu["partner_id"]}, {"_id": 0})


@partner_router.get("/programs")
async def partner_programs(pu: dict = Depends(get_current_partner_user)):
    """Courses assigned to this partner OR published globally for the partner's category."""
    p = await db.training_partners.find_one(
        {"id": pu["partner_id"]}, {"_id": 0, "assigned_course_ids": 1},
    )
    assigned = (p or {}).get("assigned_course_ids") or []
    q = {"tenant_id": pu["tenant_id"], "status": "published"}
    if assigned:
        q = {"$or": [
            {"tenant_id": pu["tenant_id"], "id": {"$in": assigned}},
            {"tenant_id": pu["tenant_id"], "status": "published"},
        ]}
    return await db.training_courses.find(q, {"_id": 0}).sort("order", 1).to_list(500)


@partner_router.get("/audit-logs")
async def partner_audit_logs(pu: dict = Depends(get_current_partner_user)):
    _require_partner_admin(pu)
    return await db.audit_logs.find(
        {"tenant_id": pu["tenant_id"], "meta.partner_id": pu["partner_id"]},
        {"_id": 0},
    ).sort("created_at", -1).to_list(500)


# ====================================================================
# PUBLIC · Co-branded hospital landing
# ====================================================================
@public_router.get("/hospital/{slug}")
async def hospital_landing(slug: str):
    """Returns the public co-branded payload for /training/hospital/{slug}:
    partner branding + assigned/public course catalog + verification URL."""
    partner = await db.training_partners.find_one(
        {"slug": slug, "status": "active"}, {"_id": 0},
    )
    if not partner:
        raise HTTPException(404, "Partner not found")
    assigned = partner.get("assigned_course_ids") or []
    course_q: dict = {"tenant_id": partner["tenant_id"], "status": "published"}
    if assigned:
        course_q = {"tenant_id": partner["tenant_id"],
                     "id": {"$in": assigned}}
    courses = await db.training_courses.find(course_q, {"_id": 0}).sort("order", 1).to_list(100)
    return {
        "partner": {k: partner.get(k) for k in (
            "id", "name", "slug", "category", "tier", "logo_url",
            "partner_logo_1_url", "partner_logo_2_url", "primary_color",
            "banner_url", "intro_message", "website", "region", "address",
            "contact_email", "contact_phone", "compliance_officer_name",
        )},
        "courses": courses,
        "course_count": len(courses),
    }
