"""Customer duplicate-detection queries.

- Hard duplicate: same normalized phone (DB-enforced unique).
- Soft duplicate: email match, or name-similarity ≥ 0.85 with same ward.

Returns small shaped dicts so callers can render them directly.
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from core import db
from customer_normalize import name_similarity

SOFT_NAME_THRESHOLD = 0.85
_READ_FIELDS = {
    "_id": 0,
    "id": 1, "name": 1, "phone": 1, "phone_normalized": 1,
    "email": 1, "email_normalized": 1,
    "name_normalized": 1, "ward_id": 1, "lsgd_id": 1,
    "status": 1, "customer_code": 1,
}


async def find_hard_duplicates(tenant_id: str, phone_normalized: Optional[str],
                                 exclude_id: Optional[str] = None) -> List[dict]:
    if not phone_normalized:
        return []
    q: dict = {"tenant_id": tenant_id, "phone_normalized": phone_normalized}
    if exclude_id:
        q["id"] = {"$ne": exclude_id}
    return await db.customers.find(q, _READ_FIELDS).to_list(5)


async def find_soft_duplicates(
    tenant_id: str,
    email_normalized: Optional[str],
    name_normalized: Optional[str],
    ward_id: Optional[str],
    exclude_id: Optional[str] = None,
) -> List[dict]:
    """Return list of soft-duplicate hits with a `reasons` list attached."""
    hits: dict[str, dict] = {}

    # A) email exact match (different phone)
    if email_normalized:
        q: dict = {"tenant_id": tenant_id, "email_normalized": email_normalized}
        if exclude_id:
            q["id"] = {"$ne": exclude_id}
        async for c in db.customers.find(q, _READ_FIELDS):
            hits.setdefault(c["id"], dict(c, reasons=[], similarity=None))
            hits[c["id"]]["reasons"].append("email_match")

    # B) name similarity in same ward
    if name_normalized and ward_id:
        q = {"tenant_id": tenant_id, "ward_id": ward_id}
        if exclude_id:
            q["id"] = {"$ne": exclude_id}
        # Bound the search — name scanning is O(N) per ward; typical wards are small
        async for c in db.customers.find(q, _READ_FIELDS).limit(500):
            score = name_similarity(name_normalized, c.get("name_normalized") or c.get("name"))
            if score >= SOFT_NAME_THRESHOLD:
                h = hits.setdefault(c["id"], dict(c, reasons=[], similarity=None))
                h["reasons"].append(f"name_similar_in_ward:{score:.2f}")
                h["similarity"] = max(score, h.get("similarity") or 0)

    return list(hits.values())


async def detect_duplicates(
    tenant_id: str,
    phone_normalized: Optional[str],
    email_normalized: Optional[str],
    name_normalized: Optional[str],
    ward_id: Optional[str],
    exclude_id: Optional[str] = None,
) -> Tuple[dict, dict]:
    """One-shot convenience: returns (hard_block, soft_warning) where each is
    a dict with keys {matched: bool, matches: [...]}.
    """
    hard = await find_hard_duplicates(tenant_id, phone_normalized, exclude_id)
    soft = await find_soft_duplicates(
        tenant_id, email_normalized, name_normalized, ward_id, exclude_id,
    )
    return (
        {"matched": bool(hard), "matches": hard},
        {"matched": bool(soft), "matches": soft},
    )
