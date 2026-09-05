"""Iter 211 — Phone CRM sync smoke test.

The Android companion pushes call log batches to `/api/crm/phone/sync`
and the resulting rows should be readable via `/api/crm/phone/calls`.
This is the minimum contract the mobile app depends on; any regression
here would explain the "sync not working" ticket from prod.
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"


def _token(user: dict, extra: dict | None = None) -> str:
    payload = {
        "sub": user["id"],
        "email": user.get("email", ""),
        "role": user["role"],
        "tenant_id": user["tenant_id"],
        "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(hours=2),
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, os.environ["JWT_SECRET"], algorithm="HS256")


@pytest.fixture(scope="module")
def mongo_db():
    client = MongoClient(os.environ["MONGO_URL"])
    yield client[os.environ["DB_NAME"]]
    client.close()


@pytest.fixture(scope="module")
def iter211(mongo_db):
    run = uuid.uuid4().hex[:8]
    tenant_id = f"TEST_iter211_tenant_{run}"
    # Build a 10-digit phone number that matches _normalize_phone → the
    # sync/matcher regex expects `customers.phone` to end with the same
    # 10 digits as the normalised inbound number.
    phone_10 = "9" + str(abs(hash(run)))[:9].ljust(9, "0")[:9]
    operator = {
        "id": f"TEST_iter211_{run}_op", "tenant_id": tenant_id,
        "email": f"iter211_{run}@example.test",
        "name": "TEST Iter211 Operator",
        "role": "office", "status": "active", "active": True,
    }
    customer = {
        "id": f"TEST_iter211_{run}_cust", "tenant_id": tenant_id,
        "name": "TEST Iter211 Customer",
        "phone": phone_10,
        "phone_normalized": phone_10,
        "customer_code": f"T211{run[:4]}",
        "status": "active",
    }
    mongo_db.users.insert_one(operator)
    mongo_db.customers.insert_one(customer)
    state = {
        "run": run, "tenant_id": tenant_id,
        "op": operator, "customer": customer,
        "headers": {"Authorization": f"Bearer {_token(operator)}",
                    "Content-Type": "application/json"},
    }
    yield state
    mongo_db.phone_calls.delete_many({"tenant_id": tenant_id})
    mongo_db.customers.delete_many({"tenant_id": tenant_id})
    mongo_db.users.delete_many({"tenant_id": tenant_id})
    mongo_db.audit_logs.delete_many({"tenant_id": tenant_id})


def test_phone_sync_and_list_roundtrip(iter211, mongo_db):
    now = datetime.now(timezone.utc)
    phone = iter211["customer"]["phone"]
    calls = [
        {"external_id": f"ext_{iter211['run']}_1",
          "number": phone,
          "type": "incoming",
          "started_at": now.isoformat(),
          "duration_sec": 42,
          "display_name": "Sam"},
        {"external_id": f"ext_{iter211['run']}_2",
          "number": phone,
          "type": "3",  # missed (integer form the Android CallLog returns)
          "started_at": (now - timedelta(minutes=5)).isoformat(),
          "duration_sec": 0,
          "display_name": None},
    ]
    r = requests.post(f"{API}/crm/phone/sync",
                       headers=iter211["headers"],
                       json={"device_id": f"dev-{iter211['run']}",
                              "calls": calls},
                       timeout=20)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["inserted"] == 2, d
    assert d["matched"] == 2, d  # both should match the seeded customer

    # Idempotency — resend, expect 0 inserts.
    r2 = requests.post(f"{API}/crm/phone/sync",
                        headers=iter211["headers"],
                        json={"device_id": f"dev-{iter211['run']}",
                               "calls": calls},
                        timeout=20)
    assert r2.status_code == 200, r2.text
    assert r2.json()["inserted"] == 0

    # Read back
    r3 = requests.get(f"{API}/crm/phone/calls",
                       headers=iter211["headers"],
                       params={"number": phone, "limit": 10},
                       timeout=15)
    assert r3.status_code == 200, r3.text
    rows = r3.json()
    assert len(rows) == 2
    types = {row["type"] for row in rows}
    assert "incoming" in types
    assert "missed" in types
    for row in rows:
        assert row["customer_id"] == iter211["customer"]["id"]


def test_phone_sync_empty_payload_ok(iter211):
    r = requests.post(f"{API}/crm/phone/sync",
                       headers=iter211["headers"],
                       json={"device_id": "empty", "calls": []},
                       timeout=10)
    assert r.status_code == 200
    d = r.json()
    assert d["inserted"] == 0
    assert d["updated"] == 0
    assert d["total"] == 0
