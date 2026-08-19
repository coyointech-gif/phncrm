"""Iter 169 — Assignment module fixes:
  1. Vehicle dropdown data source (GET /api/vehicles → vehicle_no label)
  2. build-route → db.tasks (assigned_staff_id) so /staff-app/tasks sees SRs
  3. start_lat/start_lng/start_label (saved drop / manual / gps)
  4. partial start_lat guardrail (no 500)
  5. spot regressions from iteration_159 (matrix filters, q, summary, 422)
"""
import json
import os
from datetime import date, timedelta
from pathlib import Path

import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

frontend_env = dotenv_values("/app/frontend/.env")
backend_env = dotenv_values("/app/backend/.env")
BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL")
            or frontend_env.get("REACT_APP_BACKEND_URL")).rstrip("/")
API = f"{BASE_URL}/api"

SAM_ID = "7a11c9d5-8baa-455b-86d5-d510cfe21ee8"
SAM_PHONE = "9447739059"
TARGET_DATE = (date.today() + timedelta(days=40)).isoformat()
TARGET_DATE_2 = (date.today() + timedelta(days=41)).isoformat()


# ─── fixtures ────────────────────────────────────────────────────
@pytest.fixture(scope="session")
def token():
    p = Path("/app/test_reports/token_iter167.json")
    if not p.exists():
        pytest.fail("token_iter167.json missing — run gen_token_iter167.py")
    return json.loads(p.read_text())["token"]


@pytest.fixture(scope="session")
def client(token):
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {token}",
                      "Content-Type": "application/json"})
    return s


@pytest.fixture(scope="session")
def mongo():
    c = MongoClient(backend_env["MONGO_URL"])
    return c[backend_env["DB_NAME"]]


@pytest.fixture(scope="session")
def staff_client():
    """Field staff 'sam' token via phone-OTP (no device_id → no binding)."""
    s = requests.Session()
    r = requests.post(f"{API}/public/staff/login/otp", json={"phone": SAM_PHONE}, timeout=30)
    if r.status_code != 200:
        pytest.fail(f"staff otp request failed {r.status_code}: {r.text[:300]}")
    otp = r.json().get("dev_otp")
    v = requests.post(f"{API}/public/staff/login/verify",
                      json={"phone": SAM_PHONE, "otp": otp}, timeout=30)
    if v.status_code != 200:
        pytest.fail(f"staff otp verify failed {v.status_code}: {v.text[:300]}")
    body = v.json()
    assert body.get("staff", {}).get("id") == SAM_ID, body.get("staff")
    s.headers.update({"Authorization": f"Bearer {body['token']}"})
    return s


@pytest.fixture(scope="session")
def sam_customers(client):
    """3 customers assigned to sam (with coords preferred)."""
    r = client.get(f"{API}/operations/assignments/matrix",
                   params={"field_staff_id": SAM_ID, "limit": 50}, timeout=60)
    assert r.status_code == 200, r.text[:400]
    rows = r.json().get("customers") or []
    assert rows, f"no customers for sam: {str(r.json())[:400]}"
    return [c["id"] for c in rows][:3]


@pytest.fixture(scope="session", autouse=True)
def cleanup(mongo):
    yield
    for d in (TARGET_DATE, TARGET_DATE_2):
        mongo.tasks.delete_many({"date": d, "source": "assignment_route"})
        mongo.service_requests.delete_many({"scheduled_date": d,
                                            "source": "assignment_route"})


# ─── 1 · Vehicles list (dropdown data source) ────────────────────
class TestVehicles:
    def test_vehicles_have_vehicle_no(self, client):
        r = client.get(f"{API}/vehicles", timeout=60)
        assert r.status_code == 200, r.text[:300]
        data = r.json()
        rows = data if isinstance(data, list) else (data.get("vehicles") or data.get("items") or [])
        assert rows, "no vehicles returned — dropdown would be empty"
        missing = [v.get("id") for v in rows
                   if not (v.get("vehicle_no") or v.get("registration_no") or v.get("number"))]
        assert not missing, f"vehicles without any label field: {missing}"
        assert "_id" not in rows[0]


# ─── 2 · build-route → db.tasks → staff app ──────────────────────
class TestBuildRouteToStaffApp:
    @pytest.fixture(scope="class")
    def vehicle_id(self, client):
        r = client.get(f"{API}/vehicles", timeout=60)
        data = r.json()
        rows = data if isinstance(data, list) else (data.get("vehicles") or [])
        return rows[0]["id"] if rows else None

    @pytest.fixture(scope="class")
    def built(self, client, sam_customers, vehicle_id):
        payload = {
            "field_staff_id": SAM_ID,
            "vehicle_id": vehicle_id,
            "date": TARGET_DATE,
            "day_of_week": "Thu",
            "customer_ids": sam_customers,
            "create_service_requests": True,
        }
        r = client.post(f"{API}/operations/assignments/build-route",
                        json=payload, timeout=180)
        assert r.status_code == 200, f"{r.status_code}: {r.text[:500]}"
        return r.json()

    def test_response_shape(self, built, sam_customers):
        assert built["ok"] is True
        assert built["sequence_count"] == len(sam_customers)
        assert built["tasks_created"] == len(sam_customers), built
        assert built["srs_created"] == len(sam_customers), built

    def test_tasks_written_to_tasks_collection(self, mongo, built, sam_customers, vehicle_id):
        docs = list(mongo.tasks.find({"date": TARGET_DATE,
                                      "assigned_staff_id": SAM_ID,
                                      "source": "assignment_route"}, {"_id": 0}))
        assert len(docs) == len(sam_customers), f"expected {len(sam_customers)} tasks, got {len(docs)}"
        for t in docs:
            assert t["status"] == "pending"
            assert t["date"] == TARGET_DATE
            assert t["assigned_staff_id"] == SAM_ID
            assert t.get("service_request_id"), f"task missing SR link: {t.get('id')}"
            assert t["customer_id"] in sam_customers
            if vehicle_id:
                assert t.get("vehicle_no"), f"vehicle_no not set on task {t.get('id')}"
        # legacy orphan collection must NOT be used
        orphan = mongo.field_staff_tasks.count_documents({"date": TARGET_DATE})
        assert orphan == 0, "tasks still landing in db.field_staff_tasks"

    def test_sr_has_task_id_backlink(self, mongo, built):
        srs = list(mongo.service_requests.find(
            {"scheduled_date": TARGET_DATE, "source": "assignment_route"},
            {"_id": 0, "id": 1, "task_id": 1, "request_no": 1, "assigned_staff_id": 1}))
        assert srs
        for s in srs:
            assert s.get("task_id"), f"SR {s.get('request_no')} missing task_id back-link"
            assert s["assigned_staff_id"] == SAM_ID
            assert mongo.tasks.find_one({"id": s["task_id"]}) is not None

    def test_staff_app_tasks_shows_created_srs(self, built, staff_client, sam_customers):
        r = staff_client.get(f"{API}/staff-app/tasks",
                             params={"date": TARGET_DATE}, timeout=60)
        assert r.status_code == 200, r.text[:400]
        data = r.json()
        rows = data if isinstance(data, list) else (data.get("tasks") or data.get("items") or [])
        mine = [t for t in rows if t.get("date") == TARGET_DATE]
        assert len(mine) >= len(sam_customers), \
            f"staff app shows {len(mine)} tasks for {TARGET_DATE}, expected >= {len(sam_customers)}"
        for t in mine:
            assert t.get("customer_name"), f"task missing customer_name: {t}"
            assert t.get("nav_url"), f"task missing nav_url: {t.get('id')}"
            assert t.get("sr_request_no") or t.get("service_request_no") or t.get("request_no"), \
                f"task missing SR number: {t}"

    def test_idempotent_rebuild(self, client, built, sam_customers, mongo):
        r = client.post(f"{API}/operations/assignments/build-route", json={
            "field_staff_id": SAM_ID, "date": TARGET_DATE,
            "customer_ids": sam_customers, "create_service_requests": False,
        }, timeout=180)
        assert r.status_code == 200, r.text[:400]
        assert r.json()["tasks_created"] == 0, "rebuild duplicated tasks"
        assert mongo.tasks.count_documents(
            {"date": TARGET_DATE, "assigned_staff_id": SAM_ID,
             "source": "assignment_route"}) == len(sam_customers)


# ─── 3 · Start location ──────────────────────────────────────────
class TestStartLocation:
    def test_saved_drop_start(self, client, mongo, sam_customers):
        r = client.get(f"{API}/drop-locations", timeout=60)
        assert r.status_code == 200, r.text[:300]
        data = r.json()
        rows = data if isinstance(data, list) else (data.get("items") or data.get("drop_locations") or [])
        drop = next((d for d in rows if d.get("latitude") and d.get("longitude")), None)
        if not drop:
            cr = client.post(f"{API}/drop-locations", json={
                "name": "TEST_iter169 godown", "latitude": 10.85, "longitude": 76.27,
            }, timeout=60)
            assert cr.status_code in (200, 201), cr.text[:300]
            drop = cr.json()
        lat = float(drop.get("latitude")); lng = float(drop.get("longitude"))
        label = drop.get("name") or "TEST drop"
        rb = client.post(f"{API}/operations/assignments/build-route", json={
            "field_staff_id": SAM_ID, "date": TARGET_DATE_2,
            "customer_ids": sam_customers,
            "start_lat": lat, "start_lng": lng, "start_label": label,
        }, timeout=180)
        assert rb.status_code == 200, f"{rb.status_code}: {rb.text[:400]}"
        body = rb.json()
        assert body["tasks_created"] == len(sam_customers)
        assert body["total_km"] is None or body["total_km"] > 0
        docs = list(mongo.tasks.find({"date": TARGET_DATE_2, "source": "assignment_route"},
                                     {"_id": 0}))
        assert docs
        for t in docs:
            assert abs(t["route_start_lat"] - lat) < 1e-6, t.get("route_start_lat")
            assert abs(t["route_start_lng"] - lng) < 1e-6, t.get("route_start_lng")
            assert t["route_start_label"] == label

    def test_manual_coords_accepted(self, client, sam_customers):
        rb = client.post(f"{API}/operations/assignments/build-route", json={
            "date": TARGET_DATE_2, "customer_ids": sam_customers,
            "start_lat": 10.85, "start_lng": 76.27,
            "start_label": "My current location",
        }, timeout=180)
        assert rb.status_code == 200, f"{rb.status_code}: {rb.text[:400]}"
        assert rb.json()["ok"] is True

    @pytest.mark.parametrize("partial", [{"start_lat": 10.85}, {"start_lng": 76.27}])
    def test_partial_start_no_500(self, client, sam_customers, partial):
        payload = {"date": TARGET_DATE_2, "customer_ids": sam_customers}
        payload.update(partial)
        rb = client.post(f"{API}/operations/assignments/build-route",
                         json=payload, timeout=180)
        assert rb.status_code != 500, f"crash on partial start: {rb.text[:400]}"
        assert rb.status_code in (200, 422), rb.status_code

    def test_invalid_start_types_rejected(self, client, sam_customers):
        rb = client.post(f"{API}/operations/assignments/build-route", json={
            "date": TARGET_DATE_2, "customer_ids": sam_customers,
            "start_lat": "abc", "start_lng": "def",
        }, timeout=120)
        assert rb.status_code == 422, rb.status_code


# ─── 4 · Spot regressions (iteration_159) ────────────────────────
class TestRegressionSpot:
    def test_guardrail_422_without_field_staff(self, client, sam_customers):
        rb = client.post(f"{API}/operations/assignments/build-route", json={
            "date": TARGET_DATE_2, "customer_ids": sam_customers,
            "create_service_requests": True,
        }, timeout=60)
        assert rb.status_code == 422, f"{rb.status_code}: {rb.text[:300]}"

    def test_matrix_unassigned_filter(self, client):
        r = client.get(f"{API}/operations/assignments/matrix",
                       params={"unassigned": "true", "limit": 20}, timeout=60)
        assert r.status_code == 200, r.text[:300]
        rows = r.json().get("customers")
        assert rows is not None and len(rows) > 0, r.json()
        for c in rows:
            assert not c.get("responsible_field_staff_id"), c

    def test_matrix_q_search(self, client):
        r = client.get(f"{API}/operations/assignments/matrix",
                       params={"q": "sa", "limit": 10}, timeout=60)
        assert r.status_code == 200, r.text[:300]
        rows = r.json().get("customers")
        assert rows is not None, r.json()
        for c in rows:
            blob = " ".join(str(c.get(k) or "") for k in
                            ("name", "phone", "customer_code", "code")).lower()
            assert "sa" in blob, c

    def test_summary_parity(self, client, mongo):
        r = client.get(f"{API}/operations/assignments/summary", timeout=60)
        assert r.status_code == 200, r.text[:300]
        s = r.json()
        per = s.get("per_field_staff") or []
        total = sum(x.get("count", 0) for x in per) + (s.get("unassigned") or 0)
        tid = "tenant_rescigo_default"
        assert total == mongo.customers.count_documents({"tenant_id": tid}), \
            f"summary parity broken: summary={total}"
        assert any(x["id"] == SAM_ID for x in per), per
