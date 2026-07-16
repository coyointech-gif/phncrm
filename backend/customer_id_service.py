"""Customer ID Generation Service.

Format: [LS][YY][M][####]
  LS   = first 2 alpha chars of LSGD name, uppercase
  YY   = last 2 digits of year
  M    = month as letter (A=Jan .. L=Dec)
  #### = 4-digit sequence, resets per (tenant, lsgd_prefix, year, month)

Concurrency safety:
    Uses a single atomic `find_one_and_update` with `$inc` + `upsert=True` on the
    `customer_id_sequences` collection. MongoDB guarantees this operation is
    atomic at the document level — two concurrent callers receive distinct
    post-increment values, so no two customers ever get the same code.

    The unique compound index on
    (tenant_id, lsgd_prefix, year, month)
    additionally prevents any accidental duplicate counter documents.

Public API:
    await generate_customer_code(tenant_id, lsgd_name, when=None) -> str
"""
from datetime import datetime, timezone
from typing import Optional

from pymongo import ASCENDING, ReturnDocument
from fastapi import HTTPException

from core import db, new_id

_MONTH_ALPHA = "ABCDEFGHIJKL"  # Jan..Dec


def _lsgd_prefix(lsgd_name: str) -> str:
    """Return first two alphabetic characters of the LSGD name, uppercased.
    Iter 88 — bulk-import allows customers with an unknown LSGD (mandatory
    fields at import time are just name+phone; ward/lsgd get filled in later
    during verification). We map missing/short LSGD to the ``"XX"`` prefix
    so the customer code stays generatable.
    """
    if not lsgd_name:
        return "XX"
    letters = "".join(ch for ch in lsgd_name.upper() if ch.isalpha())
    if len(letters) < 2:
        return "XX"
    return letters[:2]


async def _ensure_index() -> None:
    """Idempotent — safe to call repeatedly. Called lazily on first use."""
    await db.customer_id_sequences.create_index(
        [("tenant_id", ASCENDING),
         ("lsgd_prefix", ASCENDING),
         ("year", ASCENDING),
         ("month", ASCENDING)],
        unique=True,
        name="uniq_customer_seq",
    )


_index_ready = False


async def generate_customer_code(tenant_id: str, lsgd_name: str,
                                   when: Optional[datetime] = None) -> str:
    """Return the next customer code atomically.

    Raises HTTPException on bad LSGD input.
    """
    global _index_ready
    if not _index_ready:
        await _ensure_index()
        _index_ready = True

    prefix = _lsgd_prefix(lsgd_name)
    now = (when or datetime.now(timezone.utc)).astimezone(timezone.utc)
    year_2 = now.year % 100
    month = now.month
    if not 1 <= month <= 12:
        raise HTTPException(500, f"Invalid month {month}")
    month_letter = _MONTH_ALPHA[month - 1]

    # Atomic upsert + increment. The first caller in a given month creates the
    # row with next_seq = 1; subsequent callers increment.
    doc = await db.customer_id_sequences.find_one_and_update(
        {"tenant_id": tenant_id, "lsgd_prefix": prefix,
         "year": year_2, "month": month},
        {
            "$inc": {"next_seq": 1},
            "$setOnInsert": {
                "id": new_id(),
                "created_at": now.isoformat(),
            },
            "$set": {"updated_at": now.isoformat()},
        },
        upsert=True,
        return_document=ReturnDocument.AFTER,
        projection={"_id": 0},
    )
    seq = int(doc["next_seq"])  # post-increment value
    if seq < 1 or seq > 9999:
        raise HTTPException(
            500,
            f"Customer sequence exhausted for {prefix}{year_2:02d}{month_letter} "
            f"(seq={seq}). Contact support.",
        )
    return f"{prefix}{year_2:02d}{month_letter}{seq:04d}"
