"""Iter 191 — GET /api/operations/assignments/duty-roster
and POST /api/operations/assignments/build-route duplicate-task guard.

Seed: python /app/test_reports/iter191_seed.py seed
"""
import json
import os
import subprocess

import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

fe = dotenv_values("/app/frontend/.env")
be = dotenv_values("/app/backend/.env")
BASE = (os.environ.get("REACT_APP_BACKEND_URL")
        or fe.get("REACT_APP_BACKEND_URL"))
if not BASE:
    raise RuntimeError("REACT_APP_BACKEND_URL missing")
BASE = BASE.rstrip("/") + "/api"

SEED = "/app/test_reports/iter191_seed.py"
PFX = "TEST191"
mdb = MongoClient(be["MONGO_URL"])[be["DB_NAME"]]


@pytest.fixture(scope="session")
def seeded():
    out = subprocess.run(["python", SEED, "seed"], capture_output=True,
                         text=True, cwd="/app/test_reports")
    assert out.returncode == 0, out.stderr
    data = json.loads(out.stdout)
    yield data
    subprocess.run(["python", SEED, "cleanup"], capture_output=True,
                   text=True, cwd="/app/test_reports")


@pytest.fixture(scope="session")
def su_token():
    out = subprocess.run(
        ["python", "/app/test_reports/iter179_seed.py", "token"],
        capture_output=True, text=True, cwd="/app/test_reports")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)["token"]


@pytest.fixture(scope="session")
def client(su_token):
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {su_token}"})
    return s


def _roster(client, day):
    r = client.get(f"{BASE}/operations/assignments/duty-roster",
                   params={"date": day}, timeout=60)
    assert r.status_code == 200, f"{r.status_code} {r.text[:300]}"
    return r.json()


# ── duty-roster read model ───────────────────────────────────────
class TestDutyRoster:
    def test_shape_and_counts(self, seeded, client):
        d = _roster(client, seeded["day"])
        assert set(["date", "count", "field_staff"]).issubset(d)
        assert d["date"] == seeded["day"]
        assert d["count"] == 3, d
        assert len(d["field_staff"]) == 2
        assert d["count"] == sum(len(g["tasks"]) for g in d["field_staff"])

    def test_staff_sorted_by_name_asc(self, seeded, client):
        d = _roster(client, seeded["day"])
        names = [g["field_staff_name"] for g in d["field_staff"]]
        assert names == sorted(names, key=str.lower), names
        assert names[0] == "TEST191 Bravo Staff"

    def test_tasks_sorted_by_sequence_and_fields(self, seeded, client):
        d = _roster(client, seeded["day"])
        z = [g for g in d["field_staff"]
             if g["field_staff_id"] == seeded["staff_z"]][0]
        assert z["field_staff_phone"] == "9199100001"
        assert z["field_staff_code"] == "Z191"
        assert [t["sequence"] for t in z["tasks"]] == [1, 2]
        t0 = z["tasks"][0]
        for k in ("task_id", "customer_id", "customer_name", "customer_phone",
                  "sr_id", "sr_request_no", "sr_priority", "package_id",
                  "package_name", "sequence", "status", "start_time",
                  "end_time", "source", "vehicle_no", "skip_reason"):
            assert k in t0, k
        assert t0["customer_name"] == "TEST191 Cust Alpha"
        assert t0["sr_request_no"] == "SR-T191-001"
        assert t0["sr_priority"] == "EMERGENCY"
        assert t0["package_name"] == "TEST191 Bio Weekly"
        assert t0["vehicle_no"] == "KL-07-QA-191"
        assert t0["source"] == "assignment_route"
        assert t0["status"] == "pending"
        t1 = z["tasks"][1]
        assert t1["status"] == "completed"
        assert t1["start_time"] and t1["end_time"]

    def test_counts_pills(self, seeded, client):
        d = _roster(client, seeded["day"])
        by_id = {g["field_staff_id"]: g for g in d["field_staff"]}
        assert by_id[seeded["staff_z"]]["counts"]["pending"] == 1
        assert by_id[seeded["staff_z"]]["counts"]["completed"] == 1
        assert by_id[seeded["staff_b"]]["counts"]["in_progress"] == 1
        for key in ("pending", "in_progress", "completed", "missed",
                    "skipped"):
            assert key in by_id[seeded["staff_b"]]["counts"]

    def test_cancelled_and_unassigned_excluded(self, seeded, client):
        d = _roster(client, seeded["day"])
        ids = [t["task_id"] for g in d["field_staff"] for t in g["tasks"]]
        assert f"{PFX}-TASK-CANC" not in ids
        assert f"{PFX}-TASK-UNASSIGNED" not in ids

    def test_empty_state(self, seeded, client):
        d = _roster(client, seeded["empty_day"])
        assert d["count"] == 0 and d["field_staff"] == []

    def test_no_mongo_object_id(self, seeded, client):
        r = client.get(f"{BASE}/operations/assignments/duty-roster",
                       params={"date": seeded["day"]}, timeout=60)
        assert '"_id"' not in r.text

    def test_default_date_is_today(self, seeded, client):
        from datetime import datetime, timezone
        r = client.get(f"{BASE}/operations/assignments/duty-roster",
                       timeout=60)
        assert r.status_code == 200
        assert r.json()["date"] == datetime.now(timezone.utc).date().isoformat()

    def test_auth_required(self, seeded):
        r = requests.get(f"{BASE}/operations/assignments/duty-roster",
                         params={"date": seeded["day"]}, timeout=60)
        assert r.status_code in (401, 403), r.status_code


# ── build-route duplicate guard ──────────────────────────────────
class TestBuildRouteDuplicateGuard:
    def _push(self, client, seeded, cust_ids, staff):
        body = {"field_staff_id": staff, "vehicle_id": seeded["vehicle"],
                "date": seeded["day"], "customer_ids": cust_ids,
                "create_service_requests": False,
                "start_lat": 10.0, "start_lng": 76.3}
        r = client.post(f"{BASE}/operations/assignments/build-route",
                        json=body, timeout=120)
        assert r.status_code == 200, f"{r.status_code} {r.text[:400]}"
        return r.json()

    def test_skips_customer_with_open_manual_task(self, seeded, client):
        # CUST-4 gets a fresh OPEN manual task on the same package + date
        mdb.tasks.delete_many({"id": f"{PFX}-TASK-MANUAL4"})
        mdb.tasks.insert_one({
            "id": f"{PFX}-TASK-MANUAL4", "tenant_id": "tenant_rescigo_default",
            "assigned_staff_id": seeded["staff_b"],
            "assigned_staff_name": "TEST191 Bravo Staff",
            "customer_id": f"{PFX}-CUST-4",
            "customer_name": "TEST191 Cust Delta",
            "date": seeded["day"], "status": "pending", "source": "manual",
            "package_id": seeded["pkg"], "sequence": 5,
        })
        before = mdb.tasks.count_documents(
            {"customer_id": f"{PFX}-CUST-4", "date": seeded["day"],
             "status": {"$nin": ["cancelled"]}})
        res = self._push(client, seeded, [f"{PFX}-CUST-4"], seeded["staff_z"])
        assert "skipped_duplicates" in res
        skipped = {s["customer_id"]: s for s in res["skipped_duplicates"]}
        assert f"{PFX}-CUST-4" in skipped, res
        s = skipped[f"{PFX}-CUST-4"]
        assert s["reason"] == "duplicate_task_same_package"
        assert s["existing_task_id"] == f"{PFX}-TASK-MANUAL4"
        assert s["existing_assigned"] == "TEST191 Bravo Staff"
        assert s["customer_name"] == "TEST191 Cust Delta"
        assert res["tasks_created"] == 0
        after = mdb.tasks.count_documents(
            {"customer_id": f"{PFX}-CUST-4", "date": seeded["day"],
             "status": {"$nin": ["cancelled"]}})
        assert after == before, "a duplicate task was created"

    def test_repush_of_route_task_refreshes_in_place(self, seeded, client):
        # CUST-1 already has an OPEN assignment_route task (seeded)
        res = self._push(client, seeded, [f"{PFX}-CUST-1"], seeded["staff_z"])
        assert [s for s in res["skipped_duplicates"]
                if s["customer_id"] == f"{PFX}-CUST-1"] == [], res
        assert res["tasks_created"] == 0, "re-push must update, not insert"
        rows = list(mdb.tasks.find(
            {"customer_id": f"{PFX}-CUST-1", "date": seeded["day"],
             "source": "assignment_route"}, {"_id": 0, "id": 1}))
        assert len(rows) == 1, rows
        assert rows[0]["id"] == f"{PFX}-TASK-Z1"

    def test_clean_customer_gets_new_task(self, seeded, client):
        mdb.tasks.delete_many({"customer_id": f"{PFX}-CUST-2",
                               "date": seeded["day"],
                               "source": "assignment_route"})
        # CUST-2 open manual task is on PKG2 -> should NOT block PKG1 push
        res = self._push(client, seeded, [f"{PFX}-CUST-2"], seeded["staff_b"])
        assert res["skipped_duplicates"] == [], res
        assert res["tasks_created"] == 1
        d = _roster(client, seeded["day"])
        b = [g for g in d["field_staff"]
             if g["field_staff_id"] == seeded["staff_b"]][0]
        assert any(t["customer_id"] == f"{PFX}-CUST-2" for t in b["tasks"])

    def test_completed_task_does_not_block(self, seeded, client):
        mdb.tasks.delete_many({"customer_id": f"{PFX}-CUST-3",
                               "date": seeded["day"]})
        mdb.tasks.insert_one({
            "id": f"{PFX}-TASK-DONE3", "tenant_id": "tenant_rescigo_default",
            "assigned_staff_id": seeded["staff_b"],
            "customer_id": f"{PFX}-CUST-3", "date": seeded["day"],
            "status": "completed", "source": "manual",
            "package_id": seeded["pkg"], "sequence": 1,
        })
        res = self._push(client, seeded, [f"{PFX}-CUST-3"], seeded["staff_z"])
        assert res["skipped_duplicates"] == [], res
        assert res["tasks_created"] == 1

    def test_route_created_task_surfaces_all_roster_columns(self, seeded,
                                                            client):
        """A task created BY build-route must render every roster column."""
        t = mdb.tasks.find_one({"customer_id": f"{PFX}-CUST-3",
                                "date": seeded["day"],
                                "source": "assignment_route"}, {"_id": 0})
        assert t, "route push did not create the task"
        d = _roster(client, seeded["day"])
        row = [r for g in d["field_staff"] for r in g["tasks"]
               if r["task_id"] == t["id"]]
        assert row, "route task missing from roster"
        row = row[0]
        assert row["vehicle_no"] == "KL-07-QA-191", (
            f"vehicle_no lost for route task: {row}")
        assert row["package_id"] == seeded["pkg"], (
            f"package_id lost for route task: {row}")
        assert row["sr_priority"] == "NORMAL", (
            f"priority lost for route task: {row}")
