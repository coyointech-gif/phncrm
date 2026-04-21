"""
Backend regression tests for Rescigo Health Admin API.
Covers: Auth + RBAC, Master (locations/zones/schedules/drop-locations),
Pricing CRUD + calculator, Customer (admin + public OTP/register), Dashboard,
Audit logs, and brute force protection.
"""
import os
import uuid
import time
import requests
import pytest

BASE_URL = os.environ.get(
    "REACT_APP_BACKEND_URL",
    "https://rescigo-master-panel.preview.emergentagent.com",
).rstrip("/")
API = f"{BASE_URL}/api"

ADMIN = ("admin@rescigo.health", "Admin@123")
MANAGER = ("manager@rescigo.health", "Manager@123")
OFFICE = ("office@rescigo.health", "Office@123")


# -------------------- Fixtures --------------------
def _login(email, password):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=30)
    assert r.status_code == 200, f"Login failed for {email}: {r.status_code} {r.text}"
    return r.json()["access_token"]


@pytest.fixture(scope="session")
def admin_token():
    return _login(*ADMIN)


@pytest.fixture(scope="session")
def manager_token():
    return _login(*MANAGER)


@pytest.fixture(scope="session")
def office_token():
    return _login(*OFFICE)


def H(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


# -------------------- Health + Auth --------------------
class TestHealth:
    def test_health(self):
        r = requests.get(f"{API}/health", timeout=15)
        assert r.status_code == 200
        assert r.json().get("status") == "ok"


class TestAuth:
    def test_admin_login(self):
        r = requests.post(f"{API}/auth/login",
                          json={"email": ADMIN[0], "password": ADMIN[1]}, timeout=15)
        assert r.status_code == 200
        data = r.json()
        assert "access_token" in data and len(data["access_token"]) > 20
        assert data["user"]["email"] == ADMIN[0]
        assert data["user"]["role"] == "admin"
        assert "password_hash" not in data["user"]

    def test_manager_login(self):
        r = requests.post(f"{API}/auth/login",
                          json={"email": MANAGER[0], "password": MANAGER[1]}, timeout=15)
        assert r.status_code == 200
        assert r.json()["user"]["role"] == "manager"

    def test_office_login(self):
        r = requests.post(f"{API}/auth/login",
                          json={"email": OFFICE[0], "password": OFFICE[1]}, timeout=15)
        assert r.status_code == 200
        assert r.json()["user"]["role"] == "office_staff"

    def test_invalid_login(self):
        r = requests.post(f"{API}/auth/login",
                          json={"email": ADMIN[0], "password": "wrong-password-xx"}, timeout=15)
        assert r.status_code == 401

    def test_me_requires_auth(self):
        r = requests.get(f"{API}/auth/me", timeout=15)
        assert r.status_code == 401

    def test_me_returns_user(self, admin_token):
        r = requests.get(f"{API}/auth/me", headers=H(admin_token), timeout=15)
        assert r.status_code == 200
        body = r.json()
        assert body["email"] == ADMIN[0]
        assert body["tenant_id"] == "tenant_rescigo_default"


class TestBruteForce:
    """5 failed logins from same IP:email -> 429."""
    def test_lockout_after_5(self):
        email = f"bf_test_{uuid.uuid4().hex[:6]}@example.com"
        codes = []
        for _ in range(6):
            r = requests.post(f"{API}/auth/login",
                              json={"email": email, "password": "x"}, timeout=15)
            codes.append(r.status_code)
        # Not guaranteed exact order because client IP is behind proxy (shared for this test),
        # but at least one 429 must appear.
        assert 429 in codes, f"Expected 429 after 5 fails, got {codes}"


# -------------------- RBAC --------------------
class TestRBAC:
    def test_office_cannot_create_location(self, office_token):
        r = requests.post(f"{API}/locations",
                          headers=H(office_token),
                          json={"name": "RBAC-Test", "type": "state"}, timeout=15)
        assert r.status_code == 403

    def test_office_cannot_create_service(self, office_token):
        r = requests.post(f"{API}/services",
                          headers=H(office_token),
                          json={"name": "RBAC-SVC", "type": "regular", "base_charge": 10}, timeout=15)
        assert r.status_code == 403

    def test_office_can_read_locations(self, office_token):
        r = requests.get(f"{API}/locations", headers=H(office_token), timeout=15)
        assert r.status_code == 200

    def test_office_cannot_view_audit_logs(self, office_token):
        r = requests.get(f"{API}/audit-logs", headers=H(office_token), timeout=15)
        assert r.status_code == 403

    def test_manager_cannot_delete_location(self, manager_token, admin_token):
        # create a throwaway state as admin, then try delete as manager
        r = requests.post(f"{API}/locations", headers=H(admin_token),
                          json={"name": f"TEST_DEL_{uuid.uuid4().hex[:6]}", "type": "state"}, timeout=15)
        assert r.status_code == 200
        lid = r.json()["id"]
        dr = requests.delete(f"{API}/locations/{lid}", headers=H(manager_token), timeout=15)
        assert dr.status_code == 403
        # cleanup
        requests.delete(f"{API}/locations/{lid}", headers=H(admin_token), timeout=15)


# -------------------- Dashboard --------------------
class TestDashboard:
    def test_kpis(self, admin_token):
        r = requests.get(f"{API}/dashboard/kpis", headers=H(admin_token), timeout=15)
        assert r.status_code == 200
        data = r.json()
        for key in ("total_customers", "locations", "zones", "staff", "waste_types",
                    "drop_points", "audit_events", "customers_by_status"):
            assert key in data
        assert data["locations"] >= 10  # seeded: 1 state + 2 district + 1 lsgd + 6 wards
        assert data["staff"] >= 3
        assert data["waste_types"] >= 6


# -------------------- Locations Hierarchy --------------------
class TestLocations:
    def test_tree_has_seeded_kerala(self, admin_token):
        r = requests.get(f"{API}/locations/tree", headers=H(admin_token), timeout=15)
        assert r.status_code == 200
        tree = r.json()
        names = [n["name"] for n in tree]
        assert "Kerala" in names
        kerala = next(n for n in tree if n["name"] == "Kerala")
        assert any(c["name"] == "Ernakulam" for c in kerala["children"])

    def test_ward_without_lsgd_parent_rejected(self, admin_token):
        r = requests.post(f"{API}/locations", headers=H(admin_token),
                          json={"name": "Bad Ward", "type": "ward"}, timeout=15)
        assert r.status_code == 400

    def test_full_hierarchy_create_and_delete(self, admin_token):
        tag = uuid.uuid4().hex[:6]
        # state
        s = requests.post(f"{API}/locations", headers=H(admin_token),
                          json={"name": f"TEST_S_{tag}", "type": "state"}, timeout=15).json()
        # district
        d = requests.post(f"{API}/locations", headers=H(admin_token),
                          json={"name": f"TEST_D_{tag}", "type": "district",
                                "parent_id": s["id"]}, timeout=15).json()
        # lsgd
        l_ = requests.post(f"{API}/locations", headers=H(admin_token),
                           json={"name": f"TEST_L_{tag}", "type": "lsgd",
                                 "parent_id": d["id"]}, timeout=15).json()
        # ward
        w = requests.post(f"{API}/locations", headers=H(admin_token),
                          json={"name": f"TEST_W_{tag}", "type": "ward",
                                "parent_id": l_["id"]}, timeout=15).json()
        assert all("id" in x for x in [s, d, l_, w])

        # delete parent with child -> 400
        r = requests.delete(f"{API}/locations/{s['id']}", headers=H(admin_token), timeout=15)
        assert r.status_code == 400

        # cascade cleanup leaf-first
        for lid in [w["id"], l_["id"], d["id"], s["id"]]:
            rr = requests.delete(f"{API}/locations/{lid}", headers=H(admin_token), timeout=15)
            assert rr.status_code == 200


# -------------------- Health Zones --------------------
class TestZones:
    def test_zone_ward_uniqueness(self, admin_token):
        # get a ward
        wards = requests.get(f"{API}/locations?type=ward", headers=H(admin_token), timeout=15).json()
        assert len(wards) > 0
        wid = wards[0]["id"]
        tag = uuid.uuid4().hex[:6]
        r1 = requests.post(f"{API}/zones", headers=H(admin_token),
                           json={"name": f"TEST_Z1_{tag}", "ward_ids": [wid]}, timeout=15)
        assert r1.status_code == 200
        zid1 = r1.json()["id"]
        r2 = requests.post(f"{API}/zones", headers=H(admin_token),
                           json={"name": f"TEST_Z2_{tag}", "ward_ids": [wid]}, timeout=15)
        assert r2.status_code == 400
        # cleanup
        requests.delete(f"{API}/zones/{zid1}", headers=H(admin_token), timeout=15)


# -------------------- Schedules --------------------
class TestSchedules:
    def test_schedule_requires_days(self, admin_token):
        r = requests.post(f"{API}/schedules", headers=H(admin_token),
                          json={"ward_id": "x", "days": [], "start_time": "06:00",
                                "end_time": "10:00"}, timeout=15)
        assert r.status_code == 400

    def test_schedule_requires_zone_or_ward(self, admin_token):
        r = requests.post(f"{API}/schedules", headers=H(admin_token),
                          json={"days": ["Mon"], "start_time": "06:00", "end_time": "10:00"},
                          timeout=15)
        assert r.status_code == 400


# -------------------- Drop Locations --------------------
class TestDropLocation:
    def test_invalid_gps(self, admin_token):
        r = requests.post(f"{API}/drop-locations", headers=H(admin_token),
                          json={"name": "X", "latitude": 999.0, "longitude": 0.0}, timeout=15)
        assert r.status_code == 400


# -------------------- Pricing --------------------
class TestPricing:
    def test_list_services(self, admin_token):
        r = requests.get(f"{API}/services", headers=H(admin_token), timeout=15)
        assert r.status_code == 200
        assert len(r.json()) >= 3

    def test_list_waste_types(self, admin_token):
        r = requests.get(f"{API}/waste-types", headers=H(admin_token), timeout=15)
        assert r.status_code == 200
        assert len(r.json()) >= 6

    def test_distance_singleton_get(self, admin_token):
        r = requests.get(f"{API}/pricing/distance", headers=H(admin_token), timeout=15)
        assert r.status_code == 200
        data = r.json()
        assert "base_distance" in data and "price_per_km" in data

    def test_distance_upsert(self, admin_token):
        # set
        r = requests.post(f"{API}/pricing/distance", headers=H(admin_token),
                          json={"base_distance": 3.0, "price_per_km": 12.0}, timeout=15)
        assert r.status_code == 200
        r2 = requests.get(f"{API}/pricing/distance", headers=H(admin_token), timeout=15)
        data = r2.json()
        assert data["base_distance"] == 3.0
        assert data["price_per_km"] == 12.0

    def test_calculate_price_breakdown(self, admin_token):
        services = requests.get(f"{API}/services", headers=H(admin_token), timeout=15).json()
        wastes = requests.get(f"{API}/waste-types", headers=H(admin_token), timeout=15).json()
        regular = next((s for s in services if s["type"] == "regular"), services[0])
        plastic = wastes[0]

        payload = {
            "service_type_id": regular["id"],
            "waste_lines": [{"waste_type_id": plastic["id"], "quantity_kg": 2.0}],
            "distance_km": 8.0,  # base 3km -> 5km billable * 12 = 60
            "products": [],
            "extra_charge_ids": [],
        }
        r = requests.post(f"{API}/calculate-price", headers=H(admin_token),
                          json=payload, timeout=15)
        assert r.status_code == 200
        b = r.json()
        expected_waste = round(float(plastic["rate_per_kg"]) * 2.0, 2)
        expected_service = round(float(regular["base_charge"]), 2)
        expected_distance = round(max(0, 8.0 - 3.0) * 12.0, 2)
        expected_total = round(expected_waste + expected_service + expected_distance, 2)
        assert b["waste"] == expected_waste
        assert b["service"] == expected_service
        assert b["distance"] == expected_distance
        assert b["total"] == expected_total

    def test_calculate_invalid_waste(self, admin_token):
        r = requests.post(f"{API}/calculate-price", headers=H(admin_token),
                          json={"waste_lines": [{"waste_type_id": "bad", "quantity_kg": 1}]},
                          timeout=15)
        assert r.status_code == 400


# -------------------- Customer (Admin) --------------------
class TestCustomer:
    created_id = None
    phone = f"9{int(time.time())%10**9:09d}"

    def test_admin_create_customer(self, admin_token):
        r = requests.post(f"{API}/customers", headers=H(admin_token),
                          json={"name": "TEST_Alice",
                                "phone": TestCustomer.phone,
                                "latitude": 10.0, "longitude": 76.3,
                                "waste_types": []}, timeout=15)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["status"] == "approved"
        assert data["source"] == "admin"
        TestCustomer.created_id = data["id"]

    def test_duplicate_phone_rejected(self, admin_token):
        r = requests.post(f"{API}/customers", headers=H(admin_token),
                          json={"name": "TEST_Dupe",
                                "phone": TestCustomer.phone,
                                "latitude": 10.0, "longitude": 76.3}, timeout=15)
        assert r.status_code == 400

    def test_invalid_gps_rejected(self, admin_token):
        r = requests.post(f"{API}/customers", headers=H(admin_token),
                          json={"name": "TEST_Bad",
                                "phone": f"8{int(time.time())%10**9:09d}",
                                "latitude": 999, "longitude": 0}, timeout=15)
        assert r.status_code == 400

    def test_list_customers(self, admin_token):
        r = requests.get(f"{API}/customers", headers=H(admin_token), timeout=15)
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_verify_customer(self, admin_token):
        assert TestCustomer.created_id
        r = requests.post(f"{API}/customers/{TestCustomer.created_id}/verify",
                          headers=H(admin_token),
                          json={"decision": "rejected", "note": "test"}, timeout=15)
        assert r.status_code == 200
        # GET back
        g = requests.get(f"{API}/customers/{TestCustomer.created_id}",
                         headers=H(admin_token), timeout=15).json()
        assert g["status"] == "rejected"

    def test_delete_customer(self, admin_token):
        if TestCustomer.created_id:
            r = requests.delete(f"{API}/customers/{TestCustomer.created_id}",
                                headers=H(admin_token), timeout=15)
            assert r.status_code == 200


# -------------------- Public OTP + Register --------------------
class TestPublicOTP:
    phone = f"7{int(time.time())%10**9:09d}"

    def test_otp_flow(self):
        # request
        r = requests.post(f"{API}/public/otp/request",
                          json={"phone": TestPublicOTP.phone}, timeout=15)
        assert r.status_code == 200
        otp = r.json()["dev_otp"]
        assert len(otp) == 6

        # register without verify -> 400
        r_bad = requests.post(f"{API}/public/register",
                              json={"name": "TEST_Pub", "phone": TestPublicOTP.phone,
                                    "latitude": 10.0, "longitude": 76.0, "otp": otp},
                              timeout=15)
        assert r_bad.status_code == 400

        # verify
        rv = requests.post(f"{API}/public/otp/verify",
                           json={"phone": TestPublicOTP.phone, "otp": otp}, timeout=15)
        assert rv.status_code == 200

        # register
        rr = requests.post(f"{API}/public/register",
                           json={"name": "TEST_Pub", "phone": TestPublicOTP.phone,
                                 "latitude": 10.0, "longitude": 76.0, "otp": otp}, timeout=15)
        assert rr.status_code == 200, rr.text
        assert rr.json()["status"] == "pending"
        assert rr.json()["source"] == "self"

    def test_invalid_otp(self):
        p = f"6{int(time.time())%10**9:09d}"
        requests.post(f"{API}/public/otp/request", json={"phone": p}, timeout=15)
        r = requests.post(f"{API}/public/otp/verify",
                          json={"phone": p, "otp": "000000"}, timeout=15)
        assert r.status_code == 400


# -------------------- Audit Logs --------------------
class TestAuditLogs:
    def test_audit_entries_exist(self, admin_token):
        r = requests.get(f"{API}/audit-logs", headers=H(admin_token), timeout=15)
        assert r.status_code == 200
        logs = r.json()
        assert isinstance(logs, list)
        assert len(logs) > 0
        for entry in logs[:3]:
            assert "action" in entry
            assert "timestamp" in entry
            assert "actor" in entry
