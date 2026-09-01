"""Iter189 seed: completed tasks (start_time+end_time) across 2 LSGDs / 2 zones
+ 2 field staff, with collected qr_bags carrying weights.
Usage: python iter189_seed.py seed|cleanup|tokens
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
PFX = "TEST189"
LSGD_A, LSGD_B = f"{PFX}-LSGD-A", f"{PFX}-LSGD-B"
ZONE_A, ZONE_B = f"{PFX}-ZONE-A", f"{PFX}-ZONE-B"
STAFF_A, STAFF_B = f"{PFX}-STAFF-A", f"{PFX}-STAFF-B"


async def main(mode):
    mc = AsyncIOMotorClient(be["MONGO_URL"])
    db = mc[be["DB_NAME"]]

    if mode == "cleanup":
        for coll, q in (
            (db.field_staff, {"id": {"$regex": f"^{PFX}-STAFF"}}),
            (db.customers, {"id": {"$regex": f"^{PFX}-CUST"}}),
            (db.tasks, {"id": {"$regex": f"^{PFX}-TASK"}}),
            (db.qr_bags, {"qr_code": {"$regex": f"^{PFX}BAG"}}),
        ):
            r = await coll.delete_many(q)
            print(coll.name, "deleted", r.deleted_count)
        mc.close()
        return

    now = datetime.now(timezone.utc)
    today = date.today().isoformat()
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    old = (date.today() - timedelta(days=30)).isoformat()

    wt = await db.waste_types.find_one({"tenant_id": TID}, {"_id": 0})
    cat = wt["category"]

    for sid, nm, ph in ((STAFF_A, "TEST189 Staff A", "9100000891"),
                        (STAFF_B, "TEST189 Staff B", "9100000892")):
        await db.field_staff.replace_one({"id": sid}, {
            "id": sid, "tenant_id": TID, "name": nm, "phone": ph,
            "status": "active", "role": "field_staff", "code": sid,
        }, upsert=True)

    # customers: A -> LSGD_A/ZONE_A, B -> LSGD_B/ZONE_B
    custs = [
        (f"{PFX}-CUST-A", "TEST189 Cust A", LSGD_A, ZONE_A),
        (f"{PFX}-CUST-B", "TEST189 Cust B", LSGD_B, ZONE_B),
    ]
    for cid, nm, l, z in custs:
        await db.customers.replace_one({"id": cid}, {
            "id": cid, "tenant_id": TID, "name": nm, "phone": "9111100891",
            "customer_code": cid, "address": "TEST189 street",
            "lsgd_id": l, "health_zone_id": z, "status": "active",
            "primary_waste_types": [wt["id"]],
            "created_at": now.isoformat(), "deleted_at": None,
        }, upsert=True)

    # tasks: 3 completed (A today, B today, A old-date), 1 in_progress (excluded),
    # 1 completed without start_time (excluded)
    specs = [
        (f"{PFX}-TASK-1", STAFF_A, f"{PFX}-CUST-A", today, "completed", 20),
        (f"{PFX}-TASK-2", STAFF_B, f"{PFX}-CUST-B", yesterday, "completed", 50),
        (f"{PFX}-TASK-3", STAFF_A, f"{PFX}-CUST-A", old, "completed", 10),
        (f"{PFX}-TASK-4", STAFF_A, f"{PFX}-CUST-A", today, "in_progress", None),
        (f"{PFX}-TASK-5", STAFF_A, f"{PFX}-CUST-A", today, "completed", None),
    ]
    for tid_task, sid, cid, d, st, dur in specs:
        doc = {
            "id": tid_task, "tenant_id": TID, "assigned_staff_id": sid,
            "customer_id": cid, "date": d, "status": st, "sequence": 1,
            "created_at": now.isoformat(),
        }
        if dur is not None:
            s = now - timedelta(minutes=dur)
            doc["start_time"] = s.isoformat()
            doc["end_time"] = now.isoformat()
        elif st == "in_progress":
            doc["start_time"] = (now - timedelta(minutes=5)).isoformat()
            doc["end_time"] = None
        else:
            doc["start_time"] = None
            doc["end_time"] = None
        await db.tasks.replace_one({"id": tid_task}, doc, upsert=True)

    # 2 bags on task-1 (3kg total), 1 bag on task-2 (5kg)
    bags = [(f"{PFX}BAG1", f"{PFX}-TASK-1", 1.5), (f"{PFX}BAG2", f"{PFX}-TASK-1", 1.5),
            (f"{PFX}BAG3", f"{PFX}-TASK-2", 5.0)]
    for i, (code, tk, kg) in enumerate(bags):
        await db.qr_bags.replace_one({"qr_code": code}, {
            "id": f"{PFX}-BAGID-{i}", "tenant_id": TID, "qr_code": code,
            "seq": i + 1, "prefix": PFX, "status": "collected",
            "color": "Yellow", "bag_type": "reusable",
            "waste_type_id": wt["id"], "waste_category": cat,
            "waste_name": wt.get("waste_name"),
            "customer_id": f"{PFX}-CUST-A", "task_id": tk,
            "collected_weight_kg": kg, "collected_at": now.isoformat(),
        }, upsert=True)

    print(json.dumps({
        "seeded": True, "today": today, "yesterday": yesterday, "old": old,
        "lsgd_a": LSGD_A, "lsgd_b": LSGD_B, "zone_a": ZONE_A, "zone_b": ZONE_B,
        "staff_a": STAFF_A, "staff_b": STAFF_B,
        "tasks_expected": [f"{PFX}-TASK-1", f"{PFX}-TASK-2", f"{PFX}-TASK-3"],
        "category": cat,
    }, indent=1))
    mc.close()


asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "seed"))
