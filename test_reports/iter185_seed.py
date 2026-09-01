"""Iter185 FE seed: live agents in 4 duty states + today-dated SR + skip-flow tasks.
Usage: python iter185_seed.py seed|cleanup|tokens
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
CUST_GPS = "8769131f-db26-4a8c-b8e3-564634ef5e17"
LAT, LNG = 8.5241, 76.9366
PFX = "TEST185F"
AGENTS = [
    (f"{PFX}-A-TASK", "TEST185 OnTask", 0.003),
    (f"{PFX}-A-BREAK", "TEST185 OnBreak", 0.005),
    (f"{PFX}-A-OFF", "TEST185 OffDuty", 0.007),
    (f"{PFX}-A-IDLE", "TEST185 Idle", 0.009),
]
SKIP_STAFF = f"{PFX}-A-SKIP"


def staff_token(sid):
    return jwt.encode({"sub": sid, "phone": "9100000099", "tenant_id": TID,
                       "device_id": "", "type": "staff",
                       "exp": datetime.now(timezone.utc) + timedelta(days=1)},
                      be["JWT_SECRET"], algorithm="HS256")


async def main(mode):
    mc = AsyncIOMotorClient(be["MONGO_URL"])
    db = mc[be["DB_NAME"]]
    if mode == "tokens":
        print(json.dumps({"skip_staff_token": staff_token(SKIP_STAFF),
                          "skip_staff_id": SKIP_STAFF}))
        mc.close()
        return
    if mode == "cleanup":
        for coll, q in (
            (db.field_staff, {"id": {"$regex": f"^{PFX}-A-"}}),
            (db.staff_tracking, {"staff_id": {"$regex": f"^{PFX}-A-"}}),
            (db.attendance, {"staff_id": {"$regex": f"^{PFX}-A-"}}),
            (db.tasks, {"id": {"$regex": f"^{PFX}-T-"}}),
            (db.service_requests, {"id": {"$regex": f"^{PFX}-SR-"}}),
        ):
            r = await coll.delete_many(q)
            print("deleted", r.deleted_count)
        mc.close()
        return

    now = datetime.now(timezone.utc)
    today = date.today().isoformat()
    for sid, name, off in AGENTS + [(SKIP_STAFF, "TEST185 Skipper", 0.011)]:
        await db.field_staff.replace_one({"id": sid}, {
            "id": sid, "tenant_id": TID, "name": name,
            "phone": "91000009" + sid[-2:].replace("-", "0"),
            "status": "active", "role": "field_staff",
        }, upsert=True)
        await db.staff_tracking.replace_one({"staff_id": sid}, {
            "staff_id": sid, "tenant_id": TID,
            "latitude": LAT + off, "longitude": LNG + off,
            "updated_at": (now - timedelta(minutes=2)).isoformat(),
        }, upsert=True)

    # on_task
    await db.tasks.replace_one({"id": f"{PFX}-T-ONTASK"}, {
        "id": f"{PFX}-T-ONTASK", "tenant_id": TID,
        "assigned_staff_id": f"{PFX}-A-TASK", "customer_id": CUST_GPS,
        "date": today, "status": "in_progress", "sequence": 1,
        "sr_detached_at": None, "created_at": now.isoformat(),
    }, upsert=True)
    # on_break
    await db.attendance.replace_one({"id": f"{PFX}-ATT-BREAK"}, {
        "id": f"{PFX}-ATT-BREAK", "tenant_id": TID,
        "staff_id": f"{PFX}-A-BREAK", "date": today,
        "start_at": (now - timedelta(hours=3)).isoformat(),
        "break_events": [{"start": (now - timedelta(minutes=12)).isoformat(),
                          "end": None}],
    }, upsert=True)
    # off_duty
    await db.attendance.replace_one({"id": f"{PFX}-ATT-OFF"}, {
        "id": f"{PFX}-ATT-OFF", "tenant_id": TID,
        "staff_id": f"{PFX}-A-OFF", "date": today,
        "start_at": (now - timedelta(hours=6)).isoformat(),
        "end_at": (now - timedelta(minutes=20)).isoformat(),
        "break_events": [],
    }, upsert=True)

    # SR for ops inbox (dated today, customer with GPS) + quick-assign target
    for tag in ("INBOX", "ASSIGN"):
        sid = f"{PFX}-SR-{tag}"
        await db.service_requests.replace_one({"id": sid}, {
            "id": sid, "request_no": sid, "tenant_id": TID,
            "source": "customer_app", "customer_id": CUST_GPS,
            "customer_name": "TEST185 Customer", "customer_phone": "9111100000",
            "service_category": "TEST185", "description": "iter185 fe seed",
            "priority": "NORMAL", "status": "NEW",
            "preferred_date": today, "preferred_slot": "AM",
            "created_at": now.isoformat(), "deleted_at": None,
        }, upsert=True)

    # Skip-flow tasks for the field staff app (3 pending today)
    for i, tag in enumerate(("SK1", "SK2", "SK3")):
        srid = f"{PFX}-SR-{tag}"
        await db.service_requests.replace_one({"id": srid}, {
            "id": srid, "request_no": srid, "tenant_id": TID,
            "source": "customer_app", "customer_id": CUST_GPS,
            "customer_name": "TEST185 Customer", "customer_phone": "9111100000",
            "service_category": "TEST185", "description": "iter185 skip seed",
            "priority": "NORMAL", "status": "SCHEDULED", "scheduled_date": today,
            "created_at": now.isoformat(), "deleted_at": None,
        }, upsert=True)
        await db.tasks.replace_one({"id": f"{PFX}-T-{tag}"}, {
            "id": f"{PFX}-T-{tag}", "tenant_id": TID,
            "assigned_staff_id": SKIP_STAFF, "customer_id": CUST_GPS,
            "service_request_id": srid, "date": today, "status": "pending",
            "sequence": 10 + i, "sr_detached_at": None,
            "created_at": now.isoformat(),
        }, upsert=True)
    print(json.dumps({"seeded": True, "skip_staff_token": staff_token(SKIP_STAFF),
                      "skip_staff_id": SKIP_STAFF}))
    mc.close()


asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "seed"))
