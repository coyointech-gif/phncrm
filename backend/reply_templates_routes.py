"""Reply Templates (Iter 113) — canned replies for CRM chat + tickets.

Each template belongs to a tenant, has a title, body text, an optional
tag list (used by the composer picker to filter by topic), and is
soft-deleted via `is_active`. Only admin / manager roles can create /
edit / delete templates; every staff role can list them for use in the
chat composer.
"""
from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import (
    db, get_current_user, audit, new_id, now_iso,
    require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
)

router = APIRouter(tags=["reply-templates"])

_ADMIN_ROLES = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)


class TemplateIn(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    body: str = Field(min_length=2, max_length=2000)
    tags: List[str] = Field(default_factory=list)
    is_auto_ack: bool = False  # Iter 133 — mark for grievance auto-ack fallback


class TemplateUpdateIn(BaseModel):
    title: Optional[str] = None
    body: Optional[str] = None
    tags: Optional[List[str]] = None
    is_active: Optional[bool] = None
    is_auto_ack: Optional[bool] = None


def _clean_tags(tags: Optional[List[str]]) -> List[str]:
    if not tags:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for t in tags:
        s = (t or "").strip().lower()
        if not s or s in seen:
            continue
        if len(s) > 40:
            s = s[:40]
        seen.add(s)
        out.append(s)
    return out[:12]


@router.get("/reply-templates")
async def list_templates(tag: Optional[str] = None,
                          include_inactive: bool = False,
                          user: dict = Depends(get_current_user)):
    """List reply templates for this tenant. Any authenticated staff can
    read (they're all potential composer users)."""
    q: dict = {"tenant_id": user["tenant_id"]}
    if not include_inactive:
        q["is_active"] = True
    if tag:
        q["tags"] = tag.strip().lower()
    rows = await db.reply_templates.find(q, {"_id": 0}).sort("title", 1).to_list(500)
    return rows


@router.get("/reply-templates/tags")
async def list_template_tags(user: dict = Depends(get_current_user)):
    """Return the distinct set of tags in this tenant's template
    library — used to render the tag-filter chips in the picker."""
    pipeline = [
        {"$match": {"tenant_id": user["tenant_id"], "is_active": True}},
        {"$unwind": "$tags"},
        {"$group": {"_id": "$tags", "count": {"$sum": 1}}},
        {"$sort": {"_id": 1}},
    ]
    rows = await db.reply_templates.aggregate(pipeline).to_list(200)
    return [{"tag": r["_id"], "count": r["count"]} for r in rows if r["_id"]]


@router.post("/reply-templates")
async def create_template(body: TemplateIn,
                            user: dict = Depends(require_roles(*_ADMIN_ROLES))):
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "title": body.title.strip(),
        "body": body.body.strip(),
        "tags": _clean_tags(body.tags),
        "is_auto_ack": bool(body.is_auto_ack),
        "is_active": True,
        # Iter 114 — usage counters seed to zero; incremented by /use endpoint
        "use_count": 0,
        "last_used_at": None,
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "created_by": user["id"],
        "created_by_name": user.get("name") or user.get("email"),
    }
    await db.reply_templates.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "reply_template.create", doc["id"])
    doc.pop("_id", None)
    return doc


@router.put("/reply-templates/{tid}")
async def update_template(tid: str, body: TemplateUpdateIn,
                            user: dict = Depends(require_roles(*_ADMIN_ROLES))):
    patch = {k: v for k, v in body.model_dump().items() if v is not None}
    if "title" in patch:
        patch["title"] = patch["title"].strip()
        if len(patch["title"]) < 2:
            raise HTTPException(400, "Title must be at least 2 characters")
    if "body" in patch:
        patch["body"] = patch["body"].strip()
        if len(patch["body"]) < 2:
            raise HTTPException(400, "Body must be at least 2 characters")
    if "tags" in patch:
        patch["tags"] = _clean_tags(patch["tags"])
    if not patch:
        raise HTTPException(400, "Nothing to update")
    patch["updated_at"] = now_iso()
    res = await db.reply_templates.update_one(
        {"id": tid, "tenant_id": user["tenant_id"]}, {"$set": patch},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "reply_template.update", tid, meta=patch)
    return {"success": True}


@router.delete("/reply-templates/{tid}")
async def delete_template(tid: str,
                            user: dict = Depends(require_roles(*_ADMIN_ROLES))):
    """Soft-delete: flip `is_active` to False so template usage history
    stays intact even after admins remove the template from the picker."""
    res = await db.reply_templates.update_one(
        {"id": tid, "tenant_id": user["tenant_id"]},
        {"$set": {"is_active": False, "updated_at": now_iso()}},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "reply_template.delete", tid)
    return {"success": True}


@router.post("/reply-templates/{tid}/use")
async def mark_template_used(tid: str,
                               user: dict = Depends(get_current_user)):
    """Iter 114 — bump the template's usage counter and stamp
    `last_used_at`. Called by the composer picker every time a staff
    member selects a template. Any authenticated staff role can call
    this (usage tracking is not privileged)."""
    res = await db.reply_templates.update_one(
        {"id": tid, "tenant_id": user["tenant_id"], "is_active": True},
        {
            "$inc": {"use_count": 1},
            "$set": {"last_used_at": now_iso()},
        },
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    return {"success": True}
