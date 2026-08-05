"""Iteration 142: CRM Phone sync, matching, normalization, list, summary, manual log, and outcome APIs."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
PREFIX = f"TEST_ITER142_{uuid.uuid4().hex[:10]}"
PASSWORD = "TestIter142@1"
MATCHED_PHONE = "9830107259"
UNMATCHED_PHONE = "9876500142"


@pytest.fixture(scope="module")
def mongo_db():
    client = MongoClient(os.environ["MONGO_URL"])
    yield client[os.environ["DB_NAME"]]
    client.close()


@pytest.fixture(scope="module")
def tenant_context(mongo_db):
    """Create an isolated tenant/admin and customer for deterministic matching."""
    tenant_id = f"{PREFIX}_tenant"
    user_id = f"{PREFIX}_admin"
    customer_id = f"{PREFIX}_customer"
    email = f"{PREFIX.lower()}@example.com"
    now = datetime.now(timezone.utc).isoformat()
    mongo_db.users.insert_one({
        "id": user_id,
        "tenant_id": tenant_id,
        "email": email,
        "name": f"{PREFIX} Admin",
        "role": "admin",
        "status": "active",
        "active": True,
        "two_factor_enabled": False,
        "password_hash": bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt()).decode(),
        "created_at": now,
    })
    mongo_db.customers.insert_one({
        "id": customer_id,
        "tenant_id": tenant_id,
        "name": f"{PREFIX} Matched Customer",
        "phone": f"+91 {MATCHED_PHONE}",
        "phone_normalized": MATCHED_PHONE,
        "customer_code": f"{PREFIX}-C",
        "status": "active",
        "created_at": now,
    })
    login = requests.post(
        f"{API}/auth/login", json={"email": email, "password": PASSWORD}, timeout=30,
    )
    assert login.status_code == 200, login.text
    data = login.json()
    assert data["user"]["tenant_id"] == tenant_id
    assert data["user"]["role"] == "admin"
    assert isinstance(data["access_token"], str) and data["access_token"]
    yield {
        "tenant_id": tenant_id,
        "user_id": user_id,
        "customer_id": customer_id,
        "customer_name": f"{PREFIX} Matched Customer",
        "customer_code": f"{PREFIX}-C",
        "token": data["access_token"],
    }
    for collection in ("phone_calls", "audit_logs", "login_otps", "emails", "login_attempts"):
        mongo_db[collection].delete_many({"tenant_id": tenant_id})
    mongo_db.customers.delete_many({"tenant_id": tenant_id})
    mongo_db.users.delete_many({"tenant_id": tenant_id})


@pytest.fixture(scope="module")
def api_client(tenant_context):
    session = requests.Session()
    session.headers.update({
        "Authorization": f"Bearer {tenant_context['token']}",
        "Content-Type": "application/json",
    })
    yield session
    session.close()


@pytest.fixture(scope="module")
def synced_calls(api_client, tenant_context):
    """Sync mixed calls, verify idempotent re-post, then add a matched call."""
    now = datetime.now(timezone.utc)
    calls = [
        {
            "external_id": f"{PREFIX}-mixed-in",
            "number": UNMATCHED_PHONE,
            "type": "incoming",
            "started_at": (now - timedelta(minutes=3)).isoformat(),
            "duration_sec": 65,
        },
        {
            "external_id": f"{PREFIX}-mixed-out",
            "number": "9876500242",
            "type": "outgoing",
            "started_at": (now - timedelta(minutes=2)).isoformat(),
            "duration_sec": 20,
        },
        {
            "external_id": f"{PREFIX}-mixed-missed",
            "number": "9876500342",
            "type": "missed",
            "started_at": (now - timedelta(minutes=1)).isoformat(),
            "duration_sec": 0,
        },
    ]
    first = api_client.post(f"{API}/crm/phone/sync", json={"device_id": PREFIX, "calls": calls}, timeout=30)
    assert first.status_code == 200, first.text
    assert first.json() == {"success": True, "inserted": 3, "updated": 0, "matched": 0, "total": 3}

    second = api_client.post(f"{API}/crm/phone/sync", json={"device_id": PREFIX, "calls": calls}, timeout=30)
    assert second.status_code == 200, second.text
    assert second.json()["inserted"] == 0
    assert second.json()["updated"] == 3
    assert second.json()["total"] == 3

    matched_payload = {
        "external_id": f"{PREFIX}-matched",
        "number": f"+91 {MATCHED_PHONE}",
        "type": "outgoing",
        "started_at": now.isoformat(),
        "duration_sec": 45,
    }
    matched = api_client.post(
        f"{API}/crm/phone/sync", json={"device_id": PREFIX, "calls": [matched_payload]}, timeout=30,
    )
    assert matched.status_code == 200, matched.text
    assert matched.json() == {"success": True, "inserted": 1, "updated": 0, "matched": 1, "total": 1}
    rows = api_client.get(f"{API}/crm/phone/calls", params={"number": MATCHED_PHONE}, timeout=30)
    assert rows.status_code == 200, rows.text
    matched_rows = rows.json()
    assert len(matched_rows) == 1
    assert matched_rows[0]["customer_id"] == tenant_context["customer_id"]
    assert matched_rows[0]["customer_name"] == tenant_context["customer_name"]
    assert matched_rows[0]["customer_code"] == tenant_context["customer_code"]
    return {"calls": calls, "matched": matched_rows[0]}


class TestPhoneSyncAndList:
    """Batch idempotency, enrichment, sort order, and list filters."""

    def test_sync_idempotency_and_matched_customer(self, synced_calls):
        assert synced_calls["matched"]["source"] == "companion"
        assert synced_calls["matched"]["phone_normalized"] == MATCHED_PHONE

    def test_calls_sorted_newest_first(self, api_client, synced_calls):
        response = api_client.get(f"{API}/crm/phone/calls", timeout=30)
        assert response.status_code == 200, response.text
        rows = response.json()
        assert isinstance(rows, list) and len(rows) == 4
        timestamps = [row["started_at"] for row in rows]
        assert timestamps == sorted(timestamps, reverse=True)

    def test_type_unmatched_and_normalized_number_filters(self, api_client, synced_calls):
        missed = api_client.get(f"{API}/crm/phone/calls", params={"type": "missed"}, timeout=30)
        assert missed.status_code == 200, missed.text
        assert len(missed.json()) == 1
        assert all(row["type"] == "missed" for row in missed.json())

        unmatched = api_client.get(
            f"{API}/crm/phone/calls", params={"unmatched_only": "true"}, timeout=30,
        )
        assert unmatched.status_code == 200, unmatched.text
        assert len(unmatched.json()) == 3
        assert all(not row.get("customer_id") for row in unmatched.json())

        for variant in (MATCHED_PHONE, f"+91 {MATCHED_PHONE}"):
            by_number = api_client.get(f"{API}/crm/phone/calls", params={"number": variant}, timeout=30)
            assert by_number.status_code == 200, by_number.text
            assert len(by_number.json()) == 1
            assert by_number.json()[0]["phone_normalized"] == MATCHED_PHONE


    def test_sync_rejects_unknown_call_type_instead_of_reporting_it_processed(self, api_client):
        payload = {
            "calls": [{
                "external_id": f"{PREFIX}-invalid-type",
                "number": UNMATCHED_PHONE,
                "type": "not-a-call-type",
                "started_at": datetime.now(timezone.utc).isoformat(),
                "duration_sec": 0,
            }]
        }
        response = api_client.post(f"{API}/crm/phone/sync", json=payload, timeout=30)
        assert response.status_code == 422, (
            "Unknown call types must be rejected; current response misleadingly reports "
            f"the skipped row in total: {response.status_code} {response.text}"
        )


class TestPhoneNormalization:
    """All common Indian phone formats normalize identically and are searchable by every format."""

    def test_variants_normalize_and_search_to_same_rows(self, api_client, synced_calls):
        variants = ["+91 98301 07259", "98301 07259", "09830107259", "9830107259"]
        base = datetime.now(timezone.utc) - timedelta(minutes=10)
        payload = {
            "calls": [
                {
                    "external_id": f"{PREFIX}-norm-{index}",
                    "number": variant,
                    "type": "incoming",
                    "started_at": (base + timedelta(seconds=index)).isoformat(),
                    "duration_sec": 1,
                }
                for index, variant in enumerate(variants)
            ]
        }
        response = api_client.post(f"{API}/crm/phone/sync", json=payload, timeout=30)
        assert response.status_code == 200, response.text
        assert response.json()["inserted"] == 4
        assert response.json()["matched"] == 4
        for variant in variants:
            found = api_client.get(f"{API}/crm/phone/calls", params={"number": variant}, timeout=30)
            assert found.status_code == 200, found.text
            rows = found.json()
            assert len(rows) == 5
            assert all(row["phone_normalized"] == MATCHED_PHONE for row in rows)
            assert {row["external_id"] for row in rows if row.get("external_id")}.issuperset(
                {f"{PREFIX}-norm-{index}" for index in range(4)}
            )


class TestPhoneSummaryManualAndOutcome:
    """Summary invariants, manual customer enrichment, outcome persistence, audit, and 404."""

    def test_seven_day_summary_schema_and_invariants(self, api_client, synced_calls):
        response = api_client.get(f"{API}/crm/phone/summary", params={"days": 7}, timeout=30)
        assert response.status_code == 200, response.text
        data = response.json()
        expected = {
            "days", "total", "total_period", "incoming", "outgoing", "attended", "missed",
            "rejected", "called_back", "pending_callback", "unmatched",
        }
        assert set(data) == expected
        assert data["days"] == 7
        assert all(isinstance(data[key], int) for key in expected)
        assert data["incoming"] + data["outgoing"] + data["missed"] + data["rejected"] <= data["total_period"]
        assert data["attended"] <= data["incoming"]
        assert data["total"] >= data["total_period"] >= 4

    def test_manual_log_matches_customer_and_persists(self, api_client, tenant_context):
        payload = {
            "number": "09830107259",
            "type": "outgoing",
            "duration_sec": 12,
            "outcome": "attended",
            "notes": f"{PREFIX} manual note",
        }
        response = api_client.post(f"{API}/crm/phone/log", json=payload, timeout=30)
        assert response.status_code == 200, response.text
        row = response.json()
        assert row["source"] == "manual"
        assert row["phone_normalized"] == MATCHED_PHONE
        assert row["customer_id"] == tenant_context["customer_id"]
        assert row["customer_name"] == tenant_context["customer_name"]
        assert row["customer_code"] == tenant_context["customer_code"]
        assert row["notes"] == payload["notes"]
        found = api_client.get(f"{API}/crm/phone/calls", params={"number": MATCHED_PHONE}, timeout=30)
        assert any(item.get("id") == row["id"] and item["source"] == "manual" for item in found.json())

    def test_patch_by_dedup_key_persists_and_audits(self, api_client, mongo_db, tenant_context, synced_calls):
        dedup_key = synced_calls["matched"]["dedup_key"]
        payload = {"outcome": "callback_needed", "notes": f"{PREFIX} callback requested"}
        response = api_client.patch(
            f"{API}/crm/phone/calls/{dedup_key}", json=payload, timeout=30,
        )
        assert response.status_code == 200, response.text
        assert response.json() == {"success": True}
        found = api_client.get(f"{API}/crm/phone/calls", params={"number": MATCHED_PHONE}, timeout=30)
        updated = next(row for row in found.json() if row["dedup_key"] == dedup_key)
        assert updated["outcome"] == payload["outcome"]
        assert updated["notes"] == payload["notes"]
        audit = mongo_db.audit_logs.find_one({
            "tenant_id": tenant_context["tenant_id"],
            "action": "crm.phone.outcome",
            "target": dedup_key,
        })
        assert audit is not None

    def test_patch_unknown_call_is_404(self, api_client):
        response = api_client.patch(
            f"{API}/crm/phone/calls/{PREFIX}-does-not-exist",
            json={"outcome": "resolved", "notes": None},
            timeout=30,
        )
        assert response.status_code == 404
        assert response.json()["detail"] == "Call not found"
