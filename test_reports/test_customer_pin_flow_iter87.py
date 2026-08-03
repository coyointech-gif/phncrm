#!/usr/bin/env python3
"""Focused backend verification for customer PIN/passcode reset bug.

Verifies the customer forgot-passcode -> reset -> PIN-login flow no longer
throws HTTP 500, the newly added weak-PIN guard rejects public reset attempts,
and the authenticated /me/pin/set behavior remains unchanged.
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import bcrypt
import requests
from pymongo import MongoClient


def load_env(path: str) -> None:
    env_path = Path(path)
    if not env_path.exists():
        return
    for raw in env_path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key, val.strip().strip('"').strip("'"))


ROOT = Path(__file__).resolve().parents[1]
load_env(str(ROOT / "backend" / ".env"))

API_BASE = os.environ.get("API_BASE", "http://localhost:8001/api").rstrip("/")
TENANT_ID = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ["DB_NAME"]

PHONE = os.environ.get("CUSTOMER_PIN_TEST_PHONE", "9999979031")
INITIAL_PIN = "987654"
RESET_STRONG_PIN = "987432"
ME_STRONG_PIN = "482917"
WEAK_PINS = ["111111", "123456", "654321"]

client = MongoClient(MONGO_URL)
db = client[DB_NAME]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_pin(pin: str) -> str:
    return bcrypt.hashpw(pin.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_pin(pin: str, hashed: str | None) -> bool:
    if not hashed:
        return False
    return bcrypt.checkpw(pin.encode("utf-8"), hashed.encode("utf-8"))


def phone_regex(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)[-10:]
    return ".*" + r"\D*".join(digits) + "$"


def get_customer() -> dict[str, Any] | None:
    return db.customers.find_one(
        {"tenant_id": TENANT_ID, "phone": {"$regex": phone_regex(PHONE)}},
        {"_id": 0},
    )


def ensure_customer() -> str:
    customer_id = f"qa-pin-{PHONE}"
    doc = {
        "id": customer_id,
        "tenant_id": TENANT_ID,
        "name": "QA PIN Reset Customer",
        "phone": PHONE,
        "email": "",  # forces dev_otp in preview; SMS OTP delivery is MOCKED
        "address": "QA test address",
        "status": "approved",
        "customer_type": "residential",
        "service_frequency": "weekly",
        "pin_hash": hash_pin(INITIAL_PIN),
        "pin_updated_at": now_iso(),
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    db.customers.update_one(
        {"tenant_id": TENANT_ID, "phone": PHONE},
        {"$set": doc},
        upsert=True,
    )
    db.otps.delete_many({"tenant_id": TENANT_ID, "phone": PHONE})
    return customer_id


def post(path: str, payload: dict[str, Any], token: str | None = None) -> requests.Response:
    headers = {"Content-Type": "application/json", "X-Tenant-Id": TENANT_ID}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return requests.post(f"{API_BASE}{path}", json=payload, headers=headers, timeout=20)


def response_body(resp: requests.Response) -> Any:
    try:
        return resp.json()
    except Exception:
        return resp.text[:500]


def record(
    condition: bool,
    name: str,
    evidence: dict[str, Any],
    failures: list[dict[str, Any]],
    passes: list[dict[str, Any]],
) -> None:
    row = {"name": name, "evidence": evidence}
    if condition:
        print(f"PASS {name}: {json.dumps(evidence, default=str)}")
        passes.append(row)
    else:
        print(f"FAIL {name}: {json.dumps(evidence, default=str)}")
        failures.append(row)


def forgot_and_get_otp(
    failures: list[dict[str, Any]],
    passes: list[dict[str, Any]],
    label: str,
) -> str | None:
    resp = post("/public/customer/pin/forgot", {"phone": PHONE})
    body = response_body(resp)
    record(
        resp.status_code == 200 and isinstance(body, dict) and body.get("sent") is True,
        f"{label}: forgot passcode returns 200",
        {"status": resp.status_code, "body": body, "has_dev_otp": isinstance(body, dict) and bool(body.get("dev_otp"))},
        failures,
        passes,
    )
    if isinstance(body, dict) and body.get("dev_otp"):
        return body["dev_otp"]
    otp_doc = db.otps.find_one({"tenant_id": TENANT_ID, "phone": PHONE}, {"_id": 0, "otp": 1})
    return otp_doc.get("otp") if otp_doc else None


def main() -> int:
    failures: list[dict[str, Any]] = []
    passes: list[dict[str, Any]] = []
    evidence: dict[str, Any] = {
        "api_base": API_BASE,
        "tenant_id": TENANT_ID,
        "phone": PHONE,
        "mocked_api": "SMS OTP delivery is MOCKED; dev_otp is returned because test customer email is blank.",
    }

    health = requests.get(f"{API_BASE}/health", timeout=10)
    record(
        health.status_code == 200,
        "backend health",
        {"status": health.status_code, "body": response_body(health)},
        failures,
        passes,
    )

    customer_id = ensure_customer()
    evidence["seed_customer_id"] = customer_id
    seeded = get_customer()
    record(
        bool(seeded and seeded.get("status") == "approved" and verify_pin(INITIAL_PIN, seeded.get("pin_hash"))),
        "seed approved customer with initial PIN hash",
        {
            "customer_id": customer_id,
            "status": seeded.get("status") if seeded else None,
            "has_pin_hash": bool(seeded and seeded.get("pin_hash")),
            "initial_pin_verifies": bool(seeded and verify_pin(INITIAL_PIN, seeded.get("pin_hash"))),
        },
        failures,
        passes,
    )

    # Happy path: forgot -> reset to strong PIN -> login with new PIN.
    otp = forgot_and_get_otp(failures, passes, "strong reset")
    if otp:
        before_hash = (get_customer() or {}).get("pin_hash")
        reset = post("/public/customer/login/pin/reset", {"phone": PHONE, "otp": otp, "new_pin": RESET_STRONG_PIN})
        reset_body = response_body(reset)
        after = get_customer() or {}
        record(
            reset.status_code == 200 and isinstance(reset_body, dict) and reset_body.get("success") is True,
            "public PIN reset with strong PIN returns 200",
            {"status": reset.status_code, "body": reset_body},
            failures,
            passes,
        )
        record(
            before_hash != after.get("pin_hash") and verify_pin(RESET_STRONG_PIN, after.get("pin_hash")),
            "public PIN reset updates customer pin_hash to strong PIN",
            {
                "hash_changed": before_hash != after.get("pin_hash"),
                "new_pin_verifies": verify_pin(RESET_STRONG_PIN, after.get("pin_hash")),
            },
            failures,
            passes,
        )

    login = post("/public/customer/login/pin", {"phone": PHONE, "pin": RESET_STRONG_PIN})
    login_body = response_body(login)
    token = login_body.get("token") if isinstance(login_body, dict) else None
    record(
        login.status_code == 200 and bool(token),
        "login with reset PIN returns 200 token",
        {
            "status": login.status_code,
            "has_token": bool(token),
            "body_keys": list(login_body.keys()) if isinstance(login_body, dict) else None,
        },
        failures,
        passes,
    )

    # Authenticated /me/pin/set behavior unchanged.
    if token:
        before_me_hash = (get_customer() or {}).get("pin_hash")
        me_set = post("/me/pin/set", {"new_pin": ME_STRONG_PIN}, token=token)
        me_body = response_body(me_set)
        after_me = get_customer() or {}
        record(
            me_set.status_code == 200 and isinstance(me_body, dict) and me_body.get("success") is True,
            "authenticated /me/pin/set strong PIN returns 200",
            {"status": me_set.status_code, "body": me_body},
            failures,
            passes,
        )
        record(
            before_me_hash != after_me.get("pin_hash") and verify_pin(ME_STRONG_PIN, after_me.get("pin_hash")),
            "authenticated /me/pin/set updates customer pin_hash to strong PIN",
            {
                "hash_changed": before_me_hash != after_me.get("pin_hash"),
                "new_pin_verifies": verify_pin(ME_STRONG_PIN, after_me.get("pin_hash")),
            },
            failures,
            passes,
        )

        for weak in WEAK_PINS:
            before_weak_me_hash = (get_customer() or {}).get("pin_hash")
            weak_me = post("/me/pin/set", {"new_pin": weak}, token=token)
            after_weak_me = get_customer() or {}
            record(
                weak_me.status_code == 400 and before_weak_me_hash == after_weak_me.get("pin_hash"),
                f"authenticated /me/pin/set rejects weak PIN {weak} with 400 and no hash change",
                {
                    "status": weak_me.status_code,
                    "body": response_body(weak_me),
                    "hash_unchanged": before_weak_me_hash == after_weak_me.get("pin_hash"),
                },
                failures,
                passes,
            )

    # Public reset weak-PIN regression cases: should now reject 111111/123456/654321.
    for weak in WEAK_PINS:
        weak_otp = forgot_and_get_otp(failures, passes, f"weak reset {weak}")
        if not weak_otp:
            failures.append({"name": f"weak reset {weak}: OTP unavailable", "evidence": {"otp": None}})
            continue
        before_weak_hash = (get_customer() or {}).get("pin_hash")
        weak_reset = post("/public/customer/login/pin/reset", {"phone": PHONE, "otp": weak_otp, "new_pin": weak})
        after_weak = get_customer() or {}
        record(
            weak_reset.status_code == 400 and before_weak_hash == after_weak.get("pin_hash"),
            f"public PIN reset rejects weak PIN {weak} with 400 and no hash change",
            {
                "status": weak_reset.status_code,
                "body": response_body(weak_reset),
                "hash_unchanged": before_weak_hash == after_weak.get("pin_hash"),
            },
            failures,
            passes,
        )

    # Leave isolated QA customer with a strong known PIN for future retesting.
    db.customers.update_one(
        {"tenant_id": TENANT_ID, "phone": PHONE},
        {"$set": {"pin_hash": hash_pin(INITIAL_PIN), "pin_updated_at": now_iso()}},
    )

    evidence["passes"] = passes
    evidence["failures"] = failures
    result_path = ROOT / "test_reports" / "customer_pin_flow_iter87_results.json"
    result_path.write_text(json.dumps(evidence, indent=2, default=str))
    print("FINAL_EVIDENCE " + json.dumps(evidence, default=str))
    print(f"RESULT_FILE {result_path}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())