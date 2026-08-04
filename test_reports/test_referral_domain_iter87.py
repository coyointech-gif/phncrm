#!/usr/bin/env python3
"""Focused verification for referral-link canonical domain regression.

Checks authenticated customer referral endpoints plus the admin/staff-style
customer referral-link endpoint. The expected user-visible contract is that
all returned/shareable referral URLs use https://www.rescigo.in/register?ref=,
never preview/emergent/localhost hosts.
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import jwt
import requests
from pymongo import MongoClient


BAD_HOST_FRAGMENTS = (
    "rescigo-master-panel",
    "preview.emergentagent.com",
    "emergent.host",
    "master-panel",
    "localhost",
    "127.0.0.1",
)
EXPECTED_PREFIX = "https://www.rescigo.in/register?ref="


def read_env(path: str) -> dict[str, str]:
    env: dict[str, str] = {}
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        env[key.strip()] = value
    return env


def assert_good_url(url: str, label: str) -> None:
    if not isinstance(url, str) or not url:
        raise AssertionError(f"{label}: URL missing or not a string: {url!r}")
    if not url.startswith(EXPECTED_PREFIX):
        raise AssertionError(f"{label}: URL does not start with {EXPECTED_PREFIX}: {url}")
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.netloc != "www.rescigo.in":
        raise AssertionError(f"{label}: URL host/scheme not canonical: {url}")
    lowered = url.lower()
    if any(bad in lowered for bad in BAD_HOST_FRAGMENTS):
        raise AssertionError(f"{label}: URL contains bad host fragment: {url}")


def request_json(method: str, url: str, **kwargs: Any) -> dict[str, Any]:
    response = requests.request(method, url, timeout=20, **kwargs)
    try:
        payload = response.json()
    except Exception:
        payload = {"raw": response.text[:500]}
    if response.status_code >= 400:
        raise AssertionError(f"{method} {url} returned {response.status_code}: {payload}")
    return payload


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        clean = {}
        for key, item in value.items():
            if key.lower() in {"token", "access_token", "refresh_token", "authorization"}:
                clean[key] = "<redacted>"
            else:
                clean[key] = redact(item)
        return clean
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str) and value.count(".") == 2 and value.startswith("eyJ"):
        return "<redacted-jwt>"
    return value


def make_admin_access_token(env: dict[str, str]) -> str:
    client = MongoClient(env["MONGO_URL"], serverSelectionTimeoutMS=5000)
    db = client[env["DB_NAME"]]
    user = db.users.find_one(
        {"role": {"$in": ["superadmin", "admin", "manager", "office_staff", "office", "service_coordinator"]}},
        {"_id": 0, "id": 1, "email": 1, "role": 1, "tenant_id": 1},
    )
    if not user:
        raise AssertionError("No admin/manager/office/service_coordinator user exists for admin endpoint auth")
    payload = {
        "sub": user["id"],
        "email": user["email"],
        "role": user["role"],
        "tenant_id": user["tenant_id"],
        "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(hours=1),
    }
    return jwt.encode(payload, env["JWT_SECRET"], algorithm="HS256")


def run(label: str, backend_url: str, customer_phone: str, output_path: str) -> int:
    env = read_env("/app/backend/.env")
    base = backend_url.rstrip("/")
    results: dict[str, Any] = {
        "label": label,
        "backend_url": base,
        "public_app_url_in_env_file": env.get("PUBLIC_APP_URL"),
        "checks": [],
        "failures": [],
    }

    def check(name: str, fn):
        try:
            value = fn()
            results["checks"].append({"name": name, "status": "passed", "value": redact(value)})
            print(f"PASS {label}: {name}")
            return value
        except Exception as exc:  # noqa: BLE001 - test runner should collect all evidence
            results["failures"].append({"name": name, "error": str(exc)})
            print(f"FAIL {label}: {name}: {exc}")
            return None

    check("backend health", lambda: request_json("GET", f"{base}/api/health"))

    otp_payload = check(
        "customer OTP request",
        lambda: request_json("POST", f"{base}/api/public/customer/login/otp", json={"phone": customer_phone}),
    )
    dev_otp = (otp_payload or {}).get("dev_otp")
    verify_payload = check(
        "customer OTP verify",
        lambda: request_json(
            "POST",
            f"{base}/api/public/customer/login/verify",
            json={"phone": customer_phone, "otp": dev_otp},
        ),
    ) if dev_otp else None
    customer_token = (verify_payload or {}).get("token")
    customer = (verify_payload or {}).get("customer") or {}
    customer_id = customer.get("id")

    if customer_token:
        customer_headers = {"Authorization": f"Bearer {customer_token}"}

        def me_referral_link():
            payload = request_json("GET", f"{base}/api/me/referral-link", headers=customer_headers)
            assert_good_url(payload.get("url"), "GET /api/me/referral-link url")
            return {"customer_id": payload.get("customer_id"), "url": payload.get("url")}

        check("GET /api/me/referral-link canonical URL", me_referral_link)

        def me_affiliate():
            payload = request_json("GET", f"{base}/api/me/affiliate", headers=customer_headers)
            assert_good_url(payload.get("referral_link"), "GET /api/me/affiliate referral_link")
            return {"customer_id": (payload.get("customer") or {}).get("id"), "referral_link": payload.get("referral_link")}

        check("GET /api/me/affiliate canonical referral_link", me_affiliate)
    else:
        results["failures"].append({"name": "customer endpoints skipped", "error": "customer auth token was not obtained"})

    if customer_id:
        admin_token = check("mint admin JWT for existing manage-role user", lambda: make_admin_access_token(env))
        if admin_token:
            admin_headers = {"Authorization": f"Bearer {admin_token}"}

            def admin_referral_link():
                payload = request_json("GET", f"{base}/api/customers/{customer_id}/referral-link", headers=admin_headers)
                assert_good_url(payload.get("url"), "GET /api/customers/{cid}/referral-link url")
                return {"customer_id": payload.get("customer_id"), "url": payload.get("url")}

            check("GET /api/customers/{cid}/referral-link canonical URL", admin_referral_link)
    else:
        results["failures"].append({"name": "admin endpoint skipped", "error": "customer_id was not obtained"})

    results["status"] = "passed" if not results["failures"] else "failed"
    Path(output_path).write_text(json.dumps(results, indent=2, sort_keys=True))
    return 0 if results["status"] == "passed" else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True)
    parser.add_argument("--backend-url", default=os.environ.get("BACKEND_URL", "http://localhost:8001"))
    parser.add_argument("--customer-phone", default="9019069059")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    return run(args.label, args.backend_url, args.customer_phone, args.output)


if __name__ == "__main__":
    raise SystemExit(main())