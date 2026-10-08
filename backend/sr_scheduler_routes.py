"""Service Request — Scheduler endpoints.

Split from `service_requests_routes.py` (was crossing 1000 LOC). Houses:
  - GET  /daily-service-requests          — date-wise list grouped by zone
  - POST /service-requests-auto-generate  — daily scheduler (cron or manual)

Both reuse helpers from `service_requests_routes` so there is a single source
of truth for SLA config, collection-date computation, request numbering and
customer address auto-fill.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from core import db, get_current_user, audit, new_id, require_roles

from service_requests_routes import (
    _MANAGE, _WEEKDAYS, _enrich, _gmap_url, _next_request_no, _sla_cfg,
    _utcnow,
)
from payment_summary import attach_sr_payments

router = APIRouter(tags=["service-requests-scheduler"])


@router.get("/daily-service-requests")
async def daily_list(date: Optional[str] = None,
                      user: dict = Depends(get_current_user)):
    """Date-wise list grouped by health zone, sorted by slot + customer.

    Returns: { date, zones: [ {zone_id, zone_name, count, rows:[...] } ], total }
    """
    d = date or _utcnow().strftime("%Y-%m-%d")
    tid = user["tenant_id"]
    rows = await db.service_requests.find(
        {"tenant_id": tid,
         "$or": [{"scheduled_date": d}, {"preferred_date": d, "status": "NEW"}],
         "status": {"$nin": ["COMPLETED", "CANCELLED", "REJECTED", "MISSED"]}},
        {"_id": 0},
    ).to_list(5000)
    await attach_sr_payments(tid, rows)
    zids = {r.get("zone_id") for r in rows if r.get("zone_id")}
    znames: dict = {}
    if zids:
        async for z in db.health_zones.find({"tenant_id": tid, "id": {"$in": list(zids)}},
                                       {"_id": 0, "id": 1, "name": 1}):
            znames[z["id"]] = z["name"]
    groups: dict = {}
    for r in rows:
        zid = r.get("zone_id") or "__unassigned__"
        groups.setdefault(zid, []).append(r)
    out = []
    for zid, lst in groups.items():
        lst.sort(key=lambda x: (x.get("preferred_slot") or "",
                                   x.get("customer_name") or ""))
        out.append({
            "zone_id": None if zid == "__unassigned__" else zid,
            "zone_name": "Unassigned" if zid == "__unassigned__" else
                           znames.get(zid, "—"),
            "count": len(lst),
            "rows": [await _enrich(r) for r in lst],
        })
    out.sort(key=lambda x: x["zone_name"])
    return {"date": d, "zones": out, "total": sum(z["count"] for z in out)}


@router.post("/service-requests-auto-generate")
async def auto_generate(date: Optional[str] = None,
                         user: dict = Depends(require_roles(*_MANAGE))):
    """Daily scheduler — create service requests for every customer whose zone
    schedule matches the target date (default = tomorrow).

    Skips customers that already have a live request on that date.
    """
    tid = user["tenant_id"]
    target = _utcnow().date() + timedelta(days=1)
    if date:
        try:
            target = datetime.fromisoformat(date).date()
        except (ValueError, TypeError):
            raise HTTPException(400, "Invalid date — expected YYYY-MM-DD")
    day_name = _WEEKDAYS[target.weekday()]
    target_iso = target.isoformat()

    zones_matching: set = set()
    wards_matching: set = set()
    async for s in db.collection_schedules.find(
        {"tenant_id": tid, "days": day_name}, {"_id": 0}
    ):
        if s.get("zone_id"):
            zones_matching.add(s["zone_id"])
        if s.get("ward_id"):
            wards_matching.add(s["ward_id"])

    if not zones_matching and not wards_matching:
        return {"date": target_iso, "created": 0, "skipped": 0,
                 "reason": "no schedules for this weekday"}

    cust_q = {"tenant_id": tid, "status": {"$in": ["active", "approved"]},
              "$or": []}
    if zones_matching:
        cust_q["$or"].append({"zone_id": {"$in": list(zones_matching)}})
    if wards_matching:
        cust_q["$or"].append({"ward_id": {"$in": list(wards_matching)}})

    cfg = await _sla_cfg(tid)
    created, skipped = 0, 0
    async for c in db.customers.find(cust_q, {"_id": 0}):
        exists = await db.service_requests.find_one(
            {"tenant_id": tid, "customer_id": c["id"],
             "preferred_date": target_iso,
             "status": {"$in": ["NEW", "QUOTED", "APPROVED", "SCHEDULED", "IN_PROGRESS"]}},
            {"_id": 0, "id": 1},
        )
        if exists:
            skipped += 1
            continue
        pkg_id = c.get("package_id")
        pkg_name = None
        if pkg_id:
            pkg = await db.packages.find_one(
                {"id": pkg_id, "tenant_id": tid}, {"_id": 0, "name": 1}
            )
            pkg_name = (pkg or {}).get("name")
        now = _utcnow()
        doc = {
            "id": new_id(), "tenant_id": tid,
            "request_no": await _next_request_no(tid),
            "customer_id": c["id"], "customer_name": c.get("name"),
            "customer_code": c.get("customer_code"),
            "customer_phone": c.get("phone"),
            "service_category": "scheduled_pickup",
            "package_id": pkg_id, "package_name": pkg_name,
            "preferred_date": target_iso, "preferred_slot": None,
            "address": c.get("address") or "",
            "latitude": c.get("latitude"), "longitude": c.get("longitude"),
            "map_url": _gmap_url(c.get("latitude"), c.get("longitude")),
            "vehicle_access": c.get("vehicle_access"),
            "ward_id": c.get("ward_id"), "zone_id": c.get("zone_id"),
            "computed_collection_date": target_iso,
            "date_override": False,
            "priority": "NORMAL",
            "description": None, "photos": [],
            "estimated_weight_kg": None,
            "source": "auto_scheduler",
            "status": "NEW",
            "quote_amount": None, "quote_notes": None, "quote_valid_until": None,
            "scheduled_date": None, "scheduled_slot": None,
            "assigned_staff_id": None, "assigned_staff_name": None,
            "assigned_vehicle_id": None, "assigned_vehicle_no": None,
            "task_id": None,
            "response_sla_hours": cfg["response_sla_hours"],
            "completion_sla_hours": cfg["completion_sla_hours"],
            "response_due_at": (now + timedelta(hours=cfg["response_sla_hours"])).isoformat(),
            "completion_due_at": (now + timedelta(hours=cfg["completion_sla_hours"])).isoformat(),
            "responded_at": None, "completed_at": None, "cancelled_at": None,
            "whatsapp_sent_at": None, "whatsapp_count": 0,
            "created_at": now.isoformat(),
            "created_by": "system",
            "created_by_name": "auto_scheduler",
            "events": [{"ts": now.isoformat(), "type": "auto_created",
                         "actor": "system", "actor_name": "auto_scheduler"}],
        }
        await db.service_requests.insert_one(doc)
        created += 1
    await audit(tid, user["id"], "service_request.auto_generate",
                meta={"date": target_iso, "created": created, "skipped": skipped})
    return {"date": target_iso, "created": created, "skipped": skipped}
