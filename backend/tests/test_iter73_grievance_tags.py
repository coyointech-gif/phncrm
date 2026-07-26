"""Iteration 73 — customer-care grievance tags/list/detail and CRM visibility."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
import requests
from pymongo import MongoClient

# Load protected public URL and backend test configuration.
for env_path in ("/app/backend/.env", "/app/frontend/.env"):
    for line in Path(env_path).read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
TENANT_ID = os.environ["DEFAULT_TENANT_ID"]
TEST_PHONE = "9019069059"
DB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
CREATED_TICKET_IDS: set[str] = set()
CANONICAL_TAGS = [
    "Need collection",
    "Need bill",
    "No pickup until further notice",
    "Emergency collection required",
    "Collection scheduled next week",
    "Bag delivery pending",
    "Complaint about staff",
]


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def customer_auth() -> dict:
    """Authenticate through the real customer phone-OTP public flow."""
    otp_response = requests.post(
        f"{API}/public/customer/login/otp",
        json={"phone": TEST_PHONE},
        timeout=20,
    )
    assert otp_response.status_code == 200, otp_response.text
    otp_payload = otp_response.json()
    assert isinstance(otp_payload.get("dev_otp"), str) and len(otp_payload["dev_otp"]) == 6

    verify_response = requests.post(
        f"{API}/public/customer/login/verify",
        json={"phone": TEST_PHONE, "otp": otp_payload["dev_otp"]},
        timeout=20,
    )
    assert verify_response.status_code == 200, verify_response.text
    payload = verify_response.json()
    assert isinstance(payload.get("token"), str) and payload["token"]
    assert payload["customer"]["phone"] == TEST_PHONE
    return payload


@pytest.fixture(scope="module")
def admin_headers() -> dict[str, str]:
    """Mint a short-lived staff token for API visibility verification."""
    user = DB.users.find_one(
        {
            "tenant_id": TENANT_ID,
            "email": "reactdms@gmail.com",
            "role": "admin",
            "active": {"$ne": False},
        },
        {"_id": 0, "id": 1, "tenant_id": 1, "email": 1, "role": 1},
    )
    assert user is not None, "Required admin fixture is missing"
    token = jwt.encode(
        {
            "sub": user["id"],
            "tenant_id": user["tenant_id"],
            "email": user["email"],
            "role": user["role"],
            "type": "access",
            "exp": datetime.now(timezone.utc) + timedelta(hours=1),
        },
        os.environ["JWT_SECRET"],
        algorithm="HS256",
    )
    return auth_headers(token)


@pytest.fixture(scope="module", autouse=True)
def cleanup_created_tickets():
    yield
    if CREATED_TICKET_IDS:
        ids = list(CREATED_TICKET_IDS)
        DB.ticket_replies.delete_many({"ticket_id": {"$in": ids}})
        DB.tickets.delete_many({"id": {"$in": ids}})
        DB.audit_logs.delete_many({"target": {"$in": ids}})


@pytest.fixture(scope="module")
def created_grievance(customer_auth: dict) -> dict:
    """Create a tagged grievance with a second canonical tag in issue text."""
    issue = "QA_ITER73 Complaint about staff fallback marker"
    response = requests.post(
        f"{API}/me/grievance",
        headers=auth_headers(customer_auth["token"]),
        json={
            "issue": issue,
            "mood": "angry",
            "tags": ["Need collection", "Need bill"],
        },
        timeout=20,
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["success"] is True
    assert isinstance(payload["id"], str) and payload["id"]
    assert payload["ticket_no"].startswith("TKT-")
    CREATED_TICKET_IDS.add(payload["id"])
    return {**payload, "raw_issue": issue}


# Customer API authorization and canonical tag persistence.
def test_grievance_rejects_missing_customer_auth():
    response = requests.post(
        f"{API}/me/grievance",
        json={"issue": "QA_ITER73 unauthenticated", "tags": [CANONICAL_TAGS[0]]},
        timeout=20,
    )
    assert response.status_code == 401, response.text
    assert isinstance(response.json().get("detail"), str)


def test_grievance_persists_tags_and_forced_ticket_fields(created_grievance: dict):
    saved = DB.tickets.find_one({"id": created_grievance["id"]}, {"_id": 0})
    assert saved is not None
    assert saved["tags"] == ["Need collection", "Need bill"]
    assert saved["issue"] == f"[Need collection, Need bill] {created_grievance['raw_issue']}"
    assert saved["status"] == "open"
    assert saved["source"] == "other"
    assert saved["channel"] == "customer_app_grievance"
    assert saved["customer_id"]


# Customer Care list/detail must expose the newly submitted active grievance.
def test_customer_ticket_list_immediately_contains_created_grievance(
    customer_auth: dict, created_grievance: dict
):
    response = requests.get(
        f"{API}/me/tickets",
        headers=auth_headers(customer_auth["token"]),
        timeout=20,
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["hide_after_days"] == 10
    row = next(t for t in payload["tickets"] if t["id"] == created_grievance["id"])
    assert row["ticket_no"] == created_grievance["ticket_no"]
    assert row["status"] == "open"
    assert row["tags"] == ["Need collection", "Need bill"]
    assert row["replies_count"] == 0


def test_customer_ticket_detail_returns_own_created_grievance(
    customer_auth: dict, created_grievance: dict
):
    response = requests.get(
        f"{API}/me/tickets/{created_grievance['id']}",
        headers=auth_headers(customer_auth["token"]),
        timeout=20,
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["ticket"]["id"] == created_grievance["id"]
    assert payload["ticket"]["tags"] == ["Need collection", "Need bill"]
    assert payload["replies"] == []


# CRM API must expose tags and issue text used by the staff-side client filter.
def test_staff_ticket_list_exposes_tags_and_fallback_issue_text(
    admin_headers: dict, created_grievance: dict
):
    response = requests.get(f"{API}/tickets", headers=admin_headers, timeout=20)
    assert response.status_code == 200, response.text
    rows = response.json()
    row = next(t for t in rows if t["id"] == created_grievance["id"])
    assert row["tags"] == ["Need collection", "Need bill"]
    assert "Complaint about staff" in row["issue"]
    assert isinstance(row["hours_since_activity"], (int, float))
