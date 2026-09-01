"""Iter 192 regression — a REAL staff-app skip (Iter 185 flow) must show
up in GET /api/operations/skip-analytics inside the default window.

Staff: 9447739059 (sam) / Rescigo@123  (see /app/memory/test_credentials.md)
"""
import json
import os
import subprocess
from datetime import datetime, timezone

import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

fe = dotenv_values("/app/frontend/.env")
be = dotenv_values("/app/backend/.env")
BASE = (os.environ.get("REACT_APP_BACKEND_URL")
        or fe.get("REACT_APP_BACKEND_URL")).rstrip("/") + "/api"
mdb = MongoClient(be["MONGO_URL"])[be["DB_NAME"]]
TID = "tenant_rescigo_default"
PFX = "TEST192B"
TODAY = datetime.now(timezone.utc).date().isoformat()
NOW = datetime.now(timezone.utc).isoformat()


@pytest.fixture(scope="module")
def staff_token():
    r = requests.post(f"{BASE}/mobile-auth/password-login", json={
        "identifier": "9447739059", "password": "Rescigo@123",
        "user_type": "staff", "device_id": "qa-iter192"}, timeout=60)
    if r.status_code != 200:
        pytest.fail(f"staff login failed {r.status_code} {r.text[:300]}")
    return r.json()["token"]


@pytest.fixture(scope="module")
def su_token():
    out = subprocess.run(["python", "/app/test_reports/iter179_seed.py", "token"],
                         capture_output=True, text=True, cwd="/app/test_reports")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)["token"]


@pytest.fixture(scope="module")
def live_task():
    staff = mdb.field_staff.find_one({"tenant_id": TID, "phone": "9447739059"},
                                     {"_id": 0, "id": 1, "name": 1})
    assert staff, "staff 9447739059 not found"
    cust = {"id": f"{PFX}-CUST", "tenant_id": TID,
            "name": "TEST192B Skip Customer", "phone": "9199299001",
            "status": "approved", "approval_status": "approved",
            "created_at": NOW}
    mdb.customers.delete_many({"id": cust["id"]})
    mdb.customers.insert_one(cust)
    task = {"id": f"{PFX}-TASK", "tenant_id": TID, "date": TODAY,
            "status": "pending", "sequence": 1, "source": "assignment_route",
            "assigned_staff_id": staff["id"],
            "assigned_staff_name": staff.get("name"),
            "customer_id": cust["id"], "customer_name": cust["name"],
            "customer_phone": cust["phone"], "created_at": NOW}
    mdb.tasks.delete_many({"id": task["id"]})
    mdb.tasks.insert_one(task)
    yield {"task_id": task["id"], "staff_id": staff["id"],
           "staff_name": staff.get("name"), "customer_id": cust["id"]}
    mdb.tasks.delete_many({"id": task["id"]})
    mdb.customers.delete_many({"id": cust["id"]})


def test_staff_skip_surfaces_in_skip_analytics(staff_token, su_token, live_task):
    # 1) staff app skips the task (later_service keeps status='skipped')
    r = requests.post(
        f"{BASE}/staff-app/tasks/{live_task['task_id']}/skip",
        json={"reason": "later_service", "notes": "TEST192B qa"},
        headers={"Authorization": f"Bearer {staff_token}"}, timeout=60)
    assert r.status_code == 200, f"{r.status_code} {r.text[:300]}"
    t = mdb.tasks.find_one({"id": live_task["task_id"]}, {"_id": 0})
    assert t["status"] == "skipped"
    assert t["skip_reason"] == "later_service"

    # 2) it must appear in the default (last 7 days) analytics window
    a = requests.get(f"{BASE}/operations/skip-analytics",
                     headers={"Authorization": f"Bearer {su_token}"},
                     timeout=60)
    assert a.status_code == 200, a.text[:200]
    d = a.json()
    assert d["date_from"] <= TODAY <= d["date_to"]
    assert d["total_skips"] >= 1
    assert any(x["reason"] == "later_service" and x["count"] >= 1
               for x in d["reasons"]), d["reasons"]
    assert any(s["field_staff_id"] == live_task["staff_id"]
               for s in d["top_staff"]), d["top_staff"]
