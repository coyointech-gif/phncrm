# Customer alerts API (iter335): bell list/paging, read state, popups, push config/subscribe, admin settings.
import json
import os
import sys
import time

import pytest
import requests
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402
load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
from core import create_access_token, create_customer_token  # noqa: E402

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
CID = "8769131f-db26-4a8c-b8e3-564634ef5e17"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
CT = json.load(open("/tmp/ctok.json"))["token"]
H = {"Authorization": f"Bearer {CT}"}
TEST_EP = "https://fcm.googleapis.com/fcm/send/TEST-iter335-endpoint"


@pytest.fixture(scope="module")
def admin_h():
    u = mdb.users.find_one({"role": "superadmin", "deleted_at": None})
    if not u:
        pytest.skip("no superadmin")
    return {"Authorization": f"Bearer {create_access_token(u['id'], u['email'], u['role'], u['tenant_id'])}"}


@pytest.fixture(scope="module")
def other_h():
    c = mdb.customers.find_one({"id": {"$ne": CID}, "deleted_at": None})
    return {"Authorization": f"Bearer {create_customer_token(c['id'], c.get('phone', ''), c['tenant_id'])}"}


@pytest.fixture(scope="module", autouse=True)
def restore_read_state():
    unread_before = [a["id"] for a in mdb.customer_alerts.find({"customer_id": CID, "read_at": None}, {"id": 1})]
    yield
    mdb.customer_alerts.update_many({"id": {"$in": unread_before}}, {"$set": {"read_at": None}})
    mdb.customer_alerts.delete_many({"customer_id": CID, "ref_type": "test"})
    mdb.webpush_subscriptions.delete_many({"endpoint": TEST_EP})


def test_list_alerts_shape():
    r = requests.get(f"{BASE}/me/alerts", headers=H, timeout=30)
    assert r.status_code == 200
    d = r.json()
    assert isinstance(d["items"], list) and isinstance(d["unread"], int) and "has_more" in d
    ts = [a["created_at"] for a in d["items"]]
    assert ts == sorted(ts, reverse=True)
    for a in d["items"]:
        assert "dedupe_key" not in a and "_id" not in a and "push" not in a


def test_test_alert_and_unread_and_paging():
    before = requests.get(f"{BASE}/me/alerts/unread-count", headers=H, timeout=30).json()["unread"]
    r = requests.post(f"{BASE}/me/alerts/test", headers=H, timeout=30)
    assert r.status_code == 200 and r.json()["ok"] is True
    after = requests.get(f"{BASE}/me/alerts/unread-count", headers=H, timeout=30).json()["unread"]
    assert after >= before + 1
    items = requests.get(f"{BASE}/me/alerts?limit=1", headers=H, timeout=30).json()
    assert len(items["items"]) == 1 and items["has_more"] is True
    first = items["items"][0]
    nxt = requests.get(f"{BASE}/me/alerts?limit=5&before={first['created_at']}", headers=H, timeout=30).json()
    assert all(a["created_at"] < first["created_at"] for a in nxt["items"])


def test_read_one_and_404_other(other_h):
    a = requests.get(f"{BASE}/me/alerts?limit=1", headers=H, timeout=30).json()["items"][0]
    r = requests.post(f"{BASE}/me/alerts/{a['id']}/read", headers=H, timeout=30)
    assert r.status_code == 200
    assert mdb.customer_alerts.find_one({"id": a["id"]})["read_at"] is not None
    r2 = requests.post(f"{BASE}/me/alerts/{a['id']}/read", headers=other_h, timeout=30)
    assert r2.status_code == 404
    assert requests.post(f"{BASE}/me/alerts/nope-xyz/read", headers=H, timeout=30).status_code == 404


def test_other_customer_cannot_list_mine(other_h):
    d = requests.get(f"{BASE}/me/alerts", headers=other_h, timeout=30).json()
    assert all(a["customer_id"] != CID for a in d["items"])


def test_popups_and_seen():
    d = requests.get(f"{BASE}/me/alerts/popups", headers=H, timeout=30).json()
    for a in d["items"]:
        assert a["important"] is True and a["read_at"] is None and a["popup_shown_at"] is None


def test_read_all():
    requests.post(f"{BASE}/me/alerts/test", headers=H, timeout=30)
    r = requests.post(f"{BASE}/me/alerts/read-all", headers=H, timeout=30)
    assert r.status_code == 200 and r.json()["updated"] >= 1
    time.sleep(0.5)
    # watcher may add new ones concurrently; only check API agreement
    c = requests.get(f"{BASE}/me/alerts/unread-count", headers=H, timeout=30).json()["unread"]
    assert c == mdb.customer_alerts.count_documents({"customer_id": CID, "read_at": None})


def test_push_config():
    d = requests.get(f"{BASE}/me/alerts/push-config", headers=H, timeout=30).json()
    assert d["mode"] in ("firebase", "browser") and len(d["vapid_public_key"]) > 60
    assert requests.get(f"{BASE}/me/alerts/push-config", timeout=30).status_code == 401


def test_subscribe_bad_body():
    assert requests.post(f"{BASE}/me/alerts/webpush/subscribe", headers=H, json={}, timeout=30).status_code == 422
    assert requests.post(f"{BASE}/me/alerts/webpush/subscribe", headers=H, json={"subscription": {"endpoint": "x"}}, timeout=30).status_code == 422


def test_subscribe_status_unsubscribe():
    s0 = requests.get(f"{BASE}/me/alerts/push-status", headers=H, timeout=30).json()["devices"]
    sub = {"endpoint": TEST_EP, "keys": {"p256dh": "BTEST", "auth": "TEST"}}
    r = requests.post(f"{BASE}/me/alerts/webpush/subscribe", headers=H, json={"subscription": sub, "device_name": "TEST"}, timeout=30)
    assert r.status_code == 200
    assert requests.get(f"{BASE}/me/alerts/push-status", headers=H, timeout=30).json()["devices"] == s0 + 1
    r = requests.post(f"{BASE}/me/alerts/webpush/unsubscribe", headers=H, json={"endpoint": TEST_EP}, timeout=30)
    assert r.status_code == 200
    assert requests.get(f"{BASE}/me/alerts/push-status", headers=H, timeout=30).json()["devices"] == s0


def test_admin_settings_get_put(admin_h):
    r = requests.get(f"{BASE}/crm/customer-alerts/settings", headers=admin_h, timeout=30)
    assert r.status_code == 200
    d = r.json()
    orig = d["provider"]
    assert orig in ("auto", "browser", "firebase") and "devices" in d and "last_24h" in d
    try:
        assert requests.put(f"{BASE}/crm/customer-alerts/settings", headers=admin_h, json={"provider": "browser"}, timeout=30).status_code == 200
        assert requests.get(f"{BASE}/me/alerts/push-config", headers=H, timeout=30).json()["mode"] == "browser"
        rf = requests.put(f"{BASE}/crm/customer-alerts/settings", headers=admin_h, json={"provider": "firebase"}, timeout=30)
        assert rf.status_code == (200 if d["firebase_ready"] else 400)
        assert requests.put(f"{BASE}/crm/customer-alerts/settings", headers=admin_h, json={"provider": "bogus"}, timeout=30).status_code == 422
    finally:
        requests.put(f"{BASE}/crm/customer-alerts/settings", headers=admin_h, json={"provider": orig}, timeout=30)


def test_admin_recent_and_rbac(admin_h):
    r = requests.get(f"{BASE}/crm/customer-alerts/recent?customer_id={CID}", headers=admin_h, timeout=30)
    assert r.status_code == 200 and all(a["customer_id"] == CID for a in r.json()["items"])
    assert requests.get(f"{BASE}/crm/customer-alerts/settings", headers=H, timeout=30).status_code in (401, 403)
    u = mdb.users.find_one({"role": "manager", "deleted_at": None})
    if u:
        mh = {"Authorization": f"Bearer {create_access_token(u['id'], u['email'], u['role'], u['tenant_id'])}"}
        assert requests.get(f"{BASE}/crm/customer-alerts/settings", headers=mh, timeout=30).status_code == 403
