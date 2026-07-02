"""Iter 31 — Superadmin Staff Management enhancements.

Covers:
  - GET /api/modules-catalog
  - POST/GET/PUT/DELETE /api/custom-roles (+ reserved key + unknown perm)
  - POST /api/office-staff/bulk-delete (wrong pw / self-id / correct pw soft-delete)
  - POST /api/staff/bulk-delete (field staff)
  - POST /api/office-staff/{sid}/change-email
  - POST /api/office-staff/{sid}/resend-password
  - _scrub_preview_urls unit test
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


@pytest.fixture(scope="module")
def super_token() -> str:
    r = requests.post(f"{API}/auth/login",
                      json={"email": SUPER_EMAIL, "password": SUPER_PASS},
                      timeout=20)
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
def sh(super_token):
    return {"Authorization": f"Bearer {super_token}"}


@pytest.fixture(scope="module")
def me(sh):
    r = requests.get(f"{API}/auth/me", headers=sh, timeout=10)
    assert r.status_code == 200
    return r.json()


# ==============================================================
# 1) Modules Catalog
# ==============================================================
def test_modules_catalog(sh):
    r = requests.get(f"{API}/modules-catalog", headers=sh, timeout=15)
    assert r.status_code == 200, r.text
    data = r.json()
    assert "modules" in data and "all_keys" in data
    keys = [m["key"] for m in data["modules"]]
    for expected in ["customers", "operations", "finance", "workforce", "certificates"]:
        assert expected in keys, f"missing module {expected}"
    assert len(data["modules"]) >= 12, f"expected >=12 modules, got {len(data['modules'])}"
    assert "customers.view" in data["all_keys"]


def test_modules_catalog_requires_auth():
    r = requests.get(f"{API}/modules-catalog", timeout=10)
    assert r.status_code in (401, 403)


# ==============================================================
# 2) Custom Roles CRUD
# ==============================================================
@pytest.fixture(scope="module")
def custom_role(sh):
    """Create a role; yields the created dict, cleans up after."""
    key = f"TEST_logi_{uuid.uuid4().hex[:6]}"
    r = requests.post(f"{API}/custom-roles", headers=sh, json={
        "key": key.lower(),
        "label": "Logistics Lead",
        "permissions": ["customers.view", "operations.edit"],
    }, timeout=15)
    assert r.status_code == 200, r.text
    role = r.json()
    yield role
    # cleanup
    requests.delete(f"{API}/custom-roles/{role['id']}", headers=sh, timeout=15)


def test_create_custom_role(custom_role):
    assert custom_role["user_count"] == 0
    assert "id" in custom_role
    assert set(custom_role["permissions"]) == {"customers.view", "operations.edit"}


def test_list_custom_roles(sh, custom_role):
    r = requests.get(f"{API}/custom-roles", headers=sh, timeout=15)
    assert r.status_code == 200
    ids = [x["id"] for x in r.json()]
    assert custom_role["id"] in ids
    match = next(x for x in r.json() if x["id"] == custom_role["id"])
    assert "user_count" in match


def test_update_custom_role(sh, custom_role):
    r = requests.put(f"{API}/custom-roles/{custom_role['id']}", headers=sh, json={
        "label": "Logistics Lead 2",
        "permissions": ["customers.view"],
    }, timeout=15)
    assert r.status_code == 200
    # verify persisted
    r = requests.get(f"{API}/custom-roles", headers=sh, timeout=15)
    row = next(x for x in r.json() if x["id"] == custom_role["id"])
    assert row["label"] == "Logistics Lead 2"
    assert row["permissions"] == ["customers.view"]


def test_update_unknown_permission_400(sh, custom_role):
    r = requests.put(f"{API}/custom-roles/{custom_role['id']}", headers=sh, json={
        "permissions": ["x.y.z"],
    }, timeout=15)
    assert r.status_code == 400
    assert "Unknown permission key" in r.text


def test_reserved_key_400(sh):
    for key in ["admin", "manager", "office", "field_staff", "superadmin"]:
        r = requests.post(f"{API}/custom-roles", headers=sh, json={
            "key": key, "label": "x", "permissions": [],
        }, timeout=15)
        assert r.status_code == 400, f"key={key} got {r.status_code}"
        assert "reserved" in r.text.lower()


def test_delete_custom_role_when_no_users(sh):
    key = f"test_del_{uuid.uuid4().hex[:6]}"
    r = requests.post(f"{API}/custom-roles", headers=sh, json={
        "key": key, "label": "To Delete", "permissions": [],
    }, timeout=15)
    assert r.status_code == 200
    rid = r.json()["id"]
    r = requests.delete(f"{API}/custom-roles/{rid}", headers=sh, timeout=15)
    assert r.status_code == 200
    # verify gone
    r = requests.get(f"{API}/custom-roles", headers=sh, timeout=15)
    assert rid not in [x["id"] for x in r.json()]


# ==============================================================
# 3) Office staff bulk-delete + change-email + resend-password
# ==============================================================
@pytest.fixture
def seed_office_staff(sh):
    """Create 2 office staff and clean up after."""
    ids = []
    for i in range(2):
        pw = f"TempPass_{uuid.uuid4().hex[:6]}A1"
        email = f"test_bulk_{uuid.uuid4().hex[:6]}@example.com"
        r = requests.post(f"{API}/office-staff", headers=sh, json={
            "name": f"TEST Bulk {i}",
            "email": email,
            "phone": f"999888{uuid.uuid4().hex[:4]}",
            "role": "office",
            "password": pw,
        }, timeout=20)
        assert r.status_code == 200, r.text
        ids.append((r.json()["id"], email, pw))
    yield ids
    # cleanup (hard delete for cleanliness)
    for sid, _, _ in ids:
        requests.post(f"{API}/office-staff/bulk-delete", headers=sh, json={
            "ids": [sid], "password": SUPER_PASS, "hard": True,
        }, timeout=15)


def test_bulk_delete_wrong_password(sh, seed_office_staff):
    ids = [s[0] for s in seed_office_staff]
    r = requests.post(f"{API}/office-staff/bulk-delete", headers=sh, json={
        "ids": ids, "password": "WRONG_PASSWORD",
    }, timeout=15)
    assert r.status_code == 401
    assert "Incorrect password" in r.text


def test_bulk_delete_self_400(sh, me):
    r = requests.post(f"{API}/office-staff/bulk-delete", headers=sh, json={
        "ids": [me["id"]], "password": SUPER_PASS,
    }, timeout=15)
    assert r.status_code == 400


def test_bulk_delete_soft_success(sh, seed_office_staff):
    ids = [s[0] for s in seed_office_staff]
    r = requests.post(f"{API}/office-staff/bulk-delete", headers=sh, json={
        "ids": ids, "password": SUPER_PASS,
    }, timeout=15)
    assert r.status_code == 200
    assert r.json().get("soft_deleted") == len(ids)
    # verify still in DB but inactive
    for sid in ids:
        r2 = requests.get(f"{API}/office-staff/{sid}", headers=sh, timeout=10)
        assert r2.status_code == 200
        assert r2.json()["status"] == "inactive"
        assert r2.json().get("deleted_at")


def test_change_email(sh, seed_office_staff):
    sid, orig_email, _ = seed_office_staff[0]
    new_email = f"test_new_{uuid.uuid4().hex[:6]}@example.com"
    r = requests.post(f"{API}/office-staff/{sid}/change-email", headers=sh, json={
        "email": new_email,
    }, timeout=15)
    assert r.status_code == 200, r.text
    # verify persisted
    r2 = requests.get(f"{API}/office-staff/{sid}", headers=sh, timeout=10)
    assert r2.json()["email"] == new_email


def test_change_email_conflict(sh, seed_office_staff):
    sid_a, _, _ = seed_office_staff[0]
    _, email_b, _ = seed_office_staff[1]
    r = requests.post(f"{API}/office-staff/{sid_a}/change-email", headers=sh, json={
        "email": email_b,
    }, timeout=15)
    assert r.status_code == 400
    assert "already registered" in r.text.lower()


def test_resend_password(sh, seed_office_staff):
    sid, email, old_pw = seed_office_staff[0]
    r = requests.post(f"{API}/office-staff/{sid}/resend-password", headers=sh, timeout=25)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["success"] is True
    assert data["email_status"] in ("sent", "failed", "queued")
    assert data["sent_to"] == email
    # must_change_password should be set
    r2 = requests.get(f"{API}/office-staff/{sid}", headers=sh, timeout=10)
    assert r2.json().get("must_change_password") is True
    # old password no longer works
    r3 = requests.post(f"{API}/auth/login",
                       json={"email": email, "password": old_pw}, timeout=15)
    assert r3.status_code == 401 or (r3.status_code == 200 and not r3.json().get("access_token") and not r3.json().get("requires_otp"))


# ==============================================================
# 4) Field staff bulk delete
# ==============================================================
@pytest.fixture
def seed_field_staff(sh):
    ids = []
    for i in range(2):
        r = requests.post(f"{API}/staff", headers=sh, json={
            "name": f"TEST Field {uuid.uuid4().hex[:4]}",
            "phone": f"7000{uuid.uuid4().hex[:6]}",
            "role": "field_staff",
        }, timeout=15)
        assert r.status_code == 200, r.text
        ids.append(r.json()["id"])
    yield ids


def test_field_bulk_delete_wrong_pw(sh, seed_field_staff):
    r = requests.post(f"{API}/staff/bulk-delete", headers=sh, json={
        "ids": seed_field_staff, "password": "WRONG",
    }, timeout=15)
    assert r.status_code == 401


def test_field_bulk_delete_soft(sh, seed_field_staff):
    r = requests.post(f"{API}/staff/bulk-delete", headers=sh, json={
        "ids": seed_field_staff, "password": SUPER_PASS,
    }, timeout=15)
    assert r.status_code == 200
    assert r.json().get("soft_deleted") == len(seed_field_staff)
    # verify still in DB (with include_deleted)
    r2 = requests.get(f"{API}/staff?include_deleted=true", headers=sh, timeout=15)
    matched = [s for s in r2.json() if s["id"] in seed_field_staff]
    for s in matched:
        assert s["status"] == "inactive"
        assert s.get("deleted_at")


# ==============================================================
# 5) URL scrubber unit test
# ==============================================================
def test_scrub_preview_urls():
    from email_service import _scrub_preview_urls
    html = 'Click <a href="https://rescigo-master-panel.preview.emergentagent.com/reset?token=abc">here</a>'
    result = _scrub_preview_urls(html)
    assert "preview.emergentagent.com" not in result
    assert "https://www.rescigo.in" in result
    assert "/reset?token=abc" in result


def test_scrub_multiple_urls():
    from email_service import _scrub_preview_urls
    txt = "Login at https://rescigo-master-panel.preview.emergentagent.com/admin or http://localhost:3000/x"
    out = _scrub_preview_urls(txt)
    assert "preview.emergentagent.com" not in out
    assert "localhost" not in out
    assert out.count("www.rescigo.in") == 2
