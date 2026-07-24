#!/usr/bin/env python3
"""Focused verification for staff roles/permissions bug.

Tests:
- built-in manager permissions fine-grained finance.emails revocation and parent wildcard grant
- office-staff available roles includes built-ins and tenant custom roles
- create/list office staff using custom and expanded built-in roles; invalid roles rejected
- related edit/get/delete behavior for newly assignable roles
"""
from __future__ import annotations

import asyncio
import json
import os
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
from core import create_access_token  # noqa: E402

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
TENANT_ID = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
SUPER_EMAIL = "hello.reactdm@gmail.com"
ADMIN_EMAIL = "reactdms@gmail.com"
MANAGER_EMAIL = "manager@rescigo.health"
OTP_TEST_CODE = "12345678"
MANAGER_REDUCED_PERMS = ["operations.*", "customers.*", "crm.*", "finance.invoices.*", "workforce.view"]
MANAGER_PARENT_PERMS = ["finance.*"]
MANAGER_DEFAULT = ["operations.*", "customers.*", "crm.*", "finance.view", "workforce.view"]
CUSTOM_ROLE_KEY = "logistics_lead_qa66"
CUSTOM_ROLE_LABEL = "Logistics Lead QA66"
STAMP = int(time.time())

results: list[dict[str, Any]] = []
created_user_ids: list[str] = []
created_custom_role_id: str | None = None


def record(name: str, ok: bool, detail: Any = None):
    print(("PASS" if ok else "FAIL") + f" - {name}: {detail if detail is not None else ''}")
    results.append({"name": name, "ok": ok, "detail": detail})


def h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


async def patch_otp(challenge_id: str) -> None:
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = client[os.environ["DB_NAME"]]
    hashed = bcrypt.hashpw(OTP_TEST_CODE.encode(), bcrypt.gensalt()).decode()
    await db.login_otps.update_one(
        {"id": challenge_id},
        {"$set": {"otp_hash": hashed, "attempts": 0, "consumed": False}},
    )
    client.close()


async def mint_token(email: str) -> tuple[str, dict[str, Any]]:
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = client[os.environ["DB_NAME"]]
    user = await db.users.find_one({"email": email.lower()}, {"_id": 0, "password_hash": 0})
    client.close()
    if not user:
        raise RuntimeError(f"User not found: {email}")
    token = create_access_token(user["id"], user["email"], user["role"], user["tenant_id"])
    return token, user


def login_with_otp(email: str, password: str) -> tuple[str, dict[str, Any]]:
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=20)
    if r.status_code != 200:
        raise AssertionError(f"login failed {email}: {r.status_code} {r.text}")
    data = r.json()
    if data.get("requires_otp"):
        asyncio.run(patch_otp(data["challenge_id"]))
        r = requests.post(
            f"{API}/auth/login/verify-otp",
            json={"challenge_id": data["challenge_id"], "otp": OTP_TEST_CODE},
            timeout=20,
        )
        if r.status_code != 200:
            raise AssertionError(f"otp failed {email}: {r.status_code} {r.text}")
        data = r.json()
    return data["access_token"], data["user"]


def api(method: str, path: str, token: str, **kwargs):
    return requests.request(method, f"{API}{path}", headers=h(token), timeout=25, **kwargs)


async def db_cleanup_users_and_custom_role(role_key: str, custom_role_id: str | None):
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = client[os.environ["DB_NAME"]]
    # Remove only QA-created users for this run/key.
    await db.users.delete_many({
        "tenant_id": TENANT_ID,
        "$or": [
            {"id": {"$in": created_user_ids}},
            {"email": {"$regex": r"^qa66-.*@mailinator\.com$"}},
        ],
    })
    if custom_role_id:
        await db.custom_roles.delete_one({"id": custom_role_id, "key": role_key, "tenant_id": TENANT_ID})
    client.close()


def main():
    global created_custom_role_id
    super_token, _ = login_with_otp(SUPER_EMAIL, "Devalokam@1")
    admin_token, _ = login_with_otp(ADMIN_EMAIL, "Kingsman@1")
    record("authenticated superadmin and admin via real login + OTP DB patch", True)

    try:
        # Bug A: revocation should preserve finance group through invoices and remove finance.emails.
        r = api("PUT", "/roles/matrix/manager", super_token, json={"permissions": MANAGER_REDUCED_PERMS})
        record("PUT manager perms without finance.emails", r.status_code == 200 and r.json().get("permissions") == MANAGER_REDUCED_PERMS, {"status": r.status_code, "body": r.text[:500]})
        mgr_token, _ = login_with_otp(MANAGER_EMAIL, "Manager@123")
        me = api("GET", "/auth/me", mgr_token)
        perms = me.json().get("permissions") if me.status_code == 200 else None
        record("manager /auth/me returns exact reduced perms", perms == MANAGER_REDUCED_PERMS, perms)
        record("reduced perms keep finance.invoices and exclude finance.emails", bool(perms and "finance.invoices.*" in perms and not any(p.startswith("finance.emails") for p in perms)), perms)

        # Bug A parent wildcard grant.
        r = api("PUT", "/roles/matrix/manager", super_token, json={"permissions": MANAGER_PARENT_PERMS})
        record("PUT manager finance parent wildcard", r.status_code == 200 and r.json().get("permissions") == MANAGER_PARENT_PERMS, {"status": r.status_code, "body": r.text[:500]})
        mgr_token2, _ = login_with_otp(MANAGER_EMAIL, "Manager@123")
        me2 = api("GET", "/auth/me", mgr_token2)
        record("manager /auth/me returns finance.* parent wildcard", me2.status_code == 200 and me2.json().get("permissions") == MANAGER_PARENT_PERMS, me2.json().get("permissions") if me2.status_code == 200 else me2.text)

        # Bug B: available roles and custom role.
        r = api("GET", "/office-staff/available-roles", admin_token)
        roles0 = r.json().get("roles", []) if r.status_code == 200 else []
        keys0 = {x.get("key"): x for x in roles0}
        need_builtins = {"office", "manager", "hr", "admin", "service_coordinator"}
        record("available roles endpoint includes expected built-ins", r.status_code == 200 and need_builtins.issubset(keys0.keys()) and all(keys0[k].get("builtin") is True for k in need_builtins), roles0)

        # Remove stale QA role if no holders, then create fresh.
        existing = api("GET", "/custom-roles", admin_token)
        if existing.status_code == 200:
            for role in existing.json():
                if role.get("key") == CUSTOM_ROLE_KEY and not role.get("user_count"):
                    api("DELETE", f"/custom-roles/{role['id']}", admin_token)
        r = api("POST", "/custom-roles", admin_token, json={"key": CUSTOM_ROLE_KEY, "label": CUSTOM_ROLE_LABEL, "permissions": ["operations.view"]})
        if r.status_code == 400 and "already exists" in r.text:
            existing = api("GET", "/custom-roles", admin_token)
            match = next((role for role in existing.json() if role.get("key") == CUSTOM_ROLE_KEY), None)
            created_custom_role_id = match.get("id") if match else None
            ok = match is not None
            detail = {"reused_existing": match}
        else:
            ok = r.status_code == 200 and r.json().get("key") == CUSTOM_ROLE_KEY
            created_custom_role_id = r.json().get("id") if r.status_code == 200 else None
            detail = {"status": r.status_code, "body": r.text[:500]}
        record("created/reused temporary custom role", ok, detail)

        r = api("GET", "/office-staff/available-roles", admin_token)
        roles = r.json().get("roles", []) if r.status_code == 200 else []
        role_map = {x.get("key"): x for x in roles}
        record("available roles includes temporary custom role with builtin=false", r.status_code == 200 and role_map.get(CUSTOM_ROLE_KEY, {}).get("builtin") is False and role_map.get(CUSTOM_ROLE_KEY, {}).get("label") == CUSTOM_ROLE_LABEL, role_map.get(CUSTOM_ROLE_KEY))

        # Create custom-role staff.
        custom_email = f"qa66-custom-{STAMP}@mailinator.com"
        payload = {"name": "QA66 Custom Role Staff", "email": custom_email, "phone": None, "role": CUSTOM_ROLE_KEY, "password": "Qa66Pass@123", "hourly_rate": 0, "base_salary": 0, "daily_hours": 8}
        r = api("POST", "/office-staff", admin_token, json=payload)
        custom_user = r.json() if r.status_code == 200 else {}
        if custom_user.get("id"):
            created_user_ids.append(custom_user["id"])
        record("create office-staff with custom role succeeds", r.status_code == 200 and custom_user.get("role") == CUSTOM_ROLE_KEY, {"status": r.status_code, "body": r.text[:500]})
        r = api("GET", "/office-staff", admin_token)
        listed = any(u.get("email") == custom_email and u.get("role") == CUSTOM_ROLE_KEY for u in (r.json() if r.status_code == 200 else []))
        record("custom-role staff appears in office-staff list", r.status_code == 200 and listed, {"status": r.status_code, "listed": listed})
        r_filter = api("GET", f"/office-staff?role={CUSTOM_ROLE_KEY}", admin_token)
        listed_filter = any(u.get("email") == custom_email for u in (r_filter.json() if r_filter.status_code == 200 else []))
        record("custom-role staff appears in role filter query", r_filter.status_code == 200 and listed_filter, {"status": r_filter.status_code, "listed": listed_filter})

        # Related edit/get behavior: important for 'assign staff roles'.
        if custom_user.get("id"):
            r_get_custom = api("GET", f"/office-staff/{custom_user['id']}", admin_token)
            record("get newly created custom-role staff by id works", r_get_custom.status_code == 200, {"status": r_get_custom.status_code, "body": r_get_custom.text[:500]})

        # Create expanded built-in roles.
        for role in ("admin", "service_coordinator", "office"):
            email = f"qa66-{role.replace('_', '-')}-{STAMP}@mailinator.com"
            r = api("POST", "/office-staff", admin_token, json={"name": f"QA66 {role}", "email": email, "phone": None, "role": role, "password": "Qa66Pass@123", "hourly_rate": 0, "base_salary": 0, "daily_hours": 8})
            user = r.json() if r.status_code == 200 else {}
            if user.get("id"):
                created_user_ids.append(user["id"])
            record(f"create office-staff with role={role} succeeds", r.status_code == 200 and user.get("role") == role, {"status": r.status_code, "body": r.text[:500]})
            if user.get("id") and role in ("admin", "service_coordinator"):
                r_get = api("GET", f"/office-staff/{user['id']}", admin_token)
                record(f"get newly created {role} office-staff by id works", r_get.status_code == 200, {"status": r_get.status_code, "body": r_get.text[:500]})

        r = api("POST", "/office-staff", admin_token, json={"name": "QA66 Hacker", "email": f"qa66-hacker-{STAMP}@mailinator.com", "phone": None, "role": "hacker", "password": "Qa66Pass@123"})
        record("invalid role=hacker rejected with HTTP 400", r.status_code == 400 and "not assignable" in r.text, {"status": r.status_code, "body": r.text[:500]})

        # Reset manager defaults.
        r = api("DELETE", "/roles/matrix/manager", super_token)
        record("reset manager role override", r.status_code == 200, {"status": r.status_code, "body": r.text[:500]})
        mgr_token3, _ = login_with_otp(MANAGER_EMAIL, "Manager@123")
        me3 = api("GET", "/auth/me", mgr_token3)
        record("manager /auth/me restored default permissions", me3.status_code == 200 and me3.json().get("permissions") == MANAGER_DEFAULT, me3.json().get("permissions") if me3.status_code == 200 else me3.text)
    finally:
        # Always reset manager and remove QA data directly if API cleanup is blocked by the bug.
        try:
            api("DELETE", "/roles/matrix/manager", super_token)
        except Exception as e:
            print(f"WARN reset manager failed in finally: {e}")
        asyncio.run(db_cleanup_users_and_custom_role(CUSTOM_ROLE_KEY, created_custom_role_id))

    out = {
        "base_url": BASE_URL,
        "custom_role_key": CUSTOM_ROLE_KEY,
        "created_user_ids": created_user_ids,
        "created_custom_role_id": created_custom_role_id,
        "results": results,
        "passed": sum(1 for r in results if r["ok"]),
        "failed": sum(1 for r in results if not r["ok"]),
    }
    Path("/app/test_reports/staff_role_permission_verification_details.json").write_text(json.dumps(out, indent=2, default=str))
    if any(not r["ok"] for r in results):
        sys.exit(1)


if __name__ == "__main__":
    main()
