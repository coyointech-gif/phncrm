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
from core import SafeCsvWriter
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

from reportlab.lib.units import mm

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


# ---- Invite trainee (NOT an admin — just a learner) ----
class InviteTraineeIn(BaseModel):
    email: EmailStr
    name: str
    phone: Optional[str] = None


@admin_router.post("/{pid}/invite-trainee")
async def invite_partner_trainee(pid: str, body: InviteTraineeIn,
                                    user: dict = Depends(ADMIN_DEP)):
    """Add a trainee/learner (NOT an admin) to this partner. Sends an
    eager-to-learn email with a magic link that drops them straight on
    the course catalog (NOT the partner dashboard)."""
    partner = await db.training_partners.find_one(
        {"id": pid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not partner:
        raise HTTPException(404, "Partner not found")
    email = body.email.lower().strip()
    if await db.training_partner_users.find_one({"email": email, "partner_id": pid}):
        raise HTTPException(400, "This email is already invited for this partner")

    magic = secrets.token_urlsafe(24)
    uid = new_id()
    await db.training_partner_users.insert_one({
        "id": uid, "partner_id": pid, "tenant_id": user["tenant_id"],
        "email": email, "name": body.name, "phone": body.phone,
        "role": "partner_learner", "status": "active",
        "magic_token": magic, "magic_expires_at": (
            datetime.now(timezone.utc) + timedelta(hours=72)
        ).isoformat(),
        "created_at": now_iso(), "created_by": user["id"],
    })

    # Course-catalogue magic link (NOT partner dashboard).
    # We use the production base URL so welcome emails never leak the
    # preview/internal hostname.
    from public_urls import production_base_url
    base = await production_base_url(user.get("tenant_id"))
    next_url = f"{base}/training/home"
    activate_url = (f"{base}/training/hospital/{partner['slug']}/login"
                     f"?magic={magic}&email={email}&next=/training/home")

    # Eager-to-learn email — NOT the dry "activate your account"
    primary = partner.get("primary_color") or "#0B2B66"
    institution = partner.get("name") or "your institution"
    seal_url = (partner.get("custom_authority_seal_url")
                  or partner.get("logo_url") or "")
    seal_block = (
        f'<img src="{seal_url}" alt="{institution}" '
        f'style="height:54px;display:block;margin:0 auto 16px;border-radius:8px;background:#fff;padding:6px"/>'
    ) if seal_url else ""
    course_count = len(partner.get("assigned_course_ids") or [])
    course_line = (
        f"{course_count} curated course"
        + ("s are" if course_count != 1 else " is")
        + " waiting for you"
    ) if course_count else "Premium courses are waiting for you"

    try:
        from email_service import send_email
        html = f"""<!doctype html>
<html><body style="margin:0;background:#F4F7FB;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif;-webkit-font-smoothing:antialiased">
<table cellpadding="0" cellspacing="0" border="0" width="100%" style="background:#F4F7FB;padding:32px 16px">
  <tr><td align="center">
    <table cellpadding="0" cellspacing="0" border="0" width="600" style="background:#fff;border-radius:18px;overflow:hidden;box-shadow:0 8px 30px rgba(11,43,102,0.08)">
      <!-- Hero band -->
      <tr><td style="background:linear-gradient(135deg,{primary} 0%,#051434 100%);padding:40px 36px;text-align:center;color:#fff">
        {seal_block}
        <div style="font-size:11px;letter-spacing:0.28em;text-transform:uppercase;opacity:0.7;margin-bottom:8px">{institution} · Rescigo Academy</div>
        <h1 style="margin:0;font-size:26px;line-height:1.2;font-weight:700">You're in. Time to level up.</h1>
        <p style="margin:14px 0 0;font-size:14px;opacity:0.85;line-height:1.55">{body.name}, {institution} has enrolled you in the Rescigo Biomedical Compliance Academy. Your seat is reserved.</p>
      </td></tr>
      <!-- What's inside -->
      <tr><td style="padding:36px">
        <div style="font-size:11px;letter-spacing:0.22em;text-transform:uppercase;color:{primary};font-weight:600">What's waiting for you</div>
        <h2 style="margin:8px 0 18px;font-size:20px;color:#0F172A">{course_line}.</h2>
        <table cellpadding="0" cellspacing="0" border="0" width="100%">
          <tr>
            <td style="padding:14px 0;border-top:1px solid #E2E8F0;color:#334155;font-size:14px;line-height:1.5">
              <span style="display:inline-block;width:22px;color:{primary};font-weight:700">·</span>
              Self-paced video lessons across BMW Rules 2016, hazardous waste, and segregation
            </td>
          </tr>
          <tr>
            <td style="padding:14px 0;border-top:1px solid #E2E8F0;color:#334155;font-size:14px;line-height:1.5">
              <span style="display:inline-block;width:22px;color:{primary};font-weight:700">·</span>
              Premium QR-verifiable certificate <b>co-branded with {institution}</b>, valid 1 year
            </td>
          </tr>
          <tr>
            <td style="padding:14px 0;border-top:1px solid #E2E8F0;color:#334155;font-size:14px;line-height:1.5">
              <span style="display:inline-block;width:22px;color:{primary};font-weight:700">·</span>
              Take exams when you're ready &mdash; randomised questions, instant grading
            </td>
          </tr>
          <tr>
            <td style="padding:14px 0;border-top:1px solid #E2E8F0;border-bottom:1px solid #E2E8F0;color:#334155;font-size:14px;line-height:1.5">
              <span style="display:inline-block;width:22px;color:{primary};font-weight:700">·</span>
              Recognised across India for NABH, JCI, and pollution-board audits
            </td>
          </tr>
        </table>
        <!-- CTA button -->
        <div style="text-align:center;margin:34px 0 18px">
          <a href="{activate_url}" style="display:inline-block;background:{primary};color:#fff;padding:16px 36px;border-radius:999px;text-decoration:none;font-weight:600;font-size:15px;box-shadow:0 6px 20px {primary}40">
            Start my first course →
          </a>
        </div>
        <p style="margin:0;text-align:center;color:#64748B;font-size:12px">
          One-click sign-in · No password to remember · Activation link valid 72 hours
        </p>
      </td></tr>
      <!-- Motivational stat band -->
      <tr><td style="background:#F8FAFC;padding:24px 36px;border-top:1px solid #E2E8F0">
        <div style="font-size:11px;letter-spacing:0.22em;text-transform:uppercase;color:#64748B">Trusted by</div>
        <div style="font-size:13px;color:#0F172A;margin-top:6px;line-height:1.5">
          <b>1,280+</b> healthcare professionals · <b>14</b> institutions · <b>4</b> Indian states
        </div>
      </td></tr>
      <!-- Footer -->
      <tr><td style="padding:22px 36px;text-align:center;color:#94A3B8;font-size:11px;line-height:1.6">
        Sent by Rescigo Health on behalf of {institution}.<br/>
        If this email reached you in error, please ignore — no account will be activated until you click the button.
      </td></tr>
    </table>
  </td></tr>
</table></body></html>"""
        await send_email(
            to=email,
            subject=f"You're in! Start your first course at {institution}'s Academy",
            html=html, template_kind="trainee_invite",
            tenant_id=user["tenant_id"], related_id=uid,
            related_kind="partner_trainee",
        )
    except Exception:  # noqa: BLE001
        pass

    await audit(user["tenant_id"], user["id"], "partner.trainee.invite", pid,
                meta={"email": email})
    return {"id": uid, "email": email, "magic_token": magic,
             "activate_url": activate_url, "next_url": next_url}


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
    w = SafeCsvWriter(buf)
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


async def _build_partner_login_response(pu: dict) -> dict:
    """Return the partner login response. For partner_learner roles, also
    issue a parallel trainee token + ensure a `training_users` record exists
    so they can use the existing /training/* surface seamlessly."""
    token = _partner_token(pu)
    resp = {"access_token": token, "token_type": "bearer",
             "user": _partner_user_public(pu)}
    if pu.get("role") == "partner_learner":
        from training_routes import _create_trainee_token
        tu = await db.training_users.find_one(
            {"email": pu["email"], "tenant_id": pu["tenant_id"]}, {"_id": 0},
        )
        if not tu:
            tu = {
                "id": new_id(),
                "tenant_id": pu["tenant_id"],
                "email": pu["email"],
                "name": pu.get("name") or pu["email"],
                "phone": pu.get("phone"),
                "user_type": "external",
                "audience_tags": [],
                "verified": True,
                "created_at": now_iso(),
                "source": "partner_invite",
                "partner_id": pu["partner_id"],
            }
            await db.training_users.insert_one(tu)
        resp["trainee_token"] = _create_trainee_token(
            user_type=tu.get("user_type") or "external",
            user_id=tu["id"], email=tu["email"], tenant_id=tu["tenant_id"],
        )
        resp["trainee"] = {
            "id": tu["id"], "email": tu["email"], "name": tu.get("name"),
        }
        resp["redirect"] = "/training/home"
    return resp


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
            resp = await _build_partner_login_response(pu)
            resp["via"] = "magic"
            return resp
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
    return await _build_partner_login_response(pu)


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
    """Surface audit events scoped to this partner.

    Matches either:
      • `target == partner_id`     (current convention)
      • `meta.partner_id`          (forward-compat richer events)

    Enriches each row with `actor_email` (looked up from db.users) and
    aliases `timestamp` → `created_at` for the frontend.
    """
    _require_partner_admin(pu)
    pid = pu["partner_id"]
    rows = await db.audit_logs.find(
        {"tenant_id": pu["tenant_id"],
          "$or": [{"target": pid}, {"meta.partner_id": pid}]},
        {"_id": 0},
    ).sort("timestamp", -1).to_list(500)

    # Bulk-load actor emails
    user_ids = list({r.get("user_id") for r in rows if r.get("user_id")})
    email_map: dict[str, str] = {}
    if user_ids:
        async for u in db.users.find(
            {"id": {"$in": user_ids}}, {"_id": 0, "id": 1, "email": 1},
        ):
            email_map[u["id"]] = u.get("email", "")
    out = []
    for r in rows:
        ts = r.get("timestamp") or r.get("created_at") or ""
        out.append({
            "id": r.get("id"),
            "action": r.get("action"),
            "target": r.get("target"),
            "meta": r.get("meta") or {},
            "ip": r.get("ip", ""),
            "actor_email": email_map.get(r.get("user_id"), ""),
            "created_at": ts,
            "timestamp": ts,
        })
    return out


# ====================================================================
# Partner · Report exports (CSV + PDF)
# ====================================================================
async def _partner_progress_rows(pu: dict) -> list[dict]:
    emails = [e["email"] async for e in db.training_partner_users.find(
        {"partner_id": pu["partner_id"]}, {"_id": 0, "email": 1},
    )]
    if not emails:
        return []
    enrs = await db.training_enrollments.find(
        {"trainee_email": {"$in": emails}}, {"_id": 0},
    ).sort("created_at", -1).to_list(5000)
    user_map: dict[str, str] = {}
    async for u in db.training_partner_users.find(
        {"partner_id": pu["partner_id"]},
        {"_id": 0, "email": 1, "name": 1},
    ):
        user_map[u["email"]] = u.get("name") or ""
    out = []
    for e in enrs:
        out.append({
            "trainee_name": user_map.get(e.get("trainee_email"), ""),
            "trainee_email": e.get("trainee_email", ""),
            "course_name": e.get("course_name", ""),
            "status": e.get("status", ""),
            "progress_pct": e.get("progress_pct") or 0,
            "enrolled_at": (e.get("created_at") or "")[:10],
            "completed_at": (e.get("completed_at") or "")[:10],
            "certificate_no": e.get("certificate_no", ""),
        })
    return out


async def _partner_compliance_rows(pu: dict) -> list[dict]:
    emails = [e["email"] async for e in db.training_partner_users.find(
        {"partner_id": pu["partner_id"]}, {"_id": 0, "email": 1},
    )]
    if not emails:
        return []
    certs = await db.certificates.find(
        {"recipient_email": {"$in": emails}}, {"_id": 0},
    ).sort("issued_at", -1).to_list(5000)
    out = []
    for c in certs:
        out.append({
            "certificate_no": c.get("certificate_no", ""),
            "recipient_name": c.get("recipient_name", ""),
            "recipient_email": c.get("recipient_email", ""),
            "course_name": c.get("course_name", ""),
            "cert_type": c.get("cert_type", ""),
            "issued_at": (c.get("issued_at") or "")[:10],
            "valid_until": c.get("valid_until", ""),
            "verify_url": c.get("verify_url", ""),
            "revoked": "yes" if c.get("revoked") else "no",
        })
    return out


def _csv_response(rows: list[dict], headers: list[tuple[str, str]],
                   filename: str) -> StreamingResponse:
    buf = io.StringIO()
    writer = SafeCsvWriter(buf)
    writer.writerow([label for _, label in headers])
    for r in rows:
        writer.writerow([r.get(key, "") for key, _ in headers])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@partner_router.get("/reports/progress.csv")
async def partner_report_progress_csv(
    pu: dict = Depends(get_current_partner_user),
):
    _require_partner_admin(pu)
    rows = await _partner_progress_rows(pu)
    headers = [
        ("trainee_name", "Trainee Name"),
        ("trainee_email", "Email"),
        ("course_name", "Course"),
        ("status", "Status"),
        ("progress_pct", "Progress %"),
        ("enrolled_at", "Enrolled"),
        ("completed_at", "Completed"),
        ("certificate_no", "Certificate No."),
    ]
    return _csv_response(rows, headers,
                          f"progress_{pu['partner_id'][:8]}.csv")


@partner_router.get("/reports/compliance.csv")
async def partner_report_compliance_csv(
    pu: dict = Depends(get_current_partner_user),
):
    _require_partner_admin(pu)
    rows = await _partner_compliance_rows(pu)
    headers = [
        ("certificate_no", "Certificate No."),
        ("recipient_name", "Recipient"),
        ("recipient_email", "Email"),
        ("course_name", "Course"),
        ("cert_type", "Type"),
        ("issued_at", "Issued"),
        ("valid_until", "Valid Until"),
        ("revoked", "Revoked"),
        ("verify_url", "Verification URL"),
    ]
    return _csv_response(rows, headers,
                          f"compliance_{pu['partner_id'][:8]}.csv")


def _build_report_pdf(title: str, partner_name: str, partner_logo: str,
                       primary_color: str,
                       columns: list[tuple[str, str, float]],
                       rows: list[dict]) -> bytes:
    """Generic A4-portrait tabular PDF with partner header."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.colors import HexColor
    from reportlab.pdfgen import canvas as rl_canvas
    from training_cert_pdf import _fetch_image_bytes
    from reportlab.lib.utils import ImageReader

    buf = io.BytesIO()
    page_w, page_h = A4
    c = rl_canvas.Canvas(buf, pagesize=A4)

    try:
        accent = HexColor(primary_color or "#0B2B66")
    except Exception:  # noqa: BLE001
        accent = HexColor("#0B2B66")

    def _draw_header(page_no: int):
        # Accent bar
        c.setFillColor(accent)
        c.rect(0, page_h - 18 * mm, page_w, 18 * mm, stroke=0, fill=1)
        # Logo
        logo_x = 14 * mm
        if partner_logo:
            data = _fetch_image_bytes(partner_logo)
            if data:
                try:
                    img = ImageReader(io.BytesIO(data))
                    c.drawImage(img, logo_x, page_h - 16 * mm, width=12 * mm,
                                height=12 * mm, mask="auto",
                                preserveAspectRatio=True)
                    logo_x += 16 * mm
                except Exception:  # noqa: BLE001
                    pass
        c.setFillColorRGB(1, 1, 1)
        c.setFont("Helvetica-Bold", 11)
        c.drawString(logo_x, page_h - 8 * mm, partner_name or "Partner Report")
        c.setFont("Helvetica", 8)
        c.drawString(logo_x, page_h - 13 * mm, title)
        c.setFont("Helvetica", 7)
        c.drawRightString(page_w - 14 * mm, page_h - 13 * mm,
                           f"Page {page_no}")
        # Issued meta
        c.setFillColor(HexColor("#5C5A55"))
        c.setFont("Helvetica", 7)
        c.drawString(14 * mm, page_h - 22 * mm,
                      f"Generated {datetime.now(timezone.utc).strftime('%d %b %Y %H:%M UTC')}  ·  "
                      f"Total rows: {len(rows)}")
        # Header row
        y = page_h - 30 * mm
        c.setFillColor(HexColor("#0B2B66"))
        c.setFont("Helvetica-Bold", 8)
        x = 14 * mm
        for _, label, w in columns:
            c.drawString(x, y, label)
            x += w
        c.setStrokeColor(HexColor("#0B2B66"))
        c.setLineWidth(0.5)
        c.line(14 * mm, y - 2, page_w - 14 * mm, y - 2)
        return y - 6 * mm

    page_no = 1
    y = _draw_header(page_no)
    c.setFillColor(HexColor("#1A1A1A"))
    c.setFont("Helvetica", 7.5)
    row_h = 5 * mm
    for r in rows:
        if y < 18 * mm:
            c.setFillColor(HexColor("#5C5A55"))
            c.setFont("Helvetica-Oblique", 6.5)
            c.drawCentredString(page_w / 2, 10 * mm,
                                 "Confidential · partner-issued compliance export")
            c.showPage()
            page_no += 1
            y = _draw_header(page_no)
            c.setFillColor(HexColor("#1A1A1A"))
            c.setFont("Helvetica", 7.5)
        x = 14 * mm
        for key, _, w in columns:
            val = str(r.get(key, "") or "")
            # crude truncation
            max_chars = max(8, int(w / mm * 1.6))
            if len(val) > max_chars:
                val = val[: max_chars - 1] + "…"
            c.drawString(x, y, val)
            x += w
        y -= row_h
    # Footer
    c.setFillColor(HexColor("#5C5A55"))
    c.setFont("Helvetica-Oblique", 6.5)
    c.drawCentredString(page_w / 2, 10 * mm,
                         "Confidential · partner-issued compliance export")
    c.save()
    return buf.getvalue()


async def _partner_brand_for_pdf(pu: dict) -> tuple[str, str, str]:
    p = await db.training_partners.find_one(
        {"id": pu["partner_id"]},
        {"_id": 0, "name": 1, "logo_url": 1, "primary_color": 1},
    ) or {}
    return (p.get("name") or "Partner",
            p.get("logo_url") or "",
            p.get("primary_color") or "#0B2B66")


@partner_router.get("/reports/progress.pdf")
async def partner_report_progress_pdf(
    pu: dict = Depends(get_current_partner_user),
):
    _require_partner_admin(pu)
    rows = await _partner_progress_rows(pu)
    name, logo, color = await _partner_brand_for_pdf(pu)
    cols = [
        ("trainee_name", "Trainee", 38 * mm),
        ("trainee_email", "Email", 50 * mm),
        ("course_name", "Course", 46 * mm),
        ("status", "Status", 20 * mm),
        ("enrolled_at", "Enrolled", 20 * mm),
        ("completed_at", "Completed", 20 * mm),
    ]
    pdf = _build_report_pdf("Course Progress Report", name, logo, color,
                              cols, rows)
    return StreamingResponse(
        iter([pdf]),
        media_type="application/pdf",
        headers={"Content-Disposition":
                 f'attachment; filename="progress_{pu["partner_id"][:8]}.pdf"'},
    )


@partner_router.get("/reports/compliance.pdf")
async def partner_report_compliance_pdf(
    pu: dict = Depends(get_current_partner_user),
):
    _require_partner_admin(pu)
    rows = await _partner_compliance_rows(pu)
    name, logo, color = await _partner_brand_for_pdf(pu)
    cols = [
        ("certificate_no", "Cert No.", 34 * mm),
        ("recipient_name", "Recipient", 36 * mm),
        ("recipient_email", "Email", 50 * mm),
        ("course_name", "Course", 42 * mm),
        ("issued_at", "Issued", 16 * mm),
        ("valid_until", "Valid Until", 16 * mm),
    ]
    pdf = _build_report_pdf("Compliance Certificates Report", name, logo,
                              color, cols, rows)
    return StreamingResponse(
        iter([pdf]),
        media_type="application/pdf",
        headers={"Content-Disposition":
                 f'attachment; filename="compliance_{pu["partner_id"][:8]}.pdf"'},
    )


@partner_router.get("/reports/summary")
async def partner_report_summary(
    pu: dict = Depends(get_current_partner_user),
):
    """Counts rendered above the export buttons."""
    _require_partner_admin(pu)
    progress = await _partner_progress_rows(pu)
    certs = await _partner_compliance_rows(pu)
    return {
        "progress_count": len(progress),
        "compliance_count": len(certs),
        "in_progress": sum(1 for r in progress if r["status"] == "in_progress"),
        "passed": sum(1 for r in progress if r["status"] == "passed"),
        "active_certs": sum(1 for r in certs if r["revoked"] == "no"),
    }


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
