"""Iter 189 — /api/operations/timing endpoint + CSV/PDF exports.

Seed prerequisite: python /app/test_reports/iter189_seed.py seed
"""
import csv
import io
import json
import os
import subprocess
from datetime import date, timedelta

import pytest
import requests
from dotenv import dotenv_values

fe = dotenv_values("/app/frontend/.env")
BASE = (os.environ.get("REACT_APP_BACKEND_URL")
        or fe.get("REACT_APP_BACKEND_URL"))
if not BASE:
    raise RuntimeError("REACT_APP_BACKEND_URL missing")
BASE = BASE.rstrip("/") + "/api"

PFX = "TEST189"
SEED = "/app/test_reports/iter189_seed.py"


@pytest.fixture(scope="session")
def seeded():
    out = subprocess.run(["python", SEED, "seed"], capture_output=True,
                         text=True, cwd="/app/test_reports")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.fixture(scope="session")
def su_token():
    out = subprocess.run(["python", "/app/test_reports/iter179_seed.py", "token"],
                         capture_output=True, text=True, cwd="/app/test_reports")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)["token"]


@pytest.fixture(scope="session")
def client(su_token):
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {su_token}"})
    return s


def _get(client, **params):
    r = client.get(f"{BASE}/operations/timing", params=params, timeout=60)
    assert r.status_code == 200, f"{r.status_code} {r.text[:300]}"
    return r.json()


class TestTimingEndpoint:
    def test_shape_and_completed_only(self, seeded, client):
        data = _get(client, date_from=seeded["old"], date_to=seeded["today"])
        assert "count" in data and "rows" in data
        assert data["count"] == len(data["rows"])
        ids = [r["task_id"] for r in data["rows"]]
        # completed + start_time + end_time only
        for t in seeded["tasks_expected"]:
            assert t in ids, f"{t} missing from rows"
        assert f"{PFX}-TASK-4" not in ids, "in_progress task leaked"
        assert f"{PFX}-TASK-5" not in ids, "completed w/o start_time leaked"

        row = next(r for r in data["rows"] if r["task_id"] == f"{PFX}-TASK-1")
        for k in ("date", "customer_name", "customer_code", "field_staff_name",
                  "items_collected", "bag_count", "total_weight_kg",
                  "start_time", "submit_time", "duration_min",
                  "lsgd_id", "health_zone_id"):
            assert k in row, f"missing key {k}"
        assert row["customer_name"] == "TEST189 Cust A"
        assert row["field_staff_name"] == "TEST189 Staff A"
        assert row["bag_count"] == 2
        assert row["total_weight_kg"] == pytest.approx(3.0)
        assert row["duration_min"] == pytest.approx(20.0, abs=1.0)
        assert row["items_collected"] == seeded["category"]
        assert row["lsgd_id"] == seeded["lsgd_a"]
        assert row["health_zone_id"] == seeded["zone_a"]
        assert "_id" not in row

    def test_default_window_excludes_old(self, seeded, client):
        # explicit last-7-days window (FE default)
        df = (date.today() - timedelta(days=7)).isoformat()
        data = _get(client, date_from=df, date_to=seeded["today"])
        ids = [r["task_id"] for r in data["rows"]]
        assert f"{PFX}-TASK-1" in ids
        assert f"{PFX}-TASK-3" not in ids, "30-day-old task inside 7-day window"

    def test_filter_lsgd(self, seeded, client):
        data = _get(client, date_from=seeded["old"], date_to=seeded["today"],
                    lsgd_id=seeded["lsgd_b"])
        ids = [r["task_id"] for r in data["rows"]]
        assert f"{PFX}-TASK-2" in ids
        assert f"{PFX}-TASK-1" not in ids
        assert all(r["lsgd_id"] == seeded["lsgd_b"] for r in data["rows"])

    def test_filter_health_zone(self, seeded, client):
        data = _get(client, date_from=seeded["old"], date_to=seeded["today"],
                    health_zone_id=seeded["zone_a"])
        ids = [r["task_id"] for r in data["rows"]]
        assert f"{PFX}-TASK-1" in ids and f"{PFX}-TASK-3" in ids
        assert f"{PFX}-TASK-2" not in ids
        assert all(r["health_zone_id"] == seeded["zone_a"] for r in data["rows"])

    def test_filter_field_staff(self, seeded, client):
        data = _get(client, date_from=seeded["old"], date_to=seeded["today"],
                    field_staff_id=seeded["staff_b"])
        ids = [r["task_id"] for r in data["rows"]]
        assert ids and f"{PFX}-TASK-2" in ids
        assert all(r["field_staff_id"] == seeded["staff_b"] for r in data["rows"])

    def test_date_range_single_day(self, seeded, client):
        data = _get(client, date_from=seeded["yesterday"],
                    date_to=seeded["yesterday"])
        ids = [r["task_id"] for r in data["rows"]]
        assert f"{PFX}-TASK-2" in ids
        assert f"{PFX}-TASK-1" not in ids

    def test_empty_result(self, client):
        data = _get(client, date_from="1999-01-01", date_to="1999-01-02")
        assert data["count"] == 0 and data["rows"] == []

    def test_requires_auth(self):
        r = requests.get(f"{BASE}/operations/timing", timeout=30)
        assert r.status_code in (401, 403), r.status_code


class TestTimingExport:
    HEADER = ("Date,Field staff,Customer,Customer code,Items collected,Bags,"
              "Total kg,Start time,Submit time,Duration (min)")

    def test_csv(self, seeded, client):
        r = client.get(f"{BASE}/operations/timing/export",
                       params={"fmt": "csv", "date_from": seeded["old"],
                               "date_to": seeded["today"]}, timeout=90)
        assert r.status_code == 200, r.text[:300]
        assert "text/csv" in r.headers.get("content-type", "")
        body = r.text
        assert body.splitlines()[0].strip() == self.HEADER
        rows = list(csv.reader(io.StringIO(body)))[1:]
        assert any(row[2] == "TEST189 Cust A" and row[1] == "TEST189 Staff A"
                   for row in rows), "seeded row missing in CSV"

    def test_csv_respects_filters(self, seeded, client):
        r = client.get(f"{BASE}/operations/timing/export",
                       params={"fmt": "csv", "date_from": seeded["old"],
                               "date_to": seeded["today"],
                               "lsgd_id": seeded["lsgd_b"]}, timeout=90)
        assert r.status_code == 200
        rows = list(csv.reader(io.StringIO(r.text)))[1:]
        assert rows, "no rows for lsgd_b"
        assert all(row[2] == "TEST189 Cust B" for row in rows), rows[:3]

    def test_pdf(self, seeded, client):
        r = client.get(f"{BASE}/operations/timing/export",
                       params={"fmt": "pdf", "date_from": seeded["old"],
                               "date_to": seeded["today"]}, timeout=120)
        assert r.status_code == 200, r.text[:300]
        assert "application/pdf" in r.headers.get("content-type", "")
        assert len(r.content) > 1000
        assert r.content[:4] == b"%PDF"

    def test_export_requires_auth(self):
        r = requests.get(f"{BASE}/operations/timing/export",
                         params={"fmt": "csv"}, timeout=30)
        assert r.status_code in (401, 403), r.status_code


class TestUnauthorizedRole:
    """Roles outside superadmin/admin/manager/service_coordinator get 403."""

    @pytest.fixture(scope="class")
    def hr_token(self):
        import jwt
        from datetime import datetime, timezone
        from pymongo import MongoClient
        be = dotenv_values("/app/backend/.env")
        mc = MongoClient(be["MONGO_URL"])
        u = mc[be["DB_NAME"]].users.find_one({"email": "hr@rescigo.health"})
        mc.close()
        if not u:
            pytest.skip("hr user not seeded")
        return jwt.encode({
            "sub": u["id"], "email": u["email"], "role": u["role"],
            "tenant_id": u["tenant_id"], "type": "access",
            "exp": datetime.now(timezone.utc).timestamp() + 3600,
        }, be["JWT_SECRET"], algorithm="HS256")

    def test_hr_forbidden(self, hr_token):
        r = requests.get(f"{BASE}/operations/timing",
                         headers={"Authorization": f"Bearer {hr_token}"},
                         timeout=30)
        assert r.status_code == 403, f"{r.status_code} {r.text[:200]}"
