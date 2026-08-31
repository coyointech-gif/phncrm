"""Iter184 seed: today-dated SR + undated HIGH/EMERGENCY SRs + live field agents.
Usage: python iter184_seed.py seed|cleanup
"""
import asyncio
import sys
from datetime import date, datetime, timedelta, timezone

from dotenv import dotenv_values
from motor.motor_asyncio import AsyncIOMotorClient

be = dotenv_values("/app/backend/.env")
TID = "tenant_rescigo_default"
CUST_GPS = "8769131f-db26-4a8c-b8e3-564634ef5e17"
LAT, LNG = 8.5241, 76.9366
AGENTS = [
    ("TEST184-A1", "TEST_Radar Anil", "9100000001", 0.004, 3),
    ("TEST184-A2", "TEST_Radar Bhavya", "9100000002", 0.008, 12),
    ("TEST184-A3", "TEST_Radar Chandran", "9100000003", 0.012, 45),
]


def sr(sid, prio, status="NEW", dated=False):
    d = {
        "id": sid, "request_no": sid, "tenant_id": TID,
        "source": "customer_app", "customer_id": CUST_GPS,
        "customer_name": "TEST184 Customer",
        "customer_phone": "9111100000", "service_category": "TEST184",
        "description": "iter184 seed", "priority": prio, "status": status,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "deleted_at": None,
    }
    if dated:
        d["preferred_date"] = date.today().isoformat()
        d["preferred_slot"] = "AM"
    return d


DOCS = [
    sr("TEST184-SR-DATED", "NORMAL", dated=True),
    sr("TEST184-SR-HIGH", "HIGH"),
    sr("TEST184-SR-EMERG", "EMERGENCY"),
    sr("TEST184-SR-DONE", "HIGH", status="COMPLETED"),
]


async def main(mode):
    mc = AsyncIOMotorClient(be["MONGO_URL"])
    db = mc[be["DB_NAME"]]
    if mode == "cleanup":
        r1 = await db.service_requests.delete_many({"id": {"$regex": "^TEST184-SR"}})
        r2 = await db.field_staff.delete_many({"id": {"$regex": "^TEST184-A"}})
        r3 = await db.staff_tracking.delete_many({"staff_id": {"$regex": "^TEST184-A"}})
        print("cleanup", r1.deleted_count, r2.deleted_count, r3.deleted_count)
        mc.close()
        return
    for d in DOCS:
        await db.service_requests.replace_one({"id": d["id"]}, d, upsert=True)
    now = datetime.now(timezone.utc)
    for sid, name, phone, off, mins in AGENTS:
        await db.field_staff.replace_one({"id": sid}, {
            "id": sid, "tenant_id": TID, "name": name, "phone": phone,
            "status": "active", "role": "field_staff",
        }, upsert=True)
        await db.staff_tracking.replace_one({"staff_id": sid}, {
            "staff_id": sid, "tenant_id": TID,
            "latitude": LAT + off, "longitude": LNG + off,
            "updated_at": (now - timedelta(minutes=mins)).isoformat(),
        }, upsert=True)
    print("seeded", [d["id"] for d in DOCS], [a[0] for a in AGENTS])
    mc.close()


asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "seed"))
