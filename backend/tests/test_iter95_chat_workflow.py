"""Iter 95 — Chat workflow enhancements.

Covers:
  - Auto-lead creation on POST /public/chat/handoff (idempotent by phone)
  - POST /chat/conversations/{cid}/tasks (create + validation)
  - GET  /chat/conversations/{cid}/tasks
  - POST /chat/followup-tasks/{task_id}/status
  - POST /chat/conversations/{cid}/lead (already-linked branch + new create)
  - POST /leads/{lead_id}/convert-to-customer (idempotent + migrates convs)
  - Smoke: iter93/94 handoff still works (reuse, deduped)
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

PHONE_A = "8009887767"
PHONE_B = "8009887768"
PHONE_C = "8009887769"
ALL_PHONES = [PHONE_A, PHONE_B, PHONE_C]


# ---------------------------------------------------------------- helpers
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


def _handoff(phone, name="TEST_iter95 visitor", topic="new_service",
             initial="hello iter95"):
    r = requests.post(f"{API}/public/chat/handoff", json={
        "name": name, "phone": phone, "topic": topic,
        "initial_message": initial, "is_existing": False,
    }, timeout=15)
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------- cleanup (autouse)
@pytest.fixture(scope="module", autouse=True)
def _cleanup():
    db = _mongo()
    for coll in ["chat_conversations", "chat_followup_tasks",
                 "leads", "customers"]:
        db[coll].delete_many({"phone": {"$in": ALL_PHONES}})
        db[coll].delete_many({"customer_phone": {"$in": ALL_PHONES}})
    db["chat_conversations"].delete_many({"customer_name": {"$regex": "^TEST_iter95"}})
    yield
    for coll in ["chat_conversations", "chat_followup_tasks",
                 "leads", "customers"]:
        db[coll].delete_many({"phone": {"$in": ALL_PHONES}})
        db[coll].delete_many({"customer_phone": {"$in": ALL_PHONES}})
    db["chat_conversations"].delete_many({"customer_name": {"$regex": "^TEST_iter95"}})


# =========================================================================
# 1. Auto-lead creation on public/chat/handoff (idempotent)
# =========================================================================
class TestAutoLeadOnHandoff:
    def test_new_phone_creates_lead_and_returns_lead_id(self):
        r = _handoff(PHONE_A, initial="want service")
        assert r.get("lead_id"), f"handoff must return lead_id: {r}"
        lead = _mongo()["leads"].find_one({"id": r["lead_id"]})
        assert lead is not None
        assert lead["source"] == "chat_widget"
        assert lead["chat_conversation_id"] == r["conversation_id"]
        assert lead["phone"] == PHONE_A
        assert lead["status"] == "new"

    def test_second_handoff_same_phone_no_duplicate_lead(self):
        _handoff(PHONE_A, initial="first")
        _handoff(PHONE_A, initial="second")
        n = _mongo()["leads"].count_documents({"phone": PHONE_A})
        assert n == 1, f"Expected 1 lead for {PHONE_A}, got {n}"


# =========================================================================
# 2. Chat follow-up tasks
# =========================================================================
class TestChatTasks:
    def test_create_task_ok(self, admin_h):
        conv_id = _handoff(PHONE_B, initial="need followup")["conversation_id"]
        r = requests.post(
            f"{API}/chat/conversations/{conv_id}/tasks",
            headers=admin_h,
            json={"title": "Call visitor back", "priority": "high",
                  "due_date": "2026-02-01"},
            timeout=15,
        )
        assert r.status_code == 200, r.text
        doc = r.json()
        assert doc["title"] == "Call visitor back"
        assert doc["priority"] == "high"
        assert doc["chat_conversation_id"] == conv_id
        assert doc["customer_phone"] == PHONE_B
        assert doc["status"] == "open"
        # System msg posted
        sys_msg = _mongo()["chat_messages"].find_one(
            {"conversation_id": conv_id, "kind": "system",
             "text": {"$regex": "Task created"}}
        )
        assert sys_msg is not None, "📌 Task created system message must be posted"

    def test_create_task_missing_title_400(self, admin_h):
        conv_id = _handoff(PHONE_B)["conversation_id"]
        r = requests.post(
            f"{API}/chat/conversations/{conv_id}/tasks",
            headers=admin_h, json={"title": "", "priority": "medium"},
            timeout=15,
        )
        assert r.status_code in (400, 422), r.text

    def test_create_task_invalid_priority_400(self, admin_h):
        conv_id = _handoff(PHONE_B)["conversation_id"]
        r = requests.post(
            f"{API}/chat/conversations/{conv_id}/tasks",
            headers=admin_h,
            json={"title": "x", "priority": "urgent"}, timeout=15,
        )
        assert r.status_code == 400, r.text

    def test_list_tasks_requires_auth(self):
        conv_id = _handoff(PHONE_B)["conversation_id"]
        r = requests.get(f"{API}/chat/conversations/{conv_id}/tasks", timeout=15)
        assert r.status_code == 401

    def test_list_tasks_returns_created(self, admin_h):
        conv_id = _handoff(PHONE_B)["conversation_id"]
        requests.post(
            f"{API}/chat/conversations/{conv_id}/tasks",
            headers=admin_h,
            json={"title": "T1", "priority": "medium"}, timeout=15,
        )
        r = requests.get(f"{API}/chat/conversations/{conv_id}/tasks",
                         headers=admin_h, timeout=15)
        assert r.status_code == 200
        tasks = r.json()
        assert isinstance(tasks, list)
        assert any(t["title"] == "T1" for t in tasks)

    def test_task_status_transitions(self, admin_h):
        conv_id = _handoff(PHONE_B)["conversation_id"]
        create = requests.post(
            f"{API}/chat/conversations/{conv_id}/tasks",
            headers=admin_h,
            json={"title": "Mark done", "priority": "low"}, timeout=15,
        ).json()
        tid = create["id"]
        r = requests.post(f"{API}/chat/followup-tasks/{tid}/status",
                          params={"status": "done"},
                          headers=admin_h, timeout=15)
        assert r.status_code == 200, r.text
        # Persist check
        doc = _mongo()["chat_followup_tasks"].find_one({"id": tid})
        assert doc["status"] == "done"

    def test_task_status_invalid_400(self, admin_h):
        conv_id = _handoff(PHONE_B)["conversation_id"]
        tid = requests.post(
            f"{API}/chat/conversations/{conv_id}/tasks",
            headers=admin_h,
            json={"title": "Bad status", "priority": "low"}, timeout=15,
        ).json()["id"]
        r = requests.post(f"{API}/chat/followup-tasks/{tid}/status",
                          params={"status": "banana"},
                          headers=admin_h, timeout=15)
        assert r.status_code == 400

    def test_task_status_not_found_404(self, admin_h):
        r = requests.post(f"{API}/chat/followup-tasks/does-not-exist-xyz/status",
                          params={"status": "done"},
                          headers=admin_h, timeout=15)
        assert r.status_code == 404


# =========================================================================
# 3. Create Lead endpoint idempotency
# =========================================================================
class TestCreateLeadFromChat:
    def test_conv_with_autolead_returns_already_linked(self, admin_h):
        j = _handoff(PHONE_C, initial="need agent")
        conv_id = j["conversation_id"]
        assert j.get("lead_id"), "auto-lead should already be attached"
        r = requests.post(f"{API}/chat/conversations/{conv_id}/lead",
                          headers=admin_h, json={"phone": PHONE_C}, timeout=15)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body.get("already_linked") is True
        assert body["lead"]["id"] == j["lead_id"]

    def test_missing_phone_returns_400(self, admin_h):
        # Craft a conv WITHOUT lead_id and without customer_phone by
        # inserting directly, then hit endpoint w/o phone body.
        db = _mongo()
        conv_id = "TEST_iter95_conv_nolead"
        db["chat_conversations"].insert_one({
            "id": conv_id, "tenant_id": "tenant_rescigo_default",
            "status": "pending", "is_public_visitor": True,
            "customer_name": "TEST_iter95 nolead", "created_at": "2026-01-01T00:00:00Z",
        })
        r = requests.post(f"{API}/chat/conversations/{conv_id}/lead",
                          headers=admin_h, json={}, timeout=15)
        assert r.status_code == 400, r.text
        db["chat_conversations"].delete_one({"id": conv_id})

    def test_new_lead_creation_flow(self, admin_h):
        # Create a conv WITHOUT auto lead → then attach a lead manually.
        db = _mongo()
        conv_id = "TEST_iter95_conv_manual"
        db["chat_conversations"].insert_one({
            "id": conv_id, "tenant_id": "tenant_rescigo_default",
            "status": "pending", "is_public_visitor": True,
            "customer_name": "TEST_iter95 manual",
            "customer_phone": "8009887760",
            "created_at": "2026-01-01T00:00:00Z",
        })
        # Ensure no prior lead exists for this phone
        db["leads"].delete_many({"phone": "8009887760"})
        r = requests.post(f"{API}/chat/conversations/{conv_id}/lead",
                          headers=admin_h,
                          json={"phone": "8009887760", "name": "Manual TEST",
                                "notes": "n"}, timeout=15)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["already_linked"] is False
        assert body["lead"]["source"] == "chat_widget"
        conv_after = db["chat_conversations"].find_one({"id": conv_id})
        assert conv_after["lead_id"] == body["lead"]["id"]
        # cleanup
        db["chat_conversations"].delete_one({"id": conv_id})
        db["leads"].delete_many({"phone": "8009887760"})


# =========================================================================
# 4. Convert lead → customer
# =========================================================================
class TestConvertLead:
    def test_convert_creates_customer_and_migrates(self, admin_h):
        j = _handoff(PHONE_A, initial="convert flow")
        lead_id = j["lead_id"]
        conv_id = j["conversation_id"]
        r = requests.post(f"{API}/leads/{lead_id}/convert-to-customer",
                          headers=admin_h,
                          json={"customer_type": "residential",
                                "lsgd_name": "Test LSGD"},
                          timeout=15)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["already_converted"] is False
        cust = body["customer"]
        assert cust["phone"] == PHONE_A
        # Lead marked converted
        db = _mongo()
        lead_after = db["leads"].find_one({"id": lead_id})
        assert lead_after["status"] == "converted"
        assert lead_after["converted_customer_id"] == cust["id"]
        # Conversation migrated
        conv_after = db["chat_conversations"].find_one({"id": conv_id})
        assert conv_after["customer_id"] == cust["id"]
        # System note posted
        sys_msg = db["chat_messages"].find_one(
            {"conversation_id": conv_id, "kind": "system",
             "text": {"$regex": "Lead converted"}}
        )
        assert sys_msg is not None, "✅ Lead converted note missing"

    def test_convert_second_call_idempotent(self, admin_h):
        j = _handoff(PHONE_B, initial="idempotent")
        # Ensure a fresh (unconverted) lead — delete any prior customer/lead-convert state
        db = _mongo()
        db["leads"].update_many({"phone": PHONE_B},
                                {"$set": {"status": "new"},
                                 "$unset": {"converted_customer_id": ""}})
        db["customers"].delete_many({"phone": PHONE_B})
        lead_id = j["lead_id"]
        r1 = requests.post(f"{API}/leads/{lead_id}/convert-to-customer",
                           headers=admin_h, json={}, timeout=15)
        assert r1.status_code == 200
        cust1 = r1.json()["customer"]
        r2 = requests.post(f"{API}/leads/{lead_id}/convert-to-customer",
                           headers=admin_h, json={}, timeout=15)
        assert r2.status_code == 200
        b2 = r2.json()
        assert b2.get("already_converted") is True
        assert b2["customer"]["id"] == cust1["id"]


# =========================================================================
# 5. Regression smoke (iter93/94) — reuse handoff dedup still holds
# =========================================================================
class TestRegressionSmoke:
    def test_handoff_reuse_same_phone(self):
        a = _handoff(PHONE_C, initial="r1")
        b = _handoff(PHONE_C, initial="r2")
        assert a["conversation_id"] == b["conversation_id"]
        assert b.get("reused") is True
