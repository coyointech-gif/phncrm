"""Cross-cluster data sync (prod ⇄ builder).

Supported entities (multi-entity):
    - field_staff     (matched by phone)
    - customers       (matched by phone)
    - zones           (matched by id)
    - service_requests (matched by id)

Design principles
─────────────────
1. **Pull-based, delta-driven** — target hits the source with `since=<iso>`
   and gets only records modified since the last successful pull.
2. **Test-data quarantine** — the source endpoint auto-filters out any
   record that looks like seed/test/demo data via `_is_test_record()`.
   That means production **never** exports test users, even if the
   target's `SYNC_SOURCE_URL` ever gets flipped.
3. **Loop-safe** — `sync_marker` (SHA256 of synced fields) is stored on
   every imported record; a re-sync of the same content is a no-op.

Auth: shared `SYNC_TOKEN` env var, same value on both clusters, sent as
`X-Sync-Token` header on every pull request.
"""
import asyncio
import hashlib
import os
import re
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

# --------------------------------------------------------------------
# Entity configuration
# --------------------------------------------------------------------
# `match_on`  : field used to detect existing local record
# `synced`    : whitelist of fields copied across (id/timestamps generated
#               locally when creating new records)
ENTITY_CONFIG: dict = {
    "field_staff": {
        "collection": "field_staff",
        "match_on": "phone",
        "synced": [
            "name", "phone", "email", "role", "staff_code",
            "zone_id", "device_id", "status", "hourly_rate", "base_salary",
            "daily_hours", "address", "emergency_contact", "date_of_joining",
            "deleted_at", "deleted_by",
        ],
    },
    "customers": {
        "collection": "customers",
        "match_on": "phone",
        # Full canonical customer schema — kept in sync so preview mirrors
        # production. Only local audit/system fields (_id, id, sync_marker,
        # sync_imported_at, created_at, updated_at) are managed on target.
        "synced": [
            # Identity & basics
            "name", "phone", "email", "alternate_phone",
            "customer_code", "source", "registration_source",
            "referral_code", "referred_by_code",
            "type", "category", "customer_type", "gstin",
            # Address & geo hierarchy
            "address", "landmark", "house_no", "house_name",
            "latitude", "longitude",
            "ward_id", "lsgd_id", "district_id", "state_id", "zone_id",
            "location_id",
            # Service preferences
            "vehicle_access", "vehicle_type",
            "waste_types", "service_frequency",
            "preferred_service_category", "package_id",
            "haritha_mithram_id",
            # Ownership & licence compliance (iter 38)
            "property_ownership", "registration_cert_required",
            # Status & lifecycle
            "status", "service_status",
            "registered_at", "registered_by_type",
            "registered_by_id", "registered_by_name",
            "approved_at", "approved_by_id", "approved_by_name",
            "verified_at", "verified_by", "verify_note",
            # Misc
            "partner_id", "reward_wallet", "duplicate_flag",
            "meta", "hierarchy", "billing_cycle",
        ],
    },
    "zones": {
        "collection": "zones",
        "match_on": "id",
        "synced": [
            "name", "location_id", "assigned_supervisor",
            "polygon", "color", "notes", "status",
        ],
    },
    "service_requests": {
        "collection": "service_requests",
        "match_on": "id",
        "synced": [
            "request_no", "customer_id", "customer_snapshot",
            "service_type", "status", "priority", "scheduled_date",
            "notes", "assigned_staff_id", "waste_types",
            "amount", "invoice_id",
        ],
    },
}


# --------------------------------------------------------------------
# Test-data heuristics — records that match ANY of these NEVER leave
# the source cluster. Belt-and-braces protection so demo seed data
# can't accidentally leak into production.
# --------------------------------------------------------------------
_TEST_PHONE_PATTERNS = [
    r"^9000000\d\d\d$",     # seed staff (9000000001..)
    r"^9999999\d\d\d$",
    r"^0000000\d\d\d$",
    r"^1234567\d\d\d$",
]
_TEST_EMAIL_PATTERNS = [
    r".*@(example|test|demo)\.com$",
    r".*@.*\.local$",
    r"^(test|demo|seed|dummy)[+_.-].*@.*",
]
_TEST_NAME_PREFIXES = (
    "test ", "test_", "test-",
    "demo ", "demo_", "demo-",
    "seed ", "seed_", "seed-",
    "dummy ", "sample ",
)


def _is_test_record(doc: dict) -> bool:
    """Return True if this record looks like seed/demo/test data."""
    if doc.get("is_test") or doc.get("is_demo") or doc.get("is_seed"):
        return True
    phone = (doc.get("phone") or "").strip()
    for pat in _TEST_PHONE_PATTERNS:
        if re.match(pat, phone):
            return True
    email = (doc.get("email") or "").strip().lower()
    for pat in _TEST_EMAIL_PATTERNS:
        if re.match(pat, email):
            return True
    name = (doc.get("name") or "").strip().lower()
    if any(name.startswith(p) for p in _TEST_NAME_PREFIXES):
        return True
    # rescigo-owned test emails
    if email in {"hello.reactdm@gmail.com", "manager@rescigo.health"}:
        return True
    return False


def _fingerprint(doc: dict, synced_fields: list) -> str:
    canonical = "|".join(str(doc.get(k) or "") for k in synced_fields)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


# ------------------------------------------------------------------
# SOURCE-side endpoint — the OTHER cluster hits this to pull data.
# ------------------------------------------------------------------
@router.get("/sync/{entity}/pull-source")
async def sync_pull_source(
    entity: str,
    since: Optional[str] = None,
    tenant_id: Optional[str] = None,
    x_sync_token: Optional[str] = Header(None, alias="X-Sync-Token"),
):
    if not SYNC_TOKEN:
        raise HTTPException(503, "Sync disabled on this cluster (SYNC_TOKEN unset)")
    if x_sync_token != SYNC_TOKEN:
        raise HTTPException(401, "Invalid sync token")
    cfg = ENTITY_CONFIG.get(entity)
    if not cfg:
        raise HTTPException(400, f"Unknown entity '{entity}'")

    q: dict = {}
    if tenant_id:
        q["tenant_id"] = tenant_id
    if since:
        q["$or"] = [
            {"updated_at": {"$gte": since}},
            {"deleted_at": {"$gte": since}},
            {"created_at": {"$gte": since}},
        ]

    coll = db[cfg["collection"]]
    raw = await coll.find(q, {"_id": 0}).to_list(5000)
    clean = [r for r in raw if not _is_test_record(r)]
    return {
        "entity": entity,
        "cluster": os.environ.get("PUBLIC_APP_URL", "unknown"),
        "generated_at": now_iso(),
        "count": len(clean),
        "excluded_test": len(raw) - len(clean),
        "records": clean,
    }


# ------------------------------------------------------------------
# TARGET-side pull — one entity.
# ------------------------------------------------------------------
class PullResult(BaseModel):
    entity: str
    source_url: str
    fetched: int
    created: int
    updated: int
    skipped: int
    excluded_test: int
    errors: list


async def _pull_entity(entity: str, tenant_id: str,
                        since: Optional[str] = None) -> PullResult:
    if not SYNC_SOURCE_URL:
        raise HTTPException(400, "SYNC_SOURCE_URL not configured on this cluster")
    if not SYNC_TOKEN:
        raise HTTPException(400, "SYNC_TOKEN not configured on this cluster")
    cfg = ENTITY_CONFIG.get(entity)
    if not cfg:
        raise HTTPException(400, f"Unknown entity '{entity}'")

    url = f"{SYNC_SOURCE_URL}/api/sync/{entity}/pull-source"
    params = {"tenant_id": tenant_id}
    if since:
        params["since"] = since

    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        try:
            r = await client.get(url, params=params,
                                  headers={"X-Sync-Token": SYNC_TOKEN})
        except httpx.HTTPError as e:
            raise HTTPException(502, f"Cannot reach source: {e}")
        if r.status_code != 200:
            raise HTTPException(r.status_code, f"Source error: {r.text[:200]}")
        payload = r.json()

    coll = db[cfg["collection"]]
    match_field = cfg["match_on"]
    synced_fields = cfg["synced"]

    created = updated = skipped = 0
    errors: list = []
    for rec in payload.get("records", []):
        # Defence-in-depth — even if the source somehow shipped a test
        # record, we drop it here too.
        if _is_test_record(rec):
            skipped += 1
            continue

        match_value = rec.get(match_field)
        if not match_value:
            skipped += 1
            errors.append(f"missing {match_field}")
            continue

        fp = _fingerprint(rec, synced_fields)
        existing = await coll.find_one(
            {"tenant_id": tenant_id, match_field: match_value}, {"_id": 0},
        )
        synced_payload = {k: rec.get(k) for k in synced_fields}

        if existing:
            if existing.get("sync_marker") == fp:
                skipped += 1
                continue
            await coll.update_one(
                {"id": existing["id"], "tenant_id": tenant_id},
                {"$set": {**synced_payload,
                          "sync_marker": fp,
                          "updated_at": now_iso()}},
            )
            updated += 1
        else:
            new_doc = {
                "id": rec.get("id") or f"sync_{entity}_{fp}",
                "tenant_id": tenant_id,
                **synced_payload,
                "sync_marker": fp,
                "created_at": now_iso(),
                "sync_imported_at": now_iso(),
            }
            # Entity-specific finishing touches
            if entity == "field_staff" and not new_doc.get("staff_code"):
                new_doc["staff_code"] = await generate_staff_code(
                    tenant_id, new_doc.get("role") or "field_staff",
                )
            try:
                await coll.insert_one(new_doc)
                created += 1
            except Exception as e:
                skipped += 1
                errors.append(f"insert {match_value}: {e}")

    await db.data_sync_status.update_one(
        {"tenant_id": tenant_id, "entity": entity},
        {"$set": {
            "last_sync_at": now_iso(),
            "source_url": SYNC_SOURCE_URL,
            "last_fetched": payload.get("count", 0),
            "last_created": created,
            "last_updated": updated,
            "last_skipped": skipped,
            "last_excluded_test": payload.get("excluded_test", 0),
        }},
        upsert=True,
    )
    return PullResult(
        entity=entity, source_url=SYNC_SOURCE_URL,
        fetched=payload.get("count", 0),
        created=created, updated=updated, skipped=skipped,
        excluded_test=payload.get("excluded_test", 0),
        errors=errors[:20],
    )


@router.post("/sync/{entity}/pull-now")
async def pull_now(entity: str,
                    user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    if entity not in ENTITY_CONFIG:
        raise HTTPException(400, f"Unknown entity '{entity}'")
    status = await db.data_sync_status.find_one(
        {"tenant_id": user["tenant_id"], "entity": entity}, {"_id": 0},
    )
    since = status.get("last_sync_at") if status else None
    result = await _pull_entity(entity, user["tenant_id"], since=since)
    await audit(user["tenant_id"], user["id"], f"sync.{entity}.pull", "",
                meta={"created": result.created, "updated": result.updated,
                       "skipped": result.skipped})
    return result.model_dump()


@router.post("/sync/pull-all")
async def pull_all(user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    """Trigger a manual pull for every configured entity in one shot."""
    out = {}
    for entity in ENTITY_CONFIG.keys():
        try:
            status = await db.data_sync_status.find_one(
                {"tenant_id": user["tenant_id"], "entity": entity}, {"_id": 0},
            )
            since = status.get("last_sync_at") if status else None
            result = await _pull_entity(entity, user["tenant_id"], since=since)
            out[entity] = result.model_dump()
        except HTTPException as e:
            out[entity] = {"error": e.detail, "status": e.status_code}
        except Exception as e:
            out[entity] = {"error": str(e)}
    await audit(user["tenant_id"], user["id"], "sync.pull_all", "", meta=out)
    return out


@router.get("/sync/status")
async def sync_status(user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    entities = await db.data_sync_status.find(
        {"tenant_id": user["tenant_id"]}, {"_id": 0},
    ).to_list(20)
    return {
        "source_url": SYNC_SOURCE_URL or None,
        "auto_enabled": SYNC_AUTO_ENABLED,
        "interval_minutes": SYNC_INTERVAL_MINUTES,
        "token_configured": bool(SYNC_TOKEN),
        "supported_entities": list(ENTITY_CONFIG.keys()),
        "entities": entities,
    }


# ------------------------------------------------------------------
# Background loop — pulls all entities every SYNC_INTERVAL_MINUTES.
# ------------------------------------------------------------------
_loop_task = None


async def _sync_loop():
    while True:
        try:
            if SYNC_AUTO_ENABLED and SYNC_SOURCE_URL and SYNC_TOKEN:
                tenants = await db.tenants.find({}, {"_id": 0, "id": 1}).to_list(500)
                for t in tenants:
                    for entity in ENTITY_CONFIG.keys():
                        try:
                            status = await db.data_sync_status.find_one(
                                {"tenant_id": t["id"], "entity": entity},
                                {"_id": 0},
                            )
                            since = status.get("last_sync_at") if status else None
                            result = await _pull_entity(entity, t["id"], since=since)
                            print(f"[sync] tenant={t['id']} entity={entity} "
                                  f"created={result.created} updated={result.updated} "
                                  f"excluded_test={result.excluded_test}")
                        except Exception as e:
                            print(f"[sync] tenant={t['id']} entity={entity} error: {e}")
        except Exception as e:
            print(f"[sync] loop error: {e}")
        await asyncio.sleep(SYNC_INTERVAL_MINUTES * 60)


def start_background():
    global _loop_task
    if not (SYNC_AUTO_ENABLED and SYNC_SOURCE_URL and SYNC_TOKEN):
        return
    if _loop_task is None or _loop_task.done():
        _loop_task = asyncio.create_task(_sync_loop())


def stop_background():
    global _loop_task
    if _loop_task and not _loop_task.done():
        _loop_task.cancel()
