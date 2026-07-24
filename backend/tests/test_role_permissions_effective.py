"""Focused bug-verification tests for editable role permissions.

User bug: after editing a built-in role's permissions, revoked modules (for
example Master Control for managers) still showed and stayed accessible.
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import bcrypt
import pytest
import requests
from motor.motor_asyncio import AsyncIOMotorClient


for env_path in ("/app/backend/.env", "/app/frontend/.env"):
    p = Path(env_path)
    if p.exists():
        for line in p.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

sys.path.insert(0, "/app/backend")

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
SUPER_EMAIL = "hello.reactdm@gmail.com"
SUPER_PASS = "Devalokam@1"
MANAGER_EMAIL = "manager@rescigo.health"
MANAGER_PASS = "Manager@123"
OTP_TEST_CODE = "12345678"
DEFAULT_MANAGER_PERMS = ["operations.*", "customers.*", "crm.*", "finance.view", "workforce.view"]
REDUCED_MANAGER_PERMS = ["operations.*", "customers.*", "crm.*"]


async def _patch_otp(challenge_id: str) -> None:
    mongo = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = mongo[os.environ["DB_NAME"]]
    hashed = bcrypt.hashpw(OTP_TEST_CODE.encode(), bcrypt.gensalt()).decode()
    await db.login_otps.update_one(
        {"id": challenge_id},
        {"$set": {"otp_hash": hashed, "attempts": 0, "consumed": False}},
    )
    mongo.close()


def _login(email: str, password: str) -> tuple[str, dict]:
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=20)
    assert r.status_code == 200, r.text
    data = r.json()
    if data.get("requires_otp"):
        asyncio.run(_patch_otp(data["challenge_id"]))
        r2 = requests.post(
            f"{API}/auth/login/verify-otp",
            json={"challenge_id": data["challenge_id"], "otp": OTP_TEST_CODE},
            timeout=20,
        )
        assert r2.status_code == 200, r2.text
        data = r2.json()
    return data["access_token"], data["user"]


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def super_token() -> str:
    return _login(SUPER_EMAIL, SUPER_PASS)[0]


def _reset_manager(super_token: str) -> None:
    r = requests.delete(f"{API}/roles/matrix/manager", headers=_h(super_token), timeout=15)
    assert r.status_code == 200, r.text


def test_manager_auth_me_returns_default_effective_permissions(super_token):
    _reset_manager(super_token)
    manager_token, login_user = _login(MANAGER_EMAIL, MANAGER_PASS)

    assert login_user.get("role") == "manager"
    assert login_user.get("permissions") == DEFAULT_MANAGER_PERMS
    assert not any(p == "master.*" or p.startswith("master.") for p in login_user["permissions"])

    me = requests.get(f"{API}/auth/me", headers=_h(manager_token), timeout=15)
    assert me.status_code == 200, me.text
    assert me.json().get("permissions") == DEFAULT_MANAGER_PERMS


def test_role_edit_affects_roles_matrix_and_fresh_manager_auth_me_then_reset(super_token):
    try:
        put = requests.put(
            f"{API}/roles/matrix/manager",
            headers=_h(super_token),
            json={"permissions": REDUCED_MANAGER_PERMS},
            timeout=15,
        )
        assert put.status_code == 200, put.text
        assert put.json().get("permissions") == REDUCED_MANAGER_PERMS

        matrix = requests.get(f"{API}/roles/matrix", headers=_h(super_token), timeout=15)
        assert matrix.status_code == 200, matrix.text
        body = matrix.json()
        assert body["roles"]["manager"] == REDUCED_MANAGER_PERMS
        assert body["overrides"]["manager"] == REDUCED_MANAGER_PERMS
        assert body["defaults"]["manager"] == DEFAULT_MANAGER_PERMS

        manager_token, login_user = _login(MANAGER_EMAIL, MANAGER_PASS)
        assert login_user.get("permissions") == REDUCED_MANAGER_PERMS
        me = requests.get(f"{API}/auth/me", headers=_h(manager_token), timeout=15)
        assert me.status_code == 200, me.text
        assert me.json().get("permissions") == REDUCED_MANAGER_PERMS
        assert not any(p == "master.*" or p.startswith("master.") for p in me.json()["permissions"])
    finally:
        _reset_manager(super_token)

    reverted_token, reverted_user = _login(MANAGER_EMAIL, MANAGER_PASS)
    assert reverted_user.get("permissions") == DEFAULT_MANAGER_PERMS
    reverted_me = requests.get(f"{API}/auth/me", headers=_h(reverted_token), timeout=15)
    assert reverted_me.status_code == 200, reverted_me.text
    assert reverted_me.json().get("permissions") == DEFAULT_MANAGER_PERMS


def test_superadmin_auth_me_permissions_all(super_token):
    me = requests.get(f"{API}/auth/me", headers=_h(super_token), timeout=15)
    assert me.status_code == 200, me.text
    assert me.json().get("role") == "superadmin"
    assert me.json().get("permissions") == ["*"]