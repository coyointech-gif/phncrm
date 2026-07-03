"""Iteration 11 — Workforce Management + Government User Module backend tests.

Covers:
- Workforce duty cycle: start → break → resume → activity → end → current
- Workforce shifts CRUD (admin)
- Workforce leaderboard (admin)
- Workforce payroll (admin)
- Workforce 360 profile (admin)
- Workforce device reset (admin)
- Workforce CSV staff template
- Workforce attendance check-in/out (staff token, with selfie+gps)
- Staff-app: break/resume + ping heartbeat
- "No check-in → no task": start_task / collect_bag → 403 when not on duty
- Gov: register, login, /me, /summary, /customers, /zones, /compliance-map,
       /waste-report, /complaints — and admin gets 403 on /gov/*
"""
import os
import time
import uuid
import requests
import pytest
from pathlib import Path

# Load REACT_APP_BACKEND_URL from frontend/.env if not in environment
if not os.environ.get("REACT_APP_BACKEND_URL"):
    env_file = Path("/app/frontend/.env")
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            if line.startswith("REACT_APP_BACKEND_URL="):
                os.environ["REACT_APP_BACKEND_URL"] = line.split("=", 1)[1].strip()
                break

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
assert BASE_URL, "REACT_APP_BACKEND_URL must be set"
API = f"{BASE_URL}/api"

from conftest import (
    TEST_ADMIN_EMAIL as ADMIN_EMAIL,
    TEST_ADMIN_PASSWORD as ADMIN_PASSWORD,
    TEST_GOV_EMAIL as GOV_EMAIL,
    TEST_GOV_PASSWORD as GOV_PASSWORD,
)
STAFF_PHONE = os.environ.get("TEST_STAFF_PHONE", "9000000004")   # Priya V


# ---------- fixtures ----------
@pytest.fixture(scope="session")
def admin_token():
    r = requests.post(f"{API}/auth/login",
                      json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, r.text
    return r.json().get("access_token") or r.json().get("token")


@pytest.fixture(scope="session")
def admin_h(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


@pytest.fixture(scope="session")
def staff_token():
    r = requests.post(f"{API}/public/staff/login/otp",
                      json={"phone": STAFF_PHONE})
    if r.status_code != 200:
        pytest.skip(f"staff otp failed: {r.status_code} {r.text}")
    otp = r.json().get("dev_otp")
    if not otp:
        pytest.skip("no dev_otp returned")
    v = requests.post(f"{API}/public/staff/login/verify",
                      json={"phone": STAFF_PHONE, "otp": otp})
    assert v.status_code == 200, v.text
    return v.json().get("access_token") or v.json().get("token")


@pytest.fixture(scope="session")
def staff_h(staff_token):
    return {"Authorization": f"Bearer {staff_token}"}


@pytest.fixture(scope="session")
def staff_id(staff_h):
    r = requests.get(f"{API}/staff-app/me", headers=staff_h)
    assert r.status_code == 200, r.text
    body = r.json()
    return (body.get("staff") or body).get("id")


@pytest.fixture(scope="session")
def gov_token(admin_h):
    """Login gov user; if missing, try registering via admin token."""
    r = requests.post(f"{API}/auth/login",
                      json={"email": GOV_EMAIL, "password": GOV_PASSWORD})
    if r.status_code != 200:
        # Try to register
        reg = requests.post(f"{API}/auth/register", headers=admin_h, json={
            "email": GOV_EMAIL, "password": GOV_PASSWORD,
            "name": "Kerala Health Dept", "role": "govt",
            "gov_department": "Health Dept",
        })
        if reg.status_code not in (200, 201):
            pytest.skip(f"gov register failed: {reg.status_code} {reg.text}")
        r = requests.post(f"{API}/auth/login",
                          json={"email": GOV_EMAIL, "password": GOV_PASSWORD})
        assert r.status_code == 200, r.text
    return r.json().get("access_token") or r.json().get("token")


@pytest.fixture(scope="session")
def gov_h(gov_token):
    return {"Authorization": f"Bearer {gov_token}"}


# ---------- helpers ----------
def _end_any_active(staff_h):
    """Best-effort cleanup before duty test."""
    requests.post(f"{API}/workforce/duty/end", headers=staff_h, json={})


# ============================================================
# Workforce — Duty cycle
# ============================================================
class TestDutyCycle:
    def test_full_cycle(self, staff_h):
        _end_any_active(staff_h)
        # start
        r = requests.post(f"{API}/workforce/duty/start", headers=staff_h,
                          json={"latitude": 10.0, "longitude": 76.0})
        assert r.status_code == 200, r.text
        s = r.json()
        assert s["status"] == "ON_DUTY_ACTIVE"
        assert s["start_time"]
        # current
        r = requests.get(f"{API}/workforce/duty/current", headers=staff_h)
        assert r.status_code == 200
        assert r.json()["status"] == "ON_DUTY_ACTIVE"
        # break
        r = requests.post(f"{API}/workforce/duty/break", headers=staff_h)
        assert r.status_code == 200
        assert r.json()["status"] == "ON_BREAK"
        # resume
        r = requests.post(f"{API}/workforce/duty/resume", headers=staff_h)
        assert r.status_code == 200
        assert r.json()["status"] == "ON_DUTY_ACTIVE"
        # heartbeat
        r = requests.post(f"{API}/workforce/duty/activity", headers=staff_h, json={})
        assert r.status_code == 200
        # end
        r = requests.post(f"{API}/workforce/duty/end", headers=staff_h, json={})
        assert r.status_code == 200
        ended = r.json()
        assert ended["end_time"]
        assert "active_ms" in ended and "break_ms" in ended and "inactive_ms" in ended
        # current null after end
        r = requests.get(f"{API}/workforce/duty/current", headers=staff_h)
        assert r.status_code == 200
        assert r.json() in (None, {})

    def test_double_start_fails(self, staff_h):
        _end_any_active(staff_h)
        r1 = requests.post(f"{API}/workforce/duty/start", headers=staff_h, json={})
        assert r1.status_code == 200
        r2 = requests.post(f"{API}/workforce/duty/start", headers=staff_h, json={})
        assert r2.status_code == 400
        requests.post(f"{API}/workforce/duty/end", headers=staff_h, json={})


# ============================================================
# Workforce — "No duty → no task"
# ============================================================
class TestNoDutyNoTask:
    def test_start_task_blocked_when_off_duty(self, staff_h, staff_id, admin_h):
        _end_any_active(staff_h)
        # Find an existing pending task assigned to this staff (best effort)
        r = requests.get(f"{API}/staff-app/tasks", headers=staff_h)
        if r.status_code != 200:
            pytest.skip("staff tasks list not available")
        tasks = r.json() or []
        pending = next((t for t in tasks if t.get("status") in ("pending", "assigned")), None)
        if not pending:
            # Fallback: hit endpoint with bogus task id while off-duty;
            # rule is checked BEFORE task lookup → should return 403, not 404.
            r = requests.post(f"{API}/staff-app/tasks/bogus-task-id/start",
                              headers=staff_h)
            assert r.status_code == 403, f"expected 403 (no-duty rule), got {r.status_code} {r.text}"
            assert "duty" in r.text.lower()
            return
        r = requests.post(f"{API}/staff-app/tasks/{pending['id']}/start",
                          headers=staff_h)
        assert r.status_code == 403, f"expected 403, got {r.status_code} {r.text}"

    def test_collect_blocked_on_break(self, staff_h):
        """When ON_BREAK, /collect must return 403."""
        _end_any_active(staff_h)
        requests.post(f"{API}/workforce/duty/start", headers=staff_h, json={})
        requests.post(f"{API}/workforce/duty/break", headers=staff_h)
        r = requests.post(f"{API}/staff-app/tasks/bogus-task-id/collect",
                          headers=staff_h,
                          json={"qr_code": "TEST_QR", "weight_kg": 1.0})
        assert r.status_code == 403
        assert "break" in r.text.lower() or "duty" in r.text.lower()
        requests.post(f"{API}/workforce/duty/end", headers=staff_h, json={})


# ============================================================
# Workforce — Staff-app break/resume mirror
# ============================================================
class TestStaffAppBreak:
    def test_break_resume(self, staff_h):
        _end_any_active(staff_h)
        requests.post(f"{API}/workforce/duty/start", headers=staff_h, json={})
        b = requests.post(f"{API}/staff-app/break", headers=staff_h, json={})
        assert b.status_code in (200, 201), b.text
        r = requests.post(f"{API}/staff-app/resume", headers=staff_h, json={})
        assert r.status_code in (200, 201), r.text
        requests.post(f"{API}/workforce/duty/end", headers=staff_h, json={})


# ============================================================
# Workforce — Shifts CRUD (admin)
# ============================================================
class TestShifts:
    def test_shift_crud(self, admin_h, staff_id):
        # create
        r = requests.post(f"{API}/workforce/shifts", headers=admin_h, json={
            "staff_id": staff_id, "day_of_week": 2,
            "start_time": "08:00", "end_time": "16:00",
        })
        assert r.status_code == 200
        # list
        r = requests.get(f"{API}/workforce/shifts",
                         headers=admin_h, params={"staff_id": staff_id})
        assert r.status_code == 200
        rows = r.json()
        match = [s for s in rows if s["staff_id"] == staff_id and s["day_of_week"] == 2]
        assert len(match) == 1
        sid = match[0]["id"]
        # delete
        r = requests.delete(f"{API}/workforce/shifts/{sid}", headers=admin_h)
        assert r.status_code == 200


# ============================================================
# Workforce — leaderboard / payroll / profile / device
# ============================================================
class TestAdminWorkforce:
    def test_leaderboard(self, admin_h):
        r = requests.get(f"{API}/workforce/leaderboard",
                         headers=admin_h, params={"period": "monthly"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["period"] == "monthly"
        assert isinstance(body["rows"], list)
        if body["rows"]:
            row = body["rows"][0]
            for k in ("staff_id", "name", "invoices", "tasks_done", "score"):
                assert k in row

    def test_payroll(self, admin_h, staff_id):
        r = requests.get(f"{API}/workforce/staff/{staff_id}/payroll", headers=admin_h)
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ("active_hours", "hourly_rate", "base_salary",
                  "hours_pay", "tasks_done", "incentive", "gross", "month"):
            assert k in d

    def test_profile_360(self, admin_h, staff_id):
        r = requests.get(f"{API}/workforce/staff/{staff_id}/profile", headers=admin_h)
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ("staff", "tasks", "sessions", "shifts", "audit"):
            assert k in d
        assert d["staff"]["id"] == staff_id

    def test_device_reset(self, admin_h, staff_id):
        r = requests.post(f"{API}/workforce/staff/{staff_id}/device/reset",
                          headers=admin_h)
        assert r.status_code == 200

    def test_csv_template(self, admin_h):
        r = requests.get(f"{API}/workforce/staff/template", headers=admin_h)
        assert r.status_code == 200
        assert "name,phone,email,role,hourly_rate,base_salary" in r.text


# ============================================================
# Workforce — Attendance with selfie+gps
# ============================================================
class TestAttendance:
    def test_checkin_checkout(self, staff_h):
        r = requests.post(f"{API}/workforce/attendance/checkin", headers=staff_h, json={
            "selfie_base64": "data:image/png;base64,iVBORw0KGgo=",
            "latitude": 10.5, "longitude": 76.2, "note": "TEST",
        })
        assert r.status_code == 200, r.text
        d = r.json()
        assert d.get("checkin_ts")
        assert d.get("checkin_gps", {}).get("latitude") == 10.5

        r = requests.post(f"{API}/workforce/attendance/checkout", headers=staff_h, json={
            "latitude": 10.6, "longitude": 76.3,
        })
        assert r.status_code == 200


# ============================================================
# Government module
# ============================================================
class TestGov:
    def test_admin_blocked_on_gov(self, admin_h):
        r = requests.get(f"{API}/gov/me", headers=admin_h)
        assert r.status_code == 403

    def test_me(self, gov_h):
        r = requests.get(f"{API}/gov/me", headers=gov_h)
        assert r.status_code == 200
        d = r.json()
        assert d["role"] == "govt"
        assert "jurisdiction" in d

    def test_summary(self, gov_h):
        r = requests.get(f"{API}/gov/summary", headers=gov_h)
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ("customers", "zones", "wards", "waste_30d", "complaints_open"):
            assert k in d

    def test_customers(self, gov_h):
        r = requests.get(f"{API}/gov/customers", headers=gov_h)
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_zones(self, gov_h):
        r = requests.get(f"{API}/gov/zones", headers=gov_h)
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_compliance_map(self, gov_h):
        r = requests.get(f"{API}/gov/compliance-map", headers=gov_h)
        assert r.status_code == 200
        d = r.json()
        assert "count" in d and "points" in d

    def test_waste_report(self, gov_h):
        r = requests.get(f"{API}/gov/waste-report",
                         headers=gov_h, params={"period": "monthly"})
        assert r.status_code == 200
        d = r.json()
        assert d["period"] == "monthly"
        assert isinstance(d["rows"], list)

    def test_complaints(self, gov_h):
        r = requests.get(f"{API}/gov/complaints", headers=gov_h)
        assert r.status_code == 200
        assert isinstance(r.json(), list)
