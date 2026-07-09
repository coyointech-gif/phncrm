"""Iter 39 — SR + Invoice module overhaul (Phase 1).

Covers:
  * SR delete now requires body {reason}
  * SR delete cascades: notifications dismissed, audit row written
  * SR hard-delete (reason + purge)
  * SR reschedule endpoint: history row + notifications
  * SR reassign now writes history + notifies prev + new staff
  * SR package visibility restricted to customer's assigned package
  * /me/packages honours customer's package_id
  * Finance settings: invoice_verification_required
  * /finance/invoices/drafts + approve + reject endpoints
  * Field-staff draft invoice honours invoice_verification_required flag
  * Regression: /health, /customers, /packages, /staff, /leads, /tickets

Uses OTP-bypass DB patch technique (see iter35/36/38).
"""
import os
import random
import bcrypt
import pytest
import requests
import asyncio
from pymongo import MongoClient

from conftest import TEST_SUPERADMIN_EMAIL, TEST_SUPERADMIN_PASSWORD  # noqa: E402

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
assert BASE_URL, "REACT_APP_BACKEND_URL must be set"
API = f"{BASE_URL}/api"
TENANT_ID = os.environ.get("TEST_TENANT_ID", "tenant_rescigo_default")


def _mongo():
    mongo_url = os.environ.get("MONGO_URL", "").strip().strip('"').strip("'")
    db_name = os.environ.get("DB_NAME", "").strip().strip('"').strip("'")
    return MongoClient(mongo_url)[db_name]


def _mint_token(email, password):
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


@pytest.fixture(scope="module")
def admin_token():
    tok, err = _mint_token(TEST_SUPERADMIN_EMAIL, TEST_SUPERADMIN_PASSWORD)
    if not tok:
        pytest.skip(f"superadmin login failed: {err}")
    return tok


def _hdr(tok):
    return {"Authorization": f"Bearer {tok}"}


def _fresh_phone():
    return "9" + "".join(str(random.randint(0, 9)) for _ in range(9))


# ---------------- Regression smoke ----------------
def test_health():
    r = requests.get(f"{API}/health", timeout=15)
    assert r.status_code == 200


@pytest.mark.parametrize("path", ["/customers", "/packages", "/staff", "/leads", "/tickets"])
def test_regression_lists(admin_token, path):
    r = requests.get(f"{API}{path}", headers=_hdr(admin_token), timeout=20)
    assert r.status_code == 200, f"{path} → {r.status_code}: {r.text[:200]}"


# ---------------- Fixtures for SR flows ----------------
@pytest.fixture(scope="module")
def seed_customer(admin_token):
    """Grab an existing active customer with ward+zone mapping."""
    r = requests.get(f"{API}/customers", headers=_hdr(admin_token), timeout=20)
    r.raise_for_status()
    for c in r.json():
        if (c.get("status") in ("active", "approved")
                and c.get("ward_id") and c.get("zone_id")
                and c.get("package_id")):
            return c
    # Fallback — pick any active+mapped one
    for c in r.json():
        if c.get("status") in ("active", "approved") and c.get("zone_id"):
            return c
    pytest.skip("no active mapped customer available")


@pytest.fixture(scope="module")
def seed_pkg(admin_token, seed_customer):
    if seed_customer.get("package_id"):
        r = requests.get(f"{API}/packages", headers=_hdr(admin_token), timeout=20)
        pkgs = r.json()
        for p in pkgs:
            if p["id"] == seed_customer["package_id"]:
                return p
    # else any active pkg
    r = requests.get(f"{API}/packages", headers=_hdr(admin_token), timeout=20)
    for p in r.json():
        if p.get("status") != "inactive":
            return p
    pytest.skip("no package available")


def _create_sr(admin_token, customer, pkg):
    body = {
        "customer_id": customer["id"],
        "service_category": "bulk_pickup",
        "service_category_type": "home_service",
        "priority": "NORMAL",
        "package_id": pkg["id"],
        "source": "admin",
        "override_date": True,
    }
    r = requests.post(f"{API}/service-requests", headers=_hdr(admin_token),
                      json=body, timeout=20)
    return r


# ---------------- SR — Delete requires reason ----------------
def test_sr_delete_missing_reason_returns_422(admin_token, seed_customer, seed_pkg):
    r = _create_sr(admin_token, seed_customer, seed_pkg)
    if r.status_code != 200:
        pytest.skip(f"could not create SR: {r.status_code} {r.text[:200]}")
    rid = r.json()["id"]
    # DELETE without body
    d = requests.delete(f"{API}/service-requests/{rid}",
                         headers=_hdr(admin_token), timeout=20)
    assert d.status_code == 422, f"expected 422, got {d.status_code}: {d.text[:300]}"


def test_sr_delete_with_reason_soft_deletes(admin_token, seed_customer, seed_pkg):
    r = _create_sr(admin_token, seed_customer, seed_pkg)
    if r.status_code != 200:
        pytest.skip("no SR")
    rid = r.json()["id"]

    # Seed a notification for this SR so we can assert dismissal
    db = _mongo()
    from datetime import datetime, timezone
    notif_id = f"TEST_iter39_{rid[:8]}"
    db.notifications.insert_one({
        "id": notif_id, "tenant_id": TENANT_ID,
        "service_request_id": rid,
        "recipient_type": "customer",
        "recipient_id": seed_customer["id"],
        "subject": "test", "body": "test",
        "kind": "sr_test", "created_at": datetime.now(timezone.utc).isoformat(),
        "read_at": None, "dismissed_at": None,
    })

    d = requests.delete(f"{API}/service-requests/{rid}",
                         headers=_hdr(admin_token),
                         json={"reason": "customer changed mind"}, timeout=20)
    assert d.status_code == 200, f"{d.status_code}: {d.text[:300]}"
    body = d.json()
    assert body.get("soft_deleted") is True

    # Verify DB doc
    sr = db.service_requests.find_one({"id": rid, "tenant_id": TENANT_ID})
    assert sr["status"] == "DELETED"
    assert sr["delete_reason"] == "customer changed mind"
    assert sr.get("deleted_by")
    assert sr.get("deleted_by_name")
    assert sr.get("deleted_at")

    # Audit row with sr.soft_delete + reason
    audit = db.audit_logs.find_one(
        {"tenant_id": TENANT_ID, "action": "sr.soft_delete", "target": rid}
    )
    assert audit, "audit row missing"
    assert (audit.get("meta") or {}).get("reason") == "customer changed mind"

    # Notification dismissed
    n = db.notifications.find_one({"id": notif_id})
    assert n and n.get("dismissed_at")
    assert n.get("dismissed_reason") == "sr_deleted"

    # cleanup notif
    db.notifications.delete_one({"id": notif_id})


def test_sr_hard_delete_requires_reason_and_purges_notifications(
        admin_token, seed_customer, seed_pkg):
    r = _create_sr(admin_token, seed_customer, seed_pkg)
    if r.status_code != 200:
        pytest.skip("no SR")
    rid = r.json()["id"]
    # Move it to CANCELLED so hard-delete allowed
    c = requests.post(f"{API}/service-requests/{rid}/cancel",
                      headers=_hdr(admin_token),
                      json={"reason": "test cancel"}, timeout=20)
    assert c.status_code == 200

    db = _mongo()
    from datetime import datetime, timezone
    notif_id = f"TEST_iter39_hard_{rid[:8]}"
    db.notifications.insert_one({
        "id": notif_id, "tenant_id": TENANT_ID,
        "service_request_id": rid,
        "recipient_type": "customer", "recipient_id": seed_customer["id"],
        "subject": "hard-purge test", "body": "test",
        "kind": "sr_test", "created_at": datetime.now(timezone.utc).isoformat(),
        "read_at": None, "dismissed_at": None,
    })

    # Hard delete without reason → 422
    r_no_reason = requests.delete(f"{API}/service-requests/{rid}?hard=true",
                                    headers=_hdr(admin_token), timeout=20)
    assert r_no_reason.status_code == 422

    # With reason → 200
    r_ok = requests.delete(f"{API}/service-requests/{rid}?hard=true",
                            headers=_hdr(admin_token),
                            json={"reason": "wrong entry"}, timeout=20)
    assert r_ok.status_code == 200, r_ok.text
    assert r_ok.json().get("hard_deleted") is True

    # SR row gone
    assert db.service_requests.find_one({"id": rid}) is None
    # Notifications purged
    assert db.notifications.find_one({"id": notif_id}) is None


# ---------------- SR — Reschedule ----------------
def _schedule_sr(admin_token, customer, pkg):
    """Helper: create SR and drive it to SCHEDULED state."""
    r = _create_sr(admin_token, customer, pkg)
    if r.status_code != 200:
        return None
    rid = r.json()["id"]
    # Quote → Approve → Schedule
    requests.post(f"{API}/service-requests/{rid}/quote",
                   headers=_hdr(admin_token),
                   json={"quote_amount": 100.0}, timeout=20)
    requests.post(f"{API}/service-requests/{rid}/approve",
                   headers=_hdr(admin_token), timeout=20)
    # Schedule
    from datetime import date, timedelta
    d = (date.today() + timedelta(days=2)).isoformat()
    sched = requests.post(f"{API}/service-requests/{rid}/schedule",
                           headers=_hdr(admin_token),
                           json={"scheduled_date": d, "scheduled_slot": "09:00-11:00"},
                           timeout=20)
    if sched.status_code != 200:
        return None
    return rid


def test_sr_reschedule_missing_reason_returns_422(admin_token, seed_customer, seed_pkg):
    rid = _schedule_sr(admin_token, seed_customer, seed_pkg)
    if not rid:
        pytest.skip("could not schedule SR")
    from datetime import date, timedelta
    new_date = (date.today() + timedelta(days=5)).isoformat()
    r = requests.post(f"{API}/service-requests/{rid}/reschedule",
                      headers=_hdr(admin_token),
                      json={"new_date": new_date, "new_slot": "10:00-12:00",
                             "reason": "", "notify_customer": True,
                             "notify_staff": True}, timeout=20)
    assert r.status_code == 422, f"expected 422 for empty reason, got {r.status_code}"


def test_sr_reschedule_success_writes_history_and_notification(
        admin_token, seed_customer, seed_pkg):
    rid = _schedule_sr(admin_token, seed_customer, seed_pkg)
    if not rid:
        pytest.skip("could not schedule SR")
    from datetime import date, timedelta
    new_date = (date.today() + timedelta(days=5)).isoformat()
    r = requests.post(f"{API}/service-requests/{rid}/reschedule",
                      headers=_hdr(admin_token),
                      json={"new_date": new_date, "new_slot": "10:00-12:00",
                             "reason": "customer requested later date",
                             "notify_customer": True, "notify_staff": True},
                      timeout=20)
    assert r.status_code == 200, r.text
    assert r.json()["notifications"]["customer_notified"] is True

    db = _mongo()
    # SR doc updated
    sr = db.service_requests.find_one({"id": rid})
    assert sr["scheduled_date"] == new_date
    assert sr.get("rescheduled_at")
    assert sr["last_reschedule_reason"] == "customer requested later date"

    # history row
    h = db.sr_reschedule_history.find_one({"service_request_id": rid})
    assert h, "history row missing"
    assert h["new_date"] == new_date
    assert h["new_slot"] == "10:00-12:00"
    assert h["reason"] == "customer requested later date"
    assert h.get("actor_id")
    assert h.get("actor_name")

    # customer notification
    n = db.notifications.find_one({"service_request_id": rid,
                                    "recipient_type": "customer",
                                    "kind": "sr_rescheduled"})
    assert n, "customer notification missing"
    assert "rescheduled" in (n.get("subject") or "").lower()


# ---------------- SR — Reassign ----------------
def test_sr_reassign_writes_history_and_notifies_both_staff(
        admin_token, seed_customer, seed_pkg):
    rid = _schedule_sr(admin_token, seed_customer, seed_pkg)
    if not rid:
        pytest.skip("could not schedule SR")
    # Seed 2 field_staff docs to reassign between (or pull any existing)
    r = requests.get(f"{API}/staff", headers=_hdr(admin_token), timeout=20)
    staff_list = r.json() if r.status_code == 200 else []
    if len(staff_list) < 2:
        pytest.skip("need at least 2 staff")
    prev_staff = staff_list[0]
    new_staff = staff_list[1]

    # First manually set an initial staff via reassign
    r1 = requests.post(f"{API}/service-requests/{rid}/reassign",
                       headers=_hdr(admin_token),
                       json={"assigned_staff_id": prev_staff["id"],
                              "reason": "initial assignment"}, timeout=20)
    assert r1.status_code == 200, r1.text

    # Now reassign to a different staff
    r2 = requests.post(f"{API}/service-requests/{rid}/reassign",
                       headers=_hdr(admin_token),
                       json={"assigned_staff_id": new_staff["id"],
                              "reason": "staff conflict"}, timeout=20)
    assert r2.status_code == 200, r2.text

    db = _mongo()
    # history row with prev + new
    hist = list(db.sr_reassign_history.find({"service_request_id": rid}))
    assert len(hist) >= 2
    latest = sorted(hist, key=lambda h: h.get("created_at", ""))[-1]
    assert latest["prev_staff_id"] == prev_staff["id"]
    assert latest["new_staff_id"] == new_staff["id"]
    assert latest["reason"] == "staff conflict"
    assert latest.get("actor_id")

    # notifications for both staff
    prev_notif = db.notifications.find_one(
        {"service_request_id": rid, "recipient_id": prev_staff["id"],
         "kind": "sr_reassigned"})
    new_notif = db.notifications.find_one(
        {"service_request_id": rid, "recipient_id": new_staff["id"],
         "kind": "sr_reassigned"})
    assert prev_notif, "prev-staff notification missing"
    assert new_notif, "new-staff notification missing"


# ---------------- SR — Package visibility ----------------
def test_sr_packages_customer_scope_returns_only_assigned(admin_token):
    """When customer has package_id, /service-request-helpers/packages?customer_id=X
    returns ONLY that package."""
    r = requests.get(f"{API}/customers", headers=_hdr(admin_token), timeout=20)
    cust = next((c for c in r.json() if c.get("package_id")), None)
    if not cust:
        pytest.skip("no customer with package_id")
    r = requests.get(f"{API}/service-request-helpers/packages",
                     headers=_hdr(admin_token),
                     params={"customer_id": cust["id"]}, timeout=20)
    assert r.status_code == 200
    rows = r.json()
    assert len(rows) == 1, f"expected 1 pkg, got {len(rows)}"
    assert rows[0]["id"] == cust["package_id"]


def test_sr_packages_customer_without_pkg_falls_back_to_lsgd(admin_token):
    """When customer has no package_id, endpoint falls back to LSGD scope."""
    r = requests.get(f"{API}/customers", headers=_hdr(admin_token), timeout=20)
    cust = next((c for c in r.json() if not c.get("package_id") and c.get("lsgd_id")), None)
    if not cust:
        pytest.skip("no customer without package_id + with lsgd_id")
    r = requests.get(f"{API}/service-request-helpers/packages",
                     headers=_hdr(admin_token),
                     params={"customer_id": cust["id"]}, timeout=20)
    assert r.status_code == 200
    rows = r.json()
    # Should return >=0 packages, LSGD-scoped or legacy (no lsgd_ids)
    for p in rows:
        if p.get("lsgd_ids"):
            assert cust["lsgd_id"] in p["lsgd_ids"]


def test_me_packages_customer_scope(admin_token):
    """When customer logs in via /me and has package_id → /me/packages returns only that."""
    r = requests.get(f"{API}/customers", headers=_hdr(admin_token), timeout=20)
    cust = next((c for c in r.json() if c.get("package_id") and c.get("phone")
                  and c.get("status") in ("active", "approved")), None)
    if not cust:
        pytest.skip("no active customer with pkg + phone")
    # OTP login
    r = requests.post(f"{API}/public/customer/login/otp",
                      json={"phone": cust["phone"]}, timeout=20)
    if r.status_code != 200:
        pytest.skip(f"otp/login: {r.status_code}: {r.text[:200]}")
    otp = r.json().get("dev_otp")
    if not otp:
        db = _mongo()
        doc = db.otps.find_one({"phone": cust["phone"]})
        otp = (doc or {}).get("otp")
    if not otp:
        pytest.skip("no OTP available")
    v = requests.post(f"{API}/public/customer/login/verify",
                      json={"phone": cust["phone"], "otp": otp}, timeout=20)
    if v.status_code != 200:
        pytest.skip(f"verify: {v.status_code}: {v.text[:200]}")
    ctok = v.json().get("token") or v.json().get("access_token")
    r2 = requests.get(f"{API}/me/packages",
                      headers={"Authorization": f"Bearer {ctok}"}, timeout=20)
    assert r2.status_code == 200, r2.text
    rows = r2.json()
    assert len(rows) == 1, f"expected 1 pkg, got {len(rows)}: {[p.get('id') for p in rows]}"
    assert rows[0]["id"] == cust["package_id"]


# ---------------- INVOICE — Finance settings ----------------
def test_finance_settings_default_has_verification_flag(admin_token):
    r = requests.get(f"{API}/finance/settings", headers=_hdr(admin_token), timeout=20)
    assert r.status_code == 200
    data = r.json()
    assert "invoice_verification_required" in data
    assert isinstance(data["invoice_verification_required"], bool)


def test_finance_settings_put_persists_flag(admin_token):
    # Read current
    r = requests.get(f"{API}/finance/settings", headers=_hdr(admin_token), timeout=20)
    orig = r.json()
    # Toggle to False
    body = dict(orig)
    body["invoice_verification_required"] = False
    p = requests.put(f"{API}/finance/settings",
                     headers=_hdr(admin_token), json=body, timeout=20)
    assert p.status_code == 200, p.text
    r2 = requests.get(f"{API}/finance/settings", headers=_hdr(admin_token), timeout=20)
    assert r2.json()["invoice_verification_required"] is False
    # Restore
    body["invoice_verification_required"] = orig.get("invoice_verification_required", True)
    requests.put(f"{API}/finance/settings",
                 headers=_hdr(admin_token), json=body, timeout=20)


# ---------------- INVOICE — Draft workflow (drafts list + approve + reject) ----------------
def _seed_draft_invoice(field_staff_id="TEST_iter39_fs"):
    """Insert a fake draft invoice directly in DB for approve/reject tests."""
    db = _mongo()
    from datetime import datetime, timezone
    iid = f"TEST_iter39_inv_{random.randint(10000, 99999)}"
    inv_no = f"RSG-INV-TEST{random.randint(10000, 99999)}"
    db.invoices.insert_one({
        "id": iid, "tenant_id": TENANT_ID,
        "invoice_no": inv_no,
        "customer": {"id": "TEST_iter39_c", "name": "TEST_iter39"},
        "customer_id": "TEST_iter39_c",
        "items": [], "subtotal": 100.0, "gst_rate": 18.0,
        "gst_amount": 18.0, "total": 118.0,
        "status": "draft", "payment_status": "draft",
        "ebill_url": "",
        "source": "staff_field",
        "field_staff_id": field_staff_id,
        "field_staff_name": "TEST Staff",
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return iid, inv_no


def test_finance_drafts_list_returns_only_drafts(admin_token):
    iid, _ = _seed_draft_invoice()
    r = requests.get(f"{API}/finance/invoices/drafts",
                     headers=_hdr(admin_token), timeout=20)
    assert r.status_code == 200
    rows = r.json()
    ids = [row["id"] for row in rows]
    assert iid in ids
    # Every returned row should be status=draft
    for row in rows:
        assert row["status"] == "draft"
    # Cleanup
    _mongo().invoices.delete_one({"id": iid})


def test_finance_invoice_approve_flips_to_issued(admin_token):
    iid, inv_no = _seed_draft_invoice()
    r = requests.post(f"{API}/finance/invoices/{iid}/approve",
                      headers=_hdr(admin_token),
                      json={"remarks": "ok"}, timeout=20)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["invoice_no"] == inv_no
    assert data.get("ebill_url", "").startswith("http")

    db = _mongo()
    inv = db.invoices.find_one({"id": iid})
    assert inv["status"] == "issued"
    assert inv["payment_status"] == "unpaid"
    assert inv.get("verified_by_id")
    assert inv.get("verified_at")
    assert inv["ebill_url"].startswith("http")

    # Second call → 400
    r2 = requests.post(f"{API}/finance/invoices/{iid}/approve",
                       headers=_hdr(admin_token),
                       json={"remarks": "again"}, timeout=20)
    assert r2.status_code == 400
    assert "issued" in r2.text.lower() or "already" in r2.text.lower()
    db.invoices.delete_one({"id": iid})


def test_finance_invoice_reject_sets_status_and_notifies_staff(admin_token):
    iid, inv_no = _seed_draft_invoice(field_staff_id="TEST_iter39_notify_fs")
    r = requests.post(f"{API}/finance/invoices/{iid}/reject",
                      headers=_hdr(admin_token),
                      json={"remarks": "weight looks wrong",
                             "edit_hint": "re-weigh bag 4"}, timeout=20)
    assert r.status_code == 200, r.text

    db = _mongo()
    inv = db.invoices.find_one({"id": iid})
    assert inv["status"] == "rejected"
    assert inv["reject_remarks"] == "weight looks wrong"
    assert inv.get("rejected_by_id")

    n = db.notifications.find_one({
        "invoice_id": iid, "recipient_id": "TEST_iter39_notify_fs",
        "kind": "invoice_rejected",
    })
    assert n, "field-staff invoice_rejected notification missing"

    # Cleanup
    db.invoices.delete_one({"id": iid})
    db.notifications.delete_many({"invoice_id": iid})


def test_finance_reject_short_remarks_422(admin_token):
    iid, _ = _seed_draft_invoice()
    r = requests.post(f"{API}/finance/invoices/{iid}/reject",
                      headers=_hdr(admin_token),
                      json={"remarks": "a"}, timeout=20)  # min_length=3
    assert r.status_code == 422
    _mongo().invoices.delete_one({"id": iid})


def test_approve_non_draft_returns_400(admin_token):
    """Approving an already-issued invoice returns 400 'already issued'."""
    db = _mongo()
    iid, _ = _seed_draft_invoice()
    db.invoices.update_one({"id": iid}, {"$set": {"status": "issued"}})
    r = requests.post(f"{API}/finance/invoices/{iid}/approve",
                      headers=_hdr(admin_token),
                      json={"remarks": "x"}, timeout=20)
    assert r.status_code == 400
    db.invoices.delete_one({"id": iid})


# ---------------- Regression: legacy draft-invoices endpoints ----------------
def test_finance_legacy_draft_invoices_still_works(admin_token):
    r = requests.get(f"{API}/finance/draft-invoices",
                     headers=_hdr(admin_token), timeout=20)
    assert r.status_code == 200


# ---------------- StaffDraftInvoiceIn model — gps + verification flag ----------------
def test_staff_draft_invoice_in_model_has_gps_fields():
    """Static check: StaffDraftInvoiceIn accepts gps_accuracy and gps_address."""
    import sys
    sys.path.insert(0, "/app/backend")
    from staff_app_routes import StaffDraftInvoiceIn, StaffPackageBlock
    m = StaffDraftInvoiceIn(
        primary=StaffPackageBlock(package_id="p1"),
        latitude=9.9,
        longitude=76.2,
        gps_accuracy=12.5,
        gps_address="Test address",
    )
    assert m.gps_accuracy == 12.5
    assert m.gps_address == "Test address"


def test_staff_draft_invoice_honours_verification_flag_source_check():
    """RCA check — inspect that staff_draft_invoice USES initial_status/initial_payment
    when building the invoice doc. iter39 spec requires when verification=OFF, status='issued'."""
    src = open("/app/backend/staff_app_routes.py").read()
    # This must reference initial_status/initial_payment in the invoice insert
    idx_calc = src.find("initial_status")
    idx_insert = src.find('"status": "draft"')
    # The status assignment should be conditional, not hard-coded 'draft'
    assert idx_calc > 0, "initial_status var not defined"
    # If initial_status is unused, the flag doesn't actually change behaviour → bug
    used_in_doc = 'initial_status' in src.split("insert_one")[0].split("invoice = {")[-1]
    assert used_in_doc, (
        "BUG: staff_draft_invoice hard-codes invoice status='draft' regardless of "
        "invoice_verification_required flag — the computed initial_status/initial_payment "
        "vars are unused. When verify_required=False, invoice should be status='issued'."
    )
