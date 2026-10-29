"""Iter 273 · Security fixes: disabled accounts lose access, HR can't create/edit admins, CSV formula neutralised."""
import os
import sys
import uuid

import requests
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env"))
from core import create_access_token, create_customer_token, create_staff_token, csv_safe_row, hash_password  # noqa: E402

BASE = "http://localhost:8001/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TID = "tenant_rescigo_default"
SUPER = mdb.users.find_one({"tenant_id": TID, "role": "superadmin", "deleted_at": None, "status": {"$ne": "inactive"}}, {"_id": 0})


def H(u):
    return {"Authorization": f"Bearer {create_access_token(u['id'], u['email'], u['role'], TID)}"}


def _mk_user(role, **extra):
    uid = str(uuid.uuid4())
    doc = {"id": uid, "tenant_id": TID, "email": f"sec273_{uid[:6]}@rescigo-sectest.com", "name": f"SEC273 {role}", "role": role,
           "password_hash": hash_password("Passw0rd!x"), "status": "active", "deleted_at": None, "two_factor_enabled": False, **extra}
    mdb.users.insert_one(dict(doc))
    return doc


def test_disabled_user_loses_access_and_cannot_login():
    u = _mk_user("office")
    assert requests.get(f"{BASE}/auth/me", headers=H(u), timeout=10).status_code == 200
    mdb.users.update_one({"id": u["id"]}, {"$set": {"status": "inactive"}})
    assert requests.get(f"{BASE}/auth/me", headers=H(u), timeout=10).status_code == 401
    mdb.users.update_one({"id": u["id"]}, {"$set": {"status": "active", "deleted_at": "2026-01-01T00:00:00+00:00"}})
    assert requests.get(f"{BASE}/auth/me", headers=H(u), timeout=10).status_code == 401
    r = requests.post(f"{BASE}/auth/login", json={"email": u["email"], "password": "Passw0rd!x"}, timeout=10)
    assert r.status_code in (401, 403), r.text
    mdb.users.delete_one({"id": u["id"]})


def test_disabled_staff_and_customer_tokens_rejected():
    sid, cid = str(uuid.uuid4()), str(uuid.uuid4())
    mdb.field_staff.insert_one({"id": sid, "tenant_id": TID, "name": "SEC273 staff", "phone": "9000000273", "status": "inactive"})
    mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": "SEC273 cust", "phone": "9000000274", "status": "active",
                              "deleted_at": "2026-01-01T00:00:00+00:00"})
    st = {"Authorization": f"Bearer {create_staff_token(sid, '9000000273', TID)}"}
    ct = {"Authorization": f"Bearer {create_customer_token(cid, '9000000274', TID)}"}
    assert requests.get(f"{BASE}/crm-tasks/people", headers=st, timeout=10).status_code == 401
    assert requests.post(f"{BASE}/me/app-events", headers=ct, json={"type": "screen", "screen": "/me"}, timeout=10).status_code == 401
    mdb.field_staff.delete_one({"id": sid})
    mdb.customers.delete_one({"id": cid})


def test_hr_cannot_create_or_edit_admin():
    hr = _mk_user("hr")
    adm = _mk_user("admin")
    body = {"name": "SEC273 New", "email": f"sec273_new_{uuid.uuid4().hex[:5]}@rescigo-sectest.com", "phone": "9" + uuid.uuid4().hex[:9].translate(str.maketrans("abcdef", "123456")),
            "role": "admin", "password": "Passw0rd!x"}
    assert requests.post(f"{BASE}/office-staff", headers=H(hr), json=body, timeout=10).status_code == 403
    assert requests.put(f"{BASE}/office-staff/{adm['id']}", headers=H(hr), json={"password": "Hacked123!x"}, timeout=10).status_code == 404
    assert requests.post(f"{BASE}/office-staff/{adm['id']}/deactivate", headers=H(hr), timeout=10).status_code == 404
    roles = [r["key"] for r in requests.get(f"{BASE}/office-staff/available-roles", headers=H(hr), timeout=10).json()["roles"]]
    assert "admin" not in roles
    roles_sa = [r["key"] for r in requests.get(f"{BASE}/office-staff/available-roles", headers=H(SUPER), timeout=10).json()["roles"]]
    assert "admin" in roles_sa
    assert requests.put(f"{BASE}/office-staff/{adm['id']}", headers=H(SUPER), json={"name": "SEC273 renamed"}, timeout=10).status_code == 200
    mdb.users.delete_many({"email": {"$regex": "^sec273_"}})


def test_csv_safe_row():
    assert csv_safe_row(["=HYPERLINK(1)", "+1", "-x", "@a", "ok", -5, 3.2]) == ["'=HYPERLINK(1)", "'+1", "'-x", "'@a", "ok", -5, 3.2]
    r = requests.post(f"{BASE}/crm-tasks", headers=H(SUPER), json={"text": "=1+1 SEC273 formula"}, timeout=10)
    tid = r.json()["id"]
    csv = requests.get(f"{BASE}/crm-tasks/export.csv", headers=H(SUPER), params={"scope": "all", "q": "SEC273"}, timeout=20).text
    assert "'=1+1 SEC273 formula" in csv
    mdb.crm_tasks.delete_one({"id": tid})
