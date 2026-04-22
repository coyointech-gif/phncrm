"""Iter-15 — Office Staff Management module tests.

Covers:
- Auth + seed verification (HR user, staff_code backfill).
- /api/office-staff CRUD (create/list/get/update/activate/deactivate).
- /api/my-duty/* time tracking (start/break/resume/end/current/history/activity).
- One-session-per-user rule, role-based 403 for admin.
- /attendance/today, /office-staff/{id}/sessions + /activity-logs.
- /office-staff/{id}/payroll, /payroll/office-summary.
- /roles/matrix.
- 5-min auto-idle simulation via direct DB mutation of last_activity_ts.
"""
import os
import time
import asyncio
import pytest
import requests
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Load env from frontend/.env (REACT_APP_BACKEND_URL) and backend/.env (MONGO_URL/DB_NAME)
for env_path in ("/app/frontend/.env", "/app/backend/.env"):
    p = Path(env_path)
    if p.exists():
        for line in p.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                v = v.strip().strip('"').strip("'")
                os.environ.setdefault(k.strip(), v)

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
assert BASE_URL, "REACT_APP_BACKEND_URL missing"
API = f"{BASE_URL}/api"

CRED = {
    "hr": ("hr@rescigo.health", "Hr@123"),
    "admin": ("admin@rescigo.health", "Admin@123"),
    "manager": ("manager@rescigo.health", "Manager@123"),
    "office": ("office@rescigo.health", "Office@123"),
    "coordinator": ("coordinator@rescigo.health", "Coord@123"),
}


def _login(email, password):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=20)
    assert r.status_code == 200, f"login {email} -> {r.status_code} {r.text}"
    return r.json()["access_token"]


def _h(tok):
    return {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}


# ------------------------------------------------------------------
# Module: Seed + Auth
# ------------------------------------------------------------------
class TestSeedAndAuth:
    def test_hr_login_and_staff_code(self):
        tok = _login(*CRED["hr"])
        me = requests.get(f"{API}/auth/me", headers=_h(tok), timeout=10).json()
        assert me["role"] == "hr"
        assert me.get("staff_code", "").startswith("HR")

    def test_office_and_manager_have_staff_codes(self):
        tok = _login(*CRED["hr"])
        rows = requests.get(f"{API}/office-staff", headers=_h(tok), timeout=10).json()
        roles = {r["role"]: r for r in rows}
        for r in rows:
            assert r.get("staff_code"), f"missing staff_code for {r['email']}"
        # prefixes
        for r in rows:
            if r["role"] in ("office", "office_staff"):
                assert r["staff_code"].startswith("OF"), r["staff_code"]
            elif r["role"] == "manager":
                assert r["staff_code"].startswith("MG"), r["staff_code"]
            elif r["role"] == "hr":
                assert r["staff_code"].startswith("HR"), r["staff_code"]

    def test_coordinator_cannot_list_office_staff(self):
        tok = _login(*CRED["coordinator"])
        r = requests.get(f"{API}/office-staff", headers=_h(tok), timeout=10)
        assert r.status_code == 403


# ------------------------------------------------------------------
# Module: CRUD
# ------------------------------------------------------------------
@pytest.fixture(scope="module")
def hr_tok():
    return _login(*CRED["hr"])


@pytest.fixture(scope="module")
def created_staff(hr_tok):
    """Create one fresh office-staff user; cleanup at end via deactivate."""
    payload = {
        "name": "TEST_Iter15 Office",
        "email": f"test_iter15_{int(time.time())}@rescigo-test.example.com",
        "phone": f"99000{int(time.time()) % 100000:05d}",
        "role": "office",
        "password": "Pass@1234",
        "hourly_rate": 200,
        "daily_hours": 8,
    }
    r = requests.post(f"{API}/office-staff", headers=_h(hr_tok), json=payload, timeout=15)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["staff_code"].startswith("OF")
    assert data["role"] == "office"
    assert "password_hash" not in data
    yield {**data, "password": payload["password"], "email": payload["email"]}
    # Cleanup: deactivate
    requests.post(f"{API}/office-staff/{data['id']}/deactivate", headers=_h(hr_tok), timeout=10)


class TestCRUD:
    def test_create_invalid_role(self, hr_tok):
        r = requests.post(
            f"{API}/office-staff", headers=_h(hr_tok),
            json={"name": "x", "email": "x@y.com", "role": "admin", "password": "p"},
            timeout=10,
        )
        assert r.status_code == 400

    def test_create_duplicate_email(self, hr_tok, created_staff):
        r = requests.post(
            f"{API}/office-staff", headers=_h(hr_tok),
            json={"name": "dup", "email": created_staff["email"],
                  "role": "office", "password": "Pass@1234"},
            timeout=10,
        )
        assert r.status_code == 400

    def test_get_staff(self, hr_tok, created_staff):
        r = requests.get(f"{API}/office-staff/{created_staff['id']}", headers=_h(hr_tok), timeout=10)
        assert r.status_code == 200
        assert r.json()["email"] == created_staff["email"]

    def test_update_staff(self, hr_tok, created_staff):
        r = requests.put(
            f"{API}/office-staff/{created_staff['id']}", headers=_h(hr_tok),
            json={"hourly_rate": 250, "address": "Updated Addr"}, timeout=10,
        )
        assert r.status_code == 200
        g = requests.get(f"{API}/office-staff/{created_staff['id']}", headers=_h(hr_tok), timeout=10).json()
        assert g["hourly_rate"] == 250
        assert g["address"] == "Updated Addr"

    def test_deactivate_then_activate(self, hr_tok, created_staff):
        sid = created_staff["id"]
        r1 = requests.post(f"{API}/office-staff/{sid}/deactivate", headers=_h(hr_tok), timeout=10)
        assert r1.status_code == 200
        g = requests.get(f"{API}/office-staff/{sid}", headers=_h(hr_tok), timeout=10).json()
        assert g["status"] == "inactive"
        r2 = requests.post(f"{API}/office-staff/{sid}/activate", headers=_h(hr_tok), timeout=10)
        assert r2.status_code == 200
        g2 = requests.get(f"{API}/office-staff/{sid}", headers=_h(hr_tok), timeout=10).json()
        assert g2["status"] == "active"


# ------------------------------------------------------------------
# Module: My-Duty time tracking
# ------------------------------------------------------------------
@pytest.fixture(scope="module")
def office_user_tok(created_staff):
    return _login(created_staff["email"], created_staff["password"])


class TestMyDuty:
    def test_admin_cannot_start_duty(self):
        tok = _login(*CRED["admin"])
        r = requests.post(f"{API}/my-duty/start", headers=_h(tok), json={}, timeout=10)
        assert r.status_code == 403

    def test_start_break_resume_end_flow(self, office_user_tok):
        tok = office_user_tok
        # cleanup any pre-existing
        requests.post(f"{API}/my-duty/end", headers=_h(tok), json={}, timeout=10)
        # start
        r = requests.post(f"{API}/my-duty/start", headers=_h(tok), json={}, timeout=10)
        assert r.status_code == 200, r.text
        s = r.json()
        assert s["status"] == "ON_DUTY_ACTIVE"
        # second start -> 400
        r2 = requests.post(f"{API}/my-duty/start", headers=_h(tok), json={}, timeout=10)
        assert r2.status_code == 400
        # break
        rb = requests.post(f"{API}/my-duty/break", headers=_h(tok), timeout=10)
        assert rb.status_code == 200
        assert rb.json()["status"] == "ON_BREAK"
        # resume
        rr = requests.post(f"{API}/my-duty/resume", headers=_h(tok), timeout=10)
        assert rr.status_code == 200
        assert rr.json()["status"] == "ON_DUTY_ACTIVE"
        # current with recalc
        cur = requests.get(f"{API}/my-duty/current", headers=_h(tok), timeout=10).json()
        assert cur is not None
        for k in ("active_ms", "break_ms", "inactive_ms", "total_ms"):
            assert k in cur
        assert cur["break_ms"] >= 0
        # heartbeat
        hb = requests.post(f"{API}/my-duty/activity", headers=_h(tok), timeout=10).json()
        assert hb["status"] in ("ON_DUTY_ACTIVE", "OFF_DUTY")
        # end
        re_ = requests.post(f"{API}/my-duty/end", headers=_h(tok), timeout=10)
        assert re_.status_code == 200
        ended = re_.json()
        assert ended["end_time"] is not None
        # history
        hist = requests.get(f"{API}/my-duty/history", headers=_h(tok), timeout=10).json()
        assert isinstance(hist, list) and len(hist) >= 1

    def test_auto_idle_simulation(self, office_user_tok, created_staff, hr_tok):
        """Simulate >5 min gap by directly mutating DB last_activity_ts."""
        tok = office_user_tok
        # ensure clean
        requests.post(f"{API}/my-duty/end", headers=_h(tok), json={}, timeout=10)
        r = requests.post(f"{API}/my-duty/start", headers=_h(tok), json={}, timeout=10)
        assert r.status_code == 200
        # Patch last_activity_ts to 10 minutes ago via Mongo direct
        import sys
        sys.path.insert(0, "/app/backend")
        from motor.motor_asyncio import AsyncIOMotorClient

        async def _patch():
            cli = AsyncIOMotorClient(os.environ["MONGO_URL"])
            db = cli[os.environ["DB_NAME"]]
            past = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
            await db.user_duty_sessions.update_one(
                {"user_id": created_staff["id"], "end_time": None},
                {"$set": {"last_activity_ts": past}},
            )
            cli.close()

        asyncio.run(_patch())
        # heartbeat should bump inactive_ms_accum
        hb = requests.post(f"{API}/my-duty/activity", headers=_h(tok), timeout=10)
        assert hb.status_code == 200
        cur = requests.get(f"{API}/my-duty/current", headers=_h(tok), timeout=10).json()
        # 10 min - 5 min idle threshold ~= 300 sec idle accumulated
        assert cur["inactive_ms"] >= 250_000, f"expected idle accumulation, got {cur['inactive_ms']}"
        # cleanup
        requests.post(f"{API}/my-duty/end", headers=_h(tok), timeout=10)


# ------------------------------------------------------------------
# Module: Admin views — attendance / sessions / logs / payroll / roles
# ------------------------------------------------------------------
class TestAdminViews:
    def test_attendance_today(self, hr_tok):
        r = requests.get(f"{API}/attendance/today", headers=_h(hr_tok), timeout=15)
        assert r.status_code == 200
        body = r.json()
        assert "rows" in body
        statuses = {row["status"] for row in body["rows"]}
        assert statuses.issubset({"ON_DUTY", "PRESENT", "ABSENT"})

    def test_staff_sessions_and_activity_logs(self, hr_tok, created_staff):
        sid = created_staff["id"]
        s = requests.get(f"{API}/office-staff/{sid}/sessions", headers=_h(hr_tok), timeout=10)
        assert s.status_code == 200
        assert isinstance(s.json(), list)
        a = requests.get(f"{API}/office-staff/{sid}/activity-logs", headers=_h(hr_tok), timeout=10)
        assert a.status_code == 200
        assert isinstance(a.json(), list)

    def test_payroll_payable_uses_active(self, hr_tok, created_staff):
        sid = created_staff["id"]
        r = requests.get(f"{API}/office-staff/{sid}/payroll", headers=_h(hr_tok), timeout=15)
        assert r.status_code == 200
        p = r.json()
        for k in ("active_hours", "days_worked", "ot_hours", "ut_hours",
                  "ot_bonus", "hours_pay", "gross", "hourly_rate"):
            assert k in p, f"missing {k}"
        # hours_pay must equal active_hours * hourly_rate (rounded)
        expected = round(p["active_hours"] * p["hourly_rate"], 2)
        assert abs(p["hours_pay"] - expected) < 0.01

    def test_payroll_office_summary(self, hr_tok):
        r = requests.get(f"{API}/payroll/office-summary", headers=_h(hr_tok), timeout=20)
        assert r.status_code == 200
        body = r.json()
        assert "rows" in body and isinstance(body["rows"], list)
        assert "month" in body

    def test_roles_matrix(self, hr_tok):
        r = requests.get(f"{API}/roles/matrix", headers=_h(hr_tok), timeout=10)
        assert r.status_code == 200
        body = r.json()
        assert "roles" in body and "hr" in body["roles"]
        assert "tracked_roles" in body
        assert "office_roles" in body
        assert "hr" in body["tracked_roles"]
