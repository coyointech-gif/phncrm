"""Customer data normalization helpers.

Phone → '91XXXXXXXXXX' (E.164-ish, India default country code).
Email → lowercased, trimmed, or None.
Name  → lowercased, whitespace collapsed, stripped.

Keep these pure functions — no DB access — so they stay unit-testable.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Optional

DEFAULT_COUNTRY_CODE = "91"  # India
_PHONE_STRIP = re.compile(r"[\s\-\(\)\.]+")
_NAME_WS = re.compile(r"\s+")


def normalize_phone(raw: Optional[str]) -> Optional[str]:
    """Return canonical '91XXXXXXXXXX' or None if we can't produce a valid form.

    Rules:
      - Strip spaces, dashes, parens, dots.
      - Drop a leading '+'.
      - Drop a single leading '0' (domestic India prefix).
      - If the remainder is 10 digits, prepend '91'.
      - If the remainder already starts with '91' and is 12 digits, keep it.
      - Otherwise, keep only digits and return as-is (best-effort).
    """
    if not raw:
        return None
    s = _PHONE_STRIP.sub("", str(raw)).strip()
    if s.startswith("+"):
        s = s[1:]
    # Keep only digits
    s = re.sub(r"\D", "", s)
    if not s:
        return None
    # Drop a single leading 0
    if s.startswith("0"):
        s = s[1:]
    if len(s) == 10:
        return DEFAULT_COUNTRY_CODE + s
    if len(s) == 12 and s.startswith(DEFAULT_COUNTRY_CODE):
        return s
    # fallback — keep whatever we have (probably international)
    return s or None


def normalize_email(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    s = str(raw).strip().lower()
    # naive sanity — must contain '@' and a dot after it
    if "@" not in s or "." not in s.split("@", 1)[-1]:
        return None
    return s


def normalize_name(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    s = _NAME_WS.sub(" ", str(raw).strip().lower())
    return s or None


def name_similarity(a: Optional[str], b: Optional[str]) -> float:
    """Return similarity ratio 0..1 using difflib. Both inputs are normalized
    internally to keep the scorer case-/whitespace-insensitive."""
    na, nb = normalize_name(a), normalize_name(b)
    if not na or not nb:
        return 0.0
    return SequenceMatcher(None, na, nb).ratio()
