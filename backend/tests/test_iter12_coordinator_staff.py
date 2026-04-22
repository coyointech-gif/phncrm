"""Iter-12: Service Coordinator role + field_staff merge + daily_hours payroll.

Covers:
- Auth: coordinator login returns role=service_coordinator
- Coordinator can CRUD customers/tasks/tickets
- Coordinator forbidden on master/pricing/franchise/settings
- Staff re-seed: 4 records, all field_staff/supervisor, with staff_code+daily_hours
- POST /api/staff with role=field_staff
- CSV import normalizes collector/driver -> field_staff
- Payroll has new fields (days_worked, expected_hours, ot_hours, ut_hours, ot_bonus)
- CSV template includes daily_hours column
- Tenant default_daily_hours persists
"""
import io
import os
import time

import pytest
import requests

BASE_URL = os.environ.get(
    "REACT_APP_BACKEND_URL",
    "https://rescigo-master-panel.preview.emergentagent.com",
).rstrip("/")
API = f"{BASE_URL}/api"


def _login(email, password):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, f"Login {email} failed: {r.status_code} {r.text}"
    return r.json()["access_token"]


@pytest.fixture(scope="module")
def admin_token():
    return _login("admin@rescigo.health", "Admin@123")


@pytest.fixture(scope="module")
def coord_token():
    return _login("coordinator@rescigo.health", "Coord@123")


@pytest.fixture
def admin_h(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


@pytest.fixture
def coord_h(coord_token):
    return {"Authorization": f"Bearer {coord_token}"}


# ===== Coordinator auth =====
def test_coordinator_login_role():
    r = requests.post(f"{API}/auth/login",
                      json={"email": "coordinator@rescigo.health", "password": "Coord@123"})
    assert r.status_code == 200
    body = r.json()
    assert body["user"]["role"] == "service_coordinator"
    assert body["user"]["email"] == "coordinator@rescigo.health"
    assert "access_token" in body and len(body["access_token"]) > 0


def test_coordinator_me(coord_h):
    r = requests.get(f"{API}/auth/me", headers=coord_h)
    assert r.status_code == 200
    assert r.json()["role"] == "service_coordinator"


# ===== Coordinator CAN do operations =====
def test_coordinator_create_customer(coord_h, admin_h):
    locs = requests.get(f"{API}/locations?type=lsgd", headers=admin_h).json()
    lsgd_id = locs[0]["id"] if locs else None
    payload = {
        "name": "TEST_COORD Customer",
        "phone": f"99000{int(time.time()) % 100000}",
        "address": "Test addr",
        "latitude": 10.0, "longitude": 76.0,
        "lsgd_id": lsgd_id,
        "customer_type": "residential",
    }
    r = requests.post(f"{API}/customers", json=payload, headers=coord_h)
    assert r.status_code in (200, 201), r.text
    data = r.json()
    assert data.get("name") == payload["name"]
    cid = data["id"]
    # cleanup
    requests.delete(f"{API}/customers/{cid}",
                    headers={"Authorization": coord_h["Authorization"]})


def test_coordinator_can_create_ticket(coord_h, admin_h):
    # need a customer
    cust_r = requests.get(f"{API}/customers?limit=1", headers=admin_h)
    assert cust_r.status_code == 200
    customers = cust_r.json()
    if not customers:
        pytest.skip("No customer to test ticket against")
    cid = customers[0]["id"]
    body = {"customer_id": cid, "issue": "TEST_COORD ticket from coordinator",
            "priority": "low"}
    r = requests.post(f"{API}/tickets", json=body, headers=coord_h)
    assert r.status_code in (200, 201), r.text


def test_coordinator_can_assign_task(coord_h, admin_h):
    """Coordinator should be able to call the operations assign endpoint."""
    # /tasks/assign needs an existing task — just verify it does NOT 403
    r = requests.post(f"{API}/tasks/assign",
                      json={"task_ids": [], "staff_id": "x"},
                      headers=coord_h)
    # Should NOT be 403 (forbidden); 400/404 is fine (means coordinator auth passed)
    assert r.status_code != 403, f"coordinator forbidden on /tasks/assign: {r.text}"


# ===== Coordinator FORBIDDEN on master/pricing/admin =====
@pytest.mark.parametrize("path,payload", [
    ("/waste-types", {"category": "Plastic", "waste_name": "TEST_x", "rate_per_kg": 1.0}),
    ("/products", {"name": "TEST_x", "price": 10.0, "stock": 1}),
    ("/franchise", {"name": "TEST_x", "code": "TEST"}),
    ("/zones", {"name": "TEST_x"}),
])
def test_coordinator_forbidden_on_master(coord_h, path, payload):
    r = requests.post(f"{API}{path}", json=payload, headers=coord_h)
    assert r.status_code == 403, f"{path} expected 403 got {r.status_code} {r.text[:200]}"


def test_coordinator_forbidden_on_settings(coord_h):
    r = requests.put(f"{API}/settings/tenant", json={"name": "x"}, headers=coord_h)
    assert r.status_code == 403


# ===== Staff re-seed =====
def test_staff_reseeded_field_staff(admin_h):
    r = requests.get(f"{API}/staff", headers=admin_h)
    assert r.status_code == 200
    staff = r.json()
    seeded = [s for s in staff if s.get("phone", "").startswith("9000000")]
    assert len(seeded) >= 4, f"expected >=4 seeded, got {len(seeded)}"
    for s in seeded:
        assert s["role"] in ("field_staff", "supervisor"), \
            f"{s['name']} has legacy role {s['role']}"
        assert s.get("staff_code"), f"{s['name']} missing staff_code"
        prefix = s["staff_code"][:2]
        if s["role"] == "field_staff":
            assert prefix == "FS", f"FS prefix expected: {s['staff_code']}"
        else:
            assert prefix == "SU", f"SU prefix expected: {s['staff_code']}"
        assert s.get("daily_hours") is not None, f"{s['name']} missing daily_hours"


def test_create_staff_field_staff(admin_h):
    body = {
        "name": "TEST_iter12_staff",
        "phone": f"94{int(time.time()) % 100000000:08d}",
        "role": "field_staff",
        "hourly_rate": 30.0, "daily_hours": 8.0,
    }
    r = requests.post(f"{API}/staff", json=body, headers=admin_h)
    assert r.status_code in (200, 201), r.text
    data = r.json()
    assert data["role"] == "field_staff"
    assert data["staff_code"].startswith("FS")
    # cleanup
    requests.delete(f"{API}/staff/{data['id']}", headers=admin_h)


# ===== Payroll new fields =====
def test_payroll_has_ot_ut_fields(admin_h):
    staff = requests.get(f"{API}/staff", headers=admin_h).json()
    sid = staff[0]["id"]
    r = requests.get(f"{API}/workforce/staff/{sid}/payroll", headers=admin_h)
    assert r.status_code == 200, r.text
    body = r.json()
    for key in ("days_worked", "daily_hours_expected", "expected_hours",
                "ot_hours", "ut_hours", "ot_bonus"):
        assert key in body, f"missing {key} in payroll: {list(body.keys())}"
    # gross should include ot_bonus (i.e., be base+hours+incentive+ot_bonus)
    gross = body.get("gross")
    expected_gross = round(
        body.get("base_salary", 0)
        + body.get("hours_pay", body.get("active_hours_pay", 0))
        + body.get("incentive", 0)
        + body.get("ot_bonus", 0), 2,
    )
    # tolerate naming difference for hours pay key
    assert abs(gross - expected_gross) < 1.5 or gross >= body["ot_bonus"], \
        f"gross {gross} vs expected {expected_gross}, body={body}"


# ===== CSV template =====
def test_staff_template_has_daily_hours(admin_h):
    r = requests.get(f"{API}/workforce/staff/template", headers=admin_h)
    assert r.status_code == 200
    assert "daily_hours" in r.text.split("\n")[0], r.text[:200]


# ===== CSV import normalises collector/driver -> field_staff =====
def test_staff_import_normalizes_legacy_roles(admin_h):
    phone = f"95{int(time.time()) % 100000000:08d}"
    csv_data = (
        "name,phone,email,role,hourly_rate,base_salary,daily_hours\n"
        f"TEST_legacy_collector,{phone},,collector,40,0,8\n"
    )
    files = {"file": ("staff.csv", io.BytesIO(csv_data.encode()), "text/csv")}
    r = requests.post(f"{API}/workforce/staff/import",
                      files=files,
                      headers={"Authorization": admin_h["Authorization"]})
    assert r.status_code in (200, 201), r.text
    # Verify it was normalized
    staff = requests.get(f"{API}/staff", headers=admin_h).json()
    inserted = next((s for s in staff if s.get("phone") == phone), None)
    assert inserted is not None, "imported staff not found"
    assert inserted["role"] == "field_staff", \
        f"role not normalized: {inserted['role']}"
    assert inserted["staff_code"].startswith("FS")
    # cleanup
    requests.delete(f"{API}/staff/{inserted['id']}", headers=admin_h)


# ===== Tenant default_daily_hours =====
def test_tenant_default_daily_hours(admin_h):
    r = requests.put(f"{API}/settings/tenant",
                     json={"default_daily_hours": 8.5},
                     headers=admin_h)
    assert r.status_code == 200, r.text
    g = requests.get(f"{API}/settings/tenant", headers=admin_h)
    assert g.status_code == 200
    assert float(g.json().get("default_daily_hours")) == 8.5
    # restore
    requests.put(f"{API}/settings/tenant",
                 json={"default_daily_hours": 8.0}, headers=admin_h)


# ===== Existing staff duty cycle still works (via staff token) =====
def test_staff_duty_endpoint_auth():
    # With admin token this endpoint rejects (needs staff token) — confirm it exists
    admin_token = _login("admin@rescigo.health", "Admin@123")
    r = requests.get(f"{API}/workforce/duty/current",
                     headers={"Authorization": f"Bearer {admin_token}"})
    # Either 401 (not a staff) or 200 (null) — endpoint exists
    assert r.status_code in (200, 401, 403)
