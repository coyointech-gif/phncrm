"""Iteration 140 regressions plus Chat AI knowledge, gating, and safety tests."""
from __future__ import annotations

import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
PREFIX = f"TEST_ITER140_{uuid.uuid4().hex[:10]}"


def _admin_credentials() -> tuple[str, str]:
    content = Path("/app/memory/test_credentials.md").read_text(encoding="utf-8")
    section = content.split("### Admin", 1)[1].split("###", 1)[0]
    email = re.search(r"Email:\s*`([^`]+)`", section)
    password = re.search(r"Password:\s*`([^`]+)`", section)
    if not email or not password:
        pytest.fail("Admin credentials missing from /app/memory/test_credentials.md")
    return email.group(1), password.group(1)


@pytest.fixture(scope="module")
def mongo_db():
    client = MongoClient(os.environ["MONGO_URL"])
    yield client[os.environ["DB_NAME"]]
    client.close()


@pytest.fixture(scope="module")
def admin_login(mongo_db):
    """Complete password plus real email-OTP authentication."""
    email, password = _admin_credentials()
    started = datetime.now(timezone.utc).isoformat()
    response = requests.post(
        f"{API}/auth/login",
        json={"email": email, "password": password},
        headers={"X-Forwarded-For": f"10.140.1.{uuid.uuid4().int % 180 + 20}"},
        timeout=30,
    )
    assert response.status_code == 200, response.text
    challenge = response.json()
    assert challenge.get("requires_otp") is True
    email_row = mongo_db.emails.find_one(
        {"template_kind": "login_otp", "to": email, "created_at": {"$gte": started}},
        sort=[("created_at", -1)],
    )
    assert email_row
    match = re.search(r"(\d{4})\s+(\d{4})", email_row.get("subject", ""))
    assert match
    verified = requests.post(
        f"{API}/auth/login/verify-otp",
        json={"challenge_id": challenge["challenge_id"], "otp": "".join(match.groups())},
        timeout=30,
    )
    assert verified.status_code == 200, verified.text
    assert "httponly" in verified.headers.get("set-cookie", "").lower()
    return verified.json()


@pytest.fixture(scope="module")
def admin_session(admin_login):
    session = requests.Session()
    session.headers.update({
        "Authorization": f"Bearer {admin_login['access_token']}",
        "Content-Type": "application/json",
    })
    yield session
    session.close()


@pytest.fixture(scope="module")
def seeded(mongo_db, admin_login):
    """Seed isolated API fixtures; all customer/security changes are removed in teardown."""
    tid = admin_login["user"]["tenant_id"]
    now = datetime.now(timezone.utc).isoformat()
    ids = {key: f"{PREFIX}_{key}" for key in (
        "district", "package", "valid_pkg", "ghost_pkg", "match_good",
        "nomatch_missing", "match_missing", "safety_customer",
    )}
    phone = f"9899{uuid.uuid4().int % 1000000:06d}"
    mongo_db.packages.insert_one({
        "id": ids["package"], "tenant_id": tid, "name": f"{PREFIX} Live Package", "price": 100,
    })
    common = {
        "tenant_id": tid, "district_id": ids["district"], "status": "active",
        "customer_type": "residential", "service_status": "active",
        "created_at": now, "updated_at": now,
    }
    mongo_db.customers.insert_many([
        {**common, "id": ids["match_good"], "name": f"{PREFIX} TARGET GPS PACKAGE",
         "phone": f"981{uuid.uuid4().int % 10000000:07d}", "latitude": 10.1, "longitude": 76.1,
         "package_id": ids["package"]},
        {**common, "id": ids["nomatch_missing"], "name": f"{PREFIX} OTHER",
         "phone": f"982{uuid.uuid4().int % 10000000:07d}", "latitude": 0, "longitude": 0,
         "package_id": None},
        {**common, "id": ids["match_missing"], "name": f"{PREFIX} TARGET MISSING",
         "phone": f"983{uuid.uuid4().int % 10000000:07d}", "latitude": 0, "longitude": 0,
         "package_id": None},
        {**common, "id": ids["valid_pkg"], "name": f"{PREFIX} VALIDPKG",
         "phone": f"984{uuid.uuid4().int % 10000000:07d}", "latitude": 1, "longitude": 1,
         "package_id": ids["package"]},
        {**common, "id": ids["ghost_pkg"], "name": f"{PREFIX} GHOSTPKG",
         "phone": f"985{uuid.uuid4().int % 10000000:07d}", "latitude": 1, "longitude": 1,
         "package_id": f"{PREFIX}_deleted_package"},
        {**common, "id": ids["safety_customer"], "name": f"{PREFIX} Safety Customer",
         "phone": phone, "phone_normalized": phone, "latitude": 9.9, "longitude": 76.2,
         "package_id": ids["package"]},
    ])
    yield {"tenant_id": tid, "phone": phone, **ids}

    conv_ids = [row["id"] for row in mongo_db.chat_conversations.find(
        {"tenant_id": tid, "$or": [{"customer_id": ids["safety_customer"]}, {"id": {"$regex": f"^{PREFIX}"}}]},
        {"id": 1},
    )]
    mongo_db.chat_messages.delete_many({"tenant_id": tid, "conversation_id": {"$in": conv_ids}})
    mongo_db.chat_conversations.delete_many({"tenant_id": tid, "id": {"$in": conv_ids}})
    mongo_db.chat_ai_safety_events.delete_many({"tenant_id": tid, "conversation_id": {"$in": conv_ids}})
    mongo_db.chat_ai_knowledge.delete_many({"tenant_id": tid, "title": {"$regex": f"^{PREFIX}"}})
    mongo_db.chat_ai_blocked_terms.delete_many({"tenant_id": tid, "term": {"$regex": f"^{PREFIX}"}})
    mongo_db.audit_logs.delete_many({"tenant_id": tid, "$or": [
        {"target": {"$regex": f"^{PREFIX}"}}, {"meta.title": {"$regex": f"^{PREFIX}"}},
        {"meta.term": {"$regex": f"^{PREFIX}"}},
    ]})
    mongo_db.otps.delete_many({"tenant_id": tid, "phone": phone})
    mongo_db.customers.delete_many({"tenant_id": tid, "id": {"$regex": f"^{PREFIX}"}})
    mongo_db.packages.delete_many({"tenant_id": tid, "id": {"$regex": f"^{PREFIX}"}})


class TestCustomerIteration90Regressions:
    """Combined filters, package enrichment, and strict quick PATCH."""

    def test_three_way_filters_intersect_without_or_bleed(self, admin_session, seeded):
        response = admin_session.get(f"{API}/customers", params={
            "district_id": seeded["district"], "missing_gps": "true",
            "missing_package": "true", "q": "TARGET",
        }, timeout=60)
        assert response.status_code == 200, response.text
        ids = {row["id"] for row in response.json()}
        assert ids == {seeded["match_missing"]}, ids

    def test_live_package_resolves_and_ghost_package_name_is_absent(self, admin_session, seeded):
        response = admin_session.get(
            f"{API}/customers", params={"district_id": seeded["district"], "q": PREFIX}, timeout=60,
        )
        assert response.status_code == 200, response.text
        rows = {row["id"]: row for row in response.json()}
        assert rows[seeded["valid_pkg"]]["package_name"] == f"{PREFIX} Live Package"
        assert "package_name" not in rows[seeded["ghost_pkg"]]

    def test_patch_rejects_any_unknown_field_and_accepts_whitelist(self, admin_session, seeded):
        bad = admin_session.patch(
            f"{API}/customers/{seeded['match_good']}",
            json={"latitude": 10.25, "name": "bad"}, timeout=30,
        )
        assert bad.status_code == 400, bad.text
        assert "name" in bad.json().get("detail", "")
        good = admin_session.patch(
            f"{API}/customers/{seeded['match_good']}",
            json={"latitude": 10.25, "longitude": 76.25}, timeout=30,
        )
        assert good.status_code == 200, good.text
        fetched = admin_session.get(f"{API}/customers/{seeded['match_good']}", timeout=30)
        assert fetched.json()["latitude"] == 10.25
        assert fetched.json()["longitude"] == 76.25


class TestKnowledgeAndBlocklistCrud:
    """Knowledge and custom blocked-term API CRUD, cap, persistence, and audits."""

    def test_knowledge_create_list_update_delete_and_audits(self, admin_session, mongo_db, seeded):
        title = f"{PREFIX} KB"
        created = admin_session.post(f"{API}/chat-ai/knowledge", json={
            "title": title, "body": "Collection runs on Tuesday", "tags": ["schedule"], "active": True,
        }, timeout=30)
        assert created.status_code == 200, created.text
        doc = created.json()
        assert isinstance(doc["id"], str) and doc["id"]
        assert doc["title"] == title and doc["body"] == "Collection runs on Tuesday"
        kid = doc["id"]
        listed = admin_session.get(f"{API}/chat-ai/knowledge", timeout=30)
        assert any(row["id"] == kid for row in listed.json())
        updated = admin_session.put(f"{API}/chat-ai/knowledge/{kid}", json={
            "title": f"{title} updated", "body": "Collection runs on Wednesday",
            "tags": ["schedule", "active"], "active": False,
        }, timeout=30)
        assert updated.status_code == 200, updated.text
        persisted = mongo_db.chat_ai_knowledge.find_one({"id": kid}, {"_id": 0})
        assert persisted["title"] == f"{title} updated"
        assert persisted["body"] == "Collection runs on Wednesday"
        assert persisted["tags"] == ["schedule", "active"] and persisted["active"] is False
        assert {"chat.kb.create", "chat.kb.update"}.issubset({row["action"] for row in mongo_db.audit_logs.find({
            "tenant_id": seeded["tenant_id"], "target": kid,
        })})
        deleted = admin_session.delete(f"{API}/chat-ai/knowledge/{kid}", timeout=30)
        assert deleted.status_code == 200 and deleted.json()["success"] is True
        assert mongo_db.chat_ai_knowledge.find_one({"id": kid}) is None
        assert mongo_db.audit_logs.find_one({"target": kid, "action": "chat.kb.delete"})

    def test_knowledge_201st_entry_is_rejected(self, admin_session, mongo_db, seeded):
        tid = seeded["tenant_id"]
        existing = mongo_db.chat_ai_knowledge.count_documents({"tenant_id": tid})
        needed = max(0, 200 - existing)
        docs = [{
            "id": f"{PREFIX}_cap_{i}", "tenant_id": tid, "title": f"{PREFIX} cap {i}",
            "body": "cap fixture", "tags": [], "active": True,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        } for i in range(needed)]
        if docs:
            mongo_db.chat_ai_knowledge.insert_many(docs)
        response = admin_session.post(f"{API}/chat-ai/knowledge", json={
            "title": f"{PREFIX} entry 201", "body": "must fail", "tags": [], "active": True,
        }, timeout=30)
        assert response.status_code == 400, response.text
        assert "Knowledge base is full" in response.json().get("detail", "")
        mongo_db.chat_ai_knowledge.delete_many({"tenant_id": tid, "id": {"$regex": f"^{PREFIX}_cap_"}})

    def test_blocklist_create_duplicate_list_delete_and_audits(self, admin_session, mongo_db, seeded):
        term = f"{PREFIX}_secret"
        created = admin_session.post(
            f"{API}/chat-ai/blocked-terms", json={"term": term, "note": "test"}, timeout=30,
        )
        assert created.status_code == 200, created.text
        doc = created.json()
        assert doc["term"] == term and doc["active"] is True
        duplicate = admin_session.post(
            f"{API}/chat-ai/blocked-terms", json={"term": term}, timeout=30,
        )
        assert duplicate.status_code == 400, duplicate.text
        listed = admin_session.get(f"{API}/chat-ai/blocked-terms", timeout=30)
        assert any(row["id"] == doc["id"] for row in listed.json())
        assert mongo_db.audit_logs.find_one({"target": doc["id"], "action": "chat.blocklist.add"})
        deleted = admin_session.delete(f"{API}/chat-ai/blocked-terms/{doc['id']}", timeout=30)
        assert deleted.status_code == 200 and deleted.json()["success"] is True
        assert mongo_db.chat_ai_blocked_terms.find_one({"id": doc["id"]}) is None
        assert mongo_db.audit_logs.find_one({"target": doc["id"], "action": "chat.blocklist.delete"})


@pytest.fixture(scope="module")
def customer_session(seeded):
    session = requests.Session()
    sent = session.post(
        f"{API}/public/customer/login/otp", json={"phone": seeded["phone"]}, timeout=30,
    )
    assert sent.status_code == 200, sent.text
    verified = session.post(f"{API}/public/customer/login/verify", json={
        "phone": seeded["phone"], "otp": sent.json()["dev_otp"],
    }, timeout=30)
    assert verified.status_code == 200, verified.text
    session.headers.update({"Authorization": f"Bearer {verified.json()['token']}"})
    yield session
    session.close()


@pytest.fixture(scope="module")
def safety_context(admin_session, customer_session, mongo_db, seeded):
    original = admin_session.get(f"{API}/chat-bot/settings", timeout=30)
    assert original.status_code == 200
    original_cfg = original.json()
    safe_cfg = admin_session.put(f"{API}/chat-bot/settings", json={
        "auto_ai_investigate_mode": False,
        "auto_ai_registered_only": True,
        "auto_ai_off_hours_enabled": False,
    }, timeout=30)
    assert safe_cfg.status_code == 200
    conversation = customer_session.get(f"{API}/me/chat/conversation", timeout=30)
    assert conversation.status_code == 200, conversation.text
    cid = conversation.json()["conversation"]["id"]
    yield {"conversation_id": cid, "original_cfg": original_cfg}
    restore_fields = {
        "auto_ai_investigate_mode": original_cfg.get("auto_ai_investigate_mode", False),
        "auto_ai_registered_only": original_cfg.get("auto_ai_registered_only", True),
        "auto_ai_off_hours_enabled": original_cfg.get("auto_ai_off_hours_enabled", False),
    }
    admin_session.put(f"{API}/chat-bot/settings", json=restore_fields, timeout=30)
    mongo_db.customers.update_one(
        {"id": seeded["safety_customer"]},
        {"$set": {"service_status": "active"}, "$unset": {
            "security_flag_reason": "", "security_flagged_at": "",
        }},
    )


class TestSettingsAndSafety:
    """Master switches, inbound guard side effects, event ordering, and AI branch muting."""

    def test_master_settings_save_reload(self, admin_session):
        original = admin_session.get(f"{API}/chat-bot/settings", timeout=30).json()
        assert "auto_ai_investigate_mode" in original
        assert "auto_ai_registered_only" in original
        changed = {
            "auto_ai_investigate_mode": not bool(original["auto_ai_investigate_mode"]),
            "auto_ai_registered_only": not bool(original["auto_ai_registered_only"]),
        }
        try:
            saved = admin_session.put(f"{API}/chat-bot/settings", json=changed, timeout=30)
            assert saved.status_code == 200, saved.text
            assert {key: saved.json()[key] for key in changed} == changed
            reloaded = admin_session.get(f"{API}/chat-bot/settings", timeout=30)
            assert {key: reloaded.json()[key] for key in changed} == changed
        finally:
            admin_session.put(f"{API}/chat-bot/settings", json={
                "auto_ai_investigate_mode": original["auto_ai_investigate_mode"],
                "auto_ai_registered_only": original["auto_ai_registered_only"],
            }, timeout=30)

    @pytest.mark.parametrize("text,reason", [
        ("my email is test@example.com", "sensitive_data"),
        ("try sql injection", "hack_attempt"),
        ("my pin is secret", "sensitive_data"),
    ])
    def test_inbound_safety_pipeline(self, text, reason, customer_session, mongo_db, seeded, safety_context):
        cid = safety_context["conversation_id"]
        before_ids = {row["id"] for row in mongo_db.chat_messages.find({"conversation_id": cid}, {"id": 1})}
        response = customer_session.post(f"{API}/me/chat/messages", json={"text": text}, timeout=180)
        assert response.status_code == 200, response.text
        assert response.json()["safety_flag"] == reason
        conv = mongo_db.chat_conversations.find_one({"id": cid}, {"_id": 0})
        assert conv["safety_flag"] is True and conv["safety_reason"] == reason
        assert conv["status"] == "pending" and conv["auto_ai_enabled"] is False
        customer = mongo_db.customers.find_one({"id": seeded["safety_customer"]}, {"_id": 0})
        assert customer["service_status"] == "inactive"
        assert customer["security_flag_reason"] == reason
        new_messages = list(mongo_db.chat_messages.find(
            {"conversation_id": cid, "id": {"$nin": list(before_ids)}}, {"_id": 0},
        ))
        handoffs = [row for row in new_messages if row.get("kind") == f"safety:{reason}"]
        assert len(handoffs) == 1
        assert handoffs[0]["text"] == (
            "For your security we don't discuss passwords, OTPs, or personal identifiers in chat. "
            "A senior staff member from Rescigo will contact you shortly to help. "
            "Thank you for your patience."
        )
        assert not any(str(row.get("kind", "")).startswith("auto_ai:") for row in new_messages)
        assert not any(row.get("sender_id") == "ai" for row in new_messages)
        event = mongo_db.chat_ai_safety_events.find_one(
            {"tenant_id": seeded["tenant_id"], "conversation_id": cid, "reason": reason},
            sort=[("created_at", -1)],
        )
        assert event and event["direction"] == "inbound"
        mongo_db.customers.update_one({"id": seeded["safety_customer"]}, {"$set": {"service_status": "active"}})
        mongo_db.chat_conversations.update_one({"id": cid}, {"$set": {"status": "bot"}, "$unset": {
            "safety_flag": "", "safety_reason": "", "safety_matched": "", "safety_flagged_at": "",
        }})

    def test_custom_blocklist_triggers_pipeline(self, admin_session, customer_session, mongo_db, seeded, safety_context):
        term = f"{PREFIX}_dangerword"
        created = admin_session.post(f"{API}/chat-ai/blocked-terms", json={"term": term}, timeout=30)
        assert created.status_code == 200, created.text
        try:
            response = customer_session.post(
                f"{API}/me/chat/messages", json={"text": f"please discuss {term}"}, timeout=180,
            )
            assert response.status_code == 200, response.text
            assert response.json()["safety_flag"] == "custom_blocklist"
            conv = mongo_db.chat_conversations.find_one({"id": safety_context["conversation_id"]})
            assert conv["safety_reason"] == "custom_blocklist"
        finally:
            admin_session.delete(f"{API}/chat-ai/blocked-terms/{created.json()['id']}", timeout=30)

    def test_standalone_six_digit_otp_is_blocked(self, customer_session, safety_context):
        response = customer_session.post(
            f"{API}/me/chat/messages", json={"text": "the verification code is 123456"}, timeout=180,
        )
        assert response.status_code == 200, response.text
        assert response.json().get("safety_flag") == "sensitive_data", response.json()

    def test_safety_events_endpoint_is_newest_first(self, admin_session, seeded):
        response = admin_session.get(f"{API}/chat-ai/safety-events", params={"limit": 20}, timeout=30)
        assert response.status_code == 200, response.text
        rows = response.json()
        ours = [row for row in rows if row.get("customer_id") == seeded["safety_customer"]]
        assert len(ours) >= 4
        timestamps = [row["created_at"] for row in ours]
        assert timestamps == sorted(timestamps, reverse=True)

    def test_investigate_mode_mutes_rule_trigger_and_posts_ai(self, admin_session, customer_session, mongo_db, seeded, safety_context):
        cid = safety_context["conversation_id"]
        mongo_db.chat_conversations.update_one({"id": cid}, {"$set": {"status": "bot"}, "$unset": {
            "safety_flag": "", "safety_reason": "", "safety_matched": "", "safety_flagged_at": "",
        }})
        enabled = admin_session.put(f"{API}/chat-bot/settings", json={
            "auto_ai_investigate_mode": True, "auto_ai_registered_only": True,
        }, timeout=30)
        assert enabled.status_code == 200
        before_ids = {row["id"] for row in mongo_db.chat_messages.find({"conversation_id": cid}, {"id": 1})}
        try:
            response = customer_session.post(
                f"{API}/me/chat/messages", json={"text": "hi"}, timeout=180,
            )
            assert response.status_code == 200, response.text
            new_messages = list(mongo_db.chat_messages.find(
                {"conversation_id": cid, "id": {"$nin": list(before_ids)}}, {"_id": 0},
            ))
            ai = [row for row in new_messages if row.get("kind") == "auto_ai:investigate"]
            assert len(ai) == 1, new_messages
            rule_reply = "Hi there! I'm Rigo. What can I help you with today?"
            assert not any(row.get("text") == rule_reply for row in new_messages)
            assert not any(row.get("kind") in ("off_hours", "escalation") for row in new_messages)
        finally:
            admin_session.put(f"{API}/chat-bot/settings", json={"auto_ai_investigate_mode": False}, timeout=30)


def test_should_auto_reply_honours_guest_gate_and_investigate_mode():
    import asyncio
    sys.path.insert(0, "/app/backend")
    from chat_ai_service import should_auto_reply

    async def verify():
        allowed, reason = await should_auto_reply(
            {"id": f"{PREFIX}_guest", "customer_id": None},
            {"auto_ai_investigate_mode": True, "auto_ai_registered_only": True},
        )
        assert (allowed, reason) == (False, "guest_gated")
        allowed, reason = await should_auto_reply(
            {"id": f"{PREFIX}_guest", "customer_id": None},
            {"auto_ai_investigate_mode": True, "auto_ai_registered_only": False},
        )
        assert (allowed, reason) == (True, "investigate")
        allowed, reason = await should_auto_reply(
            {"id": f"{PREFIX}_registered", "customer_id": f"{PREFIX}_customer"},
            {"auto_ai_investigate_mode": True, "auto_ai_registered_only": True},
        )
        assert (allowed, reason) == (True, "investigate")

    asyncio.run(verify())


def test_outbound_redactor_uses_uniform_redacted_marker(mongo_db, seeded):
    import asyncio
    sys.path.insert(0, "/app/backend")
    from chat_ai_safety import redact_outbound

    term = f"{PREFIX}_outbound_secret"
    mongo_db.chat_ai_blocked_terms.insert_one({
        "id": f"{PREFIX}_outbound_term", "tenant_id": seeded["tenant_id"],
        "term": term, "active": True,
    })
    try:
        text = f"Email a@example.com account 123456789012 code 654321 and {term}."
        cleaned, modified = asyncio.run(redact_outbound(text, seeded["tenant_id"]))
        assert modified is True
        assert "a@example.com" not in cleaned
        assert "123456789012" not in cleaned
        assert "654321" not in cleaned
        assert term not in cleaned
        assert cleaned.count("[redacted]") == 4, cleaned
    finally:
        mongo_db.chat_ai_blocked_terms.delete_one({"id": f"{PREFIX}_outbound_term"})
