"""Iter196 FE chime driver: purge TEST196-FE* SRs, then insert a NEW
uniquely-id'd today-dated customer_app SR every 20s so a browser poll
that started at any time still observes a genuinely new id.
Usage: python iter196_fe_driver.py run [rounds] | cleanup
"""
import sys
import time
from datetime import date, datetime, timezone

from dotenv import dotenv_values
from pymongo import MongoClient

be = dotenv_values("/app/backend/.env")
TID = "tenant_rescigo_default"
CUST_ID = "8769131f-db26-4a8c-b8e3-564634ef5e17"

mc = MongoClient(be["MONGO_URL"])
db = mc[be["DB_NAME"]]
mode = sys.argv[1] if len(sys.argv) > 1 else "run"

if mode == "cleanup":
    print("deleted", db.service_requests.delete_many(
        {"id": {"$regex": "^TEST196-FE"}}).deleted_count)
else:
    rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 5
    db.service_requests.delete_many({"id": {"$regex": "^TEST196-FE"}})
    print("purged", flush=True)
    for i in range(rounds):
        time.sleep(20)
        sid = f"TEST196-FE-{int(time.time())}"
        db.service_requests.insert_one({
            "id": sid, "request_no": sid, "tenant_id": TID,
            "source": "customer_app", "customer_id": CUST_ID,
            "customer_name": "TEST196 Chime Customer",
            "customer_phone": "9111196001", "service_category": "TEST196",
            "description": "iter196 chime seed", "priority": "HIGH",
            "status": "NEW", "deleted_at": None,
            "preferred_date": date.today().isoformat(),
            "preferred_slot": "AM",
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        print("added", sid, datetime.now(timezone.utc).isoformat(), flush=True)
mc.close()
