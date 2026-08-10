"""
Alarm Sound Manager
===================
Upload / assign / preview alarm audio files for customer reminders
(medicine, vaccine, feed, kick, PMS, pet care, generic).

Storage:
    alarm_sounds       — audio metadata (name, url, category, language,
                         gender_hint, is_default, active).
    Audio files land in `/app/backend/_media/` (shared with publications).

Admin endpoints:
    POST   /admin/alarm-sounds/upload       — multipart audio upload → {url}
    GET    /crm/alarm-sounds
    POST   /crm/alarm-sounds
    PUT    /crm/alarm-sounds/{id}
    DELETE /crm/alarm-sounds/{id}
    POST   /crm/alarm-sounds/{id}/set-default

Customer endpoints:
    GET    /me/alarm-sounds?category=medicine   — list assignable sounds
    GET    /me/preferences/alarm-sound          — get preferences
    PATCH  /me/preferences/alarm-sound          — set preferred sound per cat
"""
from __future__ import annotations
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, get_current_customer, get_current_user


router = APIRouter(tags=["alarm-sounds"])
MEDIA_DIR = Path("/app/backend/_media")
MEDIA_DIR.mkdir(exist_ok=True)

CATEGORIES = ["medicine", "vaccine", "feed", "kick", "pms", "pet", "generic"]

AUDIO_MIME_EXT = {
    "audio/wav": "wav", "audio/wave": "wav", "audio/x-wav": "wav",
    "audio/mpeg": "mp3", "audio/mp3": "mp3",
    "audio/ogg": "ogg", "audio/oga": "ogg",
    "audio/webm": "webm",
    "audio/aac": "aac",
    "audio/mp4": "m4a", "audio/x-m4a": "m4a",
    "audio/flac": "flac",
}


def _require_admin(user: dict):
    role = (user.get("role") or "").lower()
    if role not in {"superadmin", "admin", "manager"}:
        raise HTTPException(403, "Admins only")


# ─── Pydantic ────────────────────────────────────────────
class AlarmSoundIn(BaseModel):
    name: str
    url: str
    category: str
    language: Optional[str] = None       # "en", "ml", "hi", …
    gender_hint: Optional[str] = None    # "male", "female", "neutral"
    is_default: bool = False
    active: bool = True
    duration_sec: Optional[float] = None
    order: int = 0


class AlarmSoundUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    language: Optional[str] = None
    gender_hint: Optional[str] = None
    is_default: Optional[bool] = None
    active: Optional[bool] = None
    order: Optional[int] = None


class MePrefsPatch(BaseModel):
    # Legacy flat preferences: {category: sound_id}
    preferences: dict[str, str] = Field(default_factory=dict)
    # Optional: loved-one-scoped overrides {loved_one_id: {category: sound_id}}
    by_loved_one: Optional[dict[str, dict[str, str]]] = None


# ─── Audio upload ────────────────────────────────────────
@router.post("/admin/alarm-sounds/upload")
async def upload_alarm_sound(file: UploadFile = File(...),
                              user: dict = Depends(get_current_user)):
    """Save an uploaded audio file to disk, return a public URL."""
    _require_admin(user)
    mime = file.content_type or "application/octet-stream"
    ext = AUDIO_MIME_EXT.get(mime)
    if not ext:
        # Fall back on the filename extension for browsers that mislabel content-type
        raw = (file.filename or "").rsplit(".", 1)[-1].lower()[:5]
        if raw in AUDIO_MIME_EXT.values():
            ext = raw
        else:
            raise HTTPException(400, f"Unsupported audio type '{mime}'. "
                                       "Allowed: WAV / MP3 / OGG / M4A / AAC / FLAC / WebM.")
    data = await file.read()
    if len(data) > 25 * 1024 * 1024:
        raise HTTPException(400, "Audio file exceeds 25 MB limit")
    fname = f"snd_{new_id()}.{ext}"
    (MEDIA_DIR / fname).write_bytes(data)
    url = f"/api/media/{fname}"
    return {
        "ok": True,
        "url": url,
        "filename": fname,
        "original_filename": file.filename or fname,
        "mime_type": mime,
        "size_bytes": len(data),
    }


# ─── Admin CRUD ──────────────────────────────────────────
@router.get("/crm/alarm-sounds")
async def list_alarm_sounds(category: Optional[str] = None,
                              user: dict = Depends(get_current_user)):
    _require_admin(user)
    q = {"tenant_id": user["tenant_id"]}
    if category:
        q["category"] = category
    rows = await db.alarm_sounds.find(q, {"_id": 0}).sort([
        ("category", 1), ("order", 1), ("created_at", -1),
    ]).to_list(500)
    return rows


@router.post("/crm/alarm-sounds")
async def create_alarm_sound(body: AlarmSoundIn,
                               user: dict = Depends(get_current_user)):
    _require_admin(user)
    if body.category not in CATEGORIES:
        raise HTTPException(422, f"category must be one of {CATEGORIES}")
    if not body.name.strip():
        raise HTTPException(422, "Name is required")
    if not body.url.strip():
        raise HTTPException(422, "Audio URL is required")

    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "name": body.name.strip(),
        "url": body.url.strip(),
        "category": body.category,
        "language": (body.language or "").strip() or None,
        "gender_hint": (body.gender_hint or "").strip() or None,
        "is_default": bool(body.is_default),
        "active": bool(body.active),
        "duration_sec": body.duration_sec,
        "order": int(body.order or 0),
        "created_at": now_iso(),
        "created_by": user["id"],
    }

    # Enforce single default per category
    if doc["is_default"]:
        await db.alarm_sounds.update_many(
            {"tenant_id": user["tenant_id"], "category": doc["category"], "is_default": True},
            {"$set": {"is_default": False}},
        )
    await db.alarm_sounds.insert_one(dict(doc))
    return doc


@router.put("/crm/alarm-sounds/{sid}")
async def update_alarm_sound(sid: str, body: AlarmSoundUpdate,
                               user: dict = Depends(get_current_user)):
    _require_admin(user)
    patch = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    if "category" in patch and patch["category"] not in CATEGORIES:
        raise HTTPException(422, f"category must be one of {CATEGORIES}")
    if "is_default" in patch and patch["is_default"]:
        # Clear other defaults in that category (fetch current if not sent)
        current = await db.alarm_sounds.find_one({"id": sid, "tenant_id": user["tenant_id"]}, {"_id": 0, "category": 1})
        cat = patch.get("category") or (current or {}).get("category")
        if cat:
            await db.alarm_sounds.update_many(
                {"tenant_id": user["tenant_id"], "category": cat, "is_default": True},
                {"$set": {"is_default": False}},
            )
    patch["updated_at"] = now_iso()
    patch["updated_by"] = user["id"]
    r = await db.alarm_sounds.update_one(
        {"id": sid, "tenant_id": user["tenant_id"]}, {"$set": patch},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Sound not found")
    return {"updated": True}


@router.delete("/crm/alarm-sounds/{sid}")
async def delete_alarm_sound(sid: str, user: dict = Depends(get_current_user)):
    _require_admin(user)
    r = await db.alarm_sounds.delete_one({"id": sid, "tenant_id": user["tenant_id"]})
    if r.deleted_count == 0:
        raise HTTPException(404, "Sound not found")
    return {"deleted": True}


@router.post("/crm/alarm-sounds/{sid}/set-default")
async def set_default(sid: str, user: dict = Depends(get_current_user)):
    _require_admin(user)
    doc = await db.alarm_sounds.find_one(
        {"id": sid, "tenant_id": user["tenant_id"]},
        {"_id": 0, "category": 1},
    )
    if not doc:
        raise HTTPException(404, "Sound not found")
    await db.alarm_sounds.update_many(
        {"tenant_id": user["tenant_id"], "category": doc["category"], "is_default": True},
        {"$set": {"is_default": False}},
    )
    await db.alarm_sounds.update_one(
        {"id": sid, "tenant_id": user["tenant_id"]}, {"$set": {"is_default": True}},
    )
    return {"is_default": True}


# ─── Customer endpoints ──────────────────────────────────
@router.get("/me/alarm-sounds")
async def me_list_alarm_sounds(category: Optional[str] = None,
                                 cust: dict = Depends(get_current_customer)):
    q = {"tenant_id": cust["tenant_id"], "active": True}
    if category:
        q["category"] = category
    rows = await db.alarm_sounds.find(q, {
        "_id": 0, "created_by": 0, "updated_by": 0,
    }).sort([("category", 1), ("order", 1), ("created_at", -1)]).to_list(500)
    return {"sounds": rows}


@router.get("/me/preferences/alarm-sound")
async def me_get_pref(cust: dict = Depends(get_current_customer)):
    doc = await db.customer_alarm_prefs.find_one(
        {"tenant_id": cust["tenant_id"], "customer_id": cust["id"]},
        {"_id": 0},
    )
    return doc or {"customer_id": cust["id"], "preferences": {}}


@router.patch("/me/preferences/alarm-sound")
async def me_set_pref(body: MePrefsPatch,
                        cust: dict = Depends(get_current_customer)):
    # Only accept category keys we know about
    prefs = {k: v for k, v in (body.preferences or {}).items() if k in CATEGORIES}
    by_lo = {}
    for lo_id, cats in (body.by_loved_one or {}).items():
        clean = {k: v for k, v in (cats or {}).items() if k in CATEGORIES}
        if clean:
            by_lo[lo_id] = clean

    if not prefs and not by_lo:
        raise HTTPException(422, "No valid preferences provided")

    now = now_iso()
    existing = await db.customer_alarm_prefs.find_one(
        {"tenant_id": cust["tenant_id"], "customer_id": cust["id"]},
        {"_id": 0, "preferences": 1, "by_loved_one": 1},
    ) or {}

    # Merge flat category prefs
    merged = {**((existing or {}).get("preferences") or {})}
    for k, v in prefs.items():
        if v:
            merged[k] = v
        else:
            merged.pop(k, None)

    # Merge loved-one prefs
    merged_lo = {**((existing or {}).get("by_loved_one") or {})}
    for lo_id, cats in by_lo.items():
        current = {**(merged_lo.get(lo_id) or {})}
        for k, v in cats.items():
            if v:
                current[k] = v
            else:
                current.pop(k, None)
        if current:
            merged_lo[lo_id] = current
        else:
            merged_lo.pop(lo_id, None)

    await db.customer_alarm_prefs.update_one(
        {"tenant_id": cust["tenant_id"], "customer_id": cust["id"]},
        {"$set": {"tenant_id": cust["tenant_id"], "customer_id": cust["id"],
                    "preferences": merged, "by_loved_one": merged_lo,
                    "updated_at": now}},
        upsert=True,
    )
    return {"preferences": merged, "by_loved_one": merged_lo}


@router.get("/me/alarm-sound-for/{category}")
async def me_resolve_sound(category: str,
                             loved_one_id: Optional[str] = None,
                             cust: dict = Depends(get_current_customer)):
    """Return the single sound to play for a category.

    Resolution order (first hit wins):
      1. Customer's loved-one-scoped preference (if `loved_one_id` given)
      2. Customer's flat preference for the category
      3. Tenant default for the category
      4. Any active sound in the category
    """
    if category not in CATEGORIES:
        raise HTTPException(422, "Unknown category")
    prefs = await db.customer_alarm_prefs.find_one(
        {"tenant_id": cust["tenant_id"], "customer_id": cust["id"]},
        {"_id": 0},
    )

    # 1. Per-loved-one override
    if loved_one_id and prefs:
        lo_pref = ((prefs.get("by_loved_one") or {}).get(loved_one_id) or {}).get(category)
        if lo_pref:
            s = await db.alarm_sounds.find_one(
                {"id": lo_pref, "tenant_id": cust["tenant_id"], "active": True},
                {"_id": 0},
            )
            if s:
                return {"sound": s, "source": "loved_one"}

    # 2. Flat customer preference
    pref_id = ((prefs or {}).get("preferences") or {}).get(category)
    if pref_id:
        s = await db.alarm_sounds.find_one(
            {"id": pref_id, "tenant_id": cust["tenant_id"], "active": True},
            {"_id": 0},
        )
        if s:
            return {"sound": s, "source": "customer"}

    # 3. Tenant default
    default = await db.alarm_sounds.find_one(
        {"tenant_id": cust["tenant_id"], "category": category,
         "is_default": True, "active": True},
        {"_id": 0},
    )
    if default:
        return {"sound": default, "source": "default"}

    # 4. Fallback: any active
    fallback = await db.alarm_sounds.find_one(
        {"tenant_id": cust["tenant_id"], "category": category, "active": True},
        {"_id": 0},
    )
    if fallback:
        return {"sound": fallback, "source": "fallback"}
    return {"sound": None, "source": "none"}
