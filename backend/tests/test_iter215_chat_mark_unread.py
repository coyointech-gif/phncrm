"""Iter 215 — Chat "Mark as unread" endpoint.

The CRM operator sometimes opens a conversation by mistake, or wants
to snooze it back into the Unread filter to come back to it later. We
expose `POST /api/chat/conversations/{cid}/mark-unread` which sets
`unread_count_staff = max(1, prev+1)`.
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


def _token(user: dict) -> str:
    payload = {
        "sub": user["id"],
        "email": user.get("email", ""),
        "role": user["role"],
        "tenant_id": user["tenant_id"],
        "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(hours=2),
    }
    return jwt.encode(payload, os.environ["JWT_SECRET"], algorithm="HS256")


@pytest.fixture(scope="module")
def mongo_db():
    client = MongoClient(os.environ["MONGO_URL"])
    yield client[os.environ["DB_NAME"]]
    client.close()


@pytest.fixture(scope="module")
def iter215(mongo_db):
    run = uuid.uuid4().hex[:8]
    tid = f"TEST_iter215_tenant_{run}"
    now = datetime.now(timezone.utc).isoformat()

    operator = {
        "id": f"TEST_iter215_{run}_op", "tenant_id": tid,
        "email": f"iter215_{run}@example.test",
        "name": "TEST Iter215 Operator",
        "role": "office", "status": "active", "active": True,
    }
    mongo_db.users.insert_one(operator)

    conv = {
        "id": f"conv_{run}", "tenant_id": tid,
        "customer_phone": f"9{run[:4].ljust(4,'0')[:4]}00000",
        "customer_name":  "Iter215 Customer",
        "status": "open",
        "unread_count_customer": 0,
        "unread_count_staff":    0,   # operator has read everything
        "created_at": now, "updated_at": now,
    }
    mongo_db.chat_conversations.insert_one(conv)

    state = {
        "run": run, "tid": tid, "conv_id": conv["id"],
        "headers": {"Authorization": f"Bearer {_token(operator)}",
                    "Content-Type": "application/json"},
    }
    yield state
    mongo_db.chat_conversations.delete_many({"tenant_id": tid})
    mongo_db.users.delete_many({"tenant_id": tid})
    mongo_db.audit_logs.delete_many({"tenant_id": tid})


def test_mark_unread_requires_auth(iter215):
    r = requests.post(f"{API}/chat/conversations/{iter215['conv_id']}/mark-unread",
                       timeout=10)
    assert r.status_code in (401, 403)


def test_mark_unread_404_unknown(iter215):
    r = requests.post(f"{API}/chat/conversations/does-not-exist/mark-unread",
                       headers=iter215["headers"], timeout=10)
    assert r.status_code == 404


def test_mark_unread_flips_counter_from_zero(iter215, mongo_db):
    """Zero → 1: the "recently read" case the feature was built for."""
    r = requests.post(
        f"{API}/chat/conversations/{iter215['conv_id']}/mark-unread",
        headers=iter215["headers"], timeout=10,
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["success"] is True
    assert d["unread_count_staff"] == 1
    conv = mongo_db.chat_conversations.find_one({"id": iter215["conv_id"]})
    assert conv["unread_count_staff"] == 1
    assert conv.get("staff_marked_unread_at")
    assert conv.get("staff_marked_unread_by")


def test_mark_unread_bumps_existing_counter(iter215, mongo_db):
    """Called twice → counter increments (2 → 3) so re-nagging works
    while an inbound counter is already positive."""
    # Seed to 2
    mongo_db.chat_conversations.update_one(
        {"id": iter215["conv_id"]},
        {"$set": {"unread_count_staff": 2}},
    )
    r = requests.post(
        f"{API}/chat/conversations/{iter215['conv_id']}/mark-unread",
        headers=iter215["headers"], timeout=10,
    )
    assert r.status_code == 200, r.text
    assert r.json()["unread_count_staff"] == 3
    conv = mongo_db.chat_conversations.find_one({"id": iter215["conv_id"]})
    assert conv["unread_count_staff"] == 3
