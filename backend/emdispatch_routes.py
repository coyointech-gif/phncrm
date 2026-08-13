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


# Available permission keys — mirror the frontend Hospitals.jsx CMS.
HOSP_PERMISSIONS = {"view", "triage", "dispatch", "close", "voice", "manage_users"}


def require_permission(*needed: str):
    """FastAPI dependency factory — enforces at least one of the permissions.
    Users whose `permissions` list contains any of the requested keys pass
    through; the 'admin' role bypasses all checks. Users with an empty
    `permissions` list default to `view` only (safe fallback for the
    legacy seeded dispatcher who has no explicit permissions set)."""
    async def _check(u: dict = HOSP_DEP):
        if u.get("role") == "admin":
            return u
        perms = set(u.get("permissions") or [])
        if not perms:
            perms = {"view"}
        if not any(k in perms for k in needed):
            raise HTTPException(
                403,
                f"You need one of {sorted(needed)} to perform this action.",
            )
        return u
    return _check


# ─────────── Public: Login (password) ───────────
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
            "permissions": user.get("permissions", []),
            "hospital_id": user["hospital_id"],
            "hospital_name": hosp["name"] if hosp else "",
        },
    }


# ─────────── Public: Passwordless OTP login ───────────
class OtpRequestIn(BaseModel):
    email: EmailStr


class OtpVerifyIn(BaseModel):
    email: EmailStr
    otp: str


@public_router.post("/login/otp")
async def hospital_otp_request(body: OtpRequestIn):
    """Send a 6-digit OTP to the dispatcher's email. Always returns
    `{sent: True}` — never reveals whether the email exists."""
    import secrets
    email = body.email.lower().strip()
    otp = f"{secrets.randbelow(1000000):06d}"
    user = await db.hospital_users.find_one({"email": email, "is_active": True})
    if user:
        await db.hospital_otp_challenges.insert_one({
            "id": new_id(),
            "email": email,
            "otp_hash": hash_password(otp),
            "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(),
            "consumed": False,
            "created_at": now_iso(),
        })
        try:
            from email_service import send_email
            html = f"""
            <div style="font-family:Inter,system-ui,sans-serif;max-width:520px;margin:0 auto;padding:32px;background:#0F172A;color:#F8FAFC;border-radius:16px">
              <div style="background:#DC2626;padding:14px;border-radius:12px;display:inline-flex;align-items:center;gap:8px;margin-bottom:22px">
                <span style="font-weight:900;letter-spacing:0.2em;font-size:11px;text-transform:uppercase">EmDispatch · Sign-in code</span>
              </div>
              <h1 style="font-size:26px;margin:0 0 8px 0">Your verification code</h1>
              <p style="color:#94A3B8;margin:0 0 24px 0">Enter this within 10 minutes to sign into the Emergency Dispatch Console.</p>
              <div style="background:#1E293B;padding:24px;border-radius:14px;text-align:center;letter-spacing:0.4em;font-family:'JetBrains Mono',monospace;font-size:34px;font-weight:800;color:#DC2626">{otp}</div>
              <p style="color:#64748B;font-size:11px;margin-top:24px">If you didn't request this, ignore this email — your account stays safe.</p>
            </div>
            """
            await send_email(
                to=email,
                subject=f"EmDispatch · {otp[:3]} {otp[3:]} is your sign-in code",
                html=html,
                template_kind="emdispatch_login_otp",
                tenant_id=user["tenant_id"],
                related_id=user["id"], related_kind="hospital_user",
            )
        except Exception:  # noqa
            log.exception("EmDispatch OTP email send failed")
    return {"sent": True}


@public_router.post("/login/verify")
async def hospital_otp_verify(body: OtpVerifyIn):
    email = body.email.lower().strip()
    otp = (body.otp or "").strip()
    now = datetime.now(timezone.utc).isoformat()
    ch = await db.hospital_otp_challenges.find_one(
        {"email": email, "consumed": False, "expires_at": {"$gt": now}},
        sort=[("created_at", -1)],
    )
    if not ch or not verify_password(otp, ch["otp_hash"]):
        raise HTTPException(401, "Invalid or expired code")
    await db.hospital_otp_challenges.update_one({"id": ch["id"]}, {"$set": {"consumed": True}})
    user = await db.hospital_users.find_one({"email": email, "is_active": True})
    if not user:
        raise HTTPException(401, "Account not found or disabled")
    hosp = await db.hospitals.find_one({"id": user["hospital_id"]}, {"_id": 0, "name": 1, "id": 1})
    token = create_hospital_token(user["id"], user["hospital_id"], user["tenant_id"])
    return {
        "token": token,
        "user": {
            "id": user["id"], "name": user["name"], "email": user["email"],
            "role": user.get("role", "dispatcher"),
            "permissions": user.get("permissions", []),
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
async def create_incident(body: IncidentIn, u: dict = Depends(require_permission("triage", "dispatch"))):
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
async def update_incident_status(iid: str, body: IncidentStatusIn, u: dict = Depends(require_permission("dispatch", "close"))):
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
    u: dict = Depends(require_permission("voice", "triage")),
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
    permissions: Optional[List[str]] = None
    send_credentials_email: Optional[bool] = True


class HospitalUserUpdate(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    is_active: Optional[bool] = None
    password: Optional[str] = None
    role: Optional[str] = None
    permissions: Optional[List[str]] = None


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
        "permissions": body.permissions or _default_permissions(body.role or "dispatcher"),
        "is_active": True,
        "created_at": now_iso(),
        "created_by_id": user["id"],
    }
    await db.hospital_users.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "hospital-user.create", uid)

    # Email credentials to the new user (best-effort — never blocks creation)
    if body.send_credentials_email:
        try:
            from email_service import send_email
            login_url = os.environ.get("APP_URL", "").rstrip("/") + "/emdispatch/login"
            html = f"""
            <div style="font-family:Inter,system-ui,sans-serif;max-width:560px;margin:0 auto;padding:32px;background:#0F172A;color:#F8FAFC;border-radius:16px">
              <div style="background:#DC2626;padding:14px;border-radius:12px;display:inline-flex;align-items:center;gap:8px;margin-bottom:24px">
                <span style="font-weight:900;letter-spacing:0.2em;font-size:11px;text-transform:uppercase">EmDispatch · Access granted</span>
              </div>
              <h1 style="font-size:26px;margin:0 0 8px 0">Welcome, {body.name}</h1>
              <p style="color:#94A3B8;margin:0 0 24px 0">
                {hosp['name']} has enrolled you in the Emergency Dispatch Console.
              </p>
              <div style="background:#1E293B;padding:20px;border-radius:12px;margin-bottom:18px">
                <div style="color:#64748B;font-size:11px;text-transform:uppercase;letter-spacing:0.2em;margin-bottom:6px">Login URL</div>
                <div style="color:#F8FAFC;font-size:14px;font-family:monospace">{login_url}</div>
              </div>
              <div style="background:#1E293B;padding:20px;border-radius:12px;margin-bottom:18px">
                <div style="color:#64748B;font-size:11px;text-transform:uppercase;letter-spacing:0.2em;margin-bottom:6px">Email</div>
                <div style="color:#F8FAFC;font-size:14px;font-family:monospace">{email}</div>
                <div style="color:#64748B;font-size:11px;text-transform:uppercase;letter-spacing:0.2em;margin:12px 0 6px 0">Temporary password</div>
                <div style="color:#DC2626;font-size:16px;font-family:monospace;font-weight:800">{body.password}</div>
              </div>
              <p style="color:#94A3B8;font-size:13px;margin:14px 0">You can sign in with either the password above <b>or</b> a one-time code sent to this email.</p>
              <p style="color:#64748B;font-size:11px;margin-top:24px">If you didn't expect this account, please contact your hospital administrator.</p>
            </div>
            """
            await send_email(
                to=email,
                subject=f"EmDispatch · Access for {hosp['name']}",
                html=html,
                template_kind="emdispatch_credentials",
                tenant_id=user["tenant_id"],
                related_id=uid, related_kind="hospital_user",
            )
        except Exception:  # noqa
            log.exception("EmDispatch credentials email failed")

    doc.pop("password_hash", None)
    doc.pop("_id", None)
    return doc


def _default_permissions(role: str) -> list:
    """Sensible starting permissions by role."""
    if role == "admin":
        return ["view", "triage", "dispatch", "close", "manage_staff", "view_reports"]
    if role == "supervisor":
        return ["view", "triage", "dispatch", "close", "view_reports"]
    # dispatcher (default)
    return ["view", "triage", "dispatch", "close"]


@admin_router.put("/{hid}/users/{uid}")
async def update_hospital_user(hid: str, uid: str, body: HospitalUserUpdate,
                                  user: dict = Depends(ADMIN_DEP)):
    upd = {}
    for k in ("name", "phone", "is_active", "role", "permissions"):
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
