"""CRM AI Triage service (Iter 133).

Two-stage auto-response for newly created tickets:

  Stage 1 — Instant Ack (< 2s):
      Pick a reply template by matching ticket.tags → tag on template,
      falling back to the tenant's `is_auto_ack=true` template, falling
      back to a hardcoded polite acknowledgement. Post it as the first
      staff-side reply so the customer immediately knows they've been
      heard.

  Stage 2 — AI Investigation (background, ~5-15s):
      Load the customer's SR / invoice / pending-collection / past
      ticket context, send it to an LLM and store a structured triage
      record: priority, tag, sentiment, summary, investigation report,
      extended 5W report (superadmin-only), and a customer-facing
      suggested reply. If the tenant has AI auto-reply enabled, the
      suggested reply is also posted immediately as a staff reply.

The LLM defaults to Gemini 3 Flash Preview because it's ~40× cheaper
than Claude Sonnet 4.5 for equivalent structured-JSON quality. Set
CRM_AI_MODEL in the env (`gemini:gemini-3-flash-preview`,
`anthropic:claude-sonnet-4-6`, etc.) to override.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import datetime, timezone, timedelta
from typing import Optional

from core import db, new_id, now_iso, audit

log = logging.getLogger("crm_ai")

DEFAULT_MODEL = os.environ.get(
    "CRM_AI_MODEL", "gemini:gemini-3-flash-preview",
)

FALLBACK_ACK = (
    "Hi{name}, we've received your grievance"
    "{ticket_no}. Our team is looking into it and will get back to you"
    " shortly. Thank you for your patience.\n\n"
    "— Ref: {ticket_no_bare} · {ticket_date_ddmmyyyy} {ticket_time_hhmm}"
)


def _ticket_time_tokens(ticket: dict) -> dict:
    """Iter 138 — expose ticket create timestamp as ddmmyyyy + hh:mm so
    auto-ack + reply templates can stamp the ref line."""
    created_at = ticket.get("created_at") or ""
    dd = mm = yyyy = ""
    hhmm = ""
    try:
        # Parse ISO / RFC3339 timestamps into IST for display.
        dt = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        # Convert to IST (UTC+5:30) for the ref line — matches receipt behaviour.
        ist = dt.astimezone(timezone(timedelta(hours=5, minutes=30)))
        dd = f"{ist.day:02d}"
        mm = f"{ist.month:02d}"
        yyyy = f"{ist.year}"
        hhmm = ist.strftime("%H:%M")
    except Exception:  # noqa: BLE001
        pass
    ticket_no = ticket.get("ticket_no") or ""
    return {
        "ticket_no_bare": ticket_no,
        "ticket_date_ddmmyyyy": f"{dd}/{mm}/{yyyy}" if yyyy else "",
        "ticket_time_hhmm": hhmm,
    }


# ----------------------------------------------------------------------
# Stage 1 — Instant acknowledgement
# ----------------------------------------------------------------------
async def _pick_ack_template(tenant_id: str, tags: list[str]) -> Optional[dict]:
    """Priority order:
        1. Active template whose tags overlap the ticket tags
        2. Active template flagged `is_auto_ack=true`
        3. None → caller uses the hardcoded fallback.
    """
    q: dict = {"tenant_id": tenant_id, "is_active": True}
    if tags:
        tag_row = await db.reply_templates.find_one(
            {**q, "tags": {"$in": tags}}, {"_id": 0},
        )
        if tag_row:
            return tag_row
    return await db.reply_templates.find_one(
        {**q, "is_auto_ack": True}, {"_id": 0},
    )


def _render_ack_body(body: str, ticket: dict) -> str:
    """Render {customer_name} / {ticket_no} / date+time tokens against
    the ticket doc. Kept trivially small — reply templates already have
    a rich token engine on the frontend."""
    name = ticket.get("customer_name") or ""
    ticket_no = ticket.get("ticket_no") or ""
    tokens = _ticket_time_tokens(ticket)
    return (body
            .replace("{customer_name}", name)
            .replace("{name}", name)
            .replace("{ticket_no}", ticket_no)
            .replace("{ticket_no_bare}", tokens["ticket_no_bare"])
            .replace("{ticket_date_ddmmyyyy}", tokens["ticket_date_ddmmyyyy"])
            .replace("{ticket_time_hhmm}", tokens["ticket_time_hhmm"])
            .replace("{customer_code}", ticket.get("customer_code") or ""))


async def post_auto_ack(ticket: dict) -> Optional[dict]:
    """Post the auto-ack as a staff reply. Returns the created reply doc
    or None if nothing was posted (e.g., a previous auto-ack exists).

    Iter 207 · Only send an auto-ack for `bag_delivery_pending` tickets —
    the generic bag-delivery template was being sent for every issue
    (billing, complaints, etc.) which made the AI look dumb. Other
    issue types now rely on the tag-specific AI_REPLY only.
    """
    tid = ticket["tenant_id"]
    ticket_id = ticket["id"]
    tags = ticket.get("tags") or []
    if "bag_delivery_pending" not in tags:
        return None
    # Idempotency — don't stack duplicate acks if the endpoint is retried.
    already = await db.ticket_replies.find_one(
        {"ticket_id": ticket_id, "tenant_id": tid, "is_auto_ack": True},
        {"_id": 0, "id": 1},
    )
    if already:
        return None
    tmpl = await _pick_ack_template(tid, ticket.get("tags") or [])
    if tmpl:
        body = _render_ack_body(tmpl["body"], ticket)
        template_id = tmpl["id"]
        template_title = tmpl.get("title")
    else:
        # Hardcoded fallback — friendly, brand-neutral.
        # Render via the token engine so ref line (date/time) works too.
        body = _render_ack_body(FALLBACK_ACK.replace("{name}", " {customer_name}" if ticket.get("customer_name") else "")
                                               .replace("{ticket_no}", " ({ticket_no})" if ticket.get("ticket_no") else ""),
                                  ticket)
        template_id = None
        template_title = "system:fallback_ack"
    now = now_iso()
    reply = {
        "id": new_id(), "tenant_id": tid, "ticket_id": ticket_id,
        "author_type": "system",
        "author_id": "system.auto_ack",
        "author_name": "Rigo · Auto-Ack",
        "body": body,
        "template_id": template_id,
        "template_title": template_title,
        "is_auto_ack": True,
        "created_at": now,
    }
    await db.ticket_replies.insert_one(reply)
    await db.tickets.update_one(
        {"id": ticket_id, "tenant_id": tid},
        {"$set": {"first_response_at": now,
                    "auto_ack_at": now,
                    "auto_ack_template_id": template_id},
         "$push": {"activity_log": {
             "at": now, "by": "system", "by_name": "Rigo · Auto-Ack",
             "kind": "auto_ack", "from": None, "to": None,
             "note": body[:160],
         }}},
    )
    if template_id:
        await db.reply_templates.update_one(
            {"id": template_id, "tenant_id": tid},
            {"$inc": {"use_count": 1}, "$set": {"last_used_at": now}},
        )
    reply.pop("_id", None)
    return reply


# ----------------------------------------------------------------------
# Stage 2 — AI investigation
# ----------------------------------------------------------------------
_MAX_SR_HISTORY = 5
_MAX_INVOICE_HISTORY = 5
_MAX_PAST_TICKETS = 5


async def _gather_context(ticket: dict) -> dict:
    """Pull the minimal customer 360 needed for triage. Everything is
    trimmed & lightly summarised so we don't blow the LLM's context /
    cost budget for what is at most a 500-token analysis."""
    tid = ticket["tenant_id"]
    cid = ticket.get("customer_id")
    ctx: dict = {"customer": None, "recent_srs": [], "recent_invoices": [],
                  "pending_collections": [], "past_tickets": []}
    if cid:
        c = await db.customers.find_one(
            {"id": cid, "tenant_id": tid},
            {"_id": 0, "name": 1, "customer_code": 1, "phone": 1,
              "address": 1, "status": 1, "package_name": 1,
              "created_at": 1},
        )
        ctx["customer"] = c
    if cid:
        ctx["recent_srs"] = await db.service_requests.find(
            {"tenant_id": tid, "customer_id": cid},
            {"_id": 0, "request_no": 1, "status": 1, "service_category": 1,
              "package_name": 1, "priority": 1, "preferred_date": 1,
              "scheduled_date": 1, "completed_at": 1, "created_at": 1,
              # Iter 138 — surface WHO created + WHO's assigned + vehicle
              "created_by_name": 1, "created_by_id": 1,
              "assigned_staff_name": 1, "assigned_staff_id": 1,
              "assigned_at": 1, "vehicle_number": 1, "vehicle_type": 1,
              "route_job_no": 1},
        ).sort("created_at", -1).to_list(_MAX_SR_HISTORY)
        ctx["recent_invoices"] = await db.invoices.find(
            {"tenant_id": tid, "customer_id": cid},
            {"_id": 0, "invoice_no": 1, "date": 1, "invoice_date": 1,
              "created_at": 1, "amount": 1, "grand_total": 1,
              "balance_due": 1, "payment_status": 1, "status": 1,
              # Iter 138 — creator + field-staff who collected
              "created_by_name": 1, "created_by_id": 1,
              "field_staff_name": 1, "field_staff_id": 1,
              "total": 1},
        ).sort("date", -1).to_list(_MAX_INVOICE_HISTORY)
        # Pending collections = tasks in pending/in_progress for future dates
        # OR overdue (backlog) tasks for this customer.
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        ctx["pending_collections"] = await db.tasks.find(
            {"tenant_id": tid, "customer_id": cid,
              "status": {"$in": ["pending", "in_progress"]}},
            {"_id": 0, "date": 1, "status": 1, "sr_request_no": 1,
              "assigned_staff_name": 1, "route_job_no": 1},
        ).sort("date", 1).to_list(10)
        ctx["pending_collections_today"] = today
        ctx["past_tickets"] = await db.tickets.find(
            {"tenant_id": tid, "customer_id": cid,
              "id": {"$ne": ticket["id"]}},
            {"_id": 0, "ticket_no": 1, "issue": 1, "status": 1,
              "priority": 1, "tags": 1, "created_at": 1,
              "resolved_at": 1},
        ).sort("created_at", -1).to_list(_MAX_PAST_TICKETS)
    return ctx


_PROMPT_SYSTEM = """You are Rigo AI, the customer-care triage agent for Rescigo — a waste-management + public-health SaaS in Kerala, India. You investigate a customer's fresh complaint against their service history and produce a structured triage record.

STRICT RULES:
- Reply with a SINGLE valid JSON object. No prose outside JSON.
- Do NOT invent facts. Only use what's in the provided context.
- `suggested_reply` MUST be in ENGLISH (professional, warm, brand-neutral). Do NOT mix Malayalam unless the ticket body itself is Malayalam — in that case still write the English version here; a translation is generated separately on demand. Be short and specific to THIS ticket — mention the ticket_no.
- `priority` decision matrix:
    high     → payment stuck > 30d, hygiene/health hazard, VIP tag, angry mood, repeat complaint
    medium   → collection delay 1-7d, billing mistake, missed pickup
    low      → info/status query, general feedback
- `tag` = short kebab-case category, e.g. missed-collection, over-billing, bag-quality, staff-behaviour, service-info, refund-request, complaint-followup
- `sentiment` ∈ {angry, upset, neutral, positive}
- `investigation_report` (max 6 short lines) is admin-visible — plain text. When the context shows an assigned field staff or vehicle for a recent SR, ALWAYS include those details in this report — staff need to see "who did what" without opening the SR page.
- `superadmin_report` is a strict Root-Cause block using these headers exactly:
    WHOSE MISTAKE:
    HOW:
    WHAT:
    WHY:
    WHO SHOULD RESOLVE:
    ACTION:
  Keep each line under 25 words. If unclear, write "insufficient data — needs manual review".
"""

_PROMPT_USER_TMPL = """A new ticket arrived. Analyse it against the customer's history and reply with the JSON.

TICKET:
  ticket_no: {ticket_no}
  issue: {issue}
  channel: {channel}
  mood: {mood}
  tags: {tags}
  customer_status_note: {customer_status}

CUSTOMER HISTORY (compact):
{context_json}

Return JSON with keys exactly: priority, tag, sentiment, summary, investigation_report, superadmin_report, suggested_reply
"""


def _parse_json(txt: str) -> Optional[dict]:
    """LLMs sometimes fence the JSON. Strip common wrappers and try."""
    s = (txt or "").strip()
    if s.startswith("```"):
        # remove first fence line and last ```
        parts = s.split("```")
        for p in parts:
            p = p.strip()
            if p.startswith("json"):
                p = p[4:].strip()
            if p.startswith("{"):
                s = p
                break
    # try direct
    try:
        return json.loads(s)
    except Exception:  # noqa: BLE001
        pass
    # look for first {...} block
    m = re.search(r"\{[\s\S]*\}", s)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:  # noqa: BLE001
            return None
    return None


async def _run_llm(ticket: dict, context: dict) -> Optional[dict]:
    try:
        from emergentintegrations.llm.chat import LlmChat, UserMessage
    except ImportError:
        log.warning("emergentintegrations not installed — skipping AI triage")
        return None
    api_key = os.environ.get("EMERGENT_LLM_KEY")
    if not api_key:
        log.warning("EMERGENT_LLM_KEY not set — skipping AI triage")
        return None

    provider, model = DEFAULT_MODEL.split(":", 1) if ":" in DEFAULT_MODEL \
        else ("gemini", "gemini-3-flash-preview")

    chat = LlmChat(
        api_key=api_key,
        session_id=f"crm-triage-{ticket['id']}",
        system_message=_PROMPT_SYSTEM,
    ).with_model(provider, model)

    context_compact = json.dumps(context, default=str)[:6000]  # cap context
    user_msg = UserMessage(text=_PROMPT_USER_TMPL.format(
        ticket_no=ticket.get("ticket_no", ""),
        issue=(ticket.get("issue") or "")[:1500],
        channel=ticket.get("channel") or ticket.get("source") or "unknown",
        mood=ticket.get("mood") or "unknown",
        tags=", ".join(ticket.get("tags") or []) or "—",
        customer_status=(context.get("customer") or {}).get("status") or "—",
        context_json=context_compact,
    ))
    try:
        text = await chat.send_message(user_msg)
    except Exception as e:  # noqa: BLE001
        log.warning("CRM AI triage LLM call failed: %s", e)
        return None
    result = _parse_json(text)
    if not result:
        log.warning("CRM AI triage returned unparseable output: %s", text[:200])
        return None
    result["_model"] = f"{provider}:{model}"
    return result


async def _get_auto_reply_enabled(tenant_id: str) -> bool:
    row = await db.tenant_settings.find_one(
        {"tenant_id": tenant_id, "key": "crm_ai_auto_reply"},
        {"_id": 0, "value": 1},
    )
    return bool(row and row.get("value") is True)


async def _translate_reply(english_text: str, language: str) -> Optional[str]:
    """Iter 138 — Translate an English suggested reply into Malayalam
    or produce a bilingual (English + Malayalam) variant. Uses the
    same LLM stack as triage; cheap because it's a single short call."""
    try:
        from emergentintegrations.llm.chat import LlmChat, UserMessage
    except ImportError:
        log.warning("emergentintegrations not installed — skipping translation")
        return None
    api_key = os.environ.get("EMERGENT_LLM_KEY")
    if not api_key:
        log.warning("EMERGENT_LLM_KEY not set — skipping translation")
        return None
    provider, model = DEFAULT_MODEL.split(":", 1) if ":" in DEFAULT_MODEL \
        else ("gemini", "gemini-3-flash-preview")
    if language == "ml":
        instruction = (
            "Translate the following English customer-support reply into "
            "clear, natural Malayalam. Preserve the ticket reference "
            "number verbatim. Keep the tone warm, professional, and "
            "brand-neutral. Output ONLY the Malayalam translation — no "
            "English, no notes, no markdown."
        )
    else:  # both
        instruction = (
            "Below is an English customer-support reply. Produce a "
            "bilingual response in this exact format:\n\n"
            "<English paragraph verbatim>\n\n"
            "───\n\n"
            "<Same message in natural Malayalam>\n\n"
            "Preserve the ticket reference number in both halves. Keep "
            "the tone warm, professional, and brand-neutral. Output "
            "ONLY the two paragraphs separated by ───, no headers, no "
            "markdown."
        )
    system_msg = (
        "You are a translation assistant for a Kerala-based waste-management "
        "SaaS. You never add commentary — output only what the instructions request."
    )
    chat = LlmChat(
        api_key=api_key,
        session_id=f"crm-translate-{language}",
        system_message=system_msg,
    ).with_model(provider, model)
    user_msg = UserMessage(text=f"{instruction}\n\nENGLISH:\n{english_text}")
    try:
        out = await chat.send_message(user_msg)
    except Exception as e:  # noqa: BLE001
        log.warning("CRM AI translation LLM call failed: %s", e)
        return None
    return (out or "").strip()


async def _rewrite_reply(draft_text: str, tone: str = "professional") -> Optional[str]:
    """Iter 208 — Magic Rewrite: takes a rough staff draft and rewrites it
    into a polished customer-care reply. Reuses the same Emergent LLM
    Key stack as the triage service so we don't add a new integration.

    Tones supported (best-effort — the LLM adapts):
      - professional      (default): warm, brand-neutral, clear
      - empathetic        : acknowledges feelings, apologetic
      - formal_apologetic : formal register, strong apology (complaints)
      - concise           : short, factual, no fluff
      - friendly          : casual, warm, positive
    """
    try:
        from emergentintegrations.llm.chat import LlmChat, UserMessage
    except ImportError:
        log.warning("emergentintegrations not installed — skipping rewrite")
        return None
    api_key = os.environ.get("EMERGENT_LLM_KEY")
    if not api_key:
        log.warning("EMERGENT_LLM_KEY not set — skipping rewrite")
        return None
    text = (draft_text or "").strip()
    if not text:
        return None
    provider, model = DEFAULT_MODEL.split(":", 1) if ":" in DEFAULT_MODEL \
        else ("gemini", "gemini-3-flash-preview")

    tone_map = {
        "professional": "warm, professional and brand-neutral customer-care tone. Clear and concise.",
        "empathetic":   "empathetic tone that acknowledges the customer's feelings before addressing the issue.",
        "formal_apologetic": "formal register with a sincere apology upfront (for genuine complaints).",
        "concise":      "very short, factual tone — no fluff, straight to the point.",
        "friendly":     "friendly, casual but respectful tone.",
    }
    tone_key = (tone or "professional").strip().lower().replace("-", "_")
    tone_desc = tone_map.get(tone_key, tone_map["professional"])

    system_msg = (
        "You are Rigo AI, a professional customer-care writing assistant "
        "for Rescigo — a waste-management + public-health SaaS in Kerala, "
        "India. You rewrite rough support-agent drafts into polished replies "
        "the customer will read. STRICT RULES:\n"
        "- Preserve the FACTS from the draft. Do NOT invent new facts, "
        "amounts, dates, ticket numbers, names or promises.\n"
        "- Fix grammar, spelling and tone. Remove slang, jargon, and "
        "internal notes.\n"
        "- Keep it short (2-5 sentences) unless the draft is clearly long.\n"
        "- If the draft already contains a ticket reference (e.g. TKT-…), "
        "keep it verbatim.\n"
        "- Output ONLY the rewritten reply text. No headers, no markdown, "
        "no commentary, no quotes around the output."
    )
    user_msg = UserMessage(text=(
        f"Rewrite the following support-agent draft into a {tone_desc}\n\n"
        f"DRAFT:\n{text}"
    ))
    chat = LlmChat(
        api_key=api_key,
        session_id=f"crm-rewrite-{tone_key}",
        system_message=system_msg,
    ).with_model(provider, model)
    try:
        out = await chat.send_message(user_msg)
    except Exception as e:  # noqa: BLE001
        log.warning("CRM AI rewrite LLM call failed: %s", e)
        return None
    return (out or "").strip().strip('"').strip("'")


async def _post_ai_suggested_reply(ticket: dict, body: str) -> None:
    """When auto-reply is enabled, mirror the suggested reply as a
    system-authored ticket reply so the customer sees it immediately."""
    tid = ticket["tenant_id"]
    now = now_iso()
    reply = {
        "id": new_id(), "tenant_id": tid, "ticket_id": ticket["id"],
        "author_type": "system",
        "author_id": "system.ai_reply",
        "author_name": "Rigo · AI",
        "body": body,
        "template_id": None,
        "is_ai_reply": True,
        "created_at": now,
    }
    await db.ticket_replies.insert_one(reply)
    await db.tickets.update_one(
        {"id": ticket["id"], "tenant_id": tid},
        {"$set": {"updated_at": now, "ai_reply_sent_at": now},
         "$push": {"activity_log": {
             "at": now, "by": "system", "by_name": "Rigo · AI",
             "kind": "ai_reply", "from": None, "to": None,
             "note": body[:160],
         }}},
    )


async def run_ticket_ai_triage(ticket_id: str, tenant_id: str) -> None:
    """Background entry point — runs both stages. Never raises: the
    ticket must always be created successfully even if AI is down."""
    try:
        ticket = await db.tickets.find_one(
            {"id": ticket_id, "tenant_id": tenant_id}, {"_id": 0},
        )
        if not ticket:
            return
        # ---- Stage 1 — Auto-ack (blocking; cheap)
        try:
            await post_auto_ack(ticket)
        except Exception as e:  # noqa: BLE001
            log.warning("auto-ack failed for %s: %s", ticket_id, e)

        # ---- Stage 2 — AI investigation
        # Re-fetch to include the just-inserted ack in the timeline if
        # needed; not strictly required but keeps state consistent.
        ticket = await db.tickets.find_one(
            {"id": ticket_id, "tenant_id": tenant_id}, {"_id": 0},
        )
        if not ticket:
            return
        context = await _gather_context(ticket)
        analysis = await _run_llm(ticket, context)

        if not analysis:
            # Best-effort: still record that we tried, so the UI shows a
            # "regenerate" button instead of an infinite spinner.
            await db.ticket_ai_analysis.update_one(
                {"ticket_id": ticket_id, "tenant_id": tenant_id},
                {"$set": {"status": "failed",
                          "generated_at": now_iso()}},
                upsert=True,
            )
            return

        analysis_doc = {
            "id": new_id(),
            "ticket_id": ticket_id,
            "tenant_id": tenant_id,
            "status": "ready",
            "priority": analysis.get("priority") or "medium",
            "tag": (analysis.get("tag") or "").strip().lower(),
            "sentiment": analysis.get("sentiment") or "neutral",
            "summary": (analysis.get("summary") or "").strip(),
            "investigation_report":
                (analysis.get("investigation_report") or "").strip(),
            "superadmin_report":
                (analysis.get("superadmin_report") or "").strip(),
            "suggested_reply":
                (analysis.get("suggested_reply") or "").strip(),
            # Iter 138 — reply language variants are generated on demand.
            "suggested_reply_language": "en",
            "suggested_reply_ml": "",
            "suggested_reply_bilingual": "",
            # Iter 138 — persist compact activity snapshot so the AI
            # Analysis panel can show "who created / assigned / vehicle"
            # without a separate lookup.
            "recent_srs": context.get("recent_srs") or [],
            "recent_invoices": context.get("recent_invoices") or [],
            "model": analysis.get("_model"),
            "generated_at": now_iso(),
            "sent_as_reply": False,
        }
        await db.ticket_ai_analysis.replace_one(
            {"ticket_id": ticket_id, "tenant_id": tenant_id},
            analysis_doc, upsert=True,
        )

        # Reflect priority/tag onto the ticket so lists and filters
        # inherit them without a join.
        ticket_patch = {"ai_priority": analysis_doc["priority"],
                        "ai_tag": analysis_doc["tag"],
                        "ai_sentiment": analysis_doc["sentiment"],
                        "ai_analysis_at": analysis_doc["generated_at"]}
        await db.tickets.update_one(
            {"id": ticket_id, "tenant_id": tenant_id},
            {"$set": ticket_patch,
             "$push": {"activity_log": {
                 "at": now_iso(), "by": "system", "by_name": "Rigo · AI",
                 "kind": "ai_analysis",
                 "from": None, "to": None,
                 "note": f"priority={analysis_doc['priority']} tag={analysis_doc['tag']} sentiment={analysis_doc['sentiment']}",
             }}},
        )

        # Optional auto-send
        if await _get_auto_reply_enabled(tenant_id):
            if analysis_doc["suggested_reply"]:
                try:
                    await _post_ai_suggested_reply(
                        ticket, analysis_doc["suggested_reply"],
                    )
                    await db.ticket_ai_analysis.update_one(
                        {"ticket_id": ticket_id, "tenant_id": tenant_id},
                        {"$set": {"sent_as_reply": True,
                                    "sent_as_reply_at": now_iso()}},
                    )
                except Exception as e:  # noqa: BLE001
                    log.warning("AI auto-reply post failed: %s", e)
    except Exception as e:  # noqa: BLE001
        # Absolute safety net — never let AI errors surface as 500s.
        log.exception("CRM AI triage crashed for ticket=%s: %s", ticket_id, e)


def kickoff(ticket_id: str, tenant_id: str) -> None:
    """Fire-and-forget wrapper used by ticket-creation endpoints."""
    try:
        asyncio.create_task(run_ticket_ai_triage(ticket_id, tenant_id))
    except RuntimeError:
        # No event loop (e.g., during tests) — skip silently.
        pass
