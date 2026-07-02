"""Iter 33 — Editable built-in roles + canonical modules catalog.

Focus:
  - GET /api/modules-catalog: 12 modules, each with view/edit/add + advanced.
  - GET /api/roles/matrix: structure {roles, defaults, overrides, ...}.
  - PUT /api/roles/matrix/{role_key}: manager override; 404 unknown; 403 for
    admin editing superadmin; success for superadmin.
  - DELETE /api/roles/matrix/{role_key}: removes override.
  - POST /api/custom-roles with new .add keys validates fine; unknown -> 400.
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
ADMIN_EMAIL = "reactdms@gmail.com"
ADMIN_PASS = "Kingsman@1"
OTP_TEST_CODE = "12345678"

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
        asyncio.get_event_loop().run_until_complete(_patch_otp(data["challenge_id"]))
        r2 = requests.post(f"{API}/auth/login/verify-otp",
                           json={"challenge_id": data["challenge_id"],
                                 "otp": OTP_TEST_CODE}, timeout=20)
        assert r2.status_code == 200, f"verify-otp failed: {r2.text}"
        return r2.json()["access_token"]
    return data["access_token"]


@pytest.fixture(scope="module")
def sh() -> dict:
    return {"Authorization": f"Bearer {_login(SUPER_EMAIL, SUPER_PASS)}"}


@pytest.fixture(scope="module")
def ah() -> dict:
    return {"Authorization": f"Bearer {_login(ADMIN_EMAIL, ADMIN_PASS)}"}


# ==============================================================
# Modules catalog — canonical view/edit/add + advanced
# ==============================================================
def test_modules_catalog_shape(sh):
    r = requests.get(f"{API}/modules-catalog", headers=sh, timeout=10)
    assert r.status_code == 200, r.text
    data = r.json()
    assert "modules" in data and "all_keys" in data
    modules = data["modules"]
    assert len(modules) == 12, f"expected 12 modules, got {len(modules)}"
    for m in modules:
        caps = {c.get("capability") for c in m["children"]}
        assert {"view", "edit", "add"}.issubset(caps), f"module {m['key']} missing canonical caps"
        keys = [c["key"] for c in m["children"]]
        assert f"{m['key']}.view" in keys
        assert f"{m['key']}.edit" in keys
        assert f"{m['key']}.add" in keys
    all_keys = data["all_keys"]
    assert isinstance(all_keys, list) and len(all_keys) > 0
    for k in ("customers.add", "operations.add", "certificates.add",
               "customers.view", "customers.edit", "customers.delete",
               "customers.export"):
        assert k in all_keys, f"missing {k}"


# ==============================================================
# Roles matrix — structure + defaults == roles when no overrides
# ==============================================================
def test_roles_matrix_shape_and_reset_first(sh):
    # Ensure clean slate on manager override so roles==defaults for manager
    requests.delete(f"{API}/roles/matrix/manager", headers=sh, timeout=10)
    r = requests.get(f"{API}/roles/matrix", headers=sh, timeout=10)
    assert r.status_code == 200
    d = r.json()
    for key in ("roles", "defaults", "overrides", "tracked_roles",
                 "manage_roles", "office_roles"):
        assert key in d, f"missing {key}"
    assert isinstance(d["roles"], dict) and isinstance(d["defaults"], dict)
    assert isinstance(d["overrides"], dict)
    # manager override reset above, so should match defaults
    assert "manager" not in d["overrides"]
    assert d["roles"]["manager"] == d["defaults"]["manager"]


# ==============================================================
# PUT builtin role override — manager
# ==============================================================
def test_put_builtin_role_manager(sh):
    new_perms = ["customers.view", "customers.edit", "crm.*"]
    r = requests.put(f"{API}/roles/matrix/manager", headers=sh,
                     json={"permissions": new_perms}, timeout=10)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["success"] is True
    assert body["role"] == "manager"
    assert body["permissions"] == new_perms

    # Verify GET reflects override
    g = requests.get(f"{API}/roles/matrix", headers=sh, timeout=10).json()
    assert g["overrides"].get("manager") == new_perms
    assert g["roles"]["manager"] == new_perms
    # defaults unchanged
    assert "operations.*" in g["defaults"]["manager"]


def test_put_builtin_role_unknown_404(sh):
    r = requests.put(f"{API}/roles/matrix/nonexistent", headers=sh,
                     json={"permissions": []}, timeout=10)
    assert r.status_code == 404


def test_put_superadmin_by_admin_forbidden(ah):
    r = requests.put(f"{API}/roles/matrix/superadmin", headers=ah,
                     json={"permissions": ["*"]}, timeout=10)
    assert r.status_code == 403, r.text


def test_put_superadmin_by_superadmin_ok(sh):
    r = requests.put(f"{API}/roles/matrix/superadmin", headers=sh,
                     json={"permissions": ["*"]}, timeout=10)
    assert r.status_code == 200, r.text
    # cleanup
    requests.delete(f"{API}/roles/matrix/superadmin", headers=sh, timeout=10)


# ==============================================================
# DELETE builtin role override — reset
# ==============================================================
def test_delete_builtin_role_manager(sh):
    # Ensure an override exists
    requests.put(f"{API}/roles/matrix/manager", headers=sh,
                 json={"permissions": ["customers.view"]}, timeout=10)
    r = requests.delete(f"{API}/roles/matrix/manager", headers=sh, timeout=10)
    assert r.status_code == 200
    b = r.json()
    assert b["success"] is True
    assert isinstance(b.get("reverted_to"), list)
    assert "operations.*" in b["reverted_to"]

    g = requests.get(f"{API}/roles/matrix", headers=sh, timeout=10).json()
    assert "manager" not in g["overrides"]


def test_delete_builtin_role_unknown_404(sh):
    r = requests.delete(f"{API}/roles/matrix/nonexistent", headers=sh, timeout=10)
    assert r.status_code == 404


# ==============================================================
# Custom role with new .add keys
# ==============================================================
def test_custom_role_new_add_keys(sh):
    key = f"test_role_{uuid.uuid4().hex[:6]}"
    payload = {
        "key": key, "label": "TEST Iter33 Role",
        "permissions": ["customers.add", "operations.add", "certificates.add",
                         "customers.view"],
    }
    r = requests.post(f"{API}/custom-roles", headers=sh, json=payload, timeout=15)
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    assert set(r.json()["permissions"]) == set(payload["permissions"])
    # cleanup
    requests.delete(f"{API}/custom-roles/{rid}", headers=sh, timeout=10)


def test_custom_role_unknown_key_400(sh):
    payload = {
        "key": f"test_bad_{uuid.uuid4().hex[:6]}",
        "label": "TEST bad",
        "permissions": ["bogus.something"],
    }
    r = requests.post(f"{API}/custom-roles", headers=sh, json=payload, timeout=10)
    assert r.status_code == 400
