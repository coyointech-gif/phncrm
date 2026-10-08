"""Iter 250 · Page Images CMS — one place to swap any marketing image.

Registry below lists every public page → section → image slot. Admin
picks page/section/slot and pastes a URL; public pages read the merged
map. Services-page slots map onto the legacy `services_page` config so
the older /services settings screen stays in sync.
"""
from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, now_iso, audit, require_roles, ROLE_SUPERADMIN, ROLE_ADMIN
from services_page_cms_routes import DEFAULTS as SERVICES_DEFAULTS, CONFIG_KEY as SERVICES_KEY

CONFIG_KEY = "page_images"
PUBLIC_TENANT = "tenant_rescigo_default"
U = "https://images.unsplash.com/"
GEN = "https://static.prod-images.emergentagent.com/jobs/de359dc7-b870-46d7-8cc8-eee50ec58aa9/images/"


def _s(key, label, default, hint=None, legacy=None):
    return {"key": key, "label": label, "default": default, "hint": hint, "legacy": legacy}


REGISTRY = [
    {"slug": "services", "label": "Services (/services)", "path": "/services", "sections": [
        {"key": "hero", "label": "Hero", "slots": [
            _s("main", "Hero image", SERVICES_DEFAULTS["hero_image_url"], "4:5 portrait works best", "hero_image_url")]},
        {"key": "pillars", "label": "Service pillars", "slots": [
            _s("health", "Health Services card", SERVICES_DEFAULTS["pillar_health_image_url"], legacy="pillar_health_image_url"),
            _s("hygiene", "Hygiene Services card", SERVICES_DEFAULTS["pillar_hygiene_image_url"], legacy="pillar_hygiene_image_url"),
            _s("bmw", "Biomedical Waste card", SERVICES_DEFAULTS["pillar_bmw_image_url"], legacy="pillar_bmw_image_url")]},
    ]},
    {"slug": "partner", "label": "Partner with us (/partner)", "path": "/partner", "sections": [
        {"key": "hero", "label": "Hero", "slots": [
            _s("main", "Hero image", U + "photo-1631815588090-d4bfec5b1ccb?auto=format&fit=crop&w=1200&q=70", "5:4 landscape")]},
        {"key": "categories", "label": "Partner categories", "slots": [
            _s("pharmacy", "Pharmacy Partners", U + "photo-1587854692152-cbe660dbde88?auto=format&fit=crop&w=800&q=70"),
            _s("diagnostic_lab", "Diagnostic Laboratory Partners", U + "photo-1579165466741-7f35e4755660?auto=format&fit=crop&w=800&q=70"),
            _s("ambulance", "Ambulance Partners", U + "photo-1587745416684-47953f16f02f?auto=format&fit=crop&w=800&q=70"),
            _s("hospital_clinic", "Hospital & Clinic Partners", U + "photo-1587351021355-a479a299d2f9?auto=format&fit=crop&w=800&q=70")]},
    ]},
    {"slug": "partner-hygiene", "label": "Hygiene Partners (/partner-hygiene)", "path": "/partner-hygiene", "sections": [
        {"key": "hero", "label": "Hero", "slots": [
            _s("main", "Hero image", U + "photo-1584622650111-993a426fbf0a?auto=format&fit=crop&w=1200&q=70", "4:5 portrait")]},
        {"key": "opportunities", "label": "Service opportunities", "slots": [
            _s("home_deep_cleaning", "Home Deep Cleaning", U + "photo-1581578731548-c64695cc6952?auto=format&fit=crop&w=800&q=70"),
            _s("bathroom_kitchen", "Bathroom & Kitchen Cleaning", U + "photo-1584622650111-993a426fbf0a?auto=format&fit=crop&w=800&q=70"),
            _s("upholstery", "Sofa, Mattress & Upholstery", U + "photo-1527515637462-cff94eecc1ac?auto=format&fit=crop&w=800&q=70"),
            _s("office_commercial", "Office & Commercial Cleaning", U + "photo-1521737604893-d14cc237f11d?auto=format&fit=crop&w=800&q=70"),
            _s("healthcare_facility", "Healthcare Facility Cleaning", U + "photo-1587351021355-a479a299d2f9?auto=format&fit=crop&w=800&q=70"),
            _s("water_tank", "Water Tank & Specialised", U + "photo-1536337005238-94b997371b40?auto=format&fit=crop&w=800&q=70")]},
    ]},
    {"slug": "partner-bmw", "label": "Waste Management Partners (/partner-bmw)", "path": "/partner-bmw", "sections": [
        {"key": "hero", "label": "Hero", "slots": [
            _s("main", "Hero image", GEN + "66e6e9d33b8ba6b121b82ba9d67814ff716b6fd87e38c45c41ea771929f2be50.jpeg", "3:2 landscape")]},
        {"key": "opportunities", "label": "Partner opportunities", "slots": [
            _s("biomedical", "Biomedical Waste Collection", GEN + "e15d24ca1e6257c50a1681eda30dc585d5df42db7cf40c72c9beae803a77da76.jpeg"),
            _s("sanitary", "Sanitary & Hygiene Waste", GEN + "625e152de9aeda5fa6321a786c5e4af532ea1aa4ee327a07380ebaa1951c2859.jpeg"),
            _s("institutional", "Institutional Waste Management", GEN + "9bf740aeb1bab3405ff16d8e9c47e57886c883773606f7d44f202adbe4efac17.jpeg"),
            _s("logistics", "Collection & Logistics", GEN + "a5f3d629a4cc045c57117044ff0c1108ed05fb13b66337428e6f4a72bf5284dd.jpeg")]},
    ]},
]
PAGES = {p["slug"]: p for p in REGISTRY}

public_router = APIRouter(prefix="/public/page-images", tags=["page-images-public"])
admin_router = APIRouter(prefix="/admin/page-images", tags=["page-images-admin"])
ADMIN_DEP = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN)


async def _cfg(tenant_id: str, key: str) -> dict:
    doc = await db.site_configs.find_one({"tenant_id": tenant_id, "key": key}, {"_id": 0, "config": 1})
    return (doc or {}).get("config") or {}


async def _resolve(tenant_id: str, page: dict) -> list:
    overrides = (await _cfg(tenant_id, CONFIG_KEY)).get(page["slug"]) or {}
    legacy = await _cfg(tenant_id, SERVICES_KEY) if page["slug"] == "services" else {}
    sections = []
    for sec in page["sections"]:
        slots = []
        for sl in sec["slots"]:
            k = f'{sec["key"]}.{sl["key"]}'
            url = legacy.get(sl["legacy"]) if sl["legacy"] else overrides.get(k)
            slots.append({"key": sl["key"], "label": sl["label"], "hint": sl["hint"],
                          "default": sl["default"], "url": url or sl["default"],
                          "overridden": bool(url) and url != sl["default"]})
        sections.append({"key": sec["key"], "label": sec["label"], "slots": slots})
    return sections


def _page_or_404(slug: str) -> dict:
    page = PAGES.get(slug)
    if not page:
        raise HTTPException(404, "Unknown page")
    return page


@public_router.get("/{slug}")
async def public_get(slug: str):
    page = _page_or_404(slug)
    sections = await _resolve(PUBLIC_TENANT, page)
    return {"page": slug, "images": {f'{s["key"]}.{sl["key"]}': sl["url"]
                                     for s in sections for sl in s["slots"]}}


@admin_router.get("")
async def admin_list(user: dict = Depends(ADMIN_DEP)):
    return {"pages": [{"slug": p["slug"], "label": p["label"], "path": p["path"],
                       "sections": await _resolve(user["tenant_id"], p)} for p in REGISTRY]}


class SlotIn(BaseModel):
    page: str
    section: str
    slot: str
    url: Optional[str] = Field(default=None, max_length=600)


async def _write(tid: str, key: str, field: str, value: Optional[str], uid: str, nested: Optional[str] = None):
    cfg = await _cfg(tid, key)
    target = cfg.setdefault(nested, {}) if nested else cfg
    if value:
        target[field] = value
    else:
        target.pop(field, None)
    await db.site_configs.update_one(
        {"tenant_id": tid, "key": key},
        {"$set": {"config": cfg, "updated_at": now_iso(), "updated_by": uid},
         "$setOnInsert": {"tenant_id": tid, "key": key, "created_at": now_iso()}},
        upsert=True,
    )


@admin_router.put("")
async def admin_put(body: SlotIn, user: dict = Depends(ADMIN_DEP)):
    page = _page_or_404(body.page)
    sec = next((s for s in page["sections"] if s["key"] == body.section), None)
    slot = next((s for s in (sec or {}).get("slots", []) if s["key"] == body.slot), None)
    if not slot:
        raise HTTPException(404, "Unknown section or image slot")
    url = (body.url or "").strip() or None
    if url and not (url.startswith("https://") or url.startswith("http://") or url.startswith("/")):
        raise HTTPException(400, "Image URL must start with https://, http:// or /")
    tid = user["tenant_id"]
    if slot["legacy"]:
        await _write(tid, SERVICES_KEY, slot["legacy"], url, user["id"])
    else:
        await _write(tid, CONFIG_KEY, f"{body.section}.{body.slot}", url, user["id"], nested=body.page)
    await audit(tid, user["id"], "cms.page_images.update", body.page,
                meta={"section": body.section, "slot": body.slot, "reset": url is None})
    sections = await _resolve(tid, page)
    return next(sl for s in sections if s["key"] == body.section for sl in s["slots"] if sl["key"] == body.slot)
