"""Focused Iter 72 backend contract verification.

Checks the two reported follow-up bugs only, plus the requested grievance
happy-path/source-filter regression. Creates transient Mongo ticket fixtures
and removes them at the end.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import jwt
import requests
from pymongo import MongoClient


for env_path in ("/app/backend/.env", "/app/frontend/.env"):
    for line in Path(env_path).read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
TENANT_ID = os.environ["DEFAULT_TENANT_ID"]
DB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]

created_ids: set[str] = set()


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


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)
    print(f"PASS: {message}")


def main() -> int:
    customer = DB.customers.find_one(
        {"tenant_id": TENANT_ID, "status": {"$in": ["active", "approved"]}},
        {"_id": 0, "id": 1, "tenant_id": 1, "name": 1, "phone": 1, "email": 1},
    )
    admin = DB.users.find_one(
        {"tenant_id": TENANT_ID, "role": {"$in": ["admin", "superadmin"]}, "active": {"$ne": False}},
        {"_id": 0, "id": 1, "tenant_id": 1, "email": 1, "role": 1},
    )
    assert_true(customer is not None, "active/approved customer fixture exists")
    assert_true(admin is not None, "active admin/superadmin fixture exists")

    customer_headers = auth_headers(mint_token(customer, "customer"))
    admin_headers = auth_headers(mint_token(admin, "access"))

    try:
        short = requests.post(
            f"{API}/me/grievance",
            headers=customer_headers,
            json={"issue": "ab", "mood": "normal"},
            timeout=20,
        )
        assert_true(short.status_code == 400, f"short issue returns HTTP 400, got {short.status_code}: {short.text}")
        assert_true(
            short.json().get("detail") == "Issue must be at least 3 characters",
            f"short issue detail is user-friendly: {short.text}",
        )

        bad_mood = requests.post(
            f"{API}/me/grievance",
            headers=customer_headers,
            json={"issue": "valid text", "mood": "sad"},
            timeout=20,
        )
        assert_true(bad_mood.status_code == 400, f"invalid mood returns HTTP 400, got {bad_mood.status_code}: {bad_mood.text}")
        assert_true("Invalid mood" in str(bad_mood.json().get("detail")), f"invalid mood detail is explicit: {bad_mood.text}")

        happy = requests.post(
            f"{API}/me/grievance",
            headers=customer_headers,
            json={"issue": "valid grievance", "mood": "angry", "tags": ["Missed pickup"]},
            timeout=20,
        )
        assert_true(happy.status_code == 200, f"valid grievance returns HTTP 200, got {happy.status_code}: {happy.text}")
        happy_json = happy.json()
        created_ids.add(happy_json["id"])
        assert_true(bool(happy_json.get("ticket_no")), f"valid grievance returns ticket_no: {happy_json}")
        saved = DB.tickets.find_one({"id": happy_json["id"]}, {"_id": 0})
        assert_true(saved is not None and saved.get("source") == "other", "valid grievance persists as source=other ticket")

        filtered = requests.get(f"{API}/tickets", headers=admin_headers, params={"source": "other"}, timeout=20)
        assert_true(filtered.status_code == 200, f"source=other ticket filter returns HTTP 200: {filtered.text}")
        assert_true(any(row.get("id") == happy_json["id"] for row in filtered.json()), "source=other filter includes grievance ticket")

        now = datetime.now(timezone.utc)
        fixture_id = f"bugv72-{uuid4().hex}"
        created_ids.add(fixture_id)
        DB.tickets.insert_one(
            {
                "id": fixture_id,
                "tenant_id": TENANT_ID,
                "ticket_no": f"TEST-{fixture_id[:12]}",
                "customer_id": customer["id"],
                "customer_name": customer.get("name"),
                "phone": customer.get("phone"),
                "email": customer.get("email"),
                "issue": "Iter 72 out-of-order timestamp fixture",
                "priority": "medium",
                "status": "open",
                "source": "other",
                "mood": "normal",
                "tags": [],
                "assigned_to": [],
                "assigned_to_names": [],
                "is_walkin": False,
                "channel": "test_fixture",
                "created_by": admin["id"],
                "created_by_name": admin.get("email"),
                "created_at": (now - timedelta(minutes=6)).isoformat(),
                "updated_at": (now - timedelta(hours=30, minutes=6)).isoformat(),
                "assigned_at": None,
            }
        )
        listed = requests.get(f"{API}/tickets", headers=admin_headers, timeout=20)
        assert_true(listed.status_code == 200, f"ticket list returns HTTP 200: {listed.text}")
        row = next((item for item in listed.json() if item.get("id") == fixture_id), None)
        assert_true(row is not None, "fixture ticket appears in GET /api/tickets")
        hours = row.get("hours_since_activity")
        assert_true(isinstance(hours, (int, float)), f"hours_since_activity is numeric: {hours}")
        assert_true(0 <= hours < 1, f"hours_since_activity uses newer created_at (<1h), not older updated_at (~30h): {hours}")
        return 0
    finally:
        if created_ids:
            DB.tickets.delete_many({"id": {"$in": list(created_ids)}})
            DB.audit_logs.delete_many({"target": {"$in": list(created_ids)}})
            DB.audit_logs.delete_many({"target": {"$regex": r"^TKT-"}, "actor_id": customer["id"]})
            print(f"Cleanup removed transient tickets: {sorted(created_ids)}")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        raise