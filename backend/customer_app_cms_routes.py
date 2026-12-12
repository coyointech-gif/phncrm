"""
Customer App Content Management (CMS)
=====================================
Lets Super Admin control which pages / features are visible in the customer
mobile app, and in what order. Config is per-tenant.

Storage: `customer_app_cms` collection · one document per tenant_id.

Public endpoints:
    GET  /me/cms/customer-app       — customer app fetch (visible only)

Admin endpoints:
    GET  /crm/cms/customer-app      — full config incl. hidden entries
    PUT  /crm/cms/customer-app      — replace pages + features
    POST /crm/cms/customer-app/reset — restore defaults
"""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
import re
from typing import Literal
from pydantic import BaseModel, Field

from core import db, get_current_customer, get_current_user


router = APIRouter(tags=["customer-app-cms"])


# ─── Default catalogue ───────────────────────────────────────
# The canonical list of pages + features the customer app exposes.
# Admin can toggle visibility & reorder; keys are immutable.
DEFAULT_PAGES: list[dict] = [
    {"key": "home",         "label": "Home",             "visible": True, "order": 0, "protected": True},
    {"key": "hygiene",      "label": "Hygiene",          "visible": True, "order": 1},
    {"key": "health",       "label": "Health",           "visible": True, "order": 2},
    {"key": "care",         "label": "Daily Care",       "visible": True, "order": 3},
    {"key": "wallet",       "label": "Wallet",           "visible": True, "order": 4},
    {"key": "profile",      "label": "My Profile",       "visible": True, "order": 5, "protected": True},
    {"key": "customer-care","label": "Customer Care",    "visible": True, "order": 6},
    {"key": "chat",         "label": "Chat",             "visible": True, "order": 7},
    {"key": "dues",         "label": "Dues",             "visible": True, "order": 8},
    {"key": "settings",     "label": "Settings",         "visible": True, "order": 9},
    {"key": "tracking",     "label": "Tracking",         "visible": True, "order": 10},
    {"key": "orders",       "label": "Store Orders",     "visible": True, "order": 11},
    {"key": "requests",     "label": "Service Requests", "visible": True, "order": 12},
    {"key": "affiliate",    "label": "Rewards",          "visible": True, "order": 13},
    {"key": "certificates", "label": "Certificates",     "visible": True, "order": 14},
]

# Features per page — each has a stable `key` used from the frontend
DEFAULT_FEATURES: dict[str, list[dict]] = {
    "home": [
        {"key": "hero",             "label": "Hero + mascot",             "visible": True, "order": 0},
        {"key": "quick_request",    "label": "Quick pickup request",      "visible": True, "order": 1},
        {"key": "next_collection",  "label": "Next pickup date",          "visible": True, "order": 2},
        {"key": "bag_summary",      "label": "Bag balance summary",       "visible": True, "order": 3},
        {"key": "family_scroll",    "label": "My family (loved ones)",    "visible": True, "order": 4},
        {"key": "ads",              "label": "Promotional banners",       "visible": True, "order": 5},
    ],
    "hygiene": [
        {"key": "wm_new",          "label": "WM · New pickup request",   "visible": True, "order": 0},
        {"key": "wm_tracking",     "label": "WM · Tracking",             "visible": True, "order": 1},
        {"key": "wm_history",      "label": "WM · History",              "visible": True, "order": 2},
        {"key": "store_browse",    "label": "Biohazard Store · Browse",  "visible": True, "order": 3},
        {"key": "store_orders",    "label": "Biohazard Store · Orders",  "visible": True, "order": 4},
        {"key": "bag_new",         "label": "Bags · Request new",        "visible": True, "order": 5},
        {"key": "bag_history",     "label": "Bags · Order history",      "visible": True, "order": 6},
        {"key": "bag_kpi",         "label": "Bags · Balance KPI",        "visible": True, "order": 7},
    ],
    "health": [
        {"key": "svc_doctors",   "label": "Doctors",           "visible": True, "order": 0},
        {"key": "svc_labs",      "label": "Diagnostic Labs",   "visible": True, "order": 1},
        {"key": "svc_ambulance", "label": "Ambulance",         "visible": True, "order": 2},
        {"key": "svc_pharmacy",  "label": "Pharmacy",          "visible": True, "order": 3},
        {"key": "svc_equipment", "label": "Equipment Rental",  "visible": True, "order": 4},
        {"key": "svc_emergency", "label": "Emergency Contacts","visible": True, "order": 5},
        {"key": "upcoming",      "label": "Upcoming bookings", "visible": True, "order": 6},
        {"key": "history",       "label": "Booking history",   "visible": True, "order": 7},
    ],
    "care": [
        {"key": "area_baby",       "label": "Baby care",           "visible": True, "order": 0},
        {"key": "area_elder",      "label": "Elder care",          "visible": True, "order": 1},
        {"key": "area_women",      "label": "Women care · Cycle",  "visible": True, "order": 2},
        {"key": "area_pregnancy",  "label": "Pregnancy",           "visible": True, "order": 3},
        {"key": "area_kids",       "label": "Kids care",           "visible": True, "order": 4},
        {"key": "area_pet",        "label": "Pet care",            "visible": True, "order": 5},
        {"key": "rem_vaccines",    "label": "Vaccine reminders",   "visible": True, "order": 6},
        {"key": "rem_pills",       "label": "Pill reminders",      "visible": True, "order": 7},
        {"key": "rem_vitals",      "label": "Vitals tracker",      "visible": True, "order": 8},
        {"key": "rem_growth",      "label": "Growth charts",       "visible": True, "order": 9},
        {"key": "rem_inventory",   "label": "Home inventory",      "visible": True, "order": 10},
        {"key": "rem_circle",      "label": "Care circle",         "visible": True, "order": 11},
    ],
    "profile": [
        {"key": "menu_profile",     "label": "My Profile",     "visible": True, "order": 0, "protected": True},
        {"key": "menu_care",        "label": "Customer Care",  "visible": True, "order": 1},
        {"key": "menu_chat",        "label": "Chat with Rigo", "visible": True, "order": 2},
        {"key": "menu_dues",        "label": "Dues",           "visible": True, "order": 3},
        {"key": "menu_wallet",      "label": "Wallet",         "visible": True, "order": 4},
        {"key": "menu_settings",    "label": "Settings",       "visible": True, "order": 5},
        {"key": "menu_rewards",     "label": "Rewards",        "visible": True, "order": 6},
    ],
}


# Top service tabs + bottom menu. state: on | off | soon ("Coming soon" badge + page).
MENU_ICONS = {"heartbeat", "recycle", "wheelchair", "cart", "hand-heart", "gift", "house", "calendar", "storefront",
              "pill", "first-aid", "stethoscope", "baby", "paw", "truck", "wallet", "chat", "star", "sparkle", "grid"}
DEFAULT_MENUS: dict[str, list[dict]] = {
    "top": [
        {"key": "health",  "label": "Health Services",  "to": "/me/health",     "icon": "heartbeat"},
        {"key": "hygiene", "label": "Hygiene Services", "to": "/me/hygiene",    "icon": "recycle"},
        {"key": "rentals", "label": "Rentals",          "to": "/me/rentals",    "icon": "wheelchair"},
        {"key": "store",   "label": "Care Store",       "to": "/me/care-store", "icon": "cart"},
    ],
    "bottom": [
        {"key": "care",     "label": "Daily Care", "to": "/me/care",        "icon": "hand-heart"},
        {"key": "rewards",  "label": "Rewards",    "to": "/me/affiliate",   "icon": "gift"},
        {"key": "home",     "label": "Home",       "to": "/me",             "icon": "house", "protected": True},
        {"key": "bookings", "label": "Bookings",   "to": "/me/my-bookings", "icon": "calendar"},
        {"key": "checkout", "label": "Checkout",   "to": "/me/checkout",    "icon": "cart"},
    ],
}
MENU_MAX_ON = 5


def _default_menus() -> dict:
    return {place: [{**m, "state": "on", "order": i, "builtin": True, "soon_note": ""} for i, m in enumerate(items)]
            for place, items in DEFAULT_MENUS.items()}


def _merge_menus(stored: Optional[dict]) -> dict:
    """Stored menus + any built-in menu added in a later release (appended, on)."""
    out = _default_menus() if not stored else {k: list(v) for k, v in stored.items()}
    for place, items in DEFAULT_MENUS.items():
        out.setdefault(place, [])
        known = {m["key"] for m in out[place]}
        for m in items:
            if m["key"] not in known:
                out[place].append({**m, "state": "on", "order": len(out[place]), "builtin": True, "soon_note": ""})
    return out


DEFAULT_UNAVAILABLE_OVERLAY = {
    "enabled": False,
    "title": "This feature is currently not available in your location",
    "subtitle": "We're working to bring Rescigo Health services to your area soon. Thanks for your patience.",
}
# Pages that support the "unavailable in your location" overlay. Extend
# this list to add the toggle for other tabs (kept small on purpose so
# admins don't accidentally hide protected pages like Home / Profile).
UNAVAILABLE_OVERLAY_PAGES = {"health", "hygiene", "care"}


def _default_config(tenant_id: str) -> dict:
    return {
        "tenant_id": tenant_id,
        "pages": [dict(p) for p in DEFAULT_PAGES],
        "features": {k: [dict(f) for f in v] for k, v in DEFAULT_FEATURES.items()},
        "unavailable_overlays": {
            pk: dict(DEFAULT_UNAVAILABLE_OVERLAY) for pk in UNAVAILABLE_OVERLAY_PAGES
        },
        "menus": _default_menus(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def _merge_defaults(existing: dict) -> dict:
    """Ensure any newly-added default pages / features appear in stored config."""
    existing.setdefault("pages", [])
    known_pages = {p["key"] for p in existing["pages"]}
    for dp in DEFAULT_PAGES:
        if dp["key"] not in known_pages:
            existing["pages"].append(dict(dp))

    existing.setdefault("features", {})
    for pk, feats in DEFAULT_FEATURES.items():
        existing["features"].setdefault(pk, [])
        known = {f["key"] for f in existing["features"][pk]}
        for df in feats:
            if df["key"] not in known:
                existing["features"][pk].append(dict(df))

    # Backfill `unavailable_overlays` for pre-existing tenant docs.
    existing.setdefault("unavailable_overlays", {})
    for pk in UNAVAILABLE_OVERLAY_PAGES:
        cur = existing["unavailable_overlays"].get(pk) or {}
        existing["unavailable_overlays"][pk] = {
            "enabled":  bool(cur.get("enabled", False)),
            "title":    (cur.get("title")    or DEFAULT_UNAVAILABLE_OVERLAY["title"]).strip(),
            "subtitle": (cur.get("subtitle") or DEFAULT_UNAVAILABLE_OVERLAY["subtitle"]).strip(),
        }
    existing["menus"] = _merge_menus(existing.get("menus"))
    return existing


async def _load(tenant_id: str) -> dict:
    doc = await db.customer_app_cms.find_one({"tenant_id": tenant_id}, {"_id": 0})
    if not doc:
        doc = _default_config(tenant_id)
        await db.customer_app_cms.insert_one(dict(doc))
    else:
        doc = _merge_defaults(doc)
    return doc


# ─── Pydantic models ──────────────────────────────────────────
class PageItem(BaseModel):
    key: str
    label: Optional[str] = None
    visible: bool = True
    order: int = 0
    protected: Optional[bool] = None


class FeatureItem(BaseModel):
    key: str
    label: Optional[str] = None
    visible: bool = True
    order: int = 0
    protected: Optional[bool] = None


class UnavailableOverlay(BaseModel):
    enabled: bool = False
    title: Optional[str] = None
    subtitle: Optional[str] = None


class CmsConfig(BaseModel):
    pages: list[PageItem]
    features: dict[str, list[FeatureItem]]
    unavailable_overlays: Optional[dict[str, UnavailableOverlay]] = None
    quick_signup_browse_all: Optional[bool] = None


# ─── Admin endpoints ─────────────────────────────────────────
def _require_admin(user: dict):
    role = (user.get("role") or "").lower()
    if role not in {"superadmin", "admin", "manager"}:
        raise HTTPException(403, "Admins only")


@router.get("/crm/cms/customer-app")
async def crm_get_cms(user: dict = Depends(get_current_user)) -> dict:
    _require_admin(user)
    return await _load(user["tenant_id"])


@router.put("/crm/cms/customer-app")
async def crm_save_cms(body: CmsConfig, user: dict = Depends(get_current_user)) -> dict:
    _require_admin(user)
    # Sanitise — enforce order, forbid removing protected pages/features
    existing = await _load(user["tenant_id"])
    protected_pages = {p["key"] for p in existing["pages"] if p.get("protected")}
    protected_features = {
        pk: {f["key"] for f in feats if f.get("protected")}
        for pk, feats in existing["features"].items()
    }

    pages = sorted(
        [dict(p.model_dump()) for p in body.pages],
        key=lambda x: (x.get("order") or 0),
    )
    # Force protected pages to remain visible
    for p in pages:
        if p["key"] in protected_pages:
            p["visible"] = True
            p["protected"] = True

    features: dict[str, list[dict]] = {}
    for pk, feats in body.features.items():
        rows = sorted([dict(f.model_dump()) for f in feats], key=lambda x: (x.get("order") or 0))
        for f in rows:
            if f["key"] in protected_features.get(pk, set()):
                f["visible"] = True
                f["protected"] = True
        features[pk] = rows

    # Sanitise "unavailable" overlays — only known page keys, trim strings.
    overlays: dict[str, dict] = {}
    for pk in UNAVAILABLE_OVERLAY_PAGES:
        incoming = (body.unavailable_overlays or {}).get(pk)
        default = existing.get("unavailable_overlays", {}).get(pk, DEFAULT_UNAVAILABLE_OVERLAY)
        if incoming is None:
            overlays[pk] = dict(default)
            continue
        overlays[pk] = {
            "enabled":  bool(incoming.enabled),
            "title":    (incoming.title    or default.get("title")    or DEFAULT_UNAVAILABLE_OVERLAY["title"]).strip(),
            "subtitle": (incoming.subtitle or default.get("subtitle") or DEFAULT_UNAVAILABLE_OVERLAY["subtitle"]).strip(),
        }

    payload = {
        "pages": pages,
        "features": features,
        "unavailable_overlays": overlays,
        # Only a superadmin may change what quick health sign-ups can open.
        "quick_signup_browse_all": bool(body.quick_signup_browse_all)
        if (user.get("role") == "superadmin" and body.quick_signup_browse_all is not None)
        else bool(existing.get("quick_signup_browse_all")),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "updated_by": user.get("id"),
        "updated_by_name": user.get("name") or user.get("email"),
    }
    await db.customer_app_cms.update_one(
        {"tenant_id": user["tenant_id"]},
        {"$set": payload},
        upsert=True,
    )
    return {"saved": True, **payload, "tenant_id": user["tenant_id"]}


@router.post("/crm/cms/customer-app/reset")
async def crm_reset_cms(user: dict = Depends(get_current_user)) -> dict:
    _require_admin(user)
    doc = _default_config(user["tenant_id"])
    doc["updated_by"] = user.get("id")
    doc["updated_by_name"] = user.get("name") or user.get("email")
    await db.customer_app_cms.update_one(
        {"tenant_id": user["tenant_id"]},
        {"$set": doc},
        upsert=True,
    )
    return doc


class MenuItem(BaseModel):
    key: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")
    label: str = Field(min_length=1, max_length=20)
    to: str = Field("", max_length=120)
    icon: str = "grid"
    state: Literal["on", "off", "soon"] = "on"
    soon_note: str = Field("", max_length=200)


class MenusIn(BaseModel):
    top: list[MenuItem] = Field(max_length=12)
    bottom: list[MenuItem] = Field(max_length=12)


@router.put("/crm/cms/customer-app/menus")
async def crm_save_menus(body: MenusIn, user: dict = Depends(get_current_user)) -> dict:
    _require_admin(user)
    existing = (await _load(user["tenant_id"]))["menus"]
    out: dict[str, list[dict]] = {}
    keys = [m.key for m in body.top] + [m.key for m in body.bottom]
    if len(keys) != len(set(keys)):
        raise HTTPException(400, "Each menu needs its own name — two menus share the same key")
    for place in ("top", "bottom"):
        prev = {m["key"]: m for m in existing.get(place, [])}
        rows, seen = [], set()
        for i, m in enumerate(getattr(body, place)):
            if m.key in seen:
                raise HTTPException(400, f"Two menus use the key '{m.key}'")
            seen.add(m.key)
            old = prev.get(m.key) or {}
            builtin = bool(old.get("builtin"))
            to = old.get("to") if builtin else m.to.strip()
            if not builtin and m.state != "soon" and not re.fullmatch(r"/me(/[A-Za-z0-9_\-?=&]+)*/?", to or ""):
                raise HTTPException(400, f"'{m.label}' needs an app page link starting with /me, or set it to Coming soon")
            if not m.label.strip():
                raise HTTPException(400, "Every menu needs a name")
            if m.icon not in MENU_ICONS:
                raise HTTPException(400, f"Unknown icon '{m.icon}'")
            state = "on" if old.get("protected") else m.state
            rows.append({"key": m.key, "label": m.label.strip(), "to": to or "", "icon": m.icon, "state": state,
                         "soon_note": m.soon_note.strip(), "order": i, "builtin": builtin,
                         **({"protected": True} if old.get("protected") else {})})
        for k, old in prev.items():  # built-ins can be switched off, never deleted
            if old.get("builtin") and k not in seen:
                rows.append({**old, "state": "off" if not old.get("protected") else "on", "order": len(rows)})
        if sum(1 for r in rows if r["state"] != "off") > MENU_MAX_ON:
            raise HTTPException(400, f"The {place} menu can show at most {MENU_MAX_ON} items — switch one off first")
        out[place] = rows
    await db.customer_app_cms.update_one({"tenant_id": user["tenant_id"]}, {"$set": {
        "menus": out, "updated_at": datetime.now(timezone.utc).isoformat(), "updated_by": user.get("id")}}, upsert=True)
    return {"saved": True, "menus": out}


# ─── Customer-facing endpoint ────────────────────────────────
@router.get("/me/cms/customer-app")
async def me_get_cms(cust: dict = Depends(get_current_customer)) -> dict:
    """Returns only what the app needs — visible pages ordered, visible features
    grouped by page. Lightweight; safe to cache client-side for the session.
    """
    doc = await _load(cust["tenant_id"])
    pages = sorted(
        [p for p in doc["pages"] if p.get("visible", True)],
        key=lambda x: (x.get("order") or 0),
    )
    features: dict[str, list[dict]] = {}
    for pk, feats in doc["features"].items():
        rows = [f for f in feats if f.get("visible", True)]
        rows.sort(key=lambda x: (x.get("order") or 0))
        features[pk] = [{"key": f["key"], "order": f.get("order", 0)} for f in rows]
    return {
        "quick_signup_browse_all": bool(doc.get("quick_signup_browse_all")),
        "pages": [{"key": p["key"], "order": p.get("order", 0)} for p in pages],
        "features": features,
        "unavailable_overlays": {
            pk: {
                "enabled": bool(v.get("enabled")),
                "title": v.get("title") or DEFAULT_UNAVAILABLE_OVERLAY["title"],
                "subtitle": v.get("subtitle") or DEFAULT_UNAVAILABLE_OVERLAY["subtitle"],
            }
            for pk, v in (doc.get("unavailable_overlays") or {}).items()
        },
        "menus": {place: [{k: m.get(k) for k in ("key", "label", "to", "icon", "state", "soon_note", "builtin")}
                          for m in sorted(items, key=lambda x: x.get("order", 0)) if m.get("state") != "off"]
                  for place, items in doc["menus"].items()},
        "updated_at": doc.get("updated_at"),
    }
