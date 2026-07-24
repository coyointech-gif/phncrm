"""Focused live-API tests for assignable office-staff roles."""
from __future__ import annotations

import asyncio
import os
import sys
import time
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
ADMIN_EMAIL = "reactdms@gmail.com"
ADMIN_PASS = "Kingsman@1"
OTP = "12345678"
TENANT_ID = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")


async def _patch_otp(challenge_id: str) -> None:
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = client[os.environ["DB_NAME"]]
    await db.login_otps.update_one(
        {"id": challenge_id},
        {"$set": {"otp_hash": bcrypt.hashpw(OTP.encode(), bcrypt.gensalt()).decode(), "attempts": 0, "consumed": False}},
    )
    client.close()


def _login_admin() -> str:
    r = requests.post(f"{API}/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASS}, timeout=20)
    assert r.status_code == 200, r.text
    data = r.json()
    if data.get("requires_otp"):
        asyncio.run(_patch_otp(data["challenge_id"]))
        r = requests.post(f"{API}/auth/login/verify-otp", json={"challenge_id": data["challenge_id"], "otp": OTP}, timeout=20)
        assert r.status_code == 200, r.text
        data = r.json()
    return data["access_token"]


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def admin_token() -> str:
    return _login_admin()


@pytest.fixture()
def qa_cleanup():
    created_user_ids: list[str] = []
    created_role_id: str | None = None
    yield created_user_ids, lambda rid: globals().update(_last_role_id=rid)
    created_role_id = globals().get("_last_role_id")

    async def _cleanup():
        client = AsyncIOMotorClient(os.environ["MONGO_URL"])
        db = client[os.environ["DB_NAME"]]
        await db.users.delete_many({"tenant_id": TENANT_ID, "$or": [{"id": {"$in": created_user_ids}}, {"email": {"$regex": r"^pytest-office-roles-.*@mailinator\.com$"}}]})
        if created_role_id:
            await db.custom_roles.delete_one({"tenant_id": TENANT_ID, "id": created_role_id})
        client.close()

    asyncio.run(_cleanup())


def test_available_roles_endpoint_includes_builtins_and_custom_role(admin_token, qa_cleanup):
    _, remember_role = qa_cleanup
    r = requests.get(f"{API}/office-staff/available-roles", headers=_h(admin_token), timeout=20)
    assert r.status_code == 200, r.text
    roles = {x["key"]: x for x in r.json()["roles"]}
    for key in ("office", "manager", "hr", "admin", "service_coordinator"):
        assert roles[key]["builtin"] is True

    key = f"pytest_role_{int(time.time())}"
    r = requests.post(f"{API}/custom-roles", headers=_h(admin_token), json={"key": key, "label": "Pytest Role", "permissions": ["operations.view"]}, timeout=20)
    assert r.status_code == 200, r.text
    remember_role(r.json()["id"])

    r = requests.get(f"{API}/office-staff/available-roles", headers=_h(admin_token), timeout=20)
    roles = {x["key"]: x for x in r.json()["roles"]}
    assert roles[key]["builtin"] is False
    assert roles[key]["label"] == "Pytest Role"


def test_create_list_and_invalid_role_for_custom_and_new_builtin(admin_token, qa_cleanup):
    created_user_ids, remember_role = qa_cleanup
    key = f"pytest_role_{int(time.time())}"
    r = requests.post(f"{API}/custom-roles", headers=_h(admin_token), json={"key": key, "label": "Pytest Role", "permissions": ["operations.view"]}, timeout=20)
    assert r.status_code == 200, r.text
    remember_role(r.json()["id"])

    for role in (key, "admin", "service_coordinator", "office"):
        email = f"pytest-office-roles-{role.replace('_', '-')}-{int(time.time())}@mailinator.com"
        r = requests.post(f"{API}/office-staff", headers=_h(admin_token), json={"name": f"Pytest {role}", "email": email, "role": role, "password": "Pytest@123"}, timeout=25)
        assert r.status_code == 200, r.text
        created_user_ids.append(r.json()["id"])

    r = requests.get(f"{API}/office-staff?role={key}", headers=_h(admin_token), timeout=20)
    assert r.status_code == 200, r.text
    assert any(u["role"] == key for u in r.json())

    r = requests.post(f"{API}/office-staff", headers=_h(admin_token), json={"name": "Bad Role", "email": f"pytest-office-roles-bad-{int(time.time())}@mailinator.com", "role": "hacker", "password": "Pytest@123"}, timeout=20)
    assert r.status_code == 400
    assert "not assignable" in r.text
