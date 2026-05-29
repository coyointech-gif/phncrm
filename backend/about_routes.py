"""CMS-editable About Us content.

Single document in `db.about_content` keyed by tenant_id. The public
endpoint returns the document (or sensible defaults if none exists yet);
the admin endpoint lets superadmin/admin edit any field.

Schema is forgiving on purpose — fields are all optional strings/lists, so
adding/removing sections from the frontend never requires a migration.
"""
import logging
import os
from typing import Optional, List

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from core import db, require_roles, now_iso, audit

logger = logging.getLogger("about")

public_router = APIRouter(prefix="/public/about", tags=["about-public"])
admin_router = APIRouter(prefix="/admin/about", tags=["about-admin"])
ADMIN_DEP = require_roles("superadmin", "admin")

DEFAULT_TENANT = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")

# ============================================================
# Defaults — surfaced verbatim if no doc exists yet so /about is
# never blank, even on a brand-new tenant.
# ============================================================
DEFAULTS = {
    "hero_eyebrow": "About Rescigo",
    "hero_title": "A civic ecosystem where no citizen is left behind.",
    "hero_subtitle": "Smart, scientific, and sustainable public services — built for local governments, institutions and communities.",

    "ceo_name": "Lekshmi Manjunath",
    "ceo_title": "Founder & CEO · React Disaster Management Solutions",
    "ceo_photo_url": "https://customer-assets.emergentagent.com/job_rescigo-master-panel/artifacts/cneoe4gi_ceo.webp",
    "ceo_section_title": "A Social Entrepreneur Committed to Civic Transformation",
    "ceo_section_body": (
        "At the heart of Rescigo is the unwavering vision of its founder and CEO, Lekshmi — a passionate "
        "social entrepreneur, disaster management professional, and civic innovator who believes that real "
        "change begins with responsible systems and empowered communities.\n\n"
        "Lekshmi founded React Disaster Management Solutions with a clear mission: to build smarter, "
        "safer, and cleaner communities by combining grassroots impact with scalable systems. Through "
        "Rescigo, she channeled this mission into a powerful civic platform — offering smart waste "
        "management, disaster preparedness, and digital governance solutions."
    ),
    "ceo_quote": (
        "To build a civic ecosystem where no citizen is left behind — where services are scientific, "
        "systems are sustainable, and communities are truly empowered."
    ),

    "legacy_section_title": "A Growing Legacy of Impact in Kerala",
    "legacy_section_body": (
        "Under Lekshmi's leadership, WM by Rescigo has become Kerala's leading biomedical waste "
        "management service for homes and small institutions. She has collaborated with government "
        "departments, healthcare institutions, and local leaders to build a model that is now being "
        "adopted by multiple civic bodies and municipalities."
    ),

    "vision_section_title": "Rescigo — A Vision for Smart Civic Governance",
    "vision_section_body": (
        "Rescigo is not just a brand — it is a mission. Positioned as a cutting-edge civic technology "
        "solution under React Disaster Management Solutions, Rescigo offers intelligent, tech-driven "
        "services tailored for local governments, institutions, and communities.\n\n"
        "Lekshmi's vision through Rescigo is to bridge the gap between citizens and civic administration, "
        "using smart systems that bring transparency, accountability, and scientific thinking into "
        "public services. Whether it's biomedical waste disposal or city-wide sanitation, every Rescigo "
        "initiative is driven by innovation and environmental responsibility."
    ),

    "impact_stats": [
        {"value": "5,000+",  "label": "Households served",     "sub": "Across Kerala"},
        {"value": "100+",    "label": "Healthcare partners",   "sub": "Hospitals & clinics"},
        {"value": "12 LSGDs", "label": "Civic bodies onboarded", "sub": "Government collaborations"},
        {"value": "60 T+",   "label": "Biomedical waste handled", "sub": "Compliantly disposed"},
    ],

    "pillars": [
        {"title": "Scientific systems", "body": "Every workflow is designed around BMW 2016 rules, CPCB norms, and ISO-aligned audit trails."},
        {"title": "Civic empowerment", "body": "Citizens, LSGDs and field staff get the same transparency — through QR-verified pickups and digital trails."},
        {"title": "Tech-first execution", "body": "From OTP-verified deliveries to live tracking, every layer is built on cloud-native infrastructure."},
    ],

    "cta_title": "Partner with Rescigo",
    "cta_body": "Whether you're a municipality, a healthcare institution or a community leader — we'd love to talk.",
    "cta_primary_label": "Talk to us",
    "cta_primary_to": "/contact",
    "cta_secondary_label": "See our solutions",
    "cta_secondary_to": "/for-government",
}


# ============================================================
# Schema
# ============================================================
class StatItem(BaseModel):
    value: str = ""
    label: str = ""
    sub: Optional[str] = ""


class PillarItem(BaseModel):
    title: str = ""
    body: str = ""


class AboutContent(BaseModel):
    hero_eyebrow: Optional[str] = None
    hero_title: Optional[str] = None
    hero_subtitle: Optional[str] = None

    ceo_name: Optional[str] = None
    ceo_title: Optional[str] = None
    ceo_photo_url: Optional[str] = None
    ceo_section_title: Optional[str] = None
    ceo_section_body: Optional[str] = None
    ceo_quote: Optional[str] = None

    legacy_section_title: Optional[str] = None
    legacy_section_body: Optional[str] = None

    vision_section_title: Optional[str] = None
    vision_section_body: Optional[str] = None

    impact_stats: Optional[List[StatItem]] = None
    pillars: Optional[List[PillarItem]] = None

    cta_title: Optional[str] = None
    cta_body: Optional[str] = None
    cta_primary_label: Optional[str] = None
    cta_primary_to: Optional[str] = None
    cta_secondary_label: Optional[str] = None
    cta_secondary_to: Optional[str] = None


# ============================================================
# Helpers
# ============================================================
def _default_tenant(request: Request) -> str:
    return request.headers.get("X-Tenant-Id") or DEFAULT_TENANT


async def _read(tenant_id: str) -> dict:
    doc = await db.about_content.find_one({"tenant_id": tenant_id}, {"_id": 0})
    if not doc:
        return {**DEFAULTS, "tenant_id": tenant_id, "updated_at": None}
    # Fill missing fields from defaults so the page never has blank sections
    merged = {**DEFAULTS}
    for k, v in doc.items():
        if v is None or v == "" or v == []:
            continue
        merged[k] = v
    merged["tenant_id"] = tenant_id
    merged["updated_at"] = doc.get("updated_at")
    return merged


# ============================================================
# Routes
# ============================================================
@public_router.get("")
async def public_about(request: Request):
    return await _read(_default_tenant(request))


@admin_router.get("")
async def admin_about(user: dict = Depends(ADMIN_DEP)):
    return await _read(user["tenant_id"])


@admin_router.put("")
async def update_about(body: AboutContent, user: dict = Depends(ADMIN_DEP)):
    patch = body.model_dump(exclude_unset=True)
    # Normalise: pydantic gives lists-of-models, convert to dicts for storage
    if isinstance(patch.get("impact_stats"), list):
        patch["impact_stats"] = [
            s.model_dump() if isinstance(s, StatItem) else s
            for s in patch["impact_stats"]
        ]
    if isinstance(patch.get("pillars"), list):
        patch["pillars"] = [
            p.model_dump() if isinstance(p, PillarItem) else p
            for p in patch["pillars"]
        ]
    patch["tenant_id"] = user["tenant_id"]
    patch["updated_at"] = now_iso()
    await db.about_content.update_one(
        {"tenant_id": user["tenant_id"]},
        {"$set": patch},
        upsert=True,
    )
    await audit(user["tenant_id"], user["id"], "about.update",
                target="about_content",
                meta={"fields": [k for k in patch.keys() if k not in ("tenant_id", "updated_at")]})
    return await _read(user["tenant_id"])
