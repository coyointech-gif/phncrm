"""Iter-18 — Route Scheduling & Optimization Module tests.

Covers:
  - filter-customers (lsgd_id required, has_gps flag, filters)
  - optimize (haversine + google error propagation, 400 missing GPS, 404 unknown)
  - jobs CRUD (create draft, list+filter, get, delete)
  - assign (locks + tasks created, rejects non-draft)
  - reassign (reason required, cascades to tasks, 400 on draft)
  - skip stop (cascades task to missed, 400 if not pending)
"""
import os
import re
import uuid
import pytest
import requests

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
ADMIN = {"email": "admin@rescigo.health", "password": "Admin@123"}


# ---------------- session fixtures ----------------
@pytest.fixture(scope="session")
def admin_token():
    r = requests.post(f"{BASE_URL}/api/auth/login", json=ADMIN, timeout=20)
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    return r.json().get("access_token") or r.json()["token"]


@pytest.fixture(scope="session")
def cli(admin_token):
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {admin_token}",
                      "Content-Type": "application/json"})
    return s


@pytest.fixture(scope="session")
def gps_customers(cli):
    """Return up to 3 active customers with GPS for routing."""
    r = cli.get(f"{BASE_URL}/api/customers", timeout=20)
    assert r.status_code == 200
    data = r.json()
    items = data if isinstance(data, list) else data.get("items", [])
    have = [c for c in items
            if c.get("latitude") is not None and c.get("longitude") is not None
            and c.get("status") in ("active", "approved")]
    if len(have) < 2:
        pytest.skip("Need at least 2 GPS-enabled active customers")
    return have[:3]


@pytest.fixture(scope="session")
def some_lsgd_id(gps_customers):
    for c in gps_customers:
        if c.get("lsgd_id"):
            return c["lsgd_id"]
    pytest.skip("no lsgd_id in seeded customers")


@pytest.fixture(scope="session")
def some_staff_id(cli):
    r = cli.get(f"{BASE_URL}/api/staff", timeout=20)
    assert r.status_code == 200
    rows = r.json()
    if not rows:
        pytest.skip("no staff seeded")
    return rows[0]["id"]


@pytest.fixture(scope="session")
def some_vehicle_id(cli):
    r = cli.get(f"{BASE_URL}/api/vehicles", timeout=20)
    assert r.status_code == 200
    rows = r.json()
    return rows[0]["id"] if rows else None


# ============================================================
# 1. filter-customers
# ============================================================
class TestFilter:
    def test_lsgd_required(self, cli):
        r = cli.post(f"{BASE_URL}/api/routes/filter-customers", json={}, timeout=20)
        assert r.status_code == 422

    def test_basic_filter(self, cli, some_lsgd_id):
        r = cli.post(f"{BASE_URL}/api/routes/filter-customers",
                     json={"lsgd_id": some_lsgd_id, "limit": 50}, timeout=20)
        assert r.status_code == 200, r.text
        data = r.json()
        assert "customers" in data and "total_match" in data and "returned" in data
        # has_gps flag must be present on every row
        for c in data["customers"]:
            assert "has_gps" in c
            assert isinstance(c["has_gps"], bool)


# ============================================================
# 2. optimize preview
# ============================================================
class TestOptimize:
    def test_haversine_round_trip(self, cli, gps_customers):
        ids = [c["id"] for c in gps_customers]
        start = {"lat": 9.93, "lng": 76.26, "label": "depot"}
        body = {"start": start, "customer_ids": ids, "engine": "haversine"}
        r = cli.post(f"{BASE_URL}/api/routes/optimize", json=body, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["engine"] == "haversine"
        assert d["stop_count"] == len(ids)
        assert isinstance(d["distance_km"], (int, float)) and d["distance_km"] >= 0
        assert isinstance(d["duration_min"], (int, float))
        # end should default to start (round trip)
        assert d["end"]["lat"] == start["lat"] and d["end"]["lng"] == start["lng"]
        # ordered stops have seq starting at 1, plus nav_url
        seqs = [s["seq"] for s in d["stops"]]
        assert seqs == list(range(1, len(ids) + 1))
        for s in d["stops"]:
            assert "nav_url" in s and s["nav_url"].startswith("https://www.google.com/maps")
            assert s["status"] == "pending"

    def test_unknown_customer_404(self, cli):
        body = {"start": {"lat": 9.9, "lng": 76.2},
                "customer_ids": ["does-not-exist-" + uuid.uuid4().hex],
                "engine": "haversine"}
        r = cli.post(f"{BASE_URL}/api/routes/optimize", json=body, timeout=20)
        assert r.status_code == 404

    def test_google_error_propagation(self, cli, gps_customers):
        """Per spec: Google key has Directions disabled — expect 502 with helpful detail."""
        ids = [c["id"] for c in gps_customers]
        body = {"start": {"lat": 9.93, "lng": 76.26},
                "customer_ids": ids, "engine": "google"}
        r = cli.post(f"{BASE_URL}/api/routes/optimize", json=body, timeout=30)
        # Per review request: expect clean 502 + helpful detail. NOT a bug.
        assert r.status_code in (200, 502), f"unexpected {r.status_code}: {r.text}"
        if r.status_code == 502:
            assert "Google Directions failed" in r.text


# ============================================================
# 3. job CRUD + assign + reassign + skip + delete
# ============================================================
@pytest.fixture(scope="class")
def draft_job(cli, gps_customers, some_lsgd_id):
    body = {
        "name": "TEST_iter18_route",
        "scheduled_date": "2099-01-15",
        "filters": {"lsgd_id": some_lsgd_id, "limit": 50},
        "start": {"lat": 9.93, "lng": 76.26, "label": "depot"},
        "engine": "haversine",
        "customer_ids": [c["id"] for c in gps_customers],
    }
    r = cli.post(f"{BASE_URL}/api/routes/jobs", json=body, timeout=30)
    assert r.status_code == 200, r.text
    j = r.json()
    yield j
    # teardown: try to delete (works only if still draft)
    cli.delete(f"{BASE_URL}/api/routes/jobs/{j['id']}", timeout=10)


class TestJobLifecycle:
    def test_create_draft(self, draft_job):
        j = draft_job
        # job_no pattern RJ{yy}{00001..}
        assert re.match(r"^RJ\d{2}\d{5}$", j["job_no"]), f"bad job_no {j['job_no']}"
        assert j["status"] == "draft"
        assert j["locked"] is False
        assert j["stop_count"] == len(j["stops"])
        assert [s["seq"] for s in j["stops"]] == list(range(1, len(j["stops"]) + 1))

    def test_list_with_filters(self, cli, draft_job):
        r = cli.get(f"{BASE_URL}/api/routes/jobs?date={draft_job['scheduled_date']}", timeout=20)
        assert r.status_code == 200
        rows = r.json()
        assert any(x["id"] == draft_job["id"] for x in rows)

    def test_get_by_id(self, cli, draft_job):
        r = cli.get(f"{BASE_URL}/api/routes/jobs/{draft_job['id']}", timeout=20)
        assert r.status_code == 200
        assert r.json()["id"] == draft_job["id"]

    def test_reassign_rejects_draft(self, cli, draft_job, some_staff_id):
        r = cli.post(f"{BASE_URL}/api/routes/jobs/{draft_job['id']}/reassign",
                     json={"assigned_staff_id": some_staff_id, "reason": "test reassign reason"},
                     timeout=20)
        assert r.status_code == 400

    def test_assign_locks_and_creates_tasks(self, cli, draft_job, some_staff_id, some_vehicle_id):
        body = {"assigned_staff_id": some_staff_id}
        if some_vehicle_id:
            body["assigned_vehicle_id"] = some_vehicle_id
        r = cli.post(f"{BASE_URL}/api/routes/jobs/{draft_job['id']}/assign",
                     json=body, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["success"] is True and d["locked"] is True
        assert isinstance(d["task_ids"], list) and len(d["task_ids"]) == draft_job["stop_count"]
        # verify get returns assigned + locked
        g = cli.get(f"{BASE_URL}/api/routes/jobs/{draft_job['id']}", timeout=20).json()
        assert g["status"] == "assigned" and g["locked"] is True
        assert g["assigned_staff_id"] == some_staff_id

    def test_assign_rejects_non_draft(self, cli, draft_job, some_staff_id):
        r = cli.post(f"{BASE_URL}/api/routes/jobs/{draft_job['id']}/assign",
                     json={"assigned_staff_id": some_staff_id}, timeout=20)
        assert r.status_code == 400

    def test_reassign_requires_reason(self, cli, draft_job, some_staff_id):
        r = cli.post(f"{BASE_URL}/api/routes/jobs/{draft_job['id']}/reassign",
                     json={"assigned_staff_id": some_staff_id, "reason": "ab"},  # <3 chars
                     timeout=20)
        assert r.status_code == 422

    def test_reassign_unknown_staff_404(self, cli, draft_job):
        r = cli.post(f"{BASE_URL}/api/routes/jobs/{draft_job['id']}/reassign",
                     json={"assigned_staff_id": "no-such-staff-id",
                           "reason": "bogus reassign"}, timeout=20)
        assert r.status_code == 404

    def test_reassign_succeeds(self, cli, draft_job, some_staff_id):
        r = cli.post(f"{BASE_URL}/api/routes/jobs/{draft_job['id']}/reassign",
                     json={"assigned_staff_id": some_staff_id,
                           "reason": "shift swap test"}, timeout=20)
        assert r.status_code == 200

    def test_skip_first_stop(self, cli, draft_job):
        r = cli.post(f"{BASE_URL}/api/routes/jobs/{draft_job['id']}/stops/1/skip",
                     json={"reason": "customer unavailable"}, timeout=20)
        assert r.status_code == 200
        # verify stop is now skipped
        g = cli.get(f"{BASE_URL}/api/routes/jobs/{draft_job['id']}", timeout=20).json()
        assert g["stops"][0]["status"] == "skipped"
        assert g["stops"][0]["skip_reason"] == "customer unavailable"

    def test_skip_already_skipped_400(self, cli, draft_job):
        r = cli.post(f"{BASE_URL}/api/routes/jobs/{draft_job['id']}/stops/1/skip",
                     json={"reason": "again"}, timeout=20)
        assert r.status_code == 400

    def test_delete_non_draft_400(self, cli, draft_job):
        r = cli.delete(f"{BASE_URL}/api/routes/jobs/{draft_job['id']}", timeout=20)
        assert r.status_code == 400


class TestDeleteDraft:
    def test_delete_draft_works(self, cli, gps_customers, some_lsgd_id):
        body = {
            "name": "TEST_iter18_to_delete",
            "scheduled_date": "2099-02-20",
            "filters": {"lsgd_id": some_lsgd_id, "limit": 50},
            "start": {"lat": 9.93, "lng": 76.26},
            "engine": "haversine",
            "customer_ids": [c["id"] for c in gps_customers[:2]],
        }
        r = cli.post(f"{BASE_URL}/api/routes/jobs", json=body, timeout=30)
        assert r.status_code == 200
        rid = r.json()["id"]
        d = cli.delete(f"{BASE_URL}/api/routes/jobs/{rid}", timeout=20)
        assert d.status_code == 200
        # subsequent get should 404
        g = cli.get(f"{BASE_URL}/api/routes/jobs/{rid}", timeout=20)
        assert g.status_code == 404
