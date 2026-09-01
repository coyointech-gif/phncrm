"""Iter 193 seed — staff task list pending-bag-delivery banners.

Usage: python iter193_seed.py seed|cleanup|tokens
Prefix: TEST193

Seeds:
  STAFF  (TEST193-STAFF)  -> 2 tasks today (CUST-1 w/ challan, CUST-2 without)
                             + 1 delivery_challan (CUST-1, today, assigned)
  STAFF2 (TEST193-STAFF2) -> 1 task today, NO challan (negative case)
"""
import asyncio
import json
import sys
from datetime import date, datetime, timedelta, timezone

import jwt
from dotenv import dotenv_values
from motor.motor_asyncio import AsyncIOMotorClient

be = dotenv_values("/app/backend/.env")
TID = "tenant_rescigo_default"
PFX = "TEST193"
STAFF = f"{PFX}-STAFF"
STAFF2 = f"{PFX}-STAFF2"
CUST1 = f"{PFX}-CUST-1"
CUST2 = f"{PFX}-CUST-2"
CUST3 = f"{PFX}-CUST-3"
PKG = f"{PFX}-PKG"
CH1 = f"{PFX}-CH-1"


def staff_token(sid, phone):
    return jwt.encode({"sub": sid, "phone": phone, "tenant_id": TID,
                       "device_id": "", "type": "staff",
                       "exp": datetime.now(timezone.utc) + timedelta(days=1)},
                      be["JWT_SECRET"], algorithm="HS256")


async def main(mode):
    mc = AsyncIOMotorClient(be["MONGO_URL"])
    db = mc[be["DB_NAME"]]
    if mode == "tokens":
        print(json.dumps({
            "staff_token": staff_token(STAFF, "9100000193"),
            "staff2_token": staff_token(STAFF2, "9100000194"),
            "challan_id": CH1,
        }))
        mc.close()
        return
    if mode == "cleanup":
        for coll, q in (
            (db.field_staff, {"id": {"$regex": f"^{PFX}"}}),
            (db.customers, {"id": {"$regex": f"^{PFX}"}}),
            (db.packages, {"id": {"$regex": f"^{PFX}"}}),
            (db.tasks, {"id": {"$regex": f"^{PFX}"}}),
            (db.service_requests, {"id": {"$regex": f"^{PFX}"}}),
            (db.delivery_challans, {"id": {"$regex": f"^{PFX}"}}),
            (db.staff_duty_sessions, {"staff_id": {"$regex": f"^{PFX}"}}),
            (db.attendance, {"staff_id": {"$regex": f"^{PFX}"}}),
        ):
            r = await coll.delete_many(q)
            print(coll.name, "deleted", r.deleted_count)
        mc.close()
        return

    now = datetime.now(timezone.utc)
    today = date.today().isoformat()
    utc_today = now.date().isoformat()

    for sid, nm, ph in ((STAFF, "TEST193 Staff One", "9100000193"),
                        (STAFF2, "TEST193 Staff Two", "9100000194")):
        await db.field_staff.replace_one({"id": sid}, {
            "id": sid, "tenant_id": TID, "name": nm, "phone": ph,
            "status": "active", "employment_status": "active",
            "role": "field_staff", "created_at": now.isoformat(),
            "deleted_at": None,
        }, upsert=True)

    await db.packages.replace_one({"id": PKG}, {
        "id": PKG, "tenant_id": TID, "name": "TEST193 Package",
        "price": 500.0, "status": "active", "items": [],
        "created_at": now.isoformat(),
    }, upsert=True)

    for cid, nm, ph in ((CUST1, "TEST193 Cust Alpha", "9111100193"),
                        (CUST2, "TEST193 Cust Beta", "9111100194"),
                        (CUST3, "TEST193 Cust Gamma", "9111100195")):
        await db.customers.replace_one({"id": cid}, {
            "id": cid, "tenant_id": TID, "name": nm, "phone": ph,
            "address": f"{nm} Street, Trivandrum", "landmark": "near park",
            "latitude": 8.5241, "longitude": 76.9366,
            "package_id": PKG, "status": "active",
            "approval_status": "approved",
            "created_at": now.isoformat(), "deleted_at": None,
        }, upsert=True)

    srs = [
        (f"{PFX}-SR-1", CUST1, "TEST193 Cust Alpha", STAFF),
        (f"{PFX}-SR-2", CUST2, "TEST193 Cust Beta", STAFF),
        (f"{PFX}-SR-3", CUST3, "TEST193 Cust Gamma", STAFF2),
    ]
    for sid, cid, cnm, stf in srs:
        await db.service_requests.replace_one({"id": sid}, {
            "id": sid, "request_no": sid, "tenant_id": TID,
            "source": "customer_app", "customer_id": cid,
            "customer_name": cnm, "priority": "HIGH", "status": "SCHEDULED",
            "scheduled_date": today, "package_id": PKG,
            "package_name": "TEST193 Package",
            "assigned_staff_id": stf,
            "created_at": now.isoformat(), "deleted_at": None,
        }, upsert=True)

    tasks = [
        (f"{PFX}-TASK-A", STAFF, CUST1, f"{PFX}-SR-1", 1),
        (f"{PFX}-TASK-B", STAFF, CUST2, f"{PFX}-SR-2", 2),
        (f"{PFX}-TASK-C", STAFF2, CUST3, f"{PFX}-SR-3", 1),
    ]
    for tkid, stf, cid, srid, seq in tasks:
        await db.tasks.replace_one({"id": tkid}, {
            "id": tkid, "tenant_id": TID, "assigned_staff_id": stf,
            "customer_id": cid, "service_request_id": srid, "date": today,
            "status": "pending", "sequence": seq, "sr_detached_at": None,
            "source": "assignment_route", "created_at": now.isoformat(),
        }, upsert=True)

    # pending bag delivery for STAFF + CUST1 + today
    await db.delivery_challans.replace_one({"id": CH1}, {
        "id": CH1, "tenant_id": TID, "challan_no": "CH-T193-001",
        "customer_id": CUST1, "customer_name": "TEST193 Cust Alpha",
        "customer_phone": "9111100193",
        "assigned_staff_id": STAFF, "assigned_staff_name": "TEST193 Staff One",
        "delivery_date": today, "status": "assigned",
        "count": 3, "bag_ids": [], "delivery_pin": "193193",
        "created_at": now.isoformat(),
    }, upsert=True)

    print(json.dumps({
        "seeded": True, "today": today, "utc_today": utc_today,
        "staff_token": staff_token(STAFF, "9100000193"),
        "staff2_token": staff_token(STAFF2, "9100000194"),
        "staff_id": STAFF, "staff2_id": STAFF2,
        "task_a": f"{PFX}-TASK-A", "task_b": f"{PFX}-TASK-B",
        "task_c": f"{PFX}-TASK-C", "challan_id": CH1,
    }, indent=1))
    mc.close()


asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "seed"))
