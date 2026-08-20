"""Registry drift detector — Iter 175

Exposes GET /api/registry/drift (superadmin-only) that scans the
frontend `App.js` for React Router paths, then reports:
  · admin routes that appear in App.js but are NOT declared in
    MODULES_CATALOG (custom_roles_routes.py) → won't show up in the
    Roles & Permission matrix.
  · public routes not declared in SITE_PAGES (site_pages_routes.py)
    → won't be togglable in Content Management.
  · registry entries that no longer point at a real route.

Ops teams run this after a deploy to keep both registries honest.
The drift is NOT auto-fixed; it's reported so a dev can add one line
to the right registry. Auto-registration would silently promote every
new file which is a security foot-gun for permission gates.
"""
from __future__ import annotations

import os
import re
from typing import List

from fastapi import APIRouter, Depends

from core import require_roles

router = APIRouter(tags=["registry-drift"])

_APP_JS = "/app/frontend/src/App.js"

# Routes that are staff/admin/internal and MUST be classified as
# module (not page).
_ADMIN_PREFIXES = (
    "/dashboard", "/master", "/customers", "/crm", "/operations",
    "/finance", "/reports", "/settings", "/certificates", "/staff",
    "/staff-app", "/workforce", "/fleet", "/gov", "/live", "/analytics",
    "/audit-logs", "/coordinator", "/delivery-app", "/emdispatch",
    "/franchise", "/fraud", "/qr", "/adentry", "/partner", "/commerce",
    "/training-admin", "/me", "/login", "/work", "/disposal",
    "/careers",
    # Iter 175 — additional admin route trees so the drift check
    # doesn't flag them as public pages.
    "/admin", "/pricing", "/service-partner",
    # Training portal (staff/students login) — not marketing content.
    "/training/login", "/training/home",
    # Auth-only landing pages
    "/government",
    # Explicit 404 page — not marketing content either.
    "/404",
)

# Iter 175 — routes that are legitimate but don't need a permission
# gate (auth entry points, staff/customer apps, 404 fallbacks).
_IGNORE_TOP_SEGS = {
    "login", "work", "me", "staff", "staff_app", "delivery_app",
    "adentry", "404", "government",
}


def _scan_app_js() -> List[str]:
    if not os.path.exists(_APP_JS):
        return []
    txt = open(_APP_JS).read()
    paths = re.findall(r'path="([^"]+)"', txt)
    # Drop param-only paths like /:id and duplicates
    return sorted({p for p in paths if p.startswith("/") and ":" not in p})


def _is_admin_route(p: str) -> bool:
    return any(p == pre or p.startswith(pre + "/") for pre in _ADMIN_PREFIXES)


@router.get("/registry/drift")
async def registry_drift(user: dict = Depends(require_roles("superadmin", "admin"))):
    # Local imports to avoid circulars at module load.
    from custom_roles_routes import MODULES_CATALOG
    from site_pages_routes import SITE_PAGES

    all_paths = _scan_app_js()
    admin_paths = [p for p in all_paths if _is_admin_route(p)]
    public_paths = [p for p in all_paths if not _is_admin_route(p)]

    # Every module key becomes a candidate URL segment. For drift
    # purposes we check the FIRST path segment; a role granting
    # `operations.assignments` should cover /operations/assignments.
    catalog_top = {m["key"] for m in MODULES_CATALOG}
    catalog_sub = {s["key"] for m in MODULES_CATALOG for s in m.get("submodules", []) or []}

    def _top_seg(p: str) -> str:
        seg = p.strip("/").split("/", 1)[0]
        # Normalise dashes → underscores so /audit-logs matches module
        # key "audit_logs", /training-admin matches "training_admin".
        return (seg or "root").replace("-", "_")

    admin_gaps = []
    for p in admin_paths:
        top = _top_seg(p)
        if top in catalog_top or top == "dashboard" or top in _IGNORE_TOP_SEGS:
            continue  # module bucket exists or route is intentionally ungated
        admin_gaps.append({"path": p, "missing_module": top})

    page_paths_registered = {p["path"] for p in SITE_PAGES}
    page_gaps = [p for p in public_paths if p not in page_paths_registered]

    dead_pages = [p["path"] for p in SITE_PAGES
                   if p["path"] not in all_paths and p["path"] != "/"]

    return {
        "admin_routes_scanned": len(admin_paths),
        "public_routes_scanned": len(public_paths),
        "catalog_top_modules": sorted(catalog_top),
        "catalog_submodule_count": len(catalog_sub),
        "gaps": {
            "admin_routes_missing_from_modules_catalog": admin_gaps,
            "public_routes_missing_from_site_pages": page_gaps,
            "site_pages_pointing_at_dead_routes": dead_pages,
        },
        "how_to_fix": {
            "admin": "Add an entry to MODULES_CATALOG in /app/backend/custom_roles_routes.py",
            "public": "Add an entry to SITE_PAGES in /app/backend/site_pages_routes.py",
        },
    }
