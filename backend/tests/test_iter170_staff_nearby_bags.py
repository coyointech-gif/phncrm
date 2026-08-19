"""Iter 170 — Field Staff App improvements
  1. auto-break (idle auto-end) removed from workforce_routes._active_session
  2. GET /api/staff-app/nearby → 4 layered arrays + radius filter
  3. GET /api/staff-app/tasks/{id}/customer-bags
  4. POST /api/staff-app/tasks/{id}/collect-bulk (+ chain of custody)
  5. regression: /api/staff-app/tasks still lists sam's tasks
"""
import os
from datetime import date, datetime, timedelta, timezone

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
TENANT = "tenant_rescigo_default"
PFX = "TEST_ITER170_"
TODAY = date.today().isoformat()


def now_iso():
    return datetime.now(timezone.utc).isoformat()


@pytest.fixture(scope="session")
def mongo():
    return MongoClient(backend_env["MONGO_URL"])[backend_env["DB_NAME"]]


@pytest.fixture(scope="session")
def staff_client():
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
    assert body["staff"]["id"] == SAM_ID
    s.headers.update({"Authorization": f"Bearer {body['token']}",
                      "Content-Type": "application/json"})
    return s


@pytest.fixture(scope="session", autouse=True)
def on_duty(staff_client, mongo):
    """Ensure sam has an open duty session for the whole run."""
    sess = mongo.staff_duty_sessions.find_one({"staff_id": SAM_ID, "end_time": None})
    if not sess:
        r = staff_client.post(f"{API}/staff-app/start-duty",
                              json={"latitude": 8.4668, "longitude": 77.0022}, timeout=30)
        assert r.status_code in (200, 201, 400), r.text[:300]
    staff_client.post(f"{API}/workforce/duty/resume", timeout=30)
    yield
    staff_client.post(f"{API}/workforce/duty/resume", timeout=30)


@pytest.fixture(scope="session")
def sam_task(mongo):
    """A pending task for sam with a real customer (created if none exists)."""
    cust = mongo.customers.find_one({"tenant_id": TENANT,
                                     "responsible_field_staff_id": SAM_ID},
                                    {"_id": 0, "id": 1, "name": 1})
    assert cust, "no customer assigned to sam"
    tid = PFX + "task"
    mongo.tasks.delete_many({"id": tid})
    mongo.tasks.insert_one({
        "id": tid, "tenant_id": TENANT, "customer_id": cust["id"],
        "customer_name": cust.get("name"), "date": TODAY, "status": "pending",
        "assigned_staff_id": SAM_ID, "latitude": 8.4668, "longitude": 77.0022,
        "priority": "NORMAL", "created_at": now_iso(), "source": PFX,
    })
    yield {"id": tid, "customer_id": cust["id"]}
    mongo.tasks.delete_many({"id": tid})


@pytest.fixture(scope="session")
def seeded_bags(mongo, sam_task):
    """3 in-house bags for the task customer, 1 for another customer,
    1 already-collected bag."""
    other = mongo.customers.find_one({"tenant_id": TENANT,
                                      "id": {"$ne": sam_task["customer_id"]}},
                                     {"_id": 0, "id": 1})
    assert other, "need a second customer"
    docs = []
    for i in range(3):
        docs.append({"id": f"{PFX}bag{i}", "tenant_id": TENANT,
                     "qr_code": f"{PFX}QR{i}", "seq": i + 1,
                     "customer_id": sam_task["customer_id"],
                     "status": "delivered", "weight_kg": 1.5,
                     "waste_category": "yellow", "color": "yellow",
                     "delivered_at": now_iso(), "chain_of_custody": []})
    docs.append({"id": f"{PFX}bag_other", "tenant_id": TENANT,
                 "qr_code": f"{PFX}QR_OTHER", "seq": 9,
                 "customer_id": other["id"], "status": "delivered",
                 "weight_kg": 1.0, "chain_of_custody": []})
    docs.append({"id": f"{PFX}bag_done", "tenant_id": TENANT,
                 "qr_code": f"{PFX}QR_DONE", "seq": 10,
                 "customer_id": sam_task["customer_id"], "status": "collected",
                 "weight_kg": 1.0, "collected_at": now_iso(),
                 "chain_of_custody": []})
    mongo.qr_bags.delete_many({"qr_code": {"$regex": f"^{PFX}"}})
    mongo.qr_bags.insert_many(docs)
    yield docs
    mongo.qr_bags.delete_many({"qr_code": {"$regex": f"^{PFX}"}})


@pytest.fixture(scope="session")
def foreign_task(mongo):
    """A task assigned to a different field staff (for authz checks)."""
    other = mongo.field_staff.find_one({"tenant_id": TENANT, "id": {"$ne": SAM_ID}},
                                       {"_id": 0, "id": 1})
    assert other, "need a second field staff"
    fid = PFX + "foreign_task"
    mongo.tasks.delete_many({"id": fid})
    mongo.tasks.insert_one({
        "id": fid, "tenant_id": TENANT, "customer_id": "does-not-matter",
        "date": TODAY, "status": "pending", "assigned_staff_id": other["id"],
        "created_at": now_iso(), "source": PFX,
    })
    yield fid
    mongo.tasks.delete_many({"id": fid})


@pytest.fixture(scope="session")
def seeded_godown(mongo):
    gid = PFX + "godown"
    mongo.drop_locations.delete_many({"id": gid})
    mongo.drop_locations.insert_one({
        "id": gid, "tenant_id": TENANT, "name": PFX + "Godown A",
        "latitude": 10.8505, "longitude": 76.2705, "access": "private",
        "available_days": ["MON"], "start_time": "09:00", "end_time": "18:00",
        "created_at": now_iso(),
    })
    yield gid
    mongo.drop_locations.delete_many({"id": gid})


# ─────────── 1 · auto-break removal ───────────
class TestNoAutoBreak:
    def test_idle_session_stays_open(self, staff_client, mongo):
        sess = mongo.staff_duty_sessions.find_one({"staff_id": SAM_ID, "end_time": None})
        assert sess, "no open duty session to test with"
        old = sess.get("last_activity_ts")
        stale = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
        mongo.staff_duty_sessions.update_one({"id": sess["id"]},
                                            {"$set": {"last_activity_ts": stale}})
        try:
            r = staff_client.get(f"{API}/staff-app/me", timeout=30)
            assert r.status_code == 200, r.text[:300]
            body = r.json()
            after = mongo.staff_duty_sessions.find_one({"id": sess["id"]}, {"_id": 0})
            assert after["end_time"] is None, "session was auto-closed on idle"
            assert after.get("status") != "OFF_DUTY"
            assert body["duty"] is None or body["duty"].get("end_at") is None
            # workforce current endpoint agrees
            c = staff_client.get(f"{API}/workforce/duty/current", timeout=30)
            assert c.status_code == 200, c.text[:300]
            assert (c.json() or {}).get("status") != "OFF_DUTY"
        finally:
            mongo.staff_duty_sessions.update_one(
                {"id": sess["id"]},
                {"$set": {"last_activity_ts": old or now_iso()}})

    def test_idle_inactive_ms_still_accounted(self, staff_client, mongo):
        sess = mongo.staff_duty_sessions.find_one({"staff_id": SAM_ID, "end_time": None})
        old = sess.get("last_activity_ts")
        stale = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
        mongo.staff_duty_sessions.update_one({"id": sess["id"]},
                                            {"$set": {"last_activity_ts": stale}})
        try:
            c = staff_client.get(f"{API}/workforce/duty/current", timeout=30)
            assert c.status_code == 200
            data = c.json() or {}
            assert data.get("inactive_ms", 0) > 0, data
        finally:
            mongo.staff_duty_sessions.update_one(
                {"id": sess["id"]},
                {"$set": {"last_activity_ts": old or now_iso()}})


# ─────────── 2 · /staff-app/nearby ───────────
class TestNearby:
    KEYS = ["field_staff", "drop_locations", "godowns", "customers"]

    def test_shape_and_layers(self, staff_client, seeded_godown):
        r = staff_client.get(f"{API}/staff-app/nearby",
                             params={"lat": 8.4668, "lng": 77.0022, "radius_km": 10},
                             timeout=60)
        assert r.status_code == 200, r.text[:400]
        d = r.json()
        for k in self.KEYS:
            assert k in d and isinstance(d[k], list), f"missing array {k}"
        for k in self.KEYS:
            for item in d[k]:
                assert "lat" in item and "lng" in item and "km" in item, (k, item)
                assert isinstance(item["km"], (int, float))
                assert item["km"] <= 10.001, (k, item)
                assert "name" in item, (k, item)
        assert all(s["id"] != SAM_ID for s in d["field_staff"]), "self not excluded"
        assert all((s.get("activity") != "offline") for s in d["field_staff"])
        assert d["customers"], "expected at least one nearby customer for sam"

    def test_godown_split(self, staff_client, seeded_godown):
        r = staff_client.get(f"{API}/staff-app/nearby",
                             params={"lat": 10.8505, "lng": 76.2705, "radius_km": 5},
                             timeout=60)
        assert r.status_code == 200, r.text[:400]
        d = r.json()
        names = [g["name"] for g in d["godowns"]]
        assert PFX + "Godown A" in names, d["godowns"]
        assert PFX + "Godown A" not in [x["name"] for x in d["drop_locations"]]

    def test_radius_filtering(self, staff_client, seeded_godown):
        def total(radius):
            r = staff_client.get(f"{API}/staff-app/nearby",
                                 params={"lat": 8.4668, "lng": 77.0022,
                                         "radius_km": radius}, timeout=60)
            assert r.status_code == 200, r.text[:300]
            d = r.json()
            return sum(len(d[k]) for k in self.KEYS)
        small, big = total(10), total(50)
        assert big >= small, (small, big)
        assert big > small, f"radius had no effect small={small} big={big}"

    def test_invalid_gps(self, staff_client):
        r = staff_client.get(f"{API}/staff-app/nearby",
                             params={"lat": 200, "lng": 76.27}, timeout=30)
        assert r.status_code == 400, f"{r.status_code}: {r.text[:200]}"
        r2 = staff_client.get(f"{API}/staff-app/nearby",
                              params={"lat": 10.5, "lng": 500}, timeout=30)
        assert r2.status_code == 400, f"{r2.status_code}: {r2.text[:200]}"
        r3 = staff_client.get(f"{API}/staff-app/nearby",
                              params={"lat": "abc", "lng": 76.27}, timeout=30)
        assert r3.status_code in (400, 422), r3.status_code

    def test_requires_auth(self):
        r = requests.get(f"{API}/staff-app/nearby",
                         params={"lat": 10.85, "lng": 76.27}, timeout=30)
        assert r.status_code in (401, 403), r.status_code


# ─────────── 3 & 4 · customer-bags + collect-bulk ───────────
class TestCustomerBagsAndBulkCollect:
    def test_customer_bags_lists_in_house(self, staff_client, sam_task, seeded_bags):
        r = staff_client.get(f"{API}/staff-app/tasks/{sam_task['id']}/customer-bags",
                             timeout=30)
        assert r.status_code == 200, r.text[:400]
        d = r.json()
        assert d["customer_id"] == sam_task["customer_id"]
        codes = [b["qr_code"] for b in d["in_house"]]
        for i in range(3):
            assert f"{PFX}QR{i}" in codes, codes
        assert f"{PFX}QR_DONE" not in codes
        assert f"{PFX}QR_OTHER" not in codes
        t = d["totals"]
        assert t["total_at_customer"] == len(d["in_house"])
        assert t["delivered"] >= 3
        assert t["collected_ever"] >= 1
        assert set(t) == {"total_at_customer", "assigned", "delivered",
                          "collected_ever", "collected_today"}

    def test_foreign_task_denied(self, staff_client, foreign_task):
        r = staff_client.get(f"{API}/staff-app/tasks/{foreign_task}/customer-bags",
                             timeout=30)
        assert r.status_code in (403, 404), r.status_code

    def test_collect_bulk_mixed_batch(self, staff_client, mongo, sam_task, seeded_bags):
        payload = {"items": [{"qr_code": f"{PFX}QR0", "weight_kg": 2.5},
                             {"qr_code": f"{PFX}QR1"},
                             {"qr_code": f"{PFX}QR2", "weight_kg": 1.0},
                             {"qr_code": f"{PFX}QR_OTHER"},
                             {"qr_code": f"{PFX}QR_DONE"},
                             {"qr_code": f"{PFX}NOPE"}],
                   "latitude": 8.4669, "longitude": 77.0023}
        before = staff_client.get(
            f"{API}/staff-app/tasks/{sam_task['id']}/customer-bags", timeout=30).json()
        r = staff_client.post(f"{API}/staff-app/tasks/{sam_task['id']}/collect-bulk",
                              json=payload, timeout=60)
        assert r.status_code == 200, r.text[:500]
        d = r.json()
        assert d["collected_count"] == 3, d
        assert d["skipped_count"] == 3, d
        assert d["total_weight_kg"] == pytest.approx(2.5 + 1.5 + 1.0)
        reasons = {s["qr_code"]: s["reason"] for s in d["skipped"]}
        assert reasons[f"{PFX}QR_OTHER"] == "belongs to another customer", reasons
        assert "already" in reasons[f"{PFX}QR_DONE"], reasons
        assert reasons[f"{PFX}NOPE"] == "not_found", reasons

        # (a) task auto-started
        task = mongo.tasks.find_one({"id": sam_task["id"]}, {"_id": 0})
        assert task["status"] == "in_progress", task["status"]
        # (b)+(c) bag doc + chain of custody
        for i, w in ((0, 2.5), (1, 1.5), (2, 1.0)):
            bag = mongo.qr_bags.find_one({"qr_code": f"{PFX}QR{i}"}, {"_id": 0})
            assert bag["status"] == "collected"
            assert bag["collected_by"] == SAM_ID
            assert bag["collected_at"]
            assert bag["collected_weight_kg"] == pytest.approx(w)
            assert bag["task_id"] == sam_task["id"]
            coc = bag.get("chain_of_custody") or []
            assert any(e.get("event") == "collected" and e.get("actor_id") == SAM_ID
                       for e in coc), coc
        # (d) staff tracking updated
        trk = mongo.staff_tracking.find_one({"staff_id": SAM_ID}, {"_id": 0})
        assert round(trk["latitude"], 4) == 8.4669
        assert round(trk["longitude"], 4) == 77.0023
        # totals refresh
        after = staff_client.get(
            f"{API}/staff-app/tasks/{sam_task['id']}/customer-bags", timeout=30).json()
        codes = [b["qr_code"] for b in after["in_house"]]
        for i in range(3):
            assert f"{PFX}QR{i}" not in codes, codes
        assert after["totals"]["collected_today"] >= before["totals"]["collected_today"] + 3
        assert after["totals"]["collected_ever"] >= before["totals"]["collected_ever"] + 3

    def test_empty_items_rejected(self, staff_client, sam_task):
        r = staff_client.post(f"{API}/staff-app/tasks/{sam_task['id']}/collect-bulk",
                              json={"items": [], "latitude": 8.46, "longitude": 77.0},
                              timeout=30)
        assert r.status_code == 400, f"{r.status_code}: {r.text[:200]}"

    def test_break_blocks_collect(self, staff_client, mongo, sam_task):
        mongo.qr_bags.update_one({"qr_code": f"{PFX}QR0"},
                                 {"$set": {"status": "delivered"}})
        b = staff_client.post(f"{API}/workforce/duty/break", timeout=30)
        assert b.status_code == 200, b.text[:200]
        try:
            r = staff_client.post(f"{API}/staff-app/tasks/{sam_task['id']}/collect-bulk",
                                  json={"items": [{"qr_code": f"{PFX}QR0"}],
                                        "latitude": 8.46, "longitude": 77.0},
                                  timeout=30)
            assert r.status_code == 403, f"{r.status_code}: {r.text[:200]}"
        finally:
            staff_client.post(f"{API}/workforce/duty/resume", timeout=30)
        bag = mongo.qr_bags.find_one({"qr_code": f"{PFX}QR0"}, {"_id": 0})
        assert bag["status"] == "delivered", "bag collected while on break"

    def test_foreign_task_collect_denied(self, staff_client, foreign_task, seeded_bags):
        r = staff_client.post(f"{API}/staff-app/tasks/{foreign_task}/collect-bulk",
                              json={"items": [{"qr_code": f"{PFX}QR1"}],
                                    "latitude": 8.46, "longitude": 77.0}, timeout=30)
        assert r.status_code in (403, 404), r.status_code


# ─────────── 5 · regression ───────────
class TestRegression:
    def test_staff_tasks_list(self, staff_client, sam_task):
        r = staff_client.get(f"{API}/staff-app/tasks", timeout=30)
        assert r.status_code == 200, r.text[:300]
        body = r.json()
        rows = body if isinstance(body, list) else body.get("tasks", [])
        assert isinstance(rows, list)

    def test_staff_summary(self, staff_client):
        r = staff_client.get(f"{API}/staff-app/summary", timeout=30)
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        assert "tasks" in d and "bags_collected" in d

    def test_vehicles_label_field(self, staff_client, mongo):
        v = mongo.vehicles.find_one({"tenant_id": TENANT}, {"_id": 0})
        if not v:
            pytest.skip("no vehicles")
        assert "vehicle_no" in v, list(v)[:15]
