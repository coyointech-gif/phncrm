"""Voice grievance uploads (Iter 115)
====================================
Customer records a short voice note in the /me app, uploads it before
submitting the grievance form, and the resulting `voice_id` is attached
to the grievance ticket. CRM agents can play back or download the
audio; MongoDB's TTL index auto-purges the voice_notes collection 7
days after `expires_at`, so we never manually reap.

Notes are stored inline as bytes on the doc (voice notes are <2MB — well
under the 16MB Mongo doc limit), which keeps the read path a single
`find_one` and keeps deletes atomic with the TTL sweep.
"""
import base64
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import Response

from core import db, get_current_user, new_id, now_iso, audit
from customer_app_routes import get_current_customer

router = APIRouter(tags=["voice-grievance"])

# Rescigo Health voice grievance policy — keep short, opus/webm from the
# browser MediaRecorder API is the expected happy path. We enforce a
# ceiling here in case an attacker bypasses the client-side timer.
MAX_VOICE_BYTES = 3 * 1024 * 1024        # 3 MB (≈ 4 min @ 96kbps opus)
VOICE_TTL_DAYS = 7
ALLOWED_MIME = {
    "audio/webm", "audio/webm;codecs=opus",
    "audio/ogg", "audio/ogg;codecs=opus",
    "audio/mpeg", "audio/mp3", "audio/mp4",
    "audio/aac", "audio/x-m4a", "audio/wav", "audio/x-wav",
}


async def ensure_voice_indexes():
    """Idempotent: build the TTL index that auto-deletes voice notes
    after `expires_at`. Called at server startup."""
    try:
        await db.voice_notes.create_index("id", unique=True)
        await db.voice_notes.create_index("ticket_id")
        await db.voice_notes.create_index(
            "expires_at", expireAfterSeconds=0, name="voice_ttl",
        )
    except Exception:
        # Startup should never fail because of index rebuild races.
        pass


# =========================================================
# CUSTOMER SIDE — POST /me/grievance/voice
# =========================================================
@router.post("/me/grievance/voice")
async def upload_voice(file: UploadFile = File(...),
                        cust: dict = Depends(get_current_customer)):
    """Upload a voice recording. Returns the `voice_id` the caller must
    include in `POST /me/grievance` to link the audio to their ticket.
    Un-linked voice notes still expire in 7 days via the TTL index."""
    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if content_type and content_type not in {m.split(";")[0].strip() for m in ALLOWED_MIME}:
        raise HTTPException(415, f"Unsupported audio type: {content_type}")
    data = await file.read()
    if not data:
        raise HTTPException(400, "Empty upload")
    if len(data) > MAX_VOICE_BYTES:
        raise HTTPException(
            413, f"Voice note too large ({len(data)} bytes). Max is {MAX_VOICE_BYTES}."
        )
    now = datetime.now(timezone.utc)
    doc = {
        "id": new_id(),
        "tenant_id": cust["tenant_id"],
        "customer_id": cust["id"],
        "ticket_id": None,
        "content_type": file.content_type or "audio/webm",
        "filename": file.filename or "voice.webm",
        "size": len(data),
        # base64 keeps the bytes JSON-safe for any downstream audit dump
        # and dodges a subtle Motor quirk where raw `bytes` are sometimes
        # coerced to a Binary type that's harder to round-trip.
        "data_b64": base64.b64encode(data).decode("ascii"),
        "downloads": 0,
        "plays": 0,
        "created_at": now.isoformat(),
        "expires_at": now + timedelta(days=VOICE_TTL_DAYS),  # datetime (TTL requires bson datetime)
    }
    await db.voice_notes.insert_one(doc)
    return {
        "voice_id": doc["id"],
        "size": doc["size"],
        "content_type": doc["content_type"],
        "expires_at": doc["expires_at"].isoformat(),
    }


# =========================================================
# CRM AGENT SIDE — GET /tickets/{tid}/voice
# =========================================================
@router.get("/tickets/{tid}/voice")
async def get_ticket_voice(tid: str, download: int = 0,
                            user: dict = Depends(get_current_user)):
    """Stream a ticket's linked voice note back to a CRM agent. Set
    `?download=1` to force a browser download instead of inline play."""
    ticket = await db.tickets.find_one(
        {"id": tid, "tenant_id": user["tenant_id"]},
        {"_id": 0, "voice_id": 1, "ticket_no": 1},
    )
    if not ticket:
        raise HTTPException(404, "Ticket not found")
    vid = ticket.get("voice_id")
    if not vid:
        raise HTTPException(404, "No voice note attached")
    doc = await db.voice_notes.find_one(
        {"id": vid, "tenant_id": user["tenant_id"]},
        {"_id": 0, "data_b64": 1, "content_type": 1, "filename": 1, "expires_at": 1},
    )
    if not doc:
        raise HTTPException(410, "Voice note expired or removed")
    audio = base64.b64decode(doc["data_b64"])
    # Bump the appropriate counter — helps admins see which grievances
    # actually get their audio reviewed vs. sit unreviewed.
    field = "downloads" if download else "plays"
    await db.voice_notes.update_one({"id": vid}, {"$inc": {field: 1}})
    headers = {
        "Content-Length": str(len(audio)),
        "Cache-Control": "no-store",
    }
    if download:
        safe_ticket_no = str(ticket.get("ticket_no") or tid).replace("/", "_")
        ext = doc["filename"].rsplit(".", 1)[-1].lower() if "." in doc["filename"] else "webm"
        headers["Content-Disposition"] = (
            f'attachment; filename="grievance_voice_{safe_ticket_no}.{ext}"'
        )
    return Response(content=audio,
                     media_type=doc["content_type"] or "audio/webm",
                     headers=headers)


@router.get("/tickets/{tid}/voice/meta")
async def get_ticket_voice_meta(tid: str,
                                  user: dict = Depends(get_current_user)):
    """Lightweight metadata endpoint — the CRM UI polls this to render
    the audio player without fetching the (potentially 2 MB) blob until
    the agent presses play. Also returns the human-friendly expiry so
    the badge can show \u201cauto-deletes in 3d\u201d."""
    ticket = await db.tickets.find_one(
        {"id": tid, "tenant_id": user["tenant_id"]},
        {"_id": 0, "voice_id": 1},
    )
    if not ticket or not ticket.get("voice_id"):
        return {"has_voice": False}
    doc = await db.voice_notes.find_one(
        {"id": ticket["voice_id"], "tenant_id": user["tenant_id"]},
        {"_id": 0, "content_type": 1, "size": 1, "created_at": 1,
         "expires_at": 1, "plays": 1, "downloads": 1, "filename": 1},
    )
    if not doc:
        return {"has_voice": False, "expired": True}
    return {
        "has_voice": True,
        "content_type": doc.get("content_type"),
        "size": doc.get("size"),
        "created_at": doc.get("created_at"),
        "expires_at": doc.get("expires_at").isoformat() if doc.get("expires_at") else None,
        "plays": doc.get("plays", 0),
        "downloads": doc.get("downloads", 0),
        "filename": doc.get("filename"),
    }
