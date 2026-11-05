"""Iter 276 · Service Due / Delayed — customers with no service for N days, delayed open SRs,
customer-requested SRs by priority, analysis, and bulk create + assign SRs."""
import asyncio
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import audit, db, require_roles

router = APIRouter(tags=["service-due"])
VIEW = require_roles("superadmin", "admin", "manager", "service_coordinator", "office", "office_staff")
OPEN = {"NEW", "APPROVED", "QUOTED", "SCHEDULED", "ASSIGNED", "IN_PROGRESS"}
PRIO = {"EMERGENCY": 0, "URGENT": 1, "HIGH": 2, "NORMAL": 3}
BUCKETS = [("0-30", 30), ("31-60", 60), ("61-90", 90), ("91-180", 180), ("180+", 10 ** 6)]
FREQ_DAYS = {"weekly": 7, "bi-weekly": 14, "monthly": 30, "on_demand": None}
_CACHE: dict = {}


def _day(v) -> Optional[str]:
    return str(v)[:10] if v else None


def _age(d: Optional[str], today: date) -> Optional[int]:
    if not d:
        return None
    try:
        return (today - date.fromisoformat(d[:10])).days
    except ValueError:
        return None


async def _base(tid: str, fresh: bool = False) -> List[dict]:
    hit = _CACHE.get(tid)
    if hit and not fresh and time.monotonic() - hit[0] < 60:
        return hit[1]
    custs, srs, invs = await asyncio.gather(
        db.customers.find({"tenant_id": tid, "deleted_at": None, "status": {"$in": ["active", "approved"]}},
                          {"_id": 0, "id": 1, "name": 1, "customer_code": 1, "phone": 1, "district_id": 1, "lsgd_id": 1,
                           "zone_id": 1, "package_id": 1, "package_name": 1, "responsible_field_staff_id": 1,
                           "responsible_field_staff_name": 1, "priority_tier": 1, "service_frequency": 1}).to_list(20000),
        db.service_requests.aggregate([
            {"$match": {"tenant_id": tid, "status": {"$ne": "DELETED"}}},
            {"$sort": {"created_at": -1}},
            {"$group": {"_id": "$customer_id", "last_created": {"$max": "$created_at"},
                        "last_completed": {"$max": {"$cond": [{"$eq": ["$status", "COMPLETED"]},
                                                              {"$ifNull": ["$completed_at", "$updated_at", "$scheduled_date", "$created_at"]}, None]}},
                        "open": {"$push": {"$cond": [{"$in": ["$status", list(OPEN)]},
                                                     {"id": "$id", "no": "$request_no", "at": "$created_at", "status": "$status",
                                                      "priority": "$priority", "source": "$source",
                                                      "staff": "$assigned_staff_name", "sched": "$scheduled_date"}, "$$REMOVE"]}},
                        "cat": {"$first": "$service_category"}, "wcat": {"$first": "$waste_category"}}}]).to_list(20000),
        db.invoices.aggregate([
            {"$match": {"tenant_id": tid, "status": {"$nin": ["cancelled", "void", "deleted", "draft"]}}},
            {"$group": {"_id": "$customer_id", "last": {"$max": {"$ifNull": ["$date", "$created_at"]}}}}]).to_list(20000))
    pk_names = {p["id"]: p.get("name") for p in await db.packages.find({"tenant_id": tid}, {"_id": 0, "id": 1, "name": 1}).to_list(2000)}
    z_names = {z["id"]: z.get("name") for z in await db.health_zones.find({"tenant_id": tid}, {"_id": 0, "id": 1, "name": 1}).to_list(5000)}
    sr_by = {s["_id"]: s for s in srs}
    inv_by = {i["_id"]: i["last"] for i in invs}
    rows = []
    for c in custs:
        s = sr_by.get(c["id"], {})
        done, inv = _day(s.get("last_completed")), _day(inv_by.get(c["id"]))
        opn = sorted(s.get("open") or [], key=lambda o: (PRIO.get(o.get("priority") or "NORMAL", 3), o.get("at") or ""))
        c["package_name"] = pk_names.get(c.get("package_id")) or c.get("package_name")
        c["zone_name"] = z_names.get(c.get("zone_id"))
        missed = [o for o in opn if o.get("sched")]
        last = max([d for d in (done, inv) if d], default=None)
        gap = FREQ_DAYS.get(c.get("service_frequency") or "weekly")
        try:
            due = (date.fromisoformat(last) + timedelta(days=gap)).isoformat() if last and gap else None
        except ValueError:
            due = None
        rows.append({**c, "last_sr_created": _day(s.get("last_created")), "last_sr_completed": done, "last_invoice": inv,
                     "last_service": last, "next_due": due,
                     "missed_sr": min(missed, key=lambda o: str(o["sched"])) if missed else None,
                     "open_sr": opn[0] if opn else None, "open_count": len(opn),
                     "usual_category": s.get("cat"), "usual_waste": s.get("wcat")})
    _CACHE[tid] = (time.monotonic(), rows)
    return rows


def _shape(rows, today, mode, days, open_days, staff_id, district_id, lsgd_id, zone_id, package_id, has_open, sort=None):
    out = []
    for r in rows:
        if staff_id and r.get("responsible_field_staff_id") != staff_id:
            continue
        if (district_id and r.get("district_id") != district_id) or (lsgd_id and r.get("lsgd_id") != lsgd_id) \
                or (zone_id and r.get("zone_id") != zone_id) or (package_id and r.get("package_id") != package_id):
            continue
        since = _age(r["last_service"], today)
        o = r["open_sr"]
        open_age = _age(o["at"], today) if o else None
        if mode == "due" and (has_open == "yes" and not o or has_open == "no" and o):
            continue
        if mode == "due" and not (since is None or since >= days):
            continue
        if mode == "open_delayed" and not (o and open_age is not None and open_age >= open_days):
            continue
        if mode == "customer_requested" and not (o and o.get("source") == "customer_app"):
            continue
        m = r.get("missed_sr")
        missed_days = _age(str(m["sched"]), today) if m else None
        if mode == "missed" and not (missed_days is not None and missed_days > 0):
            continue
        out.append({**r, "days_since_service": since, "open_age": open_age, "overdue_days": _age(r.get("next_due"), today),
                    "missed_days": missed_days if missed_days and missed_days > 0 else None})
    sort = sort if sort in SORTS else DEFAULT_SORT[mode]
    base, desc = sort.rsplit("_", 1)[0], sort.endswith("_desc")
    if base in TEXT_SORT:
        f = TEXT_SORT[base]
        filled = sorted((r for r in out if (r.get(f) or "").strip()), key=lambda r: r[f].strip().lower(), reverse=desc)
        return filled + [r for r in out if not (r.get(f) or "").strip()]
    out.sort(key=_sort_key(sort))
    return out


TEXT_SORT = {"name": "name", "zone": "zone_name", "staff": "responsible_field_staff_name"}
SORTS = {f"{b}_{d}" for b in ("days", "open", "missed", "overdue", "due_date", "last_service", "last_created", "last_invoice", *TEXT_SORT)
         for d in ("asc", "desc")} | {"prio_high", "prio_low"}


DEFAULT_SORT = {"due": "overdue_desc", "open_delayed": "open_desc", "customer_requested": "prio_high", "missed": "missed_desc"}
_BIG = 10 ** 6


def _num(v, desc):
    return (-v if desc else v) if v is not None else _BIG


def _txt(v):
    return (0, v.strip().lower()) if v else (1, "")


def _sort_key(sort):
    desc = sort.endswith("_desc") or sort == "prio_high"
    def prio(r):
        o = r["open_sr"]
        p = PRIO.get(o.get("priority") or "NORMAL", 3) if o else 4
        return p if desc else (-p if o else _BIG)
    dates = {"last_service": "last_service", "last_created": "last_sr_created", "last_invoice": "last_invoice", "due_date": "next_due"}
    base = sort.rsplit("_", 1)[0]
    if base in dates:
        f = dates[base]
        return lambda r: (_BIG, 0) if not r.get(f) else (0, -date.fromisoformat(r[f]).toordinal() if desc else date.fromisoformat(r[f]).toordinal())
    return {
        "days": lambda r: -_BIG if desc and r["days_since_service"] is None else _num(r["days_since_service"], desc),
        "open": lambda r: _num(r["open_age"], desc),
        "missed": lambda r: _num(r["missed_days"], desc),
        "overdue": lambda r: _num(r["overdue_days"], desc),
        "prio": lambda r: (prio(r), -(r["open_age"] or 0)),
        "name": lambda r: _txt(r.get("name")),
        "zone": lambda r: _txt(r.get("zone_name")),
        "staff": lambda r: _txt(r.get("responsible_field_staff_name")),
    }.get(base, lambda r: 0)


def _analysis(all_rows, matched, today):
    b = Counter()
    for r in all_rows:
        d = _age(r["last_service"], today)
        b["Never" if d is None else next(k for k, lim in BUCKETS if d <= lim)] += 1
    opens = [r["open_sr"] for r in matched if r["open_sr"]]
    missed = sum(1 for r in all_rows if r.get("missed_sr") and (_age(str(r["missed_sr"]["sched"]), today) or 0) > 0)
    return {"total_customers": len(all_rows), "matched": len(matched), "missed_visits": missed,
            "sr_created": len(opens), "sr_not_created": len(matched) - len(opens),
            "buckets": [{"label": k, "count": b.get(k, 0)} for k, _ in BUCKETS] + [{"label": "Never", "count": b.get("Never", 0)}],
            "open_by_priority": dict(Counter(o.get("priority") or "NORMAL" for o in opens)),
            "customer_requested_open": sum(1 for o in opens if o.get("source") == "customer_app"),
            "by_zone": Counter(r.get("zone_name") or "No zone" for r in matched).most_common(8),
            "by_staff": Counter(r.get("responsible_field_staff_name") or "Unassigned" for r in matched).most_common(8),
            "avg_days_since": round(sum(x["days_since_service"] for x in matched if x["days_since_service"] is not None)
                                    / max(1, sum(1 for x in matched if x["days_since_service"] is not None)), 1)}


@router.get("/operations/service-due")
async def service_due(mode: Literal["due", "open_delayed", "customer_requested", "missed"] = "due", days: int = 0, open_days: int = 3,
                      staff_id: Optional[str] = None, district_id: Optional[str] = None, lsgd_id: Optional[str] = None,
                      zone_id: Optional[str] = None, package_id: Optional[str] = None,
                      has_open: Literal["any", "yes", "no"] = "any", sort: Optional[str] = None,
                      page: int = 1, limit: int = 100, fresh: bool = False,
                      user: dict = Depends(VIEW)):
    rows = await _base(user["tenant_id"], fresh)
    today = datetime.now(timezone.utc).date()
    matched = await asyncio.to_thread(_shape, rows, today, mode, max(0, days), max(0, open_days), staff_id,
                                      district_id, lsgd_id, zone_id, package_id, has_open, sort)
    limit, page = max(1, min(limit, 500)), max(1, page)
    return {"rows": matched[(page - 1) * limit: page * limit], "total": len(matched), "page": page, "limit": limit,
            "all_ids": [r["id"] for r in matched],
            "analysis": await asyncio.to_thread(_analysis, rows, matched, today),
            "rule": "Last service = later of last completed SR and last invoice date"}


class BulkIn(BaseModel):
    customer_ids: List[str] = Field(min_length=1, max_length=100)
    staff_id: Optional[str] = None
    date: str
    priority: Literal["NORMAL", "HIGH", "URGENT", "EMERGENCY"] = "NORMAL"
    note: Optional[str] = Field(default=None, max_length=300)


@router.post("/operations/service-due/create-srs")
async def bulk_create(body: BulkIn, user: dict = Depends(require_roles("superadmin", "admin", "manager", "service_coordinator"))):
    from service_requests_routes import ScheduleIn, ServiceRequestIn, create_request, schedule_request
    try:
        date.fromisoformat(body.date)
    except ValueError:
        raise HTTPException(422, "date must be YYYY-MM-DD")
    tid = user["tenant_id"]
    base = {r["id"]: r for r in await _base(tid)}
    created, failed = [], []
    for cid in dict.fromkeys(body.customer_ids):
        r = base.get(cid)
        if not r:
            failed.append({"customer_id": cid, "error": "Customer not found or inactive"})
            continue
        if not r.get("package_id"):
            failed.append({"customer_id": cid, "name": r["name"], "error": "No package on customer"})
            continue
        sid = None
        try:
            sr = await create_request(ServiceRequestIn(
                customer_id=cid, service_category=r.get("usual_category") or "bulk_pickup", waste_category=r.get("usual_waste"),
                preferred_date=body.date, override_date=True, priority=body.priority, package_id=r["package_id"],
                description=body.note or "Created from Service Due list", source="service_due"), user)
            sid = sr["id"]
            entry = {"customer_id": cid, "name": r["name"], "sr_id": sid, "request_no": sr.get("request_no")}
            staff = body.staff_id or r.get("responsible_field_staff_id")
            if staff:
                try:
                    await schedule_request(sid, ScheduleIn(scheduled_date=body.date, assigned_staff_id=staff), user)
                except HTTPException as e:
                    entry["warning"] = f"Created but not scheduled: {e.detail}"
            created.append(entry)
        except Exception as e:  # noqa: BLE001 — keep the batch going
            failed.append({"customer_id": cid, "name": r["name"], "error": str(getattr(e, "detail", e))[:200]})
    _CACHE.pop(tid, None)
    await audit(tid, user["id"], "service_due.bulk_create", "", meta={"created": len(created), "failed": len(failed)})
    return {"created": created, "failed": failed}
