"""Custom Roles & Permissions — per-tenant CRUD.

Rescigo ships with a static built-in permission matrix (see
`office_staff_routes.PERMISSION_MATRIX`) but tenants can now define custom
roles composed of a curated set of modules/submodules.

Collections:
  - `custom_roles`: `{id, tenant_id, key, label, description,
                      permissions: [ "module.submodule" ], is_active,
                      created_at, updated_at, created_by }`

Endpoints (superadmin/admin only):
  - GET    /api/custom-roles                 – list active custom roles
  - POST   /api/custom-roles                 – create
  - PUT    /api/custom-roles/{id}            – update
  - DELETE /api/custom-roles/{id}            – hard-delete (only if no user
                                              currently holds this role)
  - GET    /api/modules-catalog              – full catalog of available
                                              modules / submodules users can
                                              assign to a role
"""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import (
    db, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN,
)

router = APIRouter(tags=["custom-roles"])

_MANAGE = (ROLE_SUPERADMIN, ROLE_ADMIN)


# ─────────────────────────────────────────────────────────────
# Modules catalog — declarative list of what a role can be granted
# access to. Kept in one place so the frontend can render nested
# checkbox groups.
# ─────────────────────────────────────────────────────────────
MODULES_CATALOG = [
    {"key": "customers", "label": "Customers", "children": [
        {"key": "customers.view", "label": "View list & profiles"},
        {"key": "customers.edit", "label": "Add / edit customers"},
        {"key": "customers.delete", "label": "Delete customers"},
        {"key": "customers.export", "label": "Export CSV"},
    ]},
    {"key": "operations", "label": "Operations", "children": [
        {"key": "operations.view", "label": "View service requests"},
        {"key": "operations.edit", "label": "Assign / update tasks"},
        {"key": "operations.close", "label": "Close service requests"},
    ]},
    {"key": "fleet", "label": "Fleet & Zones", "children": [
        {"key": "fleet.view", "label": "View fleet & zones"},
        {"key": "fleet.edit", "label": "Add / edit vehicles"},
        {"key": "fleet.route", "label": "Route planning"},
    ]},
    {"key": "workforce", "label": "Workforce", "children": [
        {"key": "workforce.view", "label": "View staff, shifts, payroll"},
        {"key": "workforce.staff_edit", "label": "Manage field staff"},
        {"key": "workforce.office_edit", "label": "Manage office staff"},
        {"key": "workforce.payroll_run", "label": "Run payroll"},
    ]},
    {"key": "finance", "label": "Finance", "children": [
        {"key": "finance.view", "label": "View invoices & payments"},
        {"key": "finance.edit", "label": "Edit invoices"},
        {"key": "finance.refund", "label": "Issue refunds"},
        {"key": "finance.settings", "label": "Finance settings"},
    ]},
    {"key": "crm", "label": "CRM & Tickets", "children": [
        {"key": "crm.view", "label": "View tickets"},
        {"key": "crm.edit", "label": "Reply & resolve tickets"},
        {"key": "crm.assign", "label": "Assign to agents"},
    ]},
    {"key": "commerce", "label": "Commerce", "children": [
        {"key": "commerce.view", "label": "View orders & products"},
        {"key": "commerce.edit", "label": "Add / edit products"},
        {"key": "commerce.fulfill", "label": "Fulfil & ship orders"},
    ]},
    {"key": "master", "label": "Master Control", "children": [
        {"key": "master.view", "label": "View master data"},
        {"key": "master.edit", "label": "Edit waste types / templates"},
    ]},
    {"key": "settings", "label": "System Settings", "children": [
        {"key": "settings.view", "label": "View settings"},
        {"key": "settings.edit", "label": "Edit settings"},
        {"key": "settings.branding", "label": "Branding & domains"},
        {"key": "settings.integrations", "label": "3rd-party integrations"},
    ]},
    {"key": "reports", "label": "Reports & Insights", "children": [
        {"key": "reports.view", "label": "View analytics dashboards"},
        {"key": "reports.export", "label": "Export reports"},
    ]},
    {"key": "certificates", "label": "Certificates", "children": [
        {"key": "certificates.view", "label": "View / verify"},
        {"key": "certificates.edit", "label": "Issue / template config"},
        {"key": "certificates.send", "label": "Email dispatch"},
    ]},
    {"key": "gov", "label": "Government Portal", "children": [
        {"key": "gov.view", "label": "View gov dashboard"},
        {"key": "gov.approve", "label": "Approve applications"},
    ]},
]

ALL_PERMISSION_KEYS = {
    child["key"]
    for m in MODULES_CATALOG
    for child in m["children"]
}


class CustomRoleIn(BaseModel):
    key: str = Field(min_length=2, max_length=40, pattern=r"^[a-z0-9_]+$")
    label: str = Field(min_length=1, max_length=80)
    description: Optional[str] = Field(default="", max_length=300)
    permissions: List[str] = Field(default_factory=list)


class CustomRoleUpdate(BaseModel):
    label: Optional[str] = Field(default=None, max_length=80)
    description: Optional[str] = Field(default=None, max_length=300)
    permissions: Optional[List[str]] = None
    is_active: Optional[bool] = None


def _validate_perms(perms: List[str]) -> List[str]:
    cleaned: List[str] = []
    for p in perms:
        p = (p or "").strip()
        if not p:
            continue
        if p not in ALL_PERMISSION_KEYS:
            raise HTTPException(400, f"Unknown permission key: {p}")
        cleaned.append(p)
    # Dedupe, keep order
    return list(dict.fromkeys(cleaned))


@router.get("/modules-catalog")
async def modules_catalog(user: dict = Depends(require_roles(*_MANAGE))):
    return {"modules": MODULES_CATALOG,
             "all_keys": sorted(ALL_PERMISSION_KEYS)}


@router.get("/custom-roles")
async def list_custom_roles(user: dict = Depends(require_roles(*_MANAGE))):
    rows = await db.custom_roles.find(
        {"tenant_id": user["tenant_id"]},
        {"_id": 0},
    ).sort("created_at", -1).to_list(500)
    # Attach user count for each role
    for r in rows:
        r["user_count"] = await db.users.count_documents({
            "tenant_id": user["tenant_id"],
            "role": r["key"],
        })
    return rows


@router.post("/custom-roles")
async def create_custom_role(body: CustomRoleIn,
                              user: dict = Depends(require_roles(*_MANAGE))):
    key = body.key.lower().strip()
    # Guard against clashing with built-in role names
    RESERVED = {"superadmin", "admin", "manager", "hr", "office", "office_staff",
                 "service_coordinator", "govt", "customer", "staff",
                 "field_staff", "supervisor", "partner", "service_partner",
                 "courier"}
    if key in RESERVED:
        raise HTTPException(400, f"'{key}' is a reserved built-in role")
    if await db.custom_roles.find_one({"tenant_id": user["tenant_id"], "key": key}):
        raise HTTPException(400, f"Role '{key}' already exists")
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "key": key,
        "label": body.label.strip(),
        "description": (body.description or "").strip(),
        "permissions": _validate_perms(body.permissions),
        "is_active": True,
        "created_at": now_iso(),
        "created_by": user["id"],
    }
    await db.custom_roles.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "custom_role.create", doc["id"],
                meta={"key": key, "label": body.label})
    doc.pop("_id", None)
    doc["user_count"] = 0
    return doc


@router.put("/custom-roles/{rid}")
async def update_custom_role(rid: str, body: CustomRoleUpdate,
                              user: dict = Depends(require_roles(*_MANAGE))):
    existing = await db.custom_roles.find_one(
        {"id": rid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not existing:
        raise HTTPException(404, "Role not found")
    payload = body.model_dump(exclude_none=True)
    if "permissions" in payload:
        payload["permissions"] = _validate_perms(payload["permissions"])
    payload["updated_at"] = now_iso()
    await db.custom_roles.update_one(
        {"id": rid, "tenant_id": user["tenant_id"]}, {"$set": payload},
    )
    await audit(user["tenant_id"], user["id"], "custom_role.update", rid,
                meta={"changed": list(payload.keys())})
    return {"success": True}


@router.delete("/custom-roles/{rid}")
async def delete_custom_role(rid: str,
                              user: dict = Depends(require_roles(*_MANAGE))):
    existing = await db.custom_roles.find_one(
        {"id": rid, "tenant_id": user["tenant_id"]}, {"_id": 0, "key": 1},
    )
    if not existing:
        raise HTTPException(404, "Role not found")
    holders = await db.users.count_documents({
        "tenant_id": user["tenant_id"], "role": existing["key"],
    })
    if holders:
        raise HTTPException(400,
            f"Cannot delete role '{existing['key']}' — {holders} user(s) still hold it. "
            f"Reassign them first.")
    await db.custom_roles.delete_one({"id": rid, "tenant_id": user["tenant_id"]})
    await audit(user["tenant_id"], user["id"], "custom_role.delete", rid,
                meta={"key": existing["key"]})
    return {"success": True}
