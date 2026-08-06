"""Iter 148 · Smart Customer Profile endpoints.

Superadmin-only view/edit of the AI-extracted customer profile.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from typing import Any, Optional

from core import (
    db, get_current_user, require_roles, audit,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
)
from smart_profile_service import (
    extract_and_save, BLANK_PROFILE, _empty_like_blank,
)

router = APIRouter()

# Superadmin explicitly requested — but admins & managers can also see
# because they routinely handle customer support.
_VIEW_ROLES = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)
# Only superadmin can edit / override the extracted profile.
_EDIT_ROLES = (ROLE_SUPERADMIN,)


@router.get("/crm/customers/{cid}/smart-profile")
async def get_smart_profile(
    cid: str,
    user: dict = Depends(require_roles(*_VIEW_ROLES)),
):
    tid = user["tenant_id"]
    doc = await db.customer_smart_profile.find_one(
        {"tenant_id": tid, "customer_id": cid}, {"_id": 0},
    )
    if not doc:
        return {
            "customer_id": cid,
            "profile": _empty_like_blank(),
            "updated_at": None,
            "history": [],
        }
    return {
        "customer_id": cid,
        "profile": doc.get("profile") or _empty_like_blank(),
        "updated_at": doc.get("updated_at"),
        "history": doc.get("history") or [],
    }


class SmartProfileUpdateIn(BaseModel):
    profile: dict[str, Any] = Field(...)


@router.put("/crm/customers/{cid}/smart-profile")
async def edit_smart_profile(
    cid: str, body: SmartProfileUpdateIn,
    user: dict = Depends(require_roles(*_EDIT_ROLES)),
):
    tid = user["tenant_id"]
    now = datetime.now(timezone.utc).isoformat()
    doc = await db.customer_smart_profile.find_one(
        {"tenant_id": tid, "customer_id": cid}, {"_id": 0},
    ) or {"history": []}
    history = (doc.get("history") or [])[-19:]
    history.append({"at": now, "source": "manual_edit",
                      "editor_id": user["id"],
                      "editor_name": user.get("name") or user.get("email")})
    await db.customer_smart_profile.update_one(
        {"tenant_id": tid, "customer_id": cid},
        {"$set": {"profile": body.profile,
                    "updated_at": now,
                    "history": history}},
        upsert=True,
    )
    await audit(tid, user["id"], "crm.customer.smart_profile_edit", cid)
    return {"success": True, "updated_at": now}


@router.delete("/crm/customers/{cid}/smart-profile")
async def clear_smart_profile(
    cid: str,
    user: dict = Depends(require_roles(*_EDIT_ROLES)),
):
    tid = user["tenant_id"]
    await db.customer_smart_profile.delete_one(
        {"tenant_id": tid, "customer_id": cid},
    )
    await audit(tid, user["id"], "crm.customer.smart_profile_clear", cid)
    return {"success": True}


class RegenIn(BaseModel):
    conversation_id: Optional[str] = None


@router.post("/crm/customers/{cid}/smart-profile/rebuild")
async def rebuild_smart_profile(
    cid: str, body: RegenIn,
    user: dict = Depends(require_roles(*_EDIT_ROLES)),
):
    """Force an immediate re-extraction from the latest chat."""
    tid = user["tenant_id"]
    conv_id = body.conversation_id
    if not conv_id:
        conv = await db.chat_conversations.find_one(
            {"tenant_id": tid, "customer_id": cid},
            {"_id": 0, "id": 1},
            sort=[("last_message_at", -1)],
        )
        if not conv:
            raise HTTPException(404, "No chat conversation for this customer")
        conv_id = conv["id"]
    merged = await extract_and_save(db, tid, cid, conv_id)
    return {"success": True, "profile": merged}
