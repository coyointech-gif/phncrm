"""Focused verification for staff-management roles/permissions bug (iter67).

Exercises the exact reported symptoms:
- Manager Email Log permission removal/restoration via built-in role override.
- Assignable built-in + custom roles in office-staff APIs.
- Admin effective permissions include '*' for Staff Management UI guard.

No product code is modified. Seed data is cleaned via DB at the end.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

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
MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ["DB_NAME"]
OTP = "12345678"

ADMIN_EMAIL = "reactdms@gmail.com"
ADMIN_PASS = "Kingsman@1"
MANAGER_EMAIL = "manager@rescigo.health"
MANAGER_PASS = "Manager@123"


def h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


async def patch_otp(challenge_id: str) -> None:
    client = AsyncIOMotorClient(MONGO_URL)
    db = client[DB_NAME]
    await db.login_otps.update_one(
        {"id": challenge_id},
        {"$set": {"otp_hash": bcrypt.hashpw(OTP.encode(), bcrypt.gensalt()).decode(), "attempts": 0, "consumed": False}},
    )
    client.close()


def login(email: str, password: str) -> tuple[str, dict[str, Any]]:
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=25)
    assert r.status_code == 200, f"login {email}: {r.status_code} {r.text}"
    data = r.json()
    if data.get("requires_otp"):
        asyncio.run(patch_otp(data["challenge_id"]))
        r = requests.post(f"{API}/auth/login/verify-otp", json={"challenge_id": data["challenge_id"], "otp": OTP}, timeout=25)
        assert r.status_code == 200, f"otp {email}: {r.status_code} {r.text}"
        data = r.json()
    return data["access_token"], data["user"]


async def db_cleanup(prefix: str) -> None:
    client = AsyncIOMotorClient(MONGO_URL)
    db = client[DB_NAME]
    await db.users.delete_many({
        "tenant_id": TENANT_ID,
        "$or": [
            {"email": {"$regex": f"^{re.escape(prefix)}.*@mailinator\\.com$"}},
            {"role": {"$regex": f"^{re.escape(prefix)}"}},
        ],
    })
    await db.custom_roles.delete_many({"tenant_id": TENANT_ID, "key": {"$regex": f"^{re.escape(prefix)}"}})
    client.close()


def assert_status(r: requests.Response, expected: int, label: str) -> dict[str, Any]:
    assert r.status_code == expected, f"{label}: expected {expected}, got {r.status_code}: {r.text[:500]}"
    if r.text:
        return r.json()
    return {}


def main() -> dict[str, Any]:
    ts = int(time.time())
    prefix = f"qa67_{ts}"
    details: dict[str, Any] = {
        "base_url": BASE_URL,
        "prefix": prefix,
        "checks": {},
        "created_staff_ids": [],
        "created_custom_role_id": None,
        "cleanup": [],
    }

    asyncio.run(db_cleanup("qa67_"))
    admin_token, admin_login_user = login(ADMIN_EMAIL, ADMIN_PASS)

    try:
        # Regression: admin must resolve to '*' so Staff Management guards pass.
        admin_me = assert_status(requests.get(f"{API}/auth/me", headers=h(admin_token), timeout=20), 200, "admin auth/me")
        details["checks"]["admin_permissions_star"] = admin_me.get("permissions")
        assert admin_me.get("role") == "admin", admin_me
        assert admin_me.get("permissions") == ["*"], admin_me.get("permissions")

        # Bug A: remove finance.emails from manager and ensure /auth/me reflects it.
        reduced = ["operations.*", "customers.*", "crm.*", "finance.invoices.*"]
        data = assert_status(requests.put(f"{API}/roles/matrix/manager", headers=h(admin_token), json={"permissions": reduced}, timeout=20), 200, "put manager reduced")
        assert data.get("permissions") == reduced
        manager_token, _ = login(MANAGER_EMAIL, MANAGER_PASS)
        manager_me = assert_status(requests.get(f"{API}/auth/me", headers=h(manager_token), timeout=20), 200, "manager auth/me reduced")
        details["checks"]["manager_reduced_permissions"] = manager_me.get("permissions")
        assert manager_me.get("permissions") == reduced, manager_me.get("permissions")
        assert "finance.emails" not in manager_me.get("permissions", []) and "finance.*" not in manager_me.get("permissions", [])

        # Bug A: parent finance.* wildcard should be effective in /auth/me for browser route guard.
        data = assert_status(requests.put(f"{API}/roles/matrix/manager", headers=h(admin_token), json={"permissions": ["finance.*"]}, timeout=20), 200, "put manager finance wildcard")
        assert data.get("permissions") == ["finance.*"]
        manager_token_wild, _ = login(MANAGER_EMAIL, MANAGER_PASS)
        manager_me_wild = assert_status(requests.get(f"{API}/auth/me", headers=h(manager_token_wild), timeout=20), 200, "manager auth/me wildcard")
        details["checks"]["manager_wildcard_permissions"] = manager_me_wild.get("permissions")
        assert manager_me_wild.get("permissions") == ["finance.*"], manager_me_wild.get("permissions")

        # Bug B: available roles include all assignable built-ins.
        available = assert_status(requests.get(f"{API}/office-staff/available-roles", headers=h(admin_token), timeout=20), 200, "available roles")
        roles = {r["key"]: r for r in available.get("roles", [])}
        details["checks"]["available_builtin_roles"] = roles
        for key in ("office", "manager", "hr", "admin", "service_coordinator"):
            assert key in roles, f"missing built-in role {key}; roles={list(roles)}"
            assert roles[key].get("builtin") is True, roles[key]

        # Create custom role and assert it appears as builtin:false.
        custom_key = f"{prefix}_custom"
        custom = assert_status(
            requests.post(
                f"{API}/custom-roles",
                headers=h(admin_token),
                json={"key": custom_key, "label": "QA67 Custom Role", "permissions": ["operations.service_requests.view", "workforce.staff_list.view"]},
                timeout=20,
            ),
            200,
            "create custom role",
        )
        details["created_custom_role_id"] = custom["id"]
        available_after_custom = assert_status(requests.get(f"{API}/office-staff/available-roles", headers=h(admin_token), timeout=20), 200, "available roles after custom")
        roles_after = {r["key"]: r for r in available_after_custom.get("roles", [])}
        details["checks"]["available_custom_role"] = roles_after.get(custom_key)
        assert custom_key in roles_after, roles_after.keys()
        assert roles_after[custom_key].get("builtin") is False, roles_after[custom_key]

        # Create admin, service_coordinator and custom-role office staff; then get/list them.
        created: dict[str, dict[str, Any]] = {}
        for role in ("admin", "service_coordinator", custom_key):
            email_role = role.replace("_", "-")
            payload = {
                "name": f"QA67 {role}",
                "email": f"{prefix}-{email_role}@mailinator.com",
                "role": role,
                "password": "Qa67Staff@123",
                "hourly_rate": 12,
                "base_salary": 100,
                "daily_hours": 8,
            }
            doc = assert_status(requests.post(f"{API}/office-staff", headers=h(admin_token), json=payload, timeout=25), 200, f"create office-staff {role}")
            details["created_staff_ids"].append(doc["id"])
            created[role] = doc
            got = assert_status(requests.get(f"{API}/office-staff/{doc['id']}", headers=h(admin_token), timeout=20), 200, f"get office-staff {role}")
            assert got["role"] == role and got["id"] == doc["id"], got

        staff_list = assert_status(requests.get(f"{API}/office-staff", headers=h(admin_token), timeout=25), 200, "list office-staff")
        listed_roles = {u["id"]: u["role"] for u in staff_list if u.get("id") in {v["id"] for v in created.values()}}
        details["checks"]["new_staff_in_unfiltered_list"] = listed_roles
        assert set(listed_roles.values()) == {"admin", "service_coordinator", custom_key}, listed_roles

        # Custom-role detail mutations: update, deactivate, activate, delete, hidden after delete.
        custom_sid = created[custom_key]["id"]
        assert_status(requests.put(f"{API}/office-staff/{custom_sid}", headers=h(admin_token), json={"name": "QA67 Custom Updated", "hourly_rate": 22}, timeout=20), 200, "update custom staff")
        updated = assert_status(requests.get(f"{API}/office-staff/{custom_sid}", headers=h(admin_token), timeout=20), 200, "get updated custom staff")
        assert updated.get("name") == "QA67 Custom Updated", updated
        assert_status(requests.post(f"{API}/office-staff/{custom_sid}/deactivate", headers=h(admin_token), timeout=20), 200, "deactivate custom staff")
        deactivated = assert_status(requests.get(f"{API}/office-staff/{custom_sid}", headers=h(admin_token), timeout=20), 200, "get deactivated custom staff")
        assert deactivated.get("status") == "inactive", deactivated
        assert_status(requests.post(f"{API}/office-staff/{custom_sid}/activate", headers=h(admin_token), timeout=20), 200, "activate custom staff")
        activated = assert_status(requests.get(f"{API}/office-staff/{custom_sid}", headers=h(admin_token), timeout=20), 200, "get activated custom staff")
        assert activated.get("status") == "active", activated
        assert_status(requests.delete(f"{API}/office-staff/{custom_sid}", headers=h(admin_token), timeout=20), 200, "delete custom staff")
        hidden_list = assert_status(requests.get(f"{API}/office-staff", headers=h(admin_token), timeout=25), 200, "list after custom delete")
        assert custom_sid not in {u.get("id") for u in hidden_list}, "soft-deleted custom staff still visible in default list"
        details["checks"]["custom_staff_mutation_lifecycle"] = "passed"

        # Reset manager override to shipped defaults.
        reset = assert_status(requests.delete(f"{API}/roles/matrix/manager", headers=h(admin_token), timeout=20), 200, "reset manager matrix")
        details["checks"]["manager_reset_reverted_to"] = reset.get("reverted_to")

        details["status"] = "passed"
        return details
    finally:
        try:
            requests.delete(f"{API}/roles/matrix/manager", headers=h(admin_token), timeout=20)
            details["cleanup"].append("manager override reset via API")
        except Exception as exc:  # noqa: BLE001
            details["cleanup"].append(f"manager override reset failed: {exc}")
        try:
            asyncio.run(db_cleanup("qa67_"))
            details["cleanup"].append("qa67 users/custom roles purged via DB")
        except Exception as exc:  # noqa: BLE001
            details["cleanup"].append(f"db cleanup failed: {exc}")
        Path("/app/test_reports/staff_roles_permissions_iter67_details.json").write_text(json.dumps(details, indent=2, default=str))


if __name__ == "__main__":
    result = main()
    print(json.dumps(result, indent=2, default=str))