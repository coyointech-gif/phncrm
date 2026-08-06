"""Iter 148 · Smart Customer Profile — extracts structured data from
chat conversations in the background so a rich profile is preserved
even when chat messages are deleted.

Schema mirrors the fields Rescigo wants captured (household, service,
baby care, adult care, healthcare interest, customer preferences).

Extraction runs asynchronously after each customer message via
`schedule_extraction(...)`. Multiple extractions merge — later values
win only when they are non-empty; existing values are never blanked
out by an empty LLM response.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any, Optional

from motor.motor_asyncio import AsyncIOMotorDatabase

log = logging.getLogger("rescigo.smart_profile")

_MODEL = os.environ.get("SMART_PROFILE_MODEL", "gemini:gemini-3-flash-preview")
_MAX_MSGS = 30            # window of recent messages we feed the LLM
_MAX_TEXT = 6000          # cap combined text passed to LLM
_MIN_MSG_LEN = 3          # ignore trivial "ok"/"hi"


# ── Blank schema (source of truth) ───────────────────────────────
BLANK_PROFILE: dict[str, Any] = {
    "household": {
        "full_name": None, "mobile_number": None, "email": None,
        "address": None, "location_gps": None,
        "residence_type": None,   # residential | commercial
    },
    "service": {
        "waste_types": [],
        "collection_frequency": None,
        "approximate_quantity": None,
        "preferred_pickup_day": None,
        "preferred_pickup_time": None,
        "vehicle_accessibility": None,
    },
    "baby_care": {
        "first_name": None, "age_group": None,
        "weekly_diaper_usage": None,
    },
    "adult_care": {
        "relationship_to_patient": None,
        "weekly_diaper_usage": None,
    },
    "healthcare_interest": {
        "home_nursing": False, "physiotherapy": False,
        "lab_tests": False, "doctor_visits": False,
        "palliative_care": False, "medical_equipment": False,
        "other_services": None,
    },
    "customer_preferences": None,
}


def _merge(base: dict, incoming: dict) -> dict:
    """Deep-merge: only replace when incoming has a non-empty value.
    Lists are unioned (dedupe, case-insensitive on strings)."""
    for k, v in (incoming or {}).items():
        if v in (None, "", [], {}):
            continue
        cur = base.get(k)
        if isinstance(v, dict) and isinstance(cur, dict):
            base[k] = _merge(cur, v)
        elif isinstance(v, list):
            existing = cur if isinstance(cur, list) else []
            seen = {(x.lower() if isinstance(x, str) else x) for x in existing}
            for item in v:
                key = item.lower() if isinstance(item, str) else item
                if key not in seen:
                    existing.append(item)
                    seen.add(key)
            base[k] = existing
        else:
            base[k] = v
    return base


def _empty_like_blank() -> dict:
    return json.loads(json.dumps(BLANK_PROFILE))


_EXTRACT_PROMPT = """You extract structured customer data from a Rescigo
CRM chat conversation. Return ONLY strict JSON matching this schema
(never invent facts, never guess). Use null for unknown fields:

{
  "household": {
    "full_name": string|null,
    "mobile_number": string|null,
    "email": string|null,
    "address": string|null,
    "location_gps": string|null,
    "residence_type": "residential"|"commercial"|null
  },
  "service": {
    "waste_types": [string],                 // e.g. ["Baby Diapers","Sanitary Pads"]
    "collection_frequency": string|null,     // weekly|alternate|monthly|on_demand
    "approximate_quantity": string|null,     // free text, e.g. "10-20 diapers/week"
    "preferred_pickup_day": string|null,
    "preferred_pickup_time": string|null,
    "vehicle_accessibility": string|null     // e.g. "2 Wheeler","4 Wheeler"
  },
  "baby_care": {
    "first_name": string|null,
    "age_group": string|null,                // "0-6 months","6-12 months","1-2 years","2-3 years","Above 3 years"
    "weekly_diaper_usage": string|null       // "5-10","10-20","20-40","40+"
  },
  "adult_care": {
    "relationship_to_patient": string|null,  // yourself|parent|grandparent|family_member|someone_else
    "weekly_diaper_usage": string|null
  },
  "healthcare_interest": {
    "home_nursing": true|false,
    "physiotherapy": true|false,
    "lab_tests": true|false,
    "doctor_visits": true|false,
    "palliative_care": true|false,
    "medical_equipment": true|false,
    "other_services": string|null
  },
  "customer_preferences": string|null        // free-text preferences the customer stated
}

Rules:
- If a fact wasn't stated by the customer in this chunk, use null (or [] / false).
- Never fabricate. Prefer null over guessing.
- Return ONLY the JSON object, no code fences, no commentary.
"""


async def _run_llm(text: str) -> Optional[dict]:
    try:
        from emergentintegrations.llm.chat import LlmChat, UserMessage
    except ImportError:
        log.warning("emergentintegrations not installed — smart profile disabled")
        return None
    api_key = os.environ.get("EMERGENT_LLM_KEY")
    if not api_key:
        log.warning("EMERGENT_LLM_KEY not set — smart profile disabled")
        return None
    provider, model = _MODEL.split(":", 1) if ":" in _MODEL \
        else ("gemini", "gemini-3-flash-preview")
    chat = LlmChat(
        api_key=api_key,
        session_id=f"smart-profile-{datetime.now().timestamp()}",
        system_message=_EXTRACT_PROMPT,
    ).with_model(provider, model)
    try:
        raw = await chat.send_message(UserMessage(text=text))
    except Exception as e:  # noqa: BLE001
        log.warning("smart profile LLM call failed: %s", e)
        return None
    if not raw:
        return None
    # Strip code fences if the model added them.
    s = raw.strip()
    s = re.sub(r"^```(?:json)?\s*", "", s)
    s = re.sub(r"\s*```$", "", s)
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        # Try to salvage the first {...} object.
        m = re.search(r"\{.*\}", s, flags=re.DOTALL)
        if not m:
            log.warning("smart profile LLM returned non-JSON: %s", s[:200])
            return None
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            log.warning("smart profile LLM JSON salvage failed")
            return None


async def _load_recent_messages(db: AsyncIOMotorDatabase,
                                  conversation_id: str) -> list[dict]:
    rows = await db.chat_messages.find(
        {"conversation_id": conversation_id,
         "sender": {"$in": ["customer", "staff", "bot"]}},
        {"_id": 0, "sender": 1, "text": 1, "created_at": 1},
    ).sort("created_at", -1).to_list(_MAX_MSGS)
    return list(reversed(rows))   # oldest-first


def _format_messages(rows: list[dict]) -> str:
    parts: list[str] = []
    total = 0
    for r in rows:
        t = (r.get("text") or "").strip()
        if len(t) < _MIN_MSG_LEN:
            continue
        line = f"{r.get('sender','?').upper()}: {t}"
        if total + len(line) + 1 > _MAX_TEXT:
            break
        parts.append(line)
        total += len(line) + 1
    return "\n".join(parts)


async def extract_and_save(
    db: AsyncIOMotorDatabase,
    tenant_id: str,
    customer_id: Optional[str],
    conversation_id: str,
) -> Optional[dict]:
    """Pull the latest messages, ask the LLM for structured data, and
    merge into `customer_smart_profile`. Returns the merged profile,
    or None if nothing was extracted / customer is missing."""
    if not customer_id:
        return None
    msgs = await _load_recent_messages(db, conversation_id)
    if not msgs:
        return None
    text = _format_messages(msgs)
    if not text or len(text) < 20:
        return None
    parsed = await _run_llm(text)
    if not parsed or not isinstance(parsed, dict):
        return None
    existing = await db.customer_smart_profile.find_one(
        {"tenant_id": tenant_id, "customer_id": customer_id}, {"_id": 0},
    ) or {"tenant_id": tenant_id, "customer_id": customer_id,
           "profile": _empty_like_blank(), "history": []}
    base = existing.get("profile") or _empty_like_blank()
    merged = _merge(base, parsed)
    now = datetime.now(timezone.utc).isoformat()
    history = (existing.get("history") or [])[-19:]  # keep last 20
    history.append({
        "at": now,
        "conversation_id": conversation_id,
        "source": "chat_ai_extractor",
    })
    await db.customer_smart_profile.update_one(
        {"tenant_id": tenant_id, "customer_id": customer_id},
        {"$set": {"profile": merged,
                    "updated_at": now,
                    "history": history}},
        upsert=True,
    )
    return merged


def schedule_extraction(
    db: AsyncIOMotorDatabase,
    tenant_id: str,
    customer_id: Optional[str],
    conversation_id: str,
) -> None:
    """Fire-and-forget wrapper — safe to call from any request handler.
    Errors are logged, never propagated."""
    if not customer_id:
        return

    async def _run() -> None:
        try:
            await extract_and_save(db, tenant_id, customer_id, conversation_id)
        except Exception as e:  # noqa: BLE001
            log.warning("smart profile extraction failed: %s", e)

    try:
        asyncio.get_running_loop().create_task(_run())
    except RuntimeError:
        # Not inside an event loop (unlikely — but be safe).
        pass
