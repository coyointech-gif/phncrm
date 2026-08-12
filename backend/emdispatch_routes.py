"""
Emergency Dispatch Intelligence Platform
========================================
Hospital login portal at `/emdispatch` — dispatchers see live incoming
ambulance bookings + phoned-in incidents routed to their hospital, each tagged
by an AI-driven triage priority (RED / YELLOW / GREEN).

Endpoints:
  Public
    POST  /public/emdispatch/login            → email+password → JWT
  Hospital-user (auth via token from login)
    GET   /emdispatch/me                       → current dispatcher's profile
    GET   /emdispatch/incidents                → live queue
    POST  /emdispatch/incidents                → new call-taken incident (AI-triaged)
    GET   /emdispatch/incidents/{id}           → detail
    POST  /emdispatch/incidents/{id}/status    → acknowledge/dispatch/arrived/close
    GET   /emdispatch/dashboard                → counts by priority + status
  Admin (super-admin)
    GET   /admin/hospitals/{hid}/users          → list dispatchers
    POST  /admin/hospitals/{hid}/users          → create dispatcher with password
    DELETE /admin/hospitals/{hid}/users/{uid}   → revoke dispatcher

AI triage: uses `emergentintegrations.LlmChat` (Emergent Universal Key) with a
compact JSON-out prompt to classify each incident. Falls back to a keyword
heuristic when the LLM is unreachable so the dispatch board never stalls.
"""
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import List, Optional

import jwt
from fastapi import APIRouter, Depends, HTTPException, Header, UploadFile, File
from pydantic import BaseModel, EmailStr, Field

from core import (
    db, new_id, now_iso, hash_password, verify_password,
    require_roles, audit,
)
from core import _secret as _jwt_secret, JWT_ALGORITHM as JWT_ALG

log = logging.getLogger("rescigo.emdispatch")

ADMIN_DEP = require_roles("superadmin", "admin")

public_router = APIRouter(prefix="/public/emdispatch", tags=["public-emdispatch"])
hospital_router = APIRouter(prefix="/emdispatch", tags=["emdispatch"])
admin_router = APIRouter(prefix="/admin/hospitals", tags=["admin-hospital-users"])


# ─────────── JWT for hospital users ───────────
def create_hospital_token(user_id: str, hospital_id: str, tenant_id: str,
                            hours: int = 24) -> str:
    payload = {
        "sub": user_id,
        "hospital_id": hospital_id,
        "tenant_id": tenant_id,
        "scope": "emdispatch",
        "exp": datetime.now(timezone.utc) + timedelta(hours=hours),
        "iat": datetime.now(timezone.utc),
    }
    return jwt.encode(payload, _jwt_secret(), algorithm=JWT_ALG)


async def get_current_hospital_user(
    authorization: Optional[str] = Header(None),
) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Not authenticated")
    token = authorization[7:]
    try:
        payload = jwt.decode(token, _jwt_secret(), algorithms=[JWT_ALG])
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid or expired token")
    if payload.get("scope") != "emdispatch":
        raise HTTPException(401, "Wrong token scope")
    user = await db.hospital_users.find_one(
        {"id": payload["sub"], "is_active": True}, {"_id": 0, "password_hash": 0},
    )
    if not user:
        raise HTTPException(401, "Dispatcher account disabled")
    return user


HOSP_DEP = Depends(get_current_hospital_user)


# ─────────── Public: Login ───────────
class HospitalLoginIn(BaseModel):
    email: EmailStr
    password: str


@public_router.post("/login")
async def hospital_login(body: HospitalLoginIn):
    user = await db.hospital_users.find_one({"email": body.email.lower(), "is_active": True})
    if not user or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(401, "Invalid email or password")
    hosp = await db.hospitals.find_one({"id": user["hospital_id"]}, {"_id": 0, "name": 1, "id": 1})
    token = create_hospital_token(user["id"], user["hospital_id"], user["tenant_id"])
    return {
        "token": token,
        "user": {
            "id": user["id"], "name": user["name"], "email": user["email"],
            "role": user.get("role", "dispatcher"),
            "hospital_id": user["hospital_id"],
            "hospital_name": hosp["name"] if hosp else "",
        },
    }


@hospital_router.get("/me")
async def hospital_me(u: dict = HOSP_DEP):
    hosp = await db.hospitals.find_one({"id": u["hospital_id"]}, {"_id": 0})
    return {"user": u, "hospital": hosp}


# ─────────── AI-driven triage ───────────
RED_KEYWORDS = [
    "chest pain", "heart attack", "cardiac", "stroke", "unconscious", "not breathing",
    "no breath", "severe bleeding", "hemorrhage", "gunshot", "stabbed",
    "seizure", "convulsion", "choking", "overdose", "poisoning", "burn",
    "labour", "delivery", "childbirth", "trauma", "road accident", "rta",
    "head injury", "spine injury", "fracture femur", "electric shock", "drowning",
]
YELLOW_KEYWORDS = [
    "fever", "vomit", "diarrhea", "abdominal pain", "fall", "sprain",
    "fracture", "cut", "wound", "asthma", "dizzy", "dehydration",
    "dialysis", "post-op", "post op", "sugar low", "hypoglycemia",
]


def _heuristic_triage(text: str) -> dict:
    t = (text or "").lower()
    if any(k in t for k in RED_KEYWORDS):
        priority = "RED"
    elif any(k in t for k in YELLOW_KEYWORDS):
        priority = "YELLOW"
    else:
        priority = "GREEN"
    return {
        "priority": priority,
        "summary": f"Keyword-classified as {priority}",
        "recommendation": {
            "RED": "Dispatch nearest ALS/ACLS ambulance immediately. Alert trauma team.",
            "YELLOW": "Dispatch BLS ambulance. Monitor vitals en-route.",
            "GREEN": "Routine transport. Standard scheduling acceptable.",
        }[priority],
        "_source": "heuristic",
    }


_LLM_SYS = (
    "You are an emergency dispatch triage assistant. You read one incident report and "
    "return STRICT JSON with fields: priority (RED|YELLOW|GREEN), summary (≤120 chars), "
    "recommendation (≤200 chars). RED = life-threatening: chest pain, unconscious, "
    "severe bleeding, breathing failure, major trauma. YELLOW = urgent but stable: "
    "fractures, moderate injuries, non-critical illness. GREEN = routine transport."
)


def _parse_json_from_llm(text: str) -> Optional[dict]:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m: return None
    try: return json.loads(m.group(0))
    except Exception: return None


async def _llm_triage(incident: dict) -> Optional[dict]:
    try:
        from emergentintegrations.llm.chat import LlmChat, UserMessage
    except ImportError:
        return None
    api_key = os.environ.get("EMERGENT_LLM_KEY")
    if not api_key:
        return None
    prompt = (
        f"Patient: {incident.get('patient_name') or '—'} · Age {incident.get('patient_age') or '—'}\n"
        f"Chief complaint: {incident.get('chief_complaint') or '—'}\n"
        f"Symptoms: {', '.join(incident.get('symptoms') or []) or '—'}\n"
        f"Address: {incident.get('address') or '—'}\n"
        f"Reporter phone: {incident.get('patient_phone') or '—'}\n\n"
        "Return JSON only."
    )
    try:
        chat = LlmChat(
            api_key=api_key,
            session_id=f"emdispatch-{incident.get('id') or new_id()}",
            system_message=_LLM_SYS,
        ).with_model("gemini", "gemini-2.0-flash")
        text = await chat.send_message(UserMessage(text=prompt))
    except Exception as e:  # noqa
        log.warning("emdispatch LLM triage failed: %s", e)
        return None
    parsed = _parse_json_from_llm(text)
    if not parsed or "priority" not in parsed:
        return None
    parsed["_source"] = "llm"
    return parsed


async def _run_triage(incident: dict) -> dict:
    """Run LLM first, fall back to keyword heuristic. Never raise."""
    text = " ".join([
        incident.get("chief_complaint") or "",
        " ".join(incident.get("symptoms") or []),
    ]).strip()
    result = await _llm_triage(incident) if text else None
    if not result:
        result = _heuristic_triage(text)
    # Sanitize
    priority = str(result.get("priority", "")).upper()
    if priority not in ("RED", "YELLOW", "GREEN"):
        priority = "YELLOW"
    return {
        "triage_priority": priority,
        "triage_summary": (result.get("summary") or "")[:240],
        "triage_recommendation": (result.get("recommendation") or "")[:400],
        "triage_source": result.get("_source", "unknown"),
        "triaged_at": now_iso(),
    }


# ─────────── Incident model & endpoints ───────────
STATUS_FLOW = ["open", "acknowledged", "dispatched", "enroute", "arrived", "closed", "cancelled"]


class IncidentIn(BaseModel):
    patient_name: Optional[str] = None
    patient_age: Optional[int] = None
    patient_gender: Optional[str] = None
    patient_phone: Optional[str] = None
    chief_complaint: str = Field(min_length=2, max_length=500)
    symptoms: Optional[List[str]] = None
    address: Optional[str] = None
    landmark: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    source: Optional[str] = "call"  # call | walk-in | app


class IncidentStatusIn(BaseModel):
    status: str
    note: Optional[str] = None


@hospital_router.get("/incidents")
async def list_incidents(
    status: Optional[str] = None,
    priority: Optional[str] = None,
    limit: int = 100,
    u: dict = HOSP_DEP,
):
    q = {"tenant_id": u["tenant_id"], "hospital_id": u["hospital_id"]}
    if status: q["status"] = status
    if priority: q["triage_priority"] = priority.upper()
    docs = await db.emdispatch_incidents.find(q, {"_id": 0}) \
        .sort("created_at", -1).limit(limit).to_list(length=limit)
    return {"incidents": docs, "count": len(docs)}


@hospital_router.post("/incidents")
async def create_incident(body: IncidentIn, u: dict = HOSP_DEP):
    inc_id = new_id()
    incident = {
        "id": inc_id,
        "tenant_id": u["tenant_id"],
        "hospital_id": u["hospital_id"],
        **body.model_dump(exclude_none=True),
        "status": "open",
        "created_by_id": u["id"],
        "created_by_name": u["name"],
        "created_at": now_iso(),
        "channel": "dispatch-console",
    }
    # Run triage (LLM, then heuristic fallback)
    triage = await _run_triage(incident)
    incident.update(triage)
    await db.emdispatch_incidents.insert_one(incident)
    incident.pop("_id", None)
    return incident


@hospital_router.get("/incidents/{iid}")
async def get_incident(iid: str, u: dict = HOSP_DEP):
    d = await db.emdispatch_incidents.find_one(
        {"id": iid, "tenant_id": u["tenant_id"], "hospital_id": u["hospital_id"]},
        {"_id": 0},
    )
    if not d: raise HTTPException(404, "Incident not found")
    return d


@hospital_router.post("/incidents/{iid}/status")
async def update_incident_status(iid: str, body: IncidentStatusIn, u: dict = HOSP_DEP):
    if body.status not in STATUS_FLOW:
        raise HTTPException(400, f"Invalid status. Allowed: {STATUS_FLOW}")
    upd = {
        "status": body.status,
        "updated_at": now_iso(),
        f"status_at_{body.status}": now_iso(),
    }
    push = {
        "id": new_id(),
        "status": body.status,
        "note": body.note,
        "at": now_iso(),
        "by_id": u["id"],
        "by_name": u["name"],
    }
    r = await db.emdispatch_incidents.update_one(
        {"id": iid, "tenant_id": u["tenant_id"], "hospital_id": u["hospital_id"]},
        {"$set": upd, "$push": {"timeline": push}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Incident not found")
    d = await db.emdispatch_incidents.find_one({"id": iid}, {"_id": 0})
    return d


# ─────────── Voice intake — Whisper transcription + auto-triage ───────────
@hospital_router.post("/incidents/voice-intake")
async def voice_intake(
    file: UploadFile = File(...),
    u: dict = HOSP_DEP,
):
    """Transcribe a dispatcher-recorded voice note, auto-triage the transcript
    and return a NEW open incident. Frontend uploads a webm/wav blob captured
    by MediaRecorder. Max 25 MB per OpenAI Whisper limit."""
    if not file.filename:
        file.filename = "voice-intake.webm"
    ext = file.filename.rsplit(".", 1)[-1].lower()
    if ext not in {"webm", "wav", "mp3", "m4a", "mp4", "mpeg", "mpga"}:
        raise HTTPException(400, f"Unsupported audio format: {ext}")

    raw = await file.read()
    if len(raw) > 25 * 1024 * 1024:
        raise HTTPException(413, "Recording too large (max 25 MB)")

    # Transcribe
    api_key = os.environ.get("EMERGENT_LLM_KEY")
    transcript = ""
    try:
        from emergentintegrations.llm.openai.speech_to_text import OpenAISpeechToText
        import tempfile, os as _os
        with tempfile.NamedTemporaryFile(delete=False, suffix=f".{ext}") as tf:
            tf.write(raw)
            tmp_path = tf.name
        stt = OpenAISpeechToText(api_key=api_key)
        # Library signature: transcribe(file_path=..., model=..., response_format=...)
        result = await stt.transcribe(
            file_path=tmp_path, model="whisper-1", response_format="text",
        )
        transcript = (result if isinstance(result, str)
                       else result.get("text", "") if isinstance(result, dict)
                       else "").strip()
        _os.unlink(tmp_path)
    except Exception as e:  # noqa
        log.warning("Whisper transcription failed: %s", e)
        raise HTTPException(502, f"Transcription failed: {e}")
    if not transcript:
        raise HTTPException(400, "Transcription produced empty text")

    # Build incident + triage
    inc = {
        "id": new_id(),
        "tenant_id": u["tenant_id"],
        "hospital_id": u["hospital_id"],
        "chief_complaint": transcript[:500],
        "voice_transcript": transcript,
        "status": "open",
        "source": "voice",
        "channel": "voice-intake",
        "created_by_id": u["id"],
        "created_by_name": u["name"],
        "created_at": now_iso(),
    }
    triage = await _run_triage(inc)
    inc.update(triage)
    await db.emdispatch_incidents.insert_one(inc)
    inc.pop("_id", None)
    return inc


@hospital_router.get("/dashboard")
async def dashboard_stats(u: dict = HOSP_DEP):
    scope = {"tenant_id": u["tenant_id"], "hospital_id": u["hospital_id"]}
    since = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    active_q = {**scope, "status": {"$nin": ["closed", "cancelled"]}}
    day_q = {**scope, "created_at": {"$gte": since}}
    # Priority counts (active)
    pipeline = [
        {"$match": active_q},
        {"$group": {"_id": "$triage_priority", "n": {"$sum": 1}}},
    ]
    prio = {"RED": 0, "YELLOW": 0, "GREEN": 0}
    async for row in db.emdispatch_incidents.aggregate(pipeline):
        if row["_id"] in prio: prio[row["_id"]] = row["n"]
    # Status counts (active)
    pipeline_s = [{"$match": active_q}, {"$group": {"_id": "$status", "n": {"$sum": 1}}}]
    status_counts = {}
    async for row in db.emdispatch_incidents.aggregate(pipeline_s):
        status_counts[row["_id"]] = row["n"]
    total_24h = await db.emdispatch_incidents.count_documents(day_q)
    return {
        "priorities": prio,
        "status_counts": status_counts,
        "active_total": sum(prio.values()),
        "last_24h_total": total_24h,
    }


# ─────────── Admin: hospital-user CRUD ───────────
class HospitalUserIn(BaseModel):
    name: str = Field(min_length=2)
    email: EmailStr
    password: str = Field(min_length=6)
    phone: Optional[str] = None
    role: str = Field(default="dispatcher")


class HospitalUserUpdate(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    is_active: Optional[bool] = None
    password: Optional[str] = None
    role: Optional[str] = None


@admin_router.get("/{hid}/users")
async def list_hospital_users(hid: str, user: dict = Depends(ADMIN_DEP)):
    docs = await db.hospital_users.find(
        {"tenant_id": user["tenant_id"], "hospital_id": hid},
        {"_id": 0, "password_hash": 0},
    ).sort("created_at", -1).to_list(length=100)
    return {"users": docs, "count": len(docs)}


@admin_router.post("/{hid}/users")
async def create_hospital_user(hid: str, body: HospitalUserIn,
                                  user: dict = Depends(ADMIN_DEP)):
    hosp = await db.hospitals.find_one({"id": hid, "tenant_id": user["tenant_id"]})
    if not hosp: raise HTTPException(404, "Hospital not found")
    email = body.email.lower()
    if await db.hospital_users.find_one({"email": email}):
        raise HTTPException(400, "A dispatcher with this email already exists")
    uid = new_id()
    doc = {
        "id": uid,
        "tenant_id": user["tenant_id"],
        "hospital_id": hid,
        "name": body.name,
        "email": email,
        "phone": body.phone,
        "password_hash": hash_password(body.password),
        "role": body.role or "dispatcher",
        "is_active": True,
        "created_at": now_iso(),
        "created_by_id": user["id"],
    }
    await db.hospital_users.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "hospital-user.create", uid)
    doc.pop("password_hash", None)
    doc.pop("_id", None)
    return doc


@admin_router.put("/{hid}/users/{uid}")
async def update_hospital_user(hid: str, uid: str, body: HospitalUserUpdate,
                                  user: dict = Depends(ADMIN_DEP)):
    upd = {}
    for k in ("name", "phone", "is_active", "role"):
        v = getattr(body, k)
        if v is not None: upd[k] = v
    if body.password:
        upd["password_hash"] = hash_password(body.password)
    if not upd:
        raise HTTPException(400, "Nothing to update")
    upd["updated_at"] = now_iso()
    r = await db.hospital_users.update_one(
        {"id": uid, "hospital_id": hid, "tenant_id": user["tenant_id"]},
        {"$set": upd},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Dispatcher not found")
    d = await db.hospital_users.find_one({"id": uid}, {"_id": 0, "password_hash": 0})
    return d


@admin_router.delete("/{hid}/users/{uid}")
async def delete_hospital_user(hid: str, uid: str,
                                  user: dict = Depends(ADMIN_DEP)):
    r = await db.hospital_users.delete_one(
        {"id": uid, "hospital_id": hid, "tenant_id": user["tenant_id"]},
    )
    if r.deleted_count == 0:
        raise HTTPException(404, "Dispatcher not found")
    await audit(user["tenant_id"], user["id"], "hospital-user.delete", uid)
    return {"ok": True}
