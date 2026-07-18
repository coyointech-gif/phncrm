"""Iter 94 — Chat dedupe / group-by-phone / by-phone history tests.

Covers:
  - Handoff reuse: two POSTs with same phone return same conv_id + reused:true on the 2nd
  - /chat/conversations?group_by_phone=true de-duplicates by phone and attaches history[]
  - /chat/conversations (no flag) is backwards-compatible (no grouping)
  - /chat/conversations/by-phone?phone=... matches variants (10 digit / +91 / spaced)
  - /chat/conversations/by-phone requires auth (401)
"""
import os
import bcrypt
import pytest
import requests
from pymongo import MongoClient

from conftest import TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE}/api"
MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ.get("DB_NAME", "test_database")

DEDUPE_PHONE = "9111222334"
DEDUPE_PHONE_2 = "9111222335"


@pytest.fixture(scope="module")
def admin_h():
    r = requests.post(f"{API}/auth/login",
                      json={"email": TEST_ADMIN_EMAIL, "password": TEST_ADMIN_PASSWORD},
                      timeout=15)
    assert r.status_code == 200, r.text
    j = r.json()
    if not j.get("requires_otp"):
        tok = j["access_token"]
    else:
        cid = j["challenge_id"]
        otp = "12345678"
        hashed = bcrypt.hashpw(otp.encode(), bcrypt.gensalt(rounds=10)).decode()
        MongoClient(MONGO_URL)[DB_NAME]["login_otps"].update_one(
            {"id": cid}, {"$set": {"otp_hash": hashed, "attempts": 0}}
        )
        r2 = requests.post(f"{API}/auth/login/verify-otp",
                           json={"challenge_id": cid, "otp": otp}, timeout=15)
        assert r2.status_code == 200, r2.text
        tok = r2.json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def _handoff(phone, name="TEST_iter94 visitor", initial="hello", topic="new_service"):
    r = requests.post(f"{API}/public/chat/handoff", json={
        "name": name, "phone": phone, "topic": topic,
        "initial_message": initial, "is_existing": False,
    }, timeout=15)
    assert r.status_code == 200, r.text
    return r.json()


# ---------- Handoff reuse ----------
class TestHandoffReuse:
    def test_same_phone_second_handoff_reuses_conversation(self):
        first = _handoff(DEDUPE_PHONE, initial="first msg")
        second = _handoff(DEDUPE_PHONE, initial="second msg")
        assert first["conversation_id"] == second["conversation_id"], \
            "Second handoff should reuse open conv for same phone"
        assert first.get("reused") is False
        assert second.get("reused") is True

    def test_different_phone_creates_new_conversation(self):
        a = _handoff(DEDUPE_PHONE, initial="A")
        b = _handoff(DEDUPE_PHONE_2, initial="B")
        assert a["conversation_id"] != b["conversation_id"]


# ---------- group_by_phone flag ----------
class TestGroupByPhone:
    def test_group_flag_dedupes_by_phone(self, admin_h):
        # Ensure there is at least one closed + one open conv on the same phone
        # to observe grouping. Create two open handoffs first (2nd reuses),
        # then force-close via mongo and create a fresh one — 2 convs same phone.
        _handoff(DEDUPE_PHONE, initial="pass A")
        client = MongoClient(MONGO_URL)
        client[DB_NAME]["chat_conversations"].update_many(
            {"customer_phone": {"$regex": DEDUPE_PHONE + "$"}},
            {"$set": {"status": "closed"}},
        )
        _handoff(DEDUPE_PHONE, initial="pass B (new open)")

        r = requests.get(f"{API}/chat/conversations",
                         params={"group_by_phone": "true"}, headers=admin_h, timeout=15)
        assert r.status_code == 200, r.text
        rows = r.json()
        matching = [x for x in rows if (x.get("customer_phone") or "").endswith(DEDUPE_PHONE)]
        assert len(matching) == 1, \
            f"Grouped list must have exactly 1 row for phone {DEDUPE_PHONE}, got {len(matching)}"
        assert "history" in matching[0]
        assert isinstance(matching[0]["history"], list)
        assert len(matching[0]["history"]) >= 1, "history[] must include the older convs"

    def test_no_flag_returns_flat_list_backcompat(self, admin_h):
        r = requests.get(f"{API}/chat/conversations", headers=admin_h, timeout=15)
        assert r.status_code == 200
        rows = r.json()
        # Should not have `history` key added on ungrouped rows
        assert all("history" not in x for x in rows), \
            "Flat list must not attach history[] when flag is off"


# ---------- by-phone endpoint ----------
class TestByPhoneEndpoint:
    def test_requires_auth(self):
        r = requests.get(f"{API}/chat/conversations/by-phone",
                         params={"phone": DEDUPE_PHONE}, timeout=15)
        assert r.status_code == 401

    def test_matches_10_digit_phone(self, admin_h):
        _handoff(DEDUPE_PHONE, initial="by-phone test")
        r = requests.get(f"{API}/chat/conversations/by-phone",
                         params={"phone": DEDUPE_PHONE},
                         headers=admin_h, timeout=15)
        assert r.status_code == 200, r.text
        rows = r.json()
        assert isinstance(rows, list)
        assert len(rows) >= 1
        assert all((x.get("customer_phone") or "").endswith(DEDUPE_PHONE[-7:]) for x in rows)

    def test_matches_formatted_variants(self, admin_h):
        # Same digits, different format inputs should all match
        for variant in [DEDUPE_PHONE, f"+91 {DEDUPE_PHONE[:5]} {DEDUPE_PHONE[5:]}",
                        f"+91-{DEDUPE_PHONE}"]:
            r = requests.get(f"{API}/chat/conversations/by-phone",
                             params={"phone": variant}, headers=admin_h, timeout=15)
            assert r.status_code == 200, f"{variant} → {r.text}"
            assert len(r.json()) >= 1, f"variant '{variant}' returned empty list"


# ---------- Cleanup ----------
@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    try:
        client = MongoClient(MONGO_URL)
        client[DB_NAME]["chat_conversations"].delete_many(
            {"customer_name": {"$regex": "^TEST_"}}
        )
        client[DB_NAME]["chat_conversations"].delete_many(
            {"customer_phone": {"$in": [DEDUPE_PHONE, DEDUPE_PHONE_2]}}
        )
    except Exception:
        pass
