"""Prepare deterministic browser state for focused role-permission UI verification.

Creates short-lived JWTs for the existing superadmin and manager fixtures and
applies the reduced manager permissions through the real PUT /roles/matrix API.
This is test scaffolding only; product code is not modified.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import time
from pathlib import Path

import requests
from motor.motor_asyncio import AsyncIOMotorClient


for env_path in ("/app/backend/.env", "/app/frontend/.env"):
    p = Path(env_path)
    if p.exists():
        for line in p.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
REDUCED = ["operations.*", "customers.*", "crm.*"]
OUT = Path("/app/test_reports/iter64_ui_tokens.json")


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _make_token(user: dict) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": user["id"],
        "email": user["email"],
        "role": user["role"],
        "tenant_id": user["tenant_id"],
        "type": "access",
        "exp": int(time.time()) + 12 * 3600,
    }
    signing_input = ".".join([
        _b64url(json.dumps(header, separators=(",", ":")).encode()),
        _b64url(json.dumps(payload, separators=(",", ":")).encode()),
    ])
    sig = hmac.new(os.environ["JWT_SECRET"].encode(), signing_input.encode(), hashlib.sha256).digest()
    return f"{signing_input}.{_b64url(sig)}"


async def main() -> None:
    mongo = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = mongo[os.environ["DB_NAME"]]
    super_user = await db.users.find_one({"email": "hello.reactdm@gmail.com"}, {"_id": 0, "password_hash": 0})
    manager_user = await db.users.find_one({"email": "manager@rescigo.health"}, {"_id": 0, "password_hash": 0})
    mongo.close()
    if not super_user or not manager_user:
        raise RuntimeError("Required superadmin/manager fixtures not found")
    super_token = _make_token(super_user)
    manager_token = _make_token(manager_user)
    r = requests.put(
        f"{API}/roles/matrix/manager",
        headers={"Authorization": f"Bearer {super_token}"},
        json={"permissions": REDUCED},
        timeout=15,
    )
    if r.status_code != 200:
        raise RuntimeError(f"PUT override failed: {r.status_code} {r.text}")
    OUT.write_text(json.dumps({
        "super_token": super_token,
        "manager_token": manager_token,
        "reduced": REDUCED,
        "api": API,
    }, indent=2))
    print(str(OUT))


if __name__ == "__main__":
    asyncio.run(main())