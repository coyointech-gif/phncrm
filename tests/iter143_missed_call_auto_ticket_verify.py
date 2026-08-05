#!/usr/bin/env python3
"""Focused backend verification for Iter 143 missed-call auto-ticket.

Exercises /api/crm/phone/settings and /api/crm/phone/sync against the
running preview backend, then verifies persistence in MongoDB.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import bcrypt
import requests
from pymongo import MongoClient


ROOT = Path("/app")
BACKEND_ENV = ROOT / "backend" / ".env"
CREDS = ROOT / "memory" / "test_credentials.md"
API = os.environ.get("ITER143_API", "http://localhost:8001/api").rstrip("/")
OTP = "12345678"
EXT_PREFIX = "test-iter143-"
ACTIVE_QUERY = {"$nin": ["closed", "resolved"]}


def load_env_file(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        data[key] = value.strip().strip('"').strip("'")
    return data


def admin_credentials() -> tuple[str, str]:
    text = CREDS.read_text(encoding="utf-8")
    section = text.split("### Admin", 1)[1].split("###", 1)[0]
    email = re.search(r"Email:\s*`([^`]+)`", section)
    password = re.search(r"Password:\s*`([^`]+)`", section)
    if not email or not password:
        raise AssertionError("Admin credentials not found in /app/memory/test_credentials.md")
    return email.group(1), password.group(1)


def normalize_phone(raw: str | None) -> str | None:
    if not raw:
        return None
    digits = re.sub(r"\D", "", str(raw))
    if not digits:
        return None
    if len(digits) >= 12 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits[-10:] if len(digits) >= 10 else digits


def login_admin(session: requests.Session, db) -> dict:
    email, password = admin_credentials()
    headers = {"X-Forwarded-For": f"10.143.{int(time.time()) % 200}.77"}
    response = session.post(
        f"{API}/auth/login",
        json={"email": email, "password": password},
        headers=headers,
        timeout=30,
    )
    assert response.status_code == 200, f"login failed: {response.status_code} {response.text}"
    payload = response.json()
    if payload.get("requires_otp"):
        challenge_id = payload["challenge_id"]
        hashed = bcrypt.hashpw(OTP.encode(), bcrypt.gensalt(rounds=10)).decode()
        db.login_otps.update_one(
            {"id": challenge_id},
            {"$set": {"otp_hash": hashed, "attempts": 0, "consumed": False}},
        )
        response = session.post(
            f"{API}/auth/login/verify-otp",
            json={"challenge_id": challenge_id, "otp": OTP},
            timeout=30,
        )
        assert response.status_code == 200, f"verify-otp failed: {response.status_code} {response.text}"
        payload = response.json()
    assert payload.get("access_token"), payload
    session.headers.update({"Authorization": f"Bearer {payload['access_token']}"})
    return payload["user"]


def choose_customers(db, tenant_id: str, needed: int = 2) -> list[dict]:
    chosen: list[dict] = []
    seen: set[str] = set()
    cursor = db.customers.find(
        {
            "tenant_id": tenant_id,
            "$or": [
                {"phone_normalized": {"$exists": True, "$nin": [None, ""]}},
                {"phone": {"$exists": True, "$nin": [None, ""]}},
            ],
        },
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "phone_normalized": 1, "customer_code": 1},
    ).limit(5000)
    for cust in cursor:
        cid = cust.get("id")
        phone = normalize_phone(cust.get("phone_normalized") or cust.get("phone"))
        if not cid or not phone or cid in seen:
            continue
        active = db.tickets.count_documents(
            {"tenant_id": tenant_id, "customer_id": cid, "status": ACTIVE_QUERY}
        )
        if active == 0:
            cust["test_phone"] = phone
            chosen.append(cust)
            seen.add(cid)
            if len(chosen) >= needed:
                return chosen
    raise AssertionError(f"Could not find {needed} customers with a phone and no active ticket")


def assert_status(resp: requests.Response, expected: int = 200, label: str = "request") -> dict:
    assert resp.status_code == expected, f"{label} failed: {resp.status_code} {resp.text}"
    if resp.text:
        return resp.json()
    return {}


def sync_call(session: requests.Session, external_id: str, number: str, call_type: str, device: str = "iter143") -> dict:
    started_at = datetime.now(timezone.utc).isoformat()
    return assert_status(
        session.post(
            f"{API}/crm/phone/sync",
            json={
                "device_id": device,
                "calls": [
                    {
                        "external_id": external_id,
                        "number": number,
                        "type": call_type,
                        "started_at": started_at,
                        "duration_sec": 0 if str(call_type).lower() in {"3", "missed", "5", "rejected"} else 35,
                        "display_name": "Iter143 Test",
                        "device_id": device,
                    }
                ],
            },
            timeout=30,
        ),
        label=f"sync {external_id}",
    )


def main() -> int:
    env = load_env_file(BACKEND_ENV)
    mongo_url = os.environ.get("MONGO_URL") or env["MONGO_URL"]
    db_name = os.environ.get("DB_NAME") or env["DB_NAME"]
    client = MongoClient(mongo_url)
    db = client[db_name]
    session = requests.Session()
    created_ticket_ids: list[str] = []
    touched_customer_ids: list[str] = []
    failures: list[str] = []
    results: dict[str, object] = {
        "api": API,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "checks": [],
    }

    user = None
    original_setting = None
    original_setting_existed = False
    try:
        health = session.get(f"{API}/health", timeout=10)
        assert health.status_code == 200, f"health failed: {health.status_code} {health.text}"

        user = login_admin(session, db)
        tenant_id = user["tenant_id"]
        results["tenant_id"] = tenant_id
        original_setting = db.tenant_settings.find_one(
            {"tenant_id": tenant_id, "key": "phone_auto_ticket_enabled"}, {"_id": 0}
        )
        original_setting_existed = original_setting is not None

        # Pre-clean only our deterministic test artifacts.
        db.phone_calls.delete_many({"tenant_id": tenant_id, "external_id": {"$regex": f"^{EXT_PREFIX}"}})
        db.tickets.delete_many({"tenant_id": tenant_id, "source": "phone_missed_call_auto", "subject": {"$regex": "Iter143 Test|iter143", "$options": "i"}})

        # Settings default + persistence. Delete the row briefly to prove default true.
        db.tenant_settings.delete_one({"tenant_id": tenant_id, "key": "phone_auto_ticket_enabled"})
        settings_default = assert_status(session.get(f"{API}/crm/phone/settings", timeout=20), label="GET default settings")
        assert settings_default.get("auto_ticket_enabled") is True, settings_default
        put_false = assert_status(
            session.put(f"{API}/crm/phone/settings", json={"enabled": False}, timeout=20),
            label="PUT settings false",
        )
        assert put_false.get("auto_ticket_enabled") is False, put_false
        settings_false = assert_status(session.get(f"{API}/crm/phone/settings", timeout=20), label="GET false settings")
        assert settings_false.get("auto_ticket_enabled") is False, settings_false
        put_true = assert_status(
            session.put(f"{API}/crm/phone/settings", json={"enabled": True}, timeout=20),
            label="PUT settings true",
        )
        assert put_true.get("auto_ticket_enabled") is True, put_true
        results["checks"].append("settings default true, false persisted, true restored")

        customers = choose_customers(db, tenant_id, needed=2)
        happy_customer, no_ticket_customer = customers[0], customers[1]
        touched_customer_ids = [c["id"] for c in customers]
        results["customers"] = [
            {"id": c["id"], "name": c.get("name"), "phone": c["test_phone"]} for c in customers
        ]

        # Happy path: first missed sync creates exactly one auto ticket.
        happy_ext = f"{EXT_PREFIX}{uuid.uuid4().hex}-happy"
        happy = sync_call(session, happy_ext, happy_customer["test_phone"], "3")
        assert happy.get("inserted") == 1 and happy.get("updated") == 0, happy
        assert happy.get("matched") == 1 and happy.get("auto_tickets") == 1, happy
        call_doc = db.phone_calls.find_one({"tenant_id": tenant_id, "external_id": happy_ext}, {"_id": 0})
        assert call_doc and call_doc.get("customer_id") == happy_customer["id"], call_doc
        ticket = db.tickets.find_one(
            {"tenant_id": tenant_id, "id": call_doc.get("auto_ticket_id")}, {"_id": 0}
        )
        assert ticket, f"auto ticket not found for call {call_doc}"
        created_ticket_ids.append(ticket["id"])
        assert ticket.get("source") == "phone_missed_call_auto", ticket
        assert ticket.get("auto_generated") is True, ticket
        assert ticket.get("category") == "phone_missed_call", ticket
        assert ticket.get("status") == "open", ticket
        assert str(ticket.get("ticket_no", "")).startswith("TKT-M-"), ticket
        results["checks"].append("missed known customer with no active ticket created one TKT-M auto ticket")

        # Idempotency: same external_id updates call row but does not create another ticket.
        repeat = sync_call(session, happy_ext, happy_customer["test_phone"], "missed")
        assert repeat.get("inserted") == 0 and repeat.get("updated") == 1, repeat
        assert repeat.get("auto_tickets") == 0, repeat
        ticket_count = db.tickets.count_documents({"tenant_id": tenant_id, "id": {"$in": created_ticket_ids}})
        assert ticket_count == 1, f"expected one created ticket, found {ticket_count}"
        results["checks"].append("same external_id is idempotent: inserted=0 updated=1 auto_tickets=0")

        # Existing open ticket: another missed call for same customer must not double-open.
        existing_ext = f"{EXT_PREFIX}{uuid.uuid4().hex}-existing-open"
        existing = sync_call(session, existing_ext, happy_customer["test_phone"], "missed")
        assert existing.get("inserted") == 1 and existing.get("auto_tickets") == 0, existing
        after_existing_count = db.tickets.count_documents(
            {"tenant_id": tenant_id, "customer_id": happy_customer["id"], "source": "phone_missed_call_auto", "status": "open"}
        )
        assert after_existing_count == 1, f"double-opened tickets for customer: {after_existing_count}"
        results["checks"].append("missed call skipped auto-create while open ticket already exists")

        # Unmatched phone: missed call is inserted but not ticketed.
        unmatched_phone = "0000000000"
        assert db.customers.count_documents({"tenant_id": tenant_id, "$or": [{"phone_normalized": unmatched_phone}, {"phone": {"$regex": unmatched_phone + "$"}}]}) == 0
        unmatched_ext = f"{EXT_PREFIX}{uuid.uuid4().hex}-unmatched"
        unmatched = sync_call(session, unmatched_ext, unmatched_phone, "missed")
        assert unmatched.get("inserted") == 1 and unmatched.get("matched") == 0 and unmatched.get("auto_tickets") == 0, unmatched
        results["checks"].append("unmatched missed call did not auto-open a ticket")

        # Disabled setting: matchable customer with no active ticket must not be ticketed.
        disabled_phone = no_ticket_customer["test_phone"]
        disabled_ext = f"{EXT_PREFIX}{uuid.uuid4().hex}-disabled"
        disabled_before = db.tickets.count_documents({"tenant_id": tenant_id, "customer_id": no_ticket_customer["id"], "source": "phone_missed_call_auto"})
        assert_status(session.put(f"{API}/crm/phone/settings", json={"enabled": False}, timeout=20), label="disable auto-ticket")
        disabled = sync_call(session, disabled_ext, disabled_phone, "3")
        assert disabled.get("inserted") == 1 and disabled.get("matched") == 1 and disabled.get("auto_tickets") == 0, disabled
        disabled_after = db.tickets.count_documents({"tenant_id": tenant_id, "customer_id": no_ticket_customer["id"], "source": "phone_missed_call_auto"})
        assert disabled_after == disabled_before, f"disabled setting still created ticket: before={disabled_before} after={disabled_after}"
        assert_status(session.put(f"{API}/crm/phone/settings", json={"enabled": True}, timeout=20), label="re-enable auto-ticket")
        results["checks"].append("disabled setting prevented missed-call auto-ticket and API was re-enabled")

        # Non-missed calls do not create tickets for a customer with no active ticket.
        non_missed_before = db.tickets.count_documents({"tenant_id": tenant_id, "customer_id": no_ticket_customer["id"], "source": "phone_missed_call_auto"})
        for call_type in ("1", "2", "5"):
            ext = f"{EXT_PREFIX}{uuid.uuid4().hex}-nonmissed-{call_type}"
            res = sync_call(session, ext, disabled_phone, call_type)
            assert res.get("inserted") == 1 and res.get("matched") == 1 and res.get("auto_tickets") == 0, {"type": call_type, "res": res}
        non_missed_after = db.tickets.count_documents({"tenant_id": tenant_id, "customer_id": no_ticket_customer["id"], "source": "phone_missed_call_auto"})
        assert non_missed_after == non_missed_before, f"non-missed call created ticket: before={non_missed_before} after={non_missed_after}"
        results["checks"].append("incoming/outgoing/rejected known-customer calls did not auto-open tickets")

        results["verdict"] = "fixed"
        results["created_ticket_ids"] = created_ticket_ids
        print(json.dumps(results, indent=2, sort_keys=True))
        return 0
    except Exception as exc:  # noqa: BLE001 - test runner must report exact failure.
        failures.append(f"{type(exc).__name__}: {exc}")
        results["verdict"] = "not_fixed"
        results["failures"] = failures
        print(json.dumps(results, indent=2, sort_keys=True), file=sys.stderr)
        return 1
    finally:
        try:
            tenant_id = (user or {}).get("tenant_id") or env.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
            if created_ticket_ids:
                db.tickets.delete_many({"tenant_id": tenant_id, "id": {"$in": created_ticket_ids}})
            # Safety cleanup for any auto ticket created for the selected no-ticket test customers during this run.
            if touched_customer_ids:
                db.tickets.delete_many(
                    {
                        "tenant_id": tenant_id,
                        "customer_id": {"$in": touched_customer_ids},
                        "source": "phone_missed_call_auto",
                        "created_by": (user or {}).get("id"),
                    }
                )
            db.phone_calls.delete_many({"tenant_id": tenant_id, "external_id": {"$regex": f"^{EXT_PREFIX}"}})
            if user:
                if original_setting_existed and original_setting is not None:
                    db.tenant_settings.update_one(
                        {"tenant_id": tenant_id, "key": "phone_auto_ticket_enabled"},
                        {"$set": original_setting},
                        upsert=True,
                    )
                elif not original_setting_existed:
                    db.tenant_settings.delete_one({"tenant_id": tenant_id, "key": "phone_auto_ticket_enabled"})
        finally:
            client.close()


if __name__ == "__main__":
    raise SystemExit(main())