"""Speed Monitor: browsers batch per-page API timings; superadmin sees daily slowest pages."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from core import db, get_current_user, require_roles

router = APIRouter(tags=["speed-monitor"])
SUPER = require_roles("superadmin")
IST = timezone(timedelta(hours=5, minutes=30))
SLOW_MS = 3000


class PerfStat(BaseModel):
    page: str = Field(max_length=160)
    endpoint: str = Field(max_length=200)
    count: int = Field(ge=1, le=10000)
    total_ms: float = Field(ge=0)
    max_ms: float = Field(ge=0, le=600000)
    slow: int = Field(ge=0, le=10000)
    timeouts: int = Field(ge=0, le=10000)
    errors: int = Field(ge=0, le=10000)


class PerfBatch(BaseModel):
    stats: List[PerfStat] = Field(max_length=60)


async def ensure_perf_indexes():
    await db.perf_stats.create_index("at", expireAfterSeconds=8 * 86400)
    await db.perf_stats.create_index([("tenant_id", 1), ("day", 1)])


@router.post("/perf/beacon")
async def perf_beacon(body: PerfBatch, user: dict = Depends(get_current_user)):
    now = datetime.now(timezone.utc)
    day = now.astimezone(IST).date().isoformat()
    docs = [{**s.model_dump(), "tenant_id": user["tenant_id"], "user_id": user["id"],
             "role": user.get("role"), "day": day, "at": now} for s in body.stats]
    if docs:
        await db.perf_stats.insert_many(docs)
    return {"ok": True, "saved": len(docs)}


def _rollup(key: str, limit: int) -> list:
    return [
        {"$group": {"_id": f"${key}", "count": {"$sum": "$count"}, "total_ms": {"$sum": "$total_ms"},
                    "max_ms": {"$max": "$max_ms"}, "slow": {"$sum": "$slow"},
                    "timeouts": {"$sum": "$timeouts"}, "errors": {"$sum": "$errors"}}},
        {"$addFields": {"avg_ms": {"$round": [{"$divide": ["$total_ms", "$count"]}, 0]}}},
        {"$sort": {"timeouts": -1, "avg_ms": -1}},
        {"$limit": limit},
        {"$project": {"_id": 0, "name": "$_id", "count": 1, "avg_ms": 1, "max_ms": {"$round": ["$max_ms", 0]},
                      "slow": 1, "timeouts": 1, "errors": 1}},
    ]


_KEYS = ("name", "count", "avg_ms", "max_ms", "slow", "timeouts", "errors")


def _clean(rows: list) -> list:
    return [{k: r.get(k) for k in _KEYS} for r in rows]


@router.get("/admin/speed-monitor")
async def speed_monitor(days: int = Query(7, ge=1, le=7), user: dict = Depends(SUPER)):
    today = datetime.now(IST).date()
    day_list = [(today - timedelta(days=i)).isoformat() for i in range(days)]
    match = {"$match": {"tenant_id": user["tenant_id"], "day": {"$in": day_list}}}
    daily = await db.perf_stats.aggregate([
        match,
        {"$group": {"_id": "$day", "count": {"$sum": "$count"}, "total_ms": {"$sum": "$total_ms"},
                    "max_ms": {"$max": "$max_ms"}, "slow": {"$sum": "$slow"},
                    "timeouts": {"$sum": "$timeouts"}, "errors": {"$sum": "$errors"}}},
    ]).to_list(10)
    by_day = {d["_id"]: d for d in daily}
    days_out = []
    for d in day_list:
        r = by_day.get(d) or {}
        cnt = r.get("count", 0)
        pages = _clean(await db.perf_stats.aggregate(
            [{"$match": {"tenant_id": user["tenant_id"], "day": d}}, *_rollup("page", 10)]).to_list(10)) if cnt else []
        days_out.append({"day": d, "requests": cnt, "avg_ms": round(r.get("total_ms", 0) / cnt) if cnt else 0,
                         "max_ms": round(r.get("max_ms", 0)), "slow": r.get("slow", 0),
                         "timeouts": r.get("timeouts", 0), "errors": r.get("errors", 0), "slowest_pages": pages})
    pages = _clean(await db.perf_stats.aggregate([match, *_rollup("page", 25)]).to_list(25))
    endpoints = _clean(await db.perf_stats.aggregate([match, *_rollup("endpoint", 25)]).to_list(25))
    return {"days": days_out, "pages": pages, "endpoints": endpoints, "slow_threshold_ms": SLOW_MS}
