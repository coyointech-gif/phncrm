"""Iter 220i — In-app notifications for admin/office/manager users.

Notification writes already exist elsewhere in the codebase (SR reschedule,
SR schedule → supervisor, etc.) and land in the shared `notifications`
collection with `recipient_type="user"` and `recipient_id=<user.id>`.

These endpoints give the admin panel a lightweight bell:
  • GET  /notifications/me            — recent notifications (paged)
  • GET  /notifications/me/unread-count
  • PATCH /notifications/{id}/read
  • POST /notifications/mark-all-read
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from core import db, get_current_user, now_iso

router = APIRouter(tags=["notifications"])


@router.get("/notifications/me")
async def list_my_notifications(
    limit: int = 30,
    unread_only: bool = False,
    user: dict = Depends(get_current_user),
):
    q: dict = {"tenant_id": user["tenant_id"],
               "recipient_type": "user",
               "recipient_id": user["id"]}
    if unread_only:
        q["read_at"] = None
    rows = await db.notifications.find(q, {"_id": 0}) \
        .sort("created_at", -1) \
        .to_list(max(1, min(limit, 200)))
    return {"notifications": rows, "count": len(rows)}


@router.get("/notifications/me/unread-count")
async def my_unread_count(user: dict = Depends(get_current_user)):
    n = await db.notifications.count_documents({
        "tenant_id": user["tenant_id"],
        "recipient_type": "user",
        "recipient_id": user["id"],
        "read_at": None,
    })
    return {"unread": n}


@router.patch("/notifications/{nid}/read")
async def mark_notification_read(nid: str,
                                  user: dict = Depends(get_current_user)):
    r = await db.notifications.update_one(
        {"id": nid, "tenant_id": user["tenant_id"],
         "recipient_type": "user", "recipient_id": user["id"]},
        {"$set": {"read_at": now_iso()}},
    )
    if not r.matched_count:
        raise HTTPException(404, "Notification not found")
    return {"success": True}


@router.post("/notifications/mark-all-read")
async def mark_all_read(user: dict = Depends(get_current_user)):
    r = await db.notifications.update_many(
        {"tenant_id": user["tenant_id"], "recipient_type": "user",
         "recipient_id": user["id"], "read_at": None},
        {"$set": {"read_at": now_iso()}},
    )
    return {"success": True, "marked": r.modified_count}
