"""Customer health profile — loved ones, vaccine reminders, pill reminders.

All endpoints are customer-scoped (auth via get_current_customer).
Data lives in three MongoDB collections:
  • customer_loved_ones          — family members + conditions
  • customer_vaccine_reminders   — vaccination schedule per loved one
  • customer_pill_reminders      — daily medication schedule per loved one
"""
from datetime import datetime, timezone, timedelta
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, get_current_customer

router = APIRouter(tags=["customer-health-profile"])

VALID_RELATIONS = {
    "son", "daughter", "wife", "husband", "mother", "father",
    "brother", "sister", "grandfather", "grandmother", "self", "other",
}

# Iter 155 Phase 1 — Care Kind unlocks the right tracker for each loved one.
VALID_KINDS = {"self", "woman", "pregnant", "baby", "elder", "pet"}


# ────────────────────────────── Models ──────────────────────────────
class LovedOneIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    age: Optional[int] = Field(default=None, ge=0, le=130)
    relation: str
    kind: Optional[str] = "self"
    diseases: List[str] = Field(default_factory=list)
    notes: Optional[str] = Field(default=None, max_length=500)


class VaccineReminderIn(BaseModel):
    loved_one_id: str
    vaccine_name: str = Field(min_length=1, max_length=120)
    due_date: str  # ISO YYYY-MM-DD
    given: bool = False
    notes: Optional[str] = Field(default=None, max_length=300)


class VaccineReminderPatch(BaseModel):
    vaccine_name: Optional[str] = None
    due_date: Optional[str] = None
    given: Optional[bool] = None
    notes: Optional[str] = None


class PillReminderIn(BaseModel):
    loved_one_id: str
    medicine_name: str = Field(min_length=1, max_length=120)
    dosage: Optional[str] = Field(default=None, max_length=80)
    times_of_day: List[str] = Field(default_factory=list)   # e.g. ["08:00", "20:00"]
    start_date: Optional[str] = None   # YYYY-MM-DD
    end_date: Optional[str] = None
    active: bool = True
    notes: Optional[str] = Field(default=None, max_length=300)


class PillReminderPatch(BaseModel):
    medicine_name: Optional[str] = None
    dosage: Optional[str] = None
    times_of_day: Optional[List[str]] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    active: Optional[bool] = None
    notes: Optional[str] = None


def _scope(cust: dict) -> dict:
    return {"tenant_id": cust["tenant_id"], "customer_id": cust["id"]}


# ────────────────────────── Loved Ones CRUD ─────────────────────────
@router.get("/me/loved-ones")
async def list_loved_ones(cust: dict = Depends(get_current_customer)):
    rows = await db.customer_loved_ones.find(
        _scope(cust), {"_id": 0}
    ).sort("created_at", 1).to_list(length=None)
    return {"loved_ones": rows}


@router.post("/me/loved-ones")
async def create_loved_one(payload: LovedOneIn,
                             cust: dict = Depends(get_current_customer)):
    rel = payload.relation.lower().strip()
    if rel not in VALID_RELATIONS:
        raise HTTPException(400, f"relation must be one of {sorted(VALID_RELATIONS)}")
    doc = {
        "id": new_id(),
        **_scope(cust),
        "name": payload.name.strip(),
        "age": payload.age,
        "relation": rel,
        "kind": (payload.kind or "self").lower() if (payload.kind or "self").lower() in VALID_KINDS else "self",
        "diseases": [d.strip() for d in payload.diseases if d.strip()],
        "notes": (payload.notes or "").strip() or None,
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    await db.customer_loved_ones.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.put("/me/loved-ones/{lid}")
async def update_loved_one(lid: str, payload: LovedOneIn,
                             cust: dict = Depends(get_current_customer)):
    rel = payload.relation.lower().strip()
    if rel not in VALID_RELATIONS:
        raise HTTPException(400, f"relation must be one of {sorted(VALID_RELATIONS)}")
    upd = {
        "name": payload.name.strip(),
        "age": payload.age,
        "relation": rel,
        "kind": (payload.kind or "self").lower() if (payload.kind or "self").lower() in VALID_KINDS else "self",
        "diseases": [d.strip() for d in payload.diseases if d.strip()],
        "notes": (payload.notes or "").strip() or None,
        "updated_at": now_iso(),
    }
    r = await db.customer_loved_ones.update_one(
        {"id": lid, **_scope(cust)}, {"$set": upd},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Loved one not found")
    doc = await db.customer_loved_ones.find_one(
        {"id": lid, **_scope(cust)}, {"_id": 0},
    )
    return doc


@router.delete("/me/loved-ones/{lid}")
async def delete_loved_one(lid: str,
                             cust: dict = Depends(get_current_customer)):
    r = await db.customer_loved_ones.delete_one({"id": lid, **_scope(cust)})
    if r.deleted_count == 0:
        raise HTTPException(404, "Loved one not found")
    # Cascade delete any reminders tied to this loved one.
    await db.customer_vaccine_reminders.delete_many(
        {"loved_one_id": lid, **_scope(cust)},
    )
    await db.customer_pill_reminders.delete_many(
        {"loved_one_id": lid, **_scope(cust)},
    )
    return {"ok": True}


# ──────────────────── Vaccine Reminders CRUD ────────────────────────
async def _ensure_owns_loved_one(cust: dict, lid: str) -> None:
    exists = await db.customer_loved_ones.find_one(
        {"id": lid, **_scope(cust)}, {"_id": 0, "id": 1},
    )
    if not exists:
        raise HTTPException(404, "Loved one not found")


@router.get("/me/vaccine-reminders")
async def list_vaccines(
    loved_one_id: Optional[str] = None,
    cust: dict = Depends(get_current_customer),
):
    q = _scope(cust)
    if loved_one_id:
        q["loved_one_id"] = loved_one_id
    rows = await db.customer_vaccine_reminders.find(q, {"_id": 0}) \
        .sort("due_date", 1).to_list(length=None)
    return {"reminders": rows}


@router.post("/me/vaccine-reminders")
async def create_vaccine(payload: VaccineReminderIn,
                          cust: dict = Depends(get_current_customer)):
    await _ensure_owns_loved_one(cust, payload.loved_one_id)
    doc = {
        "id": new_id(),
        **_scope(cust),
        "loved_one_id": payload.loved_one_id,
        "vaccine_name": payload.vaccine_name.strip(),
        "due_date": payload.due_date,
        "given": bool(payload.given),
        "notes": (payload.notes or "").strip() or None,
        "created_at": now_iso(),
    }
    await db.customer_vaccine_reminders.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.put("/me/vaccine-reminders/{rid}")
async def update_vaccine(rid: str, patch: VaccineReminderPatch,
                          cust: dict = Depends(get_current_customer)):
    upd = {k: v for k, v in patch.model_dump(exclude_none=True).items()}
    if not upd:
        raise HTTPException(400, "Nothing to update")
    upd["updated_at"] = now_iso()
    r = await db.customer_vaccine_reminders.update_one(
        {"id": rid, **_scope(cust)}, {"$set": upd},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Reminder not found")
    return await db.customer_vaccine_reminders.find_one(
        {"id": rid, **_scope(cust)}, {"_id": 0},
    )


@router.delete("/me/vaccine-reminders/{rid}")
async def delete_vaccine(rid: str,
                          cust: dict = Depends(get_current_customer)):
    r = await db.customer_vaccine_reminders.delete_one(
        {"id": rid, **_scope(cust)},
    )
    if r.deleted_count == 0:
        raise HTTPException(404, "Reminder not found")
    return {"ok": True}


# ────────────────────── Pill Reminders CRUD ─────────────────────────
@router.get("/me/pill-reminders")
async def list_pills(
    loved_one_id: Optional[str] = None,
    cust: dict = Depends(get_current_customer),
):
    q = _scope(cust)
    if loved_one_id:
        q["loved_one_id"] = loved_one_id
    rows = await db.customer_pill_reminders.find(q, {"_id": 0}) \
        .sort("created_at", -1).to_list(length=None)
    return {"reminders": rows}


@router.post("/me/pill-reminders")
async def create_pill(payload: PillReminderIn,
                       cust: dict = Depends(get_current_customer)):
    await _ensure_owns_loved_one(cust, payload.loved_one_id)
    doc = {
        "id": new_id(),
        **_scope(cust),
        "loved_one_id": payload.loved_one_id,
        "medicine_name": payload.medicine_name.strip(),
        "dosage": (payload.dosage or "").strip() or None,
        "times_of_day": [t.strip() for t in payload.times_of_day if t.strip()],
        "start_date": payload.start_date,
        "end_date": payload.end_date,
        "active": bool(payload.active),
        "notes": (payload.notes or "").strip() or None,
        "created_at": now_iso(),
    }
    await db.customer_pill_reminders.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.put("/me/pill-reminders/{rid}")
async def update_pill(rid: str, patch: PillReminderPatch,
                       cust: dict = Depends(get_current_customer)):
    upd = {k: v for k, v in patch.model_dump(exclude_none=True).items()}
    if not upd:
        raise HTTPException(400, "Nothing to update")
    upd["updated_at"] = now_iso()
    r = await db.customer_pill_reminders.update_one(
        {"id": rid, **_scope(cust)}, {"$set": upd},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Reminder not found")
    return await db.customer_pill_reminders.find_one(
        {"id": rid, **_scope(cust)}, {"_id": 0},
    )


@router.delete("/me/pill-reminders/{rid}")
async def delete_pill(rid: str,
                       cust: dict = Depends(get_current_customer)):
    r = await db.customer_pill_reminders.delete_one(
        {"id": rid, **_scope(cust)},
    )
    if r.deleted_count == 0:
        raise HTTPException(404, "Reminder not found")
    return {"ok": True}


# ═══════════════════════════════════════════════════════════════════
# Iter 155 Phase 1 — Vitals (elder / self)
# ═══════════════════════════════════════════════════════════════════
VALID_VITAL_KINDS = {"bp", "sugar", "oxygen", "weight", "temp", "water"}


class VitalIn(BaseModel):
    loved_one_id: str
    kind: str  # bp | sugar | oxygen | weight | temp | water
    value: Optional[float] = None
    value_systolic: Optional[float] = None
    value_diastolic: Optional[float] = None
    unit: Optional[str] = None
    ts: Optional[str] = None
    notes: Optional[str] = None


@router.get("/me/vitals")
async def list_vitals(
    loved_one_id: Optional[str] = None,
    kind: Optional[str] = None,
    limit: int = 90,
    cust: dict = Depends(get_current_customer),
):
    q = _scope(cust)
    if loved_one_id:
        q["loved_one_id"] = loved_one_id
    if kind:
        if kind not in VALID_VITAL_KINDS:
            raise HTTPException(400, f"kind must be one of {sorted(VALID_VITAL_KINDS)}")
        q["kind"] = kind
    rows = await db.customer_vitals.find(q, {"_id": 0}) \
        .sort("ts", -1).to_list(length=max(1, min(limit, 500)))
    return {"vitals": rows}


@router.post("/me/vitals")
async def add_vital(payload: VitalIn,
                     cust: dict = Depends(get_current_customer)):
    if payload.kind not in VALID_VITAL_KINDS:
        raise HTTPException(400, f"kind must be one of {sorted(VALID_VITAL_KINDS)}")
    await _ensure_owns_loved_one(cust, payload.loved_one_id)
    doc = {
        "id": new_id(),
        **_scope(cust),
        "loved_one_id": payload.loved_one_id,
        "kind": payload.kind,
        "value": payload.value,
        "value_systolic": payload.value_systolic,
        "value_diastolic": payload.value_diastolic,
        "unit": payload.unit,
        "ts": payload.ts or now_iso(),
        "notes": (payload.notes or "").strip() or None,
        "created_at": now_iso(),
    }
    await db.customer_vitals.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.delete("/me/vitals/{vid}")
async def delete_vital(vid: str,
                        cust: dict = Depends(get_current_customer)):
    r = await db.customer_vitals.delete_one({"id": vid, **_scope(cust)})
    if r.deleted_count == 0:
        raise HTTPException(404, "Vital not found")
    return {"ok": True}


# ═══════════════════════════════════════════════════════════════════
# Iter 155 Phase 1 — Baby daily events (feed / sleep / diaper)
# ═══════════════════════════════════════════════════════════════════
VALID_BABY_KINDS = {"feed", "sleep", "diaper"}


class BabyEventIn(BaseModel):
    loved_one_id: str
    kind: str  # feed | sleep | diaper
    ts: Optional[str] = None
    duration_min: Optional[int] = None
    amount_ml: Optional[int] = None
    diaper_type: Optional[str] = None  # wet | soiled | both
    notes: Optional[str] = None


@router.get("/me/baby-events")
async def list_baby_events(
    loved_one_id: Optional[str] = None,
    kind: Optional[str] = None,
    limit: int = 100,
    cust: dict = Depends(get_current_customer),
):
    q = _scope(cust)
    if loved_one_id:
        q["loved_one_id"] = loved_one_id
    if kind:
        if kind not in VALID_BABY_KINDS:
            raise HTTPException(400, f"kind must be one of {sorted(VALID_BABY_KINDS)}")
        q["kind"] = kind
    rows = await db.customer_baby_events.find(q, {"_id": 0}) \
        .sort("ts", -1).to_list(length=max(1, min(limit, 500)))
    return {"events": rows}


@router.post("/me/baby-events")
async def add_baby_event(payload: BabyEventIn,
                          cust: dict = Depends(get_current_customer)):
    if payload.kind not in VALID_BABY_KINDS:
        raise HTTPException(400, f"kind must be one of {sorted(VALID_BABY_KINDS)}")
    await _ensure_owns_loved_one(cust, payload.loved_one_id)
    doc = {
        "id": new_id(),
        **_scope(cust),
        "loved_one_id": payload.loved_one_id,
        "kind": payload.kind,
        "ts": payload.ts or now_iso(),
        "duration_min": payload.duration_min,
        "amount_ml": payload.amount_ml,
        "diaper_type": payload.diaper_type,
        "notes": (payload.notes or "").strip() or None,
        "created_at": now_iso(),
    }
    await db.customer_baby_events.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.delete("/me/baby-events/{eid}")
async def delete_baby_event(eid: str,
                              cust: dict = Depends(get_current_customer)):
    r = await db.customer_baby_events.delete_one({"id": eid, **_scope(cust)})
    if r.deleted_count == 0:
        raise HTTPException(404, "Event not found")
    return {"ok": True}


# ═══════════════════════════════════════════════════════════════════
# Iter 155 Phase 1 — Emergency contacts (one-touch call)
# ═══════════════════════════════════════════════════════════════════
VALID_EMERGENCY_LABELS = {
    "ambulance", "doctor", "hospital", "poison", "animal", "family", "other",
}


class EmergencyContactIn(BaseModel):
    label: str
    name: str = Field(min_length=1, max_length=80)
    phone: str = Field(min_length=3, max_length=20)
    notes: Optional[str] = None
    is_primary: bool = False
    order: int = 0


@router.get("/me/emergency-contacts")
async def list_emergency(cust: dict = Depends(get_current_customer)):
    rows = await db.customer_emergency_contacts.find(_scope(cust), {"_id": 0}) \
        .sort("order", 1).to_list(length=None)
    return {"contacts": rows}


@router.post("/me/emergency-contacts")
async def add_emergency(payload: EmergencyContactIn,
                          cust: dict = Depends(get_current_customer)):
    label = payload.label.lower().strip()
    if label not in VALID_EMERGENCY_LABELS:
        raise HTTPException(400, f"label must be one of {sorted(VALID_EMERGENCY_LABELS)}")
    doc = {
        "id": new_id(),
        **_scope(cust),
        "label": label,
        "name": payload.name.strip(),
        "phone": payload.phone.strip(),
        "notes": (payload.notes or "").strip() or None,
        "is_primary": bool(payload.is_primary),
        "order": int(payload.order),
        "created_at": now_iso(),
    }
    await db.customer_emergency_contacts.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.put("/me/emergency-contacts/{cid}")
async def update_emergency(cid: str, payload: EmergencyContactIn,
                             cust: dict = Depends(get_current_customer)):
    label = payload.label.lower().strip()
    if label not in VALID_EMERGENCY_LABELS:
        raise HTTPException(400, f"label must be one of {sorted(VALID_EMERGENCY_LABELS)}")
    upd = {
        "label": label,
        "name": payload.name.strip(),
        "phone": payload.phone.strip(),
        "notes": (payload.notes or "").strip() or None,
        "is_primary": bool(payload.is_primary),
        "order": int(payload.order),
        "updated_at": now_iso(),
    }
    r = await db.customer_emergency_contacts.update_one(
        {"id": cid, **_scope(cust)}, {"$set": upd},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Contact not found")
    return await db.customer_emergency_contacts.find_one(
        {"id": cid, **_scope(cust)}, {"_id": 0},
    )


@router.delete("/me/emergency-contacts/{cid}")
async def delete_emergency(cid: str,
                             cust: dict = Depends(get_current_customer)):
    r = await db.customer_emergency_contacts.delete_one(
        {"id": cid, **_scope(cust)},
    )
    if r.deleted_count == 0:
        raise HTTPException(404, "Contact not found")
    return {"ok": True}


# ═══════════════════════════════════════════════════════════════════
# Iter 155 Phase 1 — Home dashboard aggregator
# One endpoint returns everything the daily home screen needs.
# ═══════════════════════════════════════════════════════════════════


@router.get("/me/home-dashboard")
async def home_dashboard(cust: dict = Depends(get_current_customer)):
    scope = _scope(cust)
    now = datetime.now(timezone.utc)
    today = now.date().isoformat()
    in_30_iso = (now + timedelta(days=30)).date().isoformat()
    start_of_today = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()

    loved_ones = await db.customer_loved_ones.find(scope, {"_id": 0}) \
        .sort("created_at", 1).to_list(length=None)

    # Upcoming vaccines within 30 days (not given), oldest first
    upcoming_vaccines = await db.customer_vaccine_reminders.find(
        {**scope, "given": False,
         "due_date": {"$gte": today, "$lte": in_30_iso}},
        {"_id": 0},
    ).sort("due_date", 1).to_list(length=30)

    # Active pill reminders
    active_pills = await db.customer_pill_reminders.find(
        {**scope, "active": True}, {"_id": 0},
    ).sort("created_at", -1).to_list(length=100)

    # Latest vital per (loved_one_id, kind)
    latest_vitals: dict = {}
    async for v in db.customer_vitals.find(scope, {"_id": 0}).sort("ts", -1):
        key = (v.get("loved_one_id"), v.get("kind"))
        if key not in latest_vitals:
            latest_vitals[key] = v

    # Baby events today (grouped per loved_one_id)
    baby_today = await db.customer_baby_events.find(
        {**scope, "ts": {"$gte": start_of_today}}, {"_id": 0},
    ).sort("ts", -1).to_list(length=200)
    baby_stats: dict = {}
    for e in baby_today:
        lid = e.get("loved_one_id")
        s = baby_stats.setdefault(lid, {"feed": 0, "sleep": 0, "diaper": 0,
                                        "last_feed_ts": None, "last_diaper_ts": None})
        k = e.get("kind")
        if k in s:
            s[k] += 1
        if k == "feed" and (s["last_feed_ts"] is None or e["ts"] > s["last_feed_ts"]):
            s["last_feed_ts"] = e["ts"]
        if k == "diaper" and (s["last_diaper_ts"] is None or e["ts"] > s["last_diaper_ts"]):
            s["last_diaper_ts"] = e["ts"]

    # Emergency contacts (primary first)
    emergency = await db.customer_emergency_contacts.find(scope, {"_id": 0}) \
        .sort([("is_primary", -1), ("order", 1)]).to_list(length=20)

    # Build per-loved-one summary
    family = []
    for lo in loved_ones:
        lid = lo["id"]
        vitals_summary = {
            k: latest_vitals.get((lid, k))
            for k in ["bp", "sugar", "oxygen", "weight", "temp"]
            if (lid, k) in latest_vitals
        }
        family.append({
            **lo,
            "next_vaccine": next((v for v in upcoming_vaccines if v.get("loved_one_id") == lid), None),
            "active_pill_count": sum(1 for p in active_pills if p.get("loved_one_id") == lid),
            "vitals_latest": vitals_summary,
            "baby_today": baby_stats.get(lid),
        })

    return {
        "today": today,
        "family": family,
        "upcoming_vaccines": upcoming_vaccines[:5],
        "active_pill_count": len(active_pills),
        "emergency_contacts": emergency,
    }
