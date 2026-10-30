"""Iter 266 · CRM chat assist: translate (en↔ml), live completion, customer
context for template auto-fill, and phone push on every staff message."""
import logging
import os
import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import audit, db, get_current_customer, now_iso, require_roles

log = logging.getLogger(__name__)
router = APIRouter(tags=["chat-assist"])
STAFF = require_roles("superadmin", "admin", "manager", "service_coordinator", "office", "office_staff")
_MODEL = os.environ.get("CHAT_AI_MODEL", "gemini:gemini-3-flash-preview")


async def _llm(system: str, prompt: str) -> Optional[str]:
    try:
        from emergentintegrations.llm.chat import LlmChat, UserMessage
    except ImportError:
        return None
    key = os.environ.get("EMERGENT_LLM_KEY")
    if not key:
        return None
    provider, model = _MODEL.split(":", 1) if ":" in _MODEL else ("gemini", "gemini-3-flash-preview")
    chat = LlmChat(api_key=key, session_id=f"chat-assist-{uuid.uuid4()}", system_message=system) \
        .with_model(provider, model)
    try:
        out = await chat.send_message(UserMessage(text=prompt))
    except Exception as e:  # noqa: BLE001
        log.warning("chat assist LLM failed: %s", e)
        return None
    return (out or "").strip().strip('"').strip() or None


class TranslateIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    target: Literal["ml", "en"]
    message_id: Optional[str] = None


async def _translate(tid: str, body: "TranslateIn") -> dict:
    text = body.text
    if body.message_id:
        m = await db.chat_messages.find_one({"id": body.message_id, "tenant_id": tid},
                                            {"_id": 0, "text": 1, f"translation_{body.target}": 1})
        if m is None or not m.get("text"):
            raise HTTPException(404, "Message not found")
        if m.get(f"translation_{body.target}"):
            return {"text": m[f"translation_{body.target}"], "cached": True}
        text = m["text"][:4000]
    lang = "Malayalam" if body.target == "ml" else "English"
    out = await _llm(
        f"You translate customer-support chat messages for Rescigo Health (Kerala) into natural, polite {lang}. "
        "Keep numbers, dates, codes, amounts and names exactly. Output only the translation.",
        text)
    if not out:
        raise HTTPException(502, "Translation failed — please try again")
    if body.message_id:
        await db.chat_messages.update_one({"id": body.message_id, "tenant_id": tid},
                                          {"$set": {f"translation_{body.target}": out}})
    return {"text": out, "cached": False}


@router.post("/chat/assist/translate")
async def translate(body: TranslateIn, user: dict = Depends(STAFF)):
    return await _translate(user["tenant_id"], body)


TRANSLATION_KEY = "customer_chat_translation"


async def _cust_translation_on(tid: str) -> bool:
    row = await db.tenant_settings.find_one({"tenant_id": tid, "key": TRANSLATION_KEY}, {"_id": 0, "value": 1})
    return bool(row and row.get("value") is True)


class ToggleIn(BaseModel):
    enabled: bool


@router.get("/chat/assist/customer-translation")
async def get_cust_translation(user: dict = Depends(STAFF)):
    row = await db.tenant_settings.find_one({"tenant_id": user["tenant_id"], "key": TRANSLATION_KEY},
                                            {"_id": 0, "value": 1, "updated_at": 1, "updated_by_name": 1}) or {}
    return {"enabled": row.get("value") is True, "updated_at": row.get("updated_at"), "updated_by_name": row.get("updated_by_name")}


@router.put("/chat/assist/customer-translation")
async def put_cust_translation(body: ToggleIn, user: dict = Depends(require_roles("superadmin"))):
    await db.tenant_settings.update_one(
        {"tenant_id": user["tenant_id"], "key": TRANSLATION_KEY},
        {"$set": {"value": body.enabled, "updated_at": now_iso(), "updated_by": user["id"],
                  "updated_by_name": user.get("name") or user.get("email")}}, upsert=True)
    await audit(user["tenant_id"], user["id"], "settings.customer_chat_translation", "", meta={"enabled": body.enabled})
    return {"enabled": body.enabled}


@router.get("/me/chat/translation-enabled")
async def me_translation_enabled(cust: dict = Depends(get_current_customer)):
    return {"enabled": await _cust_translation_on(cust["tenant_id"])}


@router.post("/me/chat/translate")
async def customer_translate(body: TranslateIn, cust: dict = Depends(get_current_customer)):
    if not await _cust_translation_on(cust["tenant_id"]):
        raise HTTPException(403, "Chat translation is turned off")
    from datetime import datetime, timezone
    bucket = f"me-translate:{cust['id']}:{datetime.now(timezone.utc).strftime('%Y%m%d%H')}"
    hit = await db.rate_limits.find_one_and_update({"_id": bucket}, {"$inc": {"n": 1}, "$setOnInsert": {"at": datetime.now(timezone.utc)}},
                                                   upsert=True, return_document=True)
    if hit["n"] > 40:
        raise HTTPException(429, "Translation limit reached — please try again later")
    if body.message_id:
        m = await db.chat_messages.find_one({"id": body.message_id, "tenant_id": cust["tenant_id"]}, {"_id": 0, "conversation_id": 1})
        if not m or not await db.chat_conversations.count_documents(
                {"id": m["conversation_id"], "tenant_id": cust["tenant_id"], "customer_id": cust["id"]}):
            raise HTTPException(404, "Message not found")
    return await _translate(cust["tenant_id"], body)


class SuggestIn(BaseModel):
    text: str = Field(min_length=3, max_length=2000)
    conversation_id: Optional[str] = None


@router.post("/chat/assist/complete")
async def complete(body: SuggestIn, user: dict = Depends(STAFF)):
    """Live suggestion: a corrected, complete version of what staff are typing."""
    context = ""
    if body.conversation_id:
        msgs = await db.chat_messages.find(
            {"tenant_id": user["tenant_id"], "conversation_id": body.conversation_id},
            {"_id": 0, "sender": 1, "text": 1}).sort("created_at", -1).to_list(6)
        context = "\n".join(f"{m['sender']}: {m.get('text', '')[:300]}" for m in reversed(msgs))
    out = await _llm(
        "You help Rescigo Health support staff write chat replies. Given the staff member's partial draft, "
        "return ONE complete, grammatically correct, polite sentence or short message (max 40 words) that "
        "keeps their meaning and language. Never invent facts, amounts or dates. Output only the message.",
        (f"Recent chat:\n{context}\n\n" if context else "") + f"Staff draft: {body.text}")
    if not out:
        raise HTTPException(502, "Suggestion unavailable")
    return {"suggestion": out}


@router.get("/chat/assist/customer-context/{customer_id}")
async def customer_context(customer_id: str, user: dict = Depends(STAFF)):
    """Values for template tokens like {due_amount} and {next_pickup_date}."""
    tid = user["tenant_id"]
    c = await db.customers.find_one({"id": customer_id, "tenant_id": tid},
                                    {"_id": 0, "name": 1, "phone": 1, "email": 1, "customer_code": 1,
                                     "zone_name": 1, "ward_name": 1, "wallet_balance": 1, "zone_id": 1, "ward_id": 1})
    if not c:
        raise HTTPException(404, "Customer not found")
    dues = await db.invoices.find(
        {"tenant_id": tid, "customer_id": customer_id,
         "payment_status": {"$nin": ["paid", "draft", "cancelled", "void"]}},
        {"_id": 0, "balance_due": 1, "total": 1}).to_list(500)
    due = round(sum(float(i["balance_due"]) if i.get("balance_due") is not None
                    else float(i.get("total") or 0) for i in dues), 2)
    from datetime import date
    nxt = await db.service_requests.find_one(
        {"tenant_id": tid, "customer_id": customer_id, "status": {"$in": ["NEW", "SCHEDULED", "APPROVED"]},
         "scheduled_date": {"$gte": date.today().isoformat()}},
        {"_id": 0, "scheduled_date": 1, "request_no": 1}, sort=[("scheduled_date", 1)])
    zone_name = c.get("zone_name") or c.get("ward_name")
    if not zone_name and c.get("zone_id"):
        z = await db.zones.find_one({"id": c["zone_id"]}, {"_id": 0, "name": 1})
        zone_name = (z or {}).get("name")
    if not zone_name and c.get("ward_id"):
        w = await db.locations.find_one({"id": c["ward_id"]}, {"_id": 0, "name": 1})
        zone_name = (w or {}).get("name")
    return {
        "customer_name": " ".join((c.get("name") or "").split()), "customer_phone": c.get("phone"), "customer_email": c.get("email"),
        "customer_code": c.get("customer_code"), "zone": zone_name,
        "due_amount": f"₹{due:,.2f}", "wallet_balance": f"₹{float(c.get('wallet_balance') or 0):,.2f}",
        "next_pickup_date": (nxt or {}).get("scheduled_date"), "request_no": (nxt or {}).get("request_no"),
    }


PUSH_TASKS: set = set()


async def push_chat_to_customer(conv: dict, sender_name: str, text: str) -> None:
    """Fire a phone notification to every registered device of the customer."""
    cid = conv.get("customer_id")
    if not cid:
        return
    try:
        from fcm_push_routes import _fcm_send_async
        tokens = await db.fcm_tokens.find({"tenant_id": conv["tenant_id"], "customer_id": cid},
                                          {"_id": 0, "token": 1}).to_list(10)
        for t in tokens:
            await _fcm_send_async(t["token"], f"Rescigo · {sender_name}", text[:120],
                                  {"type": "chat", "url": "/me/chat", "conversation_id": conv["id"]})
    except Exception as e:  # noqa: BLE001
        log.warning("chat push failed: %s", e)


DEFAULT_TEMPLATES = [
    ("Pickup reminder", "Hello {customer_name}, this is a reminder that your Rescigo biomedical waste pickup "
                        "is scheduled on {next_pickup_date} ({request_no}). Please keep the bags ready. Thank you!",
     ["pickup", "reminder"]),
    ("Payment due", "Hello {customer_name}, your outstanding amount with Rescigo is {due_amount}. "
                    "You can pay from the app under Payments. Please ignore if already paid. Thank you!",
     ["payment", "due"]),
    ("Bag delivery", "Hello {customer_name}, your QR-coded biohazard bags are on the way to {zone}. "
                     "Our staff will hand them over shortly.", ["bags", "delivery"]),
    ("Welcome", "Hello {customer_name}, welcome to Rescigo Health! Your customer code is {customer_code}. "
                "Reply here anytime for pickups, bags or payments.", ["welcome"]),
]


async def seed_default_templates() -> None:
    """Insert the standard chat templates once per tenant (never overwrites edits)."""
    from core import new_id, now_iso
    for tid in await db.users.distinct("tenant_id"):
        flag = {"tenant_id": tid, "key": "chat_templates_seeded_v1"}
        if await db.tenant_settings.find_one(flag):
            continue
        for title, body, tags in DEFAULT_TEMPLATES:
            if await db.reply_templates.find_one({"tenant_id": tid, "title": title}):
                continue
            await db.reply_templates.insert_one({
                "id": new_id(), "tenant_id": tid, "title": title, "body": body, "tags": tags,
                "is_auto_ack": False, "is_active": True, "use_count": 0, "last_used_at": None,
                "created_at": now_iso(), "updated_at": now_iso(), "created_by": "system",
                "created_by_name": "Rescigo defaults"})
        await db.tenant_settings.update_one(flag, {"$set": {**flag, "value": True}}, upsert=True)
