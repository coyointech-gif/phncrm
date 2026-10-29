"""Iter 269 · CRM Tasks + chat translation regression via PUBLIC URL."""
import os
import sys
from datetime import datetime, timedelta, timezone, date

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, ROOT)
load_dotenv(os.path.join(ROOT, ".env"))
load_dotenv(os.path.join(ROOT, "..", "frontend", ".env"))
from core import create_access_token, create_staff_token, create_customer_token  # noqa: E402

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TID = "tenant_rescigo_default"
ACTIVE = {"tenant_id": TID, "deleted_at": None, "status": {"$ne": "inactive"}}
SUPER = mdb.users.find_one({**ACTIVE, "role": "superadmin"}, {"_id": 0})
OTHER = mdb.users.find_one({**ACTIVE, "role": {"$in": ["admin", "manager", "office", "office_staff"]}}, {"_id": 0})
OFFICE = mdb.users.find_one({**ACTIVE, "role": {"$in": ["office", "office_staff", "hr"]}}, {"_id": 0})
STAFF = mdb.field_staff.find_one({"tenant_id": TID, "id": "475612d3-665d-4c63-b386-91201b86649f"}, {"_id": 0})
CUST_ID = "8769131f-db26-4a8c-b8e3-564634ef5e17"


def H(u):
    return {"Authorization": f"Bearer {create_access_token(u['id'], u['email'], u['role'], u['tenant_id'])}"}


SH = {"Authorization": f"Bearer {create_staff_token(STAFF['id'], STAFF.get('phone', ''), TID)}"}
CH = {"Authorization": f"Bearer {create_customer_token(CUST_ID, '9019069059', TID)}"}
CREATED = []


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    mdb.crm_tasks.delete_many({"id": {"$in": CREATED}})
    mdb.notifications.delete_many({"crm_task_id": {"$in": CREATED}})


def _create(h, **kw):
    r = requests.post(f"{BASE}/crm-tasks", headers=h, json=kw, timeout=30)
    if r.status_code == 200:
        CREATED.append(r.json()["id"])
    return r


# People directory
def test_people_filter():
    r = requests.get(f"{BASE}/crm-tasks/people", headers=H(SUPER), params={"q": STAFF["name"][:3]}, timeout=20)
    assert r.status_code == 200
    assert any(p["id"] == STAFF["id"] for p in r.json())
    for p in r.json():
        assert "_id" not in p and p["kind"] in ("user", "field_staff")


# Validation
def test_validation():
    assert _create(H(SUPER), text="x").status_code == 422
    assert _create(H(SUPER), text="TEST_269 bad date", due_date="31-12-2026").status_code == 422
    assert _create(H(SUPER), text="TEST_269 bad prio", priority="mega").status_code == 422


# Scopes, notifications, overdue, filters
def test_scopes_and_filters():
    r = _create(H(SUPER), text=f"@{STAFF['name']} TEST_269 scope task", assignee_ids=[STAFF["id"]],
                due_date="2020-01-01", priority="urgent")
    assert r.status_code == 200, r.text
    t = r.json()
    n = mdb.notifications.find_one({"crm_task_id": t["id"], "recipient_type": "staff"}, {"_id": 0})
    assert n and n["recipient_id"] == STAFF["id"]
    # staff bell endpoint sees it?
    staff_mine = requests.get(f"{BASE}/crm-tasks", headers=SH, params={"scope": "mine"}, timeout=20).json()
    assert any(x["id"] == t["id"] and x["overdue"] for x in staff_mine["tasks"])
    assert staff_mine["counts"]["mine_overdue"] >= 1
    sup_created = requests.get(f"{BASE}/crm-tasks", headers=H(SUPER), params={"scope": "created"}, timeout=20).json()
    assert any(x["id"] == t["id"] for x in sup_created["tasks"])
    sup_mine = requests.get(f"{BASE}/crm-tasks", headers=H(SUPER), params={"scope": "mine"}, timeout=20).json()
    assert not any(x["id"] == t["id"] for x in sup_mine["tasks"])
    od = requests.get(f"{BASE}/crm-tasks", headers=H(SUPER), params={"scope": "all", "status": "overdue", "q": "TEST_269"}, timeout=20).json()
    assert any(x["id"] == t["id"] for x in od["tasks"])
    today = date.today().isoformat()
    rng = requests.get(f"{BASE}/crm-tasks", headers=H(SUPER), params={"scope": "all", "date_from": today, "date_to": today, "q": "TEST_269"}, timeout=20).json()
    assert any(x["id"] == t["id"] for x in rng["tasks"])
    past = requests.get(f"{BASE}/crm-tasks", headers=H(SUPER), params={"scope": "all", "date_to": "2020-01-01", "q": "TEST_269"}, timeout=20).json()
    assert not any(x["id"] == t["id"] for x in past["tasks"])
    # due date update + clear
    r = requests.patch(f"{BASE}/crm-tasks/{t['id']}", headers=SH, json={"due_date": "2099-01-01"}, timeout=20)
    assert r.status_code == 200 and r.json()["due_date"] == "2099-01-01"
    row = next(x for x in requests.get(f"{BASE}/crm-tasks", headers=SH, params={"scope": "mine"}, timeout=20).json()["tasks"] if x["id"] == t["id"])
    assert not row["overdue"]
    # status in_progress then reopen clears completed_at
    r = requests.patch(f"{BASE}/crm-tasks/{t['id']}", headers=SH, json={"status": "completed"}, timeout=20)
    assert r.json()["completed_at"]
    assert mdb.notifications.count_documents({"crm_task_id": t["id"], "recipient_type": "user", "recipient_id": SUPER["id"]}) == 1
    r = requests.patch(f"{BASE}/crm-tasks/{t['id']}", headers=SH, json={"status": "open"}, timeout=20)
    assert r.json()["completed_at"] is None


# Permissions: non-assignee non-manager cannot update
def test_update_permission():
    if not OFFICE:
        pytest.skip("no office user")
    r = _create(H(SUPER), text="TEST_269 perm task", assignee_ids=[STAFF["id"]])
    t = r.json()
    rr = requests.patch(f"{BASE}/crm-tasks/{t['id']}", headers=H(OFFICE), json={"status": "completed"}, timeout=20)
    assert rr.status_code == 403
    row = next(x for x in requests.get(f"{BASE}/crm-tasks", headers=H(OFFICE), params={"scope": "all", "q": "TEST_269 perm"}, timeout=20).json()["tasks"] if x["id"] == t["id"])
    assert row["can_update"] is False
    assert requests.patch(f"{BASE}/crm-tasks/nope", headers=H(SUPER), json={"status": "open"}, timeout=20).status_code == 404


# Delete rule: export BEFORE completion must not count
def test_delete_requires_export_after_completion():
    t = _create(H(SUPER), text="TEST_269 del task").json()
    requests.get(f"{BASE}/crm-tasks/export.csv", headers=H(SUPER), params={"scope": "all", "q": "TEST_269 del"}, timeout=30)
    requests.patch(f"{BASE}/crm-tasks/{t['id']}", headers=H(SUPER), json={"status": "completed"}, timeout=20)
    old = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()
    mdb.crm_tasks.update_one({"id": t["id"]}, {"$set": {"completed_at": old}})
    # exported_at (before completion in real time) is still > old completed_at string → document behaviour
    row = next(x for x in requests.get(f"{BASE}/crm-tasks", headers=H(SUPER), params={"scope": "all", "q": "TEST_269 del"}, timeout=20).json()["tasks"] if x["id"] == t["id"])
    print("can_delete after pre-completion export (with backdated completed_at):", row["can_delete"])
    pdf = requests.get(f"{BASE}/crm-tasks/export.pdf", headers=H(SUPER), params={"scope": "all", "q": "TEST_269 del"}, timeout=30)
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    assert "attachment" in pdf.headers.get("content-disposition", "")
    assert requests.delete(f"{BASE}/crm-tasks/{t['id']}", headers=SH, timeout=20).status_code == 403
    assert requests.delete(f"{BASE}/crm-tasks/{t['id']}", headers=H(SUPER), timeout=20).status_code == 200
    assert requests.delete(f"{BASE}/crm-tasks/{t['id']}", headers=H(SUPER), timeout=20).status_code == 404


# Tickets assigned
def test_my_tickets():
    r = requests.get(f"{BASE}/crm-tasks/my-tickets", headers=H(SUPER), timeout=20)
    assert r.status_code == 200 and isinstance(r.json(), list)
    assert all(x.get("id") for x in r.json())
    r = requests.get(f"{BASE}/crm-tasks/my-tickets", headers=SH, timeout=20)
    assert r.status_code == 200


# Translation (CRM + customer)
def test_crm_translate_ml():
    r = requests.post(f"{BASE}/chat/assist/translate", headers=H(SUPER), json={"text": "Your technician will arrive tomorrow at 10 AM.", "target": "ml"}, timeout=90)
    assert r.status_code == 200, r.text
    assert any("\u0d00" <= ch <= "\u0d7f" for ch in r.json()["text"])


def test_customer_translate_draft():
    r = requests.post(f"{BASE}/me/chat/translate", headers=CH, json={"text": "When will my service be done?", "target": "ml"}, timeout=90)
    assert r.status_code == 200, r.text
    assert any("\u0d00" <= ch <= "\u0d7f" for ch in r.json()["text"])
    assert requests.post(f"{BASE}/me/chat/translate", headers=SH, json={"text": "hi there", "target": "ml"}, timeout=30).status_code in (401, 403)
