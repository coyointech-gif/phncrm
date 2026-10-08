"""Services-page CMS (iter 248).

Powers the public `/services` landing. One single JSON document stored
in `site_configs` under key='services_page'. Public GET for the
front-end to render, admin GET+PUT for superadmin / admin to edit the
hero image, floating cards, pillar images, partner logos strip and the
localised cities row.
"""
from __future__ import annotations

from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, HttpUrl

from core import (
    db, now_iso, audit, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN,
)

CONFIG_KEY = "services_page"

DEFAULTS = {
    "hero_image_url": (
        "https://images.unsplash.com/photo-1631217868264-e5b90bb7e133"
        "?auto=format&fit=crop&w=1200&q=70"
    ),
    "hero_image_alt": "Doctor consulting with a family at home",
    "pillar_health_image_url": (
        "https://images.unsplash.com/photo-1612531386530-97286d97c2d2"
        "?auto=format&fit=crop&w=800&q=70"
    ),
    "pillar_hygiene_image_url": (
        "https://images.unsplash.com/photo-1584820927498-cfe5211fd8bf"
        "?auto=format&fit=crop&w=800&q=70"
    ),
    "pillar_bmw_image_url": (
        "https://images.unsplash.com/photo-1583912086096-8c60d75a53f9"
        "?auto=format&fit=crop&w=800&q=70"
    ),
    "signup_url": "/me/login",
    "login_url":  "/me/login",
    "partner_logos": [],   # [{name, logo_url, alt}]
    "cities": [
        {"name": "Thiruvananthapuram", "slug": "trivandrum"},
        {"name": "Kochi",              "slug": "kochi"},
        {"name": "Kottayam",           "slug": "kottayam"},
    ],
}


class PartnerLogoIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    logo_url: str = Field(min_length=4, max_length=600)
    alt: Optional[str] = None


class CityChipIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    slug: str = Field(min_length=1, max_length=60)


class ServicesPageIn(BaseModel):
    hero_image_url: Optional[str] = Field(default=None, max_length=600)
    hero_image_alt: Optional[str] = None
    pillar_health_image_url:  Optional[str] = Field(default=None, max_length=600)
    pillar_hygiene_image_url: Optional[str] = Field(default=None, max_length=600)
    pillar_bmw_image_url:     Optional[str] = Field(default=None, max_length=600)
    signup_url: Optional[str] = None
    login_url:  Optional[str] = None
    partner_logos: Optional[List[PartnerLogoIn]] = None
    cities:        Optional[List[CityChipIn]] = None


public_router = APIRouter(prefix="/public/services-page",
                            tags=["services-page-public"])
admin_router  = APIRouter(prefix="/admin/services-page",
                            tags=["services-page-admin"])

ADMIN_DEP = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN)


async def _load(tenant_id: str) -> dict:
    doc = await db.site_configs.find_one(
        {"tenant_id": tenant_id, "key": CONFIG_KEY},
        {"_id": 0, "config": 1},
    )
    cfg = (doc or {}).get("config") or {}
    out = {**DEFAULTS, **cfg}
    # Normalise shapes just in case someone edited the raw doc.
    out["partner_logos"] = [p for p in (out.get("partner_logos") or []) if p]
    out["cities"]        = [c for c in (out.get("cities") or []) if c]
    return out


@public_router.get("")
async def public_get():
    # Services page is global marketing — read from the default tenant.
    return await _load("tenant_rescigo_default")


@admin_router.get("")
async def admin_get(user: dict = Depends(ADMIN_DEP)):
    return await _load(user["tenant_id"])


@admin_router.put("")
async def admin_put(body: ServicesPageIn, user: dict = Depends(ADMIN_DEP)):
    tid = user["tenant_id"]
    patch = {k: v for k, v in body.model_dump().items() if v is not None}
    if not patch:
        raise HTTPException(400, "No fields to update")
    # Serialise pydantic sub-models into plain dicts before writing.
    if "partner_logos" in patch:
        patch["partner_logos"] = [
            p if isinstance(p, dict) else p.model_dump() for p in patch["partner_logos"]
        ]
    if "cities" in patch:
        patch["cities"] = [
            c if isinstance(c, dict) else c.model_dump() for c in patch["cities"]
        ]
    existing = await db.site_configs.find_one(
        {"tenant_id": tid, "key": CONFIG_KEY}, {"_id": 0, "config": 1}
    )
    cur_cfg = (existing or {}).get("config") or {}
    new_cfg = {**cur_cfg, **patch}
    await db.site_configs.update_one(
        {"tenant_id": tid, "key": CONFIG_KEY},
        {"$set": {"config": new_cfg, "updated_at": now_iso(),
                   "updated_by": user["id"]},
          "$setOnInsert": {"tenant_id": tid, "key": CONFIG_KEY,
                             "created_at": now_iso()}},
        upsert=True,
    )
    await audit(tid, user["id"], "cms.services_page.update",
                 "services_page", meta={"fields": list(patch.keys())})
    return await _load(tid)
