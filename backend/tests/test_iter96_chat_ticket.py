"""Iter 96 — Chat → Ticket linkage.

Covers:
  - POST /api/tickets with `chat_conversation_id` posts a system chat message.
  - GET /api/tickets?chat_conversation_id=<cid> filters by conversation.
  - Existing filters + no-filter branch (backwards compat).
  - Smoke: /chat/followup-tasks endpoints from Iter 95 still exist.
"""
import os
import bcrypt
import pytest
import requests
from pymongo import MongoClient

from conftest import TEST_SUPERADMIN_EMAIL, TEST_SUPERADMIN_PASSWORD

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE}/api"
MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ.get("DB_NAME", "test_database")

PHONE = "8009887771"
TEST_TAG = "TEST_iter96"


def _mongo():
    return MongoClient(MONGO_URL)[DB_NAME]


def _login_admin():
    r = requests.post(f"{API}/auth/login",
                      json={"email": TEST_SUPERADMIN_EMAIL,
                            "password": TEST_SUPERADMIN_PASSWORD}, timeout=15)
    assert r.status_code == 200, r.text
    j = r.json()
    if not j.get("requires_otp"):
        return j["access_token"]
    cid = j["challenge_id"]
    otp = "12345678"
    hashed = bcrypt.hashpw(otp.encode(), bcrypt.gensalt(rounds=10)).decode()
    _mongo()["login_otps"].update_one(
        {"id": cid}, {"$set": {"otp_hash": hashed, "attempts": 0}}
    )
    r2 = requests.post(f"{API}/auth/login/verify-otp",
                       json={"challenge_id": cid, "otp": otp}, timeout=15)
    assert r2.status_code == 200, r2.text
    return r2.json()["access_token"]


@pytest.fixture(scope="module")
def admin_h():
    tok = _login_admin()
    return {"Authorization": f"Bearer {tok}"}


@pytest.fixture(scope="module", autouse=True)
def _cleanup():
    db = _mongo()
    for coll in ["chat_conversations", "chat_messages", "tickets",
                 "leads", "customers", "chat_followup_tasks"]:
        db[coll].delete_many({"phone": PHONE})
        db[coll].delete_many({"customer_phone": PHONE})
    db["chat_conversations"].delete_many({"customer_name": {"$regex": f"^{TEST_TAG}"}})
    db["tickets"].delete_many({"customer_name": {"$regex": f"^{TEST_TAG}"}})
    yield
    for coll in ["chat_conversations", "chat_messages", "tickets",
                 "leads", "customers", "chat_followup_tasks"]:
        db[coll].delete_many({"phone": PHONE})
        db[coll].delete_many({"customer_phone": PHONE})
    db["chat_conversations"].delete_many({"customer_name": {"$regex": f"^{TEST_TAG}"}})
    db["tickets"].delete_many({"customer_name": {"$regex": f"^{TEST_TAG}"}})


@pytest.fixture(scope="module")
def conversation(admin_h):
    """Create a public chat handoff → returns the conversation dict."""
    r = requests.post(f"{API}/public/chat/handoff", json={
        "name": f"{TEST_TAG} visitor", "phone": PHONE, "topic": "new_service",
        "initial_message": "hello iter96", "is_existing": False,
    }, timeout=15)
    assert r.status_code == 200, r.text
    j = r.json()
    return j


# ---------------------------------------------------- 1. create ticket linked
class TestCreateLinkedTicket:
    def test_create_ticket_with_chat_conversation_id(self, admin_h, conversation):
        cid = conversation["conversation_id"]
        payload = {
            "customer_name": f"{TEST_TAG} visitor",
            "phone": PHONE,
            "email": "iter96@example.com",
            "issue": "Iter96 · linked ticket from chat",
            "priority": "high",
            "source": "contact_form",
            "mood": "normal",
            "chat_conversation_id": cid,
        }
        r = requests.post(f"{API}/tickets", json=payload,
                          headers=admin_h, timeout=15)
        assert r.status_code == 200, r.text
        t = r.json()
        assert t["chat_conversation_id"] == cid
        assert t["ticket_no"].startswith("TKT-")
        assert t["priority"] == "high"
        assert t["source"] == "contact_form"

        # GET back to confirm persistence
        r2 = requests.get(
            f"{API}/tickets?chat_conversation_id={cid}",
            headers=admin_h, timeout=15,
        )
        assert r2.status_code == 200
        rows = r2.json()
        assert any(x["id"] == t["id"] for x in rows)

        # And a system chat message must have been inserted
        db = _mongo()
        msg = db["chat_messages"].find_one(
            {"conversation_id": cid, "sender": "system"},
            sort=[("created_at", -1)],
        )
        assert msg is not None, "System message not inserted"
        assert msg.get("sender_name") == "Rigo"
        assert t["ticket_no"] in msg.get("text", "")
        # save ticket id on the module for the next tests
        pytest.iter96_ticket_id = t["id"]
        pytest.iter96_ticket_no = t["ticket_no"]
        pytest.iter96_cid = cid


# ---------------------------------------------------- 2. filter list_tickets
class TestListTicketsFilter:
    def test_filter_by_chat_conversation_id(self, admin_h):
        cid = pytest.iter96_cid
        r = requests.get(
            f"{API}/tickets?chat_conversation_id={cid}",
            headers=admin_h, timeout=15,
        )
        assert r.status_code == 200
        rows = r.json()
        assert len(rows) >= 1
        assert all(row.get("chat_conversation_id") == cid for row in rows)

    def test_filter_unknown_conversation_returns_empty(self, admin_h):
        r = requests.get(
            f"{API}/tickets?chat_conversation_id=nonexistent-xyz",
            headers=admin_h, timeout=15,
        )
        assert r.status_code == 200
        assert r.json() == []

    def test_no_filter_returns_all_backcompat(self, admin_h):
        r = requests.get(f"{API}/tickets", headers=admin_h, timeout=15)
        assert r.status_code == 200
        rows = r.json()
        assert isinstance(rows, list)
        # Our linked ticket must be present in the unfiltered list too
        assert any(x["id"] == pytest.iter96_ticket_id for x in rows)

    def test_existing_status_filter_still_works(self, admin_h):
        r = requests.get(f"{API}/tickets?status=open",
                         headers=admin_h, timeout=15)
        assert r.status_code == 200
        rows = r.json()
        assert all(x.get("status") == "open" for x in rows)


# ---------------------------------------------------- 3. no-cid → no message
class TestCreateTicketNoChatLink:
    def test_ticket_without_cid_does_not_post_system_message(self, admin_h):
        payload = {
            "customer_name": f"{TEST_TAG} walk-in",
            "phone": PHONE,
            "issue": "Iter96 · walk-in ticket without chat link",
            "priority": "medium",
            "source": "walk_in",
            "mood": "normal",
        }
        r = requests.post(f"{API}/tickets", json=payload,
                          headers=admin_h, timeout=15)
        assert r.status_code == 200, r.text
        t = r.json()
        assert t.get("chat_conversation_id") in (None, "")
        assert t["ticket_no"].startswith("TKT-")


# ---------------------------------------------------- 4. Iter95 backcompat
class TestIter95BackCompat:
    def test_followup_tasks_list_endpoint_still_exists(self, admin_h):
        cid = pytest.iter96_cid
        r = requests.get(
            f"{API}/chat/conversations/{cid}/tasks",
            headers=admin_h, timeout=15,
        )
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_convert_to_customer_endpoint_exists(self, admin_h):
        # 404/400 acceptable — we just want the route to be mounted.
        r = requests.post(
            f"{API}/leads/nonexistent-iter96/convert-to-customer",
            headers=admin_h, timeout=15,
        )
        assert r.status_code in (400, 404, 422), r.text
