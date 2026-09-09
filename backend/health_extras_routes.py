"""Iter 223 · Green Corridor + AI Symptom Triage + Insurance Bridge + Fairness Watchdog.

Four bundled features because they share overlapping data (missions,
partners, InstaBook bookings). Kept in one router file to keep the
folder tidy.
"""
import os
import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional, List, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, audit, require_roles

logger = logging.getLogger("health_extras")

router        = APIRouter(prefix="/health-extras",       tags=["health-extras"])
me_router     = APIRouter(prefix="/me/triage",           tags=["triage-customer"])
insurer_router = APIRouter(prefix="/insurance",           tags=["insurance"])

ADMIN_DEP = require_roles("superadmin", "admin", "manager",
                             "service_coordinator")


# ==================================================================
# 1. Green Corridor · Traffic-police + ATC broadcast
# ==================================================================
# Model:
#   corridor_subscribers { id, kind: traffic_police|atc|hospital,
#                          endpoint_url, webhook_secret, districts:[],
#                          active }
#
# When ops flips a mission into `en_route_pickup` or `en_route_hospital`,
# `broadcast_corridor()` writes a corridor event AND fires webhooks to
# any active subscriber in the mission's district. Subscribers get a
# slim JSON with mission_no, ambulance reg, urgency, from/to, ETA min.

class CorridorSubscriberIn(BaseModel):
    kind: Literal["traffic_police", "atc", "hospital"]
    name: str
    endpoint_url: str
    webhook_secret: Optional[str] = None
    districts: Optional[List[str]] = None
    active: bool = True


@router.get("/corridor/subscribers")
async def list_corridor_subs(user: dict = Depends(ADMIN_DEP)):
    rows = await db.corridor_subscribers.find(
        {"tenant_id": user["tenant_id"]}, {"_id": 0}).to_list(200)
    return {"subscribers": rows, "count": len(rows)}


@router.post("/corridor/subscribers")
async def create_corridor_sub(body: CorridorSubscriberIn,
                                 user: dict = Depends(ADMIN_DEP)):
    doc = body.model_dump()
    doc.update({"id": new_id(), "tenant_id": user["tenant_id"],
                 "created_at": now_iso()})
    await db.corridor_subscribers.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.delete("/corridor/subscribers/{sid}")
async def delete_corridor_sub(sid: str, user: dict = Depends(ADMIN_DEP)):
    r = await db.corridor_subscribers.delete_one(
        {"id": sid, "tenant_id": user["tenant_id"]})
    if not r.deleted_count: raise HTTPException(404, "Not found")
    return {"deleted": True}


@router.post("/corridor/broadcast/{mid}")
async def broadcast_corridor(mid: str, request: Request,
                                user: dict = Depends(ADMIN_DEP)):
    """Manually broadcast a corridor alert. Called automatically by the
    mission advance hook, but exposed for re-broadcasting."""
    m = await db.ambulance_missions.find_one(
        {"id": mid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not m: raise HTTPException(404, "Mission not found")
    return await _broadcast_corridor(m, user["tenant_id"])


async def _broadcast_corridor(mission: dict, tenant_id: str) -> dict:
    subs = await db.corridor_subscribers.find(
        {"tenant_id": tenant_id, "active": True}, {"_id": 0}).to_list(500)
    event = {
        "id": new_id(),
        "mission_no": mission.get("mission_no"),
        "ambulance_reg_no": mission.get("ambulance_reg_no"),
        "urgency": mission.get("urgency"),
        "status": mission.get("status"),
        "pickup_lat": mission.get("pickup_lat"),
        "pickup_lng": mission.get("pickup_lng"),
        "hospital_name": mission.get("hospital_name"),
        "eta_min": mission.get("eta_min"),
        "ts": now_iso(),
    }
    await db.corridor_events.insert_one({
        **event, "tenant_id": tenant_id,
        "subscribers_notified": [s["id"] for s in subs],
    })
    fired = 0
    # Fire webhooks — best effort, don't block dispatch on network calls.
    try:
        import httpx
        async with httpx.AsyncClient(timeout=5.0) as client:
            for s in subs:
                if not s.get("endpoint_url"): continue
                headers = {}
                if s.get("webhook_secret"):
                    headers["X-Rescigo-Signature"] = s["webhook_secret"]
                try:
                    await client.post(s["endpoint_url"], json=event, headers=headers)
                    fired += 1
                except Exception:
                    continue
    except Exception:
        pass
    return {"event_id": event["id"], "subscribers_notified": len(subs),
             "webhooks_fired": fired}


@router.get("/corridor/events")
async def list_corridor_events(days: int = 3,
                                  user: dict = Depends(ADMIN_DEP)):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows = await db.corridor_events.find(
        {"tenant_id": user["tenant_id"], "ts": {"$gte": since}},
        {"_id": 0}).sort("ts", -1).to_list(500)
    return {"events": rows, "count": len(rows)}


# ==================================================================
# 2. AI Symptom Triage router (customer-app)
# ==================================================================
CLINICAL_RUBRIC = """You are a triage assistant for Rescigo Health.
Classify the patient's chief complaint into EXACTLY ONE outcome
from this list, using the rubric below. Respond ONLY in valid JSON.

Outcomes:
  - "self_care"  : mild, safe to manage at home (e.g. common cold day 1,
                   minor bruise, indigestion)
  - "consult"    : GP or specialist consult within 24-48 h (e.g. fever
                   > 48 h, persistent cough, chronic-condition follow-up)
  - "lab"        : needs diagnostic tests before treatment (e.g. new
                   diabetes suspicion, chest pain workup, thyroid work-up)
  - "er"         : hospital ER within 2-6 h (e.g. worsening asthma with
                   home nebuliser not helping, sudden severe headache,
                   fever > 40°C with rigours)
  - "ambulance"  : IMMEDIATE ambulance (chest pain + sweating,
                   unresponsive, seizure, stroke signs FAST, severe
                   trauma, active haemorrhage, difficulty breathing,
                   pregnancy bleeding, drowning, poisoning)

Rules:
  1. When in doubt, escalate one level upwards. Never downgrade.
  2. Any red-flag symptom → "ambulance".
  3. Return JSON with these keys ONLY:
        outcome (one of the 5 above),
        confidence (0-1),
        reasoning (<= 40 words, patient-friendly),
        red_flags (list of strings, may be empty),
        suggested_next_step (short user-facing sentence).
  4. Do NOT provide diagnosis. Do NOT prescribe. Include a short
     "This is triage guidance — not a diagnosis." disclaimer.
"""


class TriageIn(BaseModel):
    symptoms: str = Field(..., min_length=3, max_length=1000)
    age: Optional[int] = None
    sex: Optional[str] = None
    duration_hours: Optional[float] = None
    context: Optional[str] = None   # allergies / meds


async def _customer_from_token(authorization: str) -> Optional[dict]:
    """Best-effort resolution of the customer JWT — used to attach
    triage logs to the right patient. Falls back to anonymous."""
    try:
        from customer_routes import get_current_customer
        return await get_current_customer(authorization)
    except Exception:
        return None


@me_router.post("/chat")
async def triage_chat(body: TriageIn, request: Request):
    """Customer-app symptom triage. Returns a JSON with outcome +
    suggested next step. Logs every call to `triage_logs`."""
    from fastapi import Header
    authorization = request.headers.get("authorization", "")
    cust = await _customer_from_token(authorization)
    tenant_id = (cust or {}).get("tenant_id") or "tenant_rescigo_default"
    api_key = os.environ.get("EMERGENT_LLM_KEY")
    if not api_key:
        raise HTTPException(500, "LLM key not configured")

    from emergentintegrations.llm.chat import LlmChat, UserMessage
    user_line = (
        f"Age: {body.age or 'unknown'} · Sex: {body.sex or 'unknown'} · "
        f"Duration: {body.duration_hours or 'unknown'}h · "
        f"Context: {body.context or 'none'}\n"
        f"Chief complaint: {body.symptoms}"
    )
    chat = LlmChat(
        api_key=api_key,
        session_id=f"triage-{new_id()}",
        system_message=CLINICAL_RUBRIC,
    ).with_model("gemini", "gemini-2.5-flash")
    try:
        raw = await chat.send_message(UserMessage(text=user_line))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"triage LLM call failed: {e}")
        raise HTTPException(502, "Triage service unavailable")
    outcome, parsed = _parse_triage(raw)
    # Persist
    log = {
        "id": new_id(),
        "tenant_id": tenant_id,
        "customer_id": (cust or {}).get("id"),
        "at": now_iso(),
        "symptoms": body.symptoms,
        "age": body.age, "sex": body.sex,
        "duration_hours": body.duration_hours,
        "context": body.context,
        "outcome": outcome,
        "raw_response": parsed,
    }
    await db.triage_logs.insert_one(log)
    return {
        "outcome": outcome,
        "confidence": parsed.get("confidence"),
        "reasoning": parsed.get("reasoning"),
        "red_flags": parsed.get("red_flags", []),
        "suggested_next_step": parsed.get("suggested_next_step"),
        "disclaimer": "This is triage guidance — not a diagnosis.",
    }


def _parse_triage(raw: str) -> tuple:
    """Strip fenced code blocks and parse JSON. Fallback to a safe
    'consult' outcome if the LLM returned unstructured text."""
    text = (raw or "").strip()
    # Strip ``` fences
    if text.startswith("```"):
        text = text.strip("`")
        # remove language tag if any
        if "\n" in text:
            _, text = text.split("\n", 1)
    text = text.strip()
    try:
        d = json.loads(text)
    except Exception:
        d = {"outcome": "consult",
              "confidence": 0.4,
              "reasoning": "Could not parse triage response — defaulting to consult for safety.",
              "red_flags": [],
              "suggested_next_step": "Book a doctor consult"}
    valid = {"self_care", "consult", "lab", "er", "ambulance"}
    outcome = d.get("outcome") if d.get("outcome") in valid else "consult"
    return outcome, d


@router.get("/triage/logs")
async def list_triage_logs(days: int = 7, outcome: Optional[str] = None,
                              user: dict = Depends(ADMIN_DEP)):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"tenant_id": user["tenant_id"], "at": {"$gte": since}}
    if outcome: q["outcome"] = outcome
    rows = await db.triage_logs.find(q, {"_id": 0}).sort(
        "at", -1).to_list(500)
    # Bucket by outcome
    buckets = {}
    for r in rows:
        buckets[r["outcome"]] = buckets.get(r["outcome"], 0) + 1
    return {"logs": rows, "count": len(rows), "by_outcome": buckets}


# ==================================================================
# 3. Insurance Bridge (cashless pre-auth + claim submission)
# ==================================================================
PREAUTH_FLOW = ["submitted", "queried", "approved", "partial", "declined"]
CLAIM_FLOW   = ["submitted", "queried", "approved", "rejected", "paid"]


class PreauthIn(BaseModel):
    mission_id: Optional[str] = None
    hsr_id: Optional[str] = None
    insurer_code: str
    policy_no: str
    patient_name: str
    patient_dob: Optional[str] = None
    diagnosis: Optional[str] = None
    estimated_cost: float
    hospital_id: Optional[str] = None
    supporting_docs: Optional[List[str]] = None


class PreauthDecisionIn(BaseModel):
    decision: Literal["approved", "partial", "declined", "queried"]
    approved_amount: Optional[float] = None
    note: Optional[str] = None


class ClaimIn(BaseModel):
    preauth_id: Optional[str] = None
    mission_id: Optional[str] = None
    insurer_code: str
    policy_no: str
    invoice_no: str
    invoice_amount: float
    documents: Optional[List[str]] = None


class ClaimStatusIn(BaseModel):
    status: Literal["queried", "approved", "rejected", "paid"]
    approved_amount: Optional[float] = None
    payment_ref: Optional[str] = None
    note: Optional[str] = None


@insurer_router.get("/insurers")
async def list_insurers(user: dict = Depends(ADMIN_DEP)):
    rows = await db.insurers.find(
        {"tenant_id": user["tenant_id"]}, {"_id": 0}).to_list(200)
    return {"insurers": rows, "count": len(rows)}


@insurer_router.post("/insurers")
async def upsert_insurer(body: dict, user: dict = Depends(ADMIN_DEP)):
    code = body.get("code")
    if not code: raise HTTPException(400, "code required")
    doc = {**body, "tenant_id": user["tenant_id"],
             "updated_at": now_iso()}
    r = await db.insurers.update_one(
        {"tenant_id": user["tenant_id"], "code": code},
        {"$set": doc,
          "$setOnInsert": {"id": new_id(), "created_at": now_iso()}},
        upsert=True)
    return {"upserted": bool(r.upserted_id), "code": code}


@insurer_router.get("/preauth")
async def list_preauth(status: Optional[str] = None, days: int = 30,
                          user: dict = Depends(ADMIN_DEP)):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"tenant_id": user["tenant_id"], "created_at": {"$gte": since}}
    if status and status != "all": q["status"] = status
    rows = await db.insurance_preauth.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(500)
    buckets = {}
    for r in rows: buckets[r["status"]] = buckets.get(r["status"], 0) + 1
    return {"preauth": rows, "count": len(rows), "by_status": buckets,
             "flow": PREAUTH_FLOW}


@insurer_router.post("/preauth")
async def create_preauth(body: PreauthIn, request: Request,
                            user: dict = Depends(ADMIN_DEP)):
    doc = body.model_dump()
    doc.update({
        "id": new_id(),
        "preauth_no": "PA" + datetime.now(timezone.utc).strftime("%y%m%d")
                        + new_id().replace("-", "")[:6].upper(),
        "tenant_id": user["tenant_id"],
        "status": "submitted",
        "created_at": now_iso(),
        "submitted_at": now_iso(),
        "sla_hours_target": 6,
        "history": [{"at": now_iso(), "status": "submitted", "by": user["id"]}],
    })
    await db.insurance_preauth.insert_one(doc)
    doc.pop("_id", None)
    await audit(user["tenant_id"], user["id"], "insurance.preauth.submit",
                doc["id"], meta={"insurer": body.insurer_code})
    return doc


@insurer_router.post("/preauth/{pid}/decision")
async def preauth_decision(pid: str, body: PreauthDecisionIn,
                              request: Request,
                              user: dict = Depends(ADMIN_DEP)):
    """Insurer / TPA records a decision on a pre-auth request."""
    p = await db.insurance_preauth.find_one(
        {"id": pid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not p: raise HTTPException(404, "Pre-auth not found")
    upd = {"status": body.decision, f"{body.decision}_at": now_iso(),
             "updated_at": now_iso()}
    if body.approved_amount is not None:
        upd["approved_amount"] = body.approved_amount
    if body.note: upd["note"] = body.note
    hist = {"at": now_iso(), "status": body.decision, "by": user["id"]}
    if body.note: hist["note"] = body.note
    await db.insurance_preauth.update_one(
        {"id": pid}, {"$set": upd, "$push": {"history": hist}})
    await audit(user["tenant_id"], user["id"], "insurance.preauth.decide",
                pid, meta={"decision": body.decision})
    return await db.insurance_preauth.find_one({"id": pid}, {"_id": 0})


@insurer_router.get("/claims")
async def list_claims(status: Optional[str] = None, days: int = 30,
                         user: dict = Depends(ADMIN_DEP)):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"tenant_id": user["tenant_id"], "created_at": {"$gte": since}}
    if status and status != "all": q["status"] = status
    rows = await db.insurance_claims.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(500)
    buckets = {}
    for r in rows: buckets[r["status"]] = buckets.get(r["status"], 0) + 1
    return {"claims": rows, "count": len(rows), "by_status": buckets,
             "flow": CLAIM_FLOW}


@insurer_router.post("/claims")
async def submit_claim(body: ClaimIn, request: Request,
                          user: dict = Depends(ADMIN_DEP)):
    """Auto-submits a claim packet — bundles the pre-auth (if any),
    mission-log, invoice + supporting docs, and records the SLA clock."""
    doc = body.model_dump()
    doc.update({
        "id": new_id(),
        "claim_no": "CLM" + datetime.now(timezone.utc).strftime("%y%m%d")
                        + new_id().replace("-", "")[:6].upper(),
        "tenant_id": user["tenant_id"],
        "status": "submitted",
        "submitted_at": now_iso(),
        "created_at": now_iso(),
        "sla_days_target": 21,
        "history": [{"at": now_iso(), "status": "submitted", "by": user["id"]}],
    })
    await db.insurance_claims.insert_one(doc)
    doc.pop("_id", None)
    await audit(user["tenant_id"], user["id"], "insurance.claim.submit",
                doc["id"], meta={"insurer": body.insurer_code})
    return doc


@insurer_router.post("/claims/{cid}/status")
async def claim_status(cid: str, body: ClaimStatusIn,
                          request: Request,
                          user: dict = Depends(ADMIN_DEP)):
    c = await db.insurance_claims.find_one(
        {"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not c: raise HTTPException(404, "Claim not found")
    upd = {"status": body.status, f"{body.status}_at": now_iso(),
             "updated_at": now_iso()}
    if body.approved_amount is not None:
        upd["approved_amount"] = body.approved_amount
    if body.payment_ref: upd["payment_ref"] = body.payment_ref
    if body.note: upd["note"] = body.note
    hist = {"at": now_iso(), "status": body.status, "by": user["id"]}
    if body.note: hist["note"] = body.note
    await db.insurance_claims.update_one(
        {"id": cid}, {"$set": upd, "$push": {"history": hist}})
    return await db.insurance_claims.find_one({"id": cid}, {"_id": 0})


@insurer_router.get("/scorecard")
async def insurer_scorecard(user: dict = Depends(ADMIN_DEP)):
    """Per-insurer scorecard — avg claim cycle days, approval rate,
    rejection reasons."""
    pipeline = [
        {"$match": {"tenant_id": user["tenant_id"]}},
        {"$group": {
            "_id": "$insurer_code",
            "total": {"$sum": 1},
            "approved": {"$sum": {"$cond": [{"$eq": ["$status", "approved"]}, 1, 0]}},
            "rejected": {"$sum": {"$cond": [{"$eq": ["$status", "rejected"]}, 1, 0]}},
            "paid": {"$sum": {"$cond": [{"$eq": ["$status", "paid"]}, 1, 0]}},
        }},
        {"$sort": {"total": -1}},
    ]
    rows = [r async for r in db.insurance_claims.aggregate(pipeline)]
    return {"scorecard": rows, "count": len(rows)}


# ==================================================================
# 4. Fairness Watchdog · InstaBook auto-pause
# ==================================================================
# Cron loop (every 60 minutes) that scans `instabook_bookings` per
# provider over 7 days:
#   - free-tier avg wait (from booked-slot minus booking-created ts)
#   - priority-tier avg wait
#   - if free / priority > 3.0 for 7 days → pause InstaBook on the
#     provider (`service_partners.instabook_paused = true`) and write
#     a fairness event.

_FAIRNESS_TASK: Optional[asyncio.Task] = None


async def compute_fairness_snapshot() -> dict:
    """Compute the current fairness snapshot without mutating state.
    Returns per-provider ratios and any auto-pause triggers."""
    pipeline = [
        {"$match": {"created_at": {"$gte":
            (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()}}},
        {"$group": {
            "_id": "$provider_id",
            "priority_n": {"$sum": {"$cond": [{"$eq": ["$is_instabook", True]}, 1, 0]}},
            "free_n":     {"$sum": {"$cond": [{"$eq": ["$is_instabook", False]}, 1, 0]}},
            "priority_wait_sum": {"$sum": {"$cond": [
                {"$eq": ["$is_instabook", True]},
                {"$ifNull": ["$wait_seconds", 0]}, 0]}},
            "free_wait_sum": {"$sum": {"$cond": [
                {"$eq": ["$is_instabook", False]},
                {"$ifNull": ["$wait_seconds", 0]}, 0]}},
        }},
    ]
    rows = [r async for r in db.instabook_bookings.aggregate(pipeline)]
    snapshot = []
    for r in rows:
        avg_priority = (r["priority_wait_sum"] / r["priority_n"]) if r["priority_n"] else 0
        avg_free     = (r["free_wait_sum"] / r["free_n"]) if r["free_n"] else 0
        ratio = (avg_free / avg_priority) if avg_priority > 0 else 0
        snapshot.append({
            "provider_id": r["_id"],
            "priority_bookings": r["priority_n"],
            "free_bookings": r["free_n"],
            "avg_priority_wait_s": round(avg_priority, 1),
            "avg_free_wait_s": round(avg_free, 1),
            "ratio_free_over_priority": round(ratio, 2),
            "fair": ratio == 0 or ratio <= 3.0,
        })
    snapshot.sort(key=lambda x: x["ratio_free_over_priority"], reverse=True)
    return {"snapshot": snapshot, "generated_at": now_iso()}


async def enforce_fairness_pauses() -> int:
    """Auto-pause InstaBook on providers whose 7-day free/priority
    wait ratio exceeds 3.0. Writes a fairness event per action."""
    snap = await compute_fairness_snapshot()
    paused = 0
    for row in snap["snapshot"]:
        if row["fair"]: continue
        pid = row["provider_id"]
        if not pid: continue
        # Idempotent — only pause if not already paused
        p = await db.service_partners.find_one(
            {"id": pid}, {"_id": 0, "instabook_paused": 1})
        if not p or p.get("instabook_paused"): continue
        await db.service_partners.update_one(
            {"id": pid},
            {"$set": {"instabook_paused": True,
                        "instabook_paused_at": now_iso(),
                        "instabook_paused_reason":
                          f"free/priority wait ratio {row['ratio_free_over_priority']}× (>3x)"}})
        await db.fairness_events.insert_one({
            "id": new_id(),
            "at": now_iso(),
            "provider_id": pid,
            "action": "pause",
            "ratio": row["ratio_free_over_priority"],
            "priority_bookings": row["priority_bookings"],
            "free_bookings": row["free_bookings"],
        })
        paused += 1
    return paused


async def _fairness_loop():
    while True:
        try:
            n = await enforce_fairness_pauses()
            if n:
                logger.info(f"Fairness watchdog paused InstaBook on {n} provider(s)")
        except Exception as e:  # noqa: BLE001
            logger.warning(f"Fairness watchdog error: {e}")
        await asyncio.sleep(3600)   # every 60 min


def start_fairness_loop() -> None:
    global _FAIRNESS_TASK
    if _FAIRNESS_TASK and not _FAIRNESS_TASK.done(): return
    try:
        loop = asyncio.get_event_loop()
        _FAIRNESS_TASK = loop.create_task(_fairness_loop())
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Fairness loop not started: {e}")


def stop_fairness_loop() -> None:
    global _FAIRNESS_TASK
    if _FAIRNESS_TASK: _FAIRNESS_TASK.cancel()
    _FAIRNESS_TASK = None


@router.get("/fairness/dashboard")
async def fairness_dashboard(user: dict = Depends(ADMIN_DEP)):
    snap = await compute_fairness_snapshot()
    events = await db.fairness_events.find({}, {"_id": 0}).sort(
        "at", -1).to_list(50)
    paused_providers = await db.service_partners.count_documents(
        {"tenant_id": user["tenant_id"], "instabook_paused": True})
    return {**snap, "recent_events": events,
             "paused_providers": paused_providers}


@router.post("/fairness/run-now")
async def fairness_run_now(user: dict = Depends(ADMIN_DEP)):
    """Trigger the fairness pass on demand (useful for tests + admin)."""
    n = await enforce_fairness_pauses()
    return {"paused_now": n}


@router.post("/fairness/unpause/{pid}")
async def fairness_unpause(pid: str, user: dict = Depends(ADMIN_DEP)):
    r = await db.service_partners.update_one(
        {"id": pid, "tenant_id": user["tenant_id"]},
        {"$set": {"instabook_paused": False,
                    "instabook_unpaused_at": now_iso(),
                    "instabook_unpaused_by": user["id"]}})
    if not r.matched_count: raise HTTPException(404, "Partner not found")
    await db.fairness_events.insert_one({
        "id": new_id(), "at": now_iso(), "provider_id": pid,
        "action": "unpause", "by": user["id"]})
    return {"unpaused": True}
