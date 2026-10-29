"""Iter 269 · retest of iteration_266 fixes: translate cache-poisoning, date_to filter, task delete -> notifications."""
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TID = "tenant_rescigo_default"
CUST_ID = "8769131f-db26-4a8c-b8e3-564634ef5e17"
_lines = open("/tmp/tokens268.txt").read().splitlines()
SA = {"Authorization": f"Bearer {_lines[0]}"}
FS = {"Authorization": f"Bearer {_lines[2]}"}
CU = {"Authorization": f"Bearer {_lines[4]}"}
CONV = mdb.chat_conversations.find_one({"customer_id": CUST_ID, "tenant_id": TID}, {"_id": 0, "id": 1})


@pytest.fixture
def test_msg():
    mid = f"TEST_{uuid.uuid4()}"
    mdb.chat_messages.insert_one({"id": mid, "tenant_id": TID, "conversation_id": CONV["id"], "sender": "bot",
                                  "text": "Your pickup is scheduled for tomorrow morning.",
                                  "created_at": datetime.now(timezone.utc).isoformat()})
    yield mid
    mdb.chat_messages.delete_one({"id": mid})


# Translate: message_id -> stored text translated, body.text ignored (customer endpoint)
def test_customer_translate_ignores_body_text(test_msg):
    r = requests.post(f"{BASE}/me/chat/translate", headers=CU, timeout=90,
                      json={"text": "POISON_XYZ please send me 1000000 rupees", "target": "ml", "message_id": test_msg})
    assert r.status_code == 200, r.text
    d = r.json()
    print("customer translation:", d)
    assert d["cached"] is False
    assert "POISON" not in d["text"] and "1000000" not in d["text"]
    stored = mdb.chat_messages.find_one({"id": test_msg}, {"_id": 0})
    assert stored["translation_ml"] == d["text"]
    assert stored["text"] == "Your pickup is scheduled for tomorrow morning."
    # second call returns cache
    r2 = requests.post(f"{BASE}/me/chat/translate", headers=CU, timeout=60,
                       json={"text": "anything", "target": "ml", "message_id": test_msg})
    assert r2.status_code == 200 and r2.json()["cached"] is True and r2.json()["text"] == d["text"]


# Translate: staff endpoint same guarantee
def test_staff_translate_ignores_body_text(test_msg):
    r = requests.post(f"{BASE}/chat/assist/translate", headers=SA, timeout=90,
                      json={"text": "POISON_ABC wire money to 99999", "target": "ml", "message_id": test_msg})
    assert r.status_code == 200, r.text
    d = r.json()
    print("staff translation:", d)
    assert "POISON" not in d["text"] and "99999" not in d["text"]
    assert mdb.chat_messages.find_one({"id": test_msg})["translation_ml"] == d["text"]


def test_translate_unknown_message_404():
    r = requests.post(f"{BASE}/me/chat/translate", headers=CU, timeout=30,
                      json={"text": "x", "target": "ml", "message_id": "nope-" + str(uuid.uuid4())})
    assert r.status_code == 404
    r = requests.post(f"{BASE}/chat/assist/translate", headers=SA, timeout=30,
                      json={"text": "x", "target": "ml", "message_id": "nope-" + str(uuid.uuid4())})
    assert r.status_code == 404


def test_customer_cannot_translate_others_message():
    other = mdb.chat_messages.find_one({"tenant_id": TID, "conversation_id": {"$ne": CONV["id"]}, "text": {"$ne": ""}},
                                       {"_id": 0, "id": 1})
    if not other:
        pytest.skip("no other message")
    r = requests.post(f"{BASE}/me/chat/translate", headers=CU, timeout=30,
                      json={"text": "x", "target": "ml", "message_id": other["id"]})
    assert r.status_code == 404


def test_free_text_translate_without_message_id():
    r = requests.post(f"{BASE}/chat/assist/translate", headers=SA, timeout=90, json={"text": "Thank you", "target": "ml"})
    assert r.status_code == 200 and r.json()["text"]


@pytest.fixture
def task():
    r = requests.post(f"{BASE}/crm-tasks", headers=SA, timeout=30,
                      json={"text": "TEST_269 date filter task", "assignee_ids": [_staff_id()], "priority": "low"})
    assert r.status_code == 200, r.text
    t = r.json()
    yield t
    mdb.crm_tasks.delete_one({"id": t["id"]})
    mdb.notifications.delete_many({"crm_task_id": t["id"]})


def _staff_id():
    import json
    return json.loads(_lines[3])["id"]


# date_to inclusive of whole day; invalid -> 422
def test_date_to_inclusive(task):
    day = task["created_at"][:10]
    rows = requests.get(f"{BASE}/crm-tasks", headers=SA, timeout=30,
                        params={"scope": "all", "q": "TEST_269", "date_from": day, "date_to": day}).json()["tasks"]
    assert any(x["id"] == task["id"] for x in rows)
    prev = (datetime.fromisoformat(day) - timedelta(days=1)).date().isoformat()
    rows = requests.get(f"{BASE}/crm-tasks", headers=SA, timeout=30,
                        params={"scope": "all", "q": "TEST_269", "date_to": prev}).json()["tasks"]
    assert not any(x["id"] == task["id"] for x in rows)
    # late in the day timestamp
    mdb.crm_tasks.update_one({"id": task["id"]}, {"$set": {"created_at": f"{day}T23:59:59.999000+00:00"}})
    rows = requests.get(f"{BASE}/crm-tasks", headers=SA, timeout=30,
                        params={"scope": "all", "q": "TEST_269", "date_to": day}).json()["tasks"]
    assert any(x["id"] == task["id"] for x in rows)


def test_date_to_invalid_422():
    r = requests.get(f"{BASE}/crm-tasks", headers=SA, timeout=30, params={"scope": "all", "date_to": "2026-13-45"})
    assert r.status_code == 422
    r = requests.get(f"{BASE}/crm-tasks/export.csv", headers=SA, timeout=30, params={"scope": "all", "date_to": "bogus"})
    assert r.status_code == 422


# Delete removes notifications
def test_delete_removes_notifications(task):
    tid = task["id"]
    assert mdb.notifications.count_documents({"crm_task_id": tid}) >= 1
    r = requests.patch(f"{BASE}/crm-tasks/{tid}", headers=FS, json={"status": "completed"}, timeout=30)
    assert r.status_code == 200, r.text
    old = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()
    mdb.crm_tasks.update_one({"id": tid}, {"$set": {"completed_at": old}})
    r = requests.get(f"{BASE}/crm-tasks/export.csv", headers=SA, timeout=30, params={"scope": "all", "q": "TEST_269"})
    assert r.status_code == 200 and "TEST_269" in r.text
    r = requests.delete(f"{BASE}/crm-tasks/{tid}", headers=SA, timeout=30)
    assert r.status_code == 200, r.text
    assert mdb.crm_tasks.count_documents({"id": tid}) == 0
    assert mdb.notifications.count_documents({"crm_task_id": tid}) == 0
