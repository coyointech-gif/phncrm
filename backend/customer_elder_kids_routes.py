"""Phase 5 (Iter 160) — Elder + Kids Care aggregators, breed database,
kid daily habits gamification.

Endpoints:
  • GET  /me/breeds?species=dog|cat
  • GET  /me/elder/{lid}/summary
  • GET  /me/kid/{lid}/summary
  • GET  /me/kid-habits?loved_one_id=&days=7
  • POST /me/kid-habits/toggle          (tick a habit for a given date)
"""
from datetime import datetime, timezone, timedelta, date as _date
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from core import db, new_id, now_iso, get_current_customer

router = APIRouter(tags=["customer-elder-kids"])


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
# Breed database — trimmed but useful for a dropdown
# ═══════════════════════════════════════════════════════════════════
DOG_BREEDS = [
    "Labrador Retriever", "Golden Retriever", "German Shepherd",
    "Beagle", "Rottweiler", "Doberman", "Pug", "Boxer",
    "Dalmatian", "Cocker Spaniel", "Siberian Husky", "Great Dane",
    "Shih Tzu", "Pomeranian", "Chihuahua", "Yorkshire Terrier",
    "Dachshund", "Bulldog", "French Bulldog", "Border Collie",
    "Australian Shepherd", "Poodle (Standard)", "Poodle (Toy)",
    "Indian Pariah", "Rajapalayam", "Chippiparai", "Kombai",
    "Mudhol Hound", "Kanni", "Mixed breed",
]
CAT_BREEDS = [
    "Persian", "Siamese", "Maine Coon", "British Shorthair",
    "Ragdoll", "Bengal", "Sphynx", "Abyssinian", "Scottish Fold",
    "Russian Blue", "American Shorthair", "Himalayan",
    "Indian Bombay", "Indian Billi (mixed)", "Mixed breed",
]


@router.get("/me/breeds")
async def list_breeds(species: str = "dog",
                       cust: dict = Depends(get_current_customer)):
    _ = cust
    s = (species or "").lower()
    if s == "cat":
        return {"species": "cat", "breeds": CAT_BREEDS}
    return {"species": "dog", "breeds": DOG_BREEDS}


# ═══════════════════════════════════════════════════════════════════
# Elder summary
# ═══════════════════════════════════════════════════════════════════
@router.get("/me/elder/{lid}/summary")
async def elder_summary(lid: str,
                         cust: dict = Depends(get_current_customer)):
    lo = await _get_lo(cust, lid)
    today = datetime.now(timezone.utc).date().isoformat()

    # Latest vital per kind
    vitals: dict = {}
    async for v in db.customer_vitals.find(
        {**_scope(cust), "loved_one_id": lid}, {"_id": 0},
    ).sort("ts", -1):
        k = v.get("kind")
        if k and k not in vitals:
            vitals[k] = v

    # Active pill reminders
    pills = await db.customer_pill_reminders.find(
        {**_scope(cust), "loved_one_id": lid, "active": True}, {"_id": 0},
    ).to_list(length=None)

    # Next upcoming vaccine (30 days)
    next_vac = await db.customer_vaccine_reminders.find_one(
        {**_scope(cust), "loved_one_id": lid, "given": False,
         "due_date": {"$gte": today}}, {"_id": 0}, sort=[("due_date", 1)],
    )

    # Simple "wellness score" — heuristic combining vitals in range
    score = 100
    if "bp" in vitals:
        bp = vitals["bp"]
        sys = bp.get("value_systolic") or 0
        if sys >= 160: score -= 25
        elif sys >= 140: score -= 15
    if "sugar" in vitals:
        s = vitals["sugar"].get("value") or 0
        if s >= 200: score -= 20
        elif s >= 140: score -= 10
    if "oxygen" in vitals:
        o = vitals["oxygen"].get("value") or 100
        if o < 90: score -= 30
        elif o < 95: score -= 15
    score = max(0, min(100, score))

    return {
        "loved_one": lo,
        "wellness_score": score,
        "vitals_latest": vitals,
        "active_pills": pills,
        "active_pill_count": len(pills),
        "next_vaccine": next_vac,
    }


# ═══════════════════════════════════════════════════════════════════
# Kids Care summary — for age 5-18
# ═══════════════════════════════════════════════════════════════════
KID_HABITS = [
    ("water",       "Drink water",       "💧"),
    ("brush_am",    "Brush teeth (AM)",  "🪥"),
    ("brush_pm",    "Brush teeth (PM)",  "🪥"),
    ("bath",        "Bath",              "🚿"),
    ("homework",    "Homework",          "📚"),
    ("reading",     "Reading (15 min)",  "📖"),
    ("outdoor",     "Outdoor play",      "⚽"),
    ("veggie",      "Ate veggies",       "🥦"),
    ("sleep_early", "Slept on time",     "🛌"),
]


@router.get("/me/kid/{lid}/summary")
async def kid_summary(lid: str,
                       cust: dict = Depends(get_current_customer)):
    lo = await _get_lo(cust, lid)
    today = datetime.now(timezone.utc).date()
    today_iso = today.isoformat()

    # Age (from DOB)
    age_years = None
    dob = lo.get("date_of_birth")
    if dob:
        d0 = _date.fromisoformat(dob)
        age_years = today.year - d0.year - (1 if (today.month, today.day) < (d0.month, d0.day) else 0)

    # Latest growth log for BMI
    latest = await db.customer_growth_logs.find_one(
        {**_scope(cust), "loved_one_id": lid}, {"_id": 0}, sort=[("date", -1)],
    )
    bmi = None
    bmi_band = None
    if latest and latest.get("weight_kg") and latest.get("height_cm"):
        h_m = latest["height_cm"] / 100
        bmi = round(latest["weight_kg"] / (h_m * h_m), 1)
        if bmi < 14: bmi_band = "underweight"
        elif bmi < 18: bmi_band = "healthy"
        elif bmi < 22: bmi_band = "overweight"
        else: bmi_band = "obese"

    # Habits — today + last 7 days
    week_start = (today - timedelta(days=6)).isoformat()
    habits = await db.customer_kid_habits.find(
        {**_scope(cust), "loved_one_id": lid,
         "date": {"$gte": week_start}}, {"_id": 0},
    ).to_list(length=None)
    by_date: dict = {}
    for h in habits:
        by_date.setdefault(h["date"], set()).add(h["habit_key"])
    todays = by_date.get(today_iso, set())
    stars_today = len(todays)
    total_habits = len(KID_HABITS)

    # Streak (# of consecutive days with ≥ 5 habits ticked, backward from today)
    streak = 0
    for i in range(30):
        d = (today - timedelta(days=i)).isoformat()
        if len(by_date.get(d, set())) >= 5:
            streak += 1
        else:
            break

    # Active pill reminders + next vaccine
    pills = await db.customer_pill_reminders.count_documents(
        {**_scope(cust), "loved_one_id": lid, "active": True},
    )
    next_vac = await db.customer_vaccine_reminders.find_one(
        {**_scope(cust), "loved_one_id": lid, "given": False,
         "due_date": {"$gte": today_iso}}, {"_id": 0}, sort=[("due_date", 1)],
    )

    # Development score = simple weighted heuristic (habits + BMI in healthy)
    dev = min(100, stars_today * 8 + (30 if bmi_band == "healthy" else 15) + streak * 3)

    return {
        "loved_one": lo,
        "age_years": age_years,
        "bmi": bmi,
        "bmi_band": bmi_band,
        "latest_growth": latest,
        "habits_catalog": [
            {"key": k, "label": l, "emoji": e, "done_today": (k in todays)}
            for (k, l, e) in KID_HABITS
        ],
        "stars_today": stars_today,
        "total_habits": total_habits,
        "streak_days": streak,
        "development_score": dev,
        "active_pill_count": pills,
        "next_vaccine": next_vac,
    }


class KidHabitToggleIn(BaseModel):
    loved_one_id: str
    habit_key: str
    date: str  # YYYY-MM-DD


@router.post("/me/kid-habits/toggle")
async def toggle_habit(payload: KidHabitToggleIn,
                        cust: dict = Depends(get_current_customer)):
    await _get_lo(cust, payload.loved_one_id)
    valid_keys = {k for (k, _l, _e) in KID_HABITS}
    if payload.habit_key not in valid_keys:
        raise HTTPException(400, f"habit_key must be one of {sorted(valid_keys)}")
    q = {**_scope(cust), "loved_one_id": payload.loved_one_id,
         "habit_key": payload.habit_key, "date": payload.date}
    existing = await db.customer_kid_habits.find_one(q, {"_id": 0, "id": 1})
    if existing:
        await db.customer_kid_habits.delete_one(q)
        return {"done": False}
    await db.customer_kid_habits.insert_one({
        "id": new_id(), **q, "created_at": now_iso(),
    })
    return {"done": True}


@router.get("/me/kid-habits")
async def list_habits(loved_one_id: str, days: int = 7,
                       cust: dict = Depends(get_current_customer)):
    await _get_lo(cust, loved_one_id)
    since = (datetime.now(timezone.utc).date() - timedelta(days=max(1, min(days, 90)))).isoformat()
    rows = await db.customer_kid_habits.find(
        {**_scope(cust), "loved_one_id": loved_one_id,
         "date": {"$gte": since}}, {"_id": 0},
    ).sort("date", -1).to_list(length=None)
    return {"habits": rows}
