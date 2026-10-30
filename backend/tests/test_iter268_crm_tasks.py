"""Iter 268 · CRM Tasks + chat Malayalam translation."""
import os
import sys
from datetime import datetime, timedelta, timezone

import requests
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env"))
from core import create_access_token, create_staff_token  # noqa: E402

BASE = "http://localhost:8001/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TID = "tenant_rescigo_default"
ACTIVE = {"tenant_id": TID, "deleted_at": None, "status": {"$ne": "inactive"}}
SUPER = mdb.users.find_one({**ACTIVE, "role": "superadmin"}, {"_id": 0})
OTHER = mdb.users.find_one({**ACTIVE, "role": {"$in": ["admin", "manager", "office", "office_staff"]}}, {"_id": 0})
STAFF = mdb.field_staff.find_one({"tenant_id": TID}, {"_id": 0})


def H(u):
    return {"Authorization": f"Bearer {create_access_token(u['id'], u['email'], u['role'], u['tenant_id'])}"}


SH = {"Authorization": f"Bearer {create_staff_token(STAFF['id'], STAFF.get('phone', ''), TID)}"}


def test_people_both_kinds():
    for h in (H(SUPER), SH):
        r = requests.get(f"{BASE}/crm-tasks/people", headers=h, timeout=20)
        assert r.status_code == 200
        kinds = {p["kind"] for p in r.json()}
        assert "user" in kinds and "field_staff" in kinds


def test_create_assign_update_flow():
    r = requests.post(f"{BASE}/crm-tasks", headers=H(SUPER), timeout=20,
                      json={"text": f"@{STAFF['name']} TEST_268 call customer", "assignee_ids": [STAFF["id"], OTHER["id"]],
                            "due_date": "2020-01-01", "priority": "high"})
    assert r.status_code == 200, r.text
    t = r.json()
    assert t["task_no"].startswith("TSK-") and len(t["assignees"]) == 2
    assert mdb.notifications.count_documents({"crm_task_id": t["id"], "recipient_type": "staff", "recipient_id": STAFF["id"]}) == 1
    assert mdb.notifications.count_documents({"crm_task_id": t["id"], "recipient_type": "user", "recipient_id": OTHER["id"]}) == 1
    mine = requests.get(f"{BASE}/crm-tasks", headers=SH, params={"scope": "mine"}, timeout=20).json()
    row = next(x for x in mine["tasks"] if x["id"] == t["id"])
    assert row["overdue"] and row["can_update"] and not row["can_delete"]
    allv = requests.get(f"{BASE}/crm-tasks", headers=H(SUPER), params={"scope": "all", "q": "TEST_268"}, timeout=20).json()
    assert any(x["id"] == t["id"] for x in allv["tasks"])
    assert requests.get(f"{BASE}/crm-tasks", headers=SH, params={"scope": "all"}, timeout=20).status_code == 403
    assert requests.get(f"{BASE}/crm-tasks/export.csv", headers=SH, params={"scope": "all"}, timeout=20).status_code == 403
    r = requests.patch(f"{BASE}/crm-tasks/{t['id']}", headers=SH, json={"status": "completed", "note": "done"}, timeout=20)
    assert r.status_code == 200 and r.json()["completed_at"]
    assert requests.patch(f"{BASE}/crm-tasks/{t['id']}", headers=SH, json={"status": "bogus"}, timeout=20).status_code == 422
    # delete guard: too recent
    assert requests.delete(f"{BASE}/crm-tasks/{t['id']}", headers=H(SUPER), timeout=20).status_code == 400
    old = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()
    mdb.crm_tasks.update_one({"id": t["id"]}, {"$set": {"completed_at": old}})
    assert requests.delete(f"{BASE}/crm-tasks/{t['id']}", headers=H(SUPER), timeout=20).status_code == 400  # not exported
    assert requests.delete(f"{BASE}/crm-tasks/{t['id']}", headers=H(OTHER), timeout=20).status_code == 403
    csv = requests.get(f"{BASE}/crm-tasks/export.csv", headers=H(SUPER), params={"scope": "all", "q": "TEST_268"}, timeout=30)
    assert csv.status_code == 200 and "TEST_268" in csv.text
    pdf = requests.get(f"{BASE}/crm-tasks/export.pdf", headers=H(SUPER), params={"scope": "all", "q": "TEST_268"}, timeout=30)
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    row = next(x for x in requests.get(f"{BASE}/crm-tasks", headers=H(SUPER), params={"scope": "all", "q": "TEST_268"}, timeout=20).json()["tasks"] if x["id"] == t["id"])
    assert row["can_delete"]
    assert requests.delete(f"{BASE}/crm-tasks/{t['id']}", headers=H(SUPER), timeout=20).status_code == 200
    mdb.notifications.delete_many({"crm_task_id": t["id"]})


def test_bad_assignee_and_self_default():
    assert requests.post(f"{BASE}/crm-tasks", headers=SH, json={"text": "x task", "assignee_ids": ["nope"]}, timeout=20).status_code == 400
    r = requests.post(f"{BASE}/crm-tasks", headers=SH, json={"text": "TEST_268 self task"}, timeout=20)
    assert r.status_code == 200 and r.json()["assignee_ids"] == [STAFF["id"]]
    mdb.crm_tasks.delete_one({"id": r.json()["id"]})


def test_my_tickets_and_auth():
    assert requests.get(f"{BASE}/crm-tasks/my-tickets", headers=H(OTHER), timeout=20).status_code == 200
    assert requests.get(f"{BASE}/crm-tasks", timeout=20).status_code == 401


def test_customer_translate_scope():
    key = {"tenant_id": TID, "key": "customer_chat_translation"}
    prev = mdb.tenant_settings.find_one(key)
    conv = mdb.chat_conversations.find_one({"tenant_id": TID})
    from core import create_customer_token as _cct
    c0 = mdb.customers.find_one({"id": conv["customer_id"]})
    ch0 = {"Authorization": f"Bearer {_cct(c0['id'], c0.get('phone', ''), TID)}"}
    mdb.tenant_settings.update_one(key, {"$set": {"value": False}}, upsert=True)
    assert requests.get(f"{BASE}/me/chat/translation-enabled", headers=ch0, timeout=10).json()["enabled"] is False
    assert requests.post(f"{BASE}/me/chat/translate", headers=ch0, json={"text": "hi", "target": "ml"}, timeout=10).status_code == 403
    assert requests.put(f"{BASE}/chat/assist/customer-translation", headers=H(OTHER), json={"enabled": True}, timeout=10).status_code == 403
    assert requests.put(f"{BASE}/chat/assist/customer-translation", headers=H(SUPER), json={"enabled": True}, timeout=10).status_code == 200
    assert requests.get(f"{BASE}/me/chat/translation-enabled", headers=ch0, timeout=10).json()["enabled"] is True
    _run_translate_checks(conv)
    if prev:
        mdb.tenant_settings.replace_one(key, prev)
    else:
        mdb.tenant_settings.delete_one(key)


def _run_translate_checks(conv):
    msg = mdb.chat_messages.find_one({"conversation_id": conv["id"], "text": {"$nin": [None, ""]}})
    other = mdb.chat_messages.find_one({"conversation_id": {"$ne": conv["id"]}, "text": {"$nin": [None, ""]}})
    from core import create_customer_token
    c = mdb.customers.find_one({"id": conv["customer_id"]})
    ch = {"Authorization": f"Bearer {create_customer_token(c['id'], c.get('phone', ''), TID)}"}
    if other:
        assert requests.post(f"{BASE}/me/chat/translate", headers=ch, json={"text": "hi", "target": "ml", "message_id": other["id"]}, timeout=60).status_code == 404
    if msg:
        r = requests.post(f"{BASE}/me/chat/translate", headers=ch, json={"text": msg["text"][:200], "target": "ml", "message_id": msg["id"]}, timeout=90)
        assert r.status_code in (200, 502)
