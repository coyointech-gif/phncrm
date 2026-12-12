"""Customer alerts API: bell list, read state, pop-ups, phone push sign-up, admin settings."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, now_iso, get_current_customer, get_current_user
from customer_alerts import notify_customer, push_settings, push_mode, firebase_ready

router = APIRouter(tags=["customer-alerts"])
PUBLIC = {"_id": 0, "dedupe_key": 0, "tenant_id": 0, "push": 0}


def _mine(cust: dict) -> dict:
    return {"customer_id": cust["id"]}


@router.get("/me/alerts")
async def list_alerts(before: Optional[str] = None, limit: int = 30, cust: dict = Depends(get_current_customer)):
    q = _mine(cust)
    if before:
        q["created_at"] = {"$lt": before}
    limit = min(max(limit, 1), 100)
    rows = await db.customer_alerts.find(q, PUBLIC).sort("created_at", -1).limit(limit).to_list(limit)
    unread = await db.customer_alerts.count_documents({**_mine(cust), "read_at": None})
    return {"items": rows, "unread": unread, "has_more": len(rows) == limit}


@router.get("/me/alerts/unread-count")
async def unread_count(cust: dict = Depends(get_current_customer)):
    return {"unread": await db.customer_alerts.count_documents({**_mine(cust), "read_at": None})}


@router.post("/me/alerts/read-all")
async def read_all(cust: dict = Depends(get_current_customer)):
    r = await db.customer_alerts.update_many({**_mine(cust), "read_at": None}, {"$set": {"read_at": now_iso()}})
    return {"updated": r.modified_count}


@router.post("/me/alerts/{aid}/read")
async def read_one(aid: str, cust: dict = Depends(get_current_customer)):
    r = await db.customer_alerts.update_one({**_mine(cust), "id": aid, "read_at": None}, {"$set": {"read_at": now_iso()}})
    if not r.matched_count and not await db.customer_alerts.find_one({**_mine(cust), "id": aid}, {"_id": 1}):
        raise HTTPException(404, "Alert not found")
    return {"ok": True}


@router.get("/me/alerts/popups")
async def popups(cust: dict = Depends(get_current_customer)):
    since = (datetime.now(timezone.utc) - timedelta(hours=48)).isoformat()
    rows = await db.customer_alerts.find(
        {**_mine(cust), "important": True, "popup_shown_at": None, "read_at": None, "created_at": {"$gte": since}},
        PUBLIC).sort("created_at", -1).limit(3).to_list(3)
    return {"items": rows}


@router.post("/me/alerts/{aid}/popup-seen")
async def popup_seen(aid: str, cust: dict = Depends(get_current_customer)):
    await db.customer_alerts.update_one({**_mine(cust), "id": aid}, {"$set": {"popup_shown_at": now_iso()}})
    return {"ok": True}


@router.get("/me/alerts/push-config")
async def push_config(cust: dict = Depends(get_current_customer)):
    s = await push_settings()
    return {"mode": await push_mode(), "vapid_public_key": s["vapid_public"]}


class SubBody(BaseModel):
    subscription: dict
    device_name: Optional[str] = Field(None, max_length=120)


@router.post("/me/alerts/webpush/subscribe")
async def subscribe(body: SubBody, cust: dict = Depends(get_current_customer)):
    ep = body.subscription.get("endpoint")
    if not ep or not (body.subscription.get("keys") or {}).get("p256dh"):
        raise HTTPException(422, "Invalid push subscription")
    await db.webpush_subscriptions.update_one({"endpoint": ep}, {"$set": {
        "endpoint": ep, "subscription": body.subscription, "customer_id": cust["id"], "tenant_id": cust["tenant_id"],
        "device_name": body.device_name, "updated_at": now_iso()}}, upsert=True)
    return {"ok": True}


class UnsubBody(BaseModel):
    endpoint: str


@router.post("/me/alerts/webpush/unsubscribe")
async def unsubscribe(body: UnsubBody, cust: dict = Depends(get_current_customer)):
    await db.webpush_subscriptions.delete_one({"endpoint": body.endpoint, "customer_id": cust["id"]})
    return {"ok": True}


@router.get("/me/alerts/push-status")
async def push_status(cust: dict = Depends(get_current_customer)):
    web = await db.webpush_subscriptions.count_documents({"customer_id": cust["id"]})
    fcm = await db.fcm_tokens.count_documents({"customer_id": cust["id"]})
    return {"devices": web + fcm}


@router.post("/me/alerts/test")
async def test_alert(cust: dict = Depends(get_current_customer)):
    doc = await notify_customer(tenant_id=cust["tenant_id"], customer_id=cust["id"], event="request_received",
                                dedupe_key=f"test:{cust['id']}:{now_iso()}", link="/me/notifications",
                                ref_type="test", ref_no="TEST", status_text="test")
    return {"ok": bool(doc)}


# ─── Admin ───
def _admin(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") not in ("superadmin", "admin"):
        raise HTTPException(403, "Only admins can change customer alert settings")
    return user


@router.get("/crm/customer-alerts/settings")
async def get_settings(user: dict = Depends(_admin)):
    s = await push_settings()
    since = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    tid = user["tenant_id"]
    agg = await db.customer_alerts.aggregate([{"$match": {"tenant_id": tid, "created_at": {"$gte": since}}},
                                              {"$group": {"_id": "$push.status", "n": {"$sum": 1}}}]).to_list(10)
    by = {r["_id"] or "pending": r["n"] for r in agg}
    wa = await db.customer_alerts.aggregate([{"$match": {"tenant_id": tid, "created_at": {"$gte": since}, "whatsapp": {"$exists": True}}},
                                             {"$group": {"_id": "$whatsapp.status", "n": {"$sum": 1}}}]).to_list(5)
    wcfg = await db.whatsapp_gateway.find_one({"tenant_id": user["tenant_id"]}, {"_id": 0, "enabled": 1}) or {}
    return {"provider": s.get("provider") or "auto", "active_mode": await push_mode(), "firebase_ready": firebase_ready(),
            "devices": {"browser": await db.webpush_subscriptions.count_documents({"tenant_id": tid}),
                        "firebase": await db.fcm_tokens.count_documents({"tenant_id": tid})},
            "last_24h": {"total": sum(by.values()), **by},
            "whatsapp": {"enabled": bool(wcfg.get("enabled")), **{f"wa_{r['_id']}": r["n"] for r in wa}}}


class SettingsBody(BaseModel):
    provider: Literal["auto", "browser", "firebase"]


@router.put("/crm/customer-alerts/settings")
async def put_settings(body: SettingsBody, user: dict = Depends(_admin)):
    if body.provider == "firebase" and not firebase_ready():
        raise HTTPException(400, "Firebase keys are not set up yet — use Auto or Browser for now")
    await push_settings()
    await db.push_settings.update_one({"_id": "customer_alerts"}, {"$set": {"provider": body.provider, "updated_by": user.get("id"), "updated_at": now_iso()}})
    return {"ok": True}


@router.get("/crm/customer-alerts/recent")
async def recent(customer_id: Optional[str] = None, user: dict = Depends(_admin)):
    q = {"customer_id": customer_id} if customer_id else {}
    return {"items": await db.customer_alerts.find(q, {"_id": 0, "dedupe_key": 0}).sort("created_at", -1).limit(50).to_list(50)}
