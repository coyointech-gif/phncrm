"""Prepare short-lived browser auth and disposable staff map tasks for Iteration 130 UI testing."""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import requests
from pymongo import MongoClient

for env_path in ("/app/backend/.env", "/app/frontend/.env"):
    for line in Path(env_path).read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

base = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
api = f"{base}/api"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]

admin = db.users.find_one(
    {"email": "reactdms@gmail.com", "active": {"$ne": False}},
    {"_id": 0, "password_hash": 0},
)
if not admin:
    raise RuntimeError("Admin fixture missing")
admin_token = jwt.encode(
    {
        "sub": admin["id"], "email": admin["email"], "role": admin["role"],
        "tenant_id": admin["tenant_id"], "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(minutes=45),
    },
    os.environ["JWT_SECRET"], algorithm="HS256",
)

phone = "9447739059"
otp_response = requests.post(f"{api}/public/staff/login/otp", json={"phone": phone}, timeout=20)
otp_response.raise_for_status()
otp = otp_response.json()["dev_otp"]
verify = requests.post(
    f"{api}/public/staff/login/verify", json={"phone": phone, "otp": otp}, timeout=20
)
verify.raise_for_status()
staff_data = verify.json()
staff = staff_data["staff"]
staff_token = staff_data["token"]

# Ensure at least three active GPS tasks so optimization/order controls can be exercised.
existing = requests.get(
    f"{api}/staff-app/tasks", headers={"Authorization": f"Bearer {staff_token}"}, timeout=30
)
existing.raise_for_status()
eligible = [
    t for t in existing.json()
    if t.get("status") in ("pending", "in_progress")
    and (t.get("customer") or {}).get("latitude") is not None
    and (t.get("customer") or {}).get("longitude") is not None
]
needed = max(0, 3 - len(eligible))
valid_customers = list(db.customers.find(
    {
        "tenant_id": staff.get("tenant_id", os.environ["DEFAULT_TENANT_ID"]),
        "status": {"$in": ["active", "approved"]},
        "latitude": {"$gte": -90, "$lte": 90},
        "longitude": {"$gte": -180, "$lte": 180},
    },
    {"_id": 0, "id": 1, "name": 1, "latitude": 1, "longitude": 1},
).limit(max(needed, 1)))
created_ids = []
now = datetime.now(timezone.utc)
for index, customer in enumerate(valid_customers[:needed], start=1):
    task_id = f"TEST_iter130_ui_{uuid.uuid4()}"
    db.tasks.insert_one({
        "id": task_id,
        "tenant_id": staff.get("tenant_id", os.environ["DEFAULT_TENANT_ID"]),
        "customer_id": customer["id"],
        "customer_name": customer.get("name"),
        "assigned_staff_id": staff["id"],
        "date": now.strftime("%Y-%m-%d"),
        "status": "pending",
        "sequence": 9000 + index,
        "created_at": now.isoformat(),
        "updated_at": now.isoformat(),
    })
    created_ids.append(task_id)

# Record malformed customer GPS evidence without exposing unrelated customer details.
invalid_gps = list(db.customers.find(
    {
        "tenant_id": admin["tenant_id"],
        "status": {"$in": ["active", "approved"]},
        "$or": [
            {"latitude": {"$lt": -90}}, {"latitude": {"$gt": 90}},
            {"longitude": {"$lt": -180}}, {"longitude": {"$gt": 180}},
        ],
    },
    {"_id": 0, "id": 1, "customer_code": 1, "latitude": 1, "longitude": 1},
))

out = {
    "admin_token": admin_token,
    "admin_user": {k: admin.get(k) for k in ("id", "email", "name", "role", "tenant_id")},
    "staff_token": staff_token,
    "staff_user": staff,
    "created_task_ids": created_ids,
    "eligible_tasks": [
        {
            "id": task["id"],
            "latitude": (task.get("customer") or {}).get("latitude"),
            "longitude": (task.get("customer") or {}).get("longitude"),
        }
        for task in eligible
    ],
    "invalid_gps": invalid_gps,
    "base_url": base,
}
Path("/app/test_reports/iter130_ui_state.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
print(json.dumps({"created_task_count": len(created_ids), "invalid_gps_count": len(invalid_gps)}))
