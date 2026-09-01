"""Iter 191 seed — duty roster + build-route duplicate guard.

Usage:  python iter191_seed.py seed | cleanup
Prefix: TEST191
"""
import json
import os
import sys
from datetime import datetime, timezone

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TID = "tenant_rescigo_default"
PFX = "TEST191"
DAY = "2026-07-15"          # dedicated roster date (no other tasks)
NOW = datetime.now(timezone.utc).isoformat()


def _clean():
    for coll in ("tasks", "customers", "field_staff", "vehicles",
                 "packages", "service_requests"):
        db[coll].delete_many({"id": {"$regex": f"^{PFX}"}})
    db.tasks.delete_many({"tenant_id": TID, "date": DAY})
    db.service_requests.delete_many({"tenant_id": TID,
                                     "scheduled_date": DAY,
                                     "source": "assignment_route"})


def seed():
    _clean()
    pkg = {"id": f"{PFX}-PKG1", "tenant_id": TID, "name": "TEST191 Bio Weekly",
           "status": "active", "created_at": NOW}
    pkg2 = {"id": f"{PFX}-PKG2", "tenant_id": TID, "name": "TEST191 Sanitary",
            "status": "active", "created_at": NOW}
    db.packages.insert_many([pkg, pkg2])

    veh = {"id": f"{PFX}-VEH", "tenant_id": TID, "vehicle_no": "KL-07-QA-191",
           "status": "active", "created_at": NOW}
    db.vehicles.insert_one(veh)

    # Two staff — names chosen so ASC sort is Bravo then Zulu inverse of insert
    staff = [
        {"id": f"{PFX}-FS-Z", "tenant_id": TID, "name": "TEST191 Zulu Staff",
         "phone": "9199100001", "code": "Z191", "status": "active",
         "employment_status": "active", "created_at": NOW},
        {"id": f"{PFX}-FS-B", "tenant_id": TID, "name": "TEST191 Bravo Staff",
         "phone": "9199100002", "code": "B191", "status": "active",
         "employment_status": "active", "created_at": NOW},
    ]
    db.field_staff.insert_many(staff)

    custs = []
    for i, (nm, lat, lng) in enumerate([
            ("TEST191 Cust Alpha", 10.01, 76.31),
            ("TEST191 Cust Beta", 10.02, 76.32),
            ("TEST191 Cust Gamma", 10.03, 76.33),
            ("TEST191 Cust Delta", 10.04, 76.34)], start=1):
        custs.append({
            "id": f"{PFX}-CUST-{i}", "tenant_id": TID, "name": nm,
            "phone": f"919920000{i}", "status": "approved",
            "approval_status": "approved",
            "package_id": pkg["id"], "package_name": pkg["name"],
            "latitude": lat, "longitude": lng,
            "created_at": NOW,
        })
    db.customers.insert_many(custs)

    tasks = [
        # Zulu staff — 2 tasks, inserted out of sequence order
        {"id": f"{PFX}-TASK-Z2", "assigned_staff_id": f"{PFX}-FS-Z",
         "customer_id": f"{PFX}-CUST-2", "customer_name": "TEST191 Cust Beta",
         "customer_phone": "9199200002", "sequence": 2, "status": "completed",
         "source": "manual", "package_id": pkg2["id"],
         "package_name": pkg2["name"], "sr_request_no": "SR-T191-002",
         "sr_priority": "HIGH", "assigned_vehicle_no": "KL-07-QA-191",
         "start_time": "2026-07-15T04:00:00+00:00",
         "end_time": "2026-07-15T04:30:00+00:00"},
        {"id": f"{PFX}-TASK-Z1", "assigned_staff_id": f"{PFX}-FS-Z",
         "customer_id": f"{PFX}-CUST-1", "customer_name": "TEST191 Cust Alpha",
         "customer_phone": "9199200001", "sequence": 1, "status": "pending",
         "source": "assignment_route", "package_id": pkg["id"],
         "package_name": pkg["name"], "sr_request_no": "SR-T191-001",
         "sr_priority": "EMERGENCY", "assigned_vehicle_no": "KL-07-QA-191"},
        # Bravo staff — 1 in_progress task
        {"id": f"{PFX}-TASK-B1", "assigned_staff_id": f"{PFX}-FS-B",
         "customer_id": f"{PFX}-CUST-3", "customer_name": "TEST191 Cust Gamma",
         "customer_phone": "9199200003", "sequence": 1, "status": "in_progress",
         "source": "customer_app", "package_id": pkg["id"],
         "package_name": pkg["name"], "sr_request_no": "SR-T191-003",
         "sr_priority": "NORMAL", "assigned_vehicle_no": "KL-07-QA-191",
         "start_time": "2026-07-15T05:00:00+00:00"},
        # must be EXCLUDED — cancelled
        {"id": f"{PFX}-TASK-CANC", "assigned_staff_id": f"{PFX}-FS-B",
         "customer_id": f"{PFX}-CUST-4", "customer_name": "TEST191 Cust Delta",
         "sequence": 9, "status": "cancelled", "source": "manual"},
        # must be EXCLUDED — unassigned
        {"id": f"{PFX}-TASK-UNASSIGNED", "assigned_staff_id": None,
         "customer_id": f"{PFX}-CUST-4", "customer_name": "TEST191 Cust Delta",
         "sequence": 8, "status": "pending", "source": "manual"},
    ]
    for t in tasks:
        t.update({"tenant_id": TID, "date": DAY, "created_at": NOW})
    db.tasks.insert_many(tasks)
    return {"day": DAY, "empty_day": "2026-07-19", "pkg": pkg["id"],
            "pkg2": pkg2["id"], "staff_z": f"{PFX}-FS-Z",
            "staff_b": f"{PFX}-FS-B", "vehicle": veh["id"],
            "cust_ids": [c["id"] for c in custs]}


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "seed"
    if mode == "seed":
        print(json.dumps(seed()))
    else:
        _clean()
        print(json.dumps({"cleaned": True}))
