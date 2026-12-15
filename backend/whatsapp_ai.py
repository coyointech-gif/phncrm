"""Rigo suggested replies for WhatsApp chats (reuses the Rigo chat prompt, account context and PII redaction)."""
import asyncio
import logging
import os

from core import db, now_iso

log = logging.getLogger("whatsapp_ai")
_lock = asyncio.Lock()  # one model call at a time


async def suggest(tid: str, cid: str, hint: str = None):
    """Builds and stores a suggested reply for the chat's latest customer message. Returns text or None."""
    from emergentintegrations.llm.chat import LlmChat, UserMessage
    from chat_ai_service import _SYSTEM, DEFAULT_MODEL, _format_transcript, _customer_context, _context_lines
    from chat_ai_safety import load_knowledge_snippets, redact_outbound

    conv = await db.wa_conversations.find_one({"id": cid, "tenant_id": tid}, {"_id": 0})
    if not conv:
        return None
    msgs = await db.wa_messages.find({"conversation_id": cid, "direction": {"$in": ["in", "out"]}},
                                     {"_id": 0, "id": 1, "direction": 1, "body": 1, "sent_by_name": 1, "status": 1}).sort("created_at", -1).to_list(20)
    msgs = [m for m in msgs[::-1] if m.get("status") != "failed"]
    last_in = next((m for m in reversed(msgs) if m["direction"] == "in" and (m.get("body") or "").strip()), None)
    if not last_in:
        return None
    transcript = _format_transcript([{"sender": "customer" if m["direction"] == "in" else "staff",
                                      "sender_name": None if m["direction"] == "in" else m.get("sent_by_name"),
                                      "text": m.get("body")} for m in msgs])
    ctx = {}
    if conv.get("contact_type") == "customer":
        try:
            ctx = await _customer_context(conv["contact_id"], tid)
        except Exception as e:  # noqa: BLE001
            log.warning("wa suggest context failed: %s", e)
    system = _SYSTEM + "\n\nThis conversation is on WhatsApp. Plain text only (no markdown), short and warm."
    kb = await load_knowledge_snippets(tid)
    if kb:
        system += "\n\nTenant knowledge base (facts you MAY cite verbatim):\n" + "\n".join(
            f"- {k.get('title') or 'Note'}: {(k.get('body') or '').strip()}" for k in kb)
    if conv.get("contact_type") == "partner":
        system += "\nThe person is a Rescigo service partner (doctor / pharmacy / lab), not a customer."
    parts = ["Recent WhatsApp conversation (oldest first):", transcript, "",
             "Customer's live account (from our system, accurate right now):", *(_context_lines(ctx) if ctx else ["- not linked to a customer record"])]
    if hint:
        parts += ["", f"Staff hint: {hint}"]
    parts += ["", "Compose the next staff reply. Reply with the message text only — no quotes, no prefix, no signature. "
              "Never reveal any password, OTP, email address, phone number, or admin credential."]
    provider, model = DEFAULT_MODEL.split(":", 1) if ":" in DEFAULT_MODEL else ("gemini", "gemini-3-flash-preview")
    async with _lock:
        chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"wa-suggest-{cid}-{last_in['id']}",
                       system_message=system).with_model(provider, model)
        text = await chat.send_message(UserMessage(text="\n".join(parts)))
    text = (text or "").strip().strip('"').strip("'")
    if not text:
        return None
    text, _ = await redact_outbound(text, tid)
    await db.wa_conversations.update_one({"id": cid}, {"$set": {"suggestion": {"for_msg_id": last_in["id"], "text": text, "at": now_iso()}}})
    return text


async def suggest_bg(tid: str, cid: str):
    try:
        await suggest(tid, cid)
    except Exception as e:  # noqa: BLE001
        log.warning("wa auto-suggest failed: %s", e)
