"""Iter196 FE seed: insert / remove a fresh today-dated customer_app SR
so the GlobalSrChime poll sees a genuinely NEW id.
Usage: python iter196_fe_seed.py add|cleanup
"""
import sys
from datetime import date, datetime, timezone

from dotenv import dotenv_values
from pymongo import MongoClient

be = dotenv_values("/app/backend/.env")
TID = "tenant_rescigo_default"
CUST_ID = "8769131f-db26-4a8c-b8e3-564634ef5e17"
SR_ID = "TEST196-FE-NEW"

mc = MongoClient(be["MONGO_URL"])
db = mc[be["DB_NAME"]]
mode = sys.argv[1] if len(sys.argv) > 1 else "add"
if mode == "cleanup":
    print("deleted", db.service_requests.delete_many(
        {"id": {"$regex": "^TEST196-FE"}}).deleted_count)
else:
    doc = {
        "id": SR_ID, "request_no": SR_ID, "tenant_id": TID,
        "source": "customer_app", "customer_id": CUST_ID,
        "customer_name": "TEST196 Chime Customer",
        "customer_phone": "9111196001", "service_category": "TEST196",
        "description": "iter196 chime seed", "priority": "HIGH",
        "status": "NEW", "deleted_at": None,
        "preferred_date": date.today().isoformat(), "preferred_slot": "AM",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    db.service_requests.replace_one({"id": SR_ID}, doc, upsert=True)
    print("added", SR_ID, datetime.now(timezone.utc).isoformat())
mc.close()
