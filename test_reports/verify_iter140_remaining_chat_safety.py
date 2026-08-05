#!/usr/bin/env python3
"""Focused Iter140 retest for chat AI sensitive-data guard regressions.

This script intentionally covers only the two remaining Iter91/Iter140 issues:
1) standalone 5-6 digit codes must be blocked as inbound sensitive_data, and
2) outbound redaction must use the uniform '[redacted]' marker.

It also exercises the registered-customer /api/me/chat/messages safety handoff
pipeline end-to-end with isolated synthetic data and cleans it up afterwards.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests
from pymongo import MongoClient


BACKEND_DIR = Path("/app/backend")
ENV_PATH = BACKEND_DIR / ".env"
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/")
API = f"{BASE_URL}/api"


def load_backend_env() -> None:
    if not ENV_PATH.exists():
        return
    for raw in ENV_PATH.read_text(encoding="utf-8").splitlines():
        raw = raw.strip()
        if not raw or raw.startswith("#") or "=" not in raw:
            continue
        key, value = raw.split("=", 1)
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), value)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def cleanup(db, tenant_id: str, prefix: str, customer_id: str, phone: str) -> None:
    conv_ids = [
        row["id"] for row in db.chat_conversations.find(
            {"tenant_id": tenant_id, "$or": [
                {"customer_id": customer_id},
                {"id": {"$regex": f"^{re.escape(prefix)}"}},
            ]},
            {"id": 1},
        )
    ]
    if conv_ids:
        db.chat_messages.delete_many({"tenant_id": tenant_id, "conversation_id": {"$in": conv_ids}})
        db.chat_ai_safety_events.delete_many({"tenant_id": tenant_id, "conversation_id": {"$in": conv_ids}})
        db.chat_conversations.delete_many({"tenant_id": tenant_id, "id": {"$in": conv_ids}})
    db.otps.delete_many({"tenant_id": tenant_id, "phone": phone})
    db.customers.delete_many({"tenant_id": tenant_id, "id": customer_id})


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


async def run_direct_safety_checks(scan_inbound, redact_outbound, tenant_id: str) -> str:
    hit = await scan_inbound("123456", tenant_id)
    assert_true(hit == {"reason": "sensitive_data", "matched": "otp-like code"}, f"scan_inbound('123456') returned {hit!r}")

    no_hit = await scan_inbound("the year is 2026", tenant_id)
    assert_true(no_hit is None, f"scan_inbound('the year is 2026') returned {no_hit!r}")

    redacted, modified = await redact_outbound(
        "email test@example.com code 987654 phone 9876543210", tenant_id,
    )
    assert_true(modified is True, "redact_outbound did not report modification")
    assert_true(redacted.count("[redacted]") >= 3, f"redacted text had too few uniform markers: {redacted!r}")
    assert_true("[email redacted]" not in redacted and "[number redacted]" not in redacted and "[code redacted]" not in redacted,
                f"redacted text still used typed labels: {redacted!r}")
    assert_true("test@example.com" not in redacted and "987654" not in redacted and "9876543210" not in redacted,
                f"redacted text leaked original sensitive values: {redacted!r}")
    return redacted


def main() -> int:
    load_backend_env()
    sys.path.insert(0, str(BACKEND_DIR))

    from chat_ai_safety import SAFETY_HANDOFF_MESSAGE, redact_outbound, scan_inbound

    tenant_id = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
    client = MongoClient(os.environ["MONGO_URL"])
    db = client[os.environ["DB_NAME"]]

    prefix = f"BUG_VERIFY_ITER140_{uuid.uuid4().hex[:10]}"
    customer_id = f"{prefix}_customer"
    phone = f"98{uuid.uuid4().int % 100000000:08d}"
    checks: list[str] = []

    try:
        # Direct function checks for the exact contract.
        redacted = asyncio.run(run_direct_safety_checks(scan_inbound, redact_outbound, tenant_id))
        checks.append("scan_inbound standalone six-digit code => sensitive_data / otp-like code")
        checks.append("scan_inbound four-digit year does not false-positive")
        checks.append("redact_outbound uses only uniform [redacted] for email/OTP/long digits")

        # End-to-end registered-customer safety handoff pipeline.
        cleanup(db, tenant_id, prefix, customer_id, phone)
        db.customers.insert_one({
            "id": customer_id,
            "tenant_id": tenant_id,
            "name": f"{prefix} Safety Customer",
            "phone": phone,
            "phone_normalized": phone,
            "status": "active",
            "service_status": "active",
            "customer_type": "residential",
            "service_frequency": "weekly",
            "latitude": 9.95,
            "longitude": 76.25,
            "created_at": now_iso(),
            "updated_at": now_iso(),
        })

        session = requests.Session()
        otp_response = session.post(f"{API}/public/customer/login/otp", json={"phone": phone}, timeout=30)
        assert_true(otp_response.status_code == 200, f"login OTP failed: {otp_response.status_code} {otp_response.text}")
        dev_otp = otp_response.json().get("dev_otp")
        verify_response = session.post(
            f"{API}/public/customer/login/verify",
            json={"phone": phone, "otp": dev_otp},
            timeout=30,
        )
        assert_true(verify_response.status_code == 200, f"login verify failed: {verify_response.status_code} {verify_response.text}")
        token = verify_response.json()["token"]
        session.headers.update({"Authorization": f"Bearer {token}"})

        post_response = session.post(f"{API}/me/chat/messages", json={"text": "my code is 123456"}, timeout=120)
        assert_true(post_response.status_code == 200, f"chat POST failed: {post_response.status_code} {post_response.text}")
        payload = post_response.json()
        assert_true(payload.get("safety_flag") == "sensitive_data", f"chat POST did not return safety_flag sensitive_data: {payload}")

        conv = db.chat_conversations.find_one({"tenant_id": tenant_id, "customer_id": customer_id}, {"_id": 0})
        assert_true(bool(conv), "conversation was not persisted")
        assert_true(conv.get("safety_flag") is True, f"conversation safety_flag not true: {conv}")
        assert_true(conv.get("safety_reason") == "sensitive_data", f"conversation safety_reason wrong: {conv}")
        assert_true(conv.get("safety_matched") == "otp-like code", f"conversation safety_matched wrong: {conv}")
        assert_true(conv.get("status") == "pending", f"conversation status not pending: {conv}")
        assert_true(conv.get("auto_ai_enabled") is False, f"conversation did not freeze AI: {conv}")

        customer = db.customers.find_one({"tenant_id": tenant_id, "id": customer_id}, {"_id": 0})
        assert_true(customer.get("service_status") == "inactive", f"customer not marked inactive: {customer}")
        assert_true(customer.get("security_flag_reason") == "sensitive_data", f"customer security flag wrong: {customer}")

        messages = list(db.chat_messages.find({"tenant_id": tenant_id, "conversation_id": conv["id"]}, {"_id": 0}))
        handoffs = [m for m in messages if m.get("kind") == "safety:sensitive_data"]
        assert_true(len(handoffs) == 1, f"expected exactly one safety handoff message, got {handoffs}")
        assert_true(handoffs[0].get("text") == SAFETY_HANDOFF_MESSAGE, f"handoff text wrong: {handoffs[0]}")
        assert_true(not any(str(m.get("kind", "")).startswith("auto_ai:") for m in messages), f"AI message posted despite safety flag: {messages}")

        event = db.chat_ai_safety_events.find_one(
            {"tenant_id": tenant_id, "conversation_id": conv["id"], "reason": "sensitive_data"},
            {"_id": 0},
            sort=[("created_at", -1)],
        )
        assert_true(bool(event), "safety event was not logged")
        assert_true(event.get("matched") == "otp-like code" and event.get("direction") == "inbound",
                    f"safety event fields wrong: {event}")
        checks.append("POST /api/me/chat/messages with 'my code is 123456' triggers full safety handoff pipeline")

        result = {"ok": True, "checks": checks, "redacted_text": redacted, "api_response": payload}
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    except Exception as exc:
        print(json.dumps({
            "ok": False,
            "checks_completed": checks,
            "error": str(exc),
            "traceback": traceback.format_exc(),
        }, indent=2, sort_keys=True))
        return 1
    finally:
        try:
            cleanup(db, tenant_id, prefix, customer_id, phone)
        finally:
            client.close()


if __name__ == "__main__":
    raise SystemExit(main())