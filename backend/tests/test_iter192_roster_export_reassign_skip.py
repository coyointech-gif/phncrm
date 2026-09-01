"""Iter 192 —
  GET  /api/operations/assignments/duty-roster/export   (csv | pdf)
  POST /api/operations/assignments/duty-roster/reassign
  GET  /api/operations/skip-analytics

Seed: python /app/test_reports/iter192_seed.py seed | cleanup
"""
import csv
import io
import json
import os
import subprocess
from datetime import datetime, timedelta, timezone

import jwt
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

SEED = "/app/test_reports/iter192_seed.py"
PFX = "TEST192"
TID = "tenant_rescigo_default"
mdb = MongoClient(be["MONGO_URL"])[be["DB_NAME"]]

EXPORT_HEADER = ["#", "Field staff", "Customer", "Phone", "Package",
                 "SR no", "Priority", "Status", "Start", "End", "Source"]


# ── fixtures ─────────────────────────────────────────────────────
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


@pytest.fixture(scope="session")
def hr_client():
    """Non-OPS role (hr) for the 403 negative case."""
    u = mdb.users.find_one({"tenant_id": TID, "role": "hr"}, {"_id": 0})
    if not u:
        pytest.skip("no hr user in db.users for the 403 negative case")
    tok = jwt.encode({
        "sub": u["id"], "email": u["email"], "role": u["role"],
        "tenant_id": u["tenant_id"], "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(minutes=30),
    }, be["JWT_SECRET"], algorithm="HS256")
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {tok}"})
    return s


def _reset_reassign_state():
    """Put the seeded reassign tasks back to their original owner."""
    mdb.tasks.update_one(
        {"id": f"{PFX}-TASK-Z1"},
        {"$set": {"assigned_staff_id": f"{PFX}-FS-Z",
                  "assigned_staff_name": "TEST192 Zulu Staff"}})
    mdb.service_requests.update_one(
        {"id": f"{PFX}-SR-1"},
        {"$set": {"assigned_staff_id": f"{PFX}-FS-Z",
                  "assigned_staff_name": "TEST192 Zulu Staff"}})


# ── module 1: duty-roster export ─────────────────────────────────
class TestDutyRosterExport:
    def test_csv_headers_and_rows(self, seeded, client):
        r = client.get(f"{BASE}/operations/assignments/duty-roster/export",
                       params={"date": seeded["day"], "fmt": "csv"}, timeout=60)
        assert r.status_code == 200, f"{r.status_code} {r.text[:300]}"
        assert "text/csv" in r.headers.get("content-type", "")
        assert seeded["day"] in r.headers.get("content-disposition", "")
        rows = list(csv.reader(io.StringIO(r.text)))
        assert rows[0] == EXPORT_HEADER, rows[0]
        assert len(rows) - 1 == 4, rows          # 4 seeded roster tasks
        by_cust = {row[2]: row for row in rows[1:]}
        alpha = by_cust.get("TEST192 Cust Alpha")
        assert alpha, by_cust.keys()
        assert alpha[1] == "TEST192 Zulu Staff"
        assert alpha[3] == "9199300001"
        assert alpha[4] == "TEST192 Bio Weekly"
        assert alpha[5] == "SR-T192-001"
        assert alpha[6] == "EMERGENCY"
        assert alpha[7] == "pending"
        assert alpha[10] == "assignment route"

    def test_csv_empty_day_header_only(self, seeded, client):
        r = client.get(f"{BASE}/operations/assignments/duty-roster/export",
                       params={"date": seeded["empty_day"], "fmt": "csv"},
                       timeout=60)
        assert r.status_code == 200, r.text[:200]
        rows = [x for x in csv.reader(io.StringIO(r.text)) if x]
        assert rows == [EXPORT_HEADER]

    def test_pdf_bytes(self, seeded, client):
        r = client.get(f"{BASE}/operations/assignments/duty-roster/export",
                       params={"date": seeded["day"], "fmt": "pdf"}, timeout=90)
        assert r.status_code == 200, f"{r.status_code} {r.text[:300]}"
        assert r.headers.get("content-type", "").startswith("application/pdf")
        assert r.content[:4] == b"%PDF"
        assert len(r.content) > 500, len(r.content)
        # one page per staff (2 staff on the seeded day)
        assert r.content.count(b"/Type /Page\n") >= 2 or \
            r.content.count(b"/Page") >= 2

    def test_pdf_empty_day_still_valid(self, seeded, client):
        r = client.get(f"{BASE}/operations/assignments/duty-roster/export",
                       params={"date": seeded["empty_day"], "fmt": "pdf"},
                       timeout=90)
        assert r.status_code == 200, r.text[:200]
        assert r.content[:4] == b"%PDF"

    def test_export_requires_auth(self, seeded):
        r = requests.get(f"{BASE}/operations/assignments/duty-roster/export",
                         params={"date": seeded["day"]}, timeout=60)
        assert r.status_code in (401, 403), r.status_code

    def test_export_forbidden_for_non_ops_role(self, seeded, hr_client):
        r = hr_client.get(f"{BASE}/operations/assignments/duty-roster/export",
                          params={"date": seeded["day"]}, timeout=60)
        assert r.status_code == 403, f"{r.status_code} {r.text[:200]}"


# ── module 2: duty-roster reassign ───────────────────────────────
class TestDutyRosterReassign:
    URL = "/operations/assignments/duty-roster/reassign"

    def test_happy_path_moves_task_sr_and_audit(self, seeded, client):
        _reset_reassign_state()
        before = mdb.audit_logs.count_documents(
            {"action": "assignments.duty_roster.reassign"}) \
            if "audit_logs" in mdb.list_collection_names() else 0
        r = client.post(f"{BASE}{self.URL}",
                        json={"task_id": f"{PFX}-TASK-Z1",
                              "to_staff_id": seeded["staff_c"]}, timeout=60)
        assert r.status_code == 200, f"{r.status_code} {r.text[:300]}"
        d = r.json()
        assert d["ok"] is True
        assert d["new_staff_id"] == seeded["staff_c"]
        assert d["new_staff_name"] == "TEST192 Charlie Staff"

        t = mdb.tasks.find_one({"id": f"{PFX}-TASK-Z1"}, {"_id": 0})
        assert t["assigned_staff_id"] == seeded["staff_c"]
        assert t["assigned_staff_name"] == "TEST192 Charlie Staff"
        assert t["reassigned_from"] == seeded["staff_z"]
        # linked SR follows the new owner
        sr = mdb.service_requests.find_one({"id": f"{PFX}-SR-1"}, {"_id": 0})
        assert sr["assigned_staff_id"] == seeded["staff_c"]
        assert sr["assigned_staff_name"] == "TEST192 Charlie Staff"
        # audit written
        if "audit_logs" in mdb.list_collection_names():
            after = mdb.audit_logs.count_documents(
                {"action": "assignments.duty_roster.reassign"})
            assert after > before, "no audit entry written"

    def test_roster_reflects_new_owner(self, seeded, client):
        """GET-after-POST: the roster read model shows the new staff."""
        r = client.get(f"{BASE}/operations/assignments/duty-roster",
                       params={"date": seeded["day"]}, timeout=60)
        assert r.status_code == 200
        groups = {g["field_staff_id"]: g for g in r.json()["field_staff"]}
        charlie = groups.get(seeded["staff_c"])
        assert charlie, list(groups)
        assert any(t["task_id"] == f"{PFX}-TASK-Z1" for t in charlie["tasks"])
        zulu = groups.get(seeded["staff_z"]) or {"tasks": []}
        assert all(t["task_id"] != f"{PFX}-TASK-Z1" for t in zulu["tasks"])

    def test_unchanged_when_same_staff(self, seeded, client):
        r = client.post(f"{BASE}{self.URL}",
                        json={"task_id": f"{PFX}-TASK-B1",
                              "to_staff_id": seeded["staff_b"]}, timeout=60)
        assert r.status_code == 200, r.text[:200]
        assert r.json() == {"ok": True, "unchanged": True}

    def test_404_missing_task(self, seeded, client):
        r = client.post(f"{BASE}{self.URL}",
                        json={"task_id": f"{PFX}-NOPE",
                              "to_staff_id": seeded["staff_b"]}, timeout=60)
        assert r.status_code == 404, f"{r.status_code} {r.text[:200]}"

    def test_400_target_staff_not_found(self, seeded, client):
        r = client.post(f"{BASE}{self.URL}",
                        json={"task_id": f"{PFX}-TASK-Z3",
                              "to_staff_id": "no-such-staff"}, timeout=60)
        assert r.status_code == 400, f"{r.status_code} {r.text[:200]}"

    def test_400_terminal_state_task(self, seeded, client):
        r = client.post(f"{BASE}{self.URL}",
                        json={"task_id": f"{PFX}-TASK-Z2",
                              "to_staff_id": seeded["staff_b"]}, timeout=60)
        assert r.status_code == 400, f"{r.status_code} {r.text[:200]}"
        # unchanged in db
        t = mdb.tasks.find_one({"id": f"{PFX}-TASK-Z2"}, {"_id": 0})
        assert t["assigned_staff_id"] == seeded["staff_z"]

    def test_409_same_day_duplicate_customer(self, seeded, client):
        r = client.post(f"{BASE}{self.URL}",
                        json={"task_id": f"{PFX}-TASK-Z3",
                              "to_staff_id": seeded["staff_b"]}, timeout=60)
        assert r.status_code == 409, f"{r.status_code} {r.text[:200]}"
        t = mdb.tasks.find_one({"id": f"{PFX}-TASK-Z3"}, {"_id": 0})
        assert t["assigned_staff_id"] == seeded["staff_z"], "task moved on 409"

    def test_reassign_requires_auth(self, seeded):
        r = requests.post(f"{BASE}{self.URL}",
                          json={"task_id": f"{PFX}-TASK-Z3",
                                "to_staff_id": seeded["staff_b"]}, timeout=60)
        assert r.status_code in (401, 403), r.status_code

    def test_reassign_forbidden_for_non_ops_role(self, seeded, hr_client):
        r = hr_client.post(f"{BASE}{self.URL}",
                           json={"task_id": f"{PFX}-TASK-Z3",
                                 "to_staff_id": seeded["staff_c"]}, timeout=60)
        assert r.status_code == 403, f"{r.status_code} {r.text[:200]}"

    def test_validation_error_on_missing_body_fields(self, seeded, client):
        r = client.post(f"{BASE}{self.URL}", json={"task_id": ""}, timeout=60)
        assert r.status_code == 422, f"{r.status_code} {r.text[:200]}"


# ── module 3: skip analytics ─────────────────────────────────────
class TestSkipAnalytics:
    URL = "/operations/skip-analytics"

    def test_empty_window(self, seeded, client):
        r = client.get(f"{BASE}{self.URL}",
                       params={"date_from": "2025-01-01",
                               "date_to": "2025-01-07"}, timeout=60)
        assert r.status_code == 200, r.text[:200]
        d = r.json()
        assert d["total_skips"] == 0
        assert d["reasons"] == []
        assert d["repeat_customers"] == []
        assert d["top_staff"] == []
        assert d["date_from"] == "2025-01-01" and d["date_to"] == "2025-01-07"

    def test_aggregation_math(self, seeded, client):
        r = client.get(f"{BASE}{self.URL}",
                       params={"date_from": seeded["skip_from"],
                               "date_to": seeded["skip_to"]}, timeout=60)
        assert r.status_code == 200, r.text[:200]
        d = r.json()
        assert d["total_skips"] == 4, d
        # reasons sorted DESC by count
        counts = [x["count"] for x in d["reasons"]]
        assert counts == sorted(counts, reverse=True), d["reasons"]
        as_map = {x["reason"]: x["count"] for x in d["reasons"]}
        assert as_map == {"gate_closed": 2, "no_customer": 1,
                          "wrong_address": 1}, as_map
        # repeat customers: only Alpha (3 skips)
        assert len(d["repeat_customers"]) == 1, d["repeat_customers"]
        rc = d["repeat_customers"][0]
        assert rc["customer_id"] == f"{PFX}-CUST-1"
        assert rc["customer_name"] == "TEST192 Cust Alpha"
        assert rc["count"] == 3
        assert rc["reasons"] == {"gate_closed": 2, "no_customer": 1} or \
            sorted(rc["reasons"]) == ["gate_closed", "no_customer"]
        assert rc["last_skipped_at"] == "2026-07-12T05:00:00+00:00", rc
        # staff aggregation: Zulu 3, Bravo 1
        staff = {s["field_staff_id"]: s for s in d["top_staff"]}
        assert staff[f"{PFX}-FS-Z"]["count"] == 3
        assert staff[f"{PFX}-FS-Z"]["field_staff_name"] == "TEST192 Zulu Staff"
        assert staff[f"{PFX}-FS-B"]["count"] == 1
        assert [s["count"] for s in d["top_staff"]] == \
            sorted([s["count"] for s in d["top_staff"]], reverse=True)

    def test_window_boundaries_inclusive(self, seeded, client):
        r = client.get(f"{BASE}{self.URL}",
                       params={"date_from": seeded["skip_from"],
                               "date_to": seeded["skip_from"]}, timeout=60)
        d = r.json()
        assert d["total_skips"] == 1, d
        assert d["reasons"] == [{"reason": "gate_closed", "count": 1}]
        assert d["repeat_customers"] == []

    def test_defaults_last_7_days(self, seeded, client):
        r = client.get(f"{BASE}{self.URL}", timeout=60)
        assert r.status_code == 200, r.text[:200]
        d = r.json()
        today = datetime.now(timezone.utc).date()
        assert d["date_to"] == today.isoformat()
        assert d["date_from"] == (today - timedelta(days=6)).isoformat()

    def test_no_raw_mongo_id(self, seeded, client):
        r = client.get(f"{BASE}{self.URL}",
                       params={"date_from": seeded["skip_from"],
                               "date_to": seeded["skip_to"]}, timeout=60)
        assert '"_id"' not in r.text

    def test_requires_auth(self):
        r = requests.get(f"{BASE}{self.URL}", timeout=60)
        assert r.status_code in (401, 403), r.status_code

    def test_forbidden_for_non_ops_role(self, hr_client):
        r = hr_client.get(f"{BASE}{self.URL}", timeout=60)
        assert r.status_code == 403, f"{r.status_code} {r.text[:200]}"
