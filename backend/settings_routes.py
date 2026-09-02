"""Module 15: System Settings — tenant config, feature toggles, API keys, security."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from typing import Optional, List, Dict
from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN,
)

router = APIRouter(tags=["settings"])

DEFAULT_FEATURES = {
    "crm": True, "operations": True, "live_dashboard": True,
    "fleet": True, "qr": True, "disposal": True, "fraud": True,
    "finance": True, "certificates": True, "franchise": True,
    "government_portal": False, "mobile_customer": False,
    # Iter 198 · Razorpay "Confirm by Pay & Book Now" button on the
    # customer new-SR flow. Off by default; superadmin toggles it on
    # from Settings → Features.
    "pay_and_book": False,
}
DEFAULT_SECURITY = {
    "password_min_length": 8,
    "session_hours": 12,
    "max_failed_attempts": 5,
    "lockout_minutes": 15,
    "enforce_device_binding": True,
}


class TenantCfgIn(BaseModel):
    name: Optional[str] = None
    display_name: Optional[str] = None
    support_email: Optional[str] = None
    support_phone: Optional[str] = None
    logo_url: Optional[str] = None
    timezone: str = "Asia/Kolkata"
    currency: str = "INR"
    default_daily_hours: float = 8.0  # tenant-wide baseline for staff duty expectations
    default_response_sla_hours: float = 4.0
    default_completion_sla_hours: float = 48.0


class FeaturesIn(BaseModel):
    features: Dict[str, bool]


class SecurityIn(BaseModel):
    password_min_length: int = Field(ge=6, le=64)
    session_hours: int = Field(ge=1, le=168)
    max_failed_attempts: int = Field(ge=3, le=20)
    lockout_minutes: int = Field(ge=5, le=1440)
    enforce_device_binding: bool = True


class ApiKeyIn(BaseModel):
    provider: str  # twilio, google_maps, razorpay, phonepe, zoho, whatsapp
    key_name: str  # e.g. "api_key", "secret"
    value: str


# ============= Tenant config =============
@router.get("/settings/tenant")
async def get_tenant(user: dict = Depends(get_current_user)):
    t = await db.tenants.find_one({"id": user["tenant_id"]}, {"_id": 0})
    return t or {}


@router.put("/settings/tenant")
async def update_tenant(body: TenantCfgIn,
                         user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    payload = {k: v for k, v in body.model_dump().items() if v is not None}
    await db.tenants.update_one(
        {"id": user["tenant_id"]},
        {"$set": {**payload, "updated_at": now_iso()}},
    )
    await audit(user["tenant_id"], user["id"], "settings.tenant.update", meta=payload)
    return {"success": True}


# ============= Features =============
async def _get_features(tid: str) -> dict:
    doc = await db.feature_flags.find_one({"tenant_id": tid}, {"_id": 0})
    flags = dict(DEFAULT_FEATURES)
    if doc:
        flags.update(doc.get("features", {}))
    return flags


@router.get("/settings/features")
async def get_features(user: dict = Depends(get_current_user)):
    return await _get_features(user["tenant_id"])


@router.put("/settings/features")
async def update_features(body: FeaturesIn,
                           user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    current = await _get_features(user["tenant_id"])
    # only allow toggling known flags; ignore unknown keys
    filtered = {k: bool(v) for k, v in body.features.items() if k in DEFAULT_FEATURES}
    current.update(filtered)
    await db.feature_flags.update_one(
        {"tenant_id": user["tenant_id"]},
        {"$set": {"tenant_id": user["tenant_id"], "features": current,
                  "updated_at": now_iso()}},
        upsert=True,
    )
    await audit(user["tenant_id"], user["id"], "settings.features.update",
                meta=body.features)
    return {"success": True}


# ============= Security =============
async def _get_security(tid: str) -> dict:
    doc = await db.security_settings.find_one({"tenant_id": tid}, {"_id": 0})
    if not doc:
        return DEFAULT_SECURITY
    return {k: doc.get(k, v) for k, v in DEFAULT_SECURITY.items()}


@router.get("/settings/security")
async def get_security(user: dict = Depends(get_current_user)):
    return await _get_security(user["tenant_id"])


@router.put("/settings/security")
async def update_security(body: SecurityIn,
                           user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    await db.security_settings.update_one(
        {"tenant_id": user["tenant_id"]},
        {"$set": {"tenant_id": user["tenant_id"], **body.model_dump(),
                  "updated_at": now_iso()}},
        upsert=True,
    )
    await audit(user["tenant_id"], user["id"], "settings.security.update")
    return {"success": True}


# ============= API keys =============
def _mask(value: str) -> str:
    if not value or len(value) <= 8:
        return "••••"
    return value[:4] + "…" + value[-4:]


@router.get("/settings/api-keys")
async def list_api_keys(user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    rows = await db.api_keys.find({"tenant_id": user["tenant_id"]}, {"_id": 0}).to_list(200)
    return [{"id": r["id"], "provider": r["provider"], "key_name": r["key_name"],
             "masked": _mask(r["value"]), "created_at": r["created_at"]}
            for r in rows]


@router.post("/settings/api-keys")
async def add_api_key(body: ApiKeyIn,
                       user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
           **body.model_dump(), "created_at": now_iso(), "created_by": user["id"]}
    await db.api_keys.update_one(
        {"tenant_id": user["tenant_id"], "provider": body.provider, "key_name": body.key_name},
        {"$set": doc}, upsert=True,
    )
    await audit(user["tenant_id"], user["id"], "settings.api_key.upsert",
                f"{body.provider}:{body.key_name}")
    return {"success": True}


@router.delete("/settings/api-keys/{kid}")
async def delete_api_key(kid: str,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    await db.api_keys.delete_one({"id": kid, "tenant_id": user["tenant_id"]})
    await audit(user["tenant_id"], user["id"], "settings.api_key.delete", kid)
    return {"success": True}


# ============= Backup (metadata only; real backups are infra concern) =============
@router.post("/settings/backup/snapshot")
async def snapshot(user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    counts = {}
    for col in ["customers", "tasks", "invoices", "transactions", "field_staff",
                "vehicles", "qr_bags", "certificates", "alerts", "audit_logs"]:
        counts[col] = await db[col].count_documents({"tenant_id": user["tenant_id"]})
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
           "counts": counts, "total_records": sum(counts.values()),
           "created_at": now_iso(), "created_by": user["id"]}
    await db.backup_snapshots.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "settings.backup.snapshot",
                meta={"total": doc["total_records"]})
    doc.pop("_id", None)
    return doc


@router.get("/settings/backup/snapshots")
async def list_snapshots(user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    return await db.backup_snapshots.find(
        {"tenant_id": user["tenant_id"]}, {"_id": 0}
    ).sort("created_at", -1).to_list(50)


# ============= Role matrix (static) =============
@router.get("/settings/roles")
async def role_matrix(user: dict = Depends(get_current_user)):
    """Returns the RBAC permission matrix — for admin UI display."""
    return {
        "roles": [
            {"key": "superadmin", "label": "Super Admin", "description": "Cross-tenant god mode"},
            {"key": "admin", "label": "Admin", "description": "Full access within tenant"},
            {"key": "manager", "label": "Manager", "description": "Edit most data, cannot delete or change settings"},
            {"key": "office_staff", "label": "Office Staff", "description": "Read-only access"},
        ],
        "permissions": [
            {"module": "Master Control", "view": ["all"], "edit": ["superadmin", "admin", "manager"], "delete": ["superadmin", "admin"]},
            {"module": "Pricing Engine", "view": ["all"], "edit": ["superadmin", "admin", "manager"], "delete": ["superadmin", "admin"]},
            {"module": "Customer Mgmt", "view": ["all"], "edit": ["superadmin", "admin", "manager"], "delete": ["superadmin", "admin"]},
            {"module": "Operations", "view": ["all"], "edit": ["superadmin", "admin", "manager"], "delete": ["superadmin", "admin"]},
            {"module": "Fleet", "view": ["all"], "edit": ["superadmin", "admin", "manager"], "delete": ["superadmin", "admin"]},
            {"module": "QR & Inventory", "view": ["all"], "edit": ["superadmin", "admin", "manager"], "delete": ["superadmin", "admin"]},
            {"module": "Finance · Refunds", "view": ["superadmin", "admin", "manager"], "edit": ["superadmin", "admin"], "delete": ["superadmin", "admin"]},
            {"module": "Finance · Settings", "view": ["superadmin", "admin"], "edit": ["superadmin", "admin"], "delete": ["superadmin", "admin"]},
            {"module": "System Settings", "view": ["superadmin", "admin"], "edit": ["superadmin", "admin"], "delete": ["superadmin", "admin"]},
            {"module": "Audit Logs", "view": ["superadmin", "admin", "manager"], "edit": [], "delete": []},
        ],
    }
