"""Daily Care Analytics — tracker usage matrix + conversion-signal panel.

Reads from the existing tracker collections:
  - `customer_pill_reminders` + `customer_pill_dose_logs`   (medications)
  - `customer_baby_events`   (pregnancy kicks, mother mood, baby feed/
                                vaccine/milestone)
  - `customer_pet_events`    (pet vaccine, weight, grooming)

Surfaces three views:
  1. **Feature-usage matrix** — per feature: unique users (D1/D7/D30/D90),
     total events, avg per user.
  2. **Time-of-day heatmap** — 24-hour buckets across last 30 days;
     drives push-notification timing.
  3. **Conversion-signal panel** — automatic tracker-to-paid-service
     leads: pregnancy kicks → antenatal package, elder 3+ meds → weekly
     nurse, overdue vaccines → home-vaccination visit, etc.
"""
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends

from core import db, require_roles

logger = logging.getLogger("daily_care_analytics")

router = APIRouter(prefix="/analytics/daily-care", tags=["daily-care-analytics"])
ADMIN_DEP = require_roles("superadmin", "admin", "manager")


FEATURES = [
    # (label, collection, kind-filter dict, ts_field, user_field)
    ("Pill reminders",   "customer_pill_dose_logs",  {},                                "taken_at", "customer_id"),
    ("Pregnancy kicks",  "customer_baby_events",     {"kind": "kick"},                    "at",       "customer_id"),
    ("Mother mood",      "customer_baby_events",     {"kind": "mother_mood"},             "at",       "customer_id"),
    ("Baby feed",        "customer_baby_events",     {"kind": "feed"},                    "at",       "customer_id"),
    ("Baby vaccine",     "customer_baby_events",     {"kind": {"$in": ["vaccine", "baby_vaccine"]}}, "at", "customer_id"),
    ("Baby milestone",   "customer_baby_events",     {"kind": "milestone"},               "at",       "customer_id"),
    ("Pet vaccine",      "customer_pet_events",      {"kind": {"$in": ["vaccine", "pet_vaccine"]}},  "at", "customer_id"),
    ("Pet weight",       "customer_pet_events",      {"kind": "weight"},                  "at",       "customer_id"),
    ("Pet grooming",     "customer_pet_events",      {"kind": "grooming"},                "at",       "customer_id"),
]


def _since(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


async def _feature_row(label: str, coll_name: str, extra_q: dict,
                          ts_field: str, user_field: str) -> dict:
    coll = db[coll_name]
    async def _count_uniq(days: int) -> int:
        pipeline = [
            {"$match": {**extra_q,
                          ts_field: {"$gte": _since(days)}}},
            {"$group": {"_id": f"${user_field}"}},
            {"$count": "n"},
        ]
        rows = [r async for r in coll.aggregate(pipeline)]
        return rows[0]["n"] if rows else 0
    async def _events(days: int) -> int:
        return await coll.count_documents({
            **extra_q, ts_field: {"$gte": _since(days)}})
    d1  = await _count_uniq(1)
    d7  = await _count_uniq(7)
    d30 = await _count_uniq(30)
    d90 = await _count_uniq(90)
    events_30 = await _events(30)
    avg_per_user = round(events_30 / d30, 1) if d30 else 0
    return {"feature": label, "collection": coll_name,
             "unique_1d": d1, "unique_7d": d7,
             "unique_30d": d30, "unique_90d": d90,
             "events_30d": events_30,
             "avg_events_per_user": avg_per_user}


@router.get("/matrix")
async def feature_matrix(user: dict = Depends(ADMIN_DEP)):
    """Per-feature usage matrix. One row per tracker."""
    rows = []
    for f in FEATURES:
        rows.append(await _feature_row(*f))
    # Sort by 30d unique users desc
    rows.sort(key=lambda x: x["unique_30d"], reverse=True)
    total_dau = sum(r["unique_1d"] for r in rows)
    total_mau = sum(r["unique_30d"] for r in rows)
    return {"features": rows,
             "totals": {"dau": total_dau, "mau": total_mau,
                         "features_tracked": len(rows)}}


@router.get("/time-heatmap")
async def time_of_day_heatmap(user: dict = Depends(ADMIN_DEP)):
    """24-hour bucket per weekday over the last 30 days."""
    buckets = [[0] * 24 for _ in range(7)]  # weekday x hour
    for label, coll, extra, ts_field, _ in FEATURES:
        pipeline = [
            {"$match": {**extra, ts_field: {"$gte": _since(30)}}},
            {"$project": {"ts": {"$dateFromString": {
                "dateString": f"${ts_field}", "onError": None}}}},
            {"$match": {"ts": {"$ne": None}}},
            {"$group": {
                "_id": {"dow": {"$dayOfWeek": "$ts"},
                          "hr":  {"$hour": "$ts"}},
                "n": {"$sum": 1}}},
        ]
        try:
            async for r in db[coll].aggregate(pipeline):
                dow = r["_id"]["dow"]   # 1..7 Sun..Sat
                hr  = r["_id"]["hr"]
                buckets[(dow - 1) % 7][hr] += r["n"]
        except Exception:
            continue
    return {"heatmap": buckets, "weekdays": ["Sun","Mon","Tue","Wed","Thu","Fri","Sat"]}


@router.get("/conversion-signals")
async def conversion_signals(user: dict = Depends(ADMIN_DEP)):
    """Signals that suggest a paid-service lead. Each signal returns
    up to 50 recent customers with a suggested next-step action."""
    signals = []

    # 1. Pregnancy kick-counter users → antenatal package
    pipeline = [
        {"$match": {"kind": "kick", "at": {"$gte": _since(14)}}},
        {"$group": {"_id": "$customer_id", "n": {"$sum": 1},
                      "last": {"$max": "$at"}}},
        {"$match": {"n": {"$gte": 3}}},
        {"$sort": {"last": -1}}, {"$limit": 50},
    ]
    pregnancy = [r async for r in db.customer_baby_events.aggregate(pipeline)]
    signals.append({
        "code": "pregnancy_antenatal",
        "title": "Pregnancy kick counter · Antenatal package lead",
        "action": "Antenatal home midwife package",
        "count": len(pregnancy),
        "customers": [{"id": r["_id"], "signal_strength": r["n"],
                          "last_event": r["last"]} for r in pregnancy],
    })

    # 2. Elder on 3+ meds → weekly home nurse
    pipeline = [
        {"$match": {"kind": "pill", "start_date": {"$exists": True}}},
        {"$group": {"_id": "$customer_id", "n": {"$sum": 1}}},
        {"$match": {"n": {"$gte": 3}}},
        {"$sort": {"n": -1}}, {"$limit": 50},
    ]
    try:
        elders = [r async for r in db.customer_pill_reminders.aggregate(pipeline)]
    except Exception: elders = []
    signals.append({
        "code": "elder_polypharmacy",
        "title": "Elder on 3+ meds · Weekly home nurse lead",
        "action": "Weekly home nurse visit",
        "count": len(elders),
        "customers": [{"id": r["_id"], "signal_strength": r["n"]} for r in elders],
    })

    # 3. Overdue baby vaccine (no vaccine log in 60d despite kid present)
    pipeline = [
        {"$match": {"kind": {"$in": ["vaccine", "baby_vaccine"]}}},
        {"$group": {"_id": "$customer_id", "last": {"$max": "$at"}}},
        {"$match": {"last": {"$lt": _since(60)}}},
        {"$sort": {"last": 1}}, {"$limit": 50},
    ]
    overdue_baby = [r async for r in db.customer_baby_events.aggregate(pipeline)]
    signals.append({
        "code": "baby_vaccine_overdue",
        "title": "Overdue baby vaccine · Home visit lead",
        "action": "Home vaccination visit",
        "count": len(overdue_baby),
        "customers": [{"id": r["_id"], "last_event": r["last"]} for r in overdue_baby],
    })

    # 4. Overdue pet vaccine
    pipeline = [
        {"$match": {"kind": {"$in": ["vaccine", "pet_vaccine"]}}},
        {"$group": {"_id": "$customer_id", "last": {"$max": "$at"}}},
        {"$match": {"last": {"$lt": _since(60)}}},
        {"$sort": {"last": 1}}, {"$limit": 50},
    ]
    overdue_pet = [r async for r in db.customer_pet_events.aggregate(pipeline)]
    signals.append({
        "code": "pet_vaccine_overdue",
        "title": "Overdue pet vaccine · Home vet lead",
        "action": "Home vet vaccine visit",
        "count": len(overdue_pet),
        "customers": [{"id": r["_id"], "last_event": r["last"]} for r in overdue_pet],
    })

    # 5. Red-mood streak (mother_mood entries with tag containing 'sad' /
    # 'anxious' in 7 of last 10 days) → mental-health counsel
    pipeline = [
        {"$match": {"kind": "mother_mood", "at": {"$gte": _since(10)}}},
        {"$group": {"_id": "$customer_id", "n": {"$sum": 1}}},
        {"$match": {"n": {"$gte": 7}}},
        {"$sort": {"n": -1}}, {"$limit": 50},
    ]
    mood = [r async for r in db.customer_baby_events.aggregate(pipeline)]
    signals.append({
        "code": "mother_mood_streak",
        "title": "Mother mood · Frequent log · Mental-health counsel",
        "action": "Mental-health counsellor consult",
        "count": len(mood),
        "customers": [{"id": r["_id"], "signal_strength": r["n"]} for r in mood],
    })

    total = sum(s["count"] for s in signals)
    return {"signals": signals, "total_leads": total}


@router.get("/cohort-explorer")
async def cohort_explorer(segment: Optional[str] = None,
                            user: dict = Depends(ADMIN_DEP)):
    """Slice-and-dice: unique tracker users by rough segment
    (woman / mother / senior / pet-parent). Segment inferred from the
    tracker collections they've used."""
    pipeline = [
        {"$match": {"at": {"$gte": _since(30)}}},
        {"$group": {"_id": "$customer_id", "kinds": {"$addToSet": "$kind"}}},
        {"$limit": 5000},
    ]
    baby_users = [r async for r in db.customer_baby_events.aggregate(pipeline)]
    pet_users  = [r async for r in db.customer_pet_events.aggregate(pipeline)]
    pill_users_pipeline = [
        {"$match": {"taken_at": {"$gte": _since(30)}}},
        {"$group": {"_id": "$customer_id"}}, {"$limit": 5000},
    ]
    pill_users = [r async for r in db.customer_pill_dose_logs.aggregate(pill_users_pipeline)]

    def _seg(row):
        kinds = set(row.get("kinds", []))
        if "kick" in kinds or "mother_mood" in kinds: return "mother"
        if kinds & {"feed", "milestone", "vaccine", "baby_vaccine"}: return "mother"
        return "woman"

    seg_counts = {"mother": 0, "pet-parent": 0, "senior": 0, "woman": 0}
    for r in baby_users: seg_counts[_seg(r)] = seg_counts.get(_seg(r), 0) + 1
    seg_counts["pet-parent"] = len(pet_users)
    seg_counts["senior"]     = len(pill_users)

    return {"segments": seg_counts,
             "notes": "Segment mapping is heuristic — baby-event kinds "
                       "map to Mother; pet events → Pet-parent; pill "
                       "reminders as a proxy for Senior."}
