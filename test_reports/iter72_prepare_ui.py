"""Prepare/cleanup isolated Iter 72 browser fixtures."""
from __future__ import annotations

import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from pymongo import MongoClient

for env_path in ("/app/backend/.env", "/app/frontend/.env"):
    for line in Path(env_path).read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

OUT = Path("/app/test_reports/iter72_ui_state.json")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
tenant_id = os.environ["DEFAULT_TENANT_ID"]


def token_for(subject: dict, token_type: str) -> str:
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


def cleanup() -> None:
    ids = []
    if OUT.exists():
        ids = list(json.loads(OUT.read_text(encoding="utf-8")).get("ticket_ids", []))
    query = {"$or": [{"id": {"$in": ids}}, {"issue": {"$regex": "TEST_UI_ITER72"}}]}
    db.tickets.delete_many(query)
    if ids:
        db.audit_logs.delete_many({"target": {"$in": ids}})
    print("Iter72 browser fixtures cleaned")


def prepare() -> None:
    cleanup()
    customer = db.customers.find_one(
        {"tenant_id": tenant_id, "status": {"$in": ["active", "approved"]}},
        {"_id": 0, "password_hash": 0},
    )
    admin = db.users.find_one(
        {"tenant_id": tenant_id, "role": {"$in": ["admin", "superadmin"]}, "active": {"$ne": False}},
        {"_id": 0, "password_hash": 0},
    )
    if not customer or not admin:
        raise RuntimeError("Customer/admin browser fixtures unavailable")

    now = datetime.now(timezone.utc)
    fixtures = [
        ("open", 25.0, "stale-open"),
        ("resolved", 49.0, "stale-resolved"),
        ("open", 0.5, "fresh-open"),
    ]
    ticket_ids = []
    for status, age, suffix in fixtures:
        ticket_id = f"test-iter72-{suffix}-{uuid.uuid4()}"
        ticket_ids.append(ticket_id)
        created = (now - timedelta(hours=age)).isoformat()
        db.tickets.insert_one({
            "id": ticket_id,
            "tenant_id": tenant_id,
            "ticket_no": f"TEST72-{suffix}",
            "customer_id": customer["id"],
            "customer_name": customer.get("name"),
            "phone": customer.get("phone"),
            "email": customer.get("email"),
            "issue": f"TEST_UI_ITER72 {suffix}",
            "priority": "medium",
            "status": status,
            "source": "other",
            "mood": "angry",
            "tags": ["Route problem"],
            "assigned_to": [],
            "assigned_to_names": [],
            "created_at": created,
        })

    OUT.write_text(json.dumps({
        "customer_token": token_for(customer, "customer"),
        "customer": customer,
        "admin_token": token_for(admin, "access"),
        "admin": admin,
        "ticket_ids": ticket_ids,
        "stale_open_id": ticket_ids[0],
        "stale_resolved_id": ticket_ids[1],
        "fresh_open_id": ticket_ids[2],
    }, default=str), encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "cleanup":
        cleanup()
    else:
        prepare()
