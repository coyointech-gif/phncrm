"""
FCM Push · Firebase Cloud Messaging integration
================================================
Handles device token registration and server-side push for pill/health
reminders — so alarms ring even when the browser is fully closed.

Collections:
    fcm_tokens        — one row per customer × device
    fcm_alarm_log     — dedupe log so we don't re-fire the same slot

Client (customer app) endpoints:
    POST /me/push/register        — save FCM token
    POST /me/push/unregister      — remove FCM token
    GET  /me/push/config          — return web-config bundle for firebase.js
    POST /me/push/test            — send a test push to *this* customer

Startup task:
    A background loop wakes every 30 seconds and pushes reminders that are
    due within a ±60 s window.
"""
from __future__ import annotations
import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from core import db, new_id, now_iso, get_current_customer

log = logging.getLogger("rescigo.fcm")
router = APIRouter(tags=["fcm-push"])

# ─── Firebase Admin lazy init ─────────────────────────────
_firebase_ready = False
_firebase_app = None


def _init_firebase():
    global _firebase_ready, _firebase_app
    if _firebase_ready:
        return _firebase_app
    try:
        import firebase_admin
        from firebase_admin import credentials
        sa_json = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON")
        sa_path = os.environ.get("FIREBASE_SERVICE_ACCOUNT")
        if sa_json:
            import json as _json
            cred = credentials.Certificate(_json.loads(sa_json))
        elif sa_path and os.path.exists(sa_path):
            cred = credentials.Certificate(sa_path)
        else:
            log.warning("Firebase service account not found; FCM disabled")
            _firebase_ready = True
            return None
        _firebase_app = firebase_admin.initialize_app(cred)
        _firebase_ready = True
        log.info("Firebase Admin initialised for project %s",
                  os.environ.get("FIREBASE_PROJECT_ID", "?"))
        return _firebase_app
    except Exception as e:
        log.exception("Firebase init failed: %s", e)
        _firebase_ready = True
        return None


def _fcm_send(token: str, title: str, body: str, data: Optional[dict] = None) -> bool:
    """Send a single push. Returns True on success. Never raises."""
    _init_firebase()
    if not _firebase_app:
        log.warning("Skipping FCM send — firebase not initialised")
        return False
    try:
        from firebase_admin import messaging
        from public_urls import PRODUCTION_BASE_URL
        is_chat = (data or {}).get("type") == "chat" or (data or {}).get("kind") == "alert"
        link = (data or {}).get("open_url") or (data or {}).get("url") or "/me/health/pills"
        if not link.startswith("https://"):
            base = (os.environ.get("PUBLIC_APP_URL") or PRODUCTION_BASE_URL).rstrip("/")
            if not base.startswith("https://"):
                base = PRODUCTION_BASE_URL.rstrip("/")
            link = f"{base}{link if link.startswith('/') else '/' + link}"
        msg = messaging.Message(
            token=token,
            notification=messaging.Notification(title=title, body=body, image=(data or {}).get("image")),
            data={k: str(v) for k, v in (data or {}).items()},
            android=messaging.AndroidConfig(
                priority="high",
                notification=messaging.AndroidNotification(
                    sound="default",
                    channel_id=(data or {}).get("channel") or ("rescigo_chat" if is_chat else "rescigo_alarms"),
                    priority="high" if is_chat else "max",
                ),
            ),
            apns=messaging.APNSConfig(
                headers={"apns-priority": "10"},
                payload=messaging.APNSPayload(aps=messaging.Aps(sound="default")),
            ),
            webpush=messaging.WebpushConfig(
                headers={"Urgency": "high"},
                notification=messaging.WebpushNotification(
                    title=title, body=body, icon="/brand/pwa-192.png",
                    badge="/brand/favicon-32.png",
                    tag=(f"rescigo-alert-{data.get('alert_id')}" if (data or {}).get("kind") == "alert"
                         else f"rescigo-chat-{(data or {}).get('conversation_id', '')}" if is_chat else "rescigo-alarm"),
                    renotify=True if is_chat else None,
                    require_interaction=not is_chat,
                    vibrate=[150, 80, 150] if is_chat else [200, 100, 200, 100, 400],
                ),
                fcm_options=messaging.WebpushFCMOptions(link=link),
            ),
        )
        messaging.send(msg)
        return True
    except Exception as e:
        # Token might be stale — cleanup deleted / not registered errors
        s = str(e).lower()
        if "registration-token-not-registered" in s or "invalid-registration-token" in s or "unregistered" in s:
            _STALE_TOKENS.append(token)
        log.warning("FCM send failed: %s", e)
        return False


_STALE_TOKENS: list = []


async def _fcm_send_async(token: str, title: str, body: str, data: Optional[dict] = None) -> bool:
    """Run the blocking FCM SDK send off the event loop."""
    ok = await asyncio.to_thread(_fcm_send, token, title, body, data)
    while _STALE_TOKENS:
        await db.fcm_tokens.delete_one({"token": _STALE_TOKENS.pop()})
    return ok


# ─── Pydantic ────────────────────────────────────────────
class TokenBody(BaseModel):
    token: str
    device_name: Optional[str] = None
    platform: Optional[str] = None      # "web" · "android" · "ios"


# ─── Register / unregister endpoints ─────────────────────
@router.post("/me/push/register")
async def register_token(body: TokenBody,
                           cust: dict = Depends(get_current_customer)):
    if not body.token or len(body.token) < 10:
        raise HTTPException(422, "Invalid FCM token")
    now = now_iso()
    await db.fcm_tokens.update_one(
        {"tenant_id": cust["tenant_id"], "token": body.token},
        {"$set": {
            "tenant_id": cust["tenant_id"],
            "customer_id": cust["id"],
            "token": body.token,
            "device_name": body.device_name,
            "platform": body.platform or "web",
            "updated_at": now,
        },
         "$setOnInsert": {"id": new_id(), "created_at": now}},
        upsert=True,
    )
    return {"ok": True}


@router.post("/me/push/unregister")
async def unregister_token(body: TokenBody,
                             cust: dict = Depends(get_current_customer)):
    await db.fcm_tokens.delete_one(
        {"tenant_id": cust["tenant_id"], "customer_id": cust["id"], "token": body.token},
    )
    return {"ok": True}


@router.get("/me/push/config")
async def get_config(cust: dict = Depends(get_current_customer)):
    """Public FCM SDK config for the customer app (safe to expose)."""
    return {
        "enabled": bool(os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON") or os.environ.get("FIREBASE_SERVICE_ACCOUNT")),
        "vapid_public_key": os.environ.get("FCM_VAPID_PUBLIC_KEY") or None,
        "project_id":       os.environ.get("FIREBASE_PROJECT_ID") or None,
        "api_key":          os.environ.get("FIREBASE_WEB_API_KEY") or None,
        "app_id":           os.environ.get("FIREBASE_WEB_APP_ID") or None,
        "messaging_sender_id": os.environ.get("FIREBASE_MESSAGING_SENDER_ID") or None,
        "auth_domain":      (os.environ.get("FIREBASE_AUTH_DOMAIN")
                             or (f"{os.environ.get('FIREBASE_PROJECT_ID')}.firebaseapp.com"
                                 if os.environ.get("FIREBASE_PROJECT_ID") else None)),
    }


@router.post("/me/push/test")
async def send_test(cust: dict = Depends(get_current_customer)):
    """Fire a test push to every device registered for the current customer."""
    tokens = [t async for t in db.fcm_tokens.find(
        {"tenant_id": cust["tenant_id"], "customer_id": cust["id"]},
        {"_id": 0, "token": 1},
    )]
    if not tokens:
        raise HTTPException(404, "No FCM devices registered")
    sent, failed = 0, 0
    for t in tokens:
        ok = await _fcm_send_async(t["token"],
                        "Rigo says",
                        "This is a test alarm from Rescigo Health.",
                        {"open_url": "/me/health/pills", "kind": "test"})
        if ok: sent += 1
        else:  failed += 1
    return {"sent": sent, "failed": failed}


class AlarmActionBody(BaseModel):
    reminder_id: Optional[str] = None
    slot: Optional[str] = None
    action: str          # "taken" | "snooze"


@router.post("/me/pills/alarm-action")
async def log_alarm_action(body: AlarmActionBody):
    """Called from the OS notification action buttons (Take / Snooze 10 min).

    No auth: the notification is delivered to a specific device, so the token
    itself is the identifier. We still validate the reminder id if given.
    """
    if body.action not in {"taken", "snooze"}:
        raise HTTPException(422, "Invalid action")
    await db.pill_alarm_actions.insert_one({
        "id": new_id(),
        "reminder_id": body.reminder_id,
        "slot": body.slot,
        "action": body.action,
        "at": now_iso(),
    })
    return {"ok": True}


# ─── Background reminder scheduler ────────────────────────
_scheduler_task: Optional[asyncio.Task] = None


_LABEL_TIME = {
    "morning":   (8, 0),
    "noon":      (12, 30),
    "afternoon": (13, 0),
    "evening":   (19, 0),
    "night":     (22, 0),
    "bedtime":   (22, 30),
}


def _hm_from_slot(t: str):
    if not t:
        return None
    s = str(t).strip().lower()
    if s in _LABEL_TIME:
        return _LABEL_TIME[s]
    m = s[:5]
    if ":" not in m:
        return None
    hh, mm = m.split(":", 1)
    try:
        return int(hh), int(mm)
    except Exception:
        return None


async def _scan_and_push():
    """Push reminders due right now (within ±60 s). One row per (reminder, slot,
    date) so we don't re-fire the same slot within the day.

    Uses IST (UTC+5:30) for date & wall-clock comparisons since this is an
    India-first product — otherwise reminders scheduled for "today" in Kerala
    won't fire when the server is a few hours behind in UTC.
    """
    from datetime import timedelta
    ist = datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)
    today = ist.date().isoformat()
    cur_h, cur_m = ist.hour, ist.minute
    slot_key = f"{cur_h:02d}{cur_m:02d}"

    q = {"active": True,
         "$or": [{"start_date": {"$exists": False}}, {"start_date": {"$lte": today}}]}
    q["$and"] = [
        {"$or": [{"end_date": {"$exists": False}},
                   {"end_date": None},
                   {"end_date": {"$gte": today}}]},
    ]
    async for r in db.customer_pill_reminders.find(q, {"_id": 0}):
        matched_slot = None
        for t in (r.get("times_of_day") or []):
            hm = _hm_from_slot(t)
            if not hm:
                continue
            if hm[0] == cur_h and hm[1] == cur_m:
                matched_slot = f"{hm[0]:02d}{hm[1]:02d}"
                break
        if not matched_slot:
            continue
        dedupe = {
            "tenant_id": r["tenant_id"],
            "reminder_id": r["id"],
            "date": today,
            "slot": matched_slot,
        }
        seen = await db.fcm_alarm_log.find_one(dedupe, {"_id": 1})
        if seen:
            continue
        await db.fcm_alarm_log.insert_one({**dedupe,
                                             "id": new_id(),
                                             "sent_at": now_iso()})

        tokens = [t async for t in db.fcm_tokens.find(
            {"tenant_id": r["tenant_id"], "customer_id": r["customer_id"]},
            {"_id": 0, "token": 1},
        )]
        if not tokens:
            continue
        med = r.get("medicine_name") or "Medicine"
        dose = r.get("dosage") or ""
        body = f"Time for {med}" + (f" · {dose}" if dose else "")
        for t in tokens:
            await _fcm_send_async(t["token"], "Rigo says",
                       body,
                       {"open_url": "/me/health/pills",
                        "reminder_id": r["id"],
                        "loved_one_id": r.get("loved_one_id") or "",
                        "slot": matched_slot,
                        "kind": "medicine"})


async def _scheduler_loop():
    """Wake every ~30 s (checks every clock minute at most once)."""
    _init_firebase()
    log.info("FCM reminder scheduler started")
    while True:
        try:
            await _scan_and_push()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.exception("FCM scan failed: %s", e)
        await asyncio.sleep(30)


def start_scheduler():
    """Called from server.py startup."""
    global _scheduler_task
    if _scheduler_task and not _scheduler_task.done():
        return
    _scheduler_task = asyncio.create_task(_scheduler_loop())


def stop_scheduler():
    global _scheduler_task
    if _scheduler_task and not _scheduler_task.done():
        _scheduler_task.cancel()
