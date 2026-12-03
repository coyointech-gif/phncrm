# Iter 317 — Map & route bulk actions (schedule/reschedule/assign/reassign) + sr-inbox source param
import os
import uuid
from datetime import date, timedelta

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
TOKEN = open("/app/memory/.tok").read().strip()
H = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}
TID = "tenant_rescigo_default"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
URL = f"{BASE_URL}/api/operations/sr-route/bulk-action"
D1 = (date.today() + timedelta(days=3)).isoformat()
D2 = (date.today() + timedelta(days=5)).isoformat()


def nid():
    return str(uuid.uuid4())


@pytest.fixture(scope="module")
def seed():
    """TEST_ customer, 2 TEST_ field staff and TEST_ SRs inserted directly; deleted by id afterwards."""
    cid = nid()
    staff = [nid(), nid()]
    mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": "TEST_Bulk Cust", "phone": "9000099001",
                              "code": "TESTBULK1", "latitude": 12.97, "longitude": 77.59})
    for i, s in enumerate(staff):
        mdb.field_staff.insert_one({"id": s, "tenant_id": TID, "name": f"TEST_Bulk Staff {i}",
                                    "phone": f"900009910{i}", "status": "active", "role": "field_staff",
                                    "is_test": True})
    srs = {}

    def sr(key, status, **kw):
        rid = nid()
        srs[key] = rid
        mdb.service_requests.insert_one({
            "id": rid, "tenant_id": TID, "request_no": f"TEST_{key}", "customer_id": cid,
            "customer_name": "TEST_Bulk Cust", "customer_phone": "9000099001", "status": status,
            "source": kw.pop("source", "admin"), "service_category": "D-BMW", "priority": "NORMAL",
            "preferred_date": None, "scheduled_date": None, "deleted_at": None,
            "latitude": 12.97, "longitude": 77.59, "created_at": "2026-12-01T00:00:00+00:00", **kw})
    for k in ("n1", "n2", "n3", "n4"):
        sr(k, "NEW")
    sr("s1", "SCHEDULED", scheduled_date=D1, assigned_staff_id=staff[0], assigned_staff_name="TEST_Bulk Staff 0")
    sr("s2", "SCHEDULED", scheduled_date=D1, assigned_staff_id=staff[0], assigned_staff_name="TEST_Bulk Staff 0")
    sr("done", "COMPLETED")
    sr("canc", "CANCELLED")
    sr("cust", "NEW", source="customer_app")
    yield {"cid": cid, "staff": staff, "srs": srs}
    ids = list(srs.values())
    mdb.tasks.delete_many({"tenant_id": TID, "service_request_id": {"$in": ids}})
    mdb.customer_popups.delete_many({"service_request_id": {"$in": ids}})
    mdb.notifications.delete_many({"service_request_id": {"$in": ids}})
    mdb.sr_reschedule_history.delete_many({"service_request_id": {"$in": ids}})
    mdb.sr_reassign_history.delete_many({"service_request_id": {"$in": ids}})
    mdb.sr_route_plans.delete_many({"tenant_id": TID, "staff_id": {"$in": staff}})
    mdb.service_requests.delete_many({"id": {"$in": ids}})
    mdb.field_staff.delete_many({"id": {"$in": staff}})
    mdb.customers.delete_one({"id": cid})


def post(body):
    return requests.post(URL, json=body, headers=H, timeout=60)


def get_sr(rid):
    return mdb.service_requests.find_one({"id": rid}, {"_id": 0})


# ---- validation ----
class TestValidation:
    def test_missing_date(self, seed):
        r = post({"action": "schedule", "sr_ids": [seed["srs"]["n1"]]})
        assert r.status_code == 400 and "date" in r.json()["detail"].lower()

    def test_assign_missing_staff(self, seed):
        r = post({"action": "assign", "sr_ids": [seed["srs"]["n1"]], "date": D1})
        assert r.status_code == 400 and "staff" in r.json()["detail"].lower()

    def test_reschedule_missing_reason(self, seed):
        r = post({"action": "reschedule", "sr_ids": [seed["srs"]["s1"]], "date": D2, "reason": "x"})
        assert r.status_code == 400 and "reason" in r.json()["detail"].lower()

    def test_reassign_missing_reason(self, seed):
        r = post({"action": "reassign", "sr_ids": [seed["srs"]["s1"]], "staff_id": seed["staff"][1]})
        assert r.status_code == 400

    def test_bad_action(self, seed):
        r = post({"action": "nuke", "sr_ids": [seed["srs"]["n1"]], "date": D1})
        assert r.status_code == 422

    def test_empty_ids(self, seed):
        assert post({"action": "schedule", "sr_ids": [], "date": D1}).status_code == 422


# ---- mutations (ordered) ----
class TestFlow:
    def test_schedule_skips(self, seed):
        s = seed["srs"]
        r = post({"action": "schedule", "date": D1, "slot": "09:00-12:00",
                  "sr_ids": [s["n1"], s["s1"], s["done"], s["canc"], "nope-" + nid()]})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["ok_count"] == 1
        reasons = {x["id"]: x["reason"] for x in d["skipped"]}
        assert "already scheduled" in reasons[s["s1"]]
        assert reasons[s["done"]] == "completed"
        assert reasons[s["canc"]] == "cancelled"
        assert any(v == "not found" for v in reasons.values())
        sr = get_sr(s["n1"])
        assert sr["status"] == "SCHEDULED" and sr["scheduled_date"] == D1 and sr["scheduled_slot"] == "09:00-12:00"

    def test_reschedule(self, seed):
        s = seed["srs"]
        r = post({"action": "reschedule", "date": D2, "reason": "TEST_rain",
                  "sr_ids": [s["s2"], s["n2"], s["done"]]})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["ok_count"] == 1
        reasons = {x["id"]: x["reason"] for x in d["skipped"]}
        assert "not scheduled" in reasons[s["n2"]]
        assert reasons[s["done"]] == "completed"
        sr = get_sr(s["s2"])
        assert sr["scheduled_date"] == D2 and sr["status"] == "SCHEDULED"

    def test_assign_creates_tasks_in_order(self, seed):
        s, st = seed["srs"], seed["staff"]
        ids = [s["n4"], s["n3"], s["canc"]]
        r = post({"action": "assign", "date": D1, "staff_id": st[0], "sr_ids": ids,
                  "etas": ["10:00", "10:30", None]})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["ok_count"] == 2, d
        assert {x["id"]: x["reason"] for x in d["skipped"]}[s["canc"]] == "cancelled"
        for seq, rid in enumerate([s["n4"], s["n3"]], start=1):
            sr = get_sr(rid)
            assert sr["status"] == "SCHEDULED" and sr["assigned_staff_id"] == st[0] and sr["scheduled_date"] == D1
            t = mdb.tasks.find_one({"tenant_id": TID, "service_request_id": rid, "status": "pending"}, {"_id": 0})
            assert t and t["assigned_staff_id"] == st[0] and t["date"] == D1
            assert t["sequence"] == seq
            assert sr["route_seq"] == seq

    def test_reassign_same_staff_skipped(self, seed):
        s, st = seed["srs"], seed["staff"]
        r = post({"action": "reassign", "staff_id": st[0], "reason": "TEST_swap", "sr_ids": [s["n4"], s["n2"]]})
        assert r.status_code == 200
        d = r.json()
        reasons = {x["id"]: x["reason"] for x in d["skipped"]}
        assert d["ok_count"] == 0
        assert reasons[s["n4"]] == "already assigned to this staff"
        assert "not scheduled" in reasons[s["n2"]]

    def test_reassign_moves_task_and_date(self, seed):
        s, st = seed["srs"], seed["staff"]
        r = post({"action": "reassign", "staff_id": st[1], "reason": "TEST_swap", "date": D2, "sr_ids": [s["n4"]]})
        assert r.status_code == 200 and r.json()["ok_count"] == 1, r.text
        sr = get_sr(s["n4"])
        assert sr["assigned_staff_id"] == st[1] and sr["scheduled_date"] == D2
        t = mdb.tasks.find_one({"tenant_id": TID, "service_request_id": s["n4"], "status": "pending"}, {"_id": 0})
        assert t["assigned_staff_id"] == st[1] and t["date"] == D2

    def test_reassign_without_existing_task_creates_task(self, seed):
        """n1 was scheduled with no staff (no task); reassign should leave a task for the field staff app."""
        s, st = seed["srs"], seed["staff"]
        r = post({"action": "reassign", "staff_id": st[1], "reason": "TEST_swap", "sr_ids": [s["n1"]]})
        assert r.status_code == 200 and r.json()["ok_count"] == 1
        assert get_sr(s["n1"])["assigned_staff_id"] == st[1]
        n = mdb.tasks.count_documents({"tenant_id": TID, "service_request_id": s["n1"],
                                       "assigned_staff_id": st[1]})
        assert n == 1, f"Expected exactly 1 task for new staff, got {n}"
        t = mdb.tasks.find_one({"tenant_id": TID, "service_request_id": s["n1"]}, {"_id": 0})
        sr = get_sr(s["n1"])
        assert sr.get("task_id") == t["id"], "service_requests.task_id not set to created task"
        assert t["status"] == "pending" and t["date"] == sr.get("scheduled_date")
        # Reassign again -> must move the task, not create a second one
        r = post({"action": "reassign", "staff_id": st[0], "reason": "TEST_swap2", "sr_ids": [s["n1"]]})
        assert r.status_code == 200 and r.json()["ok_count"] == 1, r.text
        tasks = list(mdb.tasks.find({"tenant_id": TID, "service_request_id": s["n1"],
                                     "status": {"$in": ["pending", "in_progress"]}}, {"_id": 0}))
        assert len(tasks) == 1 and tasks[0]["assigned_staff_id"] == st[0], tasks

    def test_assign_scheduled_sr_reschedules_to_new_staff(self, seed):
        s, st = seed["srs"], seed["staff"]
        r = post({"action": "assign", "date": D2, "staff_id": st[1], "sr_ids": [s["s1"]]})
        assert r.status_code == 200 and r.json()["ok_count"] == 1, r.text
        sr = get_sr(s["s1"])
        assert sr["assigned_staff_id"] == st[1] and sr["scheduled_date"] == D2
        assert mdb.tasks.count_documents({"tenant_id": TID, "service_request_id": s["s1"],
                                          "assigned_staff_id": st[1], "status": "pending"}) == 1


# ---- sr-inbox source param ----
class TestInboxSource:
    def _ids(self, src):
        r = requests.get(f"{BASE_URL}/api/operations/sr-inbox", headers=H, timeout=90,
                         params={"lite": "true", "include_completed": "false", "source": src})
        assert r.status_code == 200, r.text
        rows = [x for d in r.json()["days"] for x in d.get("requests", [])]
        return rows

    def test_sources(self, seed):
        s = seed["srs"]
        cust = self._ids("customer")
        staff = self._ids("staff")
        allr = self._ids("all")
        assert all(x.get("source") == "customer_app" for x in cust if "source" in x)
        assert all(x.get("source") != "customer_app" for x in staff)
        ci, si, ai = {x["id"] for x in cust}, {x["id"] for x in staff}, {x["id"] for x in allr}
        assert s["cust"] in ci and s["cust"] not in si and s["cust"] in ai
        assert s["n2"] in si and s["n2"] not in ci and s["n2"] in ai
        assert s["done"] not in ai and s["canc"] not in ai
        assert ci | si <= ai
