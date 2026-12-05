# Iter 321 — Customer list sorts (due/new/old/vip/wallet) + Schedule-service-from-list (create SR + schedule + task).
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
T = "tenant_rescigo_default"
PKG = "30072fe4-af87-4e6b-bd92-802d347bfdeb"
TIERS = {"vvip": 3, "vip": 2, "priority": 1}
today_ist = (datetime.now(timezone.utc) + timedelta(hours=5.5)).date().isoformat()


@pytest.fixture(scope="module")
def s():
    import sys
    sys.path.insert(0, "/app/backend")
    from core import create_access_token
    u = db.users.find_one({"role": "superadmin", "tenant_id": T, "deleted_at": None}, {"_id": 0})
    ses = requests.Session()
    ses.headers.update({"Authorization": f"Bearer {create_access_token(u['id'], u['email'], u['role'], T)}"})
    return ses


@pytest.fixture(scope="module")
def seed():
    run = uuid.uuid4().hex[:6]
    zw = db.customers.find_one({"tenant_id": T, "status": "active", "zone_id": {"$nin": [None, ""]}},
                               {"_id": 0, "zone_id": 1, "ward_id": 1})
    cid = f"TEST_cust_i321_{run}"
    db.customers.insert_one({"id": cid, "tenant_id": T, "name": f"TEST_Sched {run}", "phone": "85" + str(uuid.uuid4().int)[:8],
                             "status": "active", "customer_code": f"TESTSC{run}", "package_id": PKG,
                             "zone_id": zw["zone_id"], "ward_id": zw["ward_id"], "priority_tier": "vvip",
                             "wallet_balance": 987654.5, "latitude": 10.52, "longitude": 76.21,
                             "created_at": datetime.now(timezone.utc).isoformat(),
                             "updated_at": datetime.now(timezone.utc).isoformat()})
    sid = f"TEST_staff_i321_{run}"
    db.field_staff.insert_one({"id": sid, "tenant_id": T, "name": f"TEST_Staff {run}", "phone": "86" + str(uuid.uuid4().int)[:8],
                               "status": "active", "role": "field_staff", "created_at": datetime.now(timezone.utc).isoformat()})
    db.customers.update_one({"id": cid}, {"$set": {"responsible_field_staff_id": sid}})
    st = {"cid": cid, "sid": sid, "srs": []}
    yield st
    for rid in st["srs"]:
        db.tasks.delete_many({"service_request_id": rid})
        db.service_requests.delete_one({"id": rid})
    db.customers.delete_one({"id": cid})
    db.field_staff.delete_one({"id": sid})


def _list(s, sort):
    r = s.get(f"{BASE_URL}/api/customers", params={"sort_by": sort}, timeout=120)
    assert r.status_code == 200, r.text
    return r.json()


class TestSorts:
    def test_due_desc(self, s):
        rows = _list(s, "due_desc")
        a = [r["customer_due"]["amount"] for r in rows]
        assert a == sorted(a, reverse=True) and a[0] > 0
        assert "latest_date" in rows[0]["customer_due"]

    def test_due_newest(self, s):
        rows = _list(s, "due_newest")
        k = [(r["customer_due"]["amount"] > 0, r["customer_due"].get("latest_date") or "") for r in rows]
        assert k == sorted(k, reverse=True)
        assert rows[0]["customer_due"]["amount"] > 0 and rows[0]["customer_due"]["latest_date"]

    def test_customers_new_old(self, s):
        n = [str(r.get("created_at") or "") for r in _list(s, "customers_new")]
        assert n == sorted(n, reverse=True)
        o = [str(r.get("created_at") or "9999") for r in _list(s, "customers_old")]
        assert o == sorted(o)

    def test_vip_first(self, s, seed):
        rows = _list(s, "vip_first")
        w = [TIERS.get(str(r.get("priority_tier") or "").lower(), 0) for r in rows]
        assert w == sorted(w, reverse=True) and w[0] == 3
        assert seed["cid"] in [r["id"] for r in rows[:5]]

    def test_wallet_desc(self, s, seed):
        rows = _list(s, "wallet_desc")
        w = [float(r.get("wallet_balance") or 0) for r in rows]
        assert w == sorted(w, reverse=True)
        assert rows[0]["id"] == seed["cid"] and rows[0]["wallet_balance"] == 987654.5
        assert rows[0]["responsible_field_staff_id"] == seed["sid"]

    def test_invalid_sort_falls_back(self, s):
        r = s.get(f"{BASE_URL}/api/customers", params={"sort_by": "bogus", "limit": 5}, timeout=60)
        assert r.status_code == 200 and len(r.json()) <= 5


class TestScheduleFlow:
    def _create(self, s, seed, date):
        r = s.post(f"{BASE_URL}/api/service-requests", json={
            "customer_id": seed["cid"], "package_id": PKG, "service_category": "bulk_pickup",
            "service_category_type": "home_service", "preferred_date": date, "preferred_slot": "09:00-12:00",
            "priority": "NORMAL", "description": "TEST_ iter321", "override_date": True, "source": "admin"}, timeout=60)
        assert r.status_code in (200, 201), r.text
        sr = r.json()
        seed["srs"].append(sr["id"])
        assert sr.get("request_no") and sr["status"] == "NEW"
        return sr

    def test_schedule_with_staff_creates_task(self, s, seed):
        sr = self._create(s, seed, today_ist)
        r = s.post(f"{BASE_URL}/api/service-requests/{sr['id']}/schedule", json={
            "scheduled_date": today_ist, "scheduled_slot": "09:00-12:00",
            "assigned_staff_id": seed["sid"], "auto_create_task": True}, timeout=60)
        assert r.status_code == 200, r.text
        tid = r.json()["task_id"]
        assert tid
        g = s.get(f"{BASE_URL}/api/service-requests/{sr['id']}", timeout=60).json()
        g = g.get("request", g) if isinstance(g, dict) else g
        assert g["status"] == "SCHEDULED" and g["assigned_staff_id"] == seed["sid"]
        t = db.tasks.find_one({"id": tid}, {"_id": 0})
        assert t["assigned_staff_id"] == seed["sid"] and t["date"] == today_ist and t["service_request_id"] == sr["id"]

    def test_schedule_without_staff(self, s, seed):
        d = (datetime.now(timezone.utc) + timedelta(hours=5.5, days=1)).date().isoformat()
        sr = self._create(s, seed, d)
        r = s.post(f"{BASE_URL}/api/service-requests/{sr['id']}/schedule", json={
            "scheduled_date": d, "scheduled_slot": None, "assigned_staff_id": None, "auto_create_task": False}, timeout=60)
        assert r.status_code == 200, r.text
        assert r.json()["task_id"] is None
        sr2 = db.service_requests.find_one({"id": sr["id"]}, {"_id": 0})
        assert sr2["status"] == "SCHEDULED" and sr2.get("assigned_staff_id") is None
        # cancel (cleanup path the UI flow requires)
        c = s.post(f"{BASE_URL}/api/service-requests/{sr['id']}/cancel", json={"reason": "TEST cleanup"}, timeout=60)
        assert c.status_code == 200, c.text
