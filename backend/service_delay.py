import asyncio
import time
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional

from core import db

IST = timezone(timedelta(hours=5, minutes=30))
BANDS = ["0-7", "8-14", "15-24", "25-30", "over_30", "never"]
_DEAD_INVOICE = ["cancelled", "void", "voided", "draft", "deleted", "rejected"]
_DEAD_HEALTH = ["cancelled", "no_show", "rejected"]
_TTL = 120
_cache: dict = {}
_locks: dict = {}


def band_of(days: Optional[int]) -> str:
    if days is None:
        return "never"
    if days <= 7:
        return "0-7"
    if days <= 14:
        return "8-14"
    if days <= 24:
        return "15-24"
    if days <= 30:
        return "25-30"
    return "over_30"


def delay_info(last: Optional[str]) -> dict:
    if not last:
        return {"days": None, "last_date": None, "band": "never"}
    d = str(last)[:10]
    try:
        days = max((datetime.now(IST).date() - datetime.strptime(d, "%Y-%m-%d").date()).days, 0)
    except ValueError:
        return {"days": None, "last_date": None, "band": "never"}
    return {"days": days, "last_date": d, "band": band_of(days)}


def sort_value(info: Optional[dict]) -> int:
    days = (info or {}).get("days")
    return 10 ** 6 if days is None else days


async def _max_dates(coll, match: dict, date_expr) -> dict:
    out: dict = {}
    pipe = [{"$match": match},
            {"$group": {"_id": "$customer_id", "last": {"$max": {"$substrCP": [date_expr, 0, 10]}}}}]
    async for g in coll.aggregate(pipe):
        if g["_id"] and g.get("last"):
            out[g["_id"]] = g["last"]
    return out


async def _cached(key: tuple, build) -> dict:
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < _TTL:
        return hit[1]
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < _TTL:
            return hit[1]
        data = await build()
        _cache[key] = (time.monotonic(), data)
        return data


def invalidate(tid: str) -> None:
    _cache.pop(("waste", tid), None)
    _cache.pop(("health", tid), None)
    _cache.pop(("dues", tid), None)


async def _waste_map(tid: str) -> dict:
    match = {"tenant_id": tid, "customer_id": {"$nin": [None, ""]},
             "status": {"$nin": _DEAD_INVOICE},
             "payment_status": {"$nin": ["draft", "cancelled"]}}
    expr = {"$ifNull": [{"$cond": [{"$gt": ["$service_date", ""]}, "$service_date", None]}, "$date", ""]}
    return await _max_dates(db.invoices, match, expr)


def _ist_day(field: str) -> dict:
    v = {"$ifNull": [field, ""]}
    return {"$cond": [{"$gt": [{"$strLenCP": v}, 10]},
                      {"$dateToString": {"format": "%Y-%m-%d", "timezone": "Asia/Kolkata",
                                         "date": {"$dateFromString": {"dateString": v, "onError": None, "onNull": None}}}},
                      {"$cond": [{"$gt": [v, ""]}, v, None]}]}


def _first_ist(*fields: str) -> dict:
    return {"$ifNull": [*[_ist_day(f) for f in fields], ""]}


async def _health_map(tid: str) -> dict:
    base = {"tenant_id": tid, "customer_id": {"$nin": [None, ""]}, "status": {"$nin": _DEAD_HEALTH},
            "$or": [{"status": "completed"}, {"payment_status": {"$in": ["paid", "refunded"]}}]}
    hsr = await _max_dates(db.health_service_requests, base,
                           _first_ist("$scheduled_at", "$payment.paid_at", "$updated_at", "$created_at"))
    bk = await _max_dates(db.health_bookings, base,
                          _first_ist("$details.slot_date", "$payment.paid_at", "$updated_at", "$created_at"))
    for k, v in bk.items():
        if v > hsr.get(k, ""):
            hsr[k] = v
    return hsr


async def waste_last_dates(tid: str, cids: Iterable[str] = ()) -> dict:
    return await _cached(("waste", tid), lambda: _waste_map(tid))


async def health_last_dates(tid: str, cids: Iterable[str] = ()) -> dict:
    return await _cached(("health", tid), lambda: _health_map(tid))



async def _dues_map(tid: str) -> dict:
    pipe = [{"$match": {"tenant_id": tid, "customer_id": {"$nin": [None, ""]},
                        "payment_status": {"$in": ["unpaid", "partial", "overdue"]},
                        "status": {"$nin": _DEAD_INVOICE}}},
            {"$group": {"_id": "$customer_id",
                        "amount": {"$sum": {"$ifNull": ["$balance_due", "$total"]}},
                        "count": {"$sum": 1},
                        "oldest": {"$min": {"$substrCP": [{"$ifNull": ["$date", ""]}, 0, 10]}},
                        "latest": {"$max": {"$substrCP": [{"$ifNull": ["$date", ""]}, 0, 10]}}}}]
    out: dict = {}
    async for g in db.invoices.aggregate(pipe):
        if g["_id"] and round(g.get("amount") or 0, 2) > 0:
            out[g["_id"]] = {"amount": round(g["amount"], 2), "count": g["count"], "oldest": g.get("oldest") or None,
                             "latest": g.get("latest") or None}
    return out


async def dues_by_customer(tid: str) -> dict:
    return await _cached(("dues", tid), lambda: _dues_map(tid))


def due_info(entry: Optional[dict]) -> dict:
    if not entry:
        return {"amount": 0, "count": 0, "oldest_date": None, "days": None, "latest_date": None}
    d = delay_info(entry.get("oldest"))
    return {"amount": entry["amount"], "count": entry["count"], "oldest_date": d["last_date"], "days": d["days"],
            "latest_date": (entry.get("latest") or "")[:10] or None}


async def customer_due(tid: str, customer_id: str) -> dict:
    """Live (uncached) dues for one customer — used on request forms."""
    pipe_map = await _dues_map_for(tid, customer_id)
    return due_info(pipe_map)


async def _dues_map_for(tid: str, cid: str) -> Optional[dict]:
    amt, cnt, oldest = 0.0, 0, None
    async for i in db.invoices.find({"tenant_id": tid, "customer_id": cid,
                                     "payment_status": {"$in": ["unpaid", "partial", "overdue"]},
                                     "status": {"$nin": _DEAD_INVOICE}},
                                    {"_id": 0, "balance_due": 1, "total": 1, "date": 1}).limit(500):
        amt += float(i["balance_due"] if i.get("balance_due") is not None else (i.get("total") or 0))
        cnt += 1
        d = str(i.get("date") or "")[:10]
        if d and (oldest is None or d < oldest):
            oldest = d
    return {"amount": round(amt, 2), "count": cnt, "oldest": oldest} if round(amt, 2) > 0 else None
