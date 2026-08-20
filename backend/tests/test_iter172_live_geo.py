"""Iter 172 — Live Operations geo layers.

Covers:
  * GET /api/live/customer-locations (new)
  * GET /api/live/staff-locations (regression: `phone` field added)
  * Spot-check regressions from iter 170/171 (staff-app nearby etc.)
"""
import json
import math
import os
from pathlib import Path

import pytest
import requests
from dotenv import dotenv_values

frontend_env = dotenv_values("/app/frontend/.env")
base_url = os.environ.get("REACT_APP_BACKEND_URL") or frontend_env.get("REACT_APP_BACKEND_URL")
if not base_url:
    raise RuntimeError("REACT_APP_BACKEND_URL missing")
BASE_URL = base_url.rstrip("/")
API = BASE_URL + "/api"

TOKEN_FILE = Path("/app/test_reports/token_iter167.json")


@pytest.fixture(scope="session")
def admin_token():
    if not TOKEN_FILE.exists():
        pytest.fail("admin token file missing — run /app/test_reports/gen_token_iter167.py")
    tok = json.loads(TOKEN_FILE.read_text())["token"]
    r = requests.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {tok}"}, timeout=30)
    if r.status_code != 200:
        pytest.fail(f"admin token invalid: {r.status_code} {r.text[:200]}")
    return tok


@pytest.fixture(scope="session")
def admin(admin_token):
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {admin_token}",
                      "Content-Type": "application/json"})
    return s


@pytest.fixture(scope="session")
def staff_token():
    """Field staff `sam` via public OTP login."""
    phone = "9447739059"
    r = requests.post(f"{API}/public/staff/login/otp", json={"phone": phone}, timeout=30)
    if r.status_code != 200:
        pytest.fail(f"staff otp request failed {r.status_code}: {r.text[:200]}")
    otp = r.json().get("dev_otp")
    if not otp:
        pytest.skip("no dev_otp returned; cannot log in as field staff")
    v = requests.post(f"{API}/public/staff/login/verify",
                      json={"phone": phone, "otp": otp}, timeout=30)
    if v.status_code != 200:
        pytest.fail(f"staff otp verify failed {v.status_code}: {v.text[:200]}")
    return v.json()["token"]


# ---------------- /live/customer-locations ----------------
class TestCustomerLocations:
    def test_requires_auth(self):
        r = requests.get(f"{API}/live/customer-locations", timeout=30)
        assert r.status_code in (401, 403), r.text[:200]

    def test_shape_and_valid_coords(self, admin):
        r = admin.get(f"{API}/live/customer-locations", timeout=60)
        assert r.status_code == 200, r.text[:300]
        # raw body must not contain NaN/Infinity (invalid JSON literals)
        assert "NaN" not in r.text and "Infinity" not in r.text
        rows = r.json()
        assert isinstance(rows, list)
        assert len(rows) > 0, "no customer geo rows returned"
        keys = {"id", "name", "phone", "customer_code", "priority_tier",
                "latitude", "longitude", "responsible_field_staff_id",
                "responsible_field_staff_name"}
        for row in rows:
            assert keys.issubset(set(row.keys())), f"missing keys: {keys - set(row.keys())}"
            assert "_id" not in row
            assert isinstance(row["latitude"], (int, float))
            assert isinstance(row["longitude"], (int, float))
            assert not math.isnan(row["latitude"]) and not math.isnan(row["longitude"])
            assert -90 <= row["latitude"] <= 90
            assert -180 <= row["longitude"] <= 180

    def test_matches_db_expectation(self, admin):
        """Every returned row must resolve to a customer whose stored coords
        (direct or last_location fallback) equal the response values."""
        from motor.motor_asyncio import AsyncIOMotorClient  # noqa: F401  (env sanity)
        from pymongo import MongoClient
        from dotenv import load_dotenv
        load_dotenv("/app/backend/.env")
        cli = MongoClient(os.environ["MONGO_URL"])
        db = cli[os.environ["DB_NAME"]]
        rows = admin.get(f"{API}/live/customer-locations", timeout=60).json()
        sample = rows[:25]
        fallback_seen = 0
        for row in sample:
            c = db.customers.find_one({"id": row["id"]}, {"_id": 0})
            assert c is not None, f"customer {row['id']} not found in DB"
            if c.get("latitude") not in (None, "", 0):
                assert abs(float(c["latitude"]) - row["latitude"]) < 1e-6
            else:
                ll = c.get("last_location") or c.get("location") or {}
                lat = ll.get("lat") or ll.get("latitude")
                assert lat is not None, f"row {row['id']} has no coord source"
                assert abs(float(lat) - row["latitude"]) < 1e-6
                fallback_seen += 1
        print(f"checked {len(sample)} rows; {fallback_seen} used last_location fallback")

    def test_fallback_to_last_location(self, admin):
        """Seed a TEST_ customer with only last_location and assert it surfaces."""
        import uuid
        from pymongo import MongoClient
        from dotenv import load_dotenv
        load_dotenv("/app/backend/.env")
        cli = MongoClient(os.environ["MONGO_URL"])
        db = cli[os.environ["DB_NAME"]]
        cid = "TEST_iter172_" + uuid.uuid4().hex[:8]
        doc = {
            "id": cid, "tenant_id": "tenant_rescigo_default",
            "name": "TEST_iter172 fallback", "phone": "9000000172",
            "customer_code": "TEST172", "status": "approved",
            "priority_tier": "VIP",
            "last_location": {"lat": 8.4668, "lng": 77.0022},
        }
        db.customers.insert_one(doc)
        # also a coord-less customer that must be skipped
        cid2 = cid + "_nocoord"
        db.customers.insert_one({**{k: v for k, v in doc.items()
                                    if k not in ("last_location", "_id")},
                                 "id": cid2, "name": "TEST_iter172 nocoord"})
        try:
            rows = admin.get(f"{API}/live/customer-locations", timeout=60).json()
            byid = {r["id"]: r for r in rows}
            assert cid in byid, "last_location fallback customer not returned"
            assert abs(byid[cid]["latitude"] - 8.4668) < 1e-6
            assert abs(byid[cid]["longitude"] - 77.0022) < 1e-6
            assert byid[cid]["priority_tier"] == "VIP"
            assert cid2 not in byid, "customer without coords should be skipped"
        finally:
            db.customers.delete_many({"id": {"$in": [cid, cid2]}})


# ---------------- /live/staff-locations ----------------
class TestStaffLocations:
    def test_phone_field_present(self, admin):
        r = admin.get(f"{API}/live/staff-locations", timeout=60)
        assert r.status_code == 200, r.text[:300]
        rows = r.json()
        assert isinstance(rows, list)
        if not rows:
            pytest.skip("no staff_tracking rows in DB")
        for row in rows:
            for k in ("staff_id", "staff_name", "role", "activity",
                      "latitude", "longitude", "updated_at", "phone"):
                assert k in row, f"missing {k} in staff-locations row"
            assert "_id" not in row
        print("staff rows:", len(rows), "with phone:",
              sum(1 for r_ in rows if r_.get("phone")))

    def test_ping_then_reflected(self, admin):
        rows = admin.get(f"{API}/live/staff-locations", timeout=60).json()
        if not rows:
            pytest.skip("no staff rows")
        sid = rows[0]["staff_id"]
        p = admin.post(f"{API}/live/ping", json={"staff_id": sid, "latitude": 8.4701,
                                                "longitude": 77.0051, "activity": "active"},
                       timeout=30)
        assert p.status_code == 200, p.text[:200]
        again = admin.get(f"{API}/live/staff-locations", timeout=60).json()
        row = next(r for r in again if r["staff_id"] == sid)
        assert abs(row["latitude"] - 8.4701) < 1e-6
        assert row["activity"] == "active"

    def test_ping_rejects_bad_gps(self, admin):
        r = admin.post(f"{API}/live/ping", json={"staff_id": "x", "latitude": 999,
                                                "longitude": 0}, timeout=30)
        assert r.status_code == 400


# ---------------- iter 170/171 regression spot-checks ----------------
class TestRegressionSpotCheck:
    def test_kpis(self, admin):
        r = admin.get(f"{API}/live/kpis", timeout=60)
        assert r.status_code == 200
        assert "total_tasks" in r.json()

    def test_staff_nearby_four_layers(self, staff_token):
        r = requests.get(f"{API}/staff-app/nearby?lat=8.4668&lng=77.0022&radius_km=5",
                         headers={"Authorization": f"Bearer {staff_token}"}, timeout=60)
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        for k in ("field_staff", "drop_locations", "godowns", "customers"):
            assert k in d and isinstance(d[k], list), f"missing layer {k}"

    def test_staff_tasks_200(self, staff_token):
        r = requests.get(f"{API}/staff-app/tasks",
                         headers={"Authorization": f"Bearer {staff_token}"}, timeout=60)
        assert r.status_code == 200, r.text[:300]
