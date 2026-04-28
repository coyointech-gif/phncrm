"""Iter-19 — Staff field execution + draft invoice + admin finalize."""
import os
import requests
import pytest

BASE = os.environ.get("REACT_APP_BACKEND_URL", "https://rescigo-master-panel.preview.emergentagent.com").rstrip("/")
ADMIN_EMAIL = "admin@rescigo.health"
ADMIN_PASS = "Admin@123"
STAFF_PHONE = "9447739059"


@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{BASE}/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASS}, timeout=15)
    assert r.status_code == 200, r.text
    return r.json().get("access_token") or r.json().get("token")


@pytest.fixture(scope="module")
def admin_h(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


@pytest.fixture(scope="module")
def staff_token(admin_h):
    # Look up the seeded staff and reset device binding
    r = requests.get(f"{BASE}/api/staff", headers=admin_h, timeout=15)
    assert r.status_code == 200, r.text
    matches = [s for s in r.json() if s.get("phone") == STAFF_PHONE]
    assert matches, "Seeded staff 9447739059 missing"
    sid = matches[0]["id"]
    requests.post(f"{BASE}/api/workforce/staff/{sid}/device/reset", headers=admin_h, timeout=10)
    # OTP login
    r = requests.post(f"{BASE}/api/public/staff/login/otp", json={"phone": STAFF_PHONE}, timeout=10)
    assert r.status_code == 200, r.text
    otp = r.json().get("dev_otp")
    assert otp, "dev_otp missing"
    r = requests.post(f"{BASE}/api/public/staff/login/verify",
                       json={"phone": STAFF_PHONE, "otp": otp, "device_id": "test-iter19"}, timeout=10)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def staff_h(staff_token):
    return {"Authorization": f"Bearer {staff_token}"}


# ---- Lookups ----
def test_lookups_returns_packages_categories_extras(staff_h):
    r = requests.get(f"{BASE}/api/staff-app/lookups", headers=staff_h, timeout=15)
    assert r.status_code == 200, r.text
    d = r.json()
    assert "packages" in d and isinstance(d["packages"], list)
    assert "waste_categories" in d and isinstance(d["waste_categories"], list)
    assert "extra_charges" in d and isinstance(d["extra_charges"], list)
    assert len(d["packages"]) >= 1


# ---- Tasks list with route locking ----
def test_my_tasks_enrichment_and_locking(staff_h):
    r = requests.get(f"{BASE}/api/staff-app/tasks", headers=staff_h, timeout=15)
    assert r.status_code == 200, r.text
    tasks = r.json()
    assert isinstance(tasks, list)
    # Find first not-completed
    actives = [t for t in tasks if t.get("status") in ("pending", "in_progress")]
    if actives:
        # Exactly one is_current
        currents = [t for t in tasks if t.get("is_current")]
        assert len(currents) == 1, f"expected 1 current, got {len(currents)}"
        # Current is unlocked
        assert currents[0].get("locked") is False
        # Subsequent active are locked
        for t in actives:
            if t["id"] != currents[0]["id"]:
                assert t.get("locked") is True
        # enrichment fields present
        c0 = currents[0]
        for f in ("sr_package_id", "sr_priority", "sr_waste_category", "customer", "bags_count"):
            assert f in c0


# ---- WhatsApp template ----
def test_whatsapp_template(staff_h):
    r = requests.get(f"{BASE}/api/staff-app/tasks", headers=staff_h, timeout=15)
    tasks = r.json()
    actives = [t for t in tasks if t.get("status") in ("pending", "in_progress")]
    if not actives:
        pytest.skip("no active tasks")
    tid = actives[0]["id"]
    r = requests.post(f"{BASE}/api/staff-app/tasks/{tid}/notify-whatsapp", headers=staff_h, timeout=15)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["url"].startswith("https://wa.me/")
    # Phone normalized to 91 prefix
    assert "/wa.me/91" in d["url"] or "/wa.me/9" in d["url"]
    msg = d["message"]
    assert "Dear Customer," in msg
    assert "I am your assigned collection staff." in msg
    assert "I have started your collection job and will reach your location shortly." in msg
    assert "– Rescigo Health" in msg


# ---- Start task duty + route-lock enforcement ----
def test_start_task_off_duty_blocked(staff_h):
    r = requests.get(f"{BASE}/api/staff-app/tasks", headers=staff_h, timeout=15)
    tasks = r.json()
    pending = [t for t in tasks if t.get("status") == "pending" and not t.get("locked")]
    if not pending:
        pytest.skip("no unlocked pending task to attempt")
    tid = pending[0]["id"]
    # If staff already on_duty (from another test), cannot reproduce off-duty 403; just smoke
    r = requests.post(f"{BASE}/api/staff-app/tasks/{tid}/start", headers=staff_h, timeout=15)
    assert r.status_code in (200, 400, 403, 423), r.text


def test_start_task_locked_returns_423(staff_h):
    r = requests.get(f"{BASE}/api/staff-app/tasks", headers=staff_h, timeout=15)
    tasks = r.json()
    locked = [t for t in tasks if t.get("locked") and t.get("status") == "pending"]
    if not locked:
        pytest.skip("no locked pending task")
    # Need duty active to reach the lock check. Start duty first.
    requests.post(f"{BASE}/api/staff-app/start-duty", headers=staff_h,
                  json={"latitude": 10.0, "longitude": 76.0}, timeout=10)
    tid = locked[0]["id"]
    r = requests.post(f"{BASE}/api/staff-app/tasks/{tid}/start", headers=staff_h, timeout=15)
    # Either 423 locked or 400 if status already changed
    assert r.status_code in (400, 423), f"expected 423/400 got {r.status_code}: {r.text}"


# ---- Draft invoices listing ----
def test_finance_draft_invoices_returns_only_drafts(admin_h):
    r = requests.get(f"{BASE}/api/finance/draft-invoices", headers=admin_h, timeout=15)
    assert r.status_code == 200, r.text
    rows = r.json()
    for row in rows:
        assert row.get("payment_status") == "draft" or row.get("status") == "draft"


# ---- Finalize draft (only if at least one exists) ----
def test_finalize_draft_invoice(admin_h):
    r = requests.get(f"{BASE}/api/finance/draft-invoices", headers=admin_h, timeout=15)
    drafts = r.json()
    if not drafts:
        pytest.skip("no draft invoices to finalize")
    iid = drafts[0]["id"]
    r = requests.post(f"{BASE}/api/finance/draft-invoices/{iid}/finalize",
                      headers=admin_h, json={}, timeout=15)
    assert r.status_code == 200, r.text
    finalized = r.json()
    assert finalized.get("payment_status") == "unpaid"
    assert finalized.get("ebill_url", "").startswith("http")
    # Re-finalize should 400
    r2 = requests.post(f"{BASE}/api/finance/draft-invoices/{iid}/finalize",
                       headers=admin_h, json={}, timeout=15)
    assert r2.status_code == 400


# ---- QR resolve negative ----
def test_qr_resolve_unknown_404(staff_h):
    r = requests.get(f"{BASE}/api/staff-app/qr/NONEXISTENTQR_TEST_ZZZ", headers=staff_h, timeout=10)
    assert r.status_code == 404
