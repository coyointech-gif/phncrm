"""Cross-cluster data sync — pulls entities (currently `field_staff`)
from a configured source cluster into the local cluster.

Design:  pull-based sync with a `since=<iso timestamp>` cursor.
- SOURCE side exposes `GET  /api/sync/staff/pull-source` (auth via
  shared secret in `X-Sync-Token` header).
- TARGET side exposes `POST /api/sync/staff/pull-now` (super-admin
  only) and, if `SYNC_AUTO_ENABLED=true`, runs the pull every
  `SYNC_INTERVAL_MINUTES` minutes in the background.

.env variables (added to backend/.env)
  SYNC_TOKEN               shared secret between clusters
  SYNC_SOURCE_URL          set on TARGET only, points at source cluster
  SYNC_AUTO_ENABLED        "true" | "false"
  SYNC_INTERVAL_MINUTES    default 15

Bidirectional is possible by pointing both clusters at each other, but
we defend against re-import loops via `sync_marker` fingerprinting.
"""
import asyncio
import hashlib
import os
from datetime import datetime, timezone
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from core import (
    db, audit, now_iso, require_roles,
    ROLE_SUPERADMIN,
)
from staff_id_service import generate_staff_code

router = APIRouter(tags=["sync"])

SYNC_TOKEN = os.environ.get("SYNC_TOKEN", "")
SYNC_SOURCE_URL = os.environ.get("SYNC_SOURCE_URL", "").rstrip("/")
SYNC_AUTO_ENABLED = os.environ.get("SYNC_AUTO_ENABLED", "false").lower() == "true"
SYNC_INTERVAL_MINUTES = int(os.environ.get("SYNC_INTERVAL_MINUTES", "15"))

# Fields we sync — everything else (id, tenant_id, timestamps) is
# generated locally to avoid cross-cluster PK conflicts.
_SYNCED_FIELDS = [
    "name", "phone", "email", "role", "staff_code",
    "zone_id", "device_id", "status", "hourly_rate", "base_salary",
    "daily_hours", "address", "emergency_contact", "date_of_joining",
    "deleted_at", "deleted_by",
]


def _fingerprint(doc: dict) -> str:
    """Stable hash of the synced fields so we can detect if a record
    genuinely changed vs. was just echoed back from the other cluster."""
    canonical = "|".join(str(doc.get(k) or "") for k in _SYNCED_FIELDS)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


# ------------------------------------------------------------------
# SOURCE-side endpoint — the OTHER cluster hits this to pull our data.
# ------------------------------------------------------------------
@router.get("/sync/staff/pull-source")
async def sync_staff_source(
    since: Optional[str] = None,
    tenant_id: Optional[str] = None,
    x_sync_token: Optional[str] = Header(None, alias="X-Sync-Token"),
):
    """Return all staff modified since `since` (ISO 8601).  Auth: shared
    secret in `X-Sync-Token`. Callable across clusters."""
    if not SYNC_TOKEN:
        raise HTTPException(503, "Sync disabled on this cluster (SYNC_TOKEN unset)")
    if x_sync_token != SYNC_TOKEN:
        raise HTTPException(401, "Invalid sync token")

    q: dict = {}
    if tenant_id:
        q["tenant_id"] = tenant_id
    if since:
        q["$or"] = [
            {"updated_at": {"$gte": since}},
            {"deleted_at": {"$gte": since}},
            {"created_at": {"$gte": since}},
        ]

    rows = await db.field_staff.find(q, {"_id": 0}).to_list(5000)
    return {
        "cluster": os.environ.get("PUBLIC_APP_URL", "unknown"),
        "generated_at": now_iso(),
        "count": len(rows),
        "records": rows,
    }


# ------------------------------------------------------------------
# TARGET-side — admin-triggered pull. Also called by the background
# loop when SYNC_AUTO_ENABLED=true.
# ------------------------------------------------------------------
class PullResult(BaseModel):
    source_url: str
    fetched: int
    created: int
    updated: int
    skipped: int
    errors: list


async def _pull_from_source(tenant_id: str, since: Optional[str] = None) -> PullResult:
    if not SYNC_SOURCE_URL:
        raise HTTPException(400, "SYNC_SOURCE_URL not configured on this cluster")
    if not SYNC_TOKEN:
        raise HTTPException(400, "SYNC_TOKEN not configured on this cluster")

    params: dict = {"tenant_id": tenant_id}
    if since:
        params["since"] = since
    url = f"{SYNC_SOURCE_URL}/api/sync/staff/pull-source"

    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        try:
            r = await client.get(url, params=params,
                                  headers={"X-Sync-Token": SYNC_TOKEN})
        except httpx.HTTPError as e:
            raise HTTPException(502, f"Cannot reach source: {e}")
        if r.status_code != 200:
            raise HTTPException(r.status_code, f"Source error: {r.text[:200]}")
        payload = r.json()

    created = updated = skipped = 0
    errors: list = []
    for rec in payload.get("records", []):
        phone = (rec.get("phone") or "").strip()
        name = (rec.get("name") or "").strip()
        if not phone or not name:
            skipped += 1
            errors.append("missing name/phone in record")
            continue
        fp = _fingerprint(rec)
        existing = await db.field_staff.find_one(
            {"tenant_id": tenant_id, "phone": phone}, {"_id": 0},
        )
        payload_synced = {k: rec.get(k) for k in _SYNCED_FIELDS}

        if existing:
            if existing.get("sync_marker") == fp:
                skipped += 1                     # already in sync
                continue
            await db.field_staff.update_one(
                {"id": existing["id"], "tenant_id": tenant_id},
                {"$set": {**payload_synced,
                          "sync_marker": fp,
                          "updated_at": now_iso()}},
            )
            updated += 1
        else:
            new_doc = {
                "id": rec.get("id") or f"sync_{fp}",
                "tenant_id": tenant_id,
                **payload_synced,
                "sync_marker": fp,
                "created_at": now_iso(),
                "sync_imported_at": now_iso(),
            }
            if not new_doc.get("staff_code"):
                new_doc["staff_code"] = await generate_staff_code(
                    tenant_id, new_doc.get("role") or "field_staff",
                )
            try:
                await db.field_staff.insert_one(new_doc)
                created += 1
            except Exception as e:
                skipped += 1
                errors.append(f"insert failed for {phone}: {e}")

    # Update sync status
    await db.data_sync_status.update_one(
        {"tenant_id": tenant_id, "entity": "field_staff"},
        {"$set": {
            "last_sync_at": now_iso(),
            "source_url": SYNC_SOURCE_URL,
            "last_fetched": payload.get("count", 0),
            "last_created": created,
            "last_updated": updated,
            "last_skipped": skipped,
        }},
        upsert=True,
    )
    return PullResult(
        source_url=SYNC_SOURCE_URL,
        fetched=payload.get("count", 0),
        created=created, updated=updated, skipped=skipped,
        errors=errors[:20],
    )


@router.post("/sync/staff/pull-now")
async def pull_now(user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    """Manually trigger a staff pull from the configured source cluster."""
    # Read last-sync cursor so we only fetch deltas
    status = await db.data_sync_status.find_one(
        {"tenant_id": user["tenant_id"], "entity": "field_staff"},
        {"_id": 0},
    )
    since = status.get("last_sync_at") if status else None
    result = await _pull_from_source(user["tenant_id"], since=since)
    await audit(user["tenant_id"], user["id"], "sync.staff.pull", "",
                meta={"created": result.created, "updated": result.updated,
                      "skipped": result.skipped})
    return result.model_dump()


@router.get("/sync/status")
async def sync_status(user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    """Return sync configuration + last-sync summary for the current tenant."""
    entities = await db.data_sync_status.find(
        {"tenant_id": user["tenant_id"]}, {"_id": 0},
    ).to_list(20)
    return {
        "source_url": SYNC_SOURCE_URL or None,
        "auto_enabled": SYNC_AUTO_ENABLED,
        "interval_minutes": SYNC_INTERVAL_MINUTES,
        "token_configured": bool(SYNC_TOKEN),
        "entities": entities,
    }


# ------------------------------------------------------------------
# Background loop — pulls every SYNC_INTERVAL_MINUTES minutes for each
# tenant on the TARGET cluster.
# ------------------------------------------------------------------
_loop_task = None


async def _sync_loop():
    while True:
        try:
            if SYNC_AUTO_ENABLED and SYNC_SOURCE_URL and SYNC_TOKEN:
                tenants = await db.tenants.find({}, {"_id": 0, "id": 1}).to_list(500)
                for t in tenants:
                    try:
                        status = await db.data_sync_status.find_one(
                            {"tenant_id": t["id"], "entity": "field_staff"},
                            {"_id": 0},
                        )
                        since = status.get("last_sync_at") if status else None
                        result = await _pull_from_source(t["id"], since=since)
                        print(f"[sync] tenant={t['id']} "
                              f"created={result.created} updated={result.updated}")
                    except Exception as e:
                        print(f"[sync] tenant={t['id']} error: {e}")
        except Exception as e:
            print(f"[sync] loop error: {e}")
        await asyncio.sleep(SYNC_INTERVAL_MINUTES * 60)


def start_background():
    global _loop_task
    if not (SYNC_AUTO_ENABLED and SYNC_SOURCE_URL and SYNC_TOKEN):
        # Nothing to do on this cluster — either sync disabled or this
        # is the source-only side.
        return
    if _loop_task is None or _loop_task.done():
        _loop_task = asyncio.create_task(_sync_loop())


def stop_background():
    global _loop_task
    if _loop_task and not _loop_task.done():
        _loop_task.cancel()
