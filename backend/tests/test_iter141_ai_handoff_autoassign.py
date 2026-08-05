"""Iteration 141: AI handoff queue, coverage analytics, and skill auto-assign APIs."""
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
PREFIX = f"TEST_ITER141_{uuid.uuid4().hex[:10]}"
PASSWORD = "TestIter141@1"


@pytest.fixture(scope="module")
def mongo_db():
    client = MongoClient(os.environ["MONGO_URL"])
    yield client[os.environ["DB_NAME"]]
    client.close()


@pytest.fixture(scope="module")
def tenant_context(mongo_db):
    """Create an isolated tenant/admin so counts and assignment scores are deterministic."""
    tenant_id = f"{PREFIX}_tenant"
    user_id = f"{PREFIX}_admin"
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
        "skills": ["billing", "delivery"],
        "password_hash": bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt()).decode(),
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
    yield {"tenant_id": tenant_id, "user_id": user_id, "email": email, "token": data["access_token"]}

    conversation_ids = [row["id"] for row in mongo_db.chat_conversations.find(
        {"tenant_id": tenant_id}, {"_id": 0, "id": 1},
    )]
    mongo_db.chat_messages.delete_many({
        "$or": [{"tenant_id": tenant_id}, {"conversation_id": {"$in": conversation_ids}}]
    })
    for collection in (
        "chat_conversations", "customers", "tickets", "tenant_settings",
        "audit_logs", "login_otps", "emails", "login_attempts",
    ):
        mongo_db[collection].delete_many({"tenant_id": tenant_id})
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
def handoff_seed(mongo_db, tenant_context):
    tid = tenant_context["tenant_id"]
    now = datetime.now(timezone.utc).isoformat()
    customer_ids = [f"{PREFIX}_customer_reactivate", f"{PREFIX}_customer_dismiss"]
    conversation_ids = [f"{PREFIX}_conv_reactivate", f"{PREFIX}_conv_dismiss"]
    mongo_db.customers.insert_many([
        {
            "id": customer_ids[0], "tenant_id": tid, "name": f"{PREFIX} Reactivate",
            "phone": "9000000141", "customer_code": "ITER141-R", "service_status": "inactive",
            "security_flag_reason": "sensitive_data", "created_at": now,
        },
        {
            "id": customer_ids[1], "tenant_id": tid, "name": f"{PREFIX} Dismiss",
            "phone": "9000000142", "customer_code": "ITER141-D", "service_status": "inactive",
            "security_flag_reason": "hack_attempt", "created_at": now,
        },
    ])
    mongo_db.chat_conversations.insert_many([
        {
            "id": conversation_ids[0], "tenant_id": tid, "customer_id": customer_ids[0],
            "customer_name": "stale name", "customer_phone": "stale phone",
            "safety_flag": True, "safety_reason": "sensitive_data", "safety_matched": "123456",
            "safety_flagged_at": now, "status": "pending",
        },
        {
            "id": conversation_ids[1], "tenant_id": tid, "customer_id": customer_ids[1],
            "safety_flag": True, "safety_reason": "hack_attempt", "safety_matched": "sql injection",
            "safety_flagged_at": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
            "status": "pending",
        },
        {
            "id": f"{PREFIX}_conv_cleared", "tenant_id": tid, "customer_id": customer_ids[0],
            "safety_flag": False, "safety_reason": "spam", "status": "open",
        },
    ])
    mongo_db.chat_messages.insert_many([
        {
            "id": f"{PREFIX}_old_msg", "tenant_id": tid, "conversation_id": conversation_ids[0],
            "sender": "customer", "text": "old harmless text",
            "created_at": (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(),
        },
        {
            "id": f"{PREFIX}_offending_reactivate", "tenant_id": tid,
            "conversation_id": conversation_ids[0], "sender": "customer",
            "text": "my verification code is 123456", "created_at": now,
        },
        {
            "id": f"{PREFIX}_offending_dismiss", "tenant_id": tid,
            "conversation_id": conversation_ids[1], "sender": "customer",
            "text": "try sql injection now", "created_at": now,
        },
    ])
    return {
        "reactivate_cid": conversation_ids[0], "dismiss_cid": conversation_ids[1],
        "reactivate_customer": customer_ids[0], "dismiss_customer": customer_ids[1],
    }


class TestHandoffQueue:
    """List/count enrichment plus reactivate and dismiss persistence/audits."""

    def test_list_and_count_only_flagged_with_latest_offending_message(self, api_client, handoff_seed):
        listed = api_client.get(f"{API}/crm/handoff-queue", timeout=30)
        assert listed.status_code == 200, listed.text
        rows = listed.json()
        assert isinstance(rows, list) and len(rows) == 2
        by_id = {row["conversation_id"]: row for row in rows}
        assert set(by_id) == {handoff_seed["reactivate_cid"], handoff_seed["dismiss_cid"]}
        row = by_id[handoff_seed["reactivate_cid"]]
        assert row["customer_name"] == f"{PREFIX} Reactivate"
        assert row["customer_phone"] == "9000000141"
        assert row["customer_code"] == "ITER141-R"
        assert row["safety_reason"] == "sensitive_data"
        assert row["safety_matched"] == "123456"
        assert row["offending_message"]["text"] == "my verification code is 123456"
        assert isinstance(row["offending_message"]["created_at"], str)
        count = api_client.get(f"{API}/crm/handoff-queue/count", timeout=30)
        assert count.status_code == 200, count.text
        assert count.json() == {"count": 2}

    def test_reactivate_clears_queue_and_reactivates_customer(self, api_client, mongo_db, tenant_context, handoff_seed):
        cid = handoff_seed["reactivate_cid"]
        response = api_client.post(f"{API}/crm/handoff-queue/{cid}/reactivate", timeout=30)
        assert response.status_code == 200, response.text
        assert response.json() == {"success": True}
        conv = mongo_db.chat_conversations.find_one({"id": cid}, {"_id": 0})
        assert conv["safety_flag"] is False and conv["status"] == "open"
        assert conv["safety_cleared_by"] == tenant_context["user_id"]
        customer = mongo_db.customers.find_one({"id": handoff_seed["reactivate_customer"]}, {"_id": 0})
        assert customer["service_status"] == "active"
        assert customer["security_flag_reason"] is None
        assert mongo_db.audit_logs.find_one({
            "tenant_id": tenant_context["tenant_id"], "action": "chat.handoff.reactivate", "target": cid,
        })
        listed = api_client.get(f"{API}/crm/handoff-queue", timeout=30).json()
        assert cid not in {row["conversation_id"] for row in listed}

    def test_dismiss_preserves_customer_status_and_second_dismiss_is_404(self, api_client, mongo_db, tenant_context, handoff_seed):
        cid = handoff_seed["dismiss_cid"]
        before = mongo_db.customers.find_one({"id": handoff_seed["dismiss_customer"]}, {"_id": 0})
        response = api_client.post(f"{API}/crm/handoff-queue/{cid}/dismiss", timeout=30)
        assert response.status_code == 200, response.text
        assert response.json() == {"success": True}
        after = mongo_db.customers.find_one({"id": handoff_seed["dismiss_customer"]}, {"_id": 0})
        assert after["service_status"] == before["service_status"] == "inactive"
        assert after["security_flag_reason"] == before["security_flag_reason"] == "hack_attempt"
        conv = mongo_db.chat_conversations.find_one({"id": cid}, {"_id": 0})
        assert conv["safety_flag"] is False
        assert mongo_db.audit_logs.find_one({
            "tenant_id": tenant_context["tenant_id"], "action": "chat.handoff.dismiss", "target": cid,
        })
        again = api_client.post(f"{API}/crm/handoff-queue/{cid}/dismiss", timeout=30)
        assert again.status_code == 404
        assert "already cleared" in again.json()["detail"]
        assert api_client.get(f"{API}/crm/handoff-queue/count", timeout=30).json() == {"count": 0}


class TestAICoverage:
    """Exact totals, rate formula, day range clamping, and continuous zero-filled series."""

    def test_seven_day_coverage_totals_rate_and_series(self, api_client, mongo_db, tenant_context):
        tid = tenant_context["tenant_id"]
        today = datetime.now(timezone.utc).date()
        docs = [
            {"id": f"{PREFIX}_cov_customer", "tenant_id": tid, "sender": "customer", "kind": "message",
             "created_at": datetime.now(timezone.utc).isoformat()},
            {"id": f"{PREFIX}_cov_ai_1", "tenant_id": tid, "sender": "bot", "kind": "auto_ai:normal",
             "created_at": datetime.now(timezone.utc).isoformat()},
            {"id": f"{PREFIX}_cov_ai_2", "tenant_id": tid, "sender": "staff", "kind": "auto_ai:investigate",
             "created_at": (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()},
            {"id": f"{PREFIX}_cov_staff", "tenant_id": tid, "sender": "staff", "kind": "message",
             "created_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()},
            {"id": f"{PREFIX}_cov_bot", "tenant_id": tid, "sender": "bot", "kind": "rule",
             "created_at": datetime.now(timezone.utc).isoformat()},
            {"id": f"{PREFIX}_cov_old", "tenant_id": tid, "sender": "staff", "kind": "message",
             "created_at": (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()},
        ]
        mongo_db.chat_messages.insert_many(docs)
        response = api_client.get(f"{API}/analytics/ai-coverage", params={"days": 7}, timeout=30)
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["days"] == 7
        assert data["total_customer_msgs"] == 4
        assert data["ai_replies"] == 2
        assert data["staff_replies"] == 1
        assert data["bot_replies"] == 1
        assert data["resolution_rate"] == 66.7
        assert isinstance(data["series"], list) and len(data["series"]) == 7
        expected_days = [(today - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
        assert [row["day"] for row in data["series"]] == expected_days
        assert all(set(row) == {"day", "ai", "staff", "customer"} for row in data["series"])
        zero_day = (today - timedelta(days=6)).isoformat()
        assert next(row for row in data["series"] if row["day"] == zero_day) == {
            "day": zero_day, "ai": 0, "staff": 0, "customer": 0,
        }

    @pytest.mark.parametrize("requested,expected", [(0, 1), (200, 90)])
    def test_days_is_clamped_and_series_matches(self, api_client, requested, expected):
        response = api_client.get(f"{API}/analytics/ai-coverage", params={"days": requested}, timeout=30)
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["days"] == expected
        assert len(data["series"]) == expected
    def test_totals_match_visible_series_window_at_oldest_boundary(self, api_client, mongo_db, tenant_context):
        """A message counted in totals must belong to one of the returned daily buckets."""
        timestamp = datetime.now(timezone.utc) - timedelta(days=7) + timedelta(minutes=5)
        mongo_db.chat_messages.insert_one({
            "id": f"{PREFIX}_cov_boundary", "tenant_id": tenant_context["tenant_id"],
            "sender": "customer", "kind": "message", "created_at": timestamp.isoformat(),
        })
        response = api_client.get(f"{API}/analytics/ai-coverage", params={"days": 7}, timeout=30)
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["total_customer_msgs"] == sum(row["customer"] for row in data["series"])
        assert data["ai_replies"] == sum(row["ai"] for row in data["series"])
        assert data["staff_replies"] == sum(row["staff"] for row in data["series"])


class TestSkillAutoAssign:
    """Skills normalization, scoring, assignment persistence/activity, settings, and create hook."""

    def test_default_setting_false_and_toggle_roundtrip(self, api_client):
        initial = api_client.get(f"{API}/crm-auto-assign-settings", timeout=30)
        assert initial.status_code == 200, initial.text
        assert initial.json()["enabled"] is False
        enabled = api_client.put(f"{API}/crm-auto-assign-settings", json={"enabled": True}, timeout=30)
        assert enabled.status_code == 200 and enabled.json() == {"success": True, "enabled": True}
        assert api_client.get(f"{API}/crm-auto-assign-settings", timeout=30).json()["enabled"] is True
        disabled = api_client.put(f"{API}/crm-auto-assign-settings", json={"enabled": False}, timeout=30)
        assert disabled.status_code == 200 and disabled.json() == {"success": True, "enabled": False}
        assert api_client.get(f"{API}/crm-auto-assign-settings", timeout=30).json()["enabled"] is False

    def test_skills_are_lowercase_trimmed_deduped_and_persisted(self, api_client, mongo_db, tenant_context):
        response = api_client.put(
            f"{API}/office-staff/{tenant_context['user_id']}/skills",
            json={"skills": [" Billing ", "delivery", "BILLING", "", "  "]}, timeout=30,
        )
        assert response.status_code == 200, response.text
        assert response.json()["success"] is True
        assert set(response.json()["skills"]) == {"billing", "delivery"}
        stored = mongo_db.users.find_one({"id": tenant_context["user_id"]}, {"_id": 0, "skills": 1})
        assert set(stored["skills"]) == {"billing", "delivery"}

    def test_auto_assign_scores_two_skill_hits_and_persists_activity(self, api_client, mongo_db, tenant_context):
        tid = tenant_context["tenant_id"]
        ticket_id = f"{PREFIX}_direct_ticket"
        mongo_db.tickets.insert_one({
            "id": ticket_id, "tenant_id": tid, "ticket_no": f"{PREFIX}-DIRECT",
            "customer_name": f"{PREFIX} Customer", "issue": "Need help",
            "category": "billing", "tags": ["delivery"], "status": "open",
            "assigned_to": [], "assigned_to_names": [], "activity_log": [],
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        response = api_client.post(f"{API}/crm/tickets/{ticket_id}/auto-assign", timeout=30)
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["success"] is True
        pick = data["assigned_to"]
        assert pick["id"] == tenant_context["user_id"]
        assert pick["name"] == f"{PREFIX} Admin"
        assert pick["score"] >= 20
        assert set(pick["skills"]) == {"billing", "delivery"}
        assert pick["workload"] == 0
        stored = mongo_db.tickets.find_one({"id": ticket_id}, {"_id": 0})
        assert stored["assigned_to"] == [pick["id"]]
        assert stored["assigned_to_names"] == [pick["name"]]
        assert stored["auto_assigned"] is True
        assert stored["auto_assign_score"] == pick["score"]
        assert stored["activity_log"][-1]["kind"] == "auto_assign"

    def test_auto_assign_missing_ticket_is_404(self, api_client):
        response = api_client.post(f"{API}/crm/tickets/{PREFIX}_missing/auto-assign", timeout=30)
        assert response.status_code == 404
        assert response.json()["detail"] == "Ticket not found"

    def test_ticket_create_stays_unassigned_when_disabled(self, api_client, mongo_db):
        api_client.put(f"{API}/crm-auto-assign-settings", json={"enabled": False}, timeout=30)
        payload = {
            "customer_name": f"{PREFIX} Disabled Customer", "issue": "billing delivery request",
            "priority": "medium", "status": "open", "source": "call", "mood": "normal",
            "assigned_to": [], "tags": ["billing", "delivery"],
        }
        response = api_client.post(f"{API}/tickets", json=payload, timeout=60)
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["assigned_to"] == [] and data["assigned_to_names"] == []
        assert data.get("auto_assigned") is not True
        stored = mongo_db.tickets.find_one({"id": data["id"]}, {"_id": 0})
        assert stored["assigned_to"] == [] and stored.get("auto_assigned") is not True

    def test_ticket_create_is_auto_assigned_when_enabled(self, api_client, mongo_db, tenant_context):
        api_client.put(f"{API}/crm-auto-assign-settings", json={"enabled": True}, timeout=30)
        payload = {
            "customer_name": f"{PREFIX} Enabled Customer", "issue": "billing delivery request",
            "priority": "medium", "status": "open", "source": "call", "mood": "normal",
            "assigned_to": [], "tags": ["billing", "delivery"],
        }
        response = api_client.post(f"{API}/tickets", json=payload, timeout=60)
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["assigned_to"] == [tenant_context["user_id"]]
        assert data["assigned_to_names"] == [f"{PREFIX} Admin"]
        assert data["auto_assigned"] is True
        assert isinstance(data["auto_assign_score"], int)
        stored = mongo_db.tickets.find_one({"id": data["id"]}, {"_id": 0})
        assert stored["auto_assigned"] is True
        assert any(entry.get("kind") == "auto_assign" for entry in stored["activity_log"])

    def test_no_active_candidate_returns_400(self, api_client, mongo_db, tenant_context):
        ticket_id = f"{PREFIX}_no_candidate_ticket"
        mongo_db.tickets.insert_one({
            "id": ticket_id, "tenant_id": tenant_context["tenant_id"], "status": "open",
            "issue": "No candidate", "assigned_to": [], "created_at": datetime.now(timezone.utc).isoformat(),
        })
        mongo_db.users.update_one({"id": tenant_context["user_id"]}, {"$set": {"status": "inactive"}})
        try:
            response = api_client.post(f"{API}/crm/tickets/{ticket_id}/auto-assign", timeout=30)
            assert response.status_code == 400, response.text
            assert response.json()["detail"] == "No candidate agents in this tenant"
        finally:
            mongo_db.users.update_one({"id": tenant_context["user_id"]}, {"$set": {"status": "active"}})
