#!/usr/bin/env python3
"""Focused iter141 bug verification: AI coverage calendar-boundary totals.

Creates an isolated tenant/admin and chat_messages spanning the visible 7
calendar buckets plus the omitted partial 8th day, calls the real API, and
asserts totals exactly match the sum of the returned series.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timedelta, timezone, time
from pathlib import Path

import jwt
import requests
from dotenv import load_dotenv
from pymongo import MongoClient


ROOT = Path("/app")
BACKEND_ENV = ROOT / "backend" / ".env"
FIXTURE_PATH = ROOT / "test_reports" / "iter141_bug_fixture.json"
TENANT_ID = "tenant_iter141_bug_verification"
USER_ID = "user_iter141_bug_verification"
USER_EMAIL = "iter141-bug-verifier@example.test"


def load_config() -> dict:
    load_dotenv(BACKEND_ENV)
    return {
        "mongo_url": os.environ["MONGO_URL"].strip('"'),
        "db_name": os.environ["DB_NAME"].strip('"'),
        "jwt_secret": os.environ["JWT_SECRET"].strip('"'),
        "api_base": os.environ.get("ITER141_API_BASE", "http://localhost:8001/api").rstrip("/"),
    }


def token_for(secret: str) -> str:
    payload = {
        "sub": USER_ID,
        "email": USER_EMAIL,
        "role": "superadmin",
        "tenant_id": TENANT_ID,
        "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(hours=12),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def cleanup(db) -> None:
    db.chat_messages.delete_many({"tenant_id": TENANT_ID})
    db.users.delete_many({"tenant_id": TENANT_ID})
    db.audit_logs.delete_many({"tenant_id": TENANT_ID})


def seed(db) -> dict:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    today = now.date()
    start_day = today - timedelta(days=6)
    omitted_day = today - timedelta(days=7)

    db.users.insert_one({
        "id": USER_ID,
        "tenant_id": TENANT_ID,
        "email": USER_EMAIL,
        "name": "Iter141 Bug Verifier",
        "role": "superadmin",
        "status": "active",
        "password_hash": "not-used-for-bearer-token-test",
        "created_at": now.isoformat(),
        "updated_at": now.isoformat(),
    })

    # Omitted partial 8th day: these are the records the old rolling
    # now-minus-7-days boundary could count in totals but could never show in
    # the 7 calendar-day series.
    old_boundary_candidate = now - timedelta(days=7) + timedelta(minutes=5)
    if old_boundary_candidate.date() == omitted_day:
        omitted_dt = old_boundary_candidate
    else:
        omitted_dt = datetime.combine(omitted_day, time(12, 0), tzinfo=timezone.utc)

    docs = [
        # Visible bucket 1 (earliest returned calendar day).
        {"id": "iter141-visible-customer-start", "tenant_id": TENANT_ID, "conversation_id": "iter141", "sender": "customer", "kind": "inbound", "text": "visible start customer", "created_at": datetime.combine(start_day, time(1, 0), tzinfo=timezone.utc).isoformat()},
        # Visible bucket around yesterday.
        {"id": "iter141-visible-ai", "tenant_id": TENANT_ID, "conversation_id": "iter141", "sender": "bot", "kind": "auto_ai_reply", "text": "visible ai", "created_at": datetime.combine(today - timedelta(days=1), time(2, 0), tzinfo=timezone.utc).isoformat()},
        {"id": "iter141-visible-staff-yday", "tenant_id": TENANT_ID, "conversation_id": "iter141", "sender": "staff", "kind": "manual_reply", "text": "visible staff yday", "created_at": datetime.combine(today - timedelta(days=1), time(3, 0), tzinfo=timezone.utc).isoformat()},
        # Visible bucket today.
        {"id": "iter141-visible-customer-today", "tenant_id": TENANT_ID, "conversation_id": "iter141", "sender": "customer", "kind": "inbound", "text": "visible today customer", "created_at": now.isoformat()},
        {"id": "iter141-visible-staff-today", "tenant_id": TENANT_ID, "conversation_id": "iter141", "sender": "staff", "kind": "manual_reply", "text": "visible staff today", "created_at": now.isoformat()},
        # Omitted partial 8th day records; fixed endpoint must exclude them.
        {"id": "iter141-omitted-customer", "tenant_id": TENANT_ID, "conversation_id": "iter141", "sender": "customer", "kind": "inbound", "text": "omitted customer", "created_at": omitted_dt.isoformat()},
        {"id": "iter141-omitted-ai", "tenant_id": TENANT_ID, "conversation_id": "iter141", "sender": "bot", "kind": "auto_ai_reply", "text": "omitted ai", "created_at": omitted_dt.isoformat()},
        {"id": "iter141-omitted-staff", "tenant_id": TENANT_ID, "conversation_id": "iter141", "sender": "staff", "kind": "manual_reply", "text": "omitted staff", "created_at": omitted_dt.isoformat()},
    ]
    db.chat_messages.insert_many(docs)
    return {
        "today": today.isoformat(),
        "start_day": start_day.isoformat(),
        "omitted_day": omitted_day.isoformat(),
        "omitted_dt": omitted_dt.isoformat(),
        "expected": {"customer": 2, "ai": 1, "staff": 2},
    }


def call_and_assert(api_base: str, token: str, seeded: dict) -> dict:
    resp = requests.get(
        f"{api_base}/analytics/ai-coverage?days=7",
        headers={"Authorization": f"Bearer {token}"},
        timeout=20,
    )
    result = {
        "status_code": resp.status_code,
        "api_base": api_base,
        "seeded": seeded,
    }
    resp.raise_for_status()
    data = resp.json()
    series = data.get("series") or []
    sums = {
        "customer": sum(int(d.get("customer") or 0) for d in series),
        "ai": sum(int(d.get("ai") or 0) for d in series),
        "staff": sum(int(d.get("staff") or 0) for d in series),
    }
    totals = {
        "customer": int(data.get("total_customer_msgs") or 0),
        "ai": int(data.get("ai_replies") or 0),
        "staff": int(data.get("staff_replies") or 0),
    }
    result.update({
        "response": data,
        "series_sums": sums,
        "totals": totals,
        "series_days": [d.get("day") for d in series],
        "passed": False,
    })
    expected_days = [(datetime.fromisoformat(seeded["start_day"]).date() + timedelta(days=i)).isoformat() for i in range(7)]
    errors = []
    if len(series) != 7:
        errors.append(f"expected 7 series buckets, got {len(series)}")
    if result["series_days"] != expected_days:
        errors.append(f"series days mismatch: expected {expected_days}, got {result['series_days']}")
    for key in ("customer", "ai", "staff"):
        if sums[key] != totals[key]:
            errors.append(f"{key} total {totals[key]} != series sum {sums[key]}")
        if totals[key] != seeded["expected"][key]:
            errors.append(f"{key} total expected {seeded['expected'][key]} after excluding omitted day, got {totals[key]}")
    if seeded["omitted_day"] in result["series_days"]:
        errors.append("omitted partial 8th day is present in visible series")
    result["errors"] = errors
    result["passed"] = not errors
    if errors:
        raise AssertionError("; ".join(errors))
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cleanup", action="store_true", help="remove iter141 verification fixtures and exit")
    args = parser.parse_args()

    cfg = load_config()
    client = MongoClient(cfg["mongo_url"])
    db = client[cfg["db_name"]]
    if args.cleanup:
        cleanup(db)
        if FIXTURE_PATH.exists():
            FIXTURE_PATH.unlink()
        print(json.dumps({"cleanup": True, "tenant_id": TENANT_ID}, indent=2))
        return 0

    cleanup(db)
    seeded = seed(db)
    token = token_for(cfg["jwt_secret"])
    result = call_and_assert(cfg["api_base"], token, seeded)
    fixture = {
        "tenant_id": TENANT_ID,
        "user_id": USER_ID,
        "user_email": USER_EMAIL,
        "token": token,
        "api_base": cfg["api_base"],
        "backend_result": result,
    }
    FIXTURE_PATH.write_text(json.dumps(fixture, indent=2), encoding="utf-8")
    printable = {k: v for k, v in result.items() if k != "response"}
    print(json.dumps(printable, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())