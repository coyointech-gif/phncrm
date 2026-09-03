"""Iter 208 — Magic Rewrite endpoint smoke test."""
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
def staff_headers(mongo_db):
    run = uuid.uuid4().hex[:8]
    user = {
        "id": f"TEST_iter208_{run}_office",
        "tenant_id": f"TEST_iter208_tenant_{run}",
        "email": f"iter208_{run}@example.test",
        "name": "TEST Iter208 Office",
        "role": "office",
        "status": "active", "active": True,
    }
    mongo_db.users.insert_one(user)
    yield {
        "Authorization": f"Bearer {_token(user)}",
        "Content-Type": "application/json",
    }
    mongo_db.users.delete_one({"id": user["id"]})
    mongo_db.audit_logs.delete_many({"tenant_id": user["tenant_id"]})


def test_rewrite_reply_requires_auth():
    r = requests.post(f"{API}/ai/rewrite-reply",
                      json={"text": "hi"}, timeout=10)
    assert r.status_code in (401, 403)


def test_rewrite_reply_rejects_empty_text(staff_headers):
    r = requests.post(f"{API}/ai/rewrite-reply",
                      headers=staff_headers,
                      json={"text": "", "tone": "professional"},
                      timeout=10)
    # Pydantic 422 for min_length=1
    assert r.status_code in (400, 422)


@pytest.mark.parametrize("tone", ["professional", "empathetic",
                                    "formal_apologetic", "concise", "friendly"])
def test_rewrite_reply_happy_path(staff_headers, tone):
    """Live LLM call — validates the endpoint wires up and returns a
    non-empty rewritten string for each supported tone. Skips if the
    Emergent LLM key isn't configured on this pod."""
    if not os.environ.get("EMERGENT_LLM_KEY"):
        pytest.skip("EMERGENT_LLM_KEY not set")
    r = requests.post(
        f"{API}/ai/rewrite-reply",
        headers=staff_headers,
        json={"text": "we ll come tomorow morning at 10 for pick up sorry for delay",
              "tone": tone},
        timeout=60,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["tone"] == tone
    assert isinstance(body["rewritten"], str)
    assert len(body["rewritten"].strip()) > 10
