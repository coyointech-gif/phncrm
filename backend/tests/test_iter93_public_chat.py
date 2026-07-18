"""Iter 93 — Rigo public chat state-machine + admin bell tests.

Covers:
  - Public chat OTP send / verify for both new + existing phones
  - Public chat handoff (guest & existing customer) creates CRM conversation
  - Session poll + send/receive messages via visitor JWT
  - Rating <=2 sets needs_followup=True
  - GET /chat/notify-poll auth + response shape
  - Regression: /public/chat/config, /public/chat/ask, /chat/conversations
"""
import os
import bcrypt
import pytest
import requests
from pymongo import MongoClient

from conftest import TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD, TEST_TENANT_ID

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE}/api"
MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ.get("DB_NAME", "test_database")

EXISTING_PHONE = "9019069059"  # manju nath s a
NEW_PHONE = "9876543210"


# ---------- Admin token (bypasses 2FA by overwriting OTP hash) ----------
@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{API}/auth/login",
                      json={"email": TEST_ADMIN_EMAIL, "password": TEST_ADMIN_PASSWORD},
                      timeout=15)
    assert r.status_code == 200, r.text
    j = r.json()
    if not j.get("requires_otp"):
        return j.get("access_token")
    cid = j["challenge_id"]
    otp = "12345678"
    hashed = bcrypt.hashpw(otp.encode(), bcrypt.gensalt(rounds=10)).decode()
    client = MongoClient(MONGO_URL)
    client[DB_NAME]["login_otps"].update_one(
        {"id": cid}, {"$set": {"otp_hash": hashed, "attempts": 0}}
    )
    r2 = requests.post(f"{API}/auth/login/verify-otp",
                       json={"challenge_id": cid, "otp": otp}, timeout=15)
    assert r2.status_code == 200, r2.text
    return r2.json()["access_token"]


@pytest.fixture(scope="module")
def admin_h(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


# ---------- OTP send/verify ----------
class TestPublicChatOtp:
    def test_send_new_phone_returns_dev_otp_and_not_existing(self):
        r = requests.post(f"{API}/public/chat/otp/send",
                          json={"phone": NEW_PHONE, "purpose": "chat_new"}, timeout=15)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["sent"] is True
        assert isinstance(data.get("dev_otp"), str) and len(data["dev_otp"]) == 6
        assert data["is_existing"] is False
        assert data.get("customer_name") is None

    def test_send_existing_phone_returns_is_existing_true(self):
        r = requests.post(f"{API}/public/chat/otp/send",
                          json={"phone": EXISTING_PHONE, "purpose": "chat_existing"}, timeout=15)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["is_existing"] is True
        assert data.get("customer_name")

    def test_verify_valid_otp(self):
        s = requests.post(f"{API}/public/chat/otp/send",
                          json={"phone": NEW_PHONE, "purpose": "chat_new"}, timeout=15).json()
        otp = s["dev_otp"]
        v = requests.post(f"{API}/public/chat/otp/verify",
                          json={"phone": NEW_PHONE, "otp": otp, "purpose": "chat"}, timeout=15)
        assert v.status_code == 200, v.text
        assert v.json()["ok"] is True
        assert v.json()["is_existing"] is False

    def test_verify_existing_phone_returns_customer(self):
        s = requests.post(f"{API}/public/chat/otp/send",
                          json={"phone": EXISTING_PHONE, "purpose": "chat_existing"}, timeout=15).json()
        otp = s["dev_otp"]
        v = requests.post(f"{API}/public/chat/otp/verify",
                          json={"phone": EXISTING_PHONE, "otp": otp}, timeout=15)
        assert v.status_code == 200, v.text
        d = v.json()
        assert d["is_existing"] is True
        assert d["customer"]["phone"]
        assert d["customer"]["id"]

    def test_verify_wrong_otp_rejected(self):
        requests.post(f"{API}/public/chat/otp/send",
                      json={"phone": NEW_PHONE, "purpose": "chat_new"}, timeout=15)
        r = requests.post(f"{API}/public/chat/otp/verify",
                         json={"phone": NEW_PHONE, "otp": "000000"}, timeout=15)
        assert r.status_code == 400


# ---------- Handoff + session lifecycle ----------
@pytest.fixture(scope="module")
def visitor_session():
    """Create a guest handoff and return session_token + conv_id."""
    r = requests.post(f"{API}/public/chat/handoff", json={
        "name": "TEST_Playwright Visitor",
        "phone": NEW_PHONE,
        "topic": "new_service",
        "initial_message": "Hi, need pickup",
        "lsgd_hint": "682024",
        "is_existing": False,
    }, timeout=15)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["session_token"] and d["conversation_id"]
    assert d["status"] == "pending"
    return d


class TestPublicChatSession:
    def test_session_state_returns_queue_position(self, visitor_session):
        tok = visitor_session["session_token"]
        r = requests.get(f"{API}/public/chat/session", params={"session_token": tok}, timeout=15)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "pending"
        assert isinstance(d["queue_position"], int) and d["queue_position"] >= 1
        assert d["conversation_id"] == visitor_session["conversation_id"]

    def test_session_state_401_on_bad_token(self):
        r = requests.get(f"{API}/public/chat/session",
                         params={"session_token": "invalid.jwt.token"}, timeout=15)
        assert r.status_code == 401

    def test_visitor_can_send_and_read_messages(self, visitor_session):
        tok = visitor_session["session_token"]
        r = requests.post(f"{API}/public/chat/session/messages",
                          json={"session_token": tok, "text": "Follow-up from visitor"}, timeout=15)
        assert r.status_code == 200, r.text
        assert r.json()["success"] is True

        m = requests.get(f"{API}/public/chat/session/messages",
                         params={"session_token": tok}, timeout=15)
        assert m.status_code == 200
        msgs = m.json()
        assert any(x.get("text") == "Follow-up from visitor" for x in msgs)
        # Should also contain the bot ack + system intro from handoff
        assert any(x.get("kind") == "system" for x in msgs)

    def test_rating_low_sets_needs_followup(self, visitor_session, admin_h):
        tok = visitor_session["session_token"]
        conv_id = visitor_session["conversation_id"]
        r = requests.post(f"{API}/public/chat/session/rating",
                          json={"session_token": tok, "rating": 2,
                                "feedback": "TEST low rating"}, timeout=15)
        assert r.status_code == 200, r.text
        # Verify via admin CRM listing
        c = requests.get(f"{API}/chat/conversations", headers=admin_h, timeout=15)
        assert c.status_code == 200
        target = next((x for x in c.json() if x["id"] == conv_id), None)
        assert target, "Handoff conversation not found in CRM inbox"
        assert target.get("needs_followup") is True
        assert target.get("visitor_rating") == 2

    def test_session_close_marks_closed(self):
        # Create a fresh session so we don't disturb rating test ordering
        h = requests.post(f"{API}/public/chat/handoff", json={
            "name": "TEST_close visitor", "phone": NEW_PHONE, "topic": "support",
            "initial_message": "closing test",
        }, timeout=15).json()
        r = requests.post(f"{API}/public/chat/session/close",
                          params={"session_token": h["session_token"]}, timeout=15)
        assert r.status_code == 200
        s = requests.get(f"{API}/public/chat/session",
                         params={"session_token": h["session_token"]}, timeout=15).json()
        assert s["status"] == "closed"


# ---------- Notify poll (admin bell) ----------
class TestNotifyPoll:
    def test_requires_auth(self):
        r = requests.get(f"{API}/chat/notify-poll", timeout=15)
        assert r.status_code == 401

    def test_returns_expected_shape(self, admin_h):
        r = requests.get(f"{API}/chat/notify-poll", headers=admin_h, timeout=15)
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ("pending", "unread_human", "total_unread", "latest_customer_msg_at"):
            assert k in d, f"Missing key {k}"
        assert isinstance(d["pending"], int)
        assert isinstance(d["total_unread"], int)

    def test_pending_count_reflects_new_handoff(self, admin_h):
        # Use a fresh phone so Iter 94 handoff-dedupe doesn't reuse an
        # existing pending conversation and mask the pending++ bump.
        import time as _t
        fresh_phone = f"9{int(_t.time()) % 1000000000:09d}"[:10]
        before = requests.get(f"{API}/chat/notify-poll", headers=admin_h, timeout=15).json()["pending"]
        requests.post(f"{API}/public/chat/handoff", json={
            "name": "TEST_bell", "phone": fresh_phone, "topic": "other",
            "initial_message": "trigger bell",
        }, timeout=15)
        after = requests.get(f"{API}/chat/notify-poll", headers=admin_h, timeout=15).json()["pending"]
        assert after >= before + 1


# ---------- Regression: config + ask + conversations list ----------
class TestRegression:
    def test_config_endpoint(self):
        r = requests.get(f"{API}/public/chat/config", timeout=15)
        assert r.status_code == 200
        # If enabled, must include branding keys
        d = r.json()
        if d.get("enabled"):
            assert "bot_name" in d

    def test_ask_pickup_trigger(self):
        r = requests.post(f"{API}/public/chat/ask", json={"text": "pickup"}, timeout=15)
        assert r.status_code == 200
        d = r.json()
        assert "reply" in d and "escalate" in d

    def test_ask_human_escalates(self):
        r = requests.post(f"{API}/public/chat/ask", json={"text": "human"}, timeout=15)
        assert r.status_code == 200
        assert r.json()["escalate"] is True

    def test_conversations_list_includes_visitor(self, admin_h, visitor_session):
        r = requests.get(f"{API}/chat/conversations", headers=admin_h, timeout=15)
        assert r.status_code == 200
        found = next((x for x in r.json() if x["id"] == visitor_session["conversation_id"]), None)
        assert found is not None
        assert found.get("customer_id") is None  # anonymous visitor
        assert found.get("is_public_visitor") is True


# ---------- Cleanup ----------
@pytest.fixture(scope="module", autouse=True)
def cleanup_test_convs():
    yield
    try:
        client = MongoClient(MONGO_URL)
        client[DB_NAME]["chat_conversations"].delete_many(
            {"customer_name": {"$regex": "^TEST_"}}
        )
    except Exception:
        pass
