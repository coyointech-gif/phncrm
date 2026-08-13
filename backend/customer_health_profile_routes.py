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
# Iter 160 — added "kid" (5-18 yr) for the Kids Care hub.
VALID_KINDS = {"self", "woman", "pregnant", "baby", "kid", "elder", "pet"}


# ────────────────────────────── Models ──────────────────────────────
class LovedOneIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    age: Optional[int] = Field(default=None, ge=0, le=130)
    relation: str
    kind: Optional[str] = "self"
    diseases: List[str] = Field(default_factory=list)
    notes: Optional[str] = Field(default=None, max_length=500)
    date_of_birth: Optional[str] = None   # YYYY-MM-DD (used for babies + growth)
    lmp_date: Optional[str] = None        # last menstrual period (pregnant kind)
    due_date: Optional[str] = None        # optional explicit override
    blood_group: Optional[str] = None
    gender: Optional[str] = None          # 'male' | 'female' | 'other'
    # Pet-specific
    pet_species: Optional[str] = None     # 'dog' | 'cat' | 'other'
    breed: Optional[str] = None
    microchip: Optional[str] = None
    insurance_provider: Optional[str] = None
    insurance_policy: Optional[str] = None
    insurance_expiry: Optional[str] = None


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
    times_of_day: List[str] = Field(default_factory=list)   # ["morning","evening"] OR ["08:00","20:00"]
    interval_hours: Optional[int] = Field(default=None, ge=1, le=48)  # every N hours
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    active: bool = True
    notes: Optional[str] = Field(default=None, max_length=300)


class PillReminderPatch(BaseModel):
    medicine_name: Optional[str] = None
    dosage: Optional[str] = None
    times_of_day: Optional[List[str]] = None
    interval_hours: Optional[int] = None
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
        "date_of_birth": payload.date_of_birth,
        "lmp_date": payload.lmp_date,
        "due_date": payload.due_date,
        "blood_group": payload.blood_group,
        "gender": payload.gender,
        "pet_species": payload.pet_species,
        "breed": payload.breed,
        "microchip": payload.microchip,
        "insurance_provider": payload.insurance_provider,
        "insurance_policy": payload.insurance_policy,
        "insurance_expiry": payload.insurance_expiry,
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
        "date_of_birth": payload.date_of_birth,
        "lmp_date": payload.lmp_date,
        "due_date": payload.due_date,
        "blood_group": payload.blood_group,
        "gender": payload.gender,
        "pet_species": payload.pet_species,
        "breed": payload.breed,
        "microchip": payload.microchip,
        "insurance_provider": payload.insurance_provider,
        "insurance_policy": payload.insurance_policy,
        "insurance_expiry": payload.insurance_expiry,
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


class LovedOneCyclePrefsIn(BaseModel):
    cycle_length_days: Optional[int] = Field(default=None, ge=20, le=45)
    period_length_days: Optional[int] = Field(default=None, ge=2, le=10)


@router.patch("/me/loved-ones/{lid}")
async def patch_loved_one_cycle_prefs(
    lid: str, payload: LovedOneCyclePrefsIn,
    cust: dict = Depends(get_current_customer),
):
    """Store user-provided cycle & period lengths on the loved-one document.
    Used by the Cycle Tracker setup card so the summary respects user input
    even before enough cycles have been logged to auto-detect the pattern."""
    upd = {k: v for k, v in payload.model_dump(exclude_none=True).items()}
    if not upd:
        raise HTTPException(400, "No fields to update")
    upd["updated_at"] = now_iso()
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
        "interval_hours": payload.interval_hours,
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


class DoseLogIn(BaseModel):
    time_slot: str      # e.g. "08:00" — matches one of the reminder's times_of_day
    date: Optional[str] = None   # ISO date; defaults to today
    notes: Optional[str] = None


@router.post("/me/pill-reminders/{rid}/log")
async def log_pill_dose(rid: str, payload: DoseLogIn,
                          cust: dict = Depends(get_current_customer)):
    """Record that a dose was taken. Idempotent per (reminder, date, slot):
    a second call returns the existing log rather than duplicating."""
    rem = await db.customer_pill_reminders.find_one(
        {"id": rid, **_scope(cust)}, {"_id": 0},
    )
    if not rem:
        raise HTTPException(404, "Reminder not found")
    day = payload.date or datetime.now(timezone.utc).date().isoformat()
    key = {**_scope(cust), "reminder_id": rid,
            "date": day, "time_slot": payload.time_slot}
    existing = await db.customer_pill_dose_logs.find_one(key, {"_id": 0})
    if existing:
        return existing
    doc = {
        "id": new_id(),
        **key,
        "loved_one_id": rem.get("loved_one_id"),
        "medicine_name": rem.get("medicine_name"),
        "dosage": rem.get("dosage"),
        "taken_at": now_iso(),
        "logged_by": cust["id"],
        "notes": (payload.notes or "").strip() or None,
    }
    await db.customer_pill_dose_logs.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.delete("/me/pill-reminders/{rid}/log")
async def undo_pill_dose(rid: str, time_slot: str, date: Optional[str] = None,
                            cust: dict = Depends(get_current_customer)):
    """Undo a check-off (in case of tap-by-mistake)."""
    day = date or datetime.now(timezone.utc).date().isoformat()
    r = await db.customer_pill_dose_logs.delete_one({
        **_scope(cust), "reminder_id": rid, "date": day, "time_slot": time_slot,
    })
    if r.deleted_count == 0:
        raise HTTPException(404, "No dose log to undo")
    return {"ok": True}


@router.get("/me/pill-reminders/{rid}/logs")
async def list_pill_dose_logs(rid: str, days: int = 14,
                                 cust: dict = Depends(get_current_customer)):
    """Adherence history — used by family caregivers to see who's on-track."""
    since = (datetime.now(timezone.utc) - timedelta(days=max(1, min(days, 90)))
              ).date().isoformat()
    rows = await db.customer_pill_dose_logs.find(
        {**_scope(cust), "reminder_id": rid, "date": {"$gte": since}},
        {"_id": 0},
    ).sort("taken_at", -1).to_list(length=500)
    return {"logs": rows}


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
        "active_pills": await _pill_slots_today(cust, active_pills, loved_ones),
        "active_bookings": await _todays_bookings(cust, today),
        "emergency_contacts": emergency,
    }


async def _pill_slots_today(cust: dict, active_pills: list, loved_ones: list) -> list:
    """Flatten active pill reminders into today's dose slots so the home
    dashboard can render them chronologically. Enriches each slot with
    `taken` + `taken_at` by cross-referencing today's dose logs."""
    lo_map = {l["id"]: l for l in loved_ones}
    today = datetime.now(timezone.utc).date().isoformat()

    # Pull today's logs in one query, index by (reminder_id, slot).
    logs = await db.customer_pill_dose_logs.find(
        {**_scope(cust), "date": today}, {"_id": 0},
    ).to_list(length=200)
    log_map = {(l["reminder_id"], l["time_slot"]): l for l in logs}

    slots = []
    for p in active_pills:
        # Skip out-of-window reminders.
        if p.get("start_date") and str(p["start_date"]) > today:
            continue
        if p.get("end_date") and str(p["end_date"]) < today:
            continue
        lo = lo_map.get(p.get("loved_one_id")) or {}
        for t in (p.get("times_of_day") or []):
            log = log_map.get((p["id"], t))
            slots.append({
                "id": f"{p['id']}::{t}",
                "reminder_id": p["id"],
                "medicine_name": p.get("medicine_name"),
                "dosage": p.get("dosage"),
                "time": t,
                "loved_one_id": p.get("loved_one_id"),
                "loved_one_name": lo.get("name"),
                "relation": lo.get("relation"),
                "taken": bool(log),
                "taken_at": (log or {}).get("taken_at"),
                "logged_by": (log or {}).get("logged_by"),
            })
    slots.sort(key=lambda s: s["time"])
    return slots[:6]


async def _todays_bookings(cust: dict, today: str) -> list:
    """Doctor / lab / ambulance bookings for today (or currently active).
    Kept small: only the next 5 rows the customer should care about."""
    q = {
        "tenant_id": cust["tenant_id"],
        "customer_id": cust["id"],
        "status": {"$in": ["confirmed", "pending", "in_progress",
                            "dispatched", "arriving"]},
    }
    rows = await db.health_bookings.find(q, {"_id": 0}).sort(
        "scheduled_at", 1,
    ).to_list(length=20)
    out = []
    for r in rows:
        sched = r.get("scheduled_at") or r.get("created_at") or ""
        # Include if scheduled today or later, or if no schedule (emergency).
        if r.get("type") == "ambulance" or not sched or str(sched)[:10] >= today:
            out.append({
                "id": r["id"],
                "no": r.get("no") or r.get("booking_no"),
                "type": r.get("type"),
                "scheduled_at": sched or None,
                "partner_name": r.get("partner_name"),
                "provider_name": (r.get("details") or {}).get("doctor_name")
                                    or (r.get("details") or {}).get("test_name")
                                    or r.get("partner_name"),
                "status": r.get("status"),
            })
        if len(out) >= 5:
            break
    return out


# ═══════════════════════════════════════════════════════════════════
# Iter 156 Phase 2 — Women's Health: cycle tracker
# One collection `customer_cycle_logs` holds day-level entries;
# cycle boundaries + predictions are computed on-the-fly.
# ═══════════════════════════════════════════════════════════════════
VALID_FLOWS = {"none", "spotting", "light", "medium", "heavy"}
VALID_MOODS = {"happy", "sad", "anxious", "irritable", "calm",
                "energetic", "tired", "sensitive"}
VALID_SYMPTOMS = {
    "cramps", "headache", "bloating", "breast_tender", "back_pain",
    "nausea", "fatigue", "insomnia", "acne", "cravings", "dizziness",
    "hot_flash",
}


class CycleLogIn(BaseModel):
    loved_one_id: str
    date: str  # YYYY-MM-DD
    flow: Optional[str] = "none"
    mood: Optional[str] = None
    pain_level: Optional[int] = Field(default=None, ge=0, le=10)
    symptoms: List[str] = Field(default_factory=list)
    pads_used: Optional[int] = Field(default=None, ge=0, le=30)
    notes: Optional[str] = None
    is_menopause: Optional[bool] = False


@router.get("/me/cycle/logs")
async def list_cycle_logs(
    loved_one_id: str,
    days: int = 180,
    cust: dict = Depends(get_current_customer),
):
    await _ensure_owns_loved_one(cust, loved_one_id)
    since = (datetime.now(timezone.utc) - timedelta(days=max(1, min(days, 365)))).date().isoformat()
    rows = await db.customer_cycle_logs.find(
        {**_scope(cust), "loved_one_id": loved_one_id,
         "date": {"$gte": since}}, {"_id": 0},
    ).sort("date", -1).to_list(length=None)
    return {"logs": rows}


@router.post("/me/cycle/log")
async def upsert_cycle_log(payload: CycleLogIn,
                             cust: dict = Depends(get_current_customer)):
    await _ensure_owns_loved_one(cust, payload.loved_one_id)
    flow = (payload.flow or "none").lower()
    if flow not in VALID_FLOWS:
        raise HTTPException(400, f"flow must be one of {sorted(VALID_FLOWS)}")
    mood = (payload.mood or "").lower() or None
    if mood and mood not in VALID_MOODS:
        raise HTTPException(400, f"mood must be one of {sorted(VALID_MOODS)}")
    sym = [s.lower() for s in payload.symptoms if s.lower() in VALID_SYMPTOMS]
    q = {**_scope(cust), "loved_one_id": payload.loved_one_id, "date": payload.date}
    upd = {
        "flow": flow, "mood": mood, "pain_level": payload.pain_level,
        "symptoms": sym, "pads_used": payload.pads_used,
        "notes": (payload.notes or "").strip() or None,
        "is_menopause": bool(payload.is_menopause),
        "updated_at": now_iso(),
    }
    await db.customer_cycle_logs.update_one(
        q, {"$set": upd, "$setOnInsert": {"id": new_id(), "created_at": now_iso(), **q}},
        upsert=True,
    )
    return await db.customer_cycle_logs.find_one(q, {"_id": 0})


@router.delete("/me/cycle/log")
async def delete_cycle_log(
    loved_one_id: str, date: str,
    cust: dict = Depends(get_current_customer),
):
    await _ensure_owns_loved_one(cust, loved_one_id)
    r = await db.customer_cycle_logs.delete_one(
        {**_scope(cust), "loved_one_id": loved_one_id, "date": date},
    )
    if r.deleted_count == 0:
        raise HTTPException(404, "No log for that date")
    return {"ok": True}


class CyclePeriodIn(BaseModel):
    loved_one_id: str
    start_date: str  # YYYY-MM-DD (inclusive)
    end_date: str    # YYYY-MM-DD (inclusive)


@router.post("/me/cycle/period")
async def add_cycle_period(payload: CyclePeriodIn,
                             cust: dict = Depends(get_current_customer)):
    """Log a full period range at once. Every day in [start_date, end_date]
    is written as a bleeding day (`flow=medium`, last day = `light`) so the
    cycle grouper recognises it as ONE contiguous cycle."""
    await _ensure_owns_loved_one(cust, payload.loved_one_id)
    try:
        start = datetime.fromisoformat(payload.start_date).date()
        end = datetime.fromisoformat(payload.end_date).date()
    except ValueError:
        raise HTTPException(400, "Dates must be YYYY-MM-DD")
    if end < start:
        raise HTTPException(400, "end_date must be on/after start_date")
    if (end - start).days > 15:
        raise HTTPException(400, "A single period cannot exceed 15 days")

    days = (end - start).days + 1
    written = 0
    cur = start
    for i in range(days):
        flow = "light" if (days > 1 and cur == end) else "medium"
        q = {**_scope(cust), "loved_one_id": payload.loved_one_id, "date": cur.isoformat()}
        await db.customer_cycle_logs.update_one(
            q,
            {"$set": {"flow": flow, "updated_at": now_iso()},
             "$setOnInsert": {"id": new_id(), "created_at": now_iso(), **q,
                               "symptoms": [], "pads_used": None,
                               "mood": None, "pain_level": None,
                               "notes": None, "is_menopause": False}},
            upsert=True,
        )
        written += 1
        cur = cur + timedelta(days=1)
    return {"ok": True, "days_written": written,
            "start_date": payload.start_date, "end_date": payload.end_date}


@router.delete("/me/cycle/period")
async def delete_cycle_period(
    loved_one_id: str, start_date: str, end_date: str,
    cust: dict = Depends(get_current_customer),
):
    """Remove all bleeding-day logs inside [start_date, end_date]."""
    await _ensure_owns_loved_one(cust, loved_one_id)
    r = await db.customer_cycle_logs.delete_many(
        {**_scope(cust), "loved_one_id": loved_one_id,
         "date": {"$gte": start_date, "$lte": end_date}},
    )
    return {"ok": True, "deleted": r.deleted_count}


@router.get("/me/cycle/analysis")
async def cycle_analysis(
    loved_one_id: str,
    cust: dict = Depends(get_current_customer),
):
    """Full cycle history + averages for the Cycle Analyzer page.

    Returns each recorded cycle with its length (period days), the gap to the
    NEXT cycle start (cycle length), ovulation day, and fertile window."""
    await _ensure_owns_loved_one(cust, loved_one_id)
    lo_doc = await db.customer_loved_ones.find_one(
        {"id": loved_one_id, **_scope(cust)}, {"_id": 0},
    ) or {}
    pref_cycle_len = lo_doc.get("cycle_length_days")
    pref_period_len = lo_doc.get("period_length_days")

    logs = await db.customer_cycle_logs.find(
        {**_scope(cust), "loved_one_id": loved_one_id}, {"_id": 0},
    ).sort("date", 1).to_list(length=None)
    cycles = _extract_cycles_from_logs(logs)

    # Compute averages (user prefs win, else auto)
    if pref_cycle_len:
        avg_cycle_len = int(pref_cycle_len)
    elif len(cycles) >= 2:
        gaps = []
        for a, b in zip(cycles, cycles[1:]):
            da = datetime.fromisoformat(a["start"]).date()
            db_ = datetime.fromisoformat(b["start"]).date()
            gaps.append((db_ - da).days)
        avg_cycle_len = round(sum(gaps) / len(gaps)) if gaps else 28
    else:
        avg_cycle_len = 28

    if pref_period_len:
        avg_period_len = int(pref_period_len)
    elif cycles:
        avg_period_len = round(sum(c["length_days"] for c in cycles) / len(cycles))
    else:
        avg_period_len = 5

    # Enrich each cycle with derived predictions
    enriched = []
    for i, c in enumerate(cycles):
        start_d = datetime.fromisoformat(c["start"]).date()
        # cycle length = days between this start and next start (or avg if last)
        if i + 1 < len(cycles):
            nxt = datetime.fromisoformat(cycles[i + 1]["start"]).date()
            cyc_len = (nxt - start_d).days
        else:
            cyc_len = avg_cycle_len
        ov = start_d + timedelta(days=max(1, cyc_len - 14))
        enriched.append({
            "start": c["start"],
            "end": c["end"],
            "length_days": c["length_days"],
            "cycle_length": cyc_len,
            "ovulation_day": ov.isoformat(),
            "fertility_start": (ov - timedelta(days=2)).isoformat(),
            "fertility_end": (ov + timedelta(days=1)).isoformat(),
        })

    return {
        "avg_cycle_length": avg_cycle_len,
        "avg_period_length": avg_period_len,
        "cycles_recorded": len(cycles),
        "pref_cycle_length": pref_cycle_len,
        "pref_period_length": pref_period_len,
        "cycles": list(reversed(enriched)),  # newest first
    }


def _extract_cycles_from_logs(logs: List[dict]) -> List[dict]:
    """Group consecutive flow-days (any non-'none' flow) into cycles.
    Returns [{start: 'YYYY-MM-DD', end: 'YYYY-MM-DD', length_days: int}]
    (start = first bleeding day of that cycle, length is # of period days)."""
    logs = sorted(logs, key=lambda x: x.get("date", ""))
    cycles: List[dict] = []
    current: Optional[dict] = None
    prev_date: Optional[datetime] = None
    for row in logs:
        if (row.get("flow") or "none") == "none":
            if current:
                cycles.append(current)
                current = None
            prev_date = None
            continue
        d = datetime.fromisoformat(row["date"]).date()
        if current is None or (prev_date is not None and (d - prev_date).days > 1):
            if current:
                cycles.append(current)
            current = {"start": row["date"], "end": row["date"], "length_days": 1}
        else:
            current["end"] = row["date"]
            current["length_days"] += 1
        prev_date = d
    if current:
        cycles.append(current)
    return cycles


@router.get("/me/cycle/summary")
async def cycle_summary(
    loved_one_id: str,
    cust: dict = Depends(get_current_customer),
):
    """Compute predictions from log history. Falls back to sensible defaults."""
    await _ensure_owns_loved_one(cust, loved_one_id)
    lo_doc = await db.customer_loved_ones.find_one(
        {"id": loved_one_id, **_scope(cust)}, {"_id": 0},
    ) or {}
    pref_cycle_len = lo_doc.get("cycle_length_days")
    pref_period_len = lo_doc.get("period_length_days")
    logs = await db.customer_cycle_logs.find(
        {**_scope(cust), "loved_one_id": loved_one_id}, {"_id": 0},
    ).sort("date", 1).to_list(length=None)
    cycles = _extract_cycles_from_logs(logs)
    # Derive averages — user-provided prefs ALWAYS win when set, otherwise
    # auto-compute from cycle history, otherwise fall back to sensible defaults.
    if pref_cycle_len:
        avg_cycle_len = int(pref_cycle_len)
    elif len(cycles) >= 2:
        gaps = []
        for a, b in zip(cycles, cycles[1:]):
            da = datetime.fromisoformat(a["start"]).date()
            db_ = datetime.fromisoformat(b["start"]).date()
            gaps.append((db_ - da).days)
        avg_cycle_len = round(sum(gaps) / len(gaps)) if gaps else 28
    else:
        avg_cycle_len = 28
    if pref_period_len:
        avg_period_len = int(pref_period_len)
    elif cycles:
        avg_period_len = round(sum(c["length_days"] for c in cycles) / len(cycles))
    else:
        avg_period_len = 5
    # Last period + predictions
    today = datetime.now(timezone.utc).date()
    last_start = cycles[-1]["start"] if cycles else None
    last_start_dt = datetime.fromisoformat(last_start).date() if last_start else None

    next_period_start = None
    cycle_day_today = None
    days_until_next = None
    fertility_start = None
    fertility_end = None
    ovulation_day = None
    pms_start = None
    pms_end = None
    upcoming_cycles = []
    if last_start_dt:
        cycle_day_today = (today - last_start_dt).days + 1
        next_period_start = last_start_dt + timedelta(days=avg_cycle_len)
        days_until_next = (next_period_start - today).days
        ovulation_day = next_period_start - timedelta(days=14)
        fertility_start = ovulation_day - timedelta(days=2)
        fertility_end = ovulation_day + timedelta(days=1)
        pms_start = next_period_start - timedelta(days=3)
        pms_end = next_period_start - timedelta(days=1)

        # Build 12 rolling upcoming cycle windows so the calendar can render
        # predictions across future months.
        cursor = last_start_dt
        for _ in range(12):
            nxt = cursor + timedelta(days=avg_cycle_len)
            ov = nxt - timedelta(days=14)
            upcoming_cycles.append({
                "period_start": nxt.isoformat(),
                "period_end": (nxt + timedelta(days=max(1, avg_period_len) - 1)).isoformat(),
                "ovulation_day": ov.isoformat(),
                "fertility_start": (ov - timedelta(days=2)).isoformat(),
                "fertility_end": (ov + timedelta(days=1)).isoformat(),
                "pms_start": (nxt - timedelta(days=3)).isoformat(),
                "pms_end": (nxt - timedelta(days=1)).isoformat(),
            })
            cursor = nxt

    # Today's log (if any)
    today_iso = today.isoformat()
    today_log = next((r for r in logs if r.get("date") == today_iso), None)

    # Pads-used sum for the current cycle window (start → today)
    pads_this_cycle = 0
    if last_start_dt:
        for r in logs:
            if r.get("date", "") >= last_start:
                pads_this_cycle += int(r.get("pads_used") or 0)

    def iso(d): return d.isoformat() if d else None
    return {
        "avg_cycle_length": avg_cycle_len,
        "avg_period_length": avg_period_len,
        "cycles_recorded": len(cycles),
        "last_period_start": last_start,
        "cycle_day_today": cycle_day_today,
        "next_period_start": iso(next_period_start),
        "days_until_next_period": days_until_next,
        "ovulation_day": iso(ovulation_day),
        "fertility_window": {"start": iso(fertility_start), "end": iso(fertility_end)},
        "pms_window": {"start": iso(pms_start), "end": iso(pms_end)},
        "today_log": today_log,
        "pads_used_this_cycle": pads_this_cycle,
        "recent_cycles": cycles[-6:],
        "upcoming_cycles": upcoming_cycles,
        "pref_cycle_length": pref_cycle_len,
        "pref_period_length": pref_period_len,
    }
