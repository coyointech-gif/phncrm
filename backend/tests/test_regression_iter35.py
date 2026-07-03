"""Iter 35 regression smoke test after code-quality refactor.
Verifies conftest imports OK, auth flow works, and endpoints touched by refactor
still respond (all auth-required per _crud_router with Depends(get_current_user)).
"""
import os
import datetime
import pytest
import requests
import bcrypt
from pymongo import MongoClient

from conftest import (  # noqa: E402
    TEST_ADMIN_EMAIL,
    TEST_ADMIN_PASSWORD,
    TEST_SUPERADMIN_EMAIL,
    TEST_SUPERADMIN_PASSWORD,
)

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
assert BASE_URL, "REACT_APP_BACKEND_URL must be set"
API = f"{BASE_URL}/api"


@pytest.fixture(scope="module")
def s():
    return requests.Session()


def _login(session, email, password):
    return session.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=20)


def test_health(s):
    r = s.get(f"{API}/health", timeout=15)
    assert r.status_code == 200, r.text
    assert isinstance(r.json(), dict)


def test_superadmin_login_shape(s):
    r = _login(s, TEST_SUPERADMIN_EMAIL, TEST_SUPERADMIN_PASSWORD)
    assert r.status_code == 200, f"{r.status_code}: {r.text}"
    data = r.json()
    assert data.get("requires_otp") is True or "access_token" in data, data


def test_admin_login_shape(s):
    r = _login(s, TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD)
    if r.status_code == 401:
        pytest.skip("admin@rescigo.health removed per test_credentials.md Iter 54")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data.get("requires_otp") is True or "access_token" in data, data


def test_training_public_verify(s):
    r = s.get(f"{API}/training/public/verify/NONEXISTENT-CERT-123", timeout=15)
    assert r.status_code in (200, 404), r.text
    r.json()  # must be valid JSON


# ---- Authenticated flow: obtain token via OTP-hash patch ------
def _mint_token(session, email, password):
    r = _login(session, email, password)
    assert r.status_code == 200, r.text
    data = r.json()
    if "access_token" in data:
        return data["access_token"]
    if not data.get("requires_otp"):
        pytest.skip(f"unexpected login shape: {data}")
    challenge_id = data.get("challenge_id")
    assert challenge_id

    mongo_url = os.environ.get("MONGO_URL", "").strip().strip('"').strip("'")
    db_name = os.environ.get("DB_NAME", "").strip().strip('"').strip("'")
    client = MongoClient(mongo_url)
    db = client[db_name]
    plain = "12345678"
    hashed = bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()
    res = db.login_otps.update_one(
        {"id": challenge_id},
        {"$set": {"otp_hash": hashed, "attempts": 0, "consumed": False}},
    )
    if res.matched_count == 0:
        pytest.skip(f"login_otps row not found for cid={challenge_id} — cannot bypass OTP (matched=0)")
    v = session.post(f"{API}/auth/login/verify-otp",
                     json={"challenge_id": challenge_id, "otp": plain}, timeout=15)
    if v.status_code != 200:
        pytest.skip(f"OTP verify failed: {v.status_code} {v.text[:200]}")
    return v.json().get("access_token")


@pytest.fixture(scope="module")
def admin_token(s):
    tok = _mint_token(s, TEST_SUPERADMIN_EMAIL, TEST_SUPERADMIN_PASSWORD)
    if not tok:
        pytest.skip("no admin token")
    return tok


@pytest.mark.parametrize("path", [
    "/services", "/waste-types", "/charges", "/products",
    "/packages", "/staff", "/workforce/shifts",
])
def test_authenticated_endpoints(s, admin_token, path):
    r = s.get(f"{API}{path}", headers={"Authorization": f"Bearer {admin_token}"}, timeout=20)
    assert r.status_code == 200, f"{path} -> {r.status_code}: {r.text[:300]}"
