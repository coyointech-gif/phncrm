"""Iter183 FE seed: today's customer-app SRs + nearby active field agents.
Usage: python iter183_seed_fe.py seed|cleanup
"""
import asyncio
import sys
from datetime import date, datetime, timedelta, timezone

from dotenv import dotenv_values
from motor.motor_asyncio import AsyncIOMotorClient

be = dotenv_values("/app/backend/.env")
TID = "tenant_rescigo_default"
CUST_GPS = "8769131f-db26-4a8c-b8e3-564634ef5e17"   # sam + last_location
CUST_NOGPS = "59a94cea-2ccd-407f-836d-0c2adac64db0"  # sam, no GPS
LAT, LNG = 8.5241, 76.9366
AGENTS = [
    ("TEST183-A1", "TEST_Anil Kumar", "9000000001", 0.004),
    ("TEST183-A2", "TEST_Bhavya Nair", "9000000002", 0.008),
    ("TEST183-A3", "TEST_Chandran P", "9000000003", 0.012),
    ("TEST183-A4", "TEST_Deepa Menon", "9000000004", 0.016),
    ("TEST183-A5", "TEST_Elias Joseph", "9000000005", 0.020),
]


def sr(sid, cid, name, prio="NORMAL", status="NEW"):
    return {
        "id": sid, "request_no": sid, "tenant_id": TID,
        "source": "customer_app", "customer_id": cid, "customer_name": name,
        "customer_phone": "9111100000", "service_category": "TEST183",
        "description": "iter183 fe seed", "priority": prio, "status": status,
        "preferred_date": date.today().isoformat(), "preferred_slot": "AM",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "deleted_at": None,
    }


async def main(mode):
    mc = AsyncIOMotorClient(be["MONGO_URL"])
    db = mc[be["DB_NAME"]]
    if mode == "cleanup":
        r1 = await db.service_requests.delete_many({"id": {"$regex": "^TEST183-SR"}})
        r2 = await db.field_staff.delete_many({"id": {"$regex": "^TEST183-A"}})
        r3 = await db.staff_tracking.delete_many({"staff_id": {"$regex": "^TEST183-A"}})
        # remove the no-assignment helper customer flag change (none made)
        print("cleanup", r1.deleted_count, r2.deleted_count, r3.deleted_count)
        mc.close()
        return
    # customer with NO responsible staff at all (pill must be hidden)
    plain = await db.customers.find_one(
        {"tenant_id": TID,
         "responsible_field_staff_name": {"$in": [None, ""]},
         "responsible_office_staff_name": {"$in": [None, ""]}},
        {"_id": 0, "id": 1, "name": 1})
    docs = [
        sr("TEST183-SR-GPS", CUST_GPS, "manju nath s "),
        sr("TEST183-SR-NOGPS", CUST_NOGPS, "Swachh rank"),
    ]
    if plain:
        docs.append(sr("TEST183-SR-PLAIN", plain["id"], plain["name"]))
    for d in docs:
        await db.service_requests.replace_one({"id": d["id"]}, d, upsert=True)
    now = datetime.now(timezone.utc)
    for sid, name, phone, off in AGENTS:
        await db.field_staff.replace_one({"id": sid}, {
            "id": sid, "tenant_id": TID, "name": name, "phone": phone,
            "status": "active", "role": "field_staff",
        }, upsert=True)
        await db.staff_tracking.replace_one({"staff_id": sid}, {
            "staff_id": sid, "tenant_id": TID,
            "latitude": LAT + off, "longitude": LNG + off,
            "updated_at": (now - timedelta(minutes=5)).isoformat(),
        }, upsert=True)
    print("seeded SRs:", [d["id"] for d in docs],
          "plain_cust:", plain["id"] if plain else None)
    mc.close()


asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "seed"))
