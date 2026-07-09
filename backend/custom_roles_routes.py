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
# access to. Every module exposes three CANONICAL capabilities
# (view / edit / add) plus any module-specific advanced ones so the
# admin UI can render a clean 3-column matrix by default, with an
# "Advanced permissions" drawer for the rest.
# ─────────────────────────────────────────────────────────────
def _mod(key: str, label: str, extra: Optional[List[dict]] = None,
         submodules: Optional[List[dict]] = None) -> dict:
    core = [
        {"key": f"{key}.view", "label": "View only", "capability": "view"},
        {"key": f"{key}.edit", "label": "Can edit",  "capability": "edit"},
        {"key": f"{key}.add",  "label": "Can add",   "capability": "add"},
    ]
    if extra:
        core.extend(extra)
    # Each submodule is a {key, label} — this helper auto-attaches the
    # same three canonical capabilities (view/edit/add) as `<key>.<sub>.view`
    # etc., so the UI can render a nested per-submodule checkbox matrix
    # under the parent module.
    subs: List[dict] = []
    for s in (submodules or []):
        sk, sl = s["key"], s["label"]
        subs.append({
            "key": sk,
            "label": sl,
            "children": [
                {"key": f"{sk}.view", "label": "View only", "capability": "view"},
                {"key": f"{sk}.edit", "label": "Can edit",  "capability": "edit"},
                {"key": f"{sk}.add",  "label": "Can add",   "capability": "add"},
            ],
        })
    return {"key": key, "label": label, "children": core, "submodules": subs}


MODULES_CATALOG = [
    _mod("customers", "Customers", [
        {"key": "customers.delete", "label": "Delete customers", "capability": "advanced"},
        {"key": "customers.export", "label": "Export CSV", "capability": "advanced"},
    ]),
    _mod("operations", "Operations", [
        {"key": "operations.close", "label": "Close service requests", "capability": "advanced"},
        {"key": "operations.assign", "label": "Assign to staff", "capability": "advanced"},
    ], submodules=[
        {"key": "operations.routes",    "label": "Routes"},
        {"key": "operations.zones",     "label": "Zones"},
        {"key": "operations.waste_types", "label": "Waste types"},
        {"key": "operations.requests",  "label": "Service requests"},
    ]),
    _mod("fleet", "Fleet & Zones", [
        {"key": "fleet.route", "label": "Route planning", "capability": "advanced"},
    ]),
    _mod("workforce", "Workforce", [
        {"key": "workforce.staff_edit", "label": "Manage field staff", "capability": "advanced"},
        {"key": "workforce.office_edit", "label": "Manage office staff", "capability": "advanced"},
        {"key": "workforce.payroll_run", "label": "Run payroll", "capability": "advanced"},
    ], submodules=[
        {"key": "workforce.field_staff",  "label": "Field staff"},
        {"key": "workforce.office_staff", "label": "Office staff"},
        {"key": "workforce.attendance",   "label": "Attendance"},
        {"key": "workforce.payroll",      "label": "Payroll"},
        {"key": "workforce.shifts",       "label": "Shifts & rosters"},
    ]),
    _mod("finance", "Finance", [
        {"key": "finance.refund", "label": "Issue refunds", "capability": "advanced"},
        {"key": "finance.settings", "label": "Finance settings", "capability": "advanced"},
    ], submodules=[
        {"key": "finance.invoices", "label": "Invoices"},
        {"key": "finance.payments", "label": "Payments"},
        {"key": "finance.ledger",   "label": "Ledger"},
        {"key": "finance.rollup",   "label": "Partner billing"},
    ]),
    _mod("crm", "CRM & Tickets", [
        {"key": "crm.assign", "label": "Assign to agents", "capability": "advanced"},
    ], submodules=[
        {"key": "crm.leads",     "label": "Leads"},
        {"key": "crm.tickets",   "label": "Tickets"},
        {"key": "crm.followups", "label": "Followups"},
        {"key": "crm.contacts",  "label": "Contact submissions"},
    ]),
    _mod("commerce", "Commerce", [
        {"key": "commerce.fulfill", "label": "Fulfil & ship orders", "capability": "advanced"},
    ], submodules=[
        {"key": "commerce.products", "label": "Products"},
        {"key": "commerce.orders",   "label": "Orders"},
        {"key": "commerce.delivery", "label": "Delivery"},
    ]),
    _mod("master", "Master Control", submodules=[
        {"key": "master.lsgd",           "label": "LSGDs"},
        {"key": "master.wards",          "label": "Wards"},
        {"key": "master.districts",      "label": "Districts"},
        {"key": "master.states",         "label": "States"},
        {"key": "master.service_types",  "label": "Service types"},
        {"key": "master.holidays",       "label": "Holidays"},
        {"key": "master.pricing",        "label": "Pricing & packages"},
    ]),
    _mod("settings", "System Settings", [
        {"key": "settings.branding", "label": "Branding & domains", "capability": "advanced"},
        {"key": "settings.integrations", "label": "3rd-party integrations", "capability": "advanced"},
    ]),
    _mod("reports", "Reports & Insights", [
        {"key": "reports.export", "label": "Export reports", "capability": "advanced"},
    ]),
    _mod("certificates", "Certificates", [
        {"key": "certificates.send", "label": "Email dispatch", "capability": "advanced"},
    ]),
    _mod("gov", "Government Portal", [
        {"key": "gov.approve", "label": "Approve applications", "capability": "advanced"},
    ]),
]

# Collect every permission key across modules AND submodules so the
# `_validate_perms` gate accepts new submodule keys.
def _collect_keys(catalog: List[dict]) -> set:
    keys = set()
    for m in catalog:
        for c in m.get("children", []):
            keys.add(c["key"])
        for s in m.get("submodules", []) or []:
            for c in s.get("children", []):
                keys.add(c["key"])
    return keys


ALL_PERMISSION_KEYS = _collect_keys(MODULES_CATALOG)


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
