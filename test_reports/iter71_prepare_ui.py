"""Prepare an authenticated admin browser state for iter 71 holiday UI testing."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from pymongo import MongoClient

for env_path in ("/app/backend/.env", "/app/frontend/.env"):
    path = Path(env_path)
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
user = db.users.find_one(
    {"tenant_id": os.environ["DEFAULT_TENANT_ID"], "role": "admin"},
    {"_id": 0, "password_hash": 0},
)
if not user:
    user = db.users.find_one(
        {"tenant_id": os.environ["DEFAULT_TENANT_ID"], "role": "superadmin"},
        {"_id": 0, "password_hash": 0},
    )
if not user:
    raise RuntimeError("No admin fixture available")

token = jwt.encode(
    {
        "sub": user["id"],
        "email": user.get("email") or "",
        "role": user["role"],
        "tenant_id": user["tenant_id"],
        "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(hours=2),
    },
    os.environ["JWT_SECRET"],
    algorithm="HS256",
)
Path("/app/test_reports/iter71_ui_state.json").write_text(
    json.dumps({"token": token, "user": user}, default=str), encoding="utf-8"
)
