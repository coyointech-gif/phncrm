"""Seed/cleanup helpers for iter67 browser verification."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import bcrypt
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
TENANT_ID = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
OTP = "12345678"
OUT = Path("/app/test_reports/iter67_ui_seed.json")


async def patch_otp(challenge_id: str) -> None:
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = client[os.environ["DB_NAME"]]
    await db.login_otps.update_one(
        {"id": challenge_id},
        {"$set": {"otp_hash": bcrypt.hashpw(OTP.encode(), bcrypt.gensalt()).decode(), "attempts": 0, "consumed": False}},
    )
    client.close()


def login(email: str, password: str) -> tuple[str, dict]:
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=25)
    r.raise_for_status()
    data = r.json()
    if data.get("requires_otp"):
        asyncio.run(patch_otp(data["challenge_id"]))
        r = requests.post(f"{API}/auth/login/verify-otp", json={"challenge_id": data["challenge_id"], "otp": OTP}, timeout=25)
        r.raise_for_status()
        data = r.json()
    return data["access_token"], data["user"]


def h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


async def cleanup_prefix(prefix: str) -> None:
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = client[os.environ["DB_NAME"]]
    await db.users.delete_many({"tenant_id": TENANT_ID, "email": {"$regex": f"^{prefix}.*@mailinator\\.com$"}})
    await db.custom_roles.delete_many({"tenant_id": TENANT_ID, "key": {"$regex": f"^{prefix}"}})
    client.close()


def seed() -> None:
    ts = int(time.time())
    prefix = f"qa67ui_{ts}"
    asyncio.run(cleanup_prefix("qa67ui_"))
    admin_token, admin_user = login("reactdms@gmail.com", "Kingsman@1")
    custom_key = f"{prefix}_custom"
    role = requests.post(
        f"{API}/custom-roles",
        headers=h(admin_token),
        json={"key": custom_key, "label": "QA67 UI Custom", "permissions": ["workforce.staff_list.view", "operations.service_requests.view"]},
        timeout=20,
    )
    role.raise_for_status()
    role_doc = role.json()
    staff_ids = []
    for role_key in ("admin", "service_coordinator", custom_key):
        email_role = role_key.replace("_", "-")
        r = requests.post(
            f"{API}/office-staff",
            headers=h(admin_token),
            json={"name": f"QA67 UI {role_key}", "email": f"{prefix}-{email_role}@mailinator.com", "role": role_key, "password": "Qa67UI@123"},
            timeout=25,
        )
        r.raise_for_status()
        staff_ids.append(r.json()["id"])
    OUT.write_text(json.dumps({
        "base_url": BASE_URL,
        "prefix": prefix,
        "custom_key": custom_key,
        "custom_role_id": role_doc["id"],
        "staff_ids": staff_ids,
        "admin_token": admin_token,
        "admin_user": admin_user,
    }, indent=2))
    print(OUT.read_text())


def cleanup() -> None:
    data = json.loads(OUT.read_text()) if OUT.exists() else {"prefix": "qa67ui_"}
    admin_token, _ = login("reactdms@gmail.com", "Kingsman@1")
    try:
        requests.delete(f"{API}/roles/matrix/manager", headers=h(admin_token), timeout=20)
    except Exception:
        pass
    asyncio.run(cleanup_prefix(data.get("prefix", "qa67ui_")))
    print(json.dumps({"cleaned_prefix": data.get("prefix")}, indent=2))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "cleanup":
        cleanup()
    else:
        seed()