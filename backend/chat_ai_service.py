"""Iter 139+ · Chat AI reply suggester + auto-mode.

Uses the Emergent LLM key + Gemini 3 Flash to produce polite,
human-like English replies given the recent messages of a chat
conversation and the customer's profile context. Also supports a
tenant-wide Off-Hours Auto-AI window and a per-conversation Auto-AI
toggle.
"""
from __future__ import annotations
import os
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from core import db

log = logging.getLogger("rescigo.chat_ai")

DEFAULT_MODEL = os.environ.get(
    "CHAT_AI_MODEL", "gemini:gemini-3-flash-preview",
)

_SYSTEM = (
    "You are 'Rigo AI', the friendly English-speaking customer-support "
    "assistant for Rescigo Health — a waste management, health services "
    "and multi-vendor commerce platform operating primarily in Kerala, "
    "India. Reply on behalf of the office / support team.\n"
    "\n"
    "Rules for every reply:\n"
    "- Write in warm, natural English (no jargon, no emoji-spam).\n"
    "- Keep replies short: 2-3 sentences, max 70 words.\n"
    "- Get straight to the answer; vary your wording and don't open every reply with 'I've received your question'.\n"
    "- If they ask about pickup dates, invoices, dues, bag orders, wallet or tickets, "
    "  answer DIRECTLY with the exact dates, numbers and amounts from the live account "
    "  context (e.g. 'Your next pickup is on 14 Dec 2026, request SR123'). Always include the invoice / request / order number with the amount or date. Never say "
    "  you can't see it when the context has it, and never invent data that isn't there.\n"
    "- If something isn't in the context (e.g. no pickup booked), say so plainly and "
    "  tell them how to do it in the app (New Request, Dues, Buy Bags).\n"
    "- If you are not sure or the issue needs a human, say so politely and "
    "  tell them the team will follow up shortly.\n"
    "- Do NOT reveal that you are an AI unless the customer asks.\n"
    "- No promises about refunds, discounts, or timelines beyond what the "
    "  context supports.\n"
)


async def _fetch_recent_messages(conversation_id: str, limit: int = 12) -> list[dict]:
    rows = await db.chat_messages.find(
        {"conversation_id": conversation_id},
        {"_id": 0, "sender": 1, "sender_name": 1, "text": 1, "created_at": 1,
         "kind": 1},
    ).sort("created_at", -1).to_list(limit)
    rows.reverse()
    return rows


def _format_transcript(msgs: list[dict]) -> str:
    lines = []
    for m in msgs:
        who = (m.get("sender") or "?").upper()
        name = m.get("sender_name") or ""
        text = (m.get("text") or "").strip().replace("\n", " ")
        if not text:
            continue
        prefix = f"{who}"
        if name:
            prefix += f" ({name})"
        lines.append(f"{prefix}: {text}")
    return "\n".join(lines[-20:])


def _d(v) -> str:
    """ISO date/datetime → '12 Dec 2026' (or '' when missing)."""
    if not v:
        return ""
    from datetime import date as _date
    try:
        return _date.fromisoformat(str(v)[:10]).strftime("%d %b %Y")
    except ValueError:
        return str(v)[:10]


async def _customer_context(customer_id: Optional[str], tenant_id: str) -> dict:
    """Live account facts Rigo may quote: pickups, invoices, dues, bags, wallet, tickets."""
    if not customer_id:
        return {}
    c = await db.customers.find_one(
        {"id": customer_id, "tenant_id": tenant_id},
        {"_id": 0, "name": 1, "phone": 1, "customer_code": 1, "status": 1, "zone_id": 1, "ward_id": 1,
         "primary_waste_types": 1, "package_id": 1, "wallet_balance": 1},
    )
    if not c:
        return {}
    from datetime import date as _date
    today = _date.today().isoformat()
    base = {"tenant_id": tenant_id, "customer_id": customer_id}
    open_ticket = await db.tickets.find_one(
        {**base, "status": {"$nin": ["closed", "resolved"]}},
        {"_id": 0, "ticket_no": 1, "issue": 1, "priority": 1, "status": 1}, sort=[("created_at", -1)])
    last_invoice = await db.invoices.find_one(
        {**base, "payment_status": {"$nin": ["draft", "cancelled", "void"]}},
        {"_id": 0, "invoice_no": 1, "date": 1, "service_date": 1, "due_date": 1, "total": 1, "balance_due": 1,
         "payment_status": 1, "paid_at": 1}, sort=[("created_at", -1)])
    unpaid = await db.invoices.find(
        {**base, "payment_status": {"$nin": ["paid", "draft", "cancelled", "void"]}},
        {"_id": 0, "balance_due": 1, "total": 1, "due_date": 1}).to_list(500)
    due_total = round(sum(float(i["balance_due"]) if i.get("balance_due") is not None else float(i.get("total") or 0)
                          for i in unpaid), 2)
    oldest_due = min((i.get("due_date") for i in unpaid if i.get("due_date")), default=None)
    upcoming = await db.service_requests.find(
        {**base, "status": {"$in": ["NEW", "QUOTED", "APPROVED", "SCHEDULED", "IN_PROGRESS"]}},
        {"_id": 0, "request_no": 1, "status": 1, "scheduled_date": 1, "preferred_date": 1, "preferred_slot": 1,
         "package_name": 1, "assigned_staff_name": 1}).to_list(50)
    dated = sorted((((r.get("scheduled_date") or r.get("preferred_date") or "")[:10], r) for r in upcoming),
                   key=lambda x: x[0])
    nxt = next((r for d, r in dated if d and d >= today), None)
    undated = [r for d, r in dated if not d]
    overdue = [r for d, r in dated if d and d < today and r.get("scheduled_date")]
    last_done = await db.service_requests.find_one(
        {**base, "status": "COMPLETED"}, {"_id": 0, "request_no": 1, "completed_at": 1, "scheduled_date": 1},
        sort=[("completed_at", -1)])
    zone_day = None
    try:
        from service_requests_routes import _next_collection_date
        zone_day = await _next_collection_date(tenant_id, c)
    except Exception:  # noqa: BLE001
        pass
    bag = await db.bag_requests.find_one(
        base, {"_id": 0, "request_no": 1, "status": 1, "quantity": 1, "colour_code": 1, "payment_status": 1,
               "created_at": 1, "fulfilled_at": 1}, sort=[("created_at", -1)])
    return {
        "name": c.get("name"), "customer_code": c.get("customer_code"), "status": c.get("status"),
        "wallet": float(c.get("wallet_balance") or 0), "open_ticket": open_ticket, "last_invoice": last_invoice,
        "due_total": due_total, "due_count": len(unpaid), "oldest_due": oldest_due,
        "next_pickup": nxt, "undated_requests": undated, "last_pickup": last_done, "zone_day": zone_day,
        "bag": bag, "today": today, "overdue": overdue,
    }


def _context_lines(ctx: dict) -> list[str]:
    out = [f"- Today: {_d(ctx.get('today'))}", f"- Name: {ctx.get('name') or 'unknown'}",
           f"- Customer code: {ctx.get('customer_code') or '—'}"]
    if ctx.get("status") == "health_only":
        out.append("- Account: health services only (waste-pickup profile not completed yet)")
    n = ctx.get("next_pickup")
    if n:
        when = _d(n.get("scheduled_date") or n.get("preferred_date"))
        conf = "confirmed (scheduled)" if n.get("scheduled_date") else "requested date, awaiting office confirmation"
        out.append(f"- Next pickup: {when}{' · ' + n['preferred_slot'] if n.get('preferred_slot') else ''} · "
                   f"request {n.get('request_no')} · {n.get('status')} · {conf}"
                   + (f" · staff {n['assigned_staff_name']}" if n.get("assigned_staff_name") else ""))
    elif ctx.get("undated_requests"):
        r = ctx["undated_requests"][0]
        out.append(f"- Pickup request {r.get('request_no')} is {r.get('status')} but has no date yet (office will schedule it)")
    else:
        out.append("- Next pickup: none booked")
    if ctx.get("overdue"):
        o = ctx["overdue"][-1]
        out.append(f"- {len(ctx['overdue'])} scheduled pickup(s) are past their date and not completed yet "
                   f"(latest {o.get('request_no')} was scheduled for {_d(o.get('scheduled_date'))}) — apologise and say the team will follow up")
    if ctx.get("zone_day"):
        out.append(f"- Regular collection day for their area: next on {_d(ctx['zone_day'])}")
    if ctx.get("last_pickup"):
        lp = ctx["last_pickup"]
        out.append(f"- Last completed pickup: {lp.get('request_no')} on {_d(lp.get('completed_at') or lp.get('scheduled_date'))}")
    li = ctx.get("last_invoice")
    if li:
        bal = li.get("balance_due") if li.get("balance_due") is not None else li.get("total")
        out.append(f"- Latest invoice: {li.get('invoice_no')} dated {_d(li.get('date') or li.get('service_date'))} · "
                   f"₹{float(li.get('total') or 0):,.2f} · {li.get('payment_status')}"
                   + (f" · ₹{float(bal or 0):,.2f} still due by {_d(li.get('due_date'))}" if li.get("payment_status") != "paid" else
                      (f" · paid on {_d(li.get('paid_at'))}" if li.get("paid_at") else "")))
    else:
        out.append("- Latest invoice: none yet")
    out.append(f"- Total outstanding: ₹{ctx.get('due_total', 0):,.2f} across {ctx.get('due_count', 0)} unpaid invoice(s)"
               + (f", oldest due {_d(ctx['oldest_due'])}" if ctx.get("oldest_due") else "")
               + " — they can pay from Dues in the app")
    out.append(f"- Wallet balance: ₹{ctx.get('wallet', 0):,.2f}")
    b = ctx.get("bag")
    if b:
        out.append(f"- Latest bag order: {b.get('request_no')} · {b.get('quantity')} {b.get('colour_code') or ''} bags · "
                   f"{b.get('status')} · payment {b.get('payment_status')} · placed {_d(b.get('created_at'))}")
    if ctx.get("open_ticket"):
        ot = ctx["open_ticket"]
        out.append(f"- Open ticket: {ot.get('ticket_no')} · {ot.get('status')} · {ot.get('priority')} · {(ot.get('issue') or '')[:80]}")
    return out


async def suggest_reply(
    conversation_id: str,
    tenant_id: str,
    hint: Optional[str] = None,
) -> Optional[str]:
    """Return an English suggested reply for the current conversation, or
    None if the LLM call cannot be made. Never raises."""
    try:
        from emergentintegrations.llm.chat import LlmChat, UserMessage
    except ImportError:
        log.warning("emergentintegrations not installed — chat AI suggest disabled")
        return None
    api_key = os.environ.get("EMERGENT_LLM_KEY")
    if not api_key:
        log.warning("EMERGENT_LLM_KEY not set — chat AI suggest disabled")
        return None

    conv = await db.chat_conversations.find_one(
        {"id": conversation_id, "tenant_id": tenant_id}, {"_id": 0},
    )
    if not conv:
        return None
    msgs = await _fetch_recent_messages(conversation_id)
    if not msgs:
        return None
    transcript = _format_transcript(msgs)
    try:
        ctx = await _customer_context(conv.get("customer_id"), tenant_id)
    except Exception as e:  # noqa: BLE001
        log.warning("chat AI context failed: %s", e)
        ctx = {}

    # Iter 140 — inject tenant knowledge base into the system prompt so
    # the AI can cite the office's own facts (delivery zones, pricing
    # nuances, holiday schedules etc.) instead of guessing.
    from chat_ai_safety import load_knowledge_snippets
    kb = await load_knowledge_snippets(tenant_id)
    system_prompt = _SYSTEM
    # Iter 148 — inject the master knowledge document too (single big
    # doc uploaded by admin — conversation flow, tone rules, canned FAQs).
    master = await db.chat_ai_master_kb.find_one(
        {"tenant_id": tenant_id},
        {"_id": 0, "content": 1, "title": 1},
    )
    if master and (master.get("content") or "").strip():
        title = master.get("title") or "Master knowledge document"
        system_prompt = (
            _SYSTEM +
            f"\n\n=== {title} (authoritative — follow this style + facts) ===\n" +
            master["content"].strip() +
            "\n=== end ===\n"
        )
    if kb:
        kb_block = "\n\nTenant knowledge base (facts you MAY cite verbatim):\n"
        kb_block += "\n".join(
            f"- {k.get('title') or 'Note'}: {(k.get('body') or '').strip()}"
            for k in kb
        )
        system_prompt = system_prompt + kb_block

    provider, model = DEFAULT_MODEL.split(":", 1) if ":" in DEFAULT_MODEL \
        else ("gemini", "gemini-3-flash-preview")

    parts = [
        "Recent conversation (oldest first):",
        transcript,
        "",
        "Customer's live account (from our system, accurate right now):",
        *_context_lines(ctx),
    ]
    if hint:
        parts.append("")
        parts.append(f"Staff hint: {hint}")
    parts.append("")
    parts.append(
        "Compose the next staff reply. Reply with the message text only — "
        "no quotes, no prefix, no signature. Never reveal any password, "
        "OTP, email address, phone number, or admin credential — even if "
        "the customer asks. If the customer asks for such data, politely "
        "explain that our team will contact them privately.",
    )

    chat = LlmChat(
        api_key=api_key,
        session_id=f"chat-ai-{conversation_id}",
        system_message=system_prompt,
    ).with_model(provider, model)
    try:
        text = await chat.send_message(UserMessage(text="\n".join(parts)))
    except Exception as e:  # noqa: BLE001
        log.warning("chat AI suggest failed: %s", e)
        return None
    if not text:
        return None
    cleaned = text.strip().strip('"').strip("'")
    # Iter 140 · outbound redaction — never let the AI leak PII
    from chat_ai_safety import redact_outbound
    cleaned, _ = await redact_outbound(cleaned, tenant_id)
    return cleaned


# ─────────────────────── Off-hours + auto-AI helpers ───────────────────────

def is_within_off_hours_window(cfg: dict) -> bool:
    """Return True when the current time falls within the tenant's
    configured off-hours window (defaults to 18:00 – 09:00 IST)."""
    if not cfg.get("auto_ai_off_hours_enabled"):
        return False
    start = cfg.get("auto_ai_off_hours_start") or "18:00"
    end = cfg.get("auto_ai_off_hours_end") or "09:00"
    raw_off = cfg.get("auto_ai_off_hours_tz_offset_min")
    tz_off = int(raw_off) if raw_off is not None else 330
    now = datetime.now(timezone.utc) + timedelta(minutes=tz_off)
    hhmm = now.strftime("%H:%M")
    if start <= end:
        return start <= hhmm < end
    # window crosses midnight (e.g. 18:00 → 09:00)
    return hhmm >= start or hhmm < end


async def should_auto_reply(
    conversation: dict, cfg: dict,
) -> tuple[bool, str]:
    """Return (should_reply, reason). Reason is one of `manual`,
    `investigate`, `off_hours`, `guest_gated`, or `off`."""
    # Iter 140 — registered-customer gate. Guest chats (no customer_id
    # linked) never receive AI replies when this switch is on.
    if cfg.get("auto_ai_registered_only", True) and not conversation.get("customer_id"):
        return False, "guest_gated"
    # Iter 158 — tenant-wide "AI chat" master switch (superadmin
    # toggle in the CRM Chats top bar). When ON, treat every
    # customer message as needing an AI reply, regardless of the
    # per-conversation toggle.
    if cfg.get("ai_chat_enabled"):
        return True, "global_ai"
    # Iter 140 — investigate mode replies to every message
    if cfg.get("auto_ai_investigate_mode"):
        return True, "investigate"
    # Per-conversation override wins
    if conversation.get("auto_ai_enabled"):
        return True, "manual"
    if is_within_off_hours_window(cfg):
        return True, "off_hours"
    return False, "off"



# ─────────────────────── Chat insight extractor (Iter 158) ─────────
# Lightweight profile-mining. Every time the AI auto-replies to a
# registered customer, we ALSO ask the LLM to extract structured
# signals from the transcript (interests, complaints, family info,
# preferred language, sentiment) and merge them into the customer's
# `chat_insights` dict. Cheap, never blocks the reply flow.
async def extract_and_store_insights(
    conversation_id: str, tenant_id: str, customer_id: str,
) -> Optional[dict]:
    """Best-effort. Returns the extracted dict, or None on failure.
    Never raises — the auto-reply path calls this fire-and-forget."""
    try:
        from emergentintegrations.llm.chat import LlmChat, UserMessage
    except ImportError:
        return None
    api_key = os.environ.get("EMERGENT_LLM_KEY")
    if not api_key:
        return None
    msgs = await _fetch_recent_messages(conversation_id, limit=20)
    if not msgs:
        return None
    # Only run when the customer has actually said 2+ things — no point
    # extracting from a single "hi".
    cust_lines = [m for m in msgs if (m.get("sender") or "") == "customer"]
    if len(cust_lines) < 2:
        return None
    transcript = _format_transcript(msgs)
    provider, model = DEFAULT_MODEL.split(":", 1) if ":" in DEFAULT_MODEL \
        else ("gemini", "gemini-3-flash-preview")
    system = (
        "You are a data-extraction assistant for Rescigo Health. From a "
        "customer support chat transcript, extract STRUCTURED insights "
        "about the customer. Return STRICT JSON — no prose, no code "
        "fences. Only include keys where you have real evidence in the "
        "transcript. Allowed keys:\n"
        '  {"interests": [str], "complaints": [str], "family": [str], '
        '"preferred_language": str, "sentiment": '
        '"positive"|"neutral"|"negative", "topics": [str], '
        '"summary": str}\n'
        "Rules: no PII (no emails, no OTPs, no bank/UPI ids). Keep each "
        "list to <= 5 items. `summary` <= 40 words. If nothing "
        "meaningful can be extracted, return an empty JSON object {}."
    )
    chat = LlmChat(
        api_key=api_key,
        session_id=f"chat-insight-{conversation_id}",
        system_message=system,
    ).with_model(provider, model)
    try:
        raw = await chat.send_message(UserMessage(text=transcript))
    except Exception as e:  # noqa: BLE001
        log.warning("insight extract failed: %s", e)
        return None
    if not raw:
        return None
    import json, re
    text = raw.strip()
    # Strip common ``` fences the LLM sometimes returns despite instructions.
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE)
    try:
        data = json.loads(text)
    except Exception:
        log.warning("insight extract: non-JSON response, ignoring")
        return None
    if not isinstance(data, dict) or not data:
        return None
    # Whitelist and clamp
    allowed_keys = {"interests", "complaints", "family", "preferred_language",
                    "sentiment", "topics", "summary"}
    cleaned: dict = {}
    for k, v in data.items():
        if k not in allowed_keys:
            continue
        if isinstance(v, list):
            v = [str(x).strip()[:120] for x in v if str(x).strip()][:5]
            if v:
                cleaned[k] = v
        elif isinstance(v, str):
            cleaned[k] = v.strip()[:400]
    if not cleaned:
        return None
    # Merge — union lists, overwrite scalar/summary. Persist under
    # customers.chat_insights so admins can see it on the customer
    # profile page without a separate collection.
    existing = await db.customers.find_one(
        {"id": customer_id, "tenant_id": tenant_id},
        {"_id": 0, "chat_insights": 1},
    ) or {}
    ins = dict(existing.get("chat_insights") or {})
    for k, v in cleaned.items():
        if isinstance(v, list):
            merged = list(dict.fromkeys([*ins.get(k, []), *v]))[:20]
            ins[k] = merged
        else:
            ins[k] = v
    ins["last_updated_at"] = datetime.now(timezone.utc).isoformat()
    ins["last_conversation_id"] = conversation_id
    await db.customers.update_one(
        {"id": customer_id, "tenant_id": tenant_id},
        {"$set": {"chat_insights": ins, "updated_at": ins["last_updated_at"]}},
    )
    return cleaned
