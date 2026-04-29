"""Public marketing surface — homepage lead capture + branding (logo / hero
images / favicon) configurable from System Settings.

Routes:
- POST /api/public/leads          — captures homepage contact form (no-auth)
- GET  /api/leads                 — admin list
- POST /api/leads/{lid}/status    — admin updates status (new|contacted|won|lost)
- GET  /api/public/branding       — public read (used by homepage + login pages)
- PUT  /api/branding              — admin update (logo URLs / hero images / tagline)
"""
from __future__ import annotations

import os
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import (
    db, audit, new_id, now_iso, get_current_user, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN,
)

router = APIRouter(tags=["marketing"])

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _client_ip(request: Request) -> Optional[str]:
    """Behind a proxy/ingress, request.client.host is the in-cluster proxy IP.
    Prefer X-Forwarded-For (first hop) → X-Real-IP → fallback."""
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    real = request.headers.get("x-real-ip")
    if real:
        return real.strip()
    return request.client.host if request.client else None


def _default_tenant(request: Request) -> str:
    return request.headers.get("X-Tenant-Id") or os.environ.get(
        "DEFAULT_TENANT_ID", "tenant_rescigo_default",
    )


# ---------- Leads ----------
class LeadIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=6, max_length=20)
    email: Optional[str] = None
    organisation: Optional[str] = None
    role: Optional[str] = "other"  # customer|institution|partner|franchise|government|other
    message: Optional[str] = Field(default=None, max_length=2000)
    source: Optional[str] = "homepage"


@router.post("/public/leads")
async def public_create_lead(body: LeadIn, request: Request):
    tid = _default_tenant(request)
    if body.email and not EMAIL_RE.match(body.email):
        raise HTTPException(400, "Invalid email")
    # Idempotent: if a lead with the same phone already exists in this tenant,
    # update its message + bump created_at instead of erroring (CRM blocks
    # admin-side duplicates, but the public form should never hard-fail).
    existing = await db.leads.find_one({"tenant_id": tid, "phone": body.phone.strip()})
    if existing:
        await db.leads.update_one(
            {"id": existing["id"]},
            {"$set": {
                "name": body.name.strip() or existing.get("name"),
                "email": (body.email or existing.get("email") or "").strip().lower(),
                "organisation": (body.organisation or existing.get("organisation") or "").strip(),
                "role": body.role or existing.get("role"),
                "notes": (body.message or existing.get("notes") or ""),  # CRM stores 'notes'
                "source": body.source or existing.get("source") or "homepage",
                "updated_at": now_iso(),
            }},
        )
        return {"success": True, "id": existing["id"], "duplicate": True}
    doc = {
        "id": new_id(),
        "tenant_id": tid,
        "name": body.name.strip(),
        "phone": body.phone.strip(),
        "email": (body.email or "").strip().lower(),
        "organisation": (body.organisation or "").strip(),
        "role": body.role,
        "notes": (body.message or "").strip(),  # match CRM schema
        "source": body.source or "homepage",
        "status": "new",
        "ip": _client_ip(request),
        "user_agent": request.headers.get("user-agent", "")[:300],
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    await db.leads.insert_one(doc)
    await db.audit.insert_one({
        "id": new_id(), "tenant_id": tid, "action": "lead.create.public",
        "target": doc["id"], "actor": "public",
        "meta": {"role": doc["role"], "source": doc["source"]},
        "timestamp": now_iso(),
    })
    return {"success": True, "id": doc["id"]}


# ---------- Branding (logo + favicon + hero images) ----------
DEFAULT_BRANDING = {
    "logo_url": "/brand/rescigo-logo.png",
    "logo_white_url": "/brand/rescigo-logo-white.png",
    "favicon_url": "/brand/favicon.png",
    "tagline": "India's Smart Waste Management Infrastructure",
    "hero_image_url": "",
    "admin_hero_image_url": "",
    "footer_text": "Not just waste collection. A national-grade smart waste operations ecosystem.",
    "company_address": "Trivandrum, Kerala · India",
    "support_email": "support@rescigo.health",
    "support_phone": "",
    "social": {"linkedin": "", "instagram": "", "twitter": "", "youtube": ""},
    # ---- Custom production domain for e-bill / public links (e.g. https://rescigo.in)
    "public_app_url": "",
    # ---- Homepage section copy (all optional; falls back to component defaults)
    "flow_title": "",
    "section_a_title": "",
    "section_a_body": "",
    "section_c_title": "",
    "section_c_body": "",
    "section_c_cta": "",
    "section_c_bullets": [],
    "section_d_title": "",
    "section_d_body": "",
    "section_e_title": "",
    "section_e_body": "",
    "kpi_kg": "",
    "kpi_co2": "",
    "kpi_customers": "",
    "kpi_zones": "",
    "section_f_title": "",
    "section_f_body": "",
    "referral_customer_kicker": "",
    "referral_customer_title": "",
    "referral_customer_body": "",
    "referral_customer_cta": "",
    "referral_partner_kicker": "",
    "referral_partner_title": "",
    "referral_partner_body": "",
    "referral_partner_cta": "",
    "section_g_title": "",
    "store_items": [],
    "section_h_title": "",
    "testimonials": [],
    "section_i_title": "",
    "section_i_body": "",
    # ---- Government portal copy
    "gov_hero_title": "",
    "gov_hero_body": "",
    "gov_map_title": "",
    "gov_map_body": "",
    "gov_jurisdictions": "",
    "gov_zones": "",
    "gov_citizens": "",
    "gov_compliance": "",
    "gov_features_title": "",
    "gov_features_body": "",
    "gov_feat_1_title": "",
    "gov_feat_1_body": "",
    "gov_feat_2_title": "",
    "gov_feat_2_body": "",
    "gov_feat_3_title": "",
    "gov_feat_3_body": "",
    "gov_compliance_title": "",
    "gov_compliance_body": "",
    "gov_compliance_bullets": [],
}


@router.get("/public/branding")
async def public_branding(request: Request):
    """No-auth: returns the active branding for the homepage / login pages."""
    tid = _default_tenant(request)
    doc = await db.branding.find_one({"tenant_id": tid}, {"_id": 0})
    if not doc:
        return DEFAULT_BRANDING
    return {**DEFAULT_BRANDING, **{k: v for k, v in doc.items() if k != "tenant_id"}}


class BrandingIn(BaseModel):
    model_config = {"extra": "allow"}
    # All fields optional — admin can update any subset. Unknown keys are
    # accepted (lets us add new homepage section fields without breaking
    # the contract).
    logo_url: Optional[str] = None
    logo_white_url: Optional[str] = None
    favicon_url: Optional[str] = None
    tagline: Optional[str] = None
    hero_image_url: Optional[str] = None
    admin_hero_image_url: Optional[str] = None
    footer_text: Optional[str] = None
    company_address: Optional[str] = None
    support_email: Optional[str] = None
    support_phone: Optional[str] = None
    social: Optional[dict] = None
    public_app_url: Optional[str] = None


@router.put("/branding")
async def update_branding(
    body: BrandingIn,
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN)),
):
    tid = user["tenant_id"]
    upd = {k: v for k, v in body.model_dump(exclude_none=True).items()}
    upd["updated_at"] = now_iso()
    upd["updated_by"] = user["id"]
    upd["updated_by_name"] = user.get("name")
    await db.branding.update_one(
        {"tenant_id": tid},
        {"$set": {"tenant_id": tid, **upd}},
        upsert=True,
    )
    await audit(tid, user["id"], "branding.update", meta=list(upd.keys()))
    out = await db.branding.find_one({"tenant_id": tid}, {"_id": 0})
    return {**DEFAULT_BRANDING, **(out or {})}


@router.get("/branding")
async def get_branding(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    doc = await db.branding.find_one({"tenant_id": tid}, {"_id": 0})
    return {**DEFAULT_BRANDING, **(doc or {})}
