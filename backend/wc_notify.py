"""Waste-collection customer notification engine: one place for every lifecycle alert (config, sounds, triggers)."""
import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from core import db, new_id, now_iso

log = logging.getLogger("rescigo.wc_notify")
IST = timezone(timedelta(hours=5, minutes=30))

# key -> (label, title, body, sound slot, important)
DEFAULTS = {
    "assigned": ("Staff assigned", "Your collection has been scheduled!",
                 "Dear {name}, your Rescigo Health waste collection {sr} has been scheduled for {date}. Assigned collection staff: {staff}. "
                 "They will start duty on the scheduled date — we'll notify you when they start and share the estimated collection time.", "soft_bell", False),
    "reassigned": ("Staff changed", "Your collection staff has changed",
                   "Dear {name}, a new collection staff, {staff}, has been assigned to {sr} for {date}. We'll notify you when they start duty.", "soft_bell", True),
    "not_started": ("Staff not started", "Collection update",
                    "Dear {name}, your waste collection is scheduled for today. Your assigned collection staff has not started duty yet — they may start shortly. "
                    "We'll notify you as soon as they start and your collection time becomes available.", "gentle", False),
    "duty_started": ("Staff duty started", "Your collection staff has started duty!",
                     "Dear {name}, your assigned collection staff, {staff}, has started duty today. We'll notify you when they accept your collection task "
                     "and the estimated arrival time is available. Please keep your waste ready.", "gentle", False),
    "delay": ("2 PM delay alert", "Collection delay notification",
              "Dear {name}, we regret the delay in your scheduled collection. Our assigned staff has not started your collection work yet. "
              "Would you like us to arrange an alternative staff or reschedule your service?", "alert", True),
    "accepted": ("Staff accepted task", "Your collection staff is on the way!",
                 "Good news, {name}! {staff} has accepted your collection task and is on the way.{eta_line}{dist_line}{staff_line} "
                 "Please keep your waste packed and ready.", "gentle", True),
    "nearby": ("Staff nearby", "Your collection staff is nearby!",
               "Dear {name}, your Rescigo Health collection staff is approaching your location.{eta_line} Please keep your waste ready and accessible.", "gentle", True),
    "reached": ("Staff reached location", "Our collection staff has reached your location!",
                "Dear {name}, {staff} has arrived at your registered collection location. Please hand over your properly packed waste.", "double_bell", True),
    "started": ("Collection started", "Your waste collection has started!",
                "Dear {name}, our collection staff has started the collection at your location. The bags will be scanned and weighed for accurate records.", "gentle", False),
    "skipped": ("Task skipped", "Collection attempt update",
                "Dear {name}, we could not complete your scheduled collection today. Reason: {reason}.{info_line} Our operations team has been informed "
                "and will review your request. We apologise for the inconvenience.", "alert", True),
    "still_pending": ("Started but not completed", "Your collection is still in progress",
                      "Dear {name}, your assigned staff has started today's duty, but your collection has not been completed yet. Our operations team is "
                      "monitoring the schedule and will update you as soon as your task is accepted.", "gentle", False),
    "completed": ("Collection completed", "Your waste collection is completed!",
                  "Dear {name}, your collection {sr} on {date} is complete. Bags collected: {bags}. Total weight: {weight}. Collection staff: {staff}. "
                  "{amount_line}", "success", False),
    "rating": ("Customer rating", "How was your collection experience?",
               "Help us improve — rate your collection staff {staff}.", "gentle", False),
    "rm_escalation": ("Relationship manager escalation", "We've raised your request",
                      "Dear {name}, your request ({choice}) for {sr} is ticket {ticket}. Our relationship manager will contact you shortly.", "alert", False),
}
SOUND_SLOTS = {"soft_bell": "Soft bell", "gentle": "Gentle notification", "double_bell": "Double bell", "success": "Success chime", "alert": "Delay / escalation"}
SKIP_LABELS = {
    "no_customer": "Customer unavailable", "customer_unavailable": "Customer unavailable", "later_service": "Customer requested rescheduling",
    "customer_reschedule": "Customer requested rescheduling", "waste_not_ready": "Waste not ready", "no_pickup": "Waste not ready",
    "wrong_address": "Incorrect address", "gate_closed": "Access restricted", "access_restricted": "Access restricted",
    "customer_refused": "Customer refused collection", "vehicle_breakdown": "Vehicle breakdown", "operational_issue": "Operational issue",
    "no_service_till": "Customer asked to pause service", "other": "Other",
}
CFG_DEFAULT = {"enabled": True, "nearby_km": 2.0, "very_close_m": 500, "reach_radius_m": 300, "not_started_hour": 9,
               "delay_hour": 14, "still_pending_hour": 17, "sound_enabled": True, "volume": 0.8, "max_sound_sec": 8,
               "default_rm_user_id": None, "delay_rating_enabled": True, "delay_rating_hour": 14}

_cache: dict = {}


async def get_config(tid: str) -> dict:
    hit = _cache.get(tid)
    if hit and hit[0] > time.time():
        return hit[1]
    doc = await db.wc_notify_config.find_one({"tenant_id": tid}, {"_id": 0}) or {}
    events = {k: {"enabled": True, "title": v[1], "body": v[2], "sound": v[3], "label": v[0]} for k, v in DEFAULTS.items()}
    for k, e in (doc.get("events") or {}).items():
        if k in events:
            events[k].update({x: e[x] for x in ("enabled", "title", "body", "sound") if x in e and e[x] is not None})
    cfg = {**CFG_DEFAULT, **{k: doc[k] for k in CFG_DEFAULT if k in doc}, "events": events,
           "sounds": doc.get("sounds") or {}, "tenant_id": tid}
    _cache[tid] = (time.time() + 30, cfg)
    return cfg


def bust(tid: str):
    _cache.pop(tid, None)


class _Safe(dict):
    def __missing__(self, k):
        return ""


def _fmt_date(d: Optional[str]) -> str:
    try:
        return datetime.fromisoformat(str(d)[:10]).strftime("%d %b %Y")
    except (TypeError, ValueError):
        return d or "the scheduled date"


async def fire(tid: str, sr: dict, key: str, dedupe: str = "", actions: Optional[list] = None, **v) -> Optional[dict]:
    """Render + deliver one lifecycle alert for an SR (in-app + push). Skips when switched off or already sent."""
    from customer_alerts import notify_customer
    cfg = await get_config(tid)
    ev = cfg["events"].get(key)
    if not cfg["enabled"] or not ev or not ev["enabled"] or not sr or not sr.get("customer_id"):
        return None
    cust = await db.customers.find_one({"id": sr["customer_id"], "tenant_id": tid}, {"_id": 0, "name": 1}) or {}
    vals = _Safe({"name": cust.get("name") or sr.get("customer_name") or "Customer", "sr": sr.get("request_no") or "",
                  "date": _fmt_date(sr.get("scheduled_date") or sr.get("preferred_date")),
                  "staff": sr.get("assigned_staff_name") or "our staff"})
    vals.update({k: x for k, x in v.items() if x is not None})
    title = ev["title"].format_map(vals)
    body = " ".join(ev["body"].format_map(vals).split())
    snd = (cfg["sounds"].get(ev["sound"]) or {}) if cfg["sound_enabled"] else {}
    extra = {"wc_key": key, "sound_url": snd.get("url") if snd.get("active", True) else None, "sound_slot": ev["sound"],
             "sound_volume": cfg["volume"], "actions": actions or []}
    return await notify_customer(tenant_id=tid, customer_id=sr["customer_id"], event="wc_update",
                                 dedupe_key=f"wc:{key}:{sr['id']}:{dedupe}", link=f"/me/tracking/{sr['id']}",
                                 ref_type="service_request", ref_id=sr["id"], ref_no=sr.get("request_no"),
                                 custom_title=title, custom_body=body, important=DEFAULTS[key][4], extra=extra)


async def _sr(tid: str, sr_id: Optional[str]) -> Optional[dict]:
    if not sr_id:
        return None
    return await db.service_requests.find_one({"id": sr_id, "tenant_id": tid}, {"_id": 0})


async def notify_office(tid: str, title: str, body: str, link: str, roles=("superadmin", "admin", "manager"), extra_ids=()):
    ids = {u["id"] async for u in db.users.find({"tenant_id": tid, "role": {"$in": list(roles)}, "is_active": {"$ne": False},
                                                 "active": {"$ne": False}, "deleted_at": None}, {"_id": 0, "id": 1})}
    ids |= {i for i in extra_ids if i}
    docs = [{"id": new_id(), "tenant_id": tid, "recipient_type": "user", "recipient_id": i, "kind": "wc_ops", "subject": title,
             "title": title, "body": body, "message": body, "link": link, "created_at": now_iso(), "read_at": None, "dismissed_at": None}
            for i in ids]
    if docs:
        await db.notifications.insert_many(docs)


# ─── hooks called from staff app / office routes ───
async def on_sr_assigned(tid: str, sr_id: str):
    sr = await _sr(tid, sr_id)
    if not sr or not sr.get("assigned_staff_id") or not sr.get("scheduled_date") or sr.get("status") in ("COMPLETED", "CANCELLED", "DELETED"):
        return
    prev = sr.get("wc_notified_staff_id")
    if prev == sr["assigned_staff_id"] and sr.get("wc_notified_date") == sr.get("scheduled_date"):
        return
    key = "reassigned" if prev and prev != sr["assigned_staff_id"] else "assigned"
    await db.service_requests.update_one({"id": sr_id}, {"$set": {"wc_notified_staff_id": sr["assigned_staff_id"],
                                                                 "wc_notified_date": sr.get("scheduled_date")}})
    await fire(tid, sr, key, dedupe=f"{sr['assigned_staff_id']}:{sr.get('scheduled_date')}")


async def _today_tasks(tid: str, staff_id: str) -> list:
    today = datetime.now(IST).strftime("%Y-%m-%d")
    return await db.tasks.find({"tenant_id": tid, "assigned_staff_id": staff_id, "date": today,
                                "status": {"$in": ["pending", "in_progress"]}, "service_request_id": {"$ne": None}},
                               {"_id": 0}).to_list(300)


async def on_duty_started(tid: str, staff: dict):
    today = datetime.now(IST).strftime("%Y-%m-%d")
    for t in await _today_tasks(tid, staff["id"]):
        sr = await _sr(tid, t["service_request_id"])
        if sr:
            await fire(tid, sr, "duty_started", dedupe=today, staff=staff.get("name") or sr.get("assigned_staff_name"))


async def _staff_pos(tid: str, staff_id: str) -> Optional[dict]:
    p = await db.staff_tracking.find_one({"tenant_id": tid, "staff_id": staff_id}, {"_id": 0, "latitude": 1, "longitude": 1, "updated_at": 1})
    if not p or p.get("latitude") is None:
        return None
    try:
        if datetime.now(timezone.utc) - datetime.fromisoformat(p["updated_at"]) > timedelta(minutes=20):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    return p


async def eta_for(tid: str, t: dict) -> Optional[dict]:
    """Road ETA from the staff's live GPS. None when GPS/route is unreliable — never invent an ETA."""
    from routing_service import road_route
    p = await _staff_pos(tid, t.get("assigned_staff_id"))
    if not p or t.get("latitude") is None:
        return None
    r = await road_route(p["latitude"], p["longitude"], t["latitude"], t["longitude"])
    if r.get("source") == "fallback":
        return None
    return {"km": round(float(r["distance_km"]), 1), "min": max(1, round(float(r["duration_min"])))}


def _eta_text(e: Optional[dict]) -> str:
    if not e:
        return ""
    at = (datetime.now(IST) + timedelta(minutes=e["min"])).strftime("%I:%M %p").lstrip("0")
    return f"about {e['min']} min (around {at})"


async def on_accepted(tid: str, t: dict, staff: dict):
    sr = await _sr(tid, t.get("service_request_id"))
    if not sr:
        return
    e = await eta_for(tid, t)
    if e:
        await db.tasks.update_one({"id": t["id"]}, {"$set": {"eta_min": e["min"], "eta_km": e["km"], "eta_at": now_iso()}})
    await fire(tid, sr, "accepted", dedupe=t["id"], staff=staff.get("name") or sr.get("assigned_staff_name"),
               staff_line=f" Staff contact: {staff['phone']}." if staff.get("phone") else "",
               eta_line=f" Estimated arrival: {_eta_text(e)}." if e else " We'll share the arrival time as soon as their location is available.",
               dist_line=f" Distance: {e['km']} km." if e else "")


async def on_reached(tid: str, t: dict, staff: dict):
    sr = await _sr(tid, t.get("service_request_id"))
    await fire(tid, sr, "reached", dedupe=t["id"], staff=staff.get("name") or (sr or {}).get("assigned_staff_name"))


async def on_started(tid: str, t: dict):
    await fire(tid, await _sr(tid, t.get("service_request_id")), "started", dedupe=t["id"])


async def on_skipped(tid: str, t: dict, staff: dict, reason: str, notes: Optional[str]):
    sr = await _sr(tid, t.get("service_request_id"))
    label = SKIP_LABELS.get(reason, reason.replace("_", " ").title())
    await fire(tid, sr, "skipped", dedupe=f"{t['id']}:{reason}", reason=label, info_line=f" Additional information: {notes}." if notes else "")
    await notify_office(tid, f"Task skipped · {t.get('service_request_no') or t.get('customer_name')}",
                        f"{staff.get('name')} skipped {t.get('customer_name')}: {label}{' — ' + notes if notes else ''}",
                        f"/operations/service-requests/{t.get('service_request_id')}" if t.get("service_request_id") else "/operations")


async def on_completed(tid: str, sr_id: str):
    sr = await _sr(tid, sr_id)
    if not sr:
        return
    task_ids = [t["id"] async for t in db.tasks.find({"tenant_id": tid, "service_request_id": sr_id}, {"_id": 0, "id": 1})]
    bags_rows = await db.qr_bags.find({"tenant_id": tid, "task_id": {"$in": task_ids}, "status": {"$in": ["collected", "received", "processed"]}},
                                      {"_id": 0, "collected_weight_kg": 1}).to_list(500) if task_ids else []
    bags = len(bags_rows) or "not recorded"
    weight = f"{round(sum(float(b.get('collected_weight_kg') or 0) for b in bags_rows), 2)} kg" if bags_rows else "not recorded"
    inv = bool(sr.get("invoice_id") or sr.get("invoice_no"))
    amount_line = "Your collection record has been submitted for office verification." + (
        "" if inv else " The amount is pending verification — your final invoice will follow.")
    await fire(tid, sr, "completed", bags=bags, weight=weight, amount_line=amount_line)
    if sr.get("assigned_staff_id"):
        await fire(tid, sr, "rating", actions=[{"kind": "rate", "label": "Rate staff"}])


# ─── scheduled checks (every ~2 min) ───
async def _duty_on(tid: str, staff_id: str) -> bool:
    return bool(await db.staff_duty_sessions.find_one({"tenant_id": tid, "staff_id": staff_id, "end_time": None}, {"_id": 1}))


async def tick():
    now = datetime.now(IST)
    today = now.strftime("%Y-%m-%d")
    for tid in await db.tasks.distinct("tenant_id", {"date": today}):
        cfg = await get_config(tid)
        if not cfg["enabled"]:
            continue
        async for t in db.tasks.find({"tenant_id": tid, "date": today, "status": {"$in": ["pending", "in_progress"]},
                                      "service_request_id": {"$ne": None}}, {"_id": 0}):
            if t["status"] == "pending" and t.get("navigation_started_at") and not t.get("reached_at"):
                e = await eta_for(tid, t)
                if e and e["km"] <= float(cfg["nearby_km"]):
                    sr = await _sr(tid, t["service_request_id"])
                    close = e["km"] * 1000 <= float(cfg["very_close_m"])
                    await fire(tid, sr, "nearby", dedupe=f"{t['id']}:{'close' if close else 'near'}",
                               eta_line=f" Estimated arrival: {_eta_text(e)}." + (" They're very close now." if close else ""))
                continue
            if t["status"] != "pending" or t.get("navigation_started_at"):
                continue
            hour = now.hour + now.minute / 60
            on = await _duty_on(tid, t.get("assigned_staff_id"))
            sr = None
            if hour >= cfg["delay_hour"]:
                sr = await _sr(tid, t["service_request_id"])
                if sr and not sr.get("wc_delay_flagged_on") == today:
                    await db.service_requests.update_one({"id": sr["id"]}, {"$set": {"wc_delay_flagged_on": today, "delayed": True}})
                    await fire(tid, sr, "delay", dedupe=today, actions=[{"kind": "reassign", "label": "Request alternative staff"},
                                                                         {"kind": "reschedule", "label": "Request rescheduling"}])
                    await notify_office(tid, f"Collection delayed · {sr.get('request_no')}",
                                        f"{sr.get('customer_name')} — {sr.get('assigned_staff_name') or 'staff'} hasn't started this task by "
                                        f"{int(cfg['delay_hour'])}:00.", f"/operations/service-requests/{sr['id']}")
                if on and hour >= cfg["still_pending_hour"] and sr:
                    await fire(tid, sr, "still_pending", dedupe=today)
            elif not on and hour >= cfg["not_started_hour"]:
                await fire(tid, await _sr(tid, t["service_request_id"]), "not_started", dedupe=today)


async def _loop():
    from customer_alerts import _lock
    try:
        await db.staff_ratings.create_index([("tenant_id", 1), ("sr_id", 1)], unique=True)
    except Exception as e:  # noqa: BLE001
        log.warning("staff_ratings index not created: %s", e)
    await asyncio.sleep(30)
    while True:
        try:
            if await _lock("wc_notify_tick", 100):
                await tick()
        except Exception as e:  # noqa: BLE001
            log.warning("wc notify tick failed: %s", e)
        await asyncio.sleep(120)


def start():
    asyncio.get_event_loop().create_task(_loop())
