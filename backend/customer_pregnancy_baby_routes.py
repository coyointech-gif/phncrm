"""Phase 3 — Pregnancy · Kick Counter · Baby Growth · India IAP vaccine seeder.

Endpoints:
  • GET  /me/pregnancy/summary?loved_one_id=...
  • POST /me/kicks/log            (log a kick session summary)
  • GET  /me/kicks?loved_one_id=...
  • DEL  /me/kicks/{id}
  • POST /me/growth-logs          (height / weight / head_circ)
  • GET  /me/growth-logs?loved_one_id=...
  • DEL  /me/growth-logs/{id}
  • POST /me/vaccine-reminders/seed-india-baby  (bulk-create IAP schedule
                                                  from baby DOB, idempotent)
"""
from datetime import datetime, timezone, timedelta, date as _date
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, get_current_customer

router = APIRouter(tags=["customer-pregnancy-baby"])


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
# Pregnancy summary — computed from LMP (last menstrual period)
# ═══════════════════════════════════════════════════════════════════

# Weeks 4-42 pregnancy data — baby size metaphor + fun-fact.
# Trimmed to what matters most on the hero card.
WEEKLY_DATA = {
    4:  ("Poppy seed",   "0.4mm",  "Your baby is a tiny cluster of cells."),
    5:  ("Sesame seed",  "2mm",    "The heart begins to form."),
    6:  ("Lentil",       "5mm",    "Tiny buds — future arms and legs."),
    7:  ("Blueberry",    "10mm",   "Facial features start taking shape."),
    8:  ("Kidney bean",  "16mm",   "Baby is moving, though you can't feel it yet."),
    9:  ("Grape",        "23mm",   "All essential organs are forming."),
    10: ("Kumquat",      "31mm",   "Baby's fingers and toes are separating."),
    11: ("Fig",          "41mm",   "Baby can hiccup now."),
    12: ("Lime",         "54mm",   "End of first trimester — reflexes developing."),
    13: ("Lemon",        "74mm",   "Vocal cords are forming."),
    14: ("Peach",        "87mm",   "Baby is making facial expressions."),
    15: ("Apple",        "10cm",   "Baby is sensing light through eyelids."),
    16: ("Avocado",      "12cm",   "Tiny bones are hardening."),
    17: ("Pear",         "13cm",   "Baby is starting to hear sounds."),
    18: ("Bell pepper",  "14cm",   "You may start feeling the first kicks!"),
    19: ("Mango",        "15cm",   "Vernix (protective coating) covers baby's skin."),
    20: ("Banana",       "16cm",   "Halfway there! Anatomy scan time."),
    21: ("Carrot",       "27cm",   "Baby's taste buds are developing."),
    22: ("Papaya",       "28cm",   "Baby can grip things now."),
    23: ("Grapefruit",   "29cm",   "Fingerprints and toe prints are set."),
    24: ("Corn cob",     "30cm",   "Lungs are developing rapidly."),
    25: ("Cauliflower",  "35cm",   "Baby's eyes are starting to open."),
    26: ("Lettuce",      "36cm",   "Baby responds to your voice."),
    27: ("Coconut",      "37cm",   "Start of third trimester!"),
    28: ("Eggplant",     "38cm",   "Baby is dreaming (REM sleep)."),
    29: ("Butternut sq.", "39cm",  "Muscles and lungs continue maturing."),
    30: ("Cabbage",      "40cm",   "Baby is practising breathing motions."),
    31: ("Pineapple",    "41cm",   "Baby's brain is growing fast."),
    32: ("Squash",       "42cm",   "Baby is likely head-down now."),
    33: ("Durian",       "43cm",   "Baby's bones are hardening (except skull)."),
    34: ("Melon",        "44cm",   "Baby is packing on fat."),
    35: ("Pineapple",    "45cm",   "Baby fills most of the uterus."),
    36: ("Honeydew",     "46cm",   "Baby is officially considered late-preterm."),
    37: ("Watermelon",   "47cm",   "Early full-term."),
    38: ("Winter melon", "48cm",   "Baby has firm grip."),
    39: ("Pumpkin",      "49cm",   "Full-term — any day now!"),
    40: ("Small pumpkin", "50cm",  "Due date! Baby could arrive any day."),
    41: ("Watermelon",   "51cm",   "Baby is overdue but usually fine."),
    42: ("Watermelon",   "52cm",   "Doctor may discuss induction."),
}
WEIGHT_G_BY_WEEK = {
    8: 1, 12: 14, 16: 100, 20: 300, 24: 600, 28: 1000, 32: 1700,
    36: 2600, 40: 3400,
}


def _weight_estimate(week: int) -> int:
    """Interpolate baby weight (g) between known milestones."""
    keys = sorted(WEIGHT_G_BY_WEEK.keys())
    if week <= keys[0]:
        return WEIGHT_G_BY_WEEK[keys[0]]
    if week >= keys[-1]:
        return WEIGHT_G_BY_WEEK[keys[-1]]
    for a, b in zip(keys, keys[1:]):
        if a <= week <= b:
            frac = (week - a) / (b - a)
            return round(WEIGHT_G_BY_WEEK[a] + frac * (WEIGHT_G_BY_WEEK[b] - WEIGHT_G_BY_WEEK[a]))
    return 0


@router.get("/me/pregnancy/summary")
async def pregnancy_summary(loved_one_id: str,
                             cust: dict = Depends(get_current_customer)):
    lo = await _get_lo(cust, loved_one_id)
    lmp_str = lo.get("lmp_date")
    due_str = lo.get("due_date")
    if not lmp_str and not due_str:
        return {"active": False,
                "message": "Add LMP (last menstrual period) date on profile to unlock."}

    if lmp_str:
        lmp = _date.fromisoformat(lmp_str)
        due = lmp + timedelta(days=280)
    else:
        due = _date.fromisoformat(due_str)
        lmp = due - timedelta(days=280)

    today = datetime.now(timezone.utc).date()
    days_pregnant = (today - lmp).days
    week = max(0, days_pregnant // 7)
    day_in_week = days_pregnant % 7
    days_to_go = (due - today).days
    progress_pct = round((days_pregnant / 280) * 100)

    trimester = 1 if week < 14 else (2 if week < 28 else 3)
    size, size_len, tip = WEEKLY_DATA.get(week, WEEKLY_DATA.get(min(42, max(4, week)), ("—", "—", "")))
    weight_g = _weight_estimate(week)

    return {
        "active": True,
        "week": week,
        "day_in_week": day_in_week,
        "days_pregnant": days_pregnant,
        "days_to_go": days_to_go,
        "trimester": trimester,
        "lmp_date": lmp.isoformat(),
        "due_date": due.isoformat(),
        "progress_pct": min(100, progress_pct),
        "baby_size": size,
        "baby_length": size_len,
        "baby_weight_g": weight_g,
        "weekly_tip": tip,
    }


# ═══════════════════════════════════════════════════════════════════
# Kick counter
# A "session" here = a summary log after the mother finishes counting;
# the app locally counts individual kicks and hits POST once per session.
# ═══════════════════════════════════════════════════════════════════
class KickLogIn(BaseModel):
    loved_one_id: str
    kicks: int = Field(ge=1, le=200)
    duration_min: int = Field(ge=1, le=1440)
    started_at: str          # ISO datetime
    notes: Optional[str] = None


@router.get("/me/kicks")
async def list_kicks(loved_one_id: str, days: int = 30,
                      cust: dict = Depends(get_current_customer)):
    await _get_lo(cust, loved_one_id)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows = await db.customer_kicks.find(
        {**_scope(cust), "loved_one_id": loved_one_id,
         "started_at": {"$gte": since}}, {"_id": 0},
    ).sort("started_at", -1).to_list(length=200)
    return {"sessions": rows}


@router.post("/me/kicks/log")
async def log_kicks(payload: KickLogIn,
                     cust: dict = Depends(get_current_customer)):
    await _get_lo(cust, payload.loved_one_id)
    doc = {
        "id": new_id(),
        **_scope(cust),
        "loved_one_id": payload.loved_one_id,
        "kicks": payload.kicks,
        "duration_min": payload.duration_min,
        "started_at": payload.started_at,
        "notes": (payload.notes or "").strip() or None,
        "created_at": now_iso(),
    }
    await db.customer_kicks.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.delete("/me/kicks/{kid}")
async def delete_kick(kid: str,
                       cust: dict = Depends(get_current_customer)):
    r = await db.customer_kicks.delete_one({"id": kid, **_scope(cust)})
    if r.deleted_count == 0:
        raise HTTPException(404, "Session not found")
    return {"ok": True}


# ═══════════════════════════════════════════════════════════════════
# Baby growth logs — height, weight, head circ + WHO percentile lookup
# ═══════════════════════════════════════════════════════════════════
class GrowthLogIn(BaseModel):
    loved_one_id: str
    date: str
    height_cm: Optional[float] = None
    weight_kg: Optional[float] = None
    head_circ_cm: Optional[float] = None
    notes: Optional[str] = None


@router.get("/me/growth-logs")
async def list_growth(loved_one_id: str,
                       cust: dict = Depends(get_current_customer)):
    await _get_lo(cust, loved_one_id)
    rows = await db.customer_growth_logs.find(
        {**_scope(cust), "loved_one_id": loved_one_id}, {"_id": 0},
    ).sort("date", 1).to_list(length=None)

    # Attach percentile estimates using the baby's DOB
    lo = await _get_lo(cust, loved_one_id)
    dob = lo.get("date_of_birth")
    if dob:
        for r in rows:
            age_m = _age_months(_date.fromisoformat(dob), _date.fromisoformat(r["date"]))
            r["age_months"] = age_m
            r["weight_pct"] = _pct_bucket_weight(age_m, r.get("weight_kg"), lo.get("gender"))
            r["height_pct"] = _pct_bucket_height(age_m, r.get("height_cm"), lo.get("gender"))
    return {"logs": rows}


@router.post("/me/growth-logs")
async def add_growth(payload: GrowthLogIn,
                      cust: dict = Depends(get_current_customer)):
    await _get_lo(cust, payload.loved_one_id)
    if not any([payload.height_cm, payload.weight_kg, payload.head_circ_cm]):
        raise HTTPException(400, "At least one of height / weight / head_circ required")
    doc = {
        "id": new_id(),
        **_scope(cust),
        "loved_one_id": payload.loved_one_id,
        "date": payload.date,
        "height_cm": payload.height_cm,
        "weight_kg": payload.weight_kg,
        "head_circ_cm": payload.head_circ_cm,
        "notes": (payload.notes or "").strip() or None,
        "created_at": now_iso(),
    }
    await db.customer_growth_logs.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.delete("/me/growth-logs/{gid}")
async def delete_growth(gid: str,
                         cust: dict = Depends(get_current_customer)):
    r = await db.customer_growth_logs.delete_one({"id": gid, **_scope(cust)})
    if r.deleted_count == 0:
        raise HTTPException(404, "Log not found")
    return {"ok": True}


# WHO growth standards — median (P50), P3 (underweight), P97 (overweight)
# for BOYS, 0-24 months. Values in kg / cm. Approximation, but good enough
# for a "you're on track" indicator. Source: WHO Child Growth Standards.
_WEIGHT_KG_BOYS = {  # (age_months, p3, p50, p97)
    0: (2.5, 3.3, 4.4), 1: (3.4, 4.5, 5.8), 2: (4.4, 5.6, 7.1),
    3: (5.1, 6.4, 8.0), 4: (5.6, 7.0, 8.7), 6: (6.4, 7.9, 9.8),
    9: (7.1, 8.9, 11.0), 12: (7.7, 9.6, 12.0), 18: (8.8, 10.9, 13.7),
    24: (9.7, 12.2, 15.3),
}
_WEIGHT_KG_GIRLS = {
    0: (2.4, 3.2, 4.2), 1: (3.2, 4.2, 5.4), 2: (4.0, 5.1, 6.5),
    3: (4.5, 5.8, 7.4), 4: (5.0, 6.4, 8.1), 6: (5.7, 7.3, 9.2),
    9: (6.5, 8.2, 10.5), 12: (7.0, 8.9, 11.5), 18: (8.1, 10.2, 13.2),
    24: (9.0, 11.5, 14.8),
}
_HEIGHT_CM_BOYS = {
    0: (46.1, 49.9, 53.7), 1: (50.8, 54.7, 58.6), 2: (54.4, 58.4, 62.4),
    3: (57.3, 61.4, 65.5), 6: (63.3, 67.6, 71.9), 12: (71.0, 75.7, 80.5),
    18: (76.9, 82.3, 87.7), 24: (81.7, 87.8, 93.9),
}
_HEIGHT_CM_GIRLS = {
    0: (45.4, 49.1, 52.9), 1: (49.8, 53.7, 57.6), 2: (53.0, 57.1, 61.1),
    3: (55.6, 59.8, 64.0), 6: (61.2, 65.7, 70.3), 12: (68.9, 74.0, 79.2),
    18: (74.9, 80.7, 86.5), 24: (79.6, 86.4, 93.1),
}


def _age_months(dob: _date, on: _date) -> int:
    return max(0, (on.year - dob.year) * 12 + (on.month - dob.month))


def _nearest_key(table: dict, age_m: int):
    keys = sorted(table.keys())
    if age_m <= keys[0]:
        return table[keys[0]]
    if age_m >= keys[-1]:
        return table[keys[-1]]
    for a, b in zip(keys, keys[1:]):
        if a <= age_m <= b:
            return table[a] if (age_m - a) <= (b - age_m) else table[b]
    return table[keys[0]]


def _bucket(val: Optional[float], p3: float, p50: float, p97: float) -> Optional[str]:
    if val is None:
        return None
    if val < p3:   return "low"
    if val > p97:  return "high"
    if val < p50 * 0.95: return "below-avg"
    if val > p50 * 1.05: return "above-avg"
    return "normal"


def _pct_bucket_weight(age_m: int, w: Optional[float], gender: Optional[str]):
    if w is None: return None
    table = _WEIGHT_KG_GIRLS if (gender or "").lower() == "female" else _WEIGHT_KG_BOYS
    p3, p50, p97 = _nearest_key(table, age_m)
    return {"bucket": _bucket(w, p3, p50, p97), "p3": p3, "p50": p50, "p97": p97}


def _pct_bucket_height(age_m: int, h: Optional[float], gender: Optional[str]):
    if h is None: return None
    table = _HEIGHT_CM_GIRLS if (gender or "").lower() == "female" else _HEIGHT_CM_BOYS
    p3, p50, p97 = _nearest_key(table, age_m)
    return {"bucket": _bucket(h, p3, p50, p97), "p3": p3, "p50": p50, "p97": p97}


# ═══════════════════════════════════════════════════════════════════
# India IAP baby vaccine schedule seeder
# Adds vaccine reminders based on baby DOB. Idempotent (skips existing).
# Follows IAP 2023 schedule.
# ═══════════════════════════════════════════════════════════════════
IAP_SCHEDULE = [
    (0,   "BCG"),
    (0,   "Hepatitis B (Dose 1)"),
    (0,   "OPV (Zero dose)"),
    (6,   "DTwP/DTaP (Dose 1)"),
    (6,   "IPV (Dose 1)"),
    (6,   "Hepatitis B (Dose 2)"),
    (6,   "Hib (Dose 1)"),
    (6,   "Rotavirus (Dose 1)"),
    (6,   "PCV (Dose 1)"),
    (10,  "DTwP/DTaP (Dose 2)"),
    (10,  "IPV (Dose 2)"),
    (10,  "Hib (Dose 2)"),
    (10,  "Rotavirus (Dose 2)"),
    (10,  "PCV (Dose 2)"),
    (14,  "DTwP/DTaP (Dose 3)"),
    (14,  "IPV (Dose 3)"),
    (14,  "Hib (Dose 3)"),
    (14,  "Rotavirus (Dose 3)"),
    (14,  "PCV (Dose 3)"),
    (26,  "Influenza (Dose 1)"),          # 6 months
    (26,  "Hepatitis B (Dose 3)"),
    (39,  "MMR (Dose 1)"),                # 9 months
    (52,  "Hepatitis A (Dose 1)"),        # 12 months
    (65,  "MMR (Dose 2)"),                # 15 months
    (65,  "Varicella"),
    (65,  "PCV Booster"),
    (78,  "DTwP/DTaP Booster 1"),         # ~18 months
    (78,  "IPV Booster 1"),
    (78,  "Hib Booster"),
    (78,  "Hepatitis A (Dose 2)"),
    (78,  "Varicella (Dose 2)"),
    (208, "DTwP/DTaP Booster 2"),         # ~4 years
    (208, "IPV Booster 2"),
    (208, "MMR (Dose 3)"),
]


class SeedIn(BaseModel):
    loved_one_id: str


@router.post("/me/vaccine-reminders/seed-india-baby")
async def seed_india_baby(payload: SeedIn,
                            cust: dict = Depends(get_current_customer)):
    lo = await _get_lo(cust, payload.loved_one_id)
    if not lo.get("date_of_birth"):
        raise HTTPException(400, "Baby's date_of_birth is required. Add it on profile.")
    dob = _date.fromisoformat(lo["date_of_birth"])

    # Pull existing so we skip duplicates by (name, due_date)
    existing = await db.customer_vaccine_reminders.find(
        {**_scope(cust), "loved_one_id": payload.loved_one_id},
        {"_id": 0, "vaccine_name": 1, "due_date": 1},
    ).to_list(length=None)
    seen = {(e.get("vaccine_name"), e.get("due_date")) for e in existing}

    added = []
    for weeks, name in IAP_SCHEDULE:
        due = dob + timedelta(weeks=weeks)
        key = (name, due.isoformat())
        if key in seen:
            continue
        doc = {
            "id": new_id(),
            **_scope(cust),
            "loved_one_id": payload.loved_one_id,
            "vaccine_name": name,
            "due_date": due.isoformat(),
            "given": False,
            "notes": "IAP schedule",
            "created_at": now_iso(),
        }
        await db.customer_vaccine_reminders.insert_one(doc)
        doc.pop("_id", None)
        added.append(doc)
    return {"added": len(added), "total_in_schedule": len(IAP_SCHEDULE)}
