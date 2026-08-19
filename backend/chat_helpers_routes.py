"""Chat helpers · Iter 157.

- `GET/PUT /crm/settings/ai-chat`   — tenant-wide switch that hides the
  AI-reply / suggest button for every staff member when off. Only
  superadmin may toggle.
- `GET /crm/chat/customer-hints/{cid}` — sidebar payload for the staff
  chat window: last SR date/status, active health request, last bill /
  due amount, LSGD + ward, and the priority-tier badge.
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from core import (db, now_iso, get_current_user, require_roles,
                    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR,
                    ROLE_OFFICE, ROLE_OFFICE_NEW)


router = APIRouter(tags=["chat-helpers"])

STAFF_READ_ROLES = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
                     ROLE_COORDINATOR, ROLE_OFFICE, ROLE_OFFICE_NEW)


# ── AI chat toggle ─────────────────────────────────────────────────
class AiChatSettingIn(BaseModel):
    enabled: bool


@router.get("/crm/settings/ai-chat")
async def get_ai_chat(user: dict = Depends(get_current_user)):
    """Every staff role can read; only superadmin flips."""
    doc = await db.chat_bot_settings.find_one(
        {"tenant_id": user["tenant_id"]},
        {"_id": 0, "ai_chat_enabled": 1},
    ) or {}
    return {"enabled": bool(doc.get("ai_chat_enabled", True))}


@router.put("/crm/settings/ai-chat")
async def set_ai_chat(body: AiChatSettingIn,
                        user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    """Persist the global toggle on `chat_bot_settings` so the auto-AI
    reply machinery (which already reads this collection via
    `_get_settings`) picks it up without a second lookup. When enabled,
    the AI auto-replies to every registered customer's message AND
    silently updates the customer's `chat_insights` profile stub."""
    await db.chat_bot_settings.update_one(
        {"tenant_id": user["tenant_id"]},
        {"$set": {"ai_chat_enabled": body.enabled, "updated_at": now_iso(),
                    "updated_by": user["id"]}},
        upsert=True,
    )
    return {"enabled": body.enabled}


# ── Customer chat hints ────────────────────────────────────────────
@router.get("/crm/chat/customer-hints/{cid}")
async def customer_hints(cid: str,
                            user: dict = Depends(require_roles(*STAFF_READ_ROLES))):
    tid = user["tenant_id"]
    cust = await db.customers.find_one(
        {"id": cid, "tenant_id": tid},
        {"_id": 0, "name": 1, "phone": 1, "priority_tier": 1,
          "lsgd_id": 1, "ward_id": 1, "customer_code": 1,
          "chat_insights": 1},
    )
    if not cust:
        raise HTTPException(404, "Customer not found")

    lsgd = await db.lsgds.find_one({"id": cust.get("lsgd_id")}, {"_id": 0, "name": 1}) if cust.get("lsgd_id") else None
    ward = await db.wards.find_one({"id": cust.get("ward_id")}, {"_id": 0, "name": 1, "number": 1}) if cust.get("ward_id") else None

    last_sr = await db.service_requests.find_one(
        {"tenant_id": tid, "customer_id": cid},
        {"_id": 0, "id": 1, "no": 1, "status": 1, "created_at": 1, "type": 1},
        sort=[("created_at", -1)],
    )
    active_health = await db.health_bookings.find_one(
        {"tenant_id": tid, "customer_id": cid,
         "status": {"$in": ["confirmed", "pending", "in_progress",
                             "dispatched", "arriving"]}},
        {"_id": 0, "id": 1, "no": 1, "type": 1, "status": 1,
          "scheduled_at": 1, "partner_name": 1},
        sort=[("scheduled_at", -1)],
    )
    last_invoice = await db.invoices.find_one(
        {"tenant_id": tid, "customer_id": cid},
        {"_id": 0, "invoice_no": 1, "total": 1, "payment_status": 1,
          "created_at": 1, "due_date": 1},
        sort=[("created_at", -1)],
    )
    # Sum of ALL unpaid invoice totals — most useful "due amount".
    due_cursor = db.invoices.aggregate([
        {"$match": {"tenant_id": tid, "customer_id": cid,
                     "payment_status": "unpaid"}},
        {"$group": {"_id": None, "amount": {"$sum": "$total"},
                     "count": {"$sum": 1}}},
    ])
    due_amount = 0.0; due_count = 0
    async for r in due_cursor:
        due_amount = round(float(r.get("amount") or 0), 2)
        due_count  = int(r.get("count") or 0)

    return {
        "customer": {
            "id": cid,
            "name": cust.get("name"),
            "phone": cust.get("phone"),
            "code": cust.get("customer_code"),
            "priority_tier": cust.get("priority_tier") or "regular",
        },
        "location": {
            "lsgd": (lsgd or {}).get("name"),
            "ward": (ward or {}).get("name")
                     or ((ward or {}).get("number") and f"Ward {ward['number']}"),
        },
        "last_service_request": last_sr and {
            "id": last_sr["id"], "no": last_sr.get("no"),
            "type": last_sr.get("type"), "status": last_sr.get("status"),
            "created_at": last_sr.get("created_at"),
        },
        "active_health_request": active_health and {
            "id": active_health["id"], "no": active_health.get("no"),
            "type": active_health.get("type"),
            "status": active_health.get("status"),
            "scheduled_at": active_health.get("scheduled_at"),
            "partner_name": active_health.get("partner_name"),
        },
        "last_invoice": last_invoice and {
            "invoice_no": last_invoice.get("invoice_no"),
            "total": last_invoice.get("total"),
            "payment_status": last_invoice.get("payment_status"),
            "created_at": last_invoice.get("created_at"),
            "due_date": last_invoice.get("due_date"),
        },
        "due": {"amount": due_amount, "count": due_count},
        "chat_insights": cust.get("chat_insights") or None,
    }
