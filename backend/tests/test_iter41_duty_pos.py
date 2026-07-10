"""Iter 41 — Duty state / Break-cap / Resume / Logout + POS Phase B.

Covers new endpoints:
  * GET  /api/staff-app/duty/state
  * POST /api/staff-app/break (with 60-min cap enforcement + break_cap_reached code)
  * POST /api/staff-app/duty/break-end
  * POST /api/staff-app/duty/resume (re-opens same-day attendance)
  * POST /api/staff-app/logout (auto-end duty)
  * POST /api/staff-app/pos/scan-bag (machine-readable error codes)
  * POST /api/staff-app/pos/create-invoice
  * Manual invoice attach_qr_bags flow  (POST /api/finance/invoices)
  * Detailed PDF renders when field_bag_codes populated
    (GET /api/finance/invoices/{id}/pdf?detailed=true)
"""
import os
import uuid
import random
import bcrypt
import pytest
import requests
from datetime import datetime, timezone
from pymongo import MongoClient

from conftest import TEST_SUPERADMIN_EMAIL, TEST_SUPERADMIN_PASSWORD  # noqa: E402

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
assert BASE_URL, "REACT_APP_BACKEND_URL must be set"
API = f"{BASE_URL}/api"
TENANT_ID = os.environ.get("TEST_TENANT_ID", "tenant_rescigo_default")

# Test phones — resettable; iter41 request notes 9447739059 may be pre-bound.
CANDIDATE_PHONES = ["9000000001", "9000000002", "9000000004", "9447739059"]


def _mongo():
    mongo_url = os.environ.get("MONGO_URL", "").strip().strip('"').strip("'")
    db_name = os.environ.get("DB_NAME", "").strip().strip('"').strip("'")
    return MongoClient(mongo_url)[db_name]


def _mint_admin_token(email, password):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=20)
    if r.status_code != 200:
        return None, f"login {r.status_code}: {r.text[:200]}"
    data = r.json()
    if "access_token" in data:
        return data["access_token"], None
    if not data.get("requires_otp"):
        return None, f"unexpected shape: {data}"
    cid = data.get("challenge_id")
    db = _mongo()
    plain = "12345678"
    hashed = bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()
    res = db.login_otps.update_one(
        {"id": cid}, {"$set": {"otp_hash": hashed, "attempts": 0, "consumed": False}},
    )
    if res.matched_count == 0:
        return None, f"login_otps row not found cid={cid}"
    v = s.post(f"{API}/auth/login/verify-otp",
               json={"challenge_id": cid, "otp": plain}, timeout=15)
    if v.status_code != 200:
        return None, f"verify-otp {v.status_code}: {v.text[:200]}"
    return v.json().get("access_token"), None


def _hdr(tok):
    return {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}


# ---------------- Session fixtures ----------------
@pytest.fixture(scope="module")
def admin_token():
    tok, err = _mint_admin_token(TEST_SUPERADMIN_EMAIL, TEST_SUPERADMIN_PASSWORD)
    if not tok:
        pytest.skip(f"superadmin login failed: {err}")
    return tok


@pytest.fixture(scope="module")
def staff_login(admin_token):
    """Reset device_id on candidate phones via admin PUT /staff/{id}, then
    OTP-login with a fresh device. Returns (token, staff_dict)."""
    admin_headers = _hdr(admin_token)
    device_id = f"iter41-{uuid.uuid4().hex[:8]}"
    # Find any staff record among candidates
    staff_list = requests.get(f"{API}/staff", headers=admin_headers, timeout=15)
    if staff_list.status_code != 200:
        pytest.skip(f"/staff list failed: {staff_list.status_code}")
    all_staff = staff_list.json()
    target = None
    for phone in CANDIDATE_PHONES:
        s = next((x for x in all_staff if x.get("phone") == phone), None)
        if s:
            target = s
            break
    if not target:
        pytest.skip("No candidate test staff found in DB")
    # Reset device_id + also clear any open session/attendance for today via DB
    db = _mongo()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    db.field_staff.update_one({"id": target["id"]}, {"$unset": {"device_id": ""}})
    db.attendance.delete_many({"staff_id": target["id"], "date": today})
    # delete today's workforce sessions to guarantee break metrics start at 0
    today_start = f"{today}T00:00:00+00:00"
    db.staff_duty_sessions.delete_many(
        {"staff_id": target["id"], "start_time": {"$gte": today_start}},
    )
    # OTP login
    r = requests.post(f"{API}/public/staff/login/otp",
                      json={"phone": target["phone"]}, timeout=15)
    if r.status_code != 200:
        pytest.skip(f"otp req failed: {r.status_code} {r.text[:200]}")
    otp = r.json().get("dev_otp")
    if not otp:
        pytest.skip("dev_otp missing")
    v = requests.post(f"{API}/public/staff/login/verify",
                      json={"phone": target["phone"], "otp": otp, "device_id": device_id},
                      timeout=15)
    if v.status_code != 200:
        pytest.skip(f"verify failed: {v.status_code} {v.text[:200]}")
    body = v.json()
    return body["token"], body["staff"]


@pytest.fixture(scope="module")
def staff_headers(staff_login):
    tok, _ = staff_login
    return {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}


# ---------------- Duty state / lifecycle ----------------
class TestDutyState:
    def test_state_before_start_shows_prompt_start(self, staff_headers):
        r = requests.get(f"{API}/staff-app/duty/state", headers=staff_headers, timeout=15)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["prompt"] == "start", f"expected start, got {j['prompt']}"
        assert j["on_break"] is False
        assert j["break"]["cap_ms"] == 60 * 60 * 1000
        assert j["break"]["used_ms"] == 0
        assert isinstance(j.get("pending_from_earlier"), int)

    def test_start_duty_then_state_active(self, staff_headers):
        r = requests.post(f"{API}/staff-app/start-duty", headers=staff_headers,
                          json={"latitude": 12.9, "longitude": 77.6}, timeout=15)
        assert r.status_code in (200, 400)
        st = requests.get(f"{API}/staff-app/duty/state", headers=staff_headers, timeout=15).json()
        assert st["prompt"] == "active"
        assert st["on_break"] is False

    def test_break_and_break_end_and_metrics(self, staff_headers):
        # break
        r = requests.post(f"{API}/staff-app/break", headers=staff_headers, timeout=15)
        assert r.status_code == 200, r.text
        st1 = requests.get(f"{API}/staff-app/duty/state", headers=staff_headers, timeout=15).json()
        assert st1["on_break"] is True
        # break-end
        r2 = requests.post(f"{API}/staff-app/duty/break-end", headers=staff_headers, timeout=15)
        assert r2.status_code == 200, r2.text
        body = r2.json()
        assert body["status"] == "ON_DUTY_ACTIVE"
        assert body["break_cap_ms"] == 60 * 60 * 1000
        assert body["break_used_ms"] >= 0
        st2 = requests.get(f"{API}/staff-app/duty/state", headers=staff_headers, timeout=15).json()
        assert st2["on_break"] is False
        assert st2["break"]["used_ms"] >= body["break_used_ms"]

    def test_break_cap_enforced(self, staff_login, staff_headers):
        """Directly poison used_ms by inserting a fake completed break window
        that consumes the whole 60-min cap, then verify /break rejects with
        code=break_cap_reached."""
        _, staff = staff_login
        db = _mongo()
        # Find active session
        s = db.staff_duty_sessions.find_one(
            {"tenant_id": TENANT_ID, "staff_id": staff["id"], "status": {"$ne": "OFF_DUTY"}},
            sort=[("start_time", -1)],
        )
        if not s:
            pytest.skip("no active session to poison")
        from datetime import timedelta
        t0 = datetime.now(timezone.utc) - timedelta(hours=2)
        t1 = t0 + timedelta(minutes=61)
        fake_events = (s.get("events") or []) + [
            {"ts": t0.isoformat(), "type": "break_start"},
            {"ts": t1.isoformat(), "type": "break_end"},
        ]
        db.staff_duty_sessions.update_one({"id": s["id"]}, {"$set": {"events": fake_events}})
        r = requests.post(f"{API}/staff-app/break", headers=staff_headers, timeout=15)
        assert r.status_code == 400, r.text
        # Detail may be a dict or serialised — check either.
        det = r.json().get("detail")
        if isinstance(det, dict):
            assert det.get("code") == "break_cap_reached"
        else:
            assert "break_cap_reached" in (r.text or "")

    def test_logout_auto_ends_duty(self, staff_login, staff_headers):
        _, staff = staff_login
        r = requests.post(f"{API}/staff-app/logout", headers=staff_headers, timeout=15)
        assert r.status_code == 200, r.text
        # Attendance for today should be closed
        db = _mongo()
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        att = db.attendance.find_one({"tenant_id": TENANT_ID, "staff_id": staff["id"], "date": today})
        assert att is not None
        assert att.get("end_at"), f"attendance not closed on logout: {att}"
        # Session closed
        s = db.staff_duty_sessions.find_one(
            {"tenant_id": TENANT_ID, "staff_id": staff["id"], "status": {"$ne": "OFF_DUTY"}},
        )
        assert s is None

    def test_state_after_logout_prompts_resume(self, staff_login, admin_token):
        """Re-login with same device and check that /duty/state now says resume."""
        _, staff = staff_login
        # Re-issue token (device already bound so use same device id)
        db = _mongo()
        fresh = db.field_staff.find_one({"id": staff["id"]}) or {}
        device_id = fresh.get("device_id") or f"iter41-{uuid.uuid4().hex[:8]}"
        r = requests.post(f"{API}/public/staff/login/otp",
                          json={"phone": staff["phone"]}, timeout=15)
        assert r.status_code == 200, r.text
        otp = r.json()["dev_otp"]
        v = requests.post(f"{API}/public/staff/login/verify",
                          json={"phone": staff["phone"], "otp": otp,
                                "device_id": device_id}, timeout=15)
        assert v.status_code == 200, v.text
        tok = v.json()["token"]
        st = requests.get(f"{API}/staff-app/duty/state",
                          headers={"Authorization": f"Bearer {tok}"}, timeout=15).json()
        assert st["prompt"] == "resume", f"expected resume, got {st}"
        assert st["resume_available"] is True

    def test_duty_resume_reopens_same_attendance(self, staff_login):
        _, staff = staff_login
        db = _mongo()
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        pre = db.attendance.find_one({"tenant_id": TENANT_ID,
                                       "staff_id": staff["id"], "date": today})
        assert pre and pre.get("end_at"), "precondition: attendance should be ended"
        # Re-mint token with bound device
        fresh = db.field_staff.find_one({"id": staff["id"]}) or {}
        device_id = fresh.get("device_id") or "iter41"
        r = requests.post(f"{API}/public/staff/login/otp",
                          json={"phone": staff["phone"]}, timeout=15)
        otp = r.json()["dev_otp"]
        v = requests.post(f"{API}/public/staff/login/verify",
                          json={"phone": staff["phone"], "otp": otp,
                                "device_id": device_id}, timeout=15)
        tok = v.json()["token"]
        h = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}
        rr = requests.post(f"{API}/staff-app/duty/resume", headers=h,
                           json={"latitude": 12.9, "longitude": 77.6}, timeout=15)
        assert rr.status_code == 200, rr.text
        assert rr.json()["attendance_id"] == pre["id"], "attendance_id must be identical"
        # Attendance now open
        post = db.attendance.find_one({"id": pre["id"]})
        assert not post.get("end_at"), "end_at should be cleared after resume"
        # Workforce session reopened
        ws = db.staff_duty_sessions.find_one(
            {"tenant_id": TENANT_ID, "staff_id": staff["id"], "status": "ON_DUTY_ACTIVE"},
        )
        assert ws is not None, "no active workforce session after resume"
        assert any(e.get("type") == "resume_duty" for e in (ws.get("events") or [])), \
            "resume_duty event missing"


# ---------------- POS scan-bag error codes ----------------
class TestPosScanBag:
    def test_not_found_code(self, staff_headers):
        r = requests.post(f"{API}/staff-app/pos/scan-bag", headers=staff_headers,
                          json={"qr_code": "RSG-XX-9999999"}, timeout=15)
        assert r.status_code == 404
        det = r.json().get("detail")
        if isinstance(det, dict):
            assert det.get("code") == "not_found"

    def test_scan_valid_bag_returns_hydrated_payload(self, admin_token, staff_headers):
        # Seed a fresh QR bag directly via mongo (simplest path — routes use
        # tenant-scoped prefixes and start_numbers that vary per env).
        admin_headers = _hdr(admin_token)
        custs = requests.get(f"{API}/customers", headers=admin_headers, timeout=15).json()
        cust = next((c for c in custs if c.get("package_id")), None) or (custs[0] if custs else None)
        if not cust:
            pytest.skip("no customer available")
        # Pick a waste type — required for POS create-invoice
        wt_rows = list(_mongo().waste_types.find({"tenant_id": TENANT_ID}, {"_id": 0, "id": 1}).limit(1))
        wt_id = wt_rows[0]["id"] if wt_rows else None
        db = _mongo()
        qr_code = f"RSG-XX-{random.randint(100000, 999999)}"
        while db.qr_bags.find_one({"qr_code": qr_code}):
            qr_code = f"RSG-XX-{random.randint(100000, 999999)}"
        qr_id = str(uuid.uuid4())
        db.qr_bags.insert_one({
            "id": qr_id, "tenant_id": TENANT_ID,
            "qr_code": qr_code, "seq": 0, "prefix": "RSG-XX",
            "waste_category": "dry", "waste_type_id": wt_id,
            "price_per_bag": 0.0, "status": "issued",
            "customer_id": cust["id"],
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        # Scan
        sc = requests.post(f"{API}/staff-app/pos/scan-bag", headers=staff_headers,
                           json={"qr_code": qr_code}, timeout=15)
        assert sc.status_code == 200, sc.text
        j = sc.json()
        assert j["bag"]["qr_code"] == qr_code
        assert j["customer"] and j["customer"]["id"] == cust["id"]
        pytest.SEED_QR = qr_code
        pytest.SEED_CUST = cust
        pytest.SEED_QR_ID = qr_id
        pytest.SEED_WT = wt_id


# ---------------- POS create-invoice ----------------
class TestPosCreateInvoice:
    def test_create_invoice_from_scanned_bag(self, admin_token, staff_headers, staff_login):
        # Prereqs: staff must be ON_DUTY (was resumed above), bag scanned in previous test
        qr = getattr(pytest, "SEED_QR", None)
        cust = getattr(pytest, "SEED_CUST", None)
        if not qr or not cust:
            pytest.skip("no seeded scan bag")
        # Ensure staff has an active session — resume test above should have left one.
        db = _mongo()
        _, staff = staff_login
        s = db.staff_duty_sessions.find_one(
            {"tenant_id": TENANT_ID, "staff_id": staff["id"], "status": "ON_DUTY_ACTIVE"})
        if not s:
            pytest.skip("no active session for POS")
        r = requests.post(f"{API}/staff-app/pos/create-invoice", headers=staff_headers,
                          json={"bags": [{"qr_code": qr, "weight_kg": 2.0}]}, timeout=30)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["success"] is True
        assert j["invoice_no"]
        assert j["bag_codes"] == [qr]
        assert j["total"] >= 0
        # Chain-of-custody row was written
        coc = db.qr_chain_of_custody.find_one({"qr_code": qr, "event": "collected",
                                                "actor_type": "field_staff"})
        assert coc is not None, "chain-of-custody row missing"
        # Bag marked collected & linked to invoice
        bag = db.qr_bags.find_one({"qr_code": qr})
        assert bag["status"] == "collected"
        assert bag["invoice_no"] == j["invoice_no"]

    def test_create_invoice_rejects_used_bag(self, staff_headers):
        qr = getattr(pytest, "SEED_QR", None)
        if not qr:
            pytest.skip("no seeded bag")
        r = requests.post(f"{API}/staff-app/pos/create-invoice", headers=staff_headers,
                          json={"bags": [{"qr_code": qr, "weight_kg": 1.0}]}, timeout=15)
        assert r.status_code == 400


# ---------------- Manual invoice attach_qr_bags ----------------
class TestManualInvoiceAttachQr:
    def test_manual_invoice_with_attach_qr_bags(self, admin_token):
        admin_headers = _hdr(admin_token)
        custs = requests.get(f"{API}/customers", headers=admin_headers, timeout=15).json()
        cust = next((c for c in custs if c.get("package_id")), None)
        if not cust:
            pytest.skip("no customer with package")
        # Seed a fresh QR bag directly
        db = _mongo()
        qr_code = f"RSG-MI-{random.randint(100000, 999999)}"
        while db.qr_bags.find_one({"qr_code": qr_code}):
            qr_code = f"RSG-MI-{random.randint(100000, 999999)}"
        db.qr_bags.insert_one({
            "id": str(uuid.uuid4()), "tenant_id": TENANT_ID,
            "qr_code": qr_code, "seq": 0, "prefix": "RSG-MI",
            "status": "issued", "customer_id": cust["id"],
            "waste_category": "dry",
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        payload = {
            "customer_id": cust["id"],
            "package_id": cust["package_id"],
            "waste_lines": [],
            "product_lines": [],
            "attach_qr_bags": [qr_code],
        }
        r = requests.post(f"{API}/finance/invoices", headers=admin_headers,
                          json=payload, timeout=30)
        assert r.status_code == 200, r.text
        inv = r.json()
        bag = db.qr_bags.find_one({"qr_code": qr_code})
        assert bag["status"] == "collected"
        assert bag.get("invoice_no") == inv["invoice_no"]
        coc = db.qr_chain_of_custody.find_one({"qr_code": qr_code,
                                                 "invoice_no": inv["invoice_no"],
                                                 "actor_type": "office_staff"})
        assert coc is not None, "chain-of-custody row (office_staff) missing"
        got = requests.get(f"{API}/finance/invoices/{inv['id']}",
                           headers=admin_headers, timeout=15).json()
        assert qr_code in (got.get("field_bag_codes") or [])
        pytest.INV_WITH_BAGS_ID = inv["id"]

    def test_detailed_pdf_renders_with_field_bag_codes(self, admin_token):
        inv_id = getattr(pytest, "INV_WITH_BAGS_ID", None)
        if not inv_id:
            pytest.skip("no invoice with bags")
        admin_headers = _hdr(admin_token)
        r = requests.get(f"{API}/finance/invoices/{inv_id}/pdf?detailed=1",
                         headers=admin_headers, timeout=30)
        assert r.status_code == 200, r.text[:300]
        assert r.headers.get("content-type", "").startswith("application/pdf")
        assert len(r.content) > 1000
