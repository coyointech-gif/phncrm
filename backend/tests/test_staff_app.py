"""Staff Mobile App backend tests — OTP login, device binding, duty, tasks, QR collect."""
import os
import uuid
import pytest
import requests

from conftest import TEST_ADMIN_EMAIL as ADMIN_EMAIL, TEST_ADMIN_PASSWORD as ADMIN_PASSWORD

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
assert BASE_URL, "REACT_APP_BACKEND_URL must be set"
API = f"{BASE_URL}/api"

# Test phones (do NOT use 9000000003 — already bound)
PHONE_ARUN = "9000000001"    # Arun Kumar — the primary test phone (no device bound at start)
PHONE_MEERA = "9000000002"   # Meera Nair (may be on_duty; reset in admin_setup)
PHONE_PRIYA = "9000000004"   # Priya V — used for second-staff isolation test

DEVICE_A = f"test-dev-A-{uuid.uuid4().hex[:8]}"
DEVICE_B = f"test-dev-B-{uuid.uuid4().hex[:8]}"


# ---------- Fixtures ----------
@pytest.fixture(scope="session")
def admin_token():
    r = requests.post(f"{API}/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, f"Admin login failed: {r.text}"
    return r.json()["access_token"]


@pytest.fixture(scope="session")
def admin_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}", "Content-Type": "application/json"}


def _find_staff(admin_headers, phone):
    r = requests.get(f"{API}/staff", headers=admin_headers)
    assert r.status_code == 200, r.text
    for s in r.json():
        if s.get("phone") == phone:
            return s
    return None


@pytest.fixture(scope="session")
def admin_setup(admin_headers):
    """Reset test staff to a clean state: clear device_id, set status=active."""
    for phone in [PHONE_ARUN, PHONE_MEERA, PHONE_PRIYA]:
        s = _find_staff(admin_headers, phone)
        if s:
            payload = {
                "name": s["name"],
                "phone": s["phone"],
                "role": s.get("role", "collector"),
                "status": "active",
                # device_id omitted → backend clears it per iteration note
            }
            if s.get("email"):
                payload["email"] = s["email"]
            if s.get("zone_id"):
                payload["zone_id"] = s["zone_id"]
            r = requests.put(f"{API}/staff/{s['id']}", headers=admin_headers, json=payload)
            # Non-fatal; log if it fails
            if r.status_code >= 400:
                print(f"WARN: could not reset staff {phone}: {r.status_code} {r.text}")
    yield


def _otp(phone):
    r = requests.post(f"{API}/public/staff/login/otp", json={"phone": phone})
    return r


def _verify(phone, otp, device_id):
    return requests.post(
        f"{API}/public/staff/login/verify",
        json={"phone": phone, "otp": otp, "device_id": device_id},
    )


@pytest.fixture(scope="session")
def arun_login(admin_setup):
    r = _otp(PHONE_ARUN)
    assert r.status_code == 200, r.text
    otp = r.json()["dev_otp"]
    v = _verify(PHONE_ARUN, otp, DEVICE_A)
    assert v.status_code == 200, v.text
    data = v.json()
    return {"token": data["token"], "staff": data["staff"]}


@pytest.fixture(scope="session")
def arun_headers(arun_login):
    return {"Authorization": f"Bearer {arun_login['token']}", "Content-Type": "application/json"}


# ---------- Auth: OTP + device binding ----------
class TestStaffAuth:
    def test_otp_unknown_phone(self):
        r = _otp("9999999999")
        assert r.status_code == 404

    def test_otp_success_returns_dev_otp(self, admin_setup):
        r = _otp(PHONE_ARUN)
        assert r.status_code == 200
        body = r.json()
        assert body.get("sent") is True
        assert isinstance(body.get("dev_otp"), str) and len(body["dev_otp"]) == 6

    def test_verify_wrong_otp(self, admin_setup):
        _otp(PHONE_ARUN)
        v = _verify(PHONE_ARUN, "000000", DEVICE_A)
        # could be 400 for invalid OTP (random mismatch) — retry-proof since real OTP is random
        assert v.status_code == 400

    def test_verify_binds_device_and_returns_token(self, arun_login):
        assert arun_login["token"]
        assert arun_login["staff"]["phone"] == PHONE_ARUN

    def test_verify_different_device_rejected(self, arun_login, admin_headers):
        # After arun_login fixture, DEVICE_A is bound. Try a different device.
        r = _otp(PHONE_ARUN)
        assert r.status_code == 200
        otp = r.json()["dev_otp"]
        v = _verify(PHONE_ARUN, otp, DEVICE_B)
        assert v.status_code == 403
        assert "Device" in v.text or "authorised" in v.text.lower()

    def test_admin_clear_device_then_rebind(self, admin_headers):
        """Use Priya for device rebind: bind DEVICE_A, clear via admin PUT, rebind DEVICE_B."""
        s = _find_staff(admin_headers, PHONE_PRIYA)
        assert s, "Priya not found"
        # Bind
        r = _otp(PHONE_PRIYA); assert r.status_code == 200
        v = _verify(PHONE_PRIYA, r.json()["dev_otp"], DEVICE_A); assert v.status_code == 200
        # Reject DEVICE_B
        r = _otp(PHONE_PRIYA); assert r.status_code == 200
        v = _verify(PHONE_PRIYA, r.json()["dev_otp"], DEVICE_B); assert v.status_code == 403
        # Admin clears device_id (omit device_id field)
        payload = {"name": s["name"], "phone": s["phone"], "role": s.get("role", "collector"), "status": "active"}
        if s.get("email"):
            payload["email"] = s["email"]
        put = requests.put(f"{API}/staff/{s['id']}", headers=admin_headers, json=payload)
        assert put.status_code in (200, 204), put.text
        # Now DEVICE_B can bind
        r = _otp(PHONE_PRIYA); assert r.status_code == 200
        v = _verify(PHONE_PRIYA, r.json()["dev_otp"], DEVICE_B)
        assert v.status_code == 200, v.text


# ---------- Token isolation ----------
class TestTokenIsolation:
    def test_staff_token_blocked_on_admin_endpoint(self, arun_headers):
        r = requests.get(f"{API}/staff", headers=arun_headers)
        assert r.status_code == 401

    def test_admin_token_blocked_on_staff_app(self, admin_headers):
        r = requests.get(f"{API}/staff-app/me", headers=admin_headers)
        assert r.status_code == 401

    def test_no_auth_staff_app(self):
        r = requests.get(f"{API}/staff-app/me")
        assert r.status_code == 401


# ---------- Profile / summary ----------
class TestProfileSummary:
    def test_me(self, arun_headers):
        r = requests.get(f"{API}/staff-app/me", headers=arun_headers)
        assert r.status_code == 200
        j = r.json()
        assert j["staff"]["phone"] == PHONE_ARUN
        assert "on_duty" in j

    def test_summary_shape(self, arun_headers):
        r = requests.get(f"{API}/staff-app/summary", headers=arun_headers)
        assert r.status_code == 200
        j = r.json()
        for key in ("total", "done", "pending", "in_progress"):
            assert key in j["tasks"]
        assert "bags_collected" in j
        assert "kg_collected" in j


# ---------- Duty + ping ----------
class TestDutyLifecycle:
    """Covers: start-duty (+re-call), ping validation, end-duty scenarios, full cycle."""

    def test_end_without_start_fails(self, arun_headers):
        # end-duty before start on fresh day
        r = requests.post(f"{API}/staff-app/end-duty", headers=arun_headers,
                          json={"latitude": 12.9, "longitude": 77.6})
        # If Arun had pre-existing attendance, this could be "Duty already ended"
        assert r.status_code == 400

    def test_start_duty(self, arun_headers):
        r = requests.post(f"{API}/staff-app/start-duty", headers=arun_headers,
                          json={"latitude": 12.9, "longitude": 77.6})
        # 200 if fresh, 400 if "already started" — both acceptable given same-day reruns
        assert r.status_code in (200, 400)
        # verify via /me
        me = requests.get(f"{API}/staff-app/me", headers=arun_headers).json()
        assert me["on_duty"] is True

    def test_start_duty_again_fails(self, arun_headers):
        r = requests.post(f"{API}/staff-app/start-duty", headers=arun_headers,
                          json={"latitude": 12.9, "longitude": 77.6})
        assert r.status_code == 400

    def test_ping_valid(self, arun_headers):
        r = requests.post(f"{API}/staff-app/ping", headers=arun_headers,
                          json={"latitude": 12.91, "longitude": 77.61, "activity": "active"})
        assert r.status_code == 200

    def test_ping_invalid_gps(self, arun_headers):
        r = requests.post(f"{API}/staff-app/ping", headers=arun_headers,
                          json={"latitude": 999, "longitude": 77.61})
        assert r.status_code == 400


# ---------- Tasks + QR collect ----------
@pytest.fixture(scope="session")
def seeded_task(admin_headers, arun_login):
    """Create a pending task for Arun today + QR bag assigned to its customer.
    Uses direct Mongo insert for task since admin has no POST /tasks CRUD (tasks are
    generated via /plan/generate in production).
    """
    import asyncio
    from datetime import datetime, timezone
    from motor.motor_asyncio import AsyncIOMotorClient

    staff_id = arun_login["staff"]["id"]
    # Find a customer
    cust_r = requests.get(f"{API}/customers", headers=admin_headers)
    if cust_r.status_code != 200 or not cust_r.json():
        pytest.skip("No customer seeded")
    customers = cust_r.json()
    cust = next((c for c in customers if c.get("status") in ("approved", "active")), customers[0])

    # Generate QR (admin) — body needs {"count": N}
    gen = requests.post(f"{API}/qr/generate", headers=admin_headers, json={"count": 1})
    assert gen.status_code == 200, f"QR generate failed: {gen.text}"
    gbody = gen.json()
    qr_code = gbody["first_code"]

    # Look up qr id for /qr/assign
    ql = requests.get(f"{API}/qr?batch_id={gbody['batch_id']}", headers=admin_headers)
    assert ql.status_code == 200, ql.text
    qr_rec = next((b for b in ql.json() if b["qr_code"] == qr_code), None)
    assert qr_rec, "QR not found after generate"

    assign = requests.post(f"{API}/qr/assign", headers=admin_headers,
                           json={"qr_id": qr_rec["id"], "customer_id": cust["id"]})
    assert assign.status_code == 200, f"QR assign failed: {assign.text}"

    # Create task directly in Mongo
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    task_id = str(uuid.uuid4())
    task_doc = {
        "id": task_id,
        "tenant_id": "tenant_rescigo_default",
        "customer_id": cust["id"],
        "assigned_staff_id": staff_id,
        "date": today,
        "sequence": 99,
        "status": "pending",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

    async def _insert():
        client = AsyncIOMotorClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
        d = client[os.environ.get("DB_NAME", "test_database")]
        await d.tasks.insert_one(task_doc)
        client.close()

    asyncio.get_event_loop().run_until_complete(_insert()) if False else asyncio.run(_insert())
    return {"task_id": task_id, "customer_id": cust["id"], "qr_code": qr_code}


class TestTasksAndCollect:
    def test_list_tasks(self, arun_headers, seeded_task):
        r = requests.get(f"{API}/staff-app/tasks", headers=arun_headers)
        assert r.status_code == 200
        ids = [t["id"] for t in r.json()]
        assert seeded_task["task_id"] in ids

    def test_task_detail(self, arun_headers, seeded_task):
        r = requests.get(f"{API}/staff-app/tasks/{seeded_task['task_id']}", headers=arun_headers)
        assert r.status_code == 200
        j = r.json()
        assert j["task"]["id"] == seeded_task["task_id"]
        assert j["customer"] is not None

    def test_task_detail_foreign_id_404(self, arun_headers):
        r = requests.get(f"{API}/staff-app/tasks/does-not-exist-xyz", headers=arun_headers)
        assert r.status_code == 404

    def test_collect_auto_starts_pending_task(self, arun_headers, seeded_task):
        r = requests.post(
            f"{API}/staff-app/tasks/{seeded_task['task_id']}/collect",
            headers=arun_headers,
            json={"qr_code": seeded_task["qr_code"], "weight_kg": 2.5, "manual": False},
        )
        assert r.status_code == 200, r.text
        # Task should now be in_progress
        d = requests.get(f"{API}/staff-app/tasks/{seeded_task['task_id']}", headers=arun_headers).json()
        assert d["task"]["status"] == "in_progress"
        # Bag persisted
        bag = r.json()["bag"]
        assert bag["status"] == "collected"
        assert bag.get("collected_weight_kg") == 2.5

    def test_collect_same_qr_again_rejected(self, arun_headers, seeded_task):
        r = requests.post(
            f"{API}/staff-app/tasks/{seeded_task['task_id']}/collect",
            headers=arun_headers,
            json={"qr_code": seeded_task["qr_code"], "weight_kg": 1.0, "manual": False},
        )
        assert r.status_code == 400

    def test_complete_task(self, arun_headers, seeded_task):
        r = requests.post(f"{API}/staff-app/tasks/{seeded_task['task_id']}/complete",
                          headers=arun_headers)
        assert r.status_code == 200
        r2 = requests.post(f"{API}/staff-app/tasks/{seeded_task['task_id']}/complete",
                           headers=arun_headers)
        assert r2.status_code == 400  # already completed

    def test_end_duty_after_collect(self, arun_headers):
        r = requests.post(f"{API}/staff-app/end-duty", headers=arun_headers,
                          json={"latitude": 12.9, "longitude": 77.6, "notes": "done"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["success"] is True
        assert body["bags"] >= 1
        assert body["total_kg"] >= 2.5

    def test_end_duty_twice_fails(self, arun_headers):
        r = requests.post(f"{API}/staff-app/end-duty", headers=arun_headers,
                          json={"latitude": 12.9, "longitude": 77.6})
        assert r.status_code == 400
