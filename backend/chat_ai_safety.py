"""Iter 140 · Chat AI safety + knowledge base helpers.

- Sensitive-data guard (inbound + outbound) with a tenant-editable
  keyword blocklist ('chat_ai_blocked_terms').
- Malware / hack / spam heuristic.
- Knowledge base retrieval ('chat_ai_knowledge').
- Safety event logging ('chat_ai_safety_events').
"""
from __future__ import annotations
import re
import logging
from typing import Optional

from core import db

log = logging.getLogger("rescigo.chat_ai.safety")


# Default sensitive patterns — always applied even if the admin blocklist
# is empty. Emails, 5-6 digit OTPs, common OTP/password mentions,
# ridiculously long numbers (bank-account / card).
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_OTP_RE = re.compile(r"(?<![A-Za-z0-9\-₹.,/])\d{5,6}(?![\d\-.,/])")
_LONG_DIGITS_RE = re.compile(r"\b\d{10,}\b")
_PASSWORD_RE = re.compile(r"\b(password|passwd|pwd|pin|otp|cvv)\b", re.IGNORECASE)

# Malware / hack / spam keywords.
_HACK_KEYWORDS = [
    "sql injection", "sqli", "xss", "csrf", "exploit", "rce",
    "reverse shell", "metasploit", "shellcode", "brute force",
    "malware", "trojan", "ransomware", "cracked", "keygen",
    "phishing", "onion.link", ".onion",
]
_SPAM_KEYWORDS = [
    "crypto pump", "viagra", "cialis", "porn", "escort",
    "bitcoin giveaway", "click this link", "adult content",
    "casino bonus", "loan approved",
]
_HACK_RE = re.compile("|".join(re.escape(k) for k in _HACK_KEYWORDS), re.IGNORECASE)
_SPAM_RE = re.compile("|".join(re.escape(k) for k in _SPAM_KEYWORDS), re.IGNORECASE)
_URL_RE = re.compile(r"https?://\S+")
_BASE64_RE = re.compile(r"[A-Za-z0-9+/]{60,}={0,2}")


async def _tenant_blocklist(tenant_id: str) -> list[str]:
    rows = await db.chat_ai_blocked_terms.find(
        {"tenant_id": tenant_id, "active": {"$ne": False}},
        {"_id": 0, "term": 1},
    ).to_list(500)
    return [r["term"] for r in rows if r.get("term")]


def _matches_terms(text: str, terms: list[str]) -> Optional[str]:
    if not text or not terms:
        return None
    low = text.lower()
    for t in terms:
        if not t:
            continue
        if t.lower() in low:
            return t
    return None


async def scan_inbound(text: str, tenant_id: str) -> Optional[dict]:
    """Scan a customer message for sensitive/hack/spam patterns. Returns
    a `{reason, matched}` dict when the AI must NOT reply (and the chat
    should be flagged), or None when it is safe to continue."""
    if not text:
        return None
    low = text.lower()

    if _PASSWORD_RE.search(text):
        return {"reason": "sensitive_data", "matched": "password/otp/pin token"}
    if _EMAIL_RE.search(text):
        return {"reason": "sensitive_data", "matched": "email address"}
    # Standalone 4-6 digit codes look like OTPs / PIN codes.
    if _OTP_RE.search(text):
        return {"reason": "sensitive_data", "matched": "otp-like code"}
    # 10+ consecutive digits looks like a phone / card / bank number
    if _LONG_DIGITS_RE.search(text):
        return {"reason": "sensitive_data", "matched": "long numeric sequence"}
    if _HACK_RE.search(low):
        m = _HACK_RE.search(low)
        return {"reason": "hack_attempt", "matched": (m.group(0) if m else "hack keyword")}
    if _SPAM_RE.search(low):
        m = _SPAM_RE.search(low)
        return {"reason": "spam", "matched": (m.group(0) if m else "spam keyword")}
    if len(_URL_RE.findall(text)) >= 3:
        return {"reason": "spam", "matched": "excessive URLs"}
    if _BASE64_RE.search(text):
        return {"reason": "malware_payload", "matched": "base64 blob"}

    blocklist = await _tenant_blocklist(tenant_id)
    hit = _matches_terms(text, blocklist)
    if hit:
        return {"reason": "custom_blocklist", "matched": hit}
    return None


async def redact_outbound(text: str, tenant_id: str) -> tuple[str, bool]:
    """Redact PII from AI-generated replies before we send them. Returns
    `(cleaned_text, was_modified)`. If the reply becomes suspiciously
    short after redaction we drop the reply entirely (caller decides)."""
    if not text:
        return text, False
    cleaned = text
    modified = False

    def _sub(regex, replacement):
        nonlocal cleaned, modified
        new_cleaned, count = regex.subn(replacement, cleaned)
        if count:
            modified = True
        cleaned = new_cleaned

    _sub(_EMAIL_RE, "[redacted]")
    _sub(_LONG_DIGITS_RE, "[redacted]")
    _sub(_OTP_RE, "[redacted]")

    # Custom blocklist — also redact if the AI tries to surface them.
    blocklist = await _tenant_blocklist(tenant_id)
    for t in blocklist:
        if not t:
            continue
        pattern = re.compile(re.escape(t), re.IGNORECASE)
        new_cleaned, count = pattern.subn("[redacted]", cleaned)
        if count:
            modified = True
        cleaned = new_cleaned
    return cleaned, modified


async def load_knowledge_snippets(tenant_id: str, limit: int = 20) -> list[dict]:
    """Return active knowledge-base entries for injection into the AI
    prompt. Sorted by most recently updated so admins can iterate."""
    rows = await db.chat_ai_knowledge.find(
        {"tenant_id": tenant_id, "active": {"$ne": False}},
        {"_id": 0, "title": 1, "body": 1, "tags": 1, "updated_at": 1},
    ).sort("updated_at", -1).to_list(limit)
    return rows


async def log_safety_event(tenant_id: str, conversation_id: str,
                             customer_id: Optional[str],
                             reason: str, matched: str,
                             direction: str = "inbound") -> None:
    from datetime import datetime, timezone
    await db.chat_ai_safety_events.insert_one({
        "tenant_id": tenant_id,
        "conversation_id": conversation_id,
        "customer_id": customer_id,
        "reason": reason,
        "matched": matched[:200] if matched else None,
        "direction": direction,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })


SAFETY_HANDOFF_MESSAGE = (
    "For your security we don't discuss passwords, OTPs, or personal "
    "identifiers in chat. A senior staff member from Rescigo will "
    "contact you shortly to help. Thank you for your patience."
)
