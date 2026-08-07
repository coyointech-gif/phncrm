"""Customer health profile — loved ones, vaccine reminders, pill reminders.

All endpoints are customer-scoped (auth via get_current_customer).
Data lives in three MongoDB collections:
  • customer_loved_ones          — family members + conditions
  • customer_vaccine_reminders   — vaccination schedule per loved one
  • customer_pill_reminders      — daily medication schedule per loved one
"""
from datetime import datetime, timezone
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, get_current_customer

router = APIRouter(tags=["customer-health-profile"])

VALID_RELATIONS = {
    "son", "daughter", "wife", "husband", "mother", "father",
    "brother", "sister", "grandfather", "grandmother", "self", "other",
}


# ────────────────────────────── Models ──────────────────────────────
class LovedOneIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    age: Optional[int] = Field(default=None, ge=0, le=130)
    relation: str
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
