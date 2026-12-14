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
# ─────────────────────────────────────────────────────────────
# Modules catalog — declarative list of what a role can be granted
# access to. Every module exposes three CANONICAL capabilities
# (view / edit / add) plus any module-specific advanced ones so the
# admin UI can render a clean 3-column matrix by default, with an
# "Advanced permissions" drawer for the rest.
#
# ┌─────────────────── DEV GUIDE — SOURCE OF TRUTH ───────────────────┐
# │ Whenever you add a new admin module or submodule (a new folder    │
# │ under /app/frontend/src/pages/ + a sidebar link + a FastAPI route │
# │ prefix), you MUST add it below. The presence of a key here is     │
# │ what makes the module appear in:                                  │
# │   · Staff → Roles & Permission Management (checkbox matrix)       │
# │   · Custom Role builder (Superadmin)                              │
# │   · Sidebar visibility gates (via ProtectedRoute)                 │
# │ Adding a new PUBLIC marketing page? Register it in                │
# │ /app/backend/site_pages_routes.py::SITE_PAGES instead — that is   │
# │ the CMS registry that drives Admin → Content Management.          │
# └───────────────────────────────────────────────────────────────────┘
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
    _mod("master", "Master Control", [
        {"key": "master.import", "label": "Bulk import from CSV", "capability": "advanced"},
    ], submodules=[
        {"key": "master.locations",         "label": "Location Hierarchy"},
        {"key": "master.zones",             "label": "Health Zones"},
        {"key": "master.schedules",         "label": "Collection Schedule"},
        {"key": "master.special_dates",     "label": "Special Collection Dates"},
        {"key": "master.drop_locations",    "label": "Drop Locations"},
        {"key": "master.service_categories","label": "Service Categories"},
        {"key": "master.services",          "label": "Service Types"},
        {"key": "master.waste_types",       "label": "Waste Types"},
        {"key": "master.waste_report",      "label": "Waste Reports"},
        {"key": "master.distance_pricing",  "label": "Distance Pricing"},
        {"key": "master.priority_charges",  "label": "Service Priority Charges"},
        {"key": "master.products",          "label": "Products"},
        {"key": "master.packages",          "label": "Packages"},
        {"key": "master.calculator",        "label": "Price Calculator"},
        {"key": "master.lsgd",              "label": "LSGDs"},
        {"key": "master.wards",             "label": "Wards"},
        {"key": "master.districts",         "label": "Districts"},
        {"key": "master.states",            "label": "States"},
        {"key": "master.holidays",          "label": "Holidays"},
        {"key": "master.pricing",           "label": "Pricing & Packages (legacy)"},
    ]),
    _mod("workforce", "Staff Management & Workforce", [
        {"key": "workforce.staff_edit",   "label": "Manage field staff",  "capability": "advanced"},
        {"key": "workforce.office_edit",  "label": "Manage office staff", "capability": "advanced"},
        {"key": "workforce.payroll_run",  "label": "Run payroll",         "capability": "advanced"},
        {"key": "workforce.roles_edit",   "label": "Edit roles & permissions", "capability": "advanced"},
    ], submodules=[
        {"key": "workforce.staff_list",    "label": "Staff List (Office)"},
        {"key": "workforce.staff_create",  "label": "Create Staff"},
        {"key": "workforce.attendance",    "label": "Attendance & Time"},
        {"key": "workforce.break_logs",    "label": "Break & Activity Logs"},
        {"key": "workforce.performance",   "label": "Performance Tracking"},
        {"key": "workforce.payroll",       "label": "Payroll Summary"},
        {"key": "workforce.roles",         "label": "Roles & Permissions"},
        {"key": "workforce.field_staff",   "label": "Field Staff"},
        {"key": "workforce.leaderboard",   "label": "Leaderboard"},
        {"key": "workforce.shifts",        "label": "Shift Scheduler"},
        {"key": "workforce.fleet",         "label": "Fleet & Vehicles"},
    ]),
    _mod("customers", "Customer Management", [
        {"key": "customers.delete", "label": "Delete customers", "capability": "advanced"},
        {"key": "customers.export", "label": "Export CSV",       "capability": "advanced"},
    ], submodules=[
        {"key": "customers.list",                   "label": "Customer List"},
        {"key": "customers.verify",                 "label": "Verification Queue"},
        {"key": "customers.referrals_affiliate",    "label": "Referral · Affiliate"},
        {"key": "customers.referrals_partners",     "label": "Referral · Partners"},
        {"key": "customers.referrals_performance",  "label": "Referral · Performance"},
        {"key": "customers.rewards",                "label": "Customer Rewards"},
    ]),
    _mod("crm", "CRM & Leads", [
        {"key": "crm.assign", "label": "Assign to agents", "capability": "advanced"},
    ], submodules=[
        {"key": "crm.leads",                "label": "Leads Pipeline"},
        {"key": "crm.contact_submissions",  "label": "Contact Submissions"},
        {"key": "crm.tickets",              "label": "Tickets"},
        {"key": "crm.tasks",                "label": "Tasks"},
        {"key": "crm.chats",                "label": "Chats · Rigo"},
        {"key": "crm.whatsapp",             "label": "WhatsApp CRM"},
        {"key": "crm.followups",            "label": "Followups"},
    ]),
    _mod("operations", "Operations & Chain of Custody", [
        {"key": "operations.close",  "label": "Close service requests", "capability": "advanced"},
        {"key": "operations.assign", "label": "Assign to staff",         "capability": "advanced"},
    ], submodules=[
        {"key": "operations.planning",             "label": "Daily Planning & Tasks"},
        {"key": "operations.service_requests",     "label": "Service Requests"},
        {"key": "operations.service_requests_daily","label": "Daily Collection List"},
        {"key": "operations.sr_inbox",             "label": "Customer-made SR Inbox"},
        {"key": "operations.sr_alerts",            "label": "SR Push Alerts · Cascade"},
        {"key": "operations.assignments",          "label": "Assign Field & Office Staff"},
        {"key": "operations.timing",               "label": "Operations Timing"},
        {"key": "operations.skip_analytics",       "label": "Skip Analytics"},
        {"key": "operations.routes_daily",         "label": "Route · Daily View"},
        {"key": "operations.routes_new",           "label": "Route · Create Plan"},
        {"key": "operations.routes_optimized",     "label": "Route · Optimized"},
        {"key": "operations.routes_ai_suggest",    "label": "Route · AI Suggest"},
        {"key": "operations.routes_jobs",          "label": "Route · Jobs"},
        {"key": "operations.live_ops",             "label": "Live Ops Dashboard"},
        {"key": "operations.qr_inventory",         "label": "QR & Inventory"},
        {"key": "operations.disposal",             "label": "Disposal Center"},
        {"key": "operations.daily_briefing",       "label": "Daily Briefing (AI)"},
    ]),
    _mod("finance", "Risk & Finance", [
        {"key": "finance.refund", "label": "Issue refunds",   "capability": "advanced"},
    ], submodules=[
        {"key": "finance.fraud",             "label": "Fraud & Control"},
        {"key": "finance.invoices",          "label": "Invoices"},
        {"key": "finance.invoices_pending",  "label": "Invoice Pending"},
        {"key": "finance.transactions",      "label": "Transactions"},
        {"key": "finance.razorpay",          "label": "Razorpay Payments"},
        {"key": "finance.manual_upi",        "label": "Manual UPI Verifications"},
        {"key": "finance.emails",            "label": "Email Log"},
        {"key": "finance.revenue",           "label": "Revenue"},
        {"key": "finance.rollup",            "label": "Rollup & CRM"},
        {"key": "finance.settings",          "label": "Finance Settings"},
        {"key": "finance.expenses",          "label": "Expenses"},
        {"key": "finance.expenses_approve",  "label": "Approve/Reject Expenses",
          "capability": "advanced"},
    ]),
    _mod("reports", "Insights & Impact", [
        {"key": "reports.export", "label": "Export reports", "capability": "advanced"},
    ], submodules=[
        {"key": "reports.analytics",     "label": "Analytics & Reports"},
        {"key": "reports.waste_report",  "label": "Waste Reports"},
        {"key": "reports.sdg_dashboard", "label": "SDG Impact Dashboard"},
    ]),
    _mod("certificates", "Certificates & Training Academy", [
        {"key": "certificates.send", "label": "Email dispatch", "capability": "advanced"},
    ], submodules=[
        {"key": "certificates.list",                  "label": "Customer Certificates"},
        {"key": "certificates.institutional",         "label": "Institutional Certs"},
        {"key": "certificates.lms_config",            "label": "LMS Configuration"},
        {"key": "certificates.training_partners",     "label": "Institutional Partners"},
        {"key": "certificates.training_public",       "label": "Public Academy"},
    ]),
    _mod("settings", "System & Administration", [
        {"key": "settings.branding",     "label": "Branding & domains",       "capability": "advanced"},
        {"key": "settings.integrations", "label": "3rd-party integrations",   "capability": "advanced"},
    ], submodules=[
        {"key": "settings.general",            "label": "System Settings"},
        {"key": "settings.printer",            "label": "Bluetooth Printer"},
        {"key": "settings.scale",              "label": "Weight Scale"},
        {"key": "settings.chat_bot",           "label": "Chat Bot · Rigo"},
        {"key": "settings.reply_templates",    "label": "Reply Templates"},
        {"key": "settings.otp",                "label": "OTP Settings"},
        {"key": "settings.data_sync",          "label": "Data Sync (Prod ⇄ Builder)"},
        {"key": "settings.audit_logs",         "label": "Audit Logs"},
        {"key": "settings.service_partners",   "label": "Service Partners"},
        {"key": "settings.gov_users",          "label": "Government Users"},
        {"key": "settings.franchise",          "label": "Franchise Management"},
        {"key": "settings.publications",       "label": "Publications CMS"},
        {"key": "settings.about_editor",       "label": "About Us · Editor"},
        {"key": "settings.nav_menus",          "label": "Menu Navigation"},
        {"key": "settings.careers",            "label": "Job Postings"},
        {"key": "settings.agencies",           "label": "Agency Directory"},
        {"key": "settings.registration_certs", "label": "Registration Certs"},
        {"key": "settings.media",              "label": "Media Library"},
        {"key": "settings.site_pages",         "label": "Public Pages Visibility"},
    ]),
    _mod("commerce", "Commerce", [
        {"key": "commerce.fulfill", "label": "Fulfil & ship orders", "capability": "advanced"},
    ], submodules=[
        {"key": "commerce.products", "label": "Products"},
        {"key": "commerce.orders",   "label": "Orders"},
        {"key": "commerce.delivery", "label": "Delivery"},
    ]),
    _mod("fleet", "Fleet & Zones", [
        {"key": "fleet.route", "label": "Route planning", "capability": "advanced"},
    ], submodules=[
        {"key": "fleet.vehicles",  "label": "Vehicles"},
        {"key": "fleet.tracking",  "label": "Live Tracking"},
    ]),
    _mod("gov", "Government Portal", [
        {"key": "gov.approve", "label": "Approve applications", "capability": "advanced"},
    ], submodules=[
        {"key": "gov.applications",  "label": "Applications"},
        {"key": "gov.reports",       "label": "Government Reports"},
    ]),
    # ── Iter 175 · standalone top-level admin modules ─────────────────
    _mod("analytics", "Analytics", []),
    _mod("audit_logs", "Audit Logs & Compliance", [
        {"key": "audit_logs.export", "label": "Export CSV", "capability": "advanced"},
    ]),
    _mod("fraud", "Fraud Center", [
        {"key": "fraud.resolve", "label": "Resolve cases", "capability": "advanced"},
    ]),
    _mod("emdispatch", "EmDispatch (Ambulance Console)", [], submodules=[
        {"key": "emdispatch.console",  "label": "Dispatcher Console"},
        {"key": "emdispatch.trips",    "label": "Trips"},
    ]),
    _mod("coordinator", "Coordinator Console", []),
    _mod("franchise", "Franchise", [], submodules=[
        {"key": "franchise.applications", "label": "Applications"},
        {"key": "franchise.pipeline",     "label": "Pipeline"},
    ]),
    _mod("partner", "Partner Portal", []),
    _mod("training_admin", "Training Admin", [], submodules=[
        {"key": "training_admin.courses",     "label": "Courses"},
        {"key": "training_admin.enrollments", "label": "Enrollments"},
    ]),
    _mod("careers", "Careers (Jobs Editor)", []),
    # ── Iter 175 · additional admin route trees ───────────────────────
    _mod("admin", "Admin Console (misc)", [], submodules=[
        {"key": "admin.content",         "label": "Content · CMS Pages"},
        {"key": "admin.media",           "label": "Media Library"},
        {"key": "admin.nav_menus",       "label": "Navigation Menus"},
        {"key": "admin.site_pages",      "label": "Site Pages Visibility"},
        {"key": "admin.staff_mgmt",      "label": "Staff Management"},
        {"key": "admin.customer_app_cms","label": "Customer App CMS"},
        {"key": "admin.data_sync",       "label": "Data Sync"},
        {"key": "admin.eagleeye",        "label": "EagleEye"},
        {"key": "admin.otp_settings",    "label": "OTP Settings"},
        {"key": "admin.registration_certs","label": "Registration Certificates"},
        {"key": "admin.institutional_certs","label": "Institutional Certificates"},
        {"key": "admin.gov_users",       "label": "Gov Users"},
        {"key": "admin.agencies",        "label": "Agencies"},
        {"key": "admin.hospitals",       "label": "Hospitals"},
        {"key": "admin.service_partners","label": "Service Partners"},
        {"key": "admin.training_partners","label": "Training Partners"},
        {"key": "admin.manual_payments", "label": "Manual Payments"},
        {"key": "admin.ad_banners",      "label": "Ad Banners"},
        {"key": "admin.alarm_sounds",    "label": "Alarm Sounds"},
        {"key": "admin.audit_ticket_purges","label": "Audit · Ticket Purges"},
    ]),
    _mod("pricing", "Pricing", [], submodules=[
        {"key": "pricing.calculator",         "label": "Calculator"},
        {"key": "pricing.charges",            "label": "Extra Charges"},
        {"key": "pricing.distance",           "label": "Distance Charges"},
        {"key": "pricing.packages",           "label": "Packages"},
        {"key": "pricing.products",           "label": "Products"},
        {"key": "pricing.service_categories", "label": "Service Categories"},
        {"key": "pricing.services",           "label": "Services"},
        {"key": "pricing.waste_report",       "label": "Waste Report"},
        {"key": "pricing.waste_types",        "label": "Waste Types"},
    ]),
    _mod("service_partner", "Service Partner Console", [], submodules=[
        {"key": "service_partner.dashboard",  "label": "Dashboard"},
        {"key": "service_partner.deliveries", "label": "Deliveries"},
        {"key": "service_partner.health",     "label": "Health Services"},
        {"key": "service_partner.listings",   "label": "Listings"},
        {"key": "service_partner.orders",     "label": "Orders"},
    ]),
    _mod("live", "Live Operations Dashboard", [], submodules=[
        {"key": "live.dashboard", "label": "Dashboard"},
    ]),
    _mod("disposal", "Disposal Facility", []),
    _mod("qr", "QR & Bag Portal", []),
    _mod("training", "Training Portal (Staff/Students)", []),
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
