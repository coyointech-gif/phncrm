"""Phone push: per-category delivery settings, customer promo opt-out, and targeted broadcasts (offers / ads / custom)."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, get_current_customer, get_current_user
from customer_alerts import build_message, deliver_push

log = logging.getLogger("rescigo.broadcast")
router = APIRouter(tags=["push-broadcast"])
IST = timezone(timedelta(hours=5, minutes=30))

GROUPS = {
    "bookings": "Booking & schedule updates (incl. pickup duty-start alerts)",
    "payments": "Payments & invoices",
    "health": "Health care updates",
    "club": "Happiness Club updates",
    "promo": "Offers, ads & custom broadcasts",
}
DEFAULT_CFG = {"groups": {"bookings": True, "payments": True, "health": True, "club": False, "promo": True},
               "promo_quiet_from": 21, "promo_quiet_to": 8}
_HEALTH_PREFIX = ("tele_", "consult_", "erx_", "rx_", "refill_", "lab_", "followup_")


def event_group(alert: dict) -> str:
    ev = alert.get("event") or ""
    if ev == "broadcast":
        return "promo"
    if ev == "membership_update":
        return "club"
    if ev.startswith(_HEALTH_PREFIX):
        return "health"
    if alert.get("category") in ("payment", "invoice", "wallet"):
        return "payments"
    return "bookings"


async def get_cfg(tid: str) -> dict:
    s = await db.push_broadcast_settings.find_one({"tenant_id": tid}, {"_id": 0}) or {}
    return {**DEFAULT_CFG, **s, "groups": {**DEFAULT_CFG["groups"], **(s.get("groups") or {})}}


def _quiet(cfg: dict) -> bool:
    h, a, b = datetime.now(IST).hour, int(cfg["promo_quiet_from"]), int(cfg["promo_quiet_to"])
    return (a <= h or h < b) if a > b else (a <= h < b)


async def phone_push_allowed(alert: dict) -> bool:
    """Gate used by deliver_push: office category switches + customer promo opt-out."""
    cfg = await get_cfg(alert.get("tenant_id"))
    g = event_group(alert)
    if not cfg["groups"].get(g, True):
        return False
    if g == "promo":
        c = await db.customers.find_one({"id": alert["customer_id"]}, {"_id": 0, "promo_push_opt_out": 1}) or {}
        return not c.get("promo_push_opt_out")
    return True


def _admin(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") not in ("superadmin", "admin"):
        raise HTTPException(403, "Only admins can manage push broadcasts")
    return user


# ─── Settings ───
class CfgBody(BaseModel):
    groups: dict[str, bool]
    promo_quiet_from: int = Field(21, ge=0, le=23)
    promo_quiet_to: int = Field(8, ge=0, le=23)


@router.get("/crm/push-broadcasts/settings")
async def read_cfg(user: dict = Depends(_admin)):
    tid = user["tenant_id"]
    app_devices = await db.fcm_tokens.count_documents({"tenant_id": tid, "platform": "android"})
    app_customers = len(await db.fcm_tokens.distinct("customer_id", {"tenant_id": tid}))
    return {**await get_cfg(tid), "labels": GROUPS, "app_devices": app_devices, "push_customers": app_customers}


@router.put("/crm/push-broadcasts/settings")
async def save_cfg(body: CfgBody, user: dict = Depends(_admin)):
    groups = {k: bool(v) for k, v in body.groups.items() if k in GROUPS}
    await db.push_broadcast_settings.update_one({"tenant_id": user["tenant_id"]}, {"$set": {
        "groups": groups, "promo_quiet_from": body.promo_quiet_from, "promo_quiet_to": body.promo_quiet_to,
        "updated_by": user.get("id"), "updated_at": now_iso()}}, upsert=True)
    return {"ok": True}


# ─── Customer opt-out ───
@router.get("/me/alerts/prefs")
async def my_prefs(cust: dict = Depends(get_current_customer)):
    return {"promo_push": not cust.get("promo_push_opt_out")}


class PrefBody(BaseModel):
    promo_push: bool


@router.put("/me/alerts/prefs")
async def save_prefs(body: PrefBody, cust: dict = Depends(get_current_customer)):
    await db.customers.update_one({"id": cust["id"]}, {"$set": {"promo_push_opt_out": not body.promo_push, "updated_at": now_iso()}})
    return {"ok": True}


# ─── Broadcasts ───
class Targeting(BaseModel):
    mode: Literal["all", "rules"] = "all"
    audience: Literal["phone", "everyone"] = "phone"
    state_ids: list[str] = []
    district_ids: list[str] = []
    lsgd_ids: list[str] = []
    zone_ids: list[str] = []
    ward_ids: list[str] = []
    package_ids: list[str] = []
    waste_type_ids: list[str] = []
    waste_match: Literal["any", "all"] = "any"
    customer_types: list[str] = []
    customer_kind: Literal["all", "new", "existing"] = "all"
    new_within_days: int = 30
    members_only: bool = False
    include_customer_ids: list[str] = []
    exclude_customer_ids: list[str] = []
    only_selected: bool = False


class BroadcastBody(BaseModel):
    title: str = Field(min_length=2, max_length=65)
    body: str = Field(min_length=2, max_length=240)
    kind: Literal["offer", "promo", "ad", "info"] = "offer"
    image_url: Optional[str] = None
    link: str = "/me"
    targeting: Targeting = Targeting()
    scheduled_at: Optional[str] = None


async def _audience(tid: str, t: dict) -> list[str]:
    from membership_core import eligibility_query, eligible
    rules = t if t.get("mode") == "rules" else {"exclude_customer_ids": t.get("exclude_customer_ids") or []}
    plan = {"tenant_id": tid, "targeting": rules}
    q = await eligibility_query(plan)
    q["status"] = {"$in": ["approved", "active", "health_only"]}
    if t.get("mode") == "rules" and t.get("members_only"):
        from membership_core import LIVE
        q["id"] = {**(q.get("id") or {}), "$in": await db.customer_memberships.distinct(
            "customer_id", {"tenant_id": tid, "status": {"$in": [x for x in LIVE if x != "pending_payment"]}})}
    if t.get("audience", "phone") == "phone":
        has = set(await db.fcm_tokens.distinct("customer_id", {"tenant_id": tid}))
        has |= set(await db.webpush_subscriptions.distinct("customer_id", {"tenant_id": tid}))
        cur = q.get("id") or {}
        q["id"] = {**cur, "$in": list(has & set(cur["$in"])) if "$in" in cur else list(has)}
    if t.get("mode") == "rules" and t.get("include_customer_ids") and not t.get("only_selected"):
        q = {"$or": [q, {"tenant_id": tid, "id": {"$in": t["include_customer_ids"]}, "deleted_at": None}]}
    out = []
    async for c in db.customers.find(q, {"_id": 0}):
        if (await eligible(plan, c))[0]:
            out.append(c["id"])
    return out


def _clean_link(link: str) -> str:
    link = (link or "/me").strip()
    if link.startswith("https://") or link.startswith("/"):
        return link
    raise HTTPException(422, "Link must start with / (app page) or https://")


@router.post("/crm/push-broadcasts/preview")
async def preview(body: Targeting, user: dict = Depends(_admin)):
    ids = await _audience(user["tenant_id"], body.model_dump())
    return {"count": len(ids)}


@router.get("/crm/push-broadcasts")
async def list_broadcasts(user: dict = Depends(_admin)):
    rows = await db.push_broadcasts.find({"tenant_id": user["tenant_id"], "deleted_at": None}, {"_id": 0}).sort("created_at", -1).limit(100).to_list(100)
    return {"items": rows}


@router.post("/crm/push-broadcasts")
async def create_broadcast(body: BroadcastBody, user: dict = Depends(_admin)):
    when = None
    if body.scheduled_at:
        try:
            when = datetime.fromisoformat(body.scheduled_at.replace("Z", "+00:00"))
        except ValueError as e:
            raise HTTPException(422, "Invalid schedule time") from e
        if when.tzinfo is None:
            when = when.replace(tzinfo=IST)
        if when < datetime.now(timezone.utc) - timedelta(minutes=1):
            raise HTTPException(422, "Schedule time is in the past")
    if body.image_url and not body.image_url.startswith("https://"):
        raise HTTPException(422, "Image link must start with https://")
    doc = {"id": new_id(), "tenant_id": user["tenant_id"], **body.model_dump(exclude={"scheduled_at"}),
           "link": _clean_link(body.link), "status": "scheduled" if when else "sending",
           "scheduled_at": when.astimezone(timezone.utc).isoformat() if when else None,
           "stats": {"targeted": 0, "delivered": 0, "no_device": 0, "failed": 0, "skipped": 0},
           "created_by": user.get("id"), "created_by_name": user.get("name") or user.get("email"),
           "created_at": now_iso(), "started_at": None, "deleted_at": None}
    await db.push_broadcasts.insert_one(doc)
    doc.pop("_id", None)
    if not when:
        asyncio.create_task(_run(doc["id"]))
    return doc


@router.delete("/crm/push-broadcasts/{bid}")
async def archive_broadcast(bid: str, user: dict = Depends(_admin)):
    r = await db.push_broadcasts.update_one({"id": bid, "tenant_id": user["tenant_id"], "status": {"$ne": "sending"}, "deleted_at": None},
                                            {"$set": {"deleted_at": now_iso(), "deleted_by": user.get("id")}})
    if not r.modified_count:
        raise HTTPException(400, "This broadcast can't be removed right now")
    return {"ok": True}


@router.post("/crm/push-broadcasts/{bid}/cancel")
async def cancel_broadcast(bid: str, user: dict = Depends(_admin)):
    r = await db.push_broadcasts.update_one({"id": bid, "tenant_id": user["tenant_id"], "status": "scheduled"},
                                            {"$set": {"status": "cancelled", "cancelled_by": user.get("id"), "cancelled_at": now_iso()}})
    if not r.modified_count:
        raise HTTPException(400, "Only scheduled broadcasts can be cancelled")
    return {"ok": True}


async def _run(bid: str) -> None:
    b = await db.push_broadcasts.find_one_and_update({"id": bid, "status": {"$in": ["sending", "scheduled"]}},
                                                     {"$set": {"status": "sending", "started_at": now_iso()}})
    if not b:
        return
    tid = b["tenant_id"]
    cfg = await get_cfg(tid)
    if _quiet(cfg):
        end = datetime.now(IST).replace(hour=int(cfg["promo_quiet_to"]), minute=0, second=0, microsecond=0)
        if end <= datetime.now(IST):
            end += timedelta(days=1)
        await db.push_broadcasts.update_one({"id": bid}, {"$set": {"status": "scheduled", "scheduled_at": end.astimezone(timezone.utc).isoformat(),
                                                                   "note": "Moved out of quiet hours"}})
        return
    stats = {"targeted": 0, "delivered": 0, "no_device": 0, "failed": 0, "skipped": 0}
    try:
        ids = await _audience(tid, b["targeting"])
        stats["targeted"] = len(ids)
        msg = build_message("broadcast", {"custom_title": b["title"], "custom_body": b["body"], "important": False})
        for i in range(0, len(ids), 25):
            docs = []
            for cid in ids[i:i + 25]:
                d = {"id": new_id(), "tenant_id": tid, "customer_id": cid, "event": "broadcast", "ref_type": "broadcast",
                     "ref_id": bid, "link": b["link"], "dedupe_key": f"bc:{bid}:{cid}", "created_at": now_iso(),
                     "read_at": None, "popup_shown_at": None, "push": {"status": "pending", "attempts": 0},
                     "image_url": b.get("image_url"), "broadcast_kind": b["kind"], "no_whatsapp": True, **msg}
                docs.append(d)
            await db.customer_alerts.insert_many([{**d} for d in docs])
            await asyncio.gather(*(deliver_push(d) for d in docs))
            for d in docs:
                a = await db.customer_alerts.find_one({"id": d["id"]}, {"_id": 0, "push.status": 1})
                s = ((a or {}).get("push") or {}).get("status")
                key = {"sent": "delivered", "no_device": "no_device", "skipped": "skipped"}.get(s, "failed")
                stats[key] += 1
            await db.push_broadcasts.update_one({"id": bid}, {"$set": {"stats": stats}})
        status = "sent"
    except Exception as e:  # noqa: BLE001
        log.exception("broadcast %s failed", bid)
        status, stats["error"] = "failed", str(e)[:200]
    await db.push_broadcasts.update_one({"id": bid}, {"$set": {"status": status, "stats": stats, "finished_at": now_iso()}})


async def _loop():
    while True:
        try:
            now = now_iso()
            stale = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
            async for b in db.push_broadcasts.find({"$or": [{"status": "scheduled", "scheduled_at": {"$lte": now}},
                                                            {"status": "sending", "started_at": None, "created_at": {"$lte": stale}}]}, {"_id": 0, "id": 1}):
                await _run(b["id"])
        except Exception:  # noqa: BLE001
            log.exception("broadcast loop")
        await asyncio.sleep(60)


def start():
    asyncio.create_task(_loop())
