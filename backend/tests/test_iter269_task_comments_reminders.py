"""Iter 269 · CRM task comments (@mention adds assignee), prefill from ticket/chat, 9:10 IST due reminders cron."""
import os
import sys
import time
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
H = {"Authorization": f"Bearer {create_access_token(SUPER['id'], SUPER['email'], SUPER['role'], TID)}"}
SH = {"Authorization": f"Bearer {create_staff_token(STAFF['id'], STAFF.get('phone', ''), TID)}"}
IST = timezone(timedelta(hours=5, minutes=30))


def _task(**kw):
    r = requests.post(f"{BASE}/crm-tasks", headers=H, json={"text": "TEST_269 task", **kw}, timeout=20)
    assert r.status_code == 200, r.text
    return r.json()


def _cleanup(t):
    mdb.crm_tasks.delete_one({"id": t["id"]})
    mdb.notifications.delete_many({"crm_task_id": t["id"]})


def test_comment_mention_adds_assignee():
    t = _task(assignee_ids=[STAFF["id"]])
    r = requests.post(f"{BASE}/crm-tasks/{t['id']}/comments", headers=SH, timeout=20,
                      json={"text": f"@{OTHER['name']} can you help", "mention_ids": [OTHER["id"]]})
    assert r.status_code == 200, r.text
    d = r.json()
    assert OTHER["id"] in d["assignee_ids"] and len(d["comments"]) == 1
    assert mdb.notifications.count_documents({"crm_task_id": t["id"], "recipient_id": OTHER["id"]}) >= 1
    assert mdb.notifications.count_documents({"crm_task_id": t["id"], "recipient_id": SUPER["id"]}) == 1  # creator notified
    assert requests.post(f"{BASE}/crm-tasks/{t['id']}/comments", headers=SH, json={"text": "x", "mention_ids": ["nope"]}, timeout=20).status_code == 400
    mine = requests.get(f"{BASE}/crm-tasks", headers={"Authorization": f"Bearer {create_access_token(OTHER['id'], OTHER['email'], OTHER['role'], TID)}"},
                        params={"scope": "mine"}, timeout=20).json()
    assert any(x["id"] == t["id"] for x in mine["tasks"])
    _cleanup(t)


def test_prefill_and_link():
    tk = mdb.tickets.find_one({"tenant_id": TID}, {"_id": 0})
    r = requests.get(f"{BASE}/crm-tasks/prefill", headers=H, params={"ticket_id": tk["id"]}, timeout=20)
    assert r.status_code == 200 and r.json()["link"]["kind"] == "ticket" and tk["ticket_no"] in r.json()["text"]
    t = _task(link={"kind": "ticket", "id": tk["id"]})
    assert t["link"]["ref"] == tk["ticket_no"] and t["link"]["customer_id"] == tk.get("customer_id")
    _cleanup(t)
    msg = mdb.chat_messages.find_one({"tenant_id": TID, "text": {"$nin": [None, ""]}}, {"_id": 0})
    r = requests.get(f"{BASE}/crm-tasks/prefill", headers=H, params={"message_id": msg["id"]}, timeout=20)
    assert r.status_code == 200 and r.json()["link"]["kind"] == "chat"
    assert requests.get(f"{BASE}/crm-tasks/prefill", headers=H, params={"ticket_id": "nope"}, timeout=20).status_code == 404


def test_cron_auth_and_reminders():
    assert requests.post(f"{BASE}/cron/task-reminders", timeout=10).status_code == 401
    assert requests.post(f"{BASE}/cron/task-reminders", headers={"Authorization": "Bearer wrong"}, timeout=10).status_code == 401
    today = datetime.now(IST).date()
    t1 = _task(assignee_ids=[STAFF["id"]], due_date=today.isoformat())
    t2 = _task(assignee_ids=[STAFF["id"]], due_date=(today - timedelta(days=2)).isoformat())
    mdb.cron_runs.delete_many({"_id": {"$regex": f"^task-reminders:{TID}:"}})
    mdb.notifications.delete_many({"kind": "crm_task_reminder", "recipient_id": STAFF["id"]})
    sec = {"Authorization": f"Bearer {os.environ['WEBHOOK_CRON_SECRET']}", "X-Webhook-Id": "test-run-1"}
    r = requests.post(f"{BASE}/cron/task-reminders", headers=sec, json={"event": "schedule.triggered", "run_id": "test-run-1", "data": None}, timeout=10)
    assert r.status_code == 200
    time.sleep(2)
    n = mdb.notifications.find_one({"kind": "crm_task_reminder", "recipient_id": STAFF["id"]})
    assert n and "1 task(s) due" in n["subject"] and "1 overdue" in n["subject"]
    requests.post(f"{BASE}/cron/task-reminders", headers=sec, json={}, timeout=10)
    time.sleep(1.5)
    assert mdb.notifications.count_documents({"kind": "crm_task_reminder", "recipient_id": STAFF["id"]}) == 1  # once per day
    mdb.notifications.delete_many({"kind": "crm_task_reminder"})
    mdb.cron_runs.delete_many({"_id": {"$regex": f"^task-reminders:{TID}:"}})
    _cleanup(t1)
    _cleanup(t2)
