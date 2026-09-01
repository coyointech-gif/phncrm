"""Iter187 seed: field-staff task with rich customer hero fields, QR in-house
bags, small package allowance (to force excess), extra charges.
Usage: python iter187_seed.py seed|cleanup|tokens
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
PFX = "TEST187"
STAFF = f"{PFX}-STAFF"
CUST = f"{PFX}-CUST"
PKG = f"{PFX}-PKG"
TASK = f"{PFX}-TASK"
SR = f"{PFX}-SR"
EXTRA1 = f"{PFX}-EX1"
EXTRA2 = f"{PFX}-EX2"
BAGS = [f"{PFX}BAG{i}" for i in range(1, 5)]


def staff_token(sid):
    return jwt.encode({"sub": sid, "phone": "9100000187", "tenant_id": TID,
                       "device_id": "", "type": "staff",
                       "exp": datetime.now(timezone.utc) + timedelta(days=1)},
                      be["JWT_SECRET"], algorithm="HS256")


async def main(mode):
    mc = AsyncIOMotorClient(be["MONGO_URL"])
    db = mc[be["DB_NAME"]]
    if mode == "tokens":
        print(json.dumps({"staff_token": staff_token(STAFF), "task_id": TASK}))
        mc.close()
        return
    if mode == "cleanup":
        for coll, q in (
            (db.field_staff, {"id": STAFF}),
            (db.staff_tracking, {"staff_id": STAFF}),
            (db.attendance, {"staff_id": STAFF}),
            (db.staff_duty_sessions, {"staff_id": STAFF}),
            (db.customers, {"id": CUST}),
            (db.packages, {"id": PKG}),
            (db.tasks, {"id": {"$regex": f"^{PFX}-TASK"}}),
            (db.service_requests, {"id": SR}),
            (db.extra_charges, {"id": {"$regex": f"^{PFX}-EX"}}),
            (db.qr_bags, {"qr_code": {"$regex": f"^{PFX}BAG"}}),
            (db.invoices, {"task_id": {"$regex": f"^{PFX}-TASK"}}),
            (db.chain_of_custody, {"task_id": {"$regex": f"^{PFX}-TASK"}}),
        ):
            r = await coll.delete_many(q)
            print(coll.name, "deleted", r.deleted_count)
        mc.close()
        return

    now = datetime.now(timezone.utc)
    today = date.today().isoformat()

    # pick a real waste type for the D-BMW-ish category
    wt = await db.waste_types.find_one({"tenant_id": TID, "waste_name": "Baby Diapers"},
                                       {"_id": 0})
    if not wt:
        wt = await db.waste_types.find_one({"tenant_id": TID}, {"_id": 0})
    cat = wt["category"]
    # all waste types in that category (context returns them all)
    same_cat = await db.waste_types.find({"tenant_id": TID, "category": cat},
                                         {"_id": 0, "id": 1, "waste_name": 1}).to_list(50)

    await db.field_staff.replace_one({"id": STAFF}, {
        "id": STAFF, "tenant_id": TID, "name": "TEST187 Staff",
        "phone": "9100000187", "status": "active", "role": "field_staff",
    }, upsert=True)
    # active duty session + attendance so collect-bulk / collect are allowed
    await db.staff_duty_sessions.delete_many({"staff_id": STAFF})
    await db.staff_duty_sessions.insert_one({
        "id": f"{PFX}-DUTY", "tenant_id": TID, "staff_id": STAFF,
        "date": today, "start_time": (now - timedelta(hours=1)).isoformat(),
        "end_time": None, "status": "ON_DUTY", "events": [],
        "last_activity_ts": now.isoformat(),
        "break_ms": 0, "inactive_ms": 0, "active_ms": 0, "total_ms": 0,
    })
    await db.attendance.replace_one({"id": f"{PFX}-ATT"}, {
        "id": f"{PFX}-ATT", "tenant_id": TID, "staff_id": STAFF, "date": today,
        "start_at": (now - timedelta(hours=1)).isoformat(), "end_at": None,
        "break_events": [],
    }, upsert=True)

    await db.customers.replace_one({"id": CUST}, {
        "id": CUST, "tenant_id": TID, "name": "TEST187 Customer",
        "phone": "9111100187", "address": "TEST187 Street, Trivandrum",
        "house_no": "42B", "landmark": "near red mosque",
        "priority_tier": "vvip", "vehicle_access": True,
        "vehicle_type": "pickup",
        "primary_waste_types": [wt["id"]],
        "latitude": 8.5241, "longitude": 76.9366,
        "package_id": PKG, "status": "active",
        "created_at": now.isoformat(), "deleted_at": None,
    }, upsert=True)

    await db.packages.replace_one({"id": PKG}, {
        "id": PKG, "tenant_id": TID, "name": "TEST187 Package",
        "price": 500.0, "status": "active",
        "items": [{"kind": "waste", "category": cat, "name": "TEST187 slot",
                    "allowed_quantity": 2.0, "excess_rate": 20.0}],
        "created_at": now.isoformat(),
    }, upsert=True)

    for eid, typ, amt in ((EXTRA1, "TEST187_night_visit", 50.0),
                           (EXTRA2, "TEST187_heavy_lift", 30.0)):
        await db.extra_charges.replace_one({"id": eid}, {
            "id": eid, "tenant_id": TID, "type": typ, "amount": amt,
            "status": "active", "created_at": now.isoformat(),
        }, upsert=True)

    await db.service_requests.replace_one({"id": SR}, {
        "id": SR, "request_no": SR, "tenant_id": TID, "source": "customer_app",
        "customer_id": CUST, "customer_name": "TEST187 Customer",
        "customer_phone": "9111100187", "service_category": "TEST187",
        "description": "iter187 seed", "priority": "HIGH",
        "status": "SCHEDULED", "scheduled_date": today, "package_id": PKG,
        "frequency": "weekly", "special_instructions": "Ring the bell twice",
        "created_at": now.isoformat(), "deleted_at": None,
    }, upsert=True)

    for tid_task in (TASK, f"{TASK}-B"):
        await db.tasks.replace_one({"id": tid_task}, {
            "id": tid_task, "tenant_id": TID, "assigned_staff_id": STAFF,
            "customer_id": CUST, "service_request_id": SR, "date": today,
            "status": "pending", "sequence": 1, "sr_detached_at": None,
            "created_at": now.isoformat(),
        }, upsert=True)

    for i, code in enumerate(BAGS):
        await db.qr_bags.replace_one({"qr_code": code}, {
            "id": f"{PFX}-BAGID-{i}", "tenant_id": TID, "qr_code": code,
            "seq": i + 1, "prefix": PFX, "status": "assigned",
            "color": "Yellow", "bag_type": "reusable",
            "waste_type_id": wt["id"], "waste_category": cat,
            "waste_name": wt.get("waste_name"),
            "customer_id": CUST, "assigned_at": now.isoformat(),
            "task_id": None,
        }, upsert=True)

    print(json.dumps({
        "seeded": True, "staff_token": staff_token(STAFF), "staff_id": STAFF,
        "task_id": TASK, "task_id_b": f"{TASK}-B", "customer_id": CUST,
        "package_id": PKG, "extra_1": EXTRA1, "extra_2": EXTRA2,
        "bags": BAGS, "waste_type_id": wt["id"], "category": cat,
        "cat_waste_types": [w["id"] for w in same_cat],
    }, indent=1))
    mc.close()


asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "seed"))
