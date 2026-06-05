"""OTP Settings — superadmin-managed configuration that controls how
customer-signup OTPs are dispatched.

Single document per tenant in `db.otp_settings`:
    {
        "tenant_id": "...",
        "mobile_enabled": True,     # default
        "email_enabled": False,     # default
        "dual_enabled": False,      # when True, mobile+email both receive
                                    # the SAME OTP (overrides individual
                                    # toggles for the dispatch path).
        "updated_at": "...",
        "updated_by": "...",
    }
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from core import db, require_roles, now_iso, audit

logger = logging.getLogger("otp_settings")

admin_router = APIRouter(prefix="/admin/otp-settings", tags=["otp-settings"])
ADMIN_DEP = require_roles("superadmin", "admin")

DEFAULTS = {
    "mobile_enabled": True,
    "email_enabled": False,
    "dual_enabled": False,
}


class OTPSettingsIn(BaseModel):
    mobile_enabled: Optional[bool] = None
    email_enabled: Optional[bool] = None
    dual_enabled: Optional[bool] = None


async def get_settings(tenant_id: str) -> dict:
    """Returns the effective OTP settings, filled with defaults where
    fields are missing. Public helper used by customer_routes."""
    doc = await db.otp_settings.find_one({"tenant_id": tenant_id}, {"_id": 0})
    out = {**DEFAULTS}
    if doc:
        for k, v in doc.items():
            if k in DEFAULTS and v is not None:
                out[k] = v
        out["updated_at"] = doc.get("updated_at")
        out["updated_by"] = doc.get("updated_by")
    out["tenant_id"] = tenant_id
    # Safety: if all three toggles are off, mobile auto-enabled so signups
    # never silently break.
    if not (out["mobile_enabled"] or out["email_enabled"] or out["dual_enabled"]):
        out["mobile_enabled"] = True
    return out


@admin_router.get("")
async def get_otp_settings(user: dict = Depends(ADMIN_DEP)):
    return await get_settings(user["tenant_id"])


# Public-read so the customer registration page can render the email
# field conditionally. Returns only the toggles, no metadata.
public_router = APIRouter(prefix="/public/otp-settings",
                            tags=["otp-settings-public"])


@public_router.get("")
async def public_otp_settings(request: Request):
    import os
    tenant_id = request.headers.get("X-Tenant-Id") or os.environ.get(
        "DEFAULT_TENANT_ID", "tenant_rescigo_default")
    s = await get_settings(tenant_id)
    return {
        "mobile_enabled": s["mobile_enabled"],
        "email_enabled": s["email_enabled"],
        "dual_enabled": s["dual_enabled"],
    }


@admin_router.put("")
async def update_otp_settings(body: OTPSettingsIn,
                                  request: Request,
                                  user: dict = Depends(ADMIN_DEP)):
    patch: dict = {}
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is not None:
            patch[k] = bool(v)
    if not patch:
        return await get_settings(user["tenant_id"])
    # When `dual_enabled` is turned on, force both channels on so the
    # admin UI invariants hold.
    if patch.get("dual_enabled") is True:
        patch["mobile_enabled"] = True
        patch["email_enabled"] = True
    patch["tenant_id"] = user["tenant_id"]
    patch["updated_at"] = now_iso()
    patch["updated_by"] = user["id"]
    await db.otp_settings.update_one(
        {"tenant_id": user["tenant_id"]},
        {"$set": patch},
        upsert=True,
    )
    await audit(user["tenant_id"], user["id"], "otp_settings.update",
                target="otp_settings", meta=patch)
    return await get_settings(user["tenant_id"])
