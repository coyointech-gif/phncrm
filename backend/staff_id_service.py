"""Staff ID Generator — mirrors customer_id_service.

Format: [Role2][YY][M][####]
  Role2 = 2-letter uppercase role code (CO, DR, SU for collector/driver/supervisor)
  YY    = 2-digit year
  M     = A..L month letter
  ####  = 4-digit zero-padded sequence, resets per (tenant, role_code, year, month)

Concurrency-safe via MongoDB `find_one_and_update` + upsert on a unique compound
index over (tenant_id, role_code, year, month).
"""
from datetime import datetime, timezone
from typing import Optional

from pymongo import ASCENDING, ReturnDocument

from core import db, new_id

_MONTH_ALPHA = "ABCDEFGHIJKL"
_ROLE_PREFIX = {
    "field_staff": "FS",
    "supervisor": "SU",
    # Office-side roles (admin panel users)
    "office": "OF",
    "office_staff": "OF",
    "manager": "MG",
    "hr": "HR",
    # Legacy aliases
    "collector": "FS",
    "driver": "FS",
}


def _role_prefix(role: str) -> str:
    return _ROLE_PREFIX.get((role or "").lower(), (role or "ST")[:2].upper())


_index_ready = False


async def _ensure_index() -> None:
    await db.staff_id_sequences.create_index(
        [("tenant_id", ASCENDING),
         ("role_code", ASCENDING),
         ("year", ASCENDING),
         ("month", ASCENDING)],
        unique=True, name="uniq_staff_seq",
    )


async def generate_staff_code(tenant_id: str, role: str,
                                when: Optional[datetime] = None) -> str:
    global _index_ready
    if not _index_ready:
        await _ensure_index()
        _index_ready = True

    prefix = _role_prefix(role)
    now = (when or datetime.now(timezone.utc)).astimezone(timezone.utc)
    year_2 = now.year % 100
    month_letter = _MONTH_ALPHA[now.month - 1]

    doc = await db.staff_id_sequences.find_one_and_update(
        {"tenant_id": tenant_id, "role_code": prefix,
         "year": year_2, "month": now.month},
        {"$inc": {"next_seq": 1},
         "$setOnInsert": {"id": new_id(), "created_at": now.isoformat()},
         "$set": {"updated_at": now.isoformat()}},
        upsert=True, return_document=ReturnDocument.AFTER,
        projection={"_id": 0},
    )
    seq = int(doc["next_seq"])
    return f"{prefix}{year_2:02d}{month_letter}{seq:04d}"
