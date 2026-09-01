"""Iter 194 seed — delivered-only bag filters.

Usage: python iter194_seed.py seed|cleanup|tokens
Prefix: TEST194

Seeds:
  STAFF (TEST194-STAFF)
  CUST1 (TEST194-CUST-1) -> TASK-A today
      qr_bags: BAG-DEL (delivered), BAG-ASG (assigned), BAG-OFD (out_for_delivery)
      + BAG-COL (task_id=TASK-A, status=collected)  -> idempotency
      + delivery_challan CH1 (today, out_for_delivery)  -> pending banner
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
PFX = "TEST194"
STAFF = f"{PFX}-STAFF"
CUST1 = f"{PFX}-CUST-1"
PKG = f"{PFX}-PKG"
TASK_A = f"{PFX}-TASK-A"
SR1 = f"{PFX}-SR-1"
CH1 = f"{PFX}-CH-1"
BAG_DEL = f"{PFX}-BAG-DEL"
BAG_ASG = f"{PFX}-BAG-ASG"
BAG_OFD = f"{PFX}-BAG-OFD"
BAG_COL = f"{PFX}-BAG-COL"


def staff_token(sid, phone):
    return jwt.encode({"sub": sid, "phone": phone, "tenant_id": TID,
                       "device_id": "", "type": "staff",
                       "exp": datetime.now(timezone.utc) + timedelta(days=1)},
                      be["JWT_SECRET"], algorithm="HS256")


def payload():
    return {
        "staff_token": staff_token(STAFF, "9100000194"),
        "staff_id": STAFF, "customer_id": CUST1,
        "task_a": TASK_A, "challan_id": CH1,
        "bag_delivered": BAG_DEL, "bag_assigned": BAG_ASG,
        "bag_ofd": BAG_OFD, "bag_collected": BAG_COL,
        "today": date.today().isoformat(),
    }


async def main(mode):
    mc = AsyncIOMotorClient(be["MONGO_URL"])
    db = mc[be["DB_NAME"]]
    if mode == "tokens":
        print(json.dumps(payload()))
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
            (db.qr_bags, {"id": {"$regex": f"^{PFX}"}}),
        ):
            r = await coll.delete_many(q)
            print(coll.name, "deleted", r.deleted_count)
        mc.close()
        return

    now = datetime.now(timezone.utc)
    today = date.today().isoformat()

    await db.field_staff.replace_one({"id": STAFF}, {
        "id": STAFF, "tenant_id": TID, "name": "TEST194 Staff", 
        "phone": "9100000194", "status": "active",
        "employment_status": "active", "role": "field_staff",
        "created_at": now.isoformat(), "deleted_at": None,
    }, upsert=True)

    await db.packages.replace_one({"id": PKG}, {
        "id": PKG, "tenant_id": TID, "name": "TEST194 Package",
        "price": 500.0, "status": "active", "items": [],
        "created_at": now.isoformat(),
    }, upsert=True)

    await db.customers.replace_one({"id": CUST1}, {
        "id": CUST1, "tenant_id": TID, "name": "TEST194 Cust Alpha",
        "phone": "9111100194", "address": "TEST194 Street, Trivandrum",
        "latitude": 8.5241, "longitude": 76.9366,
        "package_id": PKG, "status": "active",
        "approval_status": "approved",
        "created_at": now.isoformat(), "deleted_at": None,
    }, upsert=True)

    await db.service_requests.replace_one({"id": SR1}, {
        "id": SR1, "request_no": SR1, "tenant_id": TID,
        "source": "customer_app", "customer_id": CUST1,
        "customer_name": "TEST194 Cust Alpha", "priority": "HIGH",
        "status": "SCHEDULED", "scheduled_date": today,
        "package_id": PKG, "package_name": "TEST194 Package",
        "assigned_staff_id": STAFF,
        "created_at": now.isoformat(), "deleted_at": None,
    }, upsert=True)

    await db.tasks.replace_one({"id": TASK_A}, {
        "id": TASK_A, "tenant_id": TID, "assigned_staff_id": STAFF,
        "customer_id": CUST1, "service_request_id": SR1, "date": today,
        "status": "pending", "sequence": 1, "sr_detached_at": None,
        "source": "assignment_route", "created_at": now.isoformat(),
    }, upsert=True)

    bags = [
        (BAG_DEL, "T194-QR-0001", "delivered", 1, None),
        (BAG_ASG, "T194-QR-0002", "assigned", 2, None),
        (BAG_OFD, "T194-QR-0003", "out_for_delivery", 3, None),
        (BAG_COL, "T194-QR-0004", "collected", 4, TASK_A),
    ]
    for bid, qr, st, seq, task_id in bags:
        doc = {
            "id": bid, "tenant_id": TID, "qr_code": qr, "seq": seq,
            "prefix": "T194", "status": st, "customer_id": CUST1,
            "color": "green", "bag_type": "standard",
            "waste_type_id": None, "waste_category": "BIO",
            "assigned_at": now.isoformat(),
            "created_at": now.isoformat(),
        }
        if st == "delivered":
            doc["delivered_at"] = now.isoformat()
        if task_id:
            doc["task_id"] = task_id
            doc["collected_at"] = now.isoformat()
            doc["collected_weight_kg"] = 2.5
        await db.qr_bags.replace_one({"id": bid}, doc, upsert=True)

    await db.delivery_challans.replace_one({"id": CH1}, {
        "id": CH1, "tenant_id": TID, "challan_no": "CH-T194-001",
        "customer_id": CUST1, "customer_name": "TEST194 Cust Alpha",
        "customer_phone": "9111100194",
        "assigned_staff_id": STAFF, "assigned_staff_name": "TEST194 Staff",
        "delivery_date": today, "status": "out_for_delivery",
        "count": 3, "bag_ids": [BAG_ASG, BAG_OFD], "delivery_pin": "194194",
        "created_at": now.isoformat(),
    }, upsert=True)

    out = payload() | {"seeded": True}
    print(json.dumps(out, indent=1))
    mc.close()


asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "seed"))
