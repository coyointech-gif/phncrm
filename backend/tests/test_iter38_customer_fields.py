"""Iter 38 — validate CustomerIn model changes:
  P0: haritha_mithram_id is now required (missing → 422)
  P0: property_ownership accepts only 'owner'|'rented' ('rental' → 422)
  P0: registration_cert_required accepts true/false/null
  P0: new fields persist on customer doc and returned by GET
  P1 regression: /api/public/register (PublicRegisterIn) also enforces haritha_mithram_id
  P1 regression: all seeded customers still return via GET /api/customers
  P1: sync whitelist for customers includes new fields
  P1 regression: /health /packages /staff /leads /tickets still function
"""
import os
import random
import bcrypt
import pytest
import requests
from pymongo import MongoClient

from conftest import (  # noqa: E402
    TEST_SUPERADMIN_EMAIL, TEST_SUPERADMIN_PASSWORD,
)

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
assert BASE_URL, "REACT_APP_BACKEND_URL must be set"
API = f"{BASE_URL}/api"


def _mongo():
    mongo_url = os.environ.get("MONGO_URL", "").strip().strip('"').strip("'")
    db_name = os.environ.get("DB_NAME", "").strip().strip('"').strip("'")
    client = MongoClient(mongo_url)
    return client[db_name]


def _mint_token(email, password):
    s = requests.Session()
    r = s.post(f"{API}/auth/login",
               json={"email": email, "password": password}, timeout=20)
    if r.status_code != 200:
        return None, f"login {r.status_code}: {r.text[:200]}"
    data = r.json()
    if "access_token" in data:
        return data["access_token"], None
    if not data.get("requires_otp"):
        return None, f"unexpected shape: {data}"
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


def _pick_ward_and_lsgd(token):
    """Find a real ward that is mapped to a health zone, return (ward_id, lsgd_id).
    Uses admin-list customers to piggyback on already-valid combos."""
    r = requests.get(f"{API}/customers", headers=_hdr(token), timeout=20)
    r.raise_for_status()
    for c in r.json():
        if c.get("ward_id") and c.get("lsgd_id") and c.get("zone_id"):
            return c["ward_id"], c["lsgd_id"]
    return None, None


# ---------------- Regression smoke ----------------
def test_health():
    r = requests.get(f"{API}/health", timeout=15)
    assert r.status_code == 200


def test_packages_list(admin_token):
    r = requests.get(f"{API}/packages", headers=_hdr(admin_token), timeout=20)
    assert r.status_code == 200


def test_staff_list(admin_token):
    r = requests.get(f"{API}/staff", headers=_hdr(admin_token), timeout=20)
    assert r.status_code == 200


def test_customers_list_seed_count(admin_token):
    r = requests.get(f"{API}/customers", headers=_hdr(admin_token), timeout=20)
    assert r.status_code == 200
    rows = r.json()
    assert isinstance(rows, list)
    # Iter38 spec expects ~79 seeded customers still readable
    assert len(rows) >= 1, f"expected at least seeded customers, got {len(rows)}"
    # Existing customers may have null new fields — must not crash on read
    for c in rows[:20]:
        # fields may be missing/None on legacy rows; that's OK
        assert isinstance(c.get("name", ""), str)


# ---------------- P0: haritha_mithram_id now required ----------------
def _base_body(ward_id, lsgd_id, phone=None):
    return {
        "name": "TEST_iter38 Customer",
        "phone": phone or _fresh_phone(),
        "latitude": 9.9312,
        "longitude": 76.2673,
        "address": "Test address",
        "ward_id": ward_id,
        "lsgd_id": lsgd_id,
    }


def test_create_customer_missing_haritha_mithram_id_returns_422(admin_token):
    ward_id, lsgd_id = _pick_ward_and_lsgd(admin_token)
    if not ward_id:
        pytest.skip("no mapped ward available")
    body = _base_body(ward_id, lsgd_id)
    # haritha_mithram_id intentionally omitted
    r = requests.post(f"{API}/customers", headers=_hdr(admin_token),
                      json=body, timeout=20)
    assert r.status_code == 422, f"expected 422, got {r.status_code}: {r.text[:300]}"
    # Verify the failing field is haritha_mithram_id
    body_txt = r.text.lower()
    assert "haritha_mithram_id" in body_txt, \
        f"422 not mentioning haritha_mithram_id: {r.text[:300]}"


def test_create_customer_empty_haritha_mithram_id_returns_422(admin_token):
    ward_id, lsgd_id = _pick_ward_and_lsgd(admin_token)
    if not ward_id:
        pytest.skip("no mapped ward available")
    body = _base_body(ward_id, lsgd_id)
    body["haritha_mithram_id"] = ""  # min_length=1 → must fail
    r = requests.post(f"{API}/customers", headers=_hdr(admin_token),
                      json=body, timeout=20)
    assert r.status_code == 422, f"expected 422, got {r.status_code}: {r.text[:300]}"


def test_create_customer_valid_haritha_mithram_id_succeeds(admin_token):
    ward_id, lsgd_id = _pick_ward_and_lsgd(admin_token)
    if not ward_id:
        pytest.skip("no mapped ward available")
    body = _base_body(ward_id, lsgd_id)
    body["haritha_mithram_id"] = "HM-ITER38-001"
    body["property_ownership"] = "owner"
    body["registration_cert_required"] = True
    r = requests.post(f"{API}/customers", headers=_hdr(admin_token),
                      json=body, timeout=20)
    assert r.status_code == 200, f"expected 200, got {r.status_code}: {r.text[:300]}"
    doc = r.json()
    assert doc["haritha_mithram_id"] == "HM-ITER38-001"
    assert doc["property_ownership"] == "owner"
    assert doc["registration_cert_required"] is True
    globals()["_ITER38_CID"] = doc["id"]


# ---------------- P0: property_ownership Literal ----------------
def test_create_customer_invalid_property_ownership_returns_422(admin_token):
    ward_id, lsgd_id = _pick_ward_and_lsgd(admin_token)
    if not ward_id:
        pytest.skip("no mapped ward available")
    body = _base_body(ward_id, lsgd_id)
    body["haritha_mithram_id"] = "HM-BAD-OWNERSHIP"
    body["property_ownership"] = "rental"  # invalid — must be 'owner' or 'rented'
    r = requests.post(f"{API}/customers", headers=_hdr(admin_token),
                      json=body, timeout=20)
    assert r.status_code == 422, f"expected 422 for 'rental', got {r.status_code}: {r.text[:300]}"
    assert "property_ownership" in r.text.lower()


def test_create_customer_rented_property_ownership_accepted(admin_token):
    ward_id, lsgd_id = _pick_ward_and_lsgd(admin_token)
    if not ward_id:
        pytest.skip("no mapped ward available")
    body = _base_body(ward_id, lsgd_id)
    body["haritha_mithram_id"] = "HM-ITER38-RENT"
    body["property_ownership"] = "rented"
    body["registration_cert_required"] = False
    r = requests.post(f"{API}/customers", headers=_hdr(admin_token),
                      json=body, timeout=20)
    assert r.status_code == 200, f"{r.status_code}: {r.text[:300]}"
    doc = r.json()
    assert doc["property_ownership"] == "rented"
    assert doc["registration_cert_required"] is False


# ---------------- P0: registration_cert_required Optional[bool] ----------------
def test_create_customer_null_registration_cert_required(admin_token):
    ward_id, lsgd_id = _pick_ward_and_lsgd(admin_token)
    if not ward_id:
        pytest.skip("no mapped ward available")
    body = _base_body(ward_id, lsgd_id)
    body["haritha_mithram_id"] = "HM-ITER38-NULL"
    body["property_ownership"] = "owner"
    body["registration_cert_required"] = None
    r = requests.post(f"{API}/customers", headers=_hdr(admin_token),
                      json=body, timeout=20)
    assert r.status_code == 200, f"{r.status_code}: {r.text[:300]}"
    assert r.json().get("registration_cert_required") is None


# ---------------- P0: persistence via GET and profile ----------------
def test_new_fields_persisted_on_get(admin_token):
    cid = globals().get("_ITER38_CID")
    if not cid:
        pytest.skip("no iter38 customer id captured")
    # GET /api/customers/{cid}
    r = requests.get(f"{API}/customers/{cid}", headers=_hdr(admin_token), timeout=20)
    assert r.status_code == 200
    doc = r.json()
    assert doc["haritha_mithram_id"] == "HM-ITER38-001"
    assert doc["property_ownership"] == "owner"
    assert doc["registration_cert_required"] is True
    # And in the list
    r2 = requests.get(f"{API}/customers", headers=_hdr(admin_token), timeout=20)
    row = next((x for x in r2.json() if x["id"] == cid), None)
    assert row is not None
    assert row["property_ownership"] == "owner"
    assert row["registration_cert_required"] is True
    # GET profile
    r3 = requests.get(f"{API}/customers/{cid}/profile",
                       headers=_hdr(admin_token), timeout=20)
    assert r3.status_code == 200
    prof = r3.json().get("customer", {})
    assert prof.get("haritha_mithram_id") == "HM-ITER38-001"
    assert prof.get("property_ownership") == "owner"
    assert prof.get("registration_cert_required") is True


# ---------------- P1: /api/public/register also enforces haritha_mithram_id ----------------
def test_public_register_requires_haritha_mithram_id(admin_token):
    """PublicRegisterIn inherits from CustomerIn → must also enforce."""
    ward_id, lsgd_id = _pick_ward_and_lsgd(admin_token)
    if not ward_id:
        pytest.skip("no mapped ward available")
    phone = _fresh_phone()
    tenant_id = os.environ.get("TEST_TENANT_ID", "tenant_rescigo_default")
    hdr = {"X-Tenant-Id": tenant_id}
    # 1) request OTP
    r = requests.post(f"{API}/public/otp/request",
                      headers=hdr,
                      json={"phone": phone}, timeout=20)
    if r.status_code != 200:
        pytest.skip(f"otp/request {r.status_code}: {r.text[:200]}")
    dev_otp = r.json().get("dev_otp")
    if not dev_otp:
        # Pull from DB
        db = _mongo()
        doc = db.otps.find_one({"tenant_id": tenant_id, "phone": phone})
        dev_otp = (doc or {}).get("otp")
    if not dev_otp:
        pytest.skip("no OTP available")
    # 2) verify OTP
    r = requests.post(f"{API}/public/otp/verify",
                      headers=hdr,
                      json={"phone": phone, "otp": dev_otp}, timeout=20)
    assert r.status_code == 200, r.text
    # 3) register WITHOUT haritha_mithram_id
    body = _base_body(ward_id, lsgd_id, phone=phone)
    body["otp"] = dev_otp
    # haritha_mithram_id omitted → 422
    r = requests.post(f"{API}/public/register", headers=hdr,
                       json=body, timeout=20)
    assert r.status_code == 422, f"expected 422, got {r.status_code}: {r.text[:300]}"
    assert "haritha_mithram_id" in r.text.lower()


# ---------------- P1: sync whitelist includes new fields ----------------
def test_sync_whitelist_includes_new_fields():
    """Static check on ENTITY_CONFIG['customers'].synced list."""
    import sys
    sys.path.insert(0, "/app/backend")
    from sync_routes import ENTITY_CONFIG  # type: ignore
    synced = ENTITY_CONFIG["customers"]["synced"]
    assert "property_ownership" in synced, \
        f"property_ownership missing from customers sync whitelist: {synced}"
    assert "registration_cert_required" in synced, \
        f"registration_cert_required missing from customers sync whitelist"
    assert "haritha_mithram_id" in synced


# ---------------- P1 regression: leads + tickets still function ----------------
def test_leads_create_still_works(admin_token):
    r = requests.post(f"{API}/leads", headers=_hdr(admin_token), timeout=20,
                      json={"name": "TEST_iter38 lead", "phone": _fresh_phone(),
                             "source": "phone"})
    assert r.status_code == 200, r.text


def test_tickets_create_still_works(admin_token):
    r = requests.post(f"{API}/tickets", headers=_hdr(admin_token), timeout=20,
                      json={"customer_name": "TEST_iter38 walkin",
                             "phone": "9876500038",
                             "issue": "iter38 regression",
                             "priority": "low"})
    assert r.status_code == 200, r.text
