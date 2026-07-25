"""Iter 72 — customer grievance creation and CRM pending-activity coverage."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
import requests
from pymongo import MongoClient

# Load protected service configuration for public-endpoint integration tests.
for env_path in ("/app/backend/.env", "/app/frontend/.env"):
    for line in Path(env_path).read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
TENANT_ID = os.environ["DEFAULT_TENANT_ID"]
DB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
CREATED_TICKET_IDS: set[str] = set()


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def mint_token(subject: dict, token_type: str) -> str:
    payload = {
        "sub": subject["id"],
        "tenant_id": subject["tenant_id"],
        "type": token_type,
        "exp": datetime.now(timezone.utc) + timedelta(hours=2),
    }
    if token_type == "customer":
        payload["phone"] = subject.get("phone", "")
    else:
        payload.update({"email": subject.get("email", ""), "role": subject["role"]})
    return jwt.encode(payload, os.environ["JWT_SECRET"], algorithm="HS256")


@pytest.fixture(scope="module")
def customer() -> dict:
    row = DB.customers.find_one(
        {"tenant_id": TENANT_ID, "status": {"$in": ["active", "approved"]}},
        {"_id": 0, "id": 1, "tenant_id": 1, "name": 1, "phone": 1, "email": 1},
    )
    if not row:
        pytest.skip("No active customer fixture is available")
    return row


@pytest.fixture(scope="module")
def customer_headers(customer: dict) -> dict[str, str]:
    return auth_headers(mint_token(customer, "customer"))


@pytest.fixture(scope="module")
def admin_headers() -> dict[str, str]:
    user = DB.users.find_one(
        {"tenant_id": TENANT_ID, "role": {"$in": ["admin", "superadmin"]}, "active": {"$ne": False}},
        {"_id": 0, "id": 1, "tenant_id": 1, "email": 1, "role": 1},
    )
    if not user:
        pytest.skip("No active admin fixture is available")
    return auth_headers(mint_token(user, "access"))


@pytest.fixture(scope="module", autouse=True)
def cleanup_created_tickets():
    yield
    if CREATED_TICKET_IDS:
        DB.tickets.delete_many({"id": {"$in": list(CREATED_TICKET_IDS)}})
        DB.audit_logs.delete_many({"target": {"$in": list(CREATED_TICKET_IDS)}})


@pytest.fixture
def grievance(customer_headers: dict) -> dict:
    response = requests.post(
        f"{API}/me/grievance",
        headers=customer_headers,
        json={
            "issue": "Bag missed yesterday",
            "mood": "angry",
            "tags": [" Missed pickup ", "Route problem"],
        },
        timeout=20,
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    CREATED_TICKET_IDS.add(payload["id"])
    return payload


# Customer grievance creation, forced fields, identity hydration, and persistence.
def test_submit_grievance_persists_forced_fields_and_sanitized_tags(
    grievance: dict, customer: dict
):
    assert grievance["success"] is True
    assert grievance["ticket_no"].startswith("TKT-")
    assert isinstance(grievance["id"], str) and grievance["id"]

    saved = DB.tickets.find_one({"id": grievance["id"]}, {"_id": 0})
    assert saved is not None
    assert saved["ticket_no"] == grievance["ticket_no"]
    assert saved["customer_id"] == customer["id"]
    assert saved["customer_name"] == customer["name"]
    assert saved["phone"] == customer["phone"]
    assert saved["source"] == "other"
    assert saved["priority"] == "medium"
    assert saved["status"] == "open"
    assert saved["channel"] == "customer_app_grievance"
    assert saved["mood"] == "angry"
    assert saved["tags"] == ["Missed pickup", "Route problem"]
    assert saved["assigned_to"] == []
    assert saved["assigned_to_names"] == []


# Customer grievance input validation.
@pytest.mark.parametrize(
    ("payload", "expected_detail"),
    [
        ({"issue": "x", "mood": "normal", "tags": []}, "at least 3"),
        ({"issue": "Valid grievance", "mood": "sad", "tags": []}, "Invalid mood"),
    ],
)
def test_submit_grievance_rejects_invalid_input(
    customer_headers: dict, payload: dict, expected_detail: str
):
    response = requests.post(
        f"{API}/me/grievance", headers=customer_headers, json=payload, timeout=20
    )
    assert response.status_code == 400, response.text
    detail = response.json().get("detail")
    assert expected_detail.lower() in str(detail).lower()


# CRM list enrichment and source filter behavior.
def test_ticket_list_has_fresh_activity_hours_and_source_filter(
    grievance: dict, admin_headers: dict
):
    response = requests.get(f"{API}/tickets", headers=admin_headers, timeout=20)
    assert response.status_code == 200, response.text
    row = next(item for item in response.json() if item["id"] == grievance["id"])
    assert isinstance(row["hours_since_activity"], (int, float))
    assert 0 <= row["hours_since_activity"] <= 0.2

    filtered = requests.get(
        f"{API}/tickets", headers=admin_headers, params={"source": "other"}, timeout=20
    )
    assert filtered.status_code == 200, filtered.text
    rows = filtered.json()
    assert any(item["id"] == grievance["id"] for item in rows)
    assert all(item.get("source") == "other" for item in rows)


# CRM update refreshes pending-activity age through updated_at.
def test_ticket_status_update_resets_activity_hours(grievance: dict, admin_headers: dict):
    stale_at = (datetime.now(timezone.utc) - timedelta(hours=30)).isoformat()
    DB.tickets.update_one(
        {"id": grievance["id"]},
        {"$set": {"created_at": stale_at}, "$unset": {"updated_at": ""}},
    )
    before = requests.get(f"{API}/tickets", headers=admin_headers, timeout=20).json()
    old_row = next(item for item in before if item["id"] == grievance["id"])
    assert 29.8 <= old_row["hours_since_activity"] <= 30.2

    update = requests.put(
        f"{API}/tickets/{grievance['id']}",
        headers=admin_headers,
        json={"status": "in_progress"},
        timeout=20,
    )
    assert update.status_code == 200, update.text
    assert update.json() == {"success": True}

    after = requests.get(f"{API}/tickets", headers=admin_headers, timeout=20).json()
    new_row = next(item for item in after if item["id"] == grievance["id"])
    assert new_row["status"] == "in_progress"
    assert 0 <= new_row["hours_since_activity"] <= 0.2
    persisted = DB.tickets.find_one({"id": grievance["id"]}, {"_id": 0, "status": 1, "updated_at": 1})
    assert persisted["status"] == "in_progress"
    assert isinstance(persisted["updated_at"], str) and persisted["updated_at"]


# Derived activity uses the later of updated_at and created_at, not field precedence.
def test_ticket_activity_uses_max_of_created_and_updated(grievance: dict, admin_headers: dict):
    now = datetime.now(timezone.utc)
    DB.tickets.update_one(
        {"id": grievance["id"]},
        {"$set": {
            "created_at": (now - timedelta(hours=2)).isoformat(),
            "updated_at": (now - timedelta(hours=40)).isoformat(),
        }},
    )
    response = requests.get(f"{API}/tickets", headers=admin_headers, timeout=20)
    assert response.status_code == 200, response.text
    row = next(item for item in response.json() if item["id"] == grievance["id"])
    assert 1.8 <= row["hours_since_activity"] <= 2.2
