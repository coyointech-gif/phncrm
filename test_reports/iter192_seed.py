"""Iter 192 seed — duty roster export / reassign / skip analytics.

Usage:  python iter192_seed.py seed | cleanup
Prefix: TEST192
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
PFX = "TEST192"
DAY = "2026-07-15"            # roster/export/reassign day (no live tasks)
EMPTY_DAY = "2026-07-19"
SKIP_FROM = "2026-07-10"      # dedicated skip-analytics window
SKIP_TO = "2026-07-14"
NOW = datetime.now(timezone.utc).isoformat()


def _clean():
    for coll in ("tasks", "customers", "field_staff", "packages",
                 "service_requests", "audit_logs", "audit"):
        try:
            db[coll].delete_many({"id": {"$regex": f"^{PFX}"}})
        except Exception:
            pass
    db.tasks.delete_many({"tenant_id": TID,
                          "date": {"$in": [DAY, EMPTY_DAY, SKIP_FROM,
                                           "2026-07-11", "2026-07-12",
                                           SKIP_TO]}})


def seed():
    _clean()
    pkg = {"id": f"{PFX}-PKG1", "tenant_id": TID, "name": "TEST192 Bio Weekly",
           "status": "active", "created_at": NOW}
    db.packages.insert_one(pkg)

    staff = [
        {"id": f"{PFX}-FS-Z", "tenant_id": TID, "name": "TEST192 Zulu Staff",
         "phone": "9199200001", "code": "Z192", "status": "active",
         "employment_status": "active", "created_at": NOW},
        {"id": f"{PFX}-FS-B", "tenant_id": TID, "name": "TEST192 Bravo Staff",
         "phone": "9199200002", "code": "B192", "status": "active",
         "employment_status": "active", "created_at": NOW},
        {"id": f"{PFX}-FS-C", "tenant_id": TID, "name": "TEST192 Charlie Staff",
         "phone": "9199200003", "code": "C192", "status": "active",
         "employment_status": "active", "created_at": NOW},
    ]
    db.field_staff.insert_many(staff)

    custs = []
    for i, nm in enumerate(["TEST192 Cust Alpha", "TEST192 Cust Beta",
                            "TEST192 Cust Gamma", "TEST192 Cust Delta"], start=1):
        custs.append({
            "id": f"{PFX}-CUST-{i}", "tenant_id": TID, "name": nm,
            "phone": f"919930000{i}", "status": "approved",
            "approval_status": "approved",
            "package_id": pkg["id"], "package_name": pkg["name"],
            "created_at": NOW,
        })
    db.customers.insert_many(custs)

    sr = {"id": f"{PFX}-SR-1", "tenant_id": TID, "request_no": "SR-T192-001",
          "customer_id": f"{PFX}-CUST-1", "priority": "EMERGENCY",
          "package_id": pkg["id"], "package_name": pkg["name"],
          "scheduled_date": DAY, "status": "assigned",
          "assigned_staff_id": f"{PFX}-FS-Z",
          "assigned_staff_name": "TEST192 Zulu Staff", "created_at": NOW}
    db.service_requests.insert_one(sr)

    tasks = [
        # Zulu · pending · linked SR  -> happy-path reassign target
        {"id": f"{PFX}-TASK-Z1", "assigned_staff_id": f"{PFX}-FS-Z",
         "assigned_staff_name": "TEST192 Zulu Staff",
         "customer_id": f"{PFX}-CUST-1", "customer_name": "TEST192 Cust Alpha",
         "customer_phone": "9199300001", "sequence": 1, "status": "pending",
         "source": "assignment_route", "package_id": pkg["id"],
         "package_name": pkg["name"], "service_request_id": f"{PFX}-SR-1",
         "service_request_no": "SR-T192-001", "priority": "EMERGENCY",
         "vehicle_no": "KL-07-QA-192"},
        # Zulu · completed -> terminal state 400
        {"id": f"{PFX}-TASK-Z2", "assigned_staff_id": f"{PFX}-FS-Z",
         "assigned_staff_name": "TEST192 Zulu Staff",
         "customer_id": f"{PFX}-CUST-2", "customer_name": "TEST192 Cust Beta",
         "customer_phone": "9199300002", "sequence": 2, "status": "completed",
         "source": "manual", "package_id": pkg["id"],
         "package_name": pkg["name"], "service_request_no": "SR-T192-002",
         "priority": "HIGH", "start_time": f"{DAY}T04:00:00+00:00",
         "end_time": f"{DAY}T04:30:00+00:00"},
        # Zulu · pending · Gamma -> 409 when reassigned to Bravo
        {"id": f"{PFX}-TASK-Z3", "assigned_staff_id": f"{PFX}-FS-Z",
         "assigned_staff_name": "TEST192 Zulu Staff",
         "customer_id": f"{PFX}-CUST-3", "customer_name": "TEST192 Cust Gamma",
         "customer_phone": "9199300003", "sequence": 3, "status": "pending",
         "source": "manual", "package_id": pkg["id"],
         "package_name": pkg["name"], "service_request_no": "SR-T192-003",
         "priority": "NORMAL"},
        # Bravo · in_progress · Gamma (the same-day duplicate owner)
        {"id": f"{PFX}-TASK-B1", "assigned_staff_id": f"{PFX}-FS-B",
         "assigned_staff_name": "TEST192 Bravo Staff",
         "customer_id": f"{PFX}-CUST-3", "customer_name": "TEST192 Cust Gamma",
         "customer_phone": "9199300003", "sequence": 1, "status": "in_progress",
         "source": "customer_app", "package_id": pkg["id"],
         "package_name": pkg["name"], "service_request_no": "SR-T192-004",
         "priority": "NORMAL", "start_time": f"{DAY}T05:00:00+00:00"},
    ]
    for t in tasks:
        t.update({"tenant_id": TID, "date": DAY, "created_at": NOW})
    db.tasks.insert_many(tasks)

    # ── skip analytics window: Alpha skipped 3x (3 reasons), Beta 1x
    skips = [
        {"id": f"{PFX}-SKIP-1", "date": SKIP_FROM, "skip_reason": "gate_closed",
         "customer_id": f"{PFX}-CUST-1", "customer_name": "TEST192 Cust Alpha",
         "assigned_staff_id": f"{PFX}-FS-Z",
         "assigned_staff_name": "TEST192 Zulu Staff",
         "skipped_at": f"{SKIP_FROM}T05:00:00+00:00"},
        {"id": f"{PFX}-SKIP-2", "date": "2026-07-11", "skip_reason": "no_customer",
         "customer_id": f"{PFX}-CUST-1", "customer_name": "TEST192 Cust Alpha",
         "assigned_staff_id": f"{PFX}-FS-Z",
         "assigned_staff_name": "TEST192 Zulu Staff",
         "skipped_at": "2026-07-11T05:00:00+00:00"},
        {"id": f"{PFX}-SKIP-3", "date": "2026-07-12", "skip_reason": "gate_closed",
         "customer_id": f"{PFX}-CUST-1", "customer_name": "TEST192 Cust Alpha",
         "assigned_staff_id": f"{PFX}-FS-B",
         "assigned_staff_name": "TEST192 Bravo Staff",
         "skipped_at": "2026-07-12T05:00:00+00:00"},
        {"id": f"{PFX}-SKIP-4", "date": SKIP_TO, "skip_reason": "wrong_address",
         "customer_id": f"{PFX}-CUST-2", "customer_name": "TEST192 Cust Beta",
         "assigned_staff_id": f"{PFX}-FS-Z",
         "assigned_staff_name": "TEST192 Zulu Staff",
         "skipped_at": f"{SKIP_TO}T06:00:00+00:00"},
    ]
    for t in skips:
        t.update({"tenant_id": TID, "status": "skipped", "created_at": NOW,
                  "sequence": 1, "source": "assignment_route"})
    db.tasks.insert_many(skips)

    return {"day": DAY, "empty_day": EMPTY_DAY, "skip_from": SKIP_FROM,
            "skip_to": SKIP_TO, "pkg": pkg["id"],
            "staff_z": f"{PFX}-FS-Z", "staff_b": f"{PFX}-FS-B",
            "staff_c": f"{PFX}-FS-C",
            "cust_ids": [c["id"] for c in custs]}


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "seed"
    if mode == "seed":
        print(json.dumps(seed()))
    else:
        _clean()
        print(json.dumps({"cleaned": True}))
