"""Focused bug-verification tests for staff soft-delete visibility.

User bug: deleted staff were marked deleted but still displayed in the default
staff lists. These tests verify deleted rows are hidden by default and only
returned when include_deleted=true.
"""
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
SUPER_EMAIL = "hello.reactdm@gmail.com"
SUPER_PASS = "Devalokam@1"
OTP_TEST_CODE = "12345678"


async def _patch_otp(challenge_id: str) -> None:
    mongo = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = mongo[os.environ["DB_NAME"]]
    hashed = bcrypt.hashpw(OTP_TEST_CODE.encode(), bcrypt.gensalt()).decode()
    await db.login_otps.update_one(
        {"id": challenge_id},
        {"$set": {"otp_hash": hashed, "attempts": 0, "consumed": False}},
    )
    mongo.close()


def _login(email: str = SUPER_EMAIL, password: str = SUPER_PASS) -> str:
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
        return r2.json()["access_token"]
    return data["access_token"]


@pytest.fixture(scope="module")
def sh() -> dict:
    return {"Authorization": f"Bearer {_login()}", "Content-Type": "application/json"}


def _ids(rows):
    return {r.get("id") for r in rows}


def test_field_staff_delete_hidden_by_default_and_visible_when_included(sh):
    stamp = int(time.time() * 1000)
    payload = {
        "name": f"TEST SoftDelete Field {stamp}",
        "phone": f"8899{stamp % 10000000:07d}",
        "email": f"test-field-delete-{stamp}@rescigo-test.example.com",
        "role": "field_staff",
        "status": "active",
    }
    created = requests.post(f"{API}/staff", headers=sh, json=payload, timeout=15)
    assert created.status_code == 200, created.text
    sid = created.json()["id"]
    try:
        before = requests.get(f"{API}/staff", headers=sh, timeout=15)
        assert before.status_code == 200, before.text
        assert sid in _ids(before.json())

        deleted = requests.delete(f"{API}/staff/{sid}", headers=sh, timeout=15)
        assert deleted.status_code == 200, deleted.text
        assert deleted.json().get("soft_deleted") is True

        default_rows = requests.get(f"{API}/staff", headers=sh, timeout=15).json()
        assert sid not in _ids(default_rows), "soft-deleted field staff still appears in default /staff list"

        deleted_rows = requests.get(f"{API}/staff?include_deleted=true", headers=sh, timeout=15).json()
        restored_row = next((r for r in deleted_rows if r.get("id") == sid), None)
        assert restored_row is not None, "soft-deleted field staff missing from include_deleted=true list"
        assert restored_row.get("deleted_at"), "include_deleted row should carry deleted_at proof"
    finally:
        requests.delete(f"{API}/staff/{sid}?hard=true", headers=sh, timeout=15)


def test_office_staff_individual_delete_hidden_by_default_and_visible_when_included(sh):
    stamp = int(time.time() * 1000)
    payload = {
        "name": f"TEST SoftDelete Office {stamp}",
        "email": f"test-office-delete-{stamp}@rescigo-test.example.com",
        "phone": f"7799{stamp % 10000000:07d}",
        "role": "office",
        "password": "Pass@1234",
        "hourly_rate": 100,
    }
    created = requests.post(f"{API}/office-staff", headers=sh, json=payload, timeout=15)
    assert created.status_code == 200, created.text
    sid = created.json()["id"]
    try:
        before = requests.get(f"{API}/office-staff", headers=sh, timeout=15)
        assert before.status_code == 200, before.text
        assert sid in _ids(before.json())

        deleted = requests.delete(f"{API}/office-staff/{sid}", headers=sh, timeout=15)
        assert deleted.status_code == 200, deleted.text
        body = deleted.json()
        assert body.get("success") is True and body.get("soft_deleted") is True

        default_rows = requests.get(f"{API}/office-staff", headers=sh, timeout=15).json()
        assert sid not in _ids(default_rows), "soft-deleted office staff still appears in default /office-staff list"

        deleted_rows = requests.get(f"{API}/office-staff?include_deleted=true", headers=sh, timeout=15).json()
        restored_row = next((r for r in deleted_rows if r.get("id") == sid), None)
        assert restored_row is not None, "soft-deleted office staff missing from include_deleted=true list"
        assert restored_row.get("deleted_at") and restored_row.get("status") == "inactive"
    finally:
        requests.delete(f"{API}/office-staff/{sid}?hard=true", headers=sh, timeout=15)


def test_office_staff_bulk_delete_hidden_by_default_and_visible_when_included(sh):
    stamp = int(time.time() * 1000)
    payload = {
        "name": f"TEST BulkDelete Office {stamp}",
        "email": f"test-office-bulk-delete-{stamp}@rescigo-test.example.com",
        "phone": f"6699{stamp % 10000000:07d}",
        "role": "office",
        "password": "Pass@1234",
    }
    created = requests.post(f"{API}/office-staff", headers=sh, json=payload, timeout=15)
    assert created.status_code == 200, created.text
    sid = created.json()["id"]
    try:
        bulk = requests.post(
            f"{API}/office-staff/bulk-delete",
            headers=sh,
            json={"ids": [sid], "password": SUPER_PASS},
            timeout=15,
        )
        assert bulk.status_code == 200, bulk.text
        assert bulk.json().get("success") is True
        assert bulk.json().get("soft_deleted", 0) >= 1

        default_rows = requests.get(f"{API}/office-staff", headers=sh, timeout=15).json()
        assert sid not in _ids(default_rows), "bulk-soft-deleted office staff still appears in default list"

        deleted_rows = requests.get(f"{API}/office-staff?include_deleted=true", headers=sh, timeout=15).json()
        assert sid in _ids(deleted_rows), "bulk-soft-deleted office staff not visible with include_deleted=true"
    finally:
        requests.delete(f"{API}/office-staff/{sid}?hard=true", headers=sh, timeout=15)