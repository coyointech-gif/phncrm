"""Module 4b — CRM Chat.

A lightweight rule-based chat between the customer app and the office
CRM inbox, with a bot persona **Rigo** that handles common questions
and auto-replies out of office hours.

Design decisions
----------------
- **HTTP long-polling** rather than websockets — the customer app + CRM
  simply poll `GET /chat/messages?since=...` every 4-5 s. Keeps the
  infra simple and works over the existing Kubernetes ingress.
- **30-day retention** via a Mongo TTL index on `chat_messages.expire_at`.
  Same index is created on `chat_conversations.expire_at` so orphaned
  conversations disappear too.
- **Bot logic is rule-based** — no LLM in the loop. Triggers are stored
  per tenant as `[{keywords:[...], reply:"..."}]` and matched on
  case-insensitive substring. First match wins. Fallback message +
  out-of-office message + greeting are also configurable.

Collections
-----------
- `chat_conversations`  → one per (tenant, customer). Idempotent get-or-create.
- `chat_messages`       → many per conversation.
- `chat_bot_settings`   → single doc per tenant.
"""
from datetime import datetime, timedelta, timezone
from typing import Optional, List
import os
import secrets as _secrets_mod
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
import csv, io
from core import SafeCsvWriter
import jwt as _jwt

from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    get_current_customer, decode_token,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR,
    ROLE_OFFICE, ROLE_OFFICE_NEW,
)


def _default_tenant(request: Request) -> str:
    return request.headers.get("X-Tenant-Id") or os.environ.get(
        "DEFAULT_TENANT_ID", "tenant_rescigo_default"
    )


def _jwt_secret() -> str:
    return os.environ["JWT_SECRET"]

router = APIRouter(tags=["chat"])

_STAFF_ROLES = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR,
                ROLE_OFFICE, ROLE_OFFICE_NEW)
_BOT_ADMIN_ROLES = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)

RETENTION_DAYS = 30
DEFAULT_BOT_NAME = "Rigo"

# ---------- default bot config (used as seed for a new tenant) ----------
_DEFAULT_BOT_SETTINGS = {
    "bot_name": DEFAULT_BOT_NAME,
    "greeting": (
        "Hi! I'm Rigo, your Rescigo assistant. How can I help today? "
        "Ask me about pickups, invoices, bag delivery status or say "
        "'human' to talk to our office team."
    ),
    # Iter 92 — the public site (guest / non-logged-in visitors) can
    # opt into a lightweight bot chat controlled by this toggle. Only
    # super-admin / admin can flip it via the settings page.
    "public_chat_enabled": True,
    "public_greeting": (
        "Hi! I'm Rigo. I can answer quick questions about Rescigo's "
        "waste management services. Want to sign up? Tap 'Register' "
        "below and I'll walk you through it."
    ),
    "public_register_url": "/register",
    "public_register_cta": "Register on Rescigo",
    "office_start": "10:00",       # 24-h local (see office_tz)
    "office_end": "17:00",
    "office_tz_offset_min": 330,   # IST default (+05:30)
    "off_hours_message": (
        "Our office is open 10:00 AM – 5:00 PM. I've noted your message — "
        "our team will reply first thing in the morning. Meanwhile, "
        "try asking me about your pickup status or bag delivery."
    ),
    "escalation_message": (
        "I've flagged this for our office team — they'll join the chat "
        "shortly. Feel free to add more details in the meantime."
    ),
    "fallback": (
        "Sorry, I didn't quite catch that. Try 'pickup', 'invoice', "
        "'bag delivery', 'complaint', or type 'human' to chat with our team."
    ),
    "retention_days": RETENTION_DAYS,
    "retention_notice": (
        f"For your privacy, chat messages are automatically deleted after "
        f"{RETENTION_DAYS} days."
    ),
    # Iter 139 — Chat AI settings
    "auto_ai_off_hours_enabled": False,
    "auto_ai_off_hours_start": "18:00",
    "auto_ai_off_hours_end": "09:00",
    "auto_ai_off_hours_tz_offset_min": 330,
    "auto_ai_show_as_ai": False,  # if False AI replies appear as regular team reply
    # Iter 140 — Chat AI knowledge, gating + investigate mode
    "auto_ai_registered_only": True,
    "auto_ai_investigate_mode": False,
    "triggers": [
        {"keywords": ["hi", "hello", "hey", "namaste"],
         "reply": "Hi there! I'm Rigo. What can I help you with today?"},
        {"keywords": ["pickup", "collection", "waste"],
         "reply": "For pickups, open the Requests tab — you can book a new pickup or check the status of scheduled ones."},
        {"keywords": ["invoice", "bill", "payment", "due"],
         "reply": "You'll find your invoices under the Invoices tab. Tap any invoice to pay online or see the amount due."},
        {"keywords": ["bag", "delivery", "yellow", "red", "blue"],
         "reply": "Bag deliveries are tracked in the Requests tab under Bag orders. You'll get a PIN once a staff is assigned — share it only when the bags arrive."},
        {"keywords": ["complaint", "issue", "problem", "not working"],
         "reply": "Sorry to hear that. Please describe the issue briefly — I'll create a ticket and our office team will follow up within office hours."},
        {"keywords": ["human", "agent", "office", "staff", "person", "talk to someone"],
         "reply": "__ESCALATE__"},   # sentinel — handled in code
    ],
}


# ---------- helpers ----------
def _utc() -> datetime:
    return datetime.now(timezone.utc)

def _iso(dt: datetime) -> str:
    return dt.isoformat()

def _expire_at() -> datetime:
    return _utc() + timedelta(days=RETENTION_DAYS)


async def _get_settings(tid: str) -> dict:
    s = await db.chat_bot_settings.find_one({"tenant_id": tid}, {"_id": 0})
    if not s:
        s = {"id": new_id(), "tenant_id": tid, **_DEFAULT_BOT_SETTINGS,
             "created_at": now_iso()}
        await db.chat_bot_settings.insert_one(s)
        s.pop("_id", None)
    else:
        # Fill defaults for any missing keys (forward compat with new fields)
        for k, v in _DEFAULT_BOT_SETTINGS.items():
            s.setdefault(k, v)
    return s


def _is_office_hours(cfg: dict, at: Optional[datetime] = None) -> bool:
    """Check whether `at` (default: now UTC) is inside the configured
    office window, converted using `office_tz_offset_min` minutes east
    of UTC (+330 = IST). Handles windows that don't cross midnight."""
    at = at or _utc()
    local = at + timedelta(minutes=cfg.get("office_tz_offset_min", 330))
    hhmm_now = local.strftime("%H:%M")
    start = cfg.get("office_start", "10:00")
    end   = cfg.get("office_end", "17:00")
    return start <= hhmm_now <= end


async def _get_or_create_conversation(tid: str, customer: dict) -> dict:
    """Idempotent: one active conversation per (tenant, customer)."""
    conv = await db.chat_conversations.find_one(
        {"tenant_id": tid, "customer_id": customer["id"], "status": {"$ne": "closed"}},
        {"_id": 0},
    )
    if conv:
        return conv
    now = _utc()
    doc = {
        "id": new_id(),
        "tenant_id": tid,
        "customer_id": customer["id"],
        "customer_name": customer.get("name") or "",
        "customer_phone": customer.get("phone") or "",
        "status": "bot",   # bot | pending | human | closed
        "assigned_staff_id": None,
        "last_message_at": _iso(now),
        "last_message_preview": "",
        "unread_count_customer": 0,
        "unread_count_staff": 0,
        "created_at": _iso(now),
        "expire_at": _expire_at(),
    }
    await db.chat_conversations.insert_one(doc)
    doc.pop("_id", None)
    # Greeting from Rigo
    cfg = await _get_settings(tid)
    await _post_bot_message(doc, cfg["greeting"], cfg)
    # Retention notice
    await _post_bot_message(doc, cfg["retention_notice"], cfg,
                             system=True, kind="system")
    return doc


async def _post_message(conv: dict, sender: str, sender_id: str,
                         sender_name: str, text: str,
                         kind: str = "text") -> dict:
    now = _utc()
    msg = {
        "id": new_id(),
        "tenant_id": conv["tenant_id"],
        "conversation_id": conv["id"],
        "sender": sender,           # customer | bot | staff | system
        "sender_id": sender_id,
        "sender_name": sender_name,
        "text": text,
        "kind": kind,               # text | system | escalation
        "created_at": _iso(now),
        "expire_at": _expire_at(),
    }
    await db.chat_messages.insert_one(msg)
    # Update conversation last_message + unread counters
    inc = {}
    if sender == "customer":
        inc["unread_count_staff"] = 1
    elif sender in ("staff", "bot"):
        inc["unread_count_customer"] = 1
    await db.chat_conversations.update_one(
        {"id": conv["id"]},
        {"$set": {"last_message_at": _iso(now),
                   "last_message_preview": text[:160]},
         **({"$inc": inc} if inc else {})},
    )
    # Iter 148 · fire smart-profile extraction in the background whenever
    # a customer says something. Fully async — never blocks the reply.
    if sender == "customer" and conv.get("customer_id"):
        try:
            from smart_profile_service import schedule_extraction
            schedule_extraction(db, conv["tenant_id"],
                                  conv.get("customer_id"), conv["id"])
        except Exception:  # noqa: BLE001
            pass
    if sender == "staff":
        import asyncio as _aio
        from chat_assist_routes import push_chat_to_customer, PUSH_TASKS
        _t = _aio.create_task(push_chat_to_customer(conv, sender_name, text))
        PUSH_TASKS.add(_t)
        _t.add_done_callback(PUSH_TASKS.discard)
    msg.pop("_id", None)
    return msg


async def _post_bot_message(conv: dict, text: str, cfg: dict,
                             system: bool = False, kind: str = "text"):
    return await _post_message(
        conv,
        sender="system" if system else "bot",
        sender_id="rigo",
        sender_name=cfg.get("bot_name", DEFAULT_BOT_NAME),
        text=text, kind=kind,
    )


def _match_trigger(cfg: dict, text: str) -> Optional[str]:
    """Return the reply string for the first matching trigger, or None.
    Sentinel `__ESCALATE__` is handled by the caller."""
    t = (text or "").lower()
    if not t.strip():
        return None
    for trig in cfg.get("triggers", []):
        kws = [k.lower() for k in trig.get("keywords", []) if k]
        if any(k in t for k in kws):
            return trig.get("reply")
    return None


# ============================================================
# ==================    CUSTOMER-APP APIs   ==================
# ============================================================
class MeChatSend(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.get("/me/chat/conversation")
async def me_get_conversation(customer: dict = Depends(get_current_customer)):
    conv = await _get_or_create_conversation(customer["tenant_id"], customer)
    cfg  = await _get_settings(customer["tenant_id"])
    return {"conversation": conv,
            "bot_name": cfg.get("bot_name"),
            "retention_days": cfg.get("retention_days"),
            "retention_notice": cfg.get("retention_notice"),
            "office_start": cfg.get("office_start"),
            "office_end":   cfg.get("office_end"),
            "in_office_hours": _is_office_hours(cfg)}


# Iter 199 · Customer-app bell-poll counterpart to /chat/notify-poll.
# Returns unread count for THIS customer's own conversation so the
# customer nav can badge "chat with Rigo" without leaking tenant-wide
# counts. Non-critical — MeLayout swallows errors, but a 200 keeps the
# console clean.
@router.get("/me/chat/notify-poll")
async def me_chat_notify_poll(customer: dict = Depends(get_current_customer)):
    conv = await db.chat_conversations.find_one(
        {"tenant_id": customer["tenant_id"], "customer_id": customer["id"]},
        {"_id": 0, "unread_count_customer": 1},
    )
    unread = int((conv or {}).get("unread_count_customer") or 0)
    return {"unread": unread}


@router.get("/me/chat/messages")
async def me_list_messages(
    since: Optional[str] = None,
    customer: dict = Depends(get_current_customer),
):
    conv = await _get_or_create_conversation(customer["tenant_id"], customer)
    q = {"tenant_id": customer["tenant_id"], "conversation_id": conv["id"]}
    if since:
        q["created_at"] = {"$gt": since}
    msgs = await db.chat_messages.find(q, {"_id": 0}).sort("created_at", 1).to_list(500)
    # Mark customer-side unread as read
    if not since:
        await db.chat_conversations.update_one(
            {"id": conv["id"]}, {"$set": {"unread_count_customer": 0}},
        )
    return msgs


@router.post("/me/chat/messages")
async def me_send_message(body: MeChatSend,
                           customer: dict = Depends(get_current_customer)):
    conv = await _get_or_create_conversation(customer["tenant_id"], customer)
    cfg  = await _get_settings(customer["tenant_id"])
    # 1. Store customer message
    cust_msg = await _post_message(
        conv, sender="customer", sender_id=customer["id"],
        sender_name=customer.get("name") or "Customer",
        text=body.text,
    )

    # Iter 140 · inbound safety guard — if the message tries to leak
    # sensitive info, contains hack/spam keywords, or matches the
    # tenant's custom blocklist, freeze the AI, log a safety event,
    # send the fixed handoff message, flag the conversation and
    # (only for known customers) mark their profile inactive so the
    # senior team can review.
    from chat_ai_safety import (
        scan_inbound, log_safety_event, SAFETY_HANDOFF_MESSAGE,
    )
    hit = await scan_inbound(body.text, customer["tenant_id"])
    if hit:
        await log_safety_event(
            customer["tenant_id"], conv["id"], customer["id"],
            hit["reason"], hit.get("matched") or "",
            direction="inbound",
        )
        await _post_bot_message(conv, SAFETY_HANDOFF_MESSAGE, cfg,
                                  kind=f"safety:{hit['reason']}")
        await db.chat_conversations.update_one(
            {"id": conv["id"]},
            {"$set": {
                "status": "pending",
                "safety_flag": True,
                "safety_reason": hit["reason"],
                "safety_matched": (hit.get("matched") or "")[:200],
                "safety_flagged_at": now_iso(),
                "auto_ai_enabled": False,  # freeze AI on this conversation
            }},
        )
        if customer.get("id"):
            await db.customers.update_one(
                {"id": customer["id"], "tenant_id": customer["tenant_id"]},
                {"$set": {
                    "service_status": "inactive",
                    "security_flag_reason": hit["reason"],
                    "security_flagged_at": now_iso(),
                    "updated_at": now_iso(),
                }},
            )
        return {"success": True, "message": cust_msg,
                "safety_flag": hit["reason"]}

    # 2. Rule-based bot reply — muted when investigate mode OR the
    # global ai_chat_enabled switch is ON (Iter 158: AI takes over).
    reply = None
    if not cfg.get("auto_ai_investigate_mode") and not cfg.get("ai_chat_enabled"):
        reply = _match_trigger(cfg, body.text)
    if reply == "__ESCALATE__":
        await db.chat_conversations.update_one(
            {"id": conv["id"]}, {"$set": {"status": "pending"}},
        )
        await _post_bot_message(conv, cfg["escalation_message"], cfg,
                                  kind="escalation")
    elif reply:
        await _post_bot_message(conv, reply, cfg)
    else:
        # Iter 139/140 — Auto-AI branch. Runs when investigate_mode is
        # ON, per-conv toggle is ON, OR we're inside the off-hours
        # window (subject to the registered-customer gate).
        try:
            from chat_ai_service import should_auto_reply, suggest_reply
        except Exception:
            should_auto_reply = None
        did_ai_reply = False
        if should_auto_reply:
            # Re-read conv to pick up latest auto_ai_enabled flag
            latest = await db.chat_conversations.find_one(
                {"id": conv["id"]}, {"_id": 0},
            ) or conv
            do_it, reason = await should_auto_reply(latest, cfg)
            if do_it and latest.get("status") != "closed" \
                    and not latest.get("safety_flag"):
                ai_text = await suggest_reply(conv["id"], customer["tenant_id"])
                if ai_text:
                    show_as_ai = bool(cfg.get("auto_ai_show_as_ai"))
                    sender_name = (
                        "Rigo AI" if show_as_ai
                        else (cfg.get("bot_name") or "Rescigo team")
                    )
                    sender = "bot" if show_as_ai else "staff"
                    await _post_message(
                        conv, sender=sender, sender_id="ai",
                        sender_name=sender_name, text=ai_text,
                        kind=f"auto_ai:{reason}",
                    )
                    did_ai_reply = True
                    # Iter 158 — mine structured insights from the
                    # transcript into the customer profile. Fire-and-
                    # forget; never blocks the reply flow.
                    if latest.get("customer_id"):
                        import asyncio as _asyncio
                        try:
                            from chat_ai_service import extract_and_store_insights
                            _asyncio.create_task(extract_and_store_insights(
                                conv["id"], customer["tenant_id"],
                                latest["customer_id"],
                            ))
                        except Exception:  # noqa: BLE001
                            pass
        if not did_ai_reply and conv.get("status") == "bot" \
                and not cfg.get("auto_ai_investigate_mode"):
            # Legacy fallback / off-hours autoresponse (only when the
            # investigate-mode AI has NOT taken over).
            if _is_office_hours(cfg):
                await _post_bot_message(conv, cfg["fallback"], cfg)
            else:
                await _post_bot_message(conv, cfg["off_hours_message"], cfg,
                                          kind="off_hours")
    # If a human already took over, don't bot-reply.
    return {"success": True, "message": cust_msg}


# ============================================================
# =================    STAFF (CRM) APIs   ====================
# ============================================================
class StaffChatSend(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.get("/chat/conversations")
async def list_conversations(status: Optional[str] = None,
                              group_by_phone: bool = False,
                              user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if status:
        q["status"] = status
    convs = await db.chat_conversations.find(q, {"_id": 0}) \
        .sort("last_message_at", -1).to_list(1000)
    # Iter 138 — enrich each conversation with the customer's live
    # presence (are they on the /me app right now, and what page?).
    convs = await _enrich_with_presence(convs, user["tenant_id"])
    # Iter 157 — VIP/VVIP priority tier tag for staff chat inbox.
    convs = await _enrich_with_priority_tier(convs, user["tenant_id"])
    # Iter 160 — VIP pinning: VVIP → VIP → Priority → Regular, then
    # last_message_at desc inside each tier. Keeps priority customers
    # from getting buried when there's a burst of regular chats.
    _tw = {"vvip": 3, "vip": 2, "priority": 1, "regular": 0}
    convs.sort(key=lambda c: (
        _tw.get((c.get("customer_priority_tier") or "regular").lower(), 0),
        c.get("last_message_at") or "",
    ), reverse=True)
    if not group_by_phone:
        return convs
    # Group by normalized phone — return the freshest conv per phone
    # with a `history[]` array of older conv summaries. Frontend can
    # collapse duplicates into a single row + "view history".
    from collections import OrderedDict
    grouped: OrderedDict = OrderedDict()
    for c in convs:
        digits = _normalize_phone(c.get("customer_phone") or "")
        key = digits or c.get("customer_phone") or c["id"]
        if key not in grouped:
            grouped[key] = {**c, "history": []}
        else:
            grouped[key]["history"].append({
                "id": c["id"], "status": c["status"],
                "last_message_at": c.get("last_message_at"),
                "last_message_preview": c.get("last_message_preview"),
                "created_at": c.get("created_at"),
                "assigned_staff_name": c.get("assigned_staff_name"),
                "visitor_rating": c.get("visitor_rating"),
            })
    return list(grouped.values())


@router.get("/chat/conversations/by-phone")
async def conversations_by_phone(phone: str,
                                  user: dict = Depends(get_current_user)):
    """Return every conversation that shares the same phone number.
    Powers the 'View history' drawer in the CRM inbox."""
    tid = user["tenant_id"]
    digits = _normalize_phone(phone)
    if not digits or len(digits) < 7:
        return []
    import re as _re
    pattern = r".*" + r"\D*".join(digits) + r"$"
    convs = await db.chat_conversations.find(
        {"tenant_id": tid, "customer_phone": {"$regex": pattern}},
        {"_id": 0},
    ).sort("last_message_at", -1).to_list(200)
    return convs


# ─────────────────────────────────────────────────────────────
# Iter 138 — Customer presence (live "active on /me/*" tracking)
# ─────────────────────────────────────────────────────────────
# Customer app pages POST a heartbeat every ~30s with the current
# pathname. We stash `{customer_id, tenant_id, page, active_until}` in
# `customer_presence`. Staff-side conversation list uses `_enrich_with_
# presence` to attach a `{active: bool, page: str}` block per customer
# so agents can see who's live and what they're looking at right now.
_PRESENCE_TTL_SECONDS = 45


def _presence_active_until_now(seconds: int = _PRESENCE_TTL_SECONDS) -> str:
    from datetime import datetime as _dt, timezone as _tz, timedelta as _td
    return (_dt.now(_tz.utc) + _td(seconds=seconds)).isoformat().replace("+00:00", "Z")


def _presence_active(iso: Optional[str]) -> bool:
    if not iso:
        return False
    try:
        from datetime import datetime as _dt, timezone as _tz
        dt = _dt.fromisoformat(iso.replace("Z", "+00:00"))
        return dt > _dt.now(_tz.utc)
    except Exception:  # noqa: BLE001
        return False


_PAGE_LABELS = {
    "/me": "Home",
    "/me/services": "Services",
    "/me/requests": "Requests",
    "/me/dues": "Dues",
    "/me/invoices": "Invoices",
    "/me/orders": "Orders",
    "/me/bookings": "Bookings",
    "/me/tracking": "Live tracking",
    "/me/chat": "Chat with Rigo",
    "/me/customer-care": "Customer Care",
    "/me/profile": "Profile",
    "/me/certificates": "Certificates",
    "/me/affiliate": "Rewards",
}


def _pretty_page(path: str) -> str:
    if not path:
        return ""
    if path in _PAGE_LABELS:
        return _PAGE_LABELS[path]
    # Longest prefix match — handles /me/requests/xyz → "Requests"
    match = ""
    for k in _PAGE_LABELS:
        if path.startswith(k) and len(k) > len(match):
            match = k
    return _PAGE_LABELS.get(match, path)


class PresenceIn(BaseModel):
    page: Optional[str] = ""


@router.post("/me/presence")
async def me_presence(body: PresenceIn,
                       customer: dict = Depends(get_current_customer)):
    """Customer app heartbeat — one row per customer, upserted with a
    45s TTL. Cheap enough to fire every 30s from every /me page."""
    tid = customer["tenant_id"]
    cid = customer["id"]
    page = (body.page or "").strip()[:200]
    await db.customer_presence.update_one(
        {"customer_id": cid, "tenant_id": tid},
        {"$set": {
            "customer_id": cid,
            "tenant_id": tid,
            "page": page,
            "page_label": _pretty_page(page),
            "active_until": _presence_active_until_now(),
            "updated_at": now_iso(),
        }},
        upsert=True,
    )
    return {"success": True}


async def _enrich_with_priority_tier(convs: list, tenant_id: str) -> list:
    """Iter 157 — attach customer priority_tier (regular/priority/vip/vvip)
    to each conversation so the CRM inbox can render VIP badges without
    N+1 fetches."""
    if not convs:
        return convs
    cust_ids = [c.get("customer_id") for c in convs if c.get("customer_id")]
    if not cust_ids:
        for c in convs:
            c["customer_priority_tier"] = "regular"
        return convs
    tmap: dict = {}
    async for row in db.customers.find(
        {"tenant_id": tenant_id, "id": {"$in": cust_ids}},
        {"_id": 0, "id": 1, "priority_tier": 1},
    ):
        tmap[row["id"]] = row.get("priority_tier") or "regular"
    for c in convs:
        c["customer_priority_tier"] = tmap.get(c.get("customer_id")) or "regular"
    return convs


async def _enrich_with_presence(convs: list, tenant_id: str) -> list:
    """Attach a `presence` field to each conversation so the CRM chat
    list shows "● Active · viewing Invoices" next to online customers."""
    if not convs:
        return convs
    cust_ids = [c.get("customer_id") for c in convs if c.get("customer_id")]
    if not cust_ids:
        for c in convs:
            c["presence"] = {"active": False}
        return convs
    pmap: dict = {}
    async for p in db.customer_presence.find(
        {"tenant_id": tenant_id, "customer_id": {"$in": cust_ids}},
        {"_id": 0, "customer_id": 1, "page": 1, "page_label": 1,
          "active_until": 1, "updated_at": 1},
    ):
        pmap[p["customer_id"]] = p
    for c in convs:
        p = pmap.get(c.get("customer_id"))
        if p and _presence_active(p.get("active_until")):
            c["presence"] = {
                "active": True,
                "page": p.get("page") or "",
                "page_label": p.get("page_label") or "",
                "since": p.get("updated_at"),
            }
        else:
            c["presence"] = {"active": False}
    return convs


# ─────────────────────────────────────────────────────────────
# Iter 138 — Typing indicators
# ─────────────────────────────────────────────────────────────
# Each side (customer / staff / visitor) POSTs to /typing every couple
# of seconds while composing. We store `typing_customer_until` and
# `typing_staff_until` on the conversation doc as ISO strings — the
# opposite side reads them and shows a subtle "typing…" pill until the
# timestamp elapses. Ephemeral by design: no separate collection.
_TYPING_TTL_SECONDS = 6


def _typing_until_now(seconds: int = _TYPING_TTL_SECONDS) -> str:
    from datetime import datetime as _dt, timezone as _tz, timedelta as _td
    return (_dt.now(_tz.utc) + _td(seconds=seconds)).isoformat().replace("+00:00", "Z")


def _typing_active(iso: Optional[str]) -> bool:
    if not iso:
        return False
    try:
        from datetime import datetime as _dt, timezone as _tz
        dt = _dt.fromisoformat(iso.replace("Z", "+00:00"))
        return dt > _dt.now(_tz.utc)
    except Exception:  # noqa: BLE001
        return False


@router.post("/me/chat/typing")
async def me_typing(customer: dict = Depends(get_current_customer)):
    conv = await _get_or_create_conversation(customer["tenant_id"], customer)
    await db.chat_conversations.update_one(
        {"id": conv["id"]}, {"$set": {"typing_customer_until": _typing_until_now()}},
    )
    return {"success": True}


@router.get("/me/chat/typing")
async def me_typing_state(customer: dict = Depends(get_current_customer)):
    conv = await _get_or_create_conversation(customer["tenant_id"], customer)
    return {
        "staff_typing": _typing_active(conv.get("typing_staff_until")),
        "staff_name": conv.get("assigned_staff_name") or "Rescigo team",
    }


@router.post("/chat/conversations/{cid}/typing")
async def staff_typing(cid: str, user: dict = Depends(get_current_user)):
    r = await db.chat_conversations.update_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"$set": {"typing_staff_until": _typing_until_now(),
                    "typing_staff_name": user.get("name") or "Rescigo team"}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Not found")
    return {"success": True}


@router.get("/chat/conversations/{cid}/typing")
async def staff_typing_state(cid: str, user: dict = Depends(get_current_user)):
    conv = await db.chat_conversations.find_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"_id": 0, "typing_customer_until": 1, "customer_name": 1},
    )
    if not conv:
        raise HTTPException(404, "Not found")
    return {
        "customer_typing": _typing_active(conv.get("typing_customer_until")),
        "customer_name": conv.get("customer_name") or "Customer",
    }


class PubTypingIn(BaseModel):
    session_token: str


@router.post("/public/chat/session/typing")
async def public_visitor_typing(body: PubTypingIn):
    conv = await db.chat_conversations.find_one(
        {"visitor_session_token": body.session_token}, {"_id": 0, "id": 1},
    )
    if not conv:
        raise HTTPException(404, "Session not found")
    await db.chat_conversations.update_one(
        {"id": conv["id"]}, {"$set": {"typing_customer_until": _typing_until_now()}},
    )
    return {"success": True}


@router.get("/public/chat/session/typing")
async def public_visitor_typing_state(session_token: str):
    conv = await db.chat_conversations.find_one(
        {"visitor_session_token": session_token},
        {"_id": 0, "typing_staff_until": 1, "typing_staff_name": 1,
          "assigned_staff_name": 1},
    )
    if not conv:
        raise HTTPException(404, "Session not found")
    return {
        "staff_typing": _typing_active(conv.get("typing_staff_until")),
        "staff_name": conv.get("typing_staff_name") or conv.get("assigned_staff_name") or "Rescigo team",
    }




@router.get("/chat/conversations/{cid}/messages")
async def staff_list_messages(cid: str, since: Optional[str] = None,
                                user: dict = Depends(get_current_user)):
    conv = await db.chat_conversations.find_one(
        {"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not conv:
        raise HTTPException(404, "Not found")
    q = {"tenant_id": user["tenant_id"], "conversation_id": cid}
    if since:
        q["created_at"] = {"$gt": since}
    msgs = await db.chat_messages.find(q, {"_id": 0}).sort("created_at", 1).to_list(1000)
    if not since:
        await db.chat_conversations.update_one(
            {"id": cid}, {"$set": {"unread_count_staff": 0}},
        )
    return msgs


@router.post("/chat/conversations/{cid}/mark-unread")
async def staff_mark_unread(cid: str,
                              user: dict = Depends(require_roles(*_STAFF_ROLES))):
    """Iter 215 — flip the staff-side unread flag back on so a
    conversation the operator opened by mistake (or wants to come back
    to later) reappears in the "Unread" filter and re-arms the bell.
    We bump the counter by max(1, prev+1) so a "recently read" convo
    can be re-nagged without needing an actual new inbound message."""
    conv = await db.chat_conversations.find_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"_id": 0, "id": 1, "unread_count_staff": 1},
    )
    if not conv:
        raise HTTPException(404, "Not found")
    curr = int(conv.get("unread_count_staff") or 0)
    new  = max(1, curr + 1)
    await db.chat_conversations.update_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"$set": {"unread_count_staff": new,
                    "staff_marked_unread_at": now_iso(),
                    "staff_marked_unread_by": user["id"]}},
    )
    await audit(user["tenant_id"], user["id"], "chat.mark_unread", cid,
                 meta={"from": curr, "to": new})
    return {"success": True, "unread_count_staff": new}


@router.post("/chat/conversations/{cid}/messages")
async def staff_send_message(cid: str, body: StaffChatSend,
                              user: dict = Depends(require_roles(*_STAFF_ROLES))):
    conv = await db.chat_conversations.find_one(
        {"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not conv:
        raise HTTPException(404, "Not found")
    # Staff replying auto-promotes to "human" and self-assigns.
    await db.chat_conversations.update_one(
        {"id": cid},
        {"$set": {"status": "human",
                   "assigned_staff_id": user["id"],
                   "assigned_staff_name": user.get("name") or user.get("email")}},
    )
    msg = await _post_message(
        conv, sender="staff", sender_id=user["id"],
        sender_name=user.get("name") or user.get("email") or "Rescigo",
        text=body.text,
    )
    await audit(user["tenant_id"], user["id"], "chat.reply", cid,
                 meta={"len": len(body.text)})
    return {"success": True, "message": msg}


class StaffChatStart(BaseModel):
    customer_id: str = Field(min_length=1)
    text: str = Field(min_length=1, max_length=2000)


@router.post("/chat/conversations/start")
async def staff_start_conversation(body: StaffChatStart,
                                   user: dict = Depends(require_roles(*_STAFF_ROLES))):
    """Iter 265 — staff opens (or reuses) a customer's chat and sends the first message."""
    tid = user["tenant_id"]
    cust = await db.customers.find_one({"id": body.customer_id, "tenant_id": tid},
                                       {"_id": 0, "id": 1, "name": 1, "phone": 1, "tenant_id": 1})
    if not cust:
        raise HTTPException(404, "Customer not found")
    conv = await _get_or_create_conversation(tid, cust)
    name = user.get("name") or user.get("email") or "Rescigo"
    await db.chat_conversations.update_one(
        {"id": conv["id"]},
        {"$set": {"status": "human", "assigned_staff_id": user["id"], "assigned_staff_name": name,
                  "started_by_staff": True}})
    msg = await _post_message(conv, sender="staff", sender_id=user["id"], sender_name=name, text=body.text)
    await audit(tid, user["id"], "chat.start", conv["id"], meta={"customer_id": cust["id"]})
    conv = await db.chat_conversations.find_one({"id": conv["id"]}, {"_id": 0})
    return {"success": True, "conversation": conv, "message": msg}



@router.post("/chat/conversations/{cid}/close")
async def close_conversation(cid: str,
                              user: dict = Depends(require_roles(*_STAFF_ROLES))):
    await db.chat_conversations.update_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"$set": {"status": "closed", "closed_at": now_iso()}},
    )
    return {"success": True}


# ────────────────── Iter 139 · Chat AI reply suggester + auto-mode ──────────────────
class AiSuggestIn(BaseModel):
    hint: Optional[str] = Field(default=None, max_length=500)


@router.post("/chat/conversations/{cid}/ai-suggest")
async def chat_ai_suggest(cid: str, body: AiSuggestIn = None,
                            user: dict = Depends(require_roles(*_STAFF_ROLES))):
    """Return a Gemini-generated English reply suggestion for the given
    conversation, based on the last ~12 messages + customer context.
    Never writes the message — the staff copy-edits and sends manually."""
    from chat_ai_service import suggest_reply
    tid = user["tenant_id"]
    conv = await db.chat_conversations.find_one(
        {"id": cid, "tenant_id": tid}, {"_id": 0, "id": 1},
    )
    if not conv:
        raise HTTPException(404, "Not found")
    hint = (body or AiSuggestIn()).hint
    text = await suggest_reply(cid, tid, hint=hint)
    if not text:
        raise HTTPException(503, "AI service unavailable — try again shortly")
    await audit(tid, user["id"], "chat.ai_suggest", cid,
                 meta={"len": len(text)})
    return {"reply": text}


class AutoAiToggleIn(BaseModel):
    enabled: bool


@router.put("/chat/conversations/{cid}/auto-ai")
async def toggle_auto_ai(cid: str, body: AutoAiToggleIn,
                          user: dict = Depends(require_roles(*_STAFF_ROLES))):
    """Per-conversation Auto-AI switch. When enabled, incoming customer
    messages get an AI reply automatically without waiting for a
    human."""
    tid = user["tenant_id"]
    result = await db.chat_conversations.update_one(
        {"id": cid, "tenant_id": tid},
        {"$set": {"auto_ai_enabled": bool(body.enabled),
                   "auto_ai_updated_by": user["id"],
                   "auto_ai_updated_at": now_iso()}},
    )
    if not result.matched_count:
        raise HTTPException(404, "Not found")
    await audit(tid, user["id"], "chat.auto_ai.toggle", cid,
                 meta={"enabled": bool(body.enabled)})
    return {"enabled": bool(body.enabled)}


# ─────────────────── Iter 140 · Chat AI Knowledge Base ───────────────────
_MAX_KB_ENTRIES = 200


class KnowledgeIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    body: str = Field(..., min_length=1, max_length=4000)
    tags: List[str] = Field(default_factory=list)
    active: bool = True


@router.get("/chat-ai/knowledge")
async def list_knowledge(user: dict = Depends(require_roles(*_STAFF_ROLES))):
    rows = await db.chat_ai_knowledge.find(
        {"tenant_id": user["tenant_id"]}, {"_id": 0},
    ).sort("updated_at", -1).to_list(500)
    return rows


@router.post("/chat-ai/knowledge")
async def create_knowledge(body: KnowledgeIn,
                            user: dict = Depends(require_roles(
                                ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    tid = user["tenant_id"]
    total = await db.chat_ai_knowledge.count_documents({"tenant_id": tid})
    if total >= _MAX_KB_ENTRIES:
        raise HTTPException(400, f"Knowledge base is full ({_MAX_KB_ENTRIES} entries).")
    doc = {
        "id": str(uuid.uuid4()), "tenant_id": tid,
        "title": body.title.strip(),
        "body": body.body.strip(),
        "tags": [t.strip() for t in body.tags if t.strip()],
        "active": bool(body.active),
        "created_at": now_iso(), "updated_at": now_iso(),
        "created_by": user["id"],
    }
    await db.chat_ai_knowledge.insert_one(doc)
    await audit(tid, user["id"], "chat.kb.create", doc["id"],
                 meta={"title": doc["title"]})
    doc.pop("_id", None)
    return doc


@router.put("/chat-ai/knowledge/{kid}")
async def update_knowledge(kid: str, body: KnowledgeIn,
                            user: dict = Depends(require_roles(
                                ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    tid = user["tenant_id"]
    patch = {
        "title": body.title.strip(),
        "body": body.body.strip(),
        "tags": [t.strip() for t in body.tags if t.strip()],
        "active": bool(body.active),
        "updated_at": now_iso(),
        "updated_by": user["id"],
    }
    r = await db.chat_ai_knowledge.update_one(
        {"id": kid, "tenant_id": tid}, {"$set": patch},
    )
    if not r.matched_count:
        raise HTTPException(404, "Not found")
    await audit(tid, user["id"], "chat.kb.update", kid)
    return {"success": True}


@router.delete("/chat-ai/knowledge/{kid}")
async def delete_knowledge(kid: str,
                            user: dict = Depends(require_roles(
                                ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    tid = user["tenant_id"]
    r = await db.chat_ai_knowledge.delete_one({"id": kid, "tenant_id": tid})
    if not r.deleted_count:
        raise HTTPException(404, "Not found")
    await audit(tid, user["id"], "chat.kb.delete", kid)
    return {"success": True}


# ═════════════════════════════════════════════════════════════════
# Iter 148 · Master AI Knowledge Document
# ═════════════════════════════════════════════════════════════════
#
# In addition to the per-topic snippets in `chat_ai_knowledge`, admins
# can upload one BIG knowledge document (docx / pdf / txt / plain text)
# per tenant that is injected into the AI prompt on every reply.
#
# This is the pragmatic path — no chunking, no vector store; the doc
# is expected to be a few thousand words at most (conversation flow,
# tone rules, canned responses).
#
# Collection: `chat_ai_master_kb` — single doc per tenant.

MASTER_KB_MAX_CHARS = 60_000    # ~15k tokens · comfortable for Gemini


class MasterKbSaveIn(BaseModel):
    content: str = Field(default="", max_length=MASTER_KB_MAX_CHARS + 1)
    title: Optional[str] = Field(default=None, max_length=200)


def _clip_content(text: str) -> str:
    s = (text or "").strip()
    if len(s) > MASTER_KB_MAX_CHARS:
        s = s[:MASTER_KB_MAX_CHARS] + "\n\n… [truncated]"
    return s


@router.get("/chat-ai/master-kb")
async def get_master_kb(
    user: dict = Depends(require_roles(*_STAFF_ROLES)),
):
    tid = user["tenant_id"]
    doc = await db.chat_ai_master_kb.find_one({"tenant_id": tid}, {"_id": 0})
    if not doc:
        return {"title": None, "content": "", "updated_at": None,
                 "updated_by_name": None, "source_file": None,
                 "size_chars": 0, "max_chars": MASTER_KB_MAX_CHARS}
    return {
        "title": doc.get("title"),
        "content": doc.get("content") or "",
        "updated_at": doc.get("updated_at"),
        "updated_by_name": doc.get("updated_by_name"),
        "source_file": doc.get("source_file"),
        "size_chars": len(doc.get("content") or ""),
        "max_chars": MASTER_KB_MAX_CHARS,
    }


@router.put("/chat-ai/master-kb")
async def save_master_kb(
    body: MasterKbSaveIn,
    user: dict = Depends(require_roles(
        ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)),
):
    tid = user["tenant_id"]
    content = _clip_content(body.content)
    now = now_iso()
    await db.chat_ai_master_kb.update_one(
        {"tenant_id": tid},
        {"$set": {
            "content": content,
            "title": (body.title or "").strip() or None,
            "updated_at": now,
            "updated_by": user["id"],
            "updated_by_name": user.get("name") or user.get("email"),
        }},
        upsert=True,
    )
    await audit(tid, user["id"], "chat.master_kb.save", "",
                meta={"chars": len(content)})
    return {"success": True, "size_chars": len(content),
             "updated_at": now}


@router.post("/chat-ai/master-kb/upload")
async def upload_master_kb(
    request: Request,
    user: dict = Depends(require_roles(
        ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)),
):
    """Upload a .docx / .pdf / .txt file, extract plain text and save
    as the new master KB. Preserves existing `title` if none provided."""
    from fastapi import UploadFile
    form = await request.form()
    upload: UploadFile = form.get("file")  # type: ignore
    if upload is None or not upload.filename:
        raise HTTPException(400, "file field is required")
    filename = upload.filename
    ext = (filename.rsplit(".", 1)[-1] or "").lower()
    raw = await upload.read()
    if len(raw) > 8 * 1024 * 1024:
        raise HTTPException(400, "File exceeds 8 MB limit")

    text = ""
    if ext in ("txt", "md", "markdown"):
        text = raw.decode("utf-8", errors="ignore")
    elif ext == "docx":
        try:
            from docx import Document
            import io as _io
            doc = Document(_io.BytesIO(raw))
            text = "\n".join(p.text for p in doc.paragraphs)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"Unable to read .docx — {e}")
    elif ext == "pdf":
        try:
            import io as _io
            from pypdf import PdfReader
            reader = PdfReader(_io.BytesIO(raw))
            text = "\n".join((p.extract_text() or "") for p in reader.pages)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"Unable to read .pdf — {e}")
    else:
        raise HTTPException(400,
            f"Unsupported file type '.{ext}'. Use .docx, .pdf or .txt.")

    text = _clip_content(text)
    if not text.strip():
        raise HTTPException(400, "No readable text found in the file")

    tid = user["tenant_id"]
    now = now_iso()
    existing = await db.chat_ai_master_kb.find_one(
        {"tenant_id": tid}, {"_id": 0, "title": 1})
    title = (form.get("title") or "").strip() or \
             (existing or {}).get("title") or \
             filename.rsplit(".", 1)[0]
    await db.chat_ai_master_kb.update_one(
        {"tenant_id": tid},
        {"$set": {
            "content": text,
            "title": title,
            "source_file": filename,
            "updated_at": now,
            "updated_by": user["id"],
            "updated_by_name": user.get("name") or user.get("email"),
        }},
        upsert=True,
    )
    await audit(tid, user["id"], "chat.master_kb.upload", filename,
                meta={"chars": len(text)})
    return {"success": True, "title": title, "source_file": filename,
             "size_chars": len(text), "updated_at": now}


@router.delete("/chat-ai/master-kb")
async def clear_master_kb(
    user: dict = Depends(require_roles(
        ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)),
):
    tid = user["tenant_id"]
    await db.chat_ai_master_kb.delete_one({"tenant_id": tid})
    await audit(tid, user["id"], "chat.master_kb.clear", "")
    return {"success": True}



# ─────────────────── Iter 140 · Sensitive-term blocklist ───────────────────
class BlockedTermIn(BaseModel):
    term: str = Field(..., min_length=1, max_length=120)
    note: Optional[str] = Field(default=None, max_length=300)
    active: bool = True


@router.get("/chat-ai/blocked-terms")
async def list_blocked_terms(user: dict = Depends(require_roles(*_STAFF_ROLES))):
    rows = await db.chat_ai_blocked_terms.find(
        {"tenant_id": user["tenant_id"]}, {"_id": 0},
    ).sort("created_at", -1).to_list(500)
    return rows


@router.post("/chat-ai/blocked-terms")
async def add_blocked_term(body: BlockedTermIn,
                            user: dict = Depends(require_roles(
                                ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    tid = user["tenant_id"]
    term = body.term.strip()
    if not term:
        raise HTTPException(400, "term required")
    existing = await db.chat_ai_blocked_terms.find_one(
        {"tenant_id": tid, "term": term}, {"_id": 0, "id": 1},
    )
    if existing:
        raise HTTPException(400, "Term already exists")
    doc = {
        "id": str(uuid.uuid4()), "tenant_id": tid,
        "term": term, "note": (body.note or "").strip() or None,
        "active": bool(body.active),
        "created_at": now_iso(), "created_by": user["id"],
    }
    await db.chat_ai_blocked_terms.insert_one(doc)
    await audit(tid, user["id"], "chat.blocklist.add", doc["id"],
                 meta={"term": term})
    doc.pop("_id", None)
    return doc


@router.delete("/chat-ai/blocked-terms/{tid_id}")
async def remove_blocked_term(tid_id: str,
                                user: dict = Depends(require_roles(
                                    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    tid = user["tenant_id"]
    r = await db.chat_ai_blocked_terms.delete_one(
        {"id": tid_id, "tenant_id": tid},
    )
    if not r.deleted_count:
        raise HTTPException(404, "Not found")
    await audit(tid, user["id"], "chat.blocklist.delete", tid_id)
    return {"success": True}


# ─────────────────── Iter 140 · Safety events ───────────────────
@router.get("/chat-ai/safety-events")
async def list_safety_events(limit: int = 20,
                              user: dict = Depends(require_roles(*_STAFF_ROLES))):
    rows = await db.chat_ai_safety_events.find(
        {"tenant_id": user["tenant_id"]}, {"_id": 0},
    ).sort("created_at", -1).to_list(max(1, min(limit, 200)))
    return rows


@router.get("/chat/stats")
async def chat_stats(user: dict = Depends(get_current_user)):
    """Report tile — quick KPIs for a Chat inbox banner."""
    tid = user["tenant_id"]
    now = _utc()
    since_24h = _iso(now - timedelta(hours=24))
    since_7d  = _iso(now - timedelta(days=7))
    total_conv    = await db.chat_conversations.count_documents({"tenant_id": tid})
    open_pending  = await db.chat_conversations.count_documents({"tenant_id": tid, "status": "pending"})
    open_human    = await db.chat_conversations.count_documents({"tenant_id": tid, "status": "human"})
    msgs_24h      = await db.chat_messages.count_documents({"tenant_id": tid, "created_at": {"$gte": since_24h}})
    msgs_7d       = await db.chat_messages.count_documents({"tenant_id": tid, "created_at": {"$gte": since_7d}})
    return {"total_conversations": total_conv,
            "pending": open_pending, "human": open_human,
            "messages_24h": msgs_24h, "messages_7d": msgs_7d}


# ============================================================
# ================    EXPORT / DOWNLOAD    ===================
# ============================================================
@router.get("/chat/conversations/{cid}/export")
async def export_conversation(cid: str, format: str = Query("csv", pattern="^(csv|txt)$"),
                                user: dict = Depends(get_current_user)):
    conv = await db.chat_conversations.find_one(
        {"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not conv:
        raise HTTPException(404, "Not found")
    msgs = await db.chat_messages.find(
        {"tenant_id": user["tenant_id"], "conversation_id": cid}, {"_id": 0},
    ).sort("created_at", 1).to_list(5000)
    fname = f'chat_{conv.get("customer_name","cust").replace(" ","_")}_{cid[:8]}'
    if format == "txt":
        lines = [f"Rescigo Chat · {conv.get('customer_name')} ({conv.get('customer_phone')})",
                  f"Conversation ID: {cid}",
                  f"Exported: {now_iso()[:19]}", "", "-" * 60, ""]
        for m in msgs:
            lines.append(f"[{m['created_at'][:19]}] {m['sender_name']} ({m['sender']}): {m['text']}")
        buf = io.BytesIO(("\n".join(lines)).encode("utf-8"))
        return StreamingResponse(iter([buf.getvalue()]), media_type="text/plain",
            headers={"Content-Disposition": f'attachment; filename="{fname}.txt"'})
    # CSV
    csv_buf = io.StringIO()
    w = SafeCsvWriter(csv_buf)
    w.writerow(["Timestamp", "Sender", "Sender Type", "Message"])
    for m in msgs:
        w.writerow([m["created_at"][:19], m["sender_name"], m["sender"], m["text"]])
    return StreamingResponse(iter([csv_buf.getvalue()]), media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}.csv"'})


@router.get("/chat/report")
async def chat_report(date_from: Optional[str] = None, date_to: Optional[str] = None,
                        format: str = Query("csv", pattern="^csv$"),
                        user: dict = Depends(get_current_user)):
    """Cross-conversation report — one row per conversation."""
    tid = user["tenant_id"]
    q = {"tenant_id": tid}
    if date_from or date_to:
        rng: dict = {}
        if date_from: rng["$gte"] = date_from
        if date_to:   rng["$lte"] = f"{date_to}T23:59:59+00:00"
        q["created_at"] = rng
    convs = await db.chat_conversations.find(q, {"_id": 0}).sort("created_at", -1).to_list(5000)
    buf = io.StringIO()
    w = SafeCsvWriter(buf)
    w.writerow(["Conversation ID", "Customer", "Phone", "Status", "Assigned Staff",
                "Started", "Last Msg", "Msgs (customer)", "Msgs (bot)", "Msgs (staff)"])
    for c in convs:
        counts = await db.chat_messages.aggregate([
            {"$match": {"tenant_id": tid, "conversation_id": c["id"]}},
            {"$group": {"_id": "$sender", "n": {"$sum": 1}}},
        ]).to_list(10)
        n = {r["_id"]: r["n"] for r in counts}
        w.writerow([c["id"], c.get("customer_name",""), c.get("customer_phone",""),
                     c.get("status",""), c.get("assigned_staff_name",""),
                     c.get("created_at","")[:19], c.get("last_message_at","")[:19],
                     n.get("customer",0), n.get("bot",0), n.get("staff",0)])
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="chat_report.csv"'})


# ============================================================
# ==============    CHAT-BOT SETTINGS APIs    ================
# ============================================================
class BotTrigger(BaseModel):
    keywords: List[str]
    reply: str


class BotSettingsIn(BaseModel):
    bot_name: Optional[str] = None
    greeting: Optional[str] = None
    office_start: Optional[str] = None
    office_end: Optional[str] = None
    office_tz_offset_min: Optional[int] = None
    off_hours_message: Optional[str] = None
    escalation_message: Optional[str] = None
    fallback: Optional[str] = None
    retention_days: Optional[int] = None
    retention_notice: Optional[str] = None
    triggers: Optional[List[BotTrigger]] = None
    # Iter 92 — public marketing-site chat
    public_chat_enabled: Optional[bool] = None
    public_greeting: Optional[str] = None
    public_register_url: Optional[str] = None
    public_register_cta: Optional[str] = None
    # Iter 139 — Chat AI reply suggester + auto-mode
    auto_ai_off_hours_enabled: Optional[bool] = None
    auto_ai_off_hours_start: Optional[str] = None      # "HH:MM"
    auto_ai_off_hours_end: Optional[str] = None        # "HH:MM"
    auto_ai_off_hours_tz_offset_min: Optional[int] = None
    auto_ai_show_as_ai: Optional[bool] = None
    # Iter 140 — Chat AI knowledge / investigate mode / registered gate
    auto_ai_registered_only: Optional[bool] = None
    auto_ai_investigate_mode: Optional[bool] = None


@router.get("/chat-bot/settings")
async def get_bot_settings(user: dict = Depends(require_roles(*_STAFF_ROLES))):
    return await _get_settings(user["tenant_id"])


@router.put("/chat-bot/settings")
async def update_bot_settings(body: BotSettingsIn,
                                user: dict = Depends(require_roles(*_BOT_ADMIN_ROLES))):
    tid = user["tenant_id"]
    existing = await _get_settings(tid)
    payload = {k: v for k, v in body.model_dump().items() if v is not None}
    if "triggers" in payload:
        payload["triggers"] = [t if isinstance(t, dict) else t.model_dump()
                                for t in payload["triggers"]]
    await db.chat_bot_settings.update_one(
        {"id": existing["id"]},
        {"$set": {**payload, "updated_at": now_iso(),
                   "updated_by": user["id"]}},
    )
    await audit(tid, user["id"], "chat_bot.settings.update", existing["id"])
    return await _get_settings(tid)


# ============================================================
# ==================    TTL bootstrap    =====================
# ============================================================
async def ensure_chat_indexes():
    """Called from server.py startup — creates TTL indexes so Mongo
    auto-purges messages + conversations after 30 days."""
    try:
        await db.chat_messages.create_index("expire_at", expireAfterSeconds=0)
        await db.chat_conversations.create_index("expire_at", expireAfterSeconds=0)
        await db.chat_messages.create_index([("conversation_id", 1), ("created_at", 1)])
        await db.chat_conversations.create_index([("tenant_id", 1), ("last_message_at", -1)])
    except Exception as e:
        # Non-fatal — Mongo will retry on next startup
        print(f"[chat] ensure_chat_indexes error: {e}")


# ============================================================
# =============    PUBLIC-SITE (GUEST) CHAT   ================
# ============================================================
# Stateless. Same rule-based Rigo trigger table, no DB writes.
# Frontend widget calls these two endpoints unauthenticated.

def _pick_public_tenant_settings() -> Optional[dict]:
    """Public site is a single-tenant landing page (rescigo.in). We look
    up the *first* tenant's chat settings. If you ever go multi-tenant
    on the marketing site, gate this behind a hostname → tenant map."""
    # Cached at module level would be nice but chat_bot_settings gets
    # mutated live from the admin UI. Fresh read on each call is fine —
    # the widget only calls /config on mount + /ask per message.
    return None  # sentinel — actual fetch is async in the endpoint


class PublicAskIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


@router.get("/public/chat/config")
async def public_chat_config():
    """Public widget bootstraps from here. Returns whether guest chat
    is enabled and the branding strings to render."""
    cfg = await db.chat_bot_settings.find_one({}, {"_id": 0})
    if not cfg:
        # No tenant has configured chat yet — widget stays hidden.
        return {"enabled": False}
    # Fill defaults for any missing keys (forward compat)
    for k, v in _DEFAULT_BOT_SETTINGS.items():
        cfg.setdefault(k, v)
    if not cfg.get("public_chat_enabled", True):
        return {"enabled": False}
    return {
        "enabled": True,
        "bot_name": cfg.get("bot_name", DEFAULT_BOT_NAME),
        "greeting": cfg.get("public_greeting"),
        "register_url": cfg.get("public_register_url", "/register"),
        "register_cta": cfg.get("public_register_cta", "Register"),
        "office_start": cfg.get("office_start"),
        "office_end":   cfg.get("office_end"),
        "in_office_hours": _is_office_hours(cfg),
    }


@router.post("/public/chat/ask")
async def public_chat_ask(body: PublicAskIn):
    """Stateless bot Q&A for guest visitors. Returns
    `{reply, escalate}`. When the customer types 'human' or the bot
    can't answer, we set `escalate=True` so the widget can prompt
    them to register / login."""
    cfg = await db.chat_bot_settings.find_one({}, {"_id": 0})
    if not cfg:
        return {"reply": "Chat is temporarily disabled — please email us.",
                "escalate": True}
    for k, v in _DEFAULT_BOT_SETTINGS.items():
        cfg.setdefault(k, v)
    if not cfg.get("public_chat_enabled", True):
        raise HTTPException(403, "Public chat is disabled")
    reply = _match_trigger(cfg, body.text)
    if reply == "__ESCALATE__":
        register_url = cfg.get("public_register_url", "/register")
        return {"reply": (
            "To chat live with our office team, please register first — "
            f"you'll get a login and can then reach us anytime. "
            f"Open the Register page: {register_url}"
        ), "escalate": True}
    if reply:
        return {"reply": reply, "escalate": False}
    if not _is_office_hours(cfg):
        return {"reply": cfg.get("off_hours_message"), "escalate": False}
    return {"reply": cfg.get("fallback"), "escalate": False}



# ============================================================
# =========  PUBLIC CHAT · STATE MACHINE (Iter 93)  ==========
# ============================================================
# Powers the multi-step widget: Guest → New/Existing branch → OTP →
# free-form "Ask Rigo" or human handoff. Guest human handoff creates
# an anonymous conversation in the CRM inbox (customer_id=None).

VISITOR_TOKEN_DAYS = 1


def _normalize_phone(p: str) -> str:
    import re as _re
    digits = _re.sub(r"\D", "", p or "")
    return digits[-10:] if len(digits) >= 10 else digits


def _phone_query(tid: str, phone: str) -> dict:
    """Match a customer by phone regardless of stored format."""
    import re as _re
    digits = _normalize_phone(phone)
    if not digits or len(digits) < 7:
        return {"tenant_id": tid, "phone": phone}
    pattern = r".*" + r"\D*".join(digits) + r"$"
    return {"tenant_id": tid, "phone": {"$regex": pattern}}


def _create_visitor_token(conv_id: str, tid: str, phone: str) -> str:
    payload = {
        "sub": conv_id,
        "phone": phone,
        "tenant_id": tid,
        "type": "chat_visitor",
        "exp": datetime.now(timezone.utc) + timedelta(days=VISITOR_TOKEN_DAYS),
    }
    return _jwt.encode(payload, _jwt_secret(), algorithm="HS256")


def _decode_visitor_token(token: str) -> Optional[dict]:
    try:
        payload = _jwt.decode(token, _jwt_secret(), algorithms=["HS256"])
        if payload.get("type") != "chat_visitor":
            return None
        return payload
    except Exception:
        return None


# ---------- Models ----------
class PubOtpSend(BaseModel):
    phone: str = Field(min_length=6, max_length=20)
    purpose: str = "chat"  # 'chat_new' | 'chat_existing'


class PubOtpVerify(BaseModel):
    phone: str
    otp: str
    purpose: str = "chat"


class PubHandoffIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    phone: str = Field(min_length=6, max_length=20)
    email: Optional[str] = None
    topic: Optional[str] = None      # 'new_service' | 'support' | 'billing' | 'other'
    initial_message: Optional[str] = None
    lsgd_hint: Optional[str] = None  # customer-typed pincode / area
    is_existing: bool = False
    existing_customer_id: Optional[str] = None


class PubVisitorSend(BaseModel):
    session_token: str
    text: str = Field(min_length=1, max_length=2000)


class PubRatingIn(BaseModel):
    session_token: str
    rating: int = Field(ge=1, le=5)
    feedback: Optional[str] = None


# ---------- Endpoints ----------
@router.post("/public/chat/otp/send")
async def public_chat_otp_send(body: PubOtpSend, request: Request):
    """Chat-widget OTP dispatch. Works for BOTH new and existing phones —
    unlike `/public/customer/login/otp` which 404s on unknown numbers.
    Returns `is_existing` so the widget can branch."""
    tid = _default_tenant(request)
    customer = await db.customers.find_one(_phone_query(tid, body.phone), {"_id": 0})
    otp = "".join(str(_secrets_mod.randbelow(10)) for _ in range(6))
    canonical = customer["phone"] if customer else body.phone
    await db.otps.update_one(
        {"tenant_id": tid, "phone": canonical, "purpose": "chat"},
        {"$set": {"tenant_id": tid, "phone": canonical, "otp": otp,
                  "purpose": "chat", "created_at": now_iso()}},
        upsert=True,
    )
    from sms_gateway import deliver_otp
    return {
        "sent": True,
        **await deliver_otp(tid, canonical, otp, "chat", (customer or {}).get("email")),
        "is_existing": bool(customer),
        "customer_name": customer.get("name") if customer else None,
    }


@router.post("/public/chat/otp/verify")
async def public_chat_otp_verify(body: PubOtpVerify, request: Request):
    tid = _default_tenant(request)
    customer = await db.customers.find_one(_phone_query(tid, body.phone), {"_id": 0})
    canonical = customer["phone"] if customer else body.phone
    doc = await db.otps.find_one(
        {"tenant_id": tid, "phone": canonical, "purpose": "chat"}, {"_id": 0},
    )
    if not doc or doc.get("otp") != body.otp:
        raise HTTPException(400, "Invalid OTP")
    await db.otps.delete_one({"tenant_id": tid, "phone": canonical, "purpose": "chat"})
    out = {"ok": True, "is_existing": bool(customer)}
    if customer:
        out["customer"] = {
            "id": customer["id"],
            "name": customer.get("name"),
            "phone": customer.get("phone"),
            "customer_code": customer.get("customer_code"),
        }
    return out


@router.post("/public/chat/handoff")
async def public_chat_handoff(body: PubHandoffIn, request: Request):
    """Creates an anonymous CRM conversation from the widget so an office
    agent can pick it up. Returns a short-lived visitor JWT the widget
    uses to send/poll messages.

    Iter 94 — if an OPEN (pending / human / bot) conversation already
    exists for this phone in the same tenant, reuse it instead of
    creating a new one. Prevents the CRM inbox from bloating with
    duplicate rows when the same visitor reopens the widget."""
    tid = _default_tenant(request)
    cfg = await _get_settings(tid)
    if not cfg.get("public_chat_enabled", True):
        raise HTTPException(403, "Public chat is disabled")

    # --- Reuse-if-open lookup by phone (case-insensitive on last-10 digits)
    digits10 = _normalize_phone(body.phone)
    existing = None
    if digits10 and len(digits10) >= 7:
        import re as _re
        pattern = r".*" + r"\D*".join(digits10) + r"$"
        existing = await db.chat_conversations.find_one(
            {"tenant_id": tid,
             "customer_phone": {"$regex": pattern},
             "status": {"$in": ["pending", "human", "bot"]}},
            {"_id": 0},
            sort=[("last_message_at", -1)],
        )

    now = _utc()
    if existing:
        conv_id = existing["id"]
        conv = existing
        # Refresh identity if the visitor typed richer details this time.
        patch = {"expire_at": _expire_at(), "last_message_at": _iso(now)}
        if body.name and not (existing.get("customer_name") or "").strip():
            patch["customer_name"] = body.name.strip()
        if body.email and not existing.get("customer_email"):
            patch["customer_email"] = body.email.strip()
        if body.topic and not existing.get("topic"):
            patch["topic"] = body.topic
        if body.existing_customer_id and not existing.get("customer_id"):
            patch["customer_id"] = body.existing_customer_id
            patch["is_existing"] = True
        if patch:
            await db.chat_conversations.update_one({"id": conv_id}, {"$set": patch})
        # System note: visitor re-engaged
        await _post_message(
            conv, sender="system", sender_id="rigo", sender_name="Rigo",
            text=f"↻ Visitor reconnected via chat widget · {body.name.strip() or 'unknown'}",
            kind="system",
        )
    else:
        conv_id = new_id()
        conv = {
            "id": conv_id,
            "tenant_id": tid,
            "customer_id": body.existing_customer_id,
            "customer_name": body.name.strip(),
            "customer_phone": body.phone.strip(),
            "customer_email": (body.email or "").strip() or None,
            "topic": body.topic,
            "lsgd_hint": body.lsgd_hint,
            "is_public_visitor": True,
            "is_existing": bool(body.is_existing),
            "status": "pending",
            "assigned_staff_id": None,
            "last_message_at": _iso(now),
            "last_message_preview": (body.initial_message or "")[:160],
            "unread_count_customer": 0,
            "unread_count_staff": 1,
            "created_at": _iso(now),
            "expire_at": _expire_at(),
            "source": "public_widget",
        }
        await db.chat_conversations.insert_one(conv)
        conv.pop("_id", None)

        intro_bits = [f"👋 Visitor: {body.name.strip()}", f"📞 {body.phone.strip()}"]
        if body.email:
            intro_bits.append(f"✉ {body.email}")
        if body.topic:
            intro_bits.append(f"Topic: {body.topic}")
        if body.lsgd_hint:
            intro_bits.append(f"Area: {body.lsgd_hint}")
        if body.is_existing:
            intro_bits.append("(Existing customer — verified via OTP)")
        else:
            intro_bits.append("(New enquiry — verified via OTP)")
        await _post_message(
            conv, sender="system", sender_id="rigo", sender_name="Rigo",
            text=" · ".join(intro_bits), kind="system",
        )

    # Visitor's opening message
    if body.initial_message and body.initial_message.strip():
        await _post_message(
            conv, sender="customer",
            sender_id=body.existing_customer_id or "visitor",
            sender_name=body.name.strip() or "Visitor",
            text=body.initial_message.strip(),
        )

    # Bot ack — sets expectation (only when brand-new conversation)
    if not existing:
        ack = (
            "Thanks! Our team has been notified and will join within a few minutes. "
            "Feel free to add more details in the meantime."
            if _is_office_hours(cfg)
            else cfg.get("off_hours_message") or
            "Our office is currently closed. We'll respond first thing in the morning."
        )
        await _post_bot_message(conv, ack, cfg)

    # Iter 95 — auto-save NEW visitors as CRM leads so nothing slips through
    # the cracks. Existing customers skip this (they already exist in db).
    lead_id = None
    if not existing and not body.is_existing:
        lead_doc = await _auto_create_lead_from_chat(tid, conv, body)
        if lead_doc:
            lead_id = lead_doc["id"]
            await db.chat_conversations.update_one(
                {"id": conv_id}, {"$set": {"lead_id": lead_id}},
            )
            await _post_message(
                conv, sender="system", sender_id="rigo", sender_name="Rigo",
                text=f"📇 Saved as CRM lead ({lead_id[:8]}…) · source=chat_widget",
                kind="system",
            )

    token = _create_visitor_token(conv_id, tid, body.phone.strip())
    return {
        "session_token": token,
        "conversation_id": conv_id,
        "status": conv.get("status", "pending"),
        "in_office_hours": _is_office_hours(cfg),
        "reused": bool(existing),
        "lead_id": lead_id or existing and existing.get("lead_id"),
    }


async def _auto_create_lead_from_chat(tid: str, conv: dict, body) -> Optional[dict]:
    """Create a CRM lead from a public-widget handoff.
    Idempotent by (tenant_id, phone) — won't duplicate an existing lead."""
    phone = (body.phone or "").strip()
    if not phone:
        return None
    # If the same phone already has a lead, just link the conv to it.
    existing_lead = await db.leads.find_one(
        {"tenant_id": tid, "phone": phone}, {"_id": 0},
    )
    if existing_lead:
        return existing_lead
    doc = {
        "id": new_id(),
        "tenant_id": tid,
        "name": body.name.strip(),
        "phone": phone,
        "email": (body.email or "").strip() or None,
        "source": "chat_widget",
        "location": body.lsgd_hint or None,
        "notes": body.initial_message or f"Chat enquiry · Topic: {body.topic or 'general'}",
        "status": "new",
        "topic": body.topic,
        "chat_conversation_id": conv["id"],
        "assigned_to": None,
        "created_by": "public_widget",
        "created_at": now_iso(),
        "next_followup_date": None,
    }
    await db.leads.insert_one(doc)
    doc.pop("_id", None)
    return doc


def _visitor_conv_or_401(token: str) -> tuple:
    payload = _decode_visitor_token(token or "")
    if not payload:
        raise HTTPException(401, "Session expired — please start a new chat")
    return payload["sub"], payload["tenant_id"]


@router.get("/public/chat/session")
async def public_chat_session_state(session_token: str):
    """Poll endpoint — returns conversation status + assigned staff so the
    widget can transition between 'queued' and 'live' states."""
    conv_id, tid = _visitor_conv_or_401(session_token)
    conv = await db.chat_conversations.find_one(
        {"id": conv_id, "tenant_id": tid}, {"_id": 0},
    )
    if not conv:
        raise HTTPException(404, "Conversation ended")
    cfg = await _get_settings(tid)
    # Compute queue position — count `pending` convs older than this one
    position = None
    if conv["status"] == "pending":
        position = await db.chat_conversations.count_documents({
            "tenant_id": tid,
            "status": "pending",
            "created_at": {"$lt": conv["created_at"]},
        })
        position = position + 1  # 1-indexed
    return {
        "status": conv["status"],
        "assigned_staff_name": conv.get("assigned_staff_name"),
        "queue_position": position,
        "in_office_hours": _is_office_hours(cfg),
        "conversation_id": conv["id"],
    }


@router.get("/public/chat/session/messages")
async def public_chat_session_messages(session_token: str, since: Optional[str] = None):
    conv_id, tid = _visitor_conv_or_401(session_token)
    q = {"tenant_id": tid, "conversation_id": conv_id}
    if since:
        q["created_at"] = {"$gt": since}
    msgs = await db.chat_messages.find(q, {"_id": 0}).sort("created_at", 1).to_list(500)
    if not since:
        await db.chat_conversations.update_one(
            {"id": conv_id}, {"$set": {"unread_count_customer": 0}},
        )
    return msgs


@router.post("/public/chat/session/messages")
async def public_chat_session_send(body: PubVisitorSend):
    conv_id, tid = _visitor_conv_or_401(body.session_token)
    conv = await db.chat_conversations.find_one(
        {"id": conv_id, "tenant_id": tid}, {"_id": 0},
    )
    if not conv:
        raise HTTPException(404, "Conversation ended")
    if conv.get("status") == "closed":
        raise HTTPException(400, "This chat has been closed")
    msg = await _post_message(
        conv, sender="customer",
        sender_id=conv.get("customer_id") or "visitor",
        sender_name=conv.get("customer_name") or "Visitor",
        text=body.text,
    )
    return {"success": True, "message": msg}


@router.post("/public/chat/session/rating")
async def public_chat_session_rating(body: PubRatingIn):
    conv_id, tid = _visitor_conv_or_401(body.session_token)
    await db.chat_conversations.update_one(
        {"id": conv_id, "tenant_id": tid},
        {"$set": {"visitor_rating": body.rating,
                  "visitor_feedback": (body.feedback or "").strip(),
                  "rating_at": now_iso()}},
    )
    # Auto-create a CRM ticket for poor ratings (≤2)
    if body.rating <= 2:
        conv = await db.chat_conversations.find_one(
            {"id": conv_id}, {"_id": 0},
        )
        if conv:
            await db.chat_conversations.update_one(
                {"id": conv_id},
                {"$set": {"needs_followup": True}},
            )
            await _post_message(
                conv, sender="system", sender_id="rigo", sender_name="Rigo",
                text=f"⚠ Low rating ({body.rating}/5): {body.feedback or 'no comment'}",
                kind="system",
            )
    return {"ok": True}


@router.post("/public/chat/session/close")
async def public_chat_session_close(session_token: str):
    """Visitor voluntarily leaves the chat."""
    conv_id, tid = _visitor_conv_or_401(session_token)
    await db.chat_conversations.update_one(
        {"id": conv_id, "tenant_id": tid},
        {"$set": {"status": "closed", "closed_at": now_iso(),
                  "closed_by": "visitor"}},
    )
    return {"ok": True}


# ============================================================
# ==========  ADMIN-BELL POLL ENDPOINT (Iter 93)  ============
# ============================================================
@router.get("/chat/notify-poll")
async def chat_notify_poll(user: dict = Depends(get_current_user)):
    """Lightweight endpoint the admin topbar polls every ~8s to know
    whether it should ring the bell. Returns aggregate unread counts."""
    tid = user["tenant_id"]
    pending = await db.chat_conversations.count_documents({
        "tenant_id": tid, "status": "pending",
    })
    human_unread = await db.chat_conversations.aggregate([
        {"$match": {"tenant_id": tid, "status": "human",
                    "unread_count_staff": {"$gt": 0}}},
        {"$group": {"_id": None, "n": {"$sum": "$unread_count_staff"}}},
    ]).to_list(1)
    human_unread_n = human_unread[0]["n"] if human_unread else 0
    latest = await db.chat_messages.find_one(
        {"tenant_id": tid, "sender": {"$in": ["customer"]}},
        {"_id": 0, "created_at": 1},
        sort=[("created_at", -1)],
    )
    return {
        "pending": pending,
        "unread_human": human_unread_n,
        "total_unread": pending + human_unread_n,
        "latest_customer_msg_at": (latest or {}).get("created_at"),
    }


# ============================================================
# =====  ITER 95 · FOLLOW-UP TASKS + LEAD FROM CHAT  =========
# ============================================================
_FOLLOW_ROLES = (
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR,
    ROLE_OFFICE, ROLE_OFFICE_NEW,
)


class ChatTaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: Optional[str] = None
    priority: str = "medium"          # low | medium | high
    due_date: Optional[str] = None    # ISO date
    assigned_to: Optional[str] = None # user id (defaults to caller)


class ChatLeadIn(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    location: Optional[str] = None
    topic: Optional[str] = None
    notes: Optional[str] = None
    assigned_to: Optional[str] = None


class LeadConvertIn(BaseModel):
    lsgd_id: Optional[str] = None
    lsgd_name: Optional[str] = None
    ward_no: Optional[str] = None
    customer_type: Optional[str] = "residential"
    primary_waste_types: Optional[List[str]] = None


@router.post("/chat/conversations/{cid}/tasks")
async def create_chat_followup_task(cid: str, body: ChatTaskIn,
                                     user: dict = Depends(require_roles(*_FOLLOW_ROLES))):
    """Create a follow-up task linked to this conversation + customer."""
    tid = user["tenant_id"]
    conv = await db.chat_conversations.find_one(
        {"id": cid, "tenant_id": tid}, {"_id": 0},
    )
    if not conv:
        raise HTTPException(404, "Conversation not found")
    if body.priority not in {"low", "medium", "high"}:
        raise HTTPException(400, "Invalid priority")

    assignee_id = body.assigned_to or user["id"]
    assignee = await db.users.find_one({"id": assignee_id, "tenant_id": tid}, {"_id": 0})
    assignee_name = (assignee or {}).get("name") or user.get("name") or "—"

    doc = {
        "id": new_id(),
        "tenant_id": tid,
        "title": body.title.strip(),
        "description": (body.description or "").strip(),
        "priority": body.priority,
        "due_date": body.due_date,
        "status": "open",
        "assigned_to": assignee_id,
        "assigned_to_name": assignee_name,
        "customer_id": conv.get("customer_id"),
        "customer_name": conv.get("customer_name"),
        "customer_phone": conv.get("customer_phone"),
        "chat_conversation_id": cid,
        "lead_id": conv.get("lead_id"),
        "created_by": user["id"],
        "created_by_name": user.get("name"),
        "created_at": now_iso(),
        "source": "chat",
    }
    await db.chat_followup_tasks.insert_one(doc)
    doc.pop("_id", None)

    await _post_message(
        conv, sender="system", sender_id="rigo", sender_name="Rigo",
        text=f"📌 Task created: \u201c{doc['title']}\u201d → {assignee_name} · {body.priority.upper()}"
             + (f" · due {body.due_date}" if body.due_date else ""),
        kind="system",
    )
    await audit(tid, user["id"], "chat.task.create", doc["id"])
    return doc


@router.get("/chat/conversations/{cid}/tasks")
async def list_chat_followup_tasks(cid: str,
                                    user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    tasks = await db.chat_followup_tasks.find(
        {"tenant_id": tid, "chat_conversation_id": cid}, {"_id": 0},
    ).sort("created_at", -1).to_list(500)
    return tasks


@router.post("/chat/followup-tasks/{task_id}/status")
async def update_chat_task_status(task_id: str, status: str,
                                    user: dict = Depends(require_roles(*_FOLLOW_ROLES))):
    if status not in {"open", "in_progress", "done", "cancelled"}:
        raise HTTPException(400, "Invalid status")
    r = await db.chat_followup_tasks.update_one(
        {"id": task_id, "tenant_id": user["tenant_id"]},
        {"$set": {"status": status, "updated_at": now_iso(),
                  "updated_by": user["id"]}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Task not found")
    return {"ok": True}


@router.post("/chat/conversations/{cid}/lead")
async def create_lead_from_chat(cid: str, body: ChatLeadIn,
                                 user: dict = Depends(require_roles(*_FOLLOW_ROLES))):
    """Idempotent: attach a lead to this conversation."""
    tid = user["tenant_id"]
    conv = await db.chat_conversations.find_one(
        {"id": cid, "tenant_id": tid}, {"_id": 0},
    )
    if not conv:
        raise HTTPException(404, "Conversation not found")
    if conv.get("lead_id"):
        lead = await db.leads.find_one(
            {"id": conv["lead_id"], "tenant_id": tid}, {"_id": 0},
        )
        if lead:
            return {"lead": lead, "already_linked": True}

    phone = (body.phone or conv.get("customer_phone") or "").strip()
    if not phone:
        raise HTTPException(400, "Phone is required to create a lead")

    existing = await db.leads.find_one(
        {"tenant_id": tid, "phone": phone}, {"_id": 0},
    )
    if existing:
        await db.chat_conversations.update_one(
            {"id": cid}, {"$set": {"lead_id": existing["id"]}},
        )
        return {"lead": existing, "already_linked": True}

    lead = {
        "id": new_id(),
        "tenant_id": tid,
        "name": (body.name or conv.get("customer_name") or "Chat lead").strip(),
        "phone": phone,
        "email": body.email or conv.get("customer_email"),
        "source": "chat_widget",
        "location": body.location or conv.get("lsgd_hint"),
        "notes": body.notes or f"Chat handoff · Topic: {body.topic or conv.get('topic') or 'general'}",
        "status": "new",
        "topic": body.topic or conv.get("topic"),
        "chat_conversation_id": cid,
        "assigned_to": body.assigned_to or conv.get("assigned_staff_id"),
        "created_by": user["id"],
        "created_at": now_iso(),
        "next_followup_date": None,
    }
    await db.leads.insert_one(lead)
    await db.chat_conversations.update_one(
        {"id": cid}, {"$set": {"lead_id": lead["id"]}},
    )
    lead.pop("_id", None)
    await _post_message(
        conv, sender="system", sender_id="rigo", sender_name="Rigo",
        text=f"📇 Lead created ({lead['id'][:8]}\u2026) · assigned to "
             f"{lead.get('assigned_to') or 'unassigned'}",
        kind="system",
    )
    await audit(tid, user["id"], "chat.lead.create", lead["id"])
    return {"lead": lead, "already_linked": False}


@router.post("/leads/{lead_id}/convert-to-customer")
async def convert_lead_to_customer(lead_id: str, body: LeadConvertIn,
                                     user: dict = Depends(require_roles(*_FOLLOW_ROLES))):
    """Turn a lead into a full customer while PRESERVING every existing
    chat conversation, follow-up task and lead-note linkage."""
    tid = user["tenant_id"]
    lead = await db.leads.find_one({"id": lead_id, "tenant_id": tid}, {"_id": 0})
    if not lead:
        raise HTTPException(404, "Lead not found")
    if lead.get("status") == "converted" and lead.get("converted_customer_id"):
        cust = await db.customers.find_one(
            {"id": lead["converted_customer_id"], "tenant_id": tid}, {"_id": 0},
        )
        if cust:
            return {"customer": cust, "already_converted": True}

    existing_cust = await db.customers.find_one(
        {"tenant_id": tid, "phone": lead.get("phone")}, {"_id": 0},
    )
    if existing_cust:
        customer = existing_cust
    else:
        customer = {
            "id": new_id(),
            "tenant_id": tid,
            "name": lead.get("name") or "Customer",
            "phone": lead.get("phone"),
            "email": lead.get("email"),
            "customer_type": body.customer_type or "residential",
            "lsgd_id": body.lsgd_id,
            "lsgd_name": body.lsgd_name or lead.get("location"),
            "ward_no": body.ward_no,
            "primary_waste_types": body.primary_waste_types or [],
            "status": "active",
            "verified": False,
            "created_by": user["id"],
            "created_at": now_iso(),
            "source": "converted_from_lead",
            "converted_from_lead_id": lead_id,
        }
        await db.customers.insert_one(customer)
        customer.pop("_id", None)

    await db.leads.update_one(
        {"id": lead_id},
        {"$set": {"status": "converted",
                  "converted_customer_id": customer["id"],
                  "converted_at": now_iso(),
                  "converted_by": user["id"]}},
    )

    # Migrate chat conversations + tasks matching this phone to the customer
    digits10 = _normalize_phone(lead.get("phone") or "")
    if digits10 and len(digits10) >= 7:
        import re as _re
        pattern = r".*" + r"\D*".join(digits10) + r"$"
        await db.chat_conversations.update_many(
            {"tenant_id": tid, "customer_phone": {"$regex": pattern}},
            {"$set": {"customer_id": customer["id"],
                      "is_public_visitor": False,
                      "is_existing": True}},
        )
        await db.chat_followup_tasks.update_many(
            {"tenant_id": tid, "customer_phone": {"$regex": pattern}},
            {"$set": {"customer_id": customer["id"]}},
        )
    await db.chat_conversations.update_many(
        {"tenant_id": tid, "lead_id": lead_id},
        {"$set": {"customer_id": customer["id"]}},
    )

    # Timeline pin across every linked conv
    convs_now = await db.chat_conversations.find(
        {"tenant_id": tid, "$or": [
            {"customer_id": customer["id"]},
            {"lead_id": lead_id},
        ]}, {"_id": 0},
    ).to_list(500)
    for c in convs_now:
        await _post_message(
            c, sender="system", sender_id="rigo", sender_name="Rigo",
            text=f"\u2705 Lead converted to customer ({customer['id'][:8]}\u2026) by {user.get('name') or 'staff'}",
            kind="system",
        )

    await audit(tid, user["id"], "lead.convert", lead_id,
                 meta={"customer_id": customer["id"]})
    return {"customer": customer,
            "lead": {**lead, "status": "converted",
                      "converted_customer_id": customer["id"]},
            "already_converted": False}



# ============================================================
# =====  ITER 97 · CHAT EXPORTS · CUSTOMER + BULK STAFF  =====
# ============================================================
import zipfile

_RANGE_PRESETS = {"today", "week", "30d", "all", "custom"}


def _resolve_range(preset: str, date_from: Optional[str],
                    date_to: Optional[str]) -> Optional[dict]:
    """Return a Mongo `created_at` range dict for the given preset."""
    now = datetime.now(timezone.utc)
    if preset == "today":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return {"$gte": start.isoformat()}
    if preset == "week":
        start = (now - timedelta(days=7)).replace(hour=0, minute=0,
                                                    second=0, microsecond=0)
        return {"$gte": start.isoformat()}
    if preset == "30d":
        start = (now - timedelta(days=30)).replace(hour=0, minute=0,
                                                     second=0, microsecond=0)
        return {"$gte": start.isoformat()}
    if preset == "custom":
        rng = {}
        if date_from: rng["$gte"] = date_from
        if date_to:   rng["$lte"] = f"{date_to}T23:59:59+00:00"
        return rng or None
    # "all"
    return None


def _fmt_txt_transcript(conv: dict, msgs: list) -> str:
    header = [
        f"Rescigo Chat · {conv.get('customer_name', '—')} ({conv.get('customer_phone', '—')})",
        f"Conversation ID : {conv['id']}",
        f"Status          : {conv.get('status', '')}",
        f"Started         : {conv.get('created_at', '')[:19]}",
        f"Last message    : {conv.get('last_message_at', '')[:19]}",
        f"Assigned staff  : {conv.get('assigned_staff_name', '—')}",
        f"Exported        : {now_iso()[:19]}",
        "", "-" * 60, "",
    ]
    body = [
        f"[{m['created_at'][:19]}] {m['sender_name']} ({m['sender']}): {m['text']}"
        for m in msgs
    ]
    return "\n".join(header + body)


def _csv_writer_for_msgs(w, msgs: list, conv_meta: bool = False, conv: Optional[dict] = None):
    for m in msgs:
        row = [m["created_at"][:19], m["sender_name"], m["sender"], m["text"]]
        if conv_meta and conv:
            row = [conv.get("customer_name", ""), conv.get("customer_phone", ""),
                    conv["id"]] + row
        w.writerow(row)


# ---------- Customer-side export ----------
@router.get("/me/chat/export")
async def me_chat_export(format: str = Query("csv", pattern="^(csv|txt)$"),
                          customer: dict = Depends(get_current_customer)):
    """Customer chat download is disabled (staff/superadmin only via CRM export)."""
    raise HTTPException(403, "Chat download is available to Rescigo staff only")
    conv = await _get_or_create_conversation(customer["tenant_id"], customer)
    msgs = await db.chat_messages.find(
        {"tenant_id": customer["tenant_id"], "conversation_id": conv["id"]},
        {"_id": 0},
    ).sort("created_at", 1).to_list(100000)
    fname = f'rescigo_chat_{(customer.get("name") or "me").replace(" ", "_")}'
    if format == "txt":
        buf = io.BytesIO(_fmt_txt_transcript(conv, msgs).encode("utf-8"))
        return StreamingResponse(
            iter([buf.getvalue()]), media_type="text/plain",
            headers={"Content-Disposition": f'attachment; filename="{fname}.txt"'},
        )
    csv_buf = io.StringIO()
    w = SafeCsvWriter(csv_buf)
    w.writerow(["Timestamp", "Sender", "Sender Type", "Message"])
    _csv_writer_for_msgs(w, msgs)
    return StreamingResponse(
        iter([csv_buf.getvalue()]), media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}.csv"'},
    )


# ---------- Staff bulk export ----------
@router.get("/chat/export-bulk")
async def chat_export_bulk(
    range: str = Query("30d"),
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    conversation_ids: Optional[str] = None,   # CSV of ids for multi-select
    status: Optional[str] = None,
    format: str = Query("csv", pattern="^(csv|zip|txt)$"),
    user: dict = Depends(get_current_user),
):
    """Bulk transcript export for the CRM chat module. Options:
    * range = today | week | 30d | all | custom (with date_from / date_to)
    * conversation_ids = optional comma-list to limit to specific chats
    * status = optional pending | human | bot | closed
    * format = csv (one flat file) | txt (concatenated transcript) | zip
      (a folder of per-conversation transcripts + a _report.csv)."""
    tid = user["tenant_id"]
    if range not in _RANGE_PRESETS:
        raise HTTPException(400, "Invalid range")

    q = {"tenant_id": tid}
    date_range = _resolve_range(range, date_from, date_to)
    if date_range:
        q["created_at"] = date_range
    if status:
        q["status"] = status
    if conversation_ids:
        ids = [x.strip() for x in conversation_ids.split(",") if x.strip()]
        if ids:
            q["id"] = {"$in": ids}

    convs = await db.chat_conversations.find(q, {"_id": 0}) \
        .sort("last_message_at", -1).to_list(5000)

    fname_base = f"rescigo_chats_{range}_{datetime.now(timezone.utc).strftime('%Y%m%d')}"

    if format == "csv":
        buf = io.StringIO()
        w = SafeCsvWriter(buf)
        w.writerow(["Customer Name", "Phone", "Conversation ID",
                     "Timestamp", "Sender", "Sender Type", "Message"])
        for c in convs:
            msgs = await db.chat_messages.find(
                {"tenant_id": tid, "conversation_id": c["id"]}, {"_id": 0},
            ).sort("created_at", 1).to_list(100000)
            _csv_writer_for_msgs(w, msgs, conv_meta=True, conv=c)
        return StreamingResponse(
            iter([buf.getvalue()]), media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{fname_base}.csv"'},
        )

    if format == "txt":
        pieces = []
        for c in convs:
            msgs = await db.chat_messages.find(
                {"tenant_id": tid, "conversation_id": c["id"]}, {"_id": 0},
            ).sort("created_at", 1).to_list(100000)
            pieces.append(_fmt_txt_transcript(c, msgs))
            pieces.append("\n\n" + "=" * 70 + "\n\n")
        buf = io.BytesIO(("\n".join(pieces)).encode("utf-8"))
        return StreamingResponse(
            iter([buf.getvalue()]), media_type="text/plain",
            headers={"Content-Disposition": f'attachment; filename="{fname_base}.txt"'},
        )

    # format == "zip"
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        # Top-level report.csv (one row per conversation)
        rep_buf = io.StringIO()
        rw = SafeCsvWriter(rep_buf)
        rw.writerow(["Conversation ID", "Customer", "Phone", "Status",
                      "Assigned Staff", "Started", "Last Msg",
                      "Msgs (customer)", "Msgs (bot)", "Msgs (staff)",
                      "Visitor Rating"])
        for c in convs:
            counts = await db.chat_messages.aggregate([
                {"$match": {"tenant_id": tid, "conversation_id": c["id"]}},
                {"$group": {"_id": "$sender", "n": {"$sum": 1}}},
            ]).to_list(10)
            nmap = {r["_id"]: r["n"] for r in counts}
            rw.writerow([
                c["id"], c.get("customer_name", ""), c.get("customer_phone", ""),
                c.get("status", ""), c.get("assigned_staff_name", ""),
                c.get("created_at", "")[:19], c.get("last_message_at", "")[:19],
                nmap.get("customer", 0), nmap.get("bot", 0), nmap.get("staff", 0),
                c.get("visitor_rating", ""),
            ])
            # Per-conversation transcript
            msgs = await db.chat_messages.find(
                {"tenant_id": tid, "conversation_id": c["id"]}, {"_id": 0},
            ).sort("created_at", 1).to_list(100000)
            safe_name = (c.get("customer_name") or "cust").replace(" ", "_")[:32]
            zf.writestr(
                f"transcripts/{safe_name}_{c['id'][:8]}.txt",
                _fmt_txt_transcript(c, msgs),
            )
        zf.writestr("_report.csv", rep_buf.getvalue())

    zip_buf.seek(0)
    return StreamingResponse(
        iter([zip_buf.getvalue()]), media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{fname_base}.zip"'},
    )

