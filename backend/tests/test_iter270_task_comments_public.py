"""Iter 270 · public-URL regression: task comments (@mention→assignee + notifications), prefill/link from ticket & chat, cron reminders."""
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env"))
load_dotenv("/app/frontend/.env")
from core import create_access_token, create_staff_token  # noqa: E402

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TID = "tenant_rescigo_default"
ACTIVE = {"tenant_id": TID, "deleted_at": None, "status": {"$ne": "inactive"}}
SUPER = mdb.users.find_one({**ACTIVE, "role": "superadmin", "email": "hello.reactdm@gmail.com"}, {"_id": 0}) \
    or mdb.users.find_one({**ACTIVE, "role": "superadmin"}, {"_id": 0})
OTHER = mdb.users.find_one({**ACTIVE, "role": {"$in": ["manager", "office", "office_staff"]}}, {"_id": 0})
STAFF = mdb.field_staff.find_one({"tenant_id": TID, "status": {"$nin": ["inactive", "deleted"]}, "deleted_at": None}, {"_id": 0})
H = {"Authorization": f"Bearer {create_access_token(SUPER['id'], SUPER['email'], SUPER['role'], TID)}"}
OH = {"Authorization": f"Bearer {create_access_token(OTHER['id'], OTHER['email'], OTHER['role'], TID)}"}
SH = {"Authorization": f"Bearer {create_staff_token(STAFF['id'], STAFF.get('phone', ''), TID)}"}
IST = timezone(timedelta(hours=5, minutes=30))
CREATED = []


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    for tid in CREATED:
        mdb.crm_tasks.delete_one({"id": tid})
        mdb.notifications.delete_many({"crm_task_id": tid})


def _task(headers=H, **kw):
    r = requests.post(f"{BASE}/crm-tasks", headers=headers, json={"text": "TEST_270 task", **kw}, timeout=20)
    assert r.status_code == 200, r.text
    CREATED.append(r.json()["id"])
    return r.json()


# Comments: mention adds assignee, notifications to new + existing + creator
def test_comment_flow_and_notifications():
    t = _task(assignee_ids=[STAFF["id"]])
    r = requests.post(f"{BASE}/crm-tasks/{t['id']}/comments", headers=H, timeout=20,
                      json={"text": f"@{OTHER['name']} please help", "mention_ids": [OTHER["id"]]})
    assert r.status_code == 200, r.text
    d = r.json()
    assert OTHER["id"] in d["assignee_ids"] and STAFF["id"] in d["assignee_ids"]
    assert d["comments"][0]["text"] == f"@{OTHER['name']} please help"
    assert d["comments"][0]["mentions"][0]["id"] == OTHER["id"]
    assert "_id" not in d
    # mentioned user: bell + My tasks
    nb = requests.get(f"{BASE}/notifications/me", headers=OH, timeout=20).json()
    rows = nb if isinstance(nb, list) else nb.get("items") or nb.get("notifications") or []
    assert any(n.get("crm_task_id") == t["id"] and n["subject"].startswith("Added to task") for n in rows), rows[:3]
    mine = requests.get(f"{BASE}/crm-tasks", headers=OH, params={"scope": "mine"}, timeout=20).json()
    assert any(x["id"] == t["id"] for x in mine["tasks"])
    # existing staff assignee gets 'New comment on'
    sn = requests.get(f"{BASE}/staff-app/notifications", headers=SH, timeout=20).json()
    srows = sn if isinstance(sn, list) else sn.get("items") or sn.get("notifications") or []
    assert any(n.get("crm_task_id") == t["id"] and n["subject"].startswith("New comment on") for n in srows)
    # creator (actor) not notified about own comment
    assert mdb.notifications.count_documents({"crm_task_id": t["id"], "recipient_id": SUPER["id"]}) == 0
    # staff replies → creator + OTHER get 'New comment on'
    r2 = requests.post(f"{BASE}/crm-tasks/{t['id']}/comments", headers=SH, json={"text": "on it"}, timeout=20)
    assert r2.status_code == 200 and len(r2.json()["comments"]) == 2
    assert mdb.notifications.count_documents({"crm_task_id": t["id"], "recipient_id": SUPER["id"], "subject": {"$regex": "^New comment"}}) == 1
    assert mdb.notifications.count_documents({"crm_task_id": t["id"], "recipient_id": OTHER["id"], "subject": {"$regex": "^New comment"}}) == 1
    # persistence
    allr = requests.get(f"{BASE}/crm-tasks", headers=H, params={"scope": "all", "q": t["task_no"]}, timeout=20).json()
    got = next(x for x in allr["tasks"] if x["id"] == t["id"])
    assert len(got["comments"]) == 2 and len(got["assignees"]) == 2


def test_comment_validation():
    t = _task()
    assert requests.post(f"{BASE}/crm-tasks/{t['id']}/comments", headers=H, json={"text": ""}, timeout=20).status_code == 422
    assert requests.post(f"{BASE}/crm-tasks/{t['id']}/comments", headers=H, json={"text": "x", "mention_ids": ["nope"]}, timeout=20).status_code == 400
    assert requests.post(f"{BASE}/crm-tasks/nope/comments", headers=H, json={"text": "x"}, timeout=20).status_code == 404
    assert requests.post(f"{BASE}/crm-tasks/{t['id']}/comments", json={"text": "x"}, timeout=20).status_code == 401
    # re-mentioning an existing assignee doesn't duplicate
    r = requests.post(f"{BASE}/crm-tasks/{t['id']}/comments", headers=H, json={"text": "me", "mention_ids": [SUPER["id"]]}, timeout=20)
    assert r.status_code == 200 and r.json()["assignee_ids"].count(SUPER["id"]) == 1


def test_prefill_ticket_and_chat():
    tk = mdb.tickets.find_one({"tenant_id": TID, "customer_name": {"$nin": [None, ""]}}, {"_id": 0})
    r = requests.get(f"{BASE}/crm-tasks/prefill", headers=H, params={"ticket_id": tk["id"]}, timeout=20)
    assert r.status_code == 200
    p = r.json()
    assert p["link"]["kind"] == "ticket" and p["link"]["ref"] == tk["ticket_no"] and tk["ticket_no"] in p["text"]
    assert p["link"]["customer_name"] == tk["customer_name"]
    t = _task(text=p["text"], link={"kind": "ticket", "id": tk["id"]})
    assert t["link"]["customer_id"] == tk.get("customer_id")
    msg = mdb.chat_messages.find_one({"tenant_id": TID, "text": {"$nin": [None, ""]}}, {"_id": 0})
    r = requests.get(f"{BASE}/crm-tasks/prefill", headers=H, params={"message_id": msg["id"]}, timeout=20)
    assert r.status_code == 200 and r.json()["link"]["kind"] == "chat" and r.json()["link"]["conversation_id"] == msg["conversation_id"]
    assert requests.get(f"{BASE}/crm-tasks/prefill", headers=H, timeout=20).status_code == 400
    assert requests.get(f"{BASE}/crm-tasks/prefill", headers=H, params={"message_id": "nope"}, timeout=20).status_code == 404
    bad = requests.post(f"{BASE}/crm-tasks", headers=H, json={"text": "TEST_270 x", "link": {"kind": "ticket", "id": "nope"}}, timeout=20)
    assert bad.status_code == 404
    bad2 = requests.post(f"{BASE}/crm-tasks", headers=H, json={"text": "TEST_270 x", "link": {"kind": "foo", "id": "x"}}, timeout=20)
    assert bad2.status_code == 422


def test_cron_reminders_public():
    assert requests.post(f"{BASE}/cron/task-reminders", timeout=10).status_code == 401
    assert requests.post(f"{BASE}/cron/task-reminders", headers={"Authorization": "Bearer wrong"}, timeout=10).status_code == 401
    assert requests.post(f"{BASE}/cron/task-reminders", headers={"Authorization": os.environ["WEBHOOK_CRON_SECRET"]}, timeout=10).status_code == 401
    today = datetime.now(IST).date()
    t1 = _task(assignee_ids=[STAFF["id"], OTHER["id"]], due_date=today.isoformat())
    t2 = _task(assignee_ids=[STAFF["id"]], due_date=(today - timedelta(days=3)).isoformat())
    _task(assignee_ids=[STAFF["id"]], due_date=(today + timedelta(days=2)).isoformat())  # future → excluded
    mdb.cron_runs.delete_many({"_id": {"$regex": f"^task-reminders:{TID}:"}})
    pre = {"kind": "crm_task_reminder", "created_at": {"$gte": datetime.now(timezone.utc).isoformat()}}
    sec = {"Authorization": f"Bearer {os.environ['WEBHOOK_CRON_SECRET']}", "X-Webhook-Id": "test-270"}
    r = requests.post(f"{BASE}/cron/task-reminders", headers=sec, json={"event": "schedule.triggered", "run_id": "test-270"}, timeout=10)
    assert r.status_code == 200 and r.json() == {"accepted": True}
    time.sleep(3)
    ns = mdb.notifications.find_one({**pre, "recipient_id": STAFF["id"]})
    no = mdb.notifications.find_one({**pre, "recipient_id": OTHER["id"]})
    assert mdb.cron_runs.find_one({"_id": f"task-reminders:{TID}:{today.isoformat()}"})
    # staff may have other pre-existing due tasks; at minimum ours counted
    assert ns and "task(s) due" in ns["subject"] and ns["recipient_type"] == "staff"
    assert t2["task_no"] in ns["body"] or "…" in ns["body"]
    assert no and no["recipient_type"] == "user"
    assert r.status_code == 200
    # only once per IST day
    r = requests.post(f"{BASE}/cron/task-reminders", headers=sec, json={}, timeout=10)
    assert r.status_code == 200
    time.sleep(2)
    assert mdb.notifications.count_documents({**pre, "recipient_id": STAFF["id"]}) == 1
    # non-dict body → 400
    assert requests.post(f"{BASE}/cron/task-reminders", headers=sec, json=[1], timeout=10).status_code == 400
    mdb.notifications.delete_many(pre)
    mdb.cron_runs.delete_many({"_id": {"$regex": f"^task-reminders:{TID}:"}})
    assert t1
