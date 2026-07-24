"""Set manager permission state and mint JWTs for iter67 browser checks."""
from __future__ import annotations

import asyncio
import json
import os
import sys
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

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
OTP = "12345678"
OUT = Path("/app/test_reports/iter67_manager_ui_state.json")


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


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "reset"
    admin_token, _ = login("reactdms@gmail.com", "Kingsman@1")
    if mode == "reduced":
        perms = ["operations.*", "customers.*", "crm.*", "finance.invoices.*"]
        r = requests.put(f"{API}/roles/matrix/manager", headers=h(admin_token), json={"permissions": perms}, timeout=20)
        r.raise_for_status()
    elif mode == "wildcard":
        perms = ["finance.*"]
        r = requests.put(f"{API}/roles/matrix/manager", headers=h(admin_token), json={"permissions": perms}, timeout=20)
        r.raise_for_status()
    elif mode == "reset":
        r = requests.delete(f"{API}/roles/matrix/manager", headers=h(admin_token), timeout=20)
        r.raise_for_status()
        perms = r.json().get("reverted_to")
    else:
        raise SystemExit(f"unknown mode {mode}")
    manager_token, manager_user = login("manager@rescigo.health", "Manager@123")
    OUT.write_text(json.dumps({
        "base_url": BASE_URL,
        "mode": mode,
        "expected_permissions": perms,
        "manager_token": manager_token,
        "manager_user": manager_user,
    }, indent=2))
    print(OUT.read_text())


if __name__ == "__main__":
    main()