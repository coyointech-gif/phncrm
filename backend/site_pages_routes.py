"""Admin-controlled visibility for public marketing pages.

Single document in `db.site_settings` keyed by tenant_id holds a map:
  { "page_path": bool }

Default (no document): every page is enabled. Disabling a page hides its
nav link AND replaces the page body with a "coming soon" placeholder.
"""
import os
from typing import Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from core import db, require_roles, now_iso, audit

public_router = APIRouter(prefix="/public/site-pages", tags=["site-pages-public"])
admin_router = APIRouter(prefix="/admin/site-pages", tags=["site-pages-admin"])

ADMIN_DEP = require_roles("superadmin", "admin")
DEFAULT_TENANT = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")

# Canonical catalog of toggleable pages (display order = render order)
SITE_PAGES = [
    # Main
    {"path": "/",                    "label": "Home",                "group": "Main"},
    {"path": "/contact",             "label": "Contact",             "group": "Main"},

    # Solutions
    {"path": "/for-government",      "label": "For Government",      "group": "Solutions"},
    {"path": "/for-companies",       "label": "For Companies",       "group": "Solutions"},
    {"path": "/for-healthcare",      "label": "For Healthcare",      "group": "Solutions"},
    {"path": "/training",            "label": "Training & Certification Academy", "group": "Solutions"},

    # Resources
    {"path": "/newsroom",            "label": "Newsroom",            "group": "Resources"},
    {"path": "/white-papers",        "label": "White Papers",        "group": "Resources"},
    {"path": "/csr-sustainability",  "label": "CSR & Sustainability", "group": "Resources"},
    {"path": "/security-compliance", "label": "Security & Compliance", "group": "Resources"},
    {"path": "/investors",           "label": "Investor Relations",  "group": "Resources"},

    # Engagement
    {"path": "/game",                "label": "Segregation Challenge (Game)", "group": "Engagement"},
    {"path": "/training/verify",     "label": "Certificate Verification", "group": "Engagement"},
    {"path": "/register",            "label": "Public Register",     "group": "Engagement"},

    # Legal
    {"path": "/terms",               "label": "Terms of Service",    "group": "Legal"},
    {"path": "/refund",              "label": "Refund Policy",       "group": "Legal"},
    {"path": "/privacy",             "label": "Privacy Policy",      "group": "Legal"},
]


async def _get_doc(tenant_id: str) -> dict:
    return await db.site_settings.find_one(
        {"tenant_id": tenant_id}, {"_id": 0},
    ) or {"tenant_id": tenant_id, "pages": {}}


def _resolve(doc_pages: Dict[str, bool]) -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for p in SITE_PAGES:
        out[p["path"]] = {
            **p,
            "enabled": bool(doc_pages.get(p["path"], True)),  # default ON
        }
    return out


# ----------- Public ----------- (no auth — used by the public nav)
@public_router.get("")
async def public_site_pages():
    doc = await _get_doc(DEFAULT_TENANT)
    pages = _resolve(doc.get("pages") or {})
    return {p: v["enabled"] for p, v in pages.items()}


# ----------- Admin -----------
@admin_router.get("")
async def admin_list_site_pages(user: dict = Depends(ADMIN_DEP)):
    doc = await _get_doc(user["tenant_id"])
    return {"pages": list(_resolve(doc.get("pages") or {}).values())}


class ToggleIn(BaseModel):
    path: str
    enabled: bool


@admin_router.put("/toggle")
async def toggle_site_page(body: ToggleIn, user: dict = Depends(ADMIN_DEP)):
    if body.path not in {p["path"] for p in SITE_PAGES}:
        raise HTTPException(400, "Unknown page path")
    await db.site_settings.update_one(
        {"tenant_id": user["tenant_id"]},
        {"$set": {f"pages.{body.path}": body.enabled,
                   "updated_at": now_iso(),
                   "updated_by_id": user["id"]}},
        upsert=True,
    )
    await audit(user["tenant_id"], user["id"], "site-page.toggle", body.path,
                meta={"enabled": body.enabled})
    return {"ok": True, "path": body.path, "enabled": body.enabled}
