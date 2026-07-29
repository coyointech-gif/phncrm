"""Iteration 133 grievance AI auto-triage API and persistence tests."""
from __future__ import annotations

import os
import time
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"


def _token(user: dict) -> str:
    payload = {
        "sub": user["id"],
        "email": user.get("email", ""),
        "role": user["role"],
        "tenant_id": user["tenant_id"],
        "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(hours=2),
    }
    return jwt.encode(payload, os.environ["JWT_SECRET"], algorithm="HS256")


def _customer_token(customer: dict) -> str:
    payload = {
        "sub": customer["id"],
        "phone": customer["phone"],
        "tenant_id": customer["tenant_id"],
        "type": "customer",
        "exp": datetime.now(timezone.utc) + timedelta(hours=2),
    }
    return jwt.encode(payload, os.environ["JWT_SECRET"], algorithm="HS256")


def _wait_for_reply(headers: dict, ticket_id: str, predicate, timeout: float = 12) -> list[dict]:
    deadline = time.time() + timeout
    latest: list[dict] = []
    while time.time() < deadline:
        response = requests.get(
            f"{API}/tickets/{ticket_id}/replies", headers=headers, timeout=20,
        )
        assert response.status_code == 200, response.text
        latest = response.json()
        if any(predicate(row) for row in latest):
            return latest
        time.sleep(0.5)
    return latest


def _wait_for_analysis(headers: dict, ticket_id: str, timeout: float = 45) -> dict:
    deadline = time.time() + timeout
    latest: dict = {}
    while time.time() < deadline:
        response = requests.get(
            f"{API}/tickets/{ticket_id}/ai-analysis", headers=headers, timeout=20,
        )
        assert response.status_code == 200, response.text
        latest = response.json()
        if latest.get("status") in {"ready", "failed"}:
            return latest
        time.sleep(2)
    return latest


@pytest.fixture(scope="module")
def mongo_db():
    client = MongoClient(os.environ["MONGO_URL"])
    yield client[os.environ["DB_NAME"]]
    client.close()


@pytest.fixture(scope="module")
def iter133(mongo_db):
    """Seed an isolated tenant so template precedence and fallback are deterministic."""
    run = uuid.uuid4().hex[:10]
    tenant_id = f"TEST_iter133_tenant_{run}"
    prefix = f"TEST_iter133_{run}"
    users = {
        "admin": {
            "id": f"{prefix}_admin", "tenant_id": tenant_id,
            "email": f"{prefix}_admin@example.test", "name": "TEST Iter133 Admin",
            "role": "admin", "status": "active", "active": True,
        },
        "superadmin": {
            "id": f"{prefix}_super", "tenant_id": tenant_id,
            "email": f"{prefix}_super@example.test", "name": "TEST Iter133 Super",
            "role": "superadmin", "status": "active", "active": True,
        },
        "office": {
            "id": f"{prefix}_office", "tenant_id": tenant_id,
            "email": f"{prefix}_office@example.test", "name": "TEST Iter133 Office",
            "role": "office", "status": "active", "active": True,
        },
        "manager": {
            "id": f"{prefix}_manager", "tenant_id": tenant_id,
            "email": f"{prefix}_manager@example.test", "name": "TEST Iter133 Manager",
            "role": "manager", "status": "active", "active": True,
        },
    }
    customer = {
        "id": f"{prefix}_customer", "tenant_id": tenant_id,
        "name": "TEST Iter133 Customer", "phone": f"88{run[:8]}",
        "email": f"{prefix}_customer@example.test", "status": "active",
        "customer_code": f"T133{run[:5]}", "created_at": datetime.now(timezone.utc).isoformat(),
    }
    mongo_db.users.insert_many(list(users.values()))
    mongo_db.customers.insert_one(customer)
    state = {
        "run": run, "prefix": prefix, "tenant_id": tenant_id,
        "users": users, "customer": customer,
        "headers": {
            role: {"Authorization": f"Bearer {_token(user)}"}
            for role, user in users.items()
        },
        "customer_headers": {"Authorization": f"Bearer {_customer_token(customer)}"},
        "tickets": {},
    }
    yield state

    ticket_ids = [r["id"] for r in mongo_db.tickets.find(
        {"tenant_id": tenant_id}, {"_id": 0, "id": 1},
    )]
    mongo_db.audit_logs.delete_many({"tenant_id": tenant_id})
    mongo_db.ticket_ai_analysis.delete_many({"tenant_id": tenant_id})
    mongo_db.ticket_replies.delete_many({"tenant_id": tenant_id})
    mongo_db.tickets.delete_many({"tenant_id": tenant_id})
    mongo_db.ticket_sequence.delete_many({"tenant_id": tenant_id})
    mongo_db.reply_templates.delete_many({"tenant_id": tenant_id})
    mongo_db.tenant_settings.delete_many({"tenant_id": tenant_id})
    mongo_db.customers.delete_many({"tenant_id": tenant_id})
    mongo_db.users.delete_many({"tenant_id": tenant_id})
    assert not ticket_ids or mongo_db.ticket_replies.count_documents(
        {"ticket_id": {"$in": ticket_ids}}
    ) == 0


def _create_admin_ticket(state: dict, suffix: str, **extra) -> dict:
    payload = {
        "customer_name": f"TEST Iter133 Walk-in {suffix}",
        "phone": "9000013133",
        "issue": f"TEST Iter133 grievance {suffix}",
        "priority": "medium", "status": "open", "source": "call",
        "mood": "normal", "assigned_to": [],
        **extra,
    }
    response = requests.post(
        f"{API}/tickets", headers=state["headers"]["admin"], json=payload, timeout=30,
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert isinstance(data["id"], str) and data["ticket_no"].startswith("TKT-")
    state["tickets"][suffix] = data
    return data


class TestAutoAcknowledgement:
    """Hardcoded fallback, auto-ack template, tag precedence, and customer grievance."""

    def test_admin_ticket_hardcoded_fallback_is_first_system_reply(self, iter133):
        ticket = _create_admin_ticket(iter133, "fallback")
        replies = _wait_for_reply(
            iter133["headers"]["admin"], ticket["id"],
            lambda row: row.get("is_auto_ack") is True,
        )
        assert replies, "Auto acknowledgement was not posted within 12 seconds"
        first = replies[0]
        assert first["ticket_id"] == ticket["id"]
        assert first["author_type"] == "system"
        assert first["is_auto_ack"] is True
        assert "we've received your grievance" in first["body"].lower()
        assert ticket["ticket_no"] in first["body"]

    def test_template_create_update_get_persists_auto_ack_flag(self, iter133):
        response = requests.post(
            f"{API}/reply-templates", headers=iter133["headers"]["admin"],
            json={
                "title": "TEST Iter133 Auto Ack",
                "body": "Hello {customer_name}; ack for {ticket_no}",
                "tags": [], "is_auto_ack": True,
            }, timeout=20,
        )
        assert response.status_code == 200, response.text
        template = response.json()
        assert template["is_auto_ack"] is True
        iter133["auto_template"] = template

        updated = requests.put(
            f"{API}/reply-templates/{template['id']}",
            headers=iter133["headers"]["admin"], json={"is_auto_ack": False}, timeout=20,
        )
        assert updated.status_code == 200 and updated.json()["success"] is True
        listed = requests.get(
            f"{API}/reply-templates", headers=iter133["headers"]["admin"], timeout=20,
        )
        row = next(item for item in listed.json() if item["id"] == template["id"])
        assert row["is_auto_ack"] is False

        restored = requests.put(
            f"{API}/reply-templates/{template['id']}",
            headers=iter133["headers"]["admin"], json={"is_auto_ack": True}, timeout=20,
        )
        assert restored.status_code == 200

    def test_admin_ticket_uses_auto_ack_template_and_replaces_tokens(self, iter133):
        ticket = _create_admin_ticket(iter133, "template")
        replies = _wait_for_reply(
            iter133["headers"]["admin"], ticket["id"],
            lambda row: row.get("is_auto_ack") is True,
        )
        ack = next(row for row in replies if row.get("is_auto_ack") is True)
        assert ack["template_id"] == iter133["auto_template"]["id"]
        assert ack["body"] == (
            f"Hello TEST Iter133 Walk-in template; ack for {ticket['ticket_no']}"
        )

    def test_admin_ticket_accepts_tags_and_prefers_matching_template(self, iter133):
        response = requests.post(
            f"{API}/reply-templates", headers=iter133["headers"]["admin"],
            json={
                "title": "TEST Iter133 Billing Tag",
                "body": "Billing-specific {ticket_no} for {customer_name}",
                "tags": ["billing"], "is_auto_ack": False,
            }, timeout=20,
        )
        assert response.status_code == 200, response.text
        iter133["tag_template"] = response.json()
        ticket = _create_admin_ticket(iter133, "admin-tag", tags=["billing", "pickup"])
        assert ticket.get("tags") == ["billing", "pickup"], (
            "POST /tickets did not persist the supplied tags"
        )
        replies = _wait_for_reply(
            iter133["headers"]["admin"], ticket["id"],
            lambda row: row.get("is_auto_ack") is True,
        )
        ack = next(row for row in replies if row.get("is_auto_ack") is True)
        assert ack["template_id"] == iter133["tag_template"]["id"]

    def test_admin_ticket_normalizes_and_caps_tags(self, iter133, mongo_db):
        supplied = [
            "  Billing ", "billing", "PICKUP", "", " x ", "tag3", "tag4",
            "tag5", "tag6", "tag7", "tag8", "tag9", "tag10", "tag11",
        ]
        expected = [
            "billing", "pickup", "x", "tag3", "tag4", "tag5", "tag6",
            "tag7", "tag8", "tag9",
        ]
        ticket = _create_admin_ticket(iter133, "normalized-tags", tags=supplied)
        assert ticket["tags"] == expected
        stored = mongo_db.tickets.find_one(
            {"id": ticket["id"], "tenant_id": iter133["tenant_id"]},
            {"_id": 0, "tags": 1},
        )
        assert stored == {"tags": expected}

    def test_admin_ticket_filters_non_string_tags(self, iter133):
        payload = {
            "customer_name": "TEST Iter133 Walk-in non-string-tags",
            "issue": "TEST Iter133 non-string tag filtering",
            "priority": "medium", "status": "open", "source": "call",
            "mood": "normal", "assigned_to": [],
            "tags": ["billing", 42, None, {"bad": "tag"}, "pickup"],
        }
        response = requests.post(
            f"{API}/tickets", headers=iter133["headers"]["admin"],
            json=payload, timeout=30,
        )
        assert response.status_code == 200, response.text
        ticket = response.json()
        iter133["tickets"]["non-string-tags"] = ticket
        assert ticket["tags"] == ["billing", "pickup"]

    def test_customer_grievance_prefers_matching_tag_template(self, iter133):
        response = requests.post(
            f"{API}/me/grievance", headers=iter133["customer_headers"],
            json={
                "issue": "TEST Iter133 incorrect invoice total",
                "mood": "angry", "tags": ["billing"],
            }, timeout=30,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["success"] is True
        iter133["tickets"]["customer"] = data
        replies = _wait_for_reply(
            iter133["headers"]["admin"], data["id"],
            lambda row: row.get("is_auto_ack") is True,
        )
        ack = next(row for row in replies if row.get("is_auto_ack") is True)
        assert ack["ticket_id"] == data["id"]
        assert ack["author_type"] == "system" and ack["is_auto_ack"] is True
        assert ack["template_id"] == iter133["tag_template"]["id"]
        assert data["ticket_no"] in ack["body"]


class TestAIAnalysisAndReply:
    """Live LLM status, visibility, approval, regeneration, and per-ticket scope."""

    def test_live_triage_reaches_terminal_state_with_expected_ready_shape(self, iter133):
        ticket = iter133["tickets"]["customer"]
        analysis = _wait_for_analysis(iter133["headers"]["admin"], ticket["id"])
        assert analysis.get("status") in {"ready", "failed"}, analysis
        iter133["live_analysis"] = analysis
        if analysis["status"] == "ready":
            assert analysis["ticket_id"] == ticket["id"]
            assert analysis["priority"] in {"low", "medium", "high"}
            assert analysis["sentiment"] in {"angry", "upset", "neutral", "positive"}
            for key in ("tag", "summary", "investigation_report", "suggested_reply", "model", "generated_at"):
                assert isinstance(analysis[key], str) and analysis[key]
            assert analysis["sent_as_reply"] is False
            assert "superadmin_report" not in analysis

    def test_superadmin_report_is_role_filtered_and_analyses_are_ticket_scoped(
        self, iter133, mongo_db
    ):
        first = _create_admin_ticket(iter133, "scope-a")
        second = _create_admin_ticket(iter133, "scope-b")
        iter133["approval_ticket"] = first
        iter133["rbac_ticket"] = second
        # Let each fire-and-forget triage finish before replacing its analysis
        # with deterministic records; otherwise the live task can race the fixture.
        _wait_for_analysis(iter133["headers"]["admin"], first["id"])
        _wait_for_analysis(iter133["headers"]["admin"], second["id"])
        now = datetime.now(timezone.utc).isoformat()
        docs = []
        for ticket, label in ((first, "A"), (second, "B")):
            docs.append({
                "id": f"{iter133['prefix']}_analysis_{label}",
                "ticket_id": ticket["id"], "tenant_id": iter133["tenant_id"],
                "status": "ready", "priority": "medium", "tag": f"scope-{label.lower()}",
                "sentiment": "neutral", "summary": f"Summary {label}",
                "investigation_report": f"Investigation {label}",
                "superadmin_report": f"WHOSE MISTAKE: TEST {label}",
                "suggested_reply": f"Reply for {ticket['ticket_no']} scope {label}",
                "model": "test:fixture", "generated_at": now, "sent_as_reply": False,
            })
        mongo_db.ticket_ai_analysis.delete_many({"ticket_id": {"$in": [first["id"], second["id"]]}})
        mongo_db.ticket_ai_analysis.insert_many(docs)

        admin_a = requests.get(
            f"{API}/tickets/{first['id']}/ai-analysis",
            headers=iter133["headers"]["admin"], timeout=20,
        ).json()
        admin_b = requests.get(
            f"{API}/tickets/{second['id']}/ai-analysis",
            headers=iter133["headers"]["admin"], timeout=20,
        ).json()
        super_a = requests.get(
            f"{API}/tickets/{first['id']}/ai-analysis",
            headers=iter133["headers"]["superadmin"], timeout=20,
        ).json()
        assert admin_a["ticket_id"] == first["id"] and admin_a["summary"] == "Summary A"
        assert admin_b["ticket_id"] == second["id"] and admin_b["summary"] == "Summary B"
        assert "superadmin_report" not in admin_a
        assert super_a["superadmin_report"] == "WHOSE MISTAKE: TEST A"

    def test_approve_null_body_posts_suggestion_and_marks_sent(self, iter133):
        ticket = iter133["approval_ticket"]
        analysis = requests.get(
            f"{API}/tickets/{ticket['id']}/ai-analysis",
            headers=iter133["headers"]["admin"], timeout=20,
        ).json()
        response = requests.post(
            f"{API}/tickets/{ticket['id']}/ai-approve-reply",
            headers=iter133["headers"]["admin"], json={"body": None}, timeout=20,
        )
        assert response.status_code == 200, response.text
        reply = response.json()
        assert reply["ticket_id"] == ticket["id"]
        assert reply["author_type"] == "staff"
        assert reply["body"] == analysis["suggested_reply"]
        refreshed = requests.get(
            f"{API}/tickets/{ticket['id']}/ai-analysis",
            headers=iter133["headers"]["admin"], timeout=20,
        ).json()
        assert refreshed["sent_as_reply"] is True

    def test_non_admin_cannot_approve_ai_reply(self, iter133, mongo_db):
        ticket = iter133["rbac_ticket"]
        forbidden_bodies = []
        for role in ("office", "manager"):
            body = f"TEST {role} must not approve AI reply"
            forbidden_bodies.append(body)
            response = requests.post(
                f"{API}/tickets/{ticket['id']}/ai-approve-reply",
                headers=iter133["headers"][role], json={"body": body}, timeout=20,
            )
            assert response.status_code == 403, (
                f"{role} approved AI reply: {response.status_code} {response.text}"
            )
        analysis = mongo_db.ticket_ai_analysis.find_one(
            {"ticket_id": ticket["id"], "tenant_id": iter133["tenant_id"]},
            {"_id": 0, "sent_as_reply": 1},
        )
        assert analysis["sent_as_reply"] is False
        replies = requests.get(
            f"{API}/tickets/{ticket['id']}/replies",
            headers=iter133["headers"]["admin"], timeout=20,
        )
        assert replies.status_code == 200
        assert not any(row.get("body") in forbidden_bodies for row in replies.json())

    def test_superadmin_can_approve_ai_reply(self, iter133):
        ticket = iter133["rbac_ticket"]
        body = f"TEST superadmin approved {ticket['ticket_no']}"
        response = requests.post(
            f"{API}/tickets/{ticket['id']}/ai-approve-reply",
            headers=iter133["headers"]["superadmin"], json={"body": body}, timeout=20,
        )
        assert response.status_code == 200, response.text
        assert response.json()["body"] == body
        analysis = requests.get(
            f"{API}/tickets/{ticket['id']}/ai-analysis",
            headers=iter133["headers"]["superadmin"], timeout=20,
        ).json()
        assert analysis["sent_as_reply"] is True
        replies = requests.get(
            f"{API}/tickets/{ticket['id']}/replies",
            headers=iter133["headers"]["superadmin"], timeout=20,
        ).json()
        assert any(row["body"] == body for row in replies)

    def test_regenerate_queues_and_sets_pending_before_background_result(self, iter133, mongo_db):
        ticket = iter133["rbac_ticket"]
        response = requests.post(
            f"{API}/tickets/{ticket['id']}/ai-regenerate",
            headers=iter133["headers"]["admin"], timeout=20,
        )
        assert response.status_code == 200, response.text
        assert response.json() == {"success": True, "status": "queued"}
        row = mongo_db.ticket_ai_analysis.find_one(
            {"ticket_id": ticket["id"], "tenant_id": iter133["tenant_id"]}, {"_id": 0},
        )
        assert row["status"] in {"pending", "ready", "failed"}


class TestAISettings:
    """Role-gated setting toggle and automatic AI reply integration."""

    def test_settings_toggle_is_admin_only_and_persists(self, iter133):
        office = requests.put(
            f"{API}/crm-ai-settings", headers=iter133["headers"]["office"],
            json={"enabled": True}, timeout=20,
        )
        assert office.status_code == 403, office.text
        enabled = requests.put(
            f"{API}/crm-ai-settings", headers=iter133["headers"]["admin"],
            json={"enabled": True}, timeout=20,
        )
        assert enabled.status_code == 200 and enabled.json()["enabled"] is True
        fetched = requests.get(
            f"{API}/crm-ai-settings", headers=iter133["headers"]["admin"], timeout=20,
        )
        assert fetched.status_code == 200
        assert fetched.json()["auto_reply_enabled"] is True

    def test_edited_approval_posts_exact_edited_text(self, iter133, mongo_db):
        ticket = _create_admin_ticket(iter133, "edited-approval")
        _wait_for_analysis(iter133["headers"]["admin"], ticket["id"])
        now = datetime.now(timezone.utc).isoformat()
        mongo_db.ticket_ai_analysis.replace_one(
            {"ticket_id": ticket["id"], "tenant_id": iter133["tenant_id"]},
            {
                "id": f"{iter133['prefix']}_edited_analysis",
                "ticket_id": ticket["id"], "tenant_id": iter133["tenant_id"],
                "status": "ready", "priority": "low", "tag": "edited",
                "sentiment": "neutral", "summary": "Edited approval fixture",
                "investigation_report": "Fixture", "superadmin_report": "Fixture",
                "suggested_reply": "Original AI suggestion", "model": "test:fixture",
                "generated_at": now, "sent_as_reply": False,
            }, upsert=True,
        )
        edited_text = f"TEST edited reply for {ticket['ticket_no']}"
        response = requests.post(
            f"{API}/tickets/{ticket['id']}/ai-approve-reply",
            headers=iter133["headers"]["admin"], json={"body": edited_text}, timeout=20,
        )
        assert response.status_code == 200, response.text
        assert response.json()["body"] == edited_text
        replies = requests.get(
            f"{API}/tickets/{ticket['id']}/replies",
            headers=iter133["headers"]["admin"], timeout=20,
        ).json()
        assert any(row["body"] == edited_text and row["ticket_id"] == ticket["id"] for row in replies)

    def test_enabled_setting_auto_posts_ai_suggested_reply_when_llm_ready(self, iter133):
        ticket = _create_admin_ticket(iter133, "auto-ai")
        analysis = _wait_for_analysis(iter133["headers"]["admin"], ticket["id"])
        assert analysis.get("status") in {"ready", "failed"}, analysis
        if analysis["status"] == "ready":
            replies = _wait_for_reply(
                iter133["headers"]["admin"], ticket["id"],
                lambda row: row.get("is_ai_reply") is True, timeout=12,
            )
            ai_replies = [row for row in replies if row.get("is_ai_reply") is True]
            assert len(ai_replies) == 1
            assert ai_replies[0]["ticket_id"] == ticket["id"]
            assert ai_replies[0]["author_type"] == "system"
            assert ai_replies[0]["body"]
            assert replies[0].get("is_auto_ack") is True
            refreshed = requests.get(
                f"{API}/tickets/{ticket['id']}/ai-analysis",
                headers=iter133["headers"]["admin"], timeout=20,
            ).json()
            assert refreshed["sent_as_reply"] is True

        disabled = requests.put(
            f"{API}/crm-ai-settings", headers=iter133["headers"]["admin"],
            json={"enabled": False}, timeout=20,
        )
        assert disabled.status_code == 200 and disabled.json()["enabled"] is False
