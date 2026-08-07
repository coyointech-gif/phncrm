"""Phase 4 — Pet care · Home inventory · Care Circle (community tips).

Endpoints:
  Pet
    • GET  /me/pets/{pet_id}/summary           (dashboard: next vaccine, deworm, heat)
    • GET  /me/pet-events?loved_one_id=&kind=  (deworming | heat | grooming)
    • POST /me/pet-events
    • DEL  /me/pet-events/{id}
    • POST /me/vaccine-reminders/seed-pet      (annual rabies + core vaccines)

  Home inventory (predictive low-stock alerts)
    • GET  /me/inventory
    • POST /me/inventory                       (upsert by item_key)
    • DEL  /me/inventory/{iid}
    • GET  /me/inventory/summary               (days-left prediction + low alerts)

  Care Circle · lightweight tip feed (read-only for now)
    • GET  /me/care-circle/tips                (curated wellness tips by kind)
"""
from datetime import datetime, timezone, timedelta, date as _date
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, get_current_customer

router = APIRouter(tags=["customer-pet-inventory-community"])


def _scope(cust: dict) -> dict:
    return {"tenant_id": cust["tenant_id"], "customer_id": cust["id"]}


async def _get_lo(cust: dict, lid: str) -> dict:
    doc = await db.customer_loved_ones.find_one(
        {"id": lid, **_scope(cust)}, {"_id": 0},
    )
    if not doc:
        raise HTTPException(404, "Loved one not found")
    return doc


# ═══════════════════════════════════════════════════════════════════
# Pet events — deworming, heat cycle, grooming
# ═══════════════════════════════════════════════════════════════════
VALID_PET_EVENT_KINDS = {"deworming", "heat", "grooming", "flea_tick"}


class PetEventIn(BaseModel):
    loved_one_id: str
    kind: str
    date: str  # YYYY-MM-DD
    next_due_date: Optional[str] = None
    notes: Optional[str] = None


@router.get("/me/pet-events")
async def list_pet_events(
    loved_one_id: str, kind: Optional[str] = None,
    cust: dict = Depends(get_current_customer),
):
    await _get_lo(cust, loved_one_id)
    q = {**_scope(cust), "loved_one_id": loved_one_id}
    if kind:
        if kind not in VALID_PET_EVENT_KINDS:
            raise HTTPException(400, f"kind must be one of {sorted(VALID_PET_EVENT_KINDS)}")
        q["kind"] = kind
    rows = await db.customer_pet_events.find(q, {"_id": 0}) \
        .sort("date", -1).to_list(length=None)
    return {"events": rows}


@router.post("/me/pet-events")
async def add_pet_event(payload: PetEventIn,
                          cust: dict = Depends(get_current_customer)):
    if payload.kind not in VALID_PET_EVENT_KINDS:
        raise HTTPException(400, f"kind must be one of {sorted(VALID_PET_EVENT_KINDS)}")
    await _get_lo(cust, payload.loved_one_id)
    doc = {
        "id": new_id(),
        **_scope(cust),
        "loved_one_id": payload.loved_one_id,
        "kind": payload.kind,
        "date": payload.date,
        "next_due_date": payload.next_due_date,
        "notes": (payload.notes or "").strip() or None,
        "created_at": now_iso(),
    }
    await db.customer_pet_events.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.delete("/me/pet-events/{eid}")
async def delete_pet_event(eid: str,
                             cust: dict = Depends(get_current_customer)):
    r = await db.customer_pet_events.delete_one({"id": eid, **_scope(cust)})
    if r.deleted_count == 0:
        raise HTTPException(404, "Event not found")
    return {"ok": True}


@router.get("/me/pets/{pet_id}/summary")
async def pet_summary(pet_id: str,
                       cust: dict = Depends(get_current_customer)):
    pet = await _get_lo(cust, pet_id)
    today = datetime.now(timezone.utc).date().isoformat()

    # Latest deworming + next due
    latest_dw = await db.customer_pet_events.find_one(
        {**_scope(cust), "loved_one_id": pet_id, "kind": "deworming"},
        {"_id": 0}, sort=[("date", -1)],
    )
    # Latest heat cycle + next predicted (~6 months)
    latest_heat = await db.customer_pet_events.find_one(
        {**_scope(cust), "loved_one_id": pet_id, "kind": "heat"},
        {"_id": 0}, sort=[("date", -1)],
    )
    # Next vaccine
    next_vac = await db.customer_vaccine_reminders.find_one(
        {**_scope(cust), "loved_one_id": pet_id, "given": False,
         "due_date": {"$gte": today}},
        {"_id": 0}, sort=[("due_date", 1)],
    )
    # Vaccines total / given
    total_vac = await db.customer_vaccine_reminders.count_documents(
        {**_scope(cust), "loved_one_id": pet_id},
    )
    given_vac = await db.customer_vaccine_reminders.count_documents(
        {**_scope(cust), "loved_one_id": pet_id, "given": True},
    )

    def _days_out(d: Optional[str]) -> Optional[int]:
        if not d: return None
        return (_date.fromisoformat(d) - _date.fromisoformat(today)).days

    # Heat prediction: 180 days after last heat if none scheduled
    heat_next = latest_heat and (latest_heat.get("next_due_date") or (
        (_date.fromisoformat(latest_heat["date"]) + timedelta(days=180)).isoformat()
    ))

    return {
        "pet": pet,
        "vaccines": {
            "next": next_vac,
            "next_in_days": _days_out(next_vac["due_date"]) if next_vac else None,
            "total": total_vac, "given": given_vac,
            "status": "up-to-date" if next_vac and _days_out(next_vac["due_date"]) > 30
                       else ("due-soon" if next_vac else "not-scheduled"),
        },
        "deworming": {
            "last": latest_dw,
            "next_due": latest_dw.get("next_due_date") if latest_dw else None,
            "days_until_next": _days_out(latest_dw.get("next_due_date")) if latest_dw else None,
        },
        "heat": {
            "last": latest_heat,
            "next_predicted": heat_next,
            "days_until_next": _days_out(heat_next) if heat_next else None,
        },
        "insurance": {
            "active": bool(pet.get("insurance_expiry")
                            and pet["insurance_expiry"] >= today),
            "expiry": pet.get("insurance_expiry"),
        },
    }


# Standard pet vaccine schedule (India / adult dog) — kept simple and idempotent.
PET_VACCINE_SCHEDULE = [
    (0,   "Anti-rabies (annual)"),
    (28,  "DHPPi (Distemper + Hepatitis + Parvo + Parainfluenza)"),
    (60,  "Corona"),
    (180, "Deworming (6-monthly)"),
    (365, "Anti-rabies booster"),
    (365, "DHPPi booster"),
]


class SeedPetIn(BaseModel):
    loved_one_id: str
    start_date: Optional[str] = None  # default today


@router.post("/me/vaccine-reminders/seed-pet")
async def seed_pet_schedule(payload: SeedPetIn,
                              cust: dict = Depends(get_current_customer)):
    pet = await _get_lo(cust, payload.loved_one_id)
    start = _date.fromisoformat(payload.start_date) if payload.start_date \
              else datetime.now(timezone.utc).date()
    existing = await db.customer_vaccine_reminders.find(
        {**_scope(cust), "loved_one_id": payload.loved_one_id},
        {"_id": 0, "vaccine_name": 1, "due_date": 1},
    ).to_list(length=None)
    seen = {(e.get("vaccine_name"), e.get("due_date")) for e in existing}

    added = 0
    for days, name in PET_VACCINE_SCHEDULE:
        due = (start + timedelta(days=days)).isoformat()
        if (name, due) in seen:
            continue
        doc = {
            "id": new_id(),
            **_scope(cust),
            "loved_one_id": payload.loved_one_id,
            "vaccine_name": name,
            "due_date": due,
            "given": False,
            "notes": "Pet care schedule",
            "created_at": now_iso(),
        }
        await db.customer_vaccine_reminders.insert_one(doc)
        added += 1
    return {"added": added, "total_in_schedule": len(PET_VACCINE_SCHEDULE), "pet": pet["name"]}


# ═══════════════════════════════════════════════════════════════════
# Home inventory — predictive low-stock alerts
# ═══════════════════════════════════════════════════════════════════
INVENTORY_CATEGORIES = {
    "diapers_baby", "diapers_adult", "sanitary_pads", "gloves",
    "masks", "medicine", "pet_food", "milk", "wipes", "other",
}


class InventoryIn(BaseModel):
    item_key: str  # unique key like "diapers_baby_pampers"
    name: str
    category: str
    stock_count: int = Field(ge=0, le=100000)
    unit: Optional[str] = "pcs"
    daily_use: float = Field(ge=0, le=1000)  # units per day
    low_threshold_days: int = Field(default=3, ge=1, le=30)
    linked_loved_one_id: Optional[str] = None
    notes: Optional[str] = None


@router.get("/me/inventory")
async def list_inventory(cust: dict = Depends(get_current_customer)):
    rows = await db.customer_inventory.find(_scope(cust), {"_id": 0}) \
        .sort("updated_at", -1).to_list(length=None)
    return {"items": rows}


@router.post("/me/inventory")
async def upsert_inventory(payload: InventoryIn,
                             cust: dict = Depends(get_current_customer)):
    if payload.category not in INVENTORY_CATEGORIES:
        raise HTTPException(400, f"category must be one of {sorted(INVENTORY_CATEGORIES)}")
    q = {**_scope(cust), "item_key": payload.item_key}
    upd = {
        "name": payload.name.strip(),
        "category": payload.category,
        "stock_count": payload.stock_count,
        "unit": (payload.unit or "pcs").strip(),
        "daily_use": payload.daily_use,
        "low_threshold_days": payload.low_threshold_days,
        "linked_loved_one_id": payload.linked_loved_one_id,
        "notes": (payload.notes or "").strip() or None,
        "updated_at": now_iso(),
    }
    await db.customer_inventory.update_one(
        q, {"$set": upd, "$setOnInsert": {"id": new_id(), "created_at": now_iso(), **q}},
        upsert=True,
    )
    return await db.customer_inventory.find_one(q, {"_id": 0})


@router.delete("/me/inventory/{iid}")
async def delete_inventory(iid: str,
                             cust: dict = Depends(get_current_customer)):
    r = await db.customer_inventory.delete_one({"id": iid, **_scope(cust)})
    if r.deleted_count == 0:
        raise HTTPException(404, "Item not found")
    return {"ok": True}


@router.get("/me/inventory/summary")
async def inventory_summary(cust: dict = Depends(get_current_customer)):
    rows = await db.customer_inventory.find(_scope(cust), {"_id": 0}) \
        .sort("updated_at", -1).to_list(length=None)
    out = []
    low = []
    for r in rows:
        daily = float(r.get("daily_use") or 0)
        stock = int(r.get("stock_count") or 0)
        days_left = int(stock / daily) if daily > 0 else None
        threshold = int(r.get("low_threshold_days") or 3)
        is_low = days_left is not None and days_left <= threshold
        item = {**r, "days_left": days_left, "is_low": is_low}
        out.append(item)
        if is_low:
            low.append(item)
    return {"items": out, "low_items": low, "low_count": len(low)}


# ═══════════════════════════════════════════════════════════════════
# Care Circle — curated tip feed (read-only, embedded content)
# ═══════════════════════════════════════════════════════════════════
CARE_TIPS = [
    {"id": "t1", "kind": "pregnant", "title": "Iron-rich foods for the 2nd trimester",
     "body": "Spinach, dates, lentils, jaggery and lean red meat keep hemoglobin up. Pair with vitamin C (lemon/amla) for better absorption.",
     "category": "New mothers", "read_min": 2},
    {"id": "t2", "kind": "baby", "title": "Safe sleep for babies under 1",
     "body": "Back-to-sleep, firm flat mattress, no pillows or plush toys. Room-share (not bed-share) for the first 6 months.",
     "category": "New mothers", "read_min": 2},
    {"id": "t3", "kind": "woman", "title": "Track your cycle for better health",
     "body": "Consistent cycle tracking helps flag PCOS, thyroid issues and stress. Log 3 cycles to see your pattern.",
     "category": "Women", "read_min": 1},
    {"id": "t4", "kind": "elder", "title": "Daily BP monitoring — the sweet spot",
     "body": "Log BP twice: morning (before meds/coffee) and evening. Bring 2-week logs to your cardiologist appointment.",
     "category": "Senior care", "read_min": 2},
    {"id": "t5", "kind": "pet", "title": "Monsoon care for dogs in Kerala",
     "body": "Bathe less, dry paws thoroughly. Tick + leptospirosis risk peaks — talk to your vet about prevention.",
     "category": "Pet owners", "read_min": 2},
    {"id": "t6", "kind": "self", "title": "The 3-step morning water habit",
     "body": "500ml on waking, 500ml before breakfast, 500ml mid-morning. Prevents afternoon fatigue and constipation.",
     "category": "Tips", "read_min": 1},
    {"id": "t7", "kind": "baby", "title": "Rescigo tip — safe biohazard pickup",
     "body": "Bag used diapers separately in the yellow bag we send. Book a discreet pickup and we handle the rest.",
     "category": "Rescigo", "read_min": 1},
    {"id": "t8", "kind": "woman", "title": "Dispose sanitary waste responsibly",
     "body": "Wrap in the pink pouch we provide, drop in the sealed bin. Free monthly pickup available on our app.",
     "category": "Rescigo", "read_min": 1},
]


@router.get("/me/care-circle/tips")
async def care_circle_tips(
    kind: Optional[str] = None,
    cust: dict = Depends(get_current_customer),
):
    _ = cust  # ensure auth
    tips = CARE_TIPS if not kind else [t for t in CARE_TIPS if t["kind"] == kind]
    return {"tips": tips, "categories": sorted({t["category"] for t in CARE_TIPS})}
