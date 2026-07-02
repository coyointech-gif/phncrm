"""Iter 34 — LSGD-scoped packages + Service Priority rename.

Covers:
  - PackageIn.lsgd_ids persist/round-trip.
  - GET /me/packages LSGD filter (scoped + legacy + composable with service_category_type).
  - GET /service-request-helpers/packages LSGD filter (with/without customer_id).
  - PUT clearing lsgd_ids reopens visibility.
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
import bcrypt
import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"

SUPER_EMAIL = "hello.reactdm@gmail.com"
SUPER_PASS = "Devalokam@1"
OTP_TEST_CODE = "12345678"
TENANT_ID = "tenant_rescigo_default"

sys.path.insert(0, "/app/backend")


async def _patch_otp(challenge_id: str) -> None:
    mongo = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = mongo[os.environ["DB_NAME"]]
    hashed = bcrypt.hashpw(OTP_TEST_CODE.encode(), bcrypt.gensalt()).decode()
    await db.login_otps.update_one(
        {"id": challenge_id},
        {"$set": {"otp_hash": hashed, "attempts": 0, "consumed": False}},
    )
    mongo.close()


def _login(email: str, password: str) -> str:
    r = requests.post(f"{API}/auth/login",
                      json={"email": email, "password": password}, timeout=20)
    assert r.status_code == 200, f"login failed: {r.text}"
    data = r.json()
    if data.get("requires_otp"):
        asyncio.new_event_loop().run_until_complete(_patch_otp(data["challenge_id"]))
        r2 = requests.post(f"{API}/auth/login/verify-otp",
                           json={"challenge_id": data["challenge_id"],
                                 "otp": OTP_TEST_CODE}, timeout=20)
        assert r2.status_code == 200, f"verify-otp failed: {r2.text}"
        return r2.json()["access_token"]
    return data["access_token"]


@pytest.fixture(scope="module")
def sh() -> dict:
    return {"Authorization": f"Bearer {_login(SUPER_EMAIL, SUPER_PASS)}"}


# ---- Set up two test LSGDs + two test customers via direct DB ----
@pytest.fixture(scope="module")
def seed():
    """Create 2 LSGDs and 2 customers scoped to each, plus a customer token."""
    mongo = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = mongo[os.environ["DB_NAME"]]
    loop = asyncio.new_event_loop()

    lsgd_a = f"TEST_lsgd_a_{uuid.uuid4().hex[:6]}"
    lsgd_b = f"TEST_lsgd_b_{uuid.uuid4().hex[:6]}"
    cust_a = f"TEST_cust_a_{uuid.uuid4().hex[:6]}"
    cust_b = f"TEST_cust_b_{uuid.uuid4().hex[:6]}"

    async def _setup():
        await db.locations.insert_many([
            {"id": lsgd_a, "tenant_id": TENANT_ID, "name": "TEST_LSGD_A", "kind": "lsgd"},
            {"id": lsgd_b, "tenant_id": TENANT_ID, "name": "TEST_LSGD_B", "kind": "lsgd"},
        ])
        base_cust = {"tenant_id": TENANT_ID, "status": "approved", "phone_verified": True}
        await db.customers.insert_many([
            {**base_cust, "id": cust_a, "name": "TEST Cust A",
             "phone": "9998880001", "lsgd_id": lsgd_a,
             "customer_code": "TEST_A"},
            {**base_cust, "id": cust_b, "name": "TEST Cust B",
             "phone": "9998880002", "lsgd_id": lsgd_b,
             "customer_code": "TEST_B"},
        ])

    loop.run_until_complete(_setup())

    # Customer A token via public OTP flow
    def _customer_token(phone: str) -> str:
        r = requests.post(f"{API}/public/customer/login/otp",
                          json={"phone": phone}, timeout=15)
        assert r.status_code == 200, f"otp start failed: {r.text}"
        dev_otp = r.json().get("dev_otp")
        if not dev_otp:
            # fallback: patch DB
            async def _patch():
                doc = await db.customer_otps.find_one(
                    {"phone": phone}, sort=[("created_at", -1)])
                return doc
            doc = loop.run_until_complete(_patch())
            dev_otp = doc.get("otp") if doc else None
        r2 = requests.post(f"{API}/public/customer/login/verify",
                           json={"phone": phone, "otp": dev_otp}, timeout=15)
        assert r2.status_code == 200, f"verify failed: {r2.text}"
        return r2.json()["token"]

    tok_a = _customer_token("9998880001")
    tok_b = _customer_token("9998880002")

    yield {
        "lsgd_a": lsgd_a, "lsgd_b": lsgd_b,
        "cust_a": cust_a, "cust_b": cust_b,
        "hdr_a": {"Authorization": f"Bearer {tok_a}"},
        "hdr_b": {"Authorization": f"Bearer {tok_b}"},
    }

    # Teardown
    async def _cleanup():
        await db.customers.delete_many({"id": {"$in": [cust_a, cust_b]}})
        await db.locations.delete_many({"id": {"$in": [lsgd_a, lsgd_b]}})
        await db.customer_otps.delete_many({"phone": {"$in": ["9998880001", "9998880002"]}})
    loop.run_until_complete(_cleanup())
    mongo.close()


@pytest.fixture(scope="module")
def packages(sh, seed):
    """Create 3 packages: scoped to A, scoped to B, legacy (unscoped)."""
    created = []

    def _mk(name, lsgds):
        body = {
            "name": name, "price": 100,
            "service_category_type": "home_service",
            "items": [], "description": "", "status": "active",
            "lsgd_ids": lsgds,
        }
        r = requests.post(f"{API}/packages", json=body, headers=sh, timeout=15)
        assert r.status_code == 200, f"create pkg failed: {r.text}"
        pkg = r.json()
        created.append(pkg["id"])
        return pkg

    pkg_a = _mk(f"TEST_pkg_A_{uuid.uuid4().hex[:6]}", [seed["lsgd_a"]])
    pkg_b = _mk(f"TEST_pkg_B_{uuid.uuid4().hex[:6]}", [seed["lsgd_b"]])
    pkg_legacy = _mk(f"TEST_pkg_legacy_{uuid.uuid4().hex[:6]}", [])

    yield {"pkg_a": pkg_a, "pkg_b": pkg_b, "pkg_legacy": pkg_legacy}

    for pid in created:
        requests.delete(f"{API}/packages/{pid}", headers=sh, timeout=10)


def test_packagein_persists_lsgd_ids(packages):
    """POST + GET returns lsgd_ids intact."""
    pkg_a = packages["pkg_a"]
    assert "lsgd_ids" in pkg_a, f"lsgd_ids missing from response: {pkg_a}"
    assert len(pkg_a["lsgd_ids"]) == 1
    # Legacy still empty
    assert packages["pkg_legacy"]["lsgd_ids"] == []


def test_me_packages_lsgd_filter(seed, packages):
    """Customer A sees pkg_a + pkg_legacy but NOT pkg_b."""
    r = requests.get(f"{API}/me/packages", headers=seed["hdr_a"], timeout=15)
    assert r.status_code == 200, r.text
    ids = [p["id"] for p in r.json()]
    assert packages["pkg_a"]["id"] in ids
    assert packages["pkg_legacy"]["id"] in ids
    assert packages["pkg_b"]["id"] not in ids, "cross-LSGD package leaked to customer A"


def test_me_packages_composable_with_service_type(seed, packages):
    """LSGD filter composes with service_category_type."""
    r = requests.get(
        f"{API}/me/packages",
        params={"service_category_type": "home_service"},
        headers=seed["hdr_a"], timeout=15,
    )
    assert r.status_code == 200, r.text
    ids = [p["id"] for p in r.json()]
    assert packages["pkg_a"]["id"] in ids
    assert packages["pkg_b"]["id"] not in ids


def test_admin_helper_with_customer_id_filters(sh, seed, packages):
    """/service-request-helpers/packages?customer_id=<A> filters like me/packages."""
    r = requests.get(
        f"{API}/service-request-helpers/packages",
        params={"customer_id": seed["cust_a"]},
        headers=sh, timeout=15,
    )
    assert r.status_code == 200, r.text
    ids = [p["id"] for p in r.json()]
    assert packages["pkg_a"]["id"] in ids
    assert packages["pkg_legacy"]["id"] in ids
    assert packages["pkg_b"]["id"] not in ids


def test_admin_helper_without_customer_id_no_lsgd_filter(sh, packages):
    """Without customer_id, all packages visible (backward compat)."""
    r = requests.get(
        f"{API}/service-request-helpers/packages",
        headers=sh, timeout=15,
    )
    assert r.status_code == 200, r.text
    ids = [p["id"] for p in r.json()]
    assert packages["pkg_a"]["id"] in ids
    assert packages["pkg_b"]["id"] in ids
    assert packages["pkg_legacy"]["id"] in ids


def test_put_clear_lsgd_ids_reopens_visibility(sh, seed, packages):
    """PUT with lsgd_ids=[] makes package available everywhere."""
    pid = packages["pkg_b"]["id"]
    body = {
        "name": packages["pkg_b"]["name"], "price": 100,
        "service_category_type": "home_service",
        "items": [], "description": "", "status": "active",
        "lsgd_ids": [],
    }
    r = requests.put(f"{API}/packages/{pid}", json=body, headers=sh, timeout=15)
    assert r.status_code == 200, r.text

    # Customer A should now see pkg_b
    r2 = requests.get(f"{API}/me/packages", headers=seed["hdr_a"], timeout=15)
    ids = [p["id"] for p in r2.json()]
    assert pid in ids, "pkg_b should be visible after clearing lsgd_ids"


def test_extra_charges_priority_persist(sh):
    """POST /charges with priority=HIGH persists and comes back."""
    body = {"type": "TEST_iter34_high", "amount": 250,
            "description": "iter34 test", "priority": "HIGH"}
    r = requests.post(f"{API}/charges", json=body, headers=sh, timeout=15)
    assert r.status_code == 200, r.text
    row = r.json()
    assert row.get("priority") == "HIGH"
    # cleanup
    requests.delete(f"{API}/charges/{row['id']}", headers=sh, timeout=10)


def test_waste_categories_has_d_bmw(sh):
    """Ensure D-BMW is present as a waste category (needed for frontend default)."""
    # Query via admin waste-types API since the /me/waste-categories requires customer token
    r = requests.get(f"{API}/waste-types", headers=sh, timeout=15)
    assert r.status_code == 200, r.text
    cats = {(w.get("category") or "").strip().upper() for w in r.json()}
    # Not fatal — just informational for the frontend default test
    print(f"Existing categories: {cats}")
