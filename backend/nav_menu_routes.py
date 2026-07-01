"""CMS-editable navigation menus.

A single document per (tenant_id, menu_key) in `db.nav_menus`. Each
document carries an ordered list of items:

    {
        "tenant_id": "...",
        "menu_key": "main" | "signin" | "footer" | "legal",
        "items": [
            {"path": "/about", "label": "About", "enabled": True, "order": 0},
            ...
        ],
        "updated_at": "..."
    }

When no document exists yet (fresh tenant), the resolver returns the
hard-coded `DEFAULTS` for that menu so the public site never has empty
nav bars.
"""
import logging
from typing import Optional, List

from fastapi import APIRouter, Depends, Request, HTTPException
from pydantic import BaseModel, Field

from core import db, require_roles, now_iso, audit

logger = logging.getLogger("nav_menu")

admin_router = APIRouter(prefix="/admin/nav-menus", tags=["nav-menus-admin"])
public_router = APIRouter(prefix="/public/nav-menus", tags=["nav-menus-public"])
ADMIN_DEP = require_roles("superadmin", "admin")

MENU_KEYS = {"main", "signin", "footer", "legal"}

# Hard-coded defaults — these mirror what was previously hand-rolled
# in `pages/marketing/_shared.jsx`, minus the routes the user has asked
# to remove (Training from Main · /adentry from Sign-in).
DEFAULTS = {
    "main": [
        {"path": "/for-government", "label": "For Government"},
        {"path": "/for-companies",  "label": "For Companies"},
        {"path": "/for-healthcare", "label": "For Healthcare"},
        {"path": "/about",          "label": "About"},
        {"path": "/contact",        "label": "Contact"},
    ],
    "signin": [
        {"path": "/me/login",              "label": "Customer Login"},
        {"path": "/staff-app/login",       "label": "Staff Login"},
        {"path": "/gov/login",             "label": "Government Portal"},
        {"path": "/service-partner/login", "label": "Service Partner"},
        {"path": "/partner/login",         "label": "Training Partner"},
        {"path": "/delivery-app/login",    "label": "Courier App"},
    ],
    "footer": [
        {"path": "/for-government",        "label": "For Government"},
        {"path": "/for-companies",         "label": "For Companies"},
        {"path": "/for-healthcare",        "label": "For Healthcare"},
        {"path": "/newsroom",              "label": "Newsroom"},
        {"path": "/csr-sustainability",    "label": "CSR & Sustainability"},
        {"path": "/sdg2030",               "label": "SDG 2030 Impact"},
        {"path": "/about",                 "label": "About Us"},
        {"path": "/careers",               "label": "Careers"},
        {"path": "/contact",               "label": "Contact"},
    ],
    "legal": [
        {"path": "/privacy", "label": "Privacy Policy"},
        {"path": "/terms",   "label": "Terms of Service"},
        {"path": "/refund",  "label": "Refund Policy"},
    ],
}


# ============================================================
# Schema
# ============================================================
class MenuItem(BaseModel):
    path: str = Field(..., min_length=1, max_length=200)
    label: str = Field(..., min_length=1, max_length=80)
    enabled: bool = True


class MenuPayload(BaseModel):
    items: List[MenuItem]


# ============================================================
# Helpers
# ============================================================
def _hydrate_defaults(menu_key: str) -> list[dict]:
    """Return defaults with enabled=True + sequential order."""
    return [{**it, "enabled": True, "order": i}
             for i, it in enumerate(DEFAULTS.get(menu_key, []))]


async def _read(tenant_id: str, menu_key: str) -> dict:
    if menu_key not in MENU_KEYS:
        raise HTTPException(404, f"Unknown menu '{menu_key}'")
    doc = await db.nav_menus.find_one(
        {"tenant_id": tenant_id, "menu_key": menu_key},
        {"_id": 0},
    )
    items = (doc or {}).get("items") or _hydrate_defaults(menu_key)
    # Defensive: drop missing fields, normalise order
    items = [
        {"path": it.get("path", ""), "label": it.get("label", ""),
         "enabled": bool(it.get("enabled", True))}
        for it in items if it.get("path") and it.get("label")
    ]
    return {
        "tenant_id": tenant_id,
        "menu_key": menu_key,
        "items": items,
        "updated_at": (doc or {}).get("updated_at"),
    }


def _default_tenant(request: Request) -> str:
    import os
    return (request.headers.get("X-Tenant-Id")
            or os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default"))


# ============================================================
# Public — used by marketing nav, footer, legal block
# ============================================================
@public_router.get("/{menu_key}")
async def public_menu(menu_key: str, request: Request):
    data = await _read(_default_tenant(request), menu_key)
    # Public consumers only see enabled items in display order.
    data["items"] = [it for it in data["items"] if it["enabled"]]
    # Hard rule: /adentry must NEVER appear in any public menu, even if
    # an admin accidentally added it via the nav editor. That URL is
    # direct-entry only, not a discoverable link.
    data["items"] = [it for it in data["items"] if it["path"] != "/adentry"]
    data.pop("updated_at", None)
    return data


@public_router.get("")
async def public_all_menus(request: Request):
    """Convenience: returns all 4 menus in one call (used by `_shared.jsx`
    on first render to avoid waterfalls)."""
    tenant_id = _default_tenant(request)
    out = {}
    for k in MENU_KEYS:
        data = await _read(tenant_id, k)
        # Hide disabled items AND hard-filter `/adentry` — it must never
        # appear in any public-facing menu regardless of admin edits.
        out[k] = [it for it in data["items"]
                   if it["enabled"] and it["path"] != "/adentry"]
    return out


# ============================================================
# Admin — CRUD
# ============================================================
@admin_router.get("/{menu_key}")
async def admin_menu(menu_key: str, user: dict = Depends(ADMIN_DEP)):
    return await _read(user["tenant_id"], menu_key)


@admin_router.put("/{menu_key}")
async def admin_update_menu(menu_key: str,
                                body: MenuPayload,
                                user: dict = Depends(ADMIN_DEP)):
    if menu_key not in MENU_KEYS:
        raise HTTPException(404, f"Unknown menu '{menu_key}'")
    # Deduplicate paths within a single menu
    seen: set = set()
    items = []
    for it in body.items:
        if it.path == "/adentry":
            raise HTTPException(
                400,
                "/adentry cannot be added to a public menu. "
                "It is direct-entry only for the admin console.",
            )
        if it.path in seen:
            raise HTTPException(400, f"Duplicate path '{it.path}' in menu")
        seen.add(it.path)
        items.append({"path": it.path.strip(), "label": it.label.strip(),
                      "enabled": it.enabled})
    await db.nav_menus.update_one(
        {"tenant_id": user["tenant_id"], "menu_key": menu_key},
        {"$set": {
            "tenant_id": user["tenant_id"],
            "menu_key": menu_key,
            "items": items,
            "updated_at": now_iso(),
            "updated_by": user["id"],
        }},
        upsert=True,
    )
    await audit(user["tenant_id"], user["id"], "nav_menu.update",
                target=menu_key, meta={"count": len(items)})
    return await _read(user["tenant_id"], menu_key)


@admin_router.post("/{menu_key}/reset")
async def admin_reset_menu(menu_key: str, user: dict = Depends(ADMIN_DEP)):
    """Wipes the customisation and reverts to platform defaults."""
    if menu_key not in MENU_KEYS:
        raise HTTPException(404, f"Unknown menu '{menu_key}'")
    await db.nav_menus.delete_one(
        {"tenant_id": user["tenant_id"], "menu_key": menu_key},
    )
    await audit(user["tenant_id"], user["id"], "nav_menu.reset",
                target=menu_key)
    return await _read(user["tenant_id"], menu_key)
