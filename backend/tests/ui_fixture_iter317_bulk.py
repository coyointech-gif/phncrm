# Iter 317 — seed/cleanup TEST_ SRs for Map & route UI bulk-action test. Usage: python ui_fixture_iter317_bulk.py seed|clean
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
T = "tenant_rescigo_default"
STATE = "/tmp/iter317_ui.json"
today = (datetime.now(timezone.utc) + timedelta(hours=5.5)).date().isoformat()


def seed():
    cust = [str(uuid.uuid4()) for _ in range(3)]
    locs = [(10.5200, 76.2100), (10.5250, 76.2150), (10.6500, 76.4000)]  # 3rd ~22 km away
    for i, (c, (la, ln)) in enumerate(zip(cust, locs)):
        db.customers.insert_one({"id": c, "tenant_id": T, "name": f"TEST_UIBulk Cust {i}", "phone": f"900009920{i}",
                                 "code": f"TESTUIB{i}", "latitude": la, "longitude": ln,
                                 "location": {"lat": la, "lng": ln}})
    staff = str(uuid.uuid4())
    db.field_staff.insert_one({"id": staff, "tenant_id": T, "name": "TEST_UIBulk Staff", "phone": "9000099300",
                               "status": "active", "role": "field_staff", "is_test": True,
                               "created_at": datetime.now(timezone.utc).isoformat()})
    srs = []
    spec = [(0, "NEW", "admin"), (1, "NEW", "admin"), (2, "NEW", "customer_app"), (1, "SCHEDULED", "admin")]
    for i, (ci, st, src) in enumerate(spec):
        rid = str(uuid.uuid4())
        srs.append(rid)
        db.service_requests.insert_one({
            "id": rid, "tenant_id": T, "request_no": f"TEST_UIB{i}", "customer_id": cust[ci],
            "customer_name": f"TEST_UIBulk Cust {ci}", "customer_phone": f"900009920{ci}",
            "status": st, "source": src, "service_category": "D-BMW", "priority": "NORMAL",
            "preferred_date": today, "scheduled_date": today if st == "SCHEDULED" else None,
            "deleted_at": None, "created_at": datetime.now(timezone.utc).isoformat()})
    json.dump({"cust": cust, "staff": staff, "srs": srs, "today": today}, open(STATE, "w"))
    print(json.dumps({"staff": staff, "srs": srs, "today": today}))


def clean():
    s = json.load(open(STATE))
    ids = s["srs"]
    for coll in ("tasks", "customer_popups", "notifications", "sr_reschedule_history", "sr_reassign_history"):
        db[coll].delete_many({"service_request_id": {"$in": ids}})
    db.sr_route_plans.delete_many({"tenant_id": T, "staff_id": s["staff"]})
    db.service_requests.delete_many({"id": {"$in": ids}})
    db.field_staff.delete_one({"id": s["staff"]})
    db.customers.delete_many({"id": {"$in": s["cust"]}})
    print("cleaned")


if __name__ == "__main__":
    {"seed": seed, "clean": clean, "show": lambda: print([db.service_requests.find_one({"id": i}, {"_id": 0, "request_no": 1, "status": 1, "scheduled_date": 1, "assigned_staff_id": 1, "scheduled_slot": 1}) for i in json.load(open(STATE))["srs"]])}[sys.argv[1]]()
