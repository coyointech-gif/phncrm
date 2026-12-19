"""Notification Management Centre (admin), collection sounds, customer delay requests and field staff star ratings."""
import asyncio
from datetime import datetime, timezone
from typing import Dict, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

import wc_notify
from core import (
    db, audit, new_id, now_iso, get_current_customer, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
)

router = APIRouter(tags=["wc-notify"])
SUPER = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN)
OFFICE = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, "office_staff", "office", "service_coordinator", "hr")
MAX_MP3 = 1_000_000


class EventCfg(BaseModel):
    enabled: Optional[bool] = None
    title: Optional[str] = Field(None, max_length=120)
    body: Optional[str] = Field(None, max_length=900)
    sound: Optional[str] = None


class ConfigIn(BaseModel):
    enabled: bool = True
    nearby_km: float = Field(2.0, ge=0.2, le=20)
    very_close_m: int = Field(500, ge=50, le=5000)
    reach_radius_m: int = Field(300, ge=25, le=3000)
    not_started_hour: float = Field(9, ge=5, le=13)
    delay_hour: float = Field(14, ge=9, le=20)
    still_pending_hour: float = Field(17, ge=10, le=22)
    sound_enabled: bool = True
    volume: float = Field(0.8, ge=0.05, le=1)
    max_sound_sec: int = Field(8, ge=1, le=30)
    default_rm_user_id: Optional[str] = None
    delay_rating_enabled: bool = True
    delay_rating_hour: float = Field(14, ge=6, le=22)
    events: Dict[str, EventCfg] = {}


@router.get("/admin/wc-notify/config")
async def get_cfg(user: dict = Depends(OFFICE)):
    cfg = await wc_notify.get_config(user["tenant_id"])
    return {**cfg, "sound_slots": wc_notify.SOUND_SLOTS,
            "defaults": {k: {"title": v[1], "body": v[2], "sound": v[3]} for k, v in wc_notify.DEFAULTS.items()}}


@router.put("/admin/wc-notify/config")
async def put_cfg(body: ConfigIn, user: dict = Depends(SUPER)):
    bad = [k for k in body.events if k not in wc_notify.DEFAULTS]
    if bad:
        raise HTTPException(400, f"Unknown notification: {bad[0]}")
    for e in body.events.values():
        if e.sound and e.sound not in wc_notify.SOUND_SLOTS:
            raise HTTPException(400, "Unknown sound slot")
    d = body.model_dump()
    d["events"] = {k: {x: y for x, y in v.items() if y is not None} for k, v in d["events"].items()}
    await db.wc_notify_config.update_one({"tenant_id": user["tenant_id"]},
                                         {"$set": {**d, "tenant_id": user["tenant_id"], "updated_at": now_iso(), "updated_by": user["id"]}}, upsert=True)
    wc_notify.bust(user["tenant_id"])
    await audit(user["tenant_id"], user["id"], "wc_notify.config.update", None)
    return {"ok": True}


@router.post("/admin/wc-notify/sounds/{slot}")
async def upload_sound(slot: str, file: UploadFile = File(...), duration: float = Query(0, ge=0), user: dict = Depends(SUPER)):
    from storage import APP_NAME, put_object
    if slot not in wc_notify.SOUND_SLOTS:
        raise HTTPException(400, "Unknown sound slot")
    data = await file.read()
    if not data or len(data) < 64 or len(data) > MAX_MP3:
        raise HTTPException(400, "MP3 must be under 1 MB")
    if not (data[:3] == b"ID3" or (data[0] == 0xFF and (data[1] & 0xE0) == 0xE0)):
        raise HTTPException(400, "Please upload an MP3 file")
    cfg = await wc_notify.get_config(user["tenant_id"])
    if duration and duration > cfg["max_sound_sec"]:
        raise HTTPException(400, f"Sound must be {cfg['max_sound_sec']} seconds or shorter")
    tid = user["tenant_id"]
    prev = cfg["sounds"].get(slot) or {}
    sid = new_id()
    path = f"{APP_NAME}/wc-sounds/{tid}/{sid}.mp3"
    await asyncio.to_thread(put_object, path, data, "audio/mpeg")
    entry = {"id": sid, "url": f"/api/public/wc-sound/{sid}", "name": (file.filename or "sound.mp3")[:80], "size": len(data),
             "duration": duration or None, "version": int(prev.get("version") or 0) + 1, "active": True, "uploaded_at": now_iso()}
    await db.wc_sound_files.insert_one({**entry, "tenant_id": tid, "slot": slot, "path": path, "uploaded_by": user["id"], "is_deleted": False})
    await db.wc_notify_config.update_one({"tenant_id": tid}, {"$set": {f"sounds.{slot}": entry, "tenant_id": tid}}, upsert=True)
    wc_notify.bust(tid)
    await audit(tid, user["id"], f"wc_notify.sound.upload.{slot}", sid)
    return entry


class SoundPatch(BaseModel):
    active: bool


@router.patch("/admin/wc-notify/sounds/{slot}")
async def toggle_sound(slot: str, body: SoundPatch, user: dict = Depends(SUPER)):
    res = await db.wc_notify_config.update_one({"tenant_id": user["tenant_id"], f"sounds.{slot}": {"$exists": True}},
                                               {"$set": {f"sounds.{slot}.active": body.active}})
    if not res.matched_count:
        raise HTTPException(404, "No custom sound for this slot")
    wc_notify.bust(user["tenant_id"])
    return {"ok": True}


@router.delete("/admin/wc-notify/sounds/{slot}")
async def restore_default(slot: str, user: dict = Depends(SUPER)):
    """Restore the built-in sound; old files stay archived as earlier versions."""
    await db.wc_notify_config.update_one({"tenant_id": user["tenant_id"]}, {"$unset": {f"sounds.{slot}": ""}})
    wc_notify.bust(user["tenant_id"])
    await audit(user["tenant_id"], user["id"], f"wc_notify.sound.restore.{slot}", None)
    return {"ok": True}


@router.get("/public/wc-sound/{sid}")
async def play_sound(sid: str):
    from storage import get_object
    f = await db.wc_sound_files.find_one({"id": sid, "is_deleted": False}, {"_id": 0, "path": 1})
    if not f:
        raise HTTPException(404, "Not found")
    data, _ = await asyncio.to_thread(get_object, f["path"])
    return Response(data, media_type="audio/mpeg", headers={"Cache-Control": "public, max-age=86400"})


@router.post("/admin/wc-notify/test")
async def test_alert(sr_id: str, key: str, user: dict = Depends(SUPER)):
    """Send one alert for a real SR to its customer — for checking wording and sound."""
    if key not in wc_notify.DEFAULTS:
        raise HTTPException(400, "Unknown notification")
    sr = await db.service_requests.find_one({"id": sr_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not sr:
        raise HTTPException(404, "SR not found")
    sample = {"reason": "Customer unavailable", "info_line": " Additional information: sample note.", "bags": 2, "weight": "4.4 kg",
              "amount_line": "The amount is pending verification — your final invoice will follow.", "ticket": "TKT-SAMPLE",
              "choice": "alternative staff requested", "eta_line": " Estimated arrival: about 8 min.", "dist_line": " Distance: 3.2 km."}
    doc = await wc_notify.fire(user["tenant_id"], sr, key, dedupe=f"test:{new_id()}", **sample)
    return {"sent": bool(doc), "title": (doc or {}).get("title"), "body": (doc or {}).get("body")}


# ─── customer side ───
def _delay_rating_open(sr: dict, cfg: dict) -> bool:
    """Delayed collection can be rated only when the admin allows it and the set time has passed on the scheduled day."""
    from wc_notify import IST
    if not cfg.get("delay_rating_enabled") or not sr.get("delayed") or sr.get("status") in ("COMPLETED", "CANCELLED", "DELETED"):
        return False
    now = datetime.now(IST)
    day = (sr.get("scheduled_date") or "")[:10]
    today = now.strftime("%Y-%m-%d")
    return bool(day) and (day < today or (day == today and now.hour + now.minute / 60 >= float(cfg["delay_rating_hour"])))


async def _my_sr(cust: dict, sr_id: str) -> dict:
    sr = await db.service_requests.find_one({"id": sr_id, "tenant_id": cust["tenant_id"], "customer_id": cust["id"]}, {"_id": 0})
    if not sr:
        raise HTTPException(404, "Request not found")
    return sr


class DelayIn(BaseModel):
    choice: Literal["reassign", "reschedule"]
    comment: Optional[str] = Field(None, max_length=600)


@router.post("/me/collection/{sr_id}/delay-request")
async def delay_request(sr_id: str, body: DelayIn, cust: dict = Depends(get_current_customer)):
    tid = cust["tenant_id"]
    sr = await _my_sr(cust, sr_id)
    if sr.get("status") in ("COMPLETED", "CANCELLED", "DELETED"):
        raise HTTPException(400, "This collection is already closed")
    if not sr.get("delayed"):
        raise HTTPException(400, "This option opens only when your collection is delayed")
    open_t = await db.tickets.find_one({"tenant_id": tid, "wc_sr_id": sr_id, "status": {"$nin": ["closed", "resolved"]}}, {"_id": 0})
    if open_t:
        return {"ticket": {k: open_t.get(k) for k in ("id", "ticket_no", "status", "wc_choice", "created_at")}, "already": True}
    cfg = await wc_notify.get_config(tid)
    full = await db.customers.find_one({"id": cust["id"]}, {"_id": 0, "relationship_manager_id": 1})
    rm = (full or {}).get("relationship_manager_id") or cfg.get("default_rm_user_id")
    seq = (await db.ticket_sequence.find_one_and_update({"tenant_id": tid}, {"$inc": {"seq": 1}}, upsert=True, return_document=True)).get("seq", 1)
    label = "Alternative staff requested" if body.choice == "reassign" else "Rescheduling requested"
    doc = {"id": new_id(), "tenant_id": tid, "ticket_no": f"TKT-{datetime.now(timezone.utc):%Y}-{seq:06d}", "customer_id": cust["id"],
           "customer_name": cust.get("name"), "phone": cust.get("phone"), "priority": "high", "status": "open", "source": "customer_app",
           "category": "collection_delay", "issue": f"{label} for {sr.get('request_no')} (scheduled {sr.get('scheduled_date')}, staff "
           f"{sr.get('assigned_staff_name') or '—'}).{' Customer note: ' + body.comment if body.comment else ''}",
           "wc_sr_id": sr_id, "wc_choice": body.choice, "assigned_to": rm, "assigned_at": now_iso() if rm else None,
           "created_at": now_iso(), "updated_at": now_iso()}
    await db.tickets.insert_one(dict(doc))
    await db.service_requests.update_one({"id": sr_id}, {"$set": {"delayed": True, "delay_request": {
        "choice": body.choice, "ticket_id": doc["id"], "ticket_no": doc["ticket_no"], "at": now_iso()}}})
    await wc_notify.notify_office(tid, f"Priority ticket · {doc['ticket_no']}", doc["issue"], "/crm/tickets", extra_ids=[rm])
    if cfg["events"]["rm_escalation"]["enabled"]:
        await wc_notify.fire(tid, sr, "rm_escalation", dedupe=doc["id"], choice=label.lower(), ticket=doc["ticket_no"])
    await audit(tid, cust["id"], f"customer.collection.delay_request.{body.choice}", sr_id, meta={"ticket": doc["ticket_no"]})
    return {"ticket": {k: doc[k] for k in ("id", "ticket_no", "status", "wc_choice", "created_at")}}


@router.get("/me/collection/{sr_id}/care")
async def collection_care(sr_id: str, cust: dict = Depends(get_current_customer)):
    """What the customer can do on this collection: delay options, ticket status, rating."""
    sr = await _my_sr(cust, sr_id)
    t = await db.tickets.find_one({"tenant_id": cust["tenant_id"], "wc_sr_id": sr_id}, {"_id": 0, "id": 1, "ticket_no": 1, "status": 1,
                                                                                         "wc_choice": 1, "created_at": 1, "resolution": 1},
                                  sort=[("created_at", -1)])
    r = await db.staff_ratings.find_one({"tenant_id": cust["tenant_id"], "sr_id": sr_id}, {"_id": 0, "stars": 1, "comment": 1, "created_at": 1})
    task = await db.tasks.find_one({"tenant_id": cust["tenant_id"], "service_request_id": sr_id}, {"_id": 0, "navigation_started_at": 1,
                                   "reached_at": 1, "started_at": 1, "status": 1, "eta_min": 1, "eta_km": 1, "eta_at": 1}, sort=[("created_at", -1)])
    return {"delayed": bool(sr.get("delayed")), "can_request": bool(sr.get("delayed")) and sr.get("status") not in ("COMPLETED", "CANCELLED") and not t,
            "ticket": t, "rating": r, "can_rate": bool(sr.get("assigned_staff_id")) and not r and (
                sr.get("status") == "COMPLETED" or _delay_rating_open(sr, await wc_notify.get_config(cust["tenant_id"]))),
            "delay_rating": sr.get("status") != "COMPLETED",
            "staff_name": sr.get("assigned_staff_name"), "task": task}


class RatingIn(BaseModel):
    stars: int = Field(ge=1, le=5)
    comment: Optional[str] = Field(None, max_length=600)


@router.post("/me/collection/{sr_id}/rating")
async def rate_staff(sr_id: str, body: RatingIn, cust: dict = Depends(get_current_customer)):
    sr = await _my_sr(cust, sr_id)
    if not sr.get("assigned_staff_id"):
        raise HTTPException(400, "No staff on this collection")
    if sr.get("status") != "COMPLETED" and not _delay_rating_open(sr, await wc_notify.get_config(cust["tenant_id"])):
        raise HTTPException(400, "You can rate once the collection is completed")
    if await db.staff_ratings.find_one({"tenant_id": cust["tenant_id"], "sr_id": sr_id}, {"_id": 1}):
        raise HTTPException(409, "You've already rated this collection")
    doc = {"id": new_id(), "tenant_id": cust["tenant_id"], "sr_id": sr_id, "request_no": sr.get("request_no"),
           "staff_id": sr["assigned_staff_id"], "staff_name": sr.get("assigned_staff_name"), "customer_id": cust["id"],
           "customer_name": cust.get("name"), "stars": body.stars, "comment": (body.comment or "").strip() or None,
           "context": "completed" if sr.get("status") == "COMPLETED" else "delayed", "created_at": now_iso()}
    try:
        await db.staff_ratings.insert_one(dict(doc))
    except DuplicateKeyError:
        raise HTTPException(409, "You've already rated this collection") from None
    if body.stars <= 2:
        await wc_notify.notify_office(cust["tenant_id"], f"Low rating · {sr.get('assigned_staff_name')}",
                                      f"{cust.get('name')} gave {body.stars}★ for {sr.get('request_no')}. {doc['comment'] or ''}",
                                      "/workforce/staff-ratings")
    return {"ok": True}


# ─── workforce: field staff star ratings & reviews ───
class RatingSettingsIn(BaseModel):
    delay_rating_enabled: bool
    delay_rating_hour: float = Field(14, ge=6, le=22)


@router.get("/workforce/staff-ratings/settings")
async def rating_settings(user: dict = Depends(OFFICE)):
    cfg = await wc_notify.get_config(user["tenant_id"])
    return {"delay_rating_enabled": cfg["delay_rating_enabled"], "delay_rating_hour": cfg["delay_rating_hour"]}


@router.put("/workforce/staff-ratings/settings")
async def save_rating_settings(body: RatingSettingsIn, user: dict = Depends(SUPER)):
    await db.wc_notify_config.update_one({"tenant_id": user["tenant_id"]}, {"$set": {**body.model_dump(), "tenant_id": user["tenant_id"],
                                                                                  "updated_at": now_iso(), "updated_by": user["id"]}}, upsert=True)
    wc_notify.bust(user["tenant_id"])
    await audit(user["tenant_id"], user["id"], "wc_notify.delay_rating.update", None, meta=body.model_dump())
    return {"ok": True}
@router.get("/workforce/staff-ratings")
async def ratings(staff_id: Optional[str] = None, user: dict = Depends(OFFICE)):
    tid = user["tenant_id"]
    summary = await db.staff_ratings.aggregate([
        {"$match": {"tenant_id": tid}},
        {"$group": {"_id": "$staff_id", "name": {"$last": "$staff_name"}, "avg": {"$avg": "$stars"}, "n": {"$sum": 1},
                    "five": {"$sum": {"$cond": [{"$eq": ["$stars", 5]}, 1, 0]}}, "low": {"$sum": {"$cond": [{"$lte": ["$stars", 2]}, 1, 0]}},
                    "last": {"$max": "$created_at"}}},
        {"$sort": {"avg": -1, "n": -1}}]).to_list(1000)
    q = {"tenant_id": tid, **({"staff_id": staff_id} if staff_id else {})}
    reviews = await db.staff_ratings.find(q, {"_id": 0, "tenant_id": 0}).sort("created_at", -1).to_list(300)
    return {"staff": [{"staff_id": s["_id"], "name": s["name"], "avg": round(s["avg"], 2), "count": s["n"], "five": s["five"],
                       "low": s["low"], "last": s["last"]} for s in summary], "reviews": reviews}
