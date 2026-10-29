"""Iter 271 · field staff: scope=all blocked (list + exports), comment authz on foreign tasks; admin unaffected."""
import os
import sys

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
STAFF = mdb.field_staff.find_one({"tenant_id": TID, "status": {"$nin": ["inactive", "deleted"]}, "deleted_at": None}, {"_id": 0})
H = {"Authorization": f"Bearer {create_access_token(SUPER['id'], SUPER['email'], SUPER['role'], TID)}"}
SH = {"Authorization": f"Bearer {create_staff_token(STAFF['id'], STAFF.get('phone', ''), TID)}"}
CREATED = []


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    for tid in CREATED:
        mdb.crm_tasks.delete_one({"id": tid})
        mdb.notifications.delete_many({"crm_task_id": tid})


def _task(headers=H, **kw):
    r = requests.post(f"{BASE}/crm-tasks", headers=headers, json={"text": "TEST_271 task", **kw}, timeout=20)
    assert r.status_code == 200, r.text
    CREATED.append(r.json()["id"])
    return r.json()


# scope=all blocked for field staff
@pytest.mark.parametrize("path", ["/crm-tasks?scope=all", "/crm-tasks/export.csv?scope=all", "/crm-tasks/export.pdf?scope=all"])
def test_field_staff_scope_all_forbidden(path):
    r = requests.get(BASE + path, headers=SH, timeout=30)
    assert r.status_code == 403, r.text
    assert "own tasks" in r.json().get("detail", "")


# export default scope is "all" → field staff without scope also blocked
def test_field_staff_export_default_scope_forbidden():
    r = requests.get(f"{BASE}/crm-tasks/export.csv", headers=SH, timeout=30)
    assert r.status_code == 403


# field staff own scopes still work
@pytest.mark.parametrize("scope", ["mine", "created"])
def test_field_staff_own_scopes_ok(scope):
    r = requests.get(f"{BASE}/crm-tasks?scope={scope}", headers=SH, timeout=30)
    assert r.status_code == 200, r.text
    assert "tasks" in r.json()


def test_field_staff_mine_export_ok():
    r = requests.get(f"{BASE}/crm-tasks/export.csv?scope=mine", headers=SH, timeout=30)
    assert r.status_code == 200
    assert "Task #" in r.text


# admin still sees all
@pytest.mark.parametrize("path", ["/crm-tasks?scope=all", "/crm-tasks/export.csv?scope=all", "/crm-tasks/export.pdf?scope=all"])
def test_admin_scope_all_ok(path):
    r = requests.get(BASE + path, headers=H, timeout=60)
    assert r.status_code == 200, r.text[:200]


# comment authz
def test_field_staff_comment_on_foreign_task_404():
    t = _task(assignee_ids=[SUPER["id"]])
    r = requests.post(f"{BASE}/crm-tasks/{t['id']}/comments", headers=SH, json={"text": "TEST_271 sneaky"}, timeout=20)
    assert r.status_code == 404
    doc = mdb.crm_tasks.find_one({"id": t["id"]}, {"_id": 0, "comments": 1})
    assert doc["comments"] == []


def test_field_staff_comment_on_assigned_task_200():
    t = _task(assignee_ids=[STAFF["id"]])
    r = requests.post(f"{BASE}/crm-tasks/{t['id']}/comments", headers=SH, json={"text": "TEST_271 mine"}, timeout=20)
    assert r.status_code == 200, r.text
    assert r.json()["comments"][-1]["text"] == "TEST_271 mine"


def test_field_staff_comment_on_created_task_200():
    t = _task(headers=SH, assignee_ids=[SUPER["id"]])
    r = requests.post(f"{BASE}/crm-tasks/{t['id']}/comments", headers=SH, json={"text": "TEST_271 created"}, timeout=20)
    assert r.status_code == 200, r.text


def test_admin_comment_on_any_task_200():
    t = _task(headers=SH, assignee_ids=[STAFF["id"]])
    r = requests.post(f"{BASE}/crm-tasks/{t['id']}/comments", headers=H, json={"text": "TEST_271 admin"}, timeout=20)
    assert r.status_code == 200, r.text


def test_field_staff_patch_foreign_task_403():
    t = _task(assignee_ids=[SUPER["id"]])
    r = requests.patch(f"{BASE}/crm-tasks/{t['id']}", headers=SH, json={"status": "completed"}, timeout=20)
    assert r.status_code == 403
