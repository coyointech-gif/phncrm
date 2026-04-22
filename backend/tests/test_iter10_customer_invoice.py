"""Iteration 10 tests — Customer profile enhancements + package-aware invoices + public ebill."""
import os
import pytest
import requests

BASE = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE:
    BASE = "http://localhost:8001"

ADMIN_EMAIL = "admin@rescigo.health"
ADMIN_PASS = "Admin@123"
TENANT = "tenant_rescigo_default"
SEEDED_CUSTOMER_ID = "87d25ab1-c276-4f12-be23-3bb966078d97"
SEEDED_PACKAGE_ID = "4f65f307-7471-42e6-8887-042196fcb42d"


@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{BASE}/api/auth/login",
                      json={"email": ADMIN_EMAIL, "password": ADMIN_PASS})
    assert r.status_code == 200, r.text
    return r.json().get("access_token") or r.json().get("token")


@pytest.fixture(scope="module")
def admin_session(admin_token):
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {admin_token}",
                      "Content-Type": "application/json"})
    return s


# -------- 1) Seeded customer round-trip (preferred_service_category + package + status + frequency) --------
def test_seeded_customer_has_iter10_fields(admin_session):
    r = admin_session.get(f"{BASE}/api/customers/{SEEDED_CUSTOMER_ID}")
    assert r.status_code == 200, r.text
    c = r.json()
    assert c.get("package_id") == SEEDED_PACKAGE_ID
    assert c.get("preferred_service_category") == "home_service"
    assert c.get("service_frequency") == "on_demand"
    assert c.get("service_status") == "active"


def test_customer_profile_returns_package_snapshot_and_registration(admin_session):
    r = admin_session.get(f"{BASE}/api/customers/{SEEDED_CUSTOMER_ID}/profile")
    assert r.status_code == 200, r.text
    prof = r.json()
    c = prof["customer"]
    snap = c.get("package_snapshot")
    assert snap, "package_snapshot missing"
    assert snap["id"] == SEEDED_PACKAGE_ID
    assert "price" in snap and "gst_percent" in snap and "gst_inclusive" in snap
    # registered_by fields only get populated for customers created/registered after iter10.
    # Legacy seeded customers may not have them — accept either presence or absence here.
    # (Admin-create + public-register + verify tests cover the positive path.)
    _ = c.get("registered_by_type"), c.get("approved_by_name")


# -------- 2) Admin-created customer sets registered_* and approved_* --------
def test_admin_create_sets_registration_and_approval(admin_session):
    payload = {
        "name": "TEST_iter10 admin-created",
        "phone": "9911990011",
        "latitude": 10.0, "longitude": 76.0,
        "address": "test", "service_frequency": "weekly",
        "preferred_service_category": "drop",
        "service_status": "active",
    }
    r = admin_session.post(f"{BASE}/api/customers", json=payload)
    assert r.status_code == 200, r.text
    c = r.json()
    cid = c["id"]
    try:
        assert c.get("registered_at")
        assert c.get("registered_by_type")  # non-empty string (e.g. 'superadmin'/'admin')
        assert c.get("registered_by_id")
        assert c.get("registered_by_name")
        assert c.get("approved_at")
        assert c.get("approved_by_id")
        assert c.get("approved_by_name")
        assert c.get("status") == "approved"
        # GET verifies persistence
        g = admin_session.get(f"{BASE}/api/customers/{cid}")
        assert g.status_code == 200
        gc = g.json()
        assert gc.get("registered_by_name") == c["registered_by_name"]
        assert gc.get("approved_by_name") == c["approved_by_name"]
    finally:
        admin_session.delete(f"{BASE}/api/customers/{cid}")


# -------- 3) Public self-register sets self-registration metadata, no approved_by --------
def test_public_register_self_marker():
    phone = "9911883344"
    headers = {"X-Tenant-Id": TENANT}
    # request OTP
    r = requests.post(f"{BASE}/api/public/otp/request", json={"phone": phone}, headers=headers)
    assert r.status_code == 200, r.text
    otp = r.json()["dev_otp"]
    # verify
    r = requests.post(f"{BASE}/api/public/otp/verify",
                      json={"phone": phone, "otp": otp}, headers=headers)
    assert r.status_code == 200, r.text
    # register
    body = {
        "name": "TEST_iter10 self",
        "phone": phone, "otp": otp,
        "latitude": 10.0, "longitude": 76.0,
        "address": "self", "service_frequency": "weekly",
        "preferred_service_category": "drop",
        "service_status": "active",
    }
    r = requests.post(f"{BASE}/api/public/register", json=body, headers=headers)
    assert r.status_code == 200, r.text
    c = r.json()
    cid = c["id"]
    try:
        assert c.get("registered_by_type") == "self"
        assert c.get("registered_by_name") == "TEST_iter10 self"
        assert c.get("status") == "pending"
        assert not c.get("approved_by_id")
        assert not c.get("approved_by_name")
    finally:
        # cleanup via admin
        r = requests.post(f"{BASE}/api/auth/login",
                          json={"email": ADMIN_EMAIL, "password": ADMIN_PASS})
        tok = r.json().get("access_token")
        requests.delete(f"{BASE}/api/customers/{cid}",
                        headers={"Authorization": f"Bearer {tok}"})


# -------- 4) Verify endpoint: approved sets approved_*; rejected does not --------
def test_verify_approved_sets_approved_fields(admin_session):
    # create pending customer via public_register
    phone = "9911884455"
    headers = {"X-Tenant-Id": TENANT}
    r = requests.post(f"{BASE}/api/public/otp/request", json={"phone": phone}, headers=headers)
    otp = r.json()["dev_otp"]
    requests.post(f"{BASE}/api/public/otp/verify",
                  json={"phone": phone, "otp": otp}, headers=headers)
    body = {"name": "TEST_iter10 pending", "phone": phone, "otp": otp,
            "latitude": 10.0, "longitude": 76.0, "address": "x",
            "service_frequency": "weekly"}
    r = requests.post(f"{BASE}/api/public/register", json=body, headers=headers)
    cid = r.json()["id"]
    try:
        r = admin_session.post(f"{BASE}/api/customers/{cid}/verify",
                               json={"decision": "approved"})
        assert r.status_code == 200, r.text
        g = admin_session.get(f"{BASE}/api/customers/{cid}").json()
        assert g.get("status") == "approved"
        assert g.get("approved_at")
        assert g.get("approved_by_id")
        assert g.get("approved_by_name")
    finally:
        admin_session.delete(f"{BASE}/api/customers/{cid}")


def test_verify_rejected_leaves_approved_unset(admin_session):
    phone = "9911885566"
    headers = {"X-Tenant-Id": TENANT}
    r = requests.post(f"{BASE}/api/public/otp/request", json={"phone": phone}, headers=headers)
    otp = r.json()["dev_otp"]
    requests.post(f"{BASE}/api/public/otp/verify",
                  json={"phone": phone, "otp": otp}, headers=headers)
    body = {"name": "TEST_iter10 reject", "phone": phone, "otp": otp,
            "latitude": 10.0, "longitude": 76.0, "address": "x",
            "service_frequency": "weekly"}
    r = requests.post(f"{BASE}/api/public/register", json=body, headers=headers)
    cid = r.json()["id"]
    try:
        r = admin_session.post(f"{BASE}/api/customers/{cid}/verify",
                               json={"decision": "rejected"})
        assert r.status_code == 200
        g = admin_session.get(f"{BASE}/api/customers/{cid}").json()
        assert g.get("status") == "rejected"
        assert not g.get("approved_at")
        assert not g.get("approved_by_id")
    finally:
        admin_session.delete(f"{BASE}/api/customers/{cid}")


# -------- 5) Customer update persists new iter10 fields --------
def test_customer_update_roundtrip_new_fields(admin_session):
    # fetch seeded customer full record, mutate, PUT back
    r = admin_session.get(f"{BASE}/api/customers/{SEEDED_CUSTOMER_ID}").json()
    orig = {k: r.get(k) for k in (
        "preferred_service_category", "package_id",
        "service_status", "service_frequency")}
    payload = {
        "name": r["name"], "phone": r["phone"],
        "latitude": r["latitude"], "longitude": r["longitude"],
        "address": r.get("address", ""),
        "service_frequency": "on_demand",
        "preferred_service_category": "both",
        "package_id": SEEDED_PACKAGE_ID,
        "service_status": "temporarily_unavailable",
        "customer_type": r.get("customer_type", "residential"),
    }
    u = admin_session.put(f"{BASE}/api/customers/{SEEDED_CUSTOMER_ID}", json=payload)
    assert u.status_code == 200, u.text
    g = admin_session.get(f"{BASE}/api/customers/{SEEDED_CUSTOMER_ID}").json()
    assert g["preferred_service_category"] == "both"
    assert g["service_status"] == "temporarily_unavailable"
    assert g["service_frequency"] == "on_demand"
    # restore
    restore = {
        "name": r["name"], "phone": r["phone"],
        "latitude": r["latitude"], "longitude": r["longitude"],
        "address": r.get("address", ""),
        "service_frequency": orig["service_frequency"] or "weekly",
        "preferred_service_category": orig["preferred_service_category"],
        "package_id": orig["package_id"],
        "service_status": orig["service_status"] or "active",
        "customer_type": r.get("customer_type", "residential"),
    }
    admin_session.put(f"{BASE}/api/customers/{SEEDED_CUSTOMER_ID}", json=restore)


# -------- 6) Invoice auto-applies customer package when package_id omitted --------
def test_invoice_auto_applies_customer_package(admin_session):
    body = {"customer_id": SEEDED_CUSTOMER_ID}
    r = admin_session.post(f"{BASE}/api/finance/invoices", json=body)
    assert r.status_code == 200, r.text
    inv = r.json()
    assert inv.get("package_id") == SEEDED_PACKAGE_ID
    pkg_line = [i for i in inv["items"] if str(i.get("label", "")).startswith("Package:")]
    assert pkg_line, f"No Package: line in items: {inv['items']}"
    assert inv["total"] > 0
    # ebill_url + created_by fields
    assert inv.get("ebill_url"), "ebill_url missing"
    assert "/ebill/" in inv["ebill_url"]
    assert inv.get("created_by_id")
    assert inv.get("created_by_name")
    assert inv.get("created_by_role")
    return inv


# -------- 7) Explicit package_id override; invalid → 400 --------
def test_invoice_explicit_package_overrides(admin_session):
    # fetch any other package from /api/packages
    r = admin_session.get(f"{BASE}/api/packages")
    assert r.status_code == 200
    pkgs = r.json()
    other = next((p for p in pkgs if p["id"] != SEEDED_PACKAGE_ID), None)
    target_id = other["id"] if other else SEEDED_PACKAGE_ID
    body = {"customer_id": SEEDED_CUSTOMER_ID, "package_id": target_id}
    r = admin_session.post(f"{BASE}/api/finance/invoices", json=body)
    assert r.status_code == 200, r.text
    assert r.json().get("package_id") == target_id


def test_invoice_invalid_package_400(admin_session):
    body = {"customer_id": SEEDED_CUSTOMER_ID, "package_id": "does-not-exist-xyz"}
    r = admin_session.post(f"{BASE}/api/finance/invoices", json=body)
    assert r.status_code == 400


# -------- 8) Public ebill endpoint --------
def test_public_ebill_returns_invoice(admin_session):
    # create an invoice first
    body = {"customer_id": SEEDED_CUSTOMER_ID}
    r = admin_session.post(f"{BASE}/api/finance/invoices", json=body)
    inv = r.json()
    inv_no = inv["invoice_no"]
    # public fetch, no auth
    r = requests.get(f"{BASE}/api/ebill/{inv_no}")
    assert r.status_code == 200, r.text
    e = r.json()
    for key in ("invoice_no", "date", "customer", "items", "package_id",
                "created_by_name", "ebill_url", "tenant"):
        assert key in e, f"{key} missing from ebill response"
    assert e["invoice_no"] == inv_no
    assert e["package_id"] == SEEDED_PACKAGE_ID


def test_public_ebill_404():
    r = requests.get(f"{BASE}/api/ebill/BOGUS-INV-000000")
    assert r.status_code == 404
