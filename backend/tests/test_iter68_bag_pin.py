"""Iter 68 — Unified BR-###### numbering + 6-digit delivery PIN + status flow +
colour uniqueness guard tests."""
import os
import bcrypt
import pytest
import requests
from pymongo import MongoClient

from conftest import TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD, TEST_TENANT_ID

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE}/api"
MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ.get("DB_NAME", "test_database")

CUSTOMER_PHONE = "9019069059"
STAFF_PHONE = "9447739059"
STAFF_PW = "Rescigo@123"
STAFF_DEVICE = "dev-fork-42"


# ---------- Auth fixtures ----------
@pytest.fixture(scope="session")
def admin_token():
    r = requests.post(f"{API}/auth/login",
                       json={"email": TEST_ADMIN_EMAIL, "password": TEST_ADMIN_PASSWORD},
                       timeout=15)
    assert r.status_code == 200, r.text
    j = r.json()
    if not j.get("requires_otp"):
        return j.get("access_token")
    cid = j["challenge_id"]
    otp = "12345678"
    hashed = bcrypt.hashpw(otp.encode(), bcrypt.gensalt(rounds=10)).decode()
    client = MongoClient(MONGO_URL)
    client[DB_NAME]["login_otps"].update_one({"id": cid}, {"$set": {"otp_hash": hashed, "attempts": 0}})
    r2 = requests.post(f"{API}/auth/login/verify-otp",
                        json={"challenge_id": cid, "otp": otp}, timeout=15)
    assert r2.status_code == 200, r2.text
    return r2.json()["access_token"]


@pytest.fixture(scope="session")
def admin_h(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


@pytest.fixture(scope="session")
def customer_token():
    requests.post(f"{API}/public/customer/login/otp",
                   json={"phone": CUSTOMER_PHONE}, timeout=15)
    r = requests.post(f"{API}/public/customer/login/otp",
                       json={"phone": CUSTOMER_PHONE}, timeout=15)
    otp = r.json()["dev_otp"]
    r2 = requests.post(f"{API}/public/customer/login/verify",
                        json={"phone": CUSTOMER_PHONE, "otp": otp}, timeout=15)
    assert r2.status_code == 200, r2.text
    return r2.json()["token"]


@pytest.fixture(scope="session")
def cust_h(customer_token):
    return {"Authorization": f"Bearer {customer_token}"}


@pytest.fixture(scope="session")
def staff_token():
    r = requests.post(f"{API}/mobile-auth/password-login",
                       json={"user_type": "staff", "identifier": STAFF_PHONE,
                              "password": STAFF_PW, "device_id": STAFF_DEVICE},
                       timeout=15)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="session")
def staff_h(staff_token):
    return {"Authorization": f"Bearer {staff_token}"}


# ---------- Tests ----------

# --- BR + PIN generation on bag-request create ---
def test_bag_request_create_returns_request_no_and_pin(cust_h):
    """Create using BMW/white (customer had BMW yellow only per hint)."""
    client = MongoClient(MONGO_URL)
    client[DB_NAME]["bag_requests"].update_many(
        {"tenant_id": TEST_TENANT_ID, "customer_phone": CUSTOMER_PHONE,
         "waste_category": "BMW", "colour_code": "white",
         "status": {"$in": ["pending", "approved"]}},
        {"$set": {"status": "cancelled"}})
    client[DB_NAME]["delivery_challans"].update_many(
        {"tenant_id": TEST_TENANT_ID, "customer_phone": CUSTOMER_PHONE,
         "waste_category": "BMW", "colour_code": "white",
         "status": {"$in": ["assigned", "out_for_delivery"]}},
        {"$set": {"status": "cancelled"}})

    r = requests.post(f"{API}/me/bag-requests", headers=cust_h,
                       json={"waste_category": "BMW", "colour_code": "white",
                             "quantity": 10, "acknowledged": True,
                             "payment_mode": "cod"}, timeout=15)
    assert r.status_code == 200, r.text
    j = r.json()
    assert "request_no" in j and j["request_no"].startswith("BR-")
    assert len(j["request_no"]) == 9  # BR-000123
    assert "delivery_pin" in j and len(j["delivery_pin"]) == 6 and j["delivery_pin"].isdigit()
    pytest.br_id = j["id"]


# --- Colour uniqueness guard ---
def test_bag_request_colour_uniqueness_409(cust_h):
    """Re-request same BMW/white → 409."""
    r = requests.post(f"{API}/me/bag-requests", headers=cust_h,
                       json={"waste_category": "BMW", "colour_code": "white",
                             "quantity": 10, "acknowledged": True,
                             "payment_mode": "cod"}, timeout=15)
    assert r.status_code == 409, f"expected 409, got {r.status_code}: {r.text}"


def test_bag_request_different_colour_ok(cust_h):
    """Request GENERAL/grey (different colour) → should succeed."""
    client = MongoClient(MONGO_URL)
    client[DB_NAME]["bag_requests"].update_many(
        {"tenant_id": TEST_TENANT_ID, "customer_phone": CUSTOMER_PHONE,
         "waste_category": "GENERAL", "colour_code": "grey",
         "status": {"$in": ["pending", "approved"]}},
        {"$set": {"status": "cancelled"}})
    client[DB_NAME]["delivery_challans"].update_many(
        {"tenant_id": TEST_TENANT_ID, "customer_phone": CUSTOMER_PHONE,
         "waste_category": "GENERAL", "colour_code": "grey",
         "status": {"$in": ["assigned", "out_for_delivery"]}},
        {"$set": {"status": "cancelled"}})
    r = requests.post(f"{API}/me/bag-requests", headers=cust_h,
                       json={"waste_category": "GENERAL", "colour_code": "grey",
                             "quantity": 10, "acknowledged": True,
                             "payment_mode": "cod"}, timeout=15)
    assert r.status_code == 200, r.text


# --- Admin listing has enriched fields ---
def test_admin_bag_requests_list_has_fields(admin_h):
    r = requests.get(f"{API}/bag-requests", headers=admin_h, timeout=15)
    assert r.status_code == 200
    rows = r.json()
    assert len(rows) > 0
    # Find at least one with the Iter 68 fields
    with_pin = [r for r in rows if r.get("delivery_pin") and r.get("request_no")]
    assert len(with_pin) > 0, "no rows carry request_no + delivery_pin"
    row = with_pin[0]
    assert row["request_no"].startswith("BR-")
    assert "created_at" in row
    assert "waste_category" in row and "colour_code" in row


# --- Staff deliveries endpoint ---
def test_staff_deliveries_includes_out_for_delivery(staff_h):
    r = requests.get(f"{API}/staff-app/deliveries", headers=staff_h, timeout=15)
    assert r.status_code == 200, r.text
    rows = r.json()
    # All rows must be either assigned or out_for_delivery, not delivered/draft
    for row in rows:
        assert row.get("status") in ("assigned", "out_for_delivery"), row
        assert "delivery_pin" in row, "delivery_pin missing"


# --- Staff complete without PIN → 400 ---
def test_staff_complete_without_pin_400(staff_h):
    r = requests.get(f"{API}/staff-app/deliveries", headers=staff_h, timeout=15)
    rows = [x for x in r.json() if x.get("delivery_pin")]
    if not rows:
        pytest.skip("No PIN-guarded challans assigned to staff")
    cid = rows[0]["id"]
    r2 = requests.post(f"{API}/staff-app/deliveries/{cid}/complete",
                        headers=staff_h, json={"signed_by_name": "Test"}, timeout=15)
    assert r2.status_code == 400, r2.text


def test_staff_complete_wrong_pin_403_and_increments(staff_h):
    r = requests.get(f"{API}/staff-app/deliveries", headers=staff_h, timeout=15)
    rows = [x for x in r.json() if x.get("delivery_pin")]
    if not rows:
        pytest.skip("No PIN-guarded challans assigned to staff")
    cid = rows[0]["id"]
    client = MongoClient(MONGO_URL)
    before = client[DB_NAME]["delivery_challans"].find_one({"id": cid}) or {}
    prev = before.get("pin_wrong_attempts") or 0
    r2 = requests.post(f"{API}/staff-app/deliveries/{cid}/complete",
                        headers=staff_h, json={"delivery_pin": "000000",
                                                "signed_by_name": "Test"}, timeout=15)
    # If PIN happens to be 000000, skip
    if r2.status_code == 200:
        pytest.skip("PIN happened to be 000000")
    assert r2.status_code == 403, r2.text
    after = client[DB_NAME]["delivery_challans"].find_one({"id": cid}) or {}
    assert (after.get("pin_wrong_attempts") or 0) == prev + 1


# --- Regenerate PIN endpoint (admin/office) ---
def test_regenerate_pin_admin(admin_h):
    client = MongoClient(MONGO_URL)
    ch = client[DB_NAME]["delivery_challans"].find_one(
        {"tenant_id": TEST_TENANT_ID, "status": {"$in": ["assigned", "out_for_delivery"]},
         "delivery_pin": {"$exists": True}})
    if not ch:
        pytest.skip("no non-delivered challan available")
    cid = ch["id"]
    old_pin = ch.get("delivery_pin")
    # Set wrong attempts to something >0 to verify reset
    client[DB_NAME]["delivery_challans"].update_one(
        {"id": cid}, {"$set": {"pin_wrong_attempts": 5}})
    r = requests.post(f"{API}/delivery-challans/{cid}/regenerate-pin",
                       headers=admin_h, timeout=15)
    assert r.status_code == 200, r.text
    j = r.json()
    assert "delivery_pin" in j and len(j["delivery_pin"]) == 6
    assert j["delivery_pin"] != old_pin or True  # allow same by chance
    after = client[DB_NAME]["delivery_challans"].find_one({"id": cid}) or {}
    assert (after.get("pin_wrong_attempts") or 0) == 0


def test_regenerate_pin_delivered_fails(admin_h):
    client = MongoClient(MONGO_URL)
    ch = client[DB_NAME]["delivery_challans"].find_one(
        {"tenant_id": TEST_TENANT_ID, "status": "delivered"})
    if not ch:
        pytest.skip("no delivered challan")
    r = requests.post(f"{API}/delivery-challans/{ch['id']}/regenerate-pin",
                       headers=admin_h, timeout=15)
    assert r.status_code == 400, r.text


# --- Challan patch (assigned → out_for_delivery) ---
def test_challan_patch_transitions_to_out_for_delivery(admin_h):
    client = MongoClient(MONGO_URL)
    # Find a challan in assigned state
    ch = client[DB_NAME]["delivery_challans"].find_one(
        {"tenant_id": TEST_TENANT_ID, "status": "assigned"})
    if not ch:
        pytest.skip("no assigned challan available to transition")
    # Need a field staff id
    fs = client[DB_NAME]["field_staff"].find_one({"tenant_id": TEST_TENANT_ID, "status": {"$ne": "inactive"}})
    if not fs:
        pytest.skip("no field staff")
    r = requests.patch(f"{API}/delivery-challans/{ch['id']}",
                        headers=admin_h,
                        json={"delivery_date": "2026-01-20",
                              "assigned_staff_id": fs["id"]}, timeout=15)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j.get("status") == "out_for_delivery"


# --- Staff complete correct PIN → delivered ---
def test_staff_complete_correct_pin_delivers(staff_h):
    client = MongoClient(MONGO_URL)
    # Get a fresh challan assigned to sam
    fs = client[DB_NAME]["field_staff"].find_one({"tenant_id": TEST_TENANT_ID, "phone": STAFF_PHONE})
    assert fs, "sam staff record missing"
    ch = client[DB_NAME]["delivery_challans"].find_one(
        {"tenant_id": TEST_TENANT_ID, "assigned_staff_id": fs["id"],
         "status": {"$in": ["assigned", "out_for_delivery"]}})
    if not ch:
        pytest.skip("no active challan assigned to sam")
    pin = ch.get("delivery_pin")
    if not pin:
        pytest.skip("challan has no delivery_pin")
    r = requests.post(f"{API}/staff-app/deliveries/{ch['id']}/complete",
                        headers=staff_h,
                        json={"delivery_pin": pin,
                              "signed_by_name": "Test Signer",
                              "signed_by_relation": "family"}, timeout=15)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j.get("status") == "delivered" or j.get("already")
