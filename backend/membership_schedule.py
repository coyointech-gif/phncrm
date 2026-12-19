"""Member-only collection schedules: generate SRs (+ tasks) for active members on their plan's collection days."""
import logging
from datetime import datetime, timedelta
from typing import Optional

from core import db, new_id, now_iso
from membership_core import ACTIVE, IST, ist_now, notify

log = logging.getLogger("rescigo.membership.schedule")
SYSTEM = {"id": "system", "name": "Happiness Club schedule", "role": "system"}


def matches(sch: dict, d: datetime) -> bool:
    iso = d.strftime("%Y-%m-%d")
    if iso < (sch.get("effective_from") or "0000") or (sch.get("end_date") and iso > sch["end_date"]):
        return False
    if d.weekday() not in (sch.get("weekdays") or []):
        return False
    f = sch.get("frequency") or "weekly"
    if f == "biweekly":
        start = datetime.fromisoformat(sch.get("effective_from") or iso)
        return ((d.date() - start.date()).days // 7) % 2 == 0
    if f == "monthly":
        return d.day <= 7
    return True


async def schedule_customers(tid: str, sch: dict, on_date: Optional[str] = None) -> list:
    """Active members of the schedule's plans (or picked customers) inside its area filters."""
    q = {"tenant_id": tid, "status": {"$in": list(ACTIVE)}}
    if sch.get("plan_ids"):
        q["plan_id"] = {"$in": sch["plan_ids"]}
    if on_date:
        q["expiry_at"] = {"$gte": on_date}
    mems = {m["customer_id"]: m async for m in db.customer_memberships.find(q, {"_id": 0})}
    if sch.get("customer_ids"):
        mems = {k: v for k, v in mems.items() if k in sch["customer_ids"]}
    if not mems:
        return []
    cq = {"tenant_id": tid, "id": {"$in": list(mems)}, "deleted_at": None}
    if sch.get("ward_ids"):
        cq["ward_id"] = {"$in": sch["ward_ids"]}
    if sch.get("waste_type_ids"):
        cq["primary_waste_types"] = {"$in": sch["waste_type_ids"]}
    out = []
    async for c in db.customers.find(cq, {"_id": 0}):
        if sch.get("zone_ids") and c.get("zone_id") not in sch["zone_ids"]:
            continue
        out.append((c, mems[c["id"]]))
    return out


async def generate(tid: str, sch: dict, days: int) -> dict:
    from master_routes import is_customer_holiday
    from service_requests_routes import _next_request_no, _create_task_for_request, ScheduleIn
    made = skipped = 0
    today = ist_now().replace(hour=0, minute=0, second=0, microsecond=0)
    pkg = await db.packages.find_one({"id": sch.get("package_id"), "tenant_id": tid}, {"_id": 0, "id": 1, "name": 1}) if sch.get("package_id") else None
    cat = await db.service_categories.find_one({"id": sch.get("service_category_id")}, {"_id": 0, "id": 1, "name": 1, "type": 1}) if sch.get("service_category_id") else None
    staff = await db.field_staff.find_one({"id": sch.get("staff_id"), "tenant_id": tid}, {"_id": 0, "id": 1, "name": 1}) if sch.get("staff_id") else None
    for i in range(1, days + 1):
        d = today + timedelta(days=i)
        if not matches(sch, d):
            continue
        iso = d.strftime("%Y-%m-%d")
        count = await db.service_requests.count_documents({"tenant_id": tid, "membership_schedule_id": sch["id"], "scheduled_date": iso,
                                                           "status": {"$nin": ["CANCELLED", "DELETED"]}})
        for c, m in await schedule_customers(tid, sch, iso):
            if sch.get("max_pickups") and count >= int(sch["max_pickups"]):
                skipped += 1
                break
            dup = await db.service_requests.find_one({"tenant_id": tid, "customer_id": c["id"], "scheduled_date": iso,
                                                      "status": {"$nin": ["CANCELLED", "DELETED", "REJECTED"]}}, {"_id": 1})
            if dup or await is_customer_holiday(tid, c["id"], iso):
                skipped += 1
                continue
            sr = {"id": new_id(), "tenant_id": tid, "request_no": await _next_request_no(tid), "customer_id": c["id"],
                  "customer_name": c.get("name"), "customer_code": c.get("customer_code"), "customer_phone": c.get("phone"),
                  "service_category": (cat or {}).get("name") or "member_pickup", "service_category_id": (cat or {}).get("id"),
                  "service_category_type": (cat or {}).get("type") or "home_service", "package_id": (pkg or {}).get("id"),
                  "package_name": (pkg or {}).get("name"), "waste_types": sch.get("waste_type_ids") or c.get("primary_waste_types") or [],
                  "priority": "NORMAL", "preferred_date": iso, "scheduled_date": iso, "address": c.get("address"),
                  "latitude": c.get("latitude"), "longitude": c.get("longitude"), "ward_id": c.get("ward_id"), "zone_id": c.get("zone_id"),
                  "vehicle_access": c.get("vehicle_access"), "status": "SCHEDULED", "source": "membership_schedule",
                  "membership_schedule_id": sch["id"], "membership_id": m["id"], "route_id": sch.get("route_id"),
                  "assigned_staff_id": None, "assigned_staff_name": None, "task_id": None, "extra_charge_ids": [],
                  "created_at": now_iso(), "created_by": "system", "created_by_name": SYSTEM["name"],
                  "events": [{"ts": now_iso(), "type": "auto_created_member_schedule", "actor": "system", "actor_name": SYSTEM["name"],
                              "note": sch.get("name")}]}
            await db.service_requests.insert_one(dict(sr))
            if staff:
                try:
                    task_id = await _create_task_for_request(tid, sr, ScheduleIn(scheduled_date=iso, assigned_staff_id=staff["id"],
                                                                                auto_create_task=True), SYSTEM)
                    await db.service_requests.update_one({"id": sr["id"]}, {"$set": {"task_id": task_id, "assigned_staff_id": staff["id"],
                                                                                     "assigned_staff_name": staff["name"]}})
                except Exception as e:  # noqa: BLE001
                    log.warning("member task create failed %s: %s", sr["request_no"], e)
            made += 1
            count += 1
    await db.subscription_collection_schedules.update_one({"id": sch["id"]}, {"$set": {"last_run_at": now_iso(), "last_run": {"created": made, "skipped": skipped}}})
    return {"created": made, "skipped": skipped}


async def announce(tid: str, sch: dict, change: bool = False):
    days = ", ".join(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][i] for i in sorted(sch.get("weekdays") or []))
    freq = {"weekly": "every", "biweekly": "every other", "monthly": "the first"}.get(sch.get("frequency"), "every")
    msg = f"Your Happiness Club collection is now {freq} {days}" + (f" from {sch.get('effective_from')}." if sch.get("effective_from") else ".")
    for c, m in await schedule_customers(tid, sch):
        await notify(tid, m, "collection_rescheduled" if change else "schedule_assigned", message=msg,
                     dedupe=f"{sch['id']}:{sch.get('version', 1)}")


async def generate_all():
    now = datetime.now(IST)
    async for sch in db.subscription_collection_schedules.find({"status": "active", "is_deleted": {"$ne": True}}, {"_id": 0}):
        from membership_core import get_settings
        s = await get_settings(sch["tenant_id"])
        await generate(sch["tenant_id"], sch, int(s["schedule_lookahead_days"]))
        tomorrow = (now + timedelta(days=1)).strftime("%Y-%m-%d")
        async for sr in db.service_requests.find({"tenant_id": sch["tenant_id"], "membership_schedule_id": sch["id"], "scheduled_date": tomorrow,
                                                  "status": "SCHEDULED"}, {"_id": 0, "id": 1, "customer_id": 1, "membership_id": 1}):
            await notify(sch["tenant_id"], {"id": sr["membership_id"], "customer_id": sr["customer_id"]}, "collection_reminder",
                         date=tomorrow, dedupe=f"{sr['id']}")
