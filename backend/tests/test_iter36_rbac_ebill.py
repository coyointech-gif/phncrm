"""Iter 36 — validate the 4-fix batch:
  P0: office_staff can create leads / tickets / followups (previously 403)
  P0 regression: superadmin/admin still can; govt still 403
  P1: /api/modules-catalog exposes submodules under crm & other modules
  P1: /api/roles/matrix returns 200 and includes updated office_staff perms
  P1: /api/custom-roles accepts submodule permission keys
  P1: invoice ebill_url points to https://www.rescigo.in (never preview host)
  P1 regression: /health /customers /packages /staff /ebill/{no} still 200
"""
import os
import bcrypt
import pytest
import requests
from pymongo import MongoClient

from conftest import (  # noqa: E402
    TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD,
    TEST_SUPERADMIN_EMAIL, TEST_SUPERADMIN_PASSWORD,
    TEST_GOV_EMAIL, TEST_GOV_PASSWORD,
    TEST_OFFICE_STAFF_PASSWORD,
)

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
assert BASE_URL, "REACT_APP_BACKEND_URL must be set"
API = f"{BASE_URL}/api"

OFFICE_EMAIL = os.environ.get("TEST_OFFICE_STAFF_EMAIL", "office@rescigo.health")
OFFICE_PW = os.environ.get("TEST_OFFICE_STAFF_PASSWORD", TEST_OFFICE_STAFF_PASSWORD)


def _mongo():
    mongo_url = os.environ.get("MONGO_URL", "").strip().strip('"').strip("'")
    db_name = os.environ.get("DB_NAME", "").strip().strip('"').strip("'")
    client = MongoClient(mongo_url)
    return client[db_name]


def _login(session, email, password):
    return session.post(f"{API}/auth/login",
                        json={"email": email, "password": password}, timeout=20)


def _mint_token(email, password):
    """Password → (OTP bypass via DB) → access_token."""
    s = requests.Session()
    r = _login(s, email, password)
    if r.status_code != 200:
        return None, f"login {r.status_code}: {r.text[:200]}"
    data = r.json()
    if "access_token" in data:
        return data["access_token"], None
    if not data.get("requires_otp"):
        return None, f"unexpected login shape: {data}"
    cid = data.get("challenge_id")
    if not cid:
        return None, "no challenge_id"
    db = _mongo()
    plain = "12345678"
    hashed = bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()
    res = db.login_otps.update_one(
        {"id": cid},
        {"$set": {"otp_hash": hashed, "attempts": 0, "consumed": False}},
    )
    if res.matched_count == 0:
        return None, f"login_otps row not found for cid={cid}"
    v = s.post(f"{API}/auth/login/verify-otp",
               json={"challenge_id": cid, "otp": plain}, timeout=15)
    if v.status_code != 200:
        return None, f"verify-otp {v.status_code}: {v.text[:200]}"
    return v.json().get("access_token"), None


# ---------------- fixtures ----------------
@pytest.fixture(scope="module")
def admin_token():
    tok, err = _mint_token(TEST_SUPERADMIN_EMAIL, TEST_SUPERADMIN_PASSWORD)
    if not tok:
        pytest.skip(f"superadmin login failed: {err}")
    return tok


@pytest.fixture(scope="module")
def office_token(admin_token):
    """Return an office_staff token. If the seeded office@rescigo.health
    account doesn't exist or credentials fail, create/reset via admin API
    then retry."""
    tok, err = _mint_token(OFFICE_EMAIL, OFFICE_PW)
    if tok:
        return tok

    # Try to reset password via admin.  Find the user id in Mongo.
    db = _mongo()
    u = db.users.find_one({"email": OFFICE_EMAIL.lower()},
                          {"_id": 0, "id": 1, "role": 1, "status": 1})
    hdr = {"Authorization": f"Bearer {admin_token}"}
    if u:
        # Reset password directly via bcrypt to sidestep resend-email path
        new_hash = bcrypt.hashpw(OFFICE_PW.encode(), bcrypt.gensalt()).decode()
        db.users.update_one(
            {"id": u["id"]},
            {"$set": {"password_hash": new_hash, "status": "active",
                       "must_change_password": False}},
        )
    else:
        # Create fresh via admin API
        r = requests.post(
            f"{API}/office-staff", headers=hdr, timeout=20,
            json={"name": "Iter36 Office Staff", "email": OFFICE_EMAIL,
                  "phone": "9876500036", "role": "office",
                  "password": OFFICE_PW, "hourly_rate": 0, "base_salary": 0},
        )
        if r.status_code not in (200, 201):
            pytest.skip(f"cannot create office_staff via admin: "
                        f"{r.status_code} {r.text[:200]}")

    tok, err = _mint_token(OFFICE_EMAIL, OFFICE_PW)
    if not tok:
        pytest.skip(f"office_staff login still fails after seed: {err}")
    return tok


@pytest.fixture(scope="module")
def gov_token():
    tok, err = _mint_token(TEST_GOV_EMAIL, TEST_GOV_PASSWORD)
    if not tok:
        pytest.skip(f"gov login failed: {err}")
    return tok


def _hdr(tok):
    return {"Authorization": f"Bearer {tok}"}


# ---------------- P1 regression / smoke ----------------
def test_health():
    r = requests.get(f"{API}/health", timeout=15)
    assert r.status_code == 200, r.text


def test_customers_list(admin_token):
    r = requests.get(f"{API}/customers", headers=_hdr(admin_token), timeout=20)
    assert r.status_code == 200, r.text
    assert isinstance(r.json(), list)


def test_packages_list(admin_token):
    r = requests.get(f"{API}/packages", headers=_hdr(admin_token), timeout=20)
    assert r.status_code == 200


def test_staff_list(admin_token):
    r = requests.get(f"{API}/staff", headers=_hdr(admin_token), timeout=20)
    assert r.status_code == 200


# ---------------- P1: modules-catalog & submodules ----------------
def test_modules_catalog_has_submodules(admin_token):
    r = requests.get(f"{API}/modules-catalog", headers=_hdr(admin_token), timeout=20)
    assert r.status_code == 200, r.text
    body = r.json()
    modules = {m["key"]: m for m in body["modules"]}
    # CRM must have leads / tickets / followups / contacts submodules
    crm = modules.get("crm")
    assert crm and "submodules" in crm, "crm module missing submodules"
    crm_sub_keys = {s["key"] for s in crm["submodules"]}
    for expected in ("crm.leads", "crm.tickets", "crm.followups", "crm.contacts"):
        assert expected in crm_sub_keys, f"missing crm submodule {expected}, got {crm_sub_keys}"
    # Each submodule must have view/edit/add children
    for s in crm["submodules"]:
        child_keys = {c["key"] for c in s["children"]}
        for cap in ("view", "edit", "add"):
            assert f"{s['key']}.{cap}" in child_keys, \
                f"{s['key']} missing {cap} child"
    # Other modules also expose submodules
    for mod in ("finance", "operations", "workforce", "commerce", "master"):
        m = modules.get(mod)
        assert m, f"module {mod} missing"
        assert m.get("submodules"), f"{mod} has no submodules"
    # all_keys must contain the submodule perm keys we care about
    all_keys = set(body["all_keys"])
    for key in ("crm.leads.view", "crm.leads.edit", "finance.invoices.view",
                "workforce.payroll.edit", "master.pricing.add"):
        assert key in all_keys, f"all_keys missing {key}"


def test_roles_matrix(admin_token):
    r = requests.get(f"{API}/roles/matrix", headers=_hdr(admin_token), timeout=20)
    assert r.status_code == 200, r.text
    roles = r.json()["roles"]
    for role in ("office_staff", "office"):
        perms = roles.get(role, [])
        for cap in ("crm.edit", "customers.edit", "tickets.edit"):
            assert cap in perms, f"role {role} missing {cap} in matrix; got {perms}"


def test_custom_role_accepts_submodule_keys(admin_token):
    key = "iter36_test_role_sub"
    hdr = _hdr(admin_token)
    # Clean up any leftover from previous run
    db = _mongo()
    db.custom_roles.delete_many({"key": key})
    r = requests.post(
        f"{API}/custom-roles", headers=hdr, timeout=20,
        json={"key": key, "label": "Iter36 Sub Perms",
              "description": "test submodule perm keys",
              "permissions": ["crm.leads.view", "crm.leads.edit",
                               "finance.invoices.view"]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body["permissions"]) == {"crm.leads.view", "crm.leads.edit",
                                          "finance.invoices.view"}
    # cleanup
    rid = body["id"]
    requests.delete(f"{API}/custom-roles/{rid}", headers=hdr, timeout=15)


# ---------------- P0: office_staff CRM writes ----------------
def _fresh_phone():
    import random
    return "9" + "".join(str(random.randint(0, 9)) for _ in range(9))


def test_office_staff_create_lead(office_token):
    r = requests.post(
        f"{API}/leads", headers=_hdr(office_token), timeout=20,
        json={"name": "Iter36 OS Lead", "phone": _fresh_phone(),
              "source": "phone", "notes": "office-staff smoke"},
    )
    assert r.status_code == 200, f"office_staff /leads should be 200: {r.status_code} {r.text[:200]}"
    body = r.json()
    assert body["name"] == "Iter36 OS Lead"
    assert "id" in body
    # keep the id around for the followup test
    global _OS_LEAD_ID
    _OS_LEAD_ID = body["id"]


def test_office_staff_create_ticket(office_token):
    r = requests.post(
        f"{API}/tickets", headers=_hdr(office_token), timeout=20,
        json={"customer_name": "Iter36 Walkin", "phone": "9876500036",
              "issue": "office-staff smoke ticket", "priority": "low"},
    )
    assert r.status_code == 200, f"office_staff /tickets should be 200: {r.status_code} {r.text[:200]}"
    body = r.json()
    assert body["issue"] == "office-staff smoke ticket"
    assert body.get("ticket_no", "").startswith("TKT-")


def test_office_staff_create_followup(office_token):
    lid = globals().get("_OS_LEAD_ID")
    if not lid:
        pytest.skip("office_staff lead not created")
    r = requests.post(
        f"{API}/followups", headers=_hdr(office_token), timeout=20,
        json={"lead_id": lid, "scheduled_for": "2026-02-01T09:00:00+00:00",
              "note": "iter36 followup"},
    )
    assert r.status_code == 200, f"/followups: {r.status_code} {r.text[:200]}"


# ---------------- P0 regression: superadmin still works, govt still blocked ----------------
def test_superadmin_create_lead(admin_token):
    r = requests.post(
        f"{API}/leads", headers=_hdr(admin_token), timeout=20,
        json={"name": "Iter36 SA Lead", "phone": _fresh_phone(),
              "source": "phone"},
    )
    assert r.status_code == 200, r.text


def test_govt_cannot_create_lead(gov_token):
    r = requests.post(
        f"{API}/leads", headers=_hdr(gov_token), timeout=20,
        json={"name": "Iter36 Gov Lead", "phone": _fresh_phone(),
              "source": "phone"},
    )
    assert r.status_code == 403, f"gov should be 403 but got {r.status_code}: {r.text[:200]}"


def test_govt_cannot_create_ticket(gov_token):
    r = requests.post(
        f"{API}/tickets", headers=_hdr(gov_token), timeout=20,
        json={"customer_name": "X", "issue": "should be blocked", "priority": "low"},
    )
    assert r.status_code == 403, f"gov should be 403 but got {r.status_code}: {r.text[:200]}"


# ---------------- P1: e-bill URL sanitisation ----------------
def test_invoice_ebill_url_production(admin_token):
    """Create an invoice and verify ebill_url resolves to www.rescigo.in
    even though we call the backend via the preview host."""
    hdr = _hdr(admin_token)
    # Pick any tenant customer
    r = requests.get(f"{API}/customers", headers=hdr, timeout=20)
    assert r.status_code == 200
    customers = r.json()
    # Prefer an approved/active customer so the follow-up PDF test can login
    approved = [c for c in customers if c.get("status") in ("approved", "active")]
    if not approved:
        pytest.skip("no approved customer available to invoice against")
    cust = approved[0]

    r = requests.post(
        f"{API}/finance/invoices", headers=hdr, timeout=30,
        json={"customer_id": cust["id"],
              "waste_lines": [], "product_lines": [],
              "extra_charge_ids": [], "distance_km": 0,
              "consolidated_segments": [
                  {"service_date": "2026-01-15",
                   "label": "Iter36 test line",
                   "amount": 100.0},
              ]},
    )
    assert r.status_code == 200, f"invoice create failed: {r.status_code} {r.text[:300]}"
    inv = r.json()
    ebill = inv.get("ebill_url", "")
    assert ebill.startswith("https://www.rescigo.in/ebill/"), \
        f"ebill_url must be prod domain, got {ebill!r}"

    # GET single invoice also enforces prod domain
    r2 = requests.get(f"{API}/finance/invoices/{inv['id']}",
                       headers=hdr, timeout=20)
    assert r2.status_code == 200
    assert r2.json().get("ebill_url", "").startswith("https://www.rescigo.in/ebill/"), \
        f"GET invoice ebill_url wrong: {r2.json().get('ebill_url')}"

    # Public /api/ebill/{invoice_no} must still work (no auth)
    inv_no = inv["invoice_no"]
    r3 = requests.get(f"{API}/ebill/{inv_no}", timeout=20)
    assert r3.status_code == 200, f"public /api/ebill/{inv_no}: {r3.status_code} {r3.text[:200]}"
    payload = r3.json()
    assert payload.get("ebill_url", "").startswith("https://www.rescigo.in/ebill/"), \
        f"public ebill_url wrong: {payload.get('ebill_url')}"

    # Stash invoice id + customer for the customer-PDF test
    globals()["_INV_ID"] = inv["id"]
    globals()["_INV_CUST_PHONE"] = cust.get("phone", "")


def test_customer_invoice_pdf_prod_url(admin_token):
    """Login as the invoiced customer via phone OTP dev flow and download
    the PDF — must return 200 (the ebill URL rendered inside the PDF is
    built from the sanitised production base URL)."""
    phone = globals().get("_INV_CUST_PHONE")
    inv_id = globals().get("_INV_ID")
    if not phone or not inv_id:
        pytest.skip("no invoice/customer from previous test")
    # Step 1: request OTP
    s = requests.Session()
    r = s.post(f"{API}/public/customer/login/otp",
               json={"phone": phone}, timeout=20)
    if r.status_code != 200:
        pytest.skip(f"customer OTP request failed: {r.status_code} {r.text[:200]}")
    dev_otp = r.json().get("dev_otp")
    if not dev_otp:
        pytest.skip("no dev_otp returned — cannot verify without OTP")
    r = s.post(f"{API}/public/customer/login/verify",
               json={"phone": phone, "otp": dev_otp}, timeout=20)
    assert r.status_code == 200, r.text
    tok = r.json().get("token")
    r = s.get(f"{API}/me/invoices/{inv_id}/pdf",
              headers={"Authorization": f"Bearer {tok}"}, timeout=30)
    assert r.status_code == 200, f"/me/invoices/{inv_id}/pdf: {r.status_code} {r.text[:200]}"
    assert r.headers.get("content-type", "").startswith("application/pdf"), \
        f"unexpected content-type {r.headers.get('content-type')}"
    assert len(r.content) > 500, "PDF suspiciously small"
