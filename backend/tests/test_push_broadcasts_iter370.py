# Iter 370: Push broadcast settings/preview/create/cancel, customer promo prefs, account deletion (app/public/admin)
import json
import os
import time
from datetime import datetime, timedelta, timezone

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
TOK = json.load(open("/tmp/tokens.json"))
CID = "8769131f-db26-4a8c-b8e3-564634ef5e17"
A = {"Authorization": f"Bearer {TOK['admin']}"}
C = {"Authorization": f"Bearer {TOK['cust']}"}
ONLY = {"mode": "rules", "audience": "everyone", "only_selected": True, "include_customer_ids": [CID]}
DEFAULT_GROUPS = {"bookings": True, "payments": True, "health": True, "club": False, "promo": True}


def put_cfg(groups=None, qf=21, qt=8):
    r = requests.put(f"{BASE_URL}/api/crm/push-broadcasts/settings", headers=A, timeout=30,
                     json={"groups": groups or DEFAULT_GROUPS, "promo_quiet_from": qf, "promo_quiet_to": qt})
    assert r.status_code == 200, r.text


@pytest.fixture(scope="module", autouse=True)
def restore():
    yield
    put_cfg()
    requests.put(f"{BASE_URL}/api/me/alerts/prefs", headers=C, json={"promo_push": True}, timeout=30)
    requests.delete(f"{BASE_URL}/api/me/account/deletion", headers=C, timeout=30)


def wait_done(bid, tries=20):
    for _ in range(tries):
        items = requests.get(f"{BASE_URL}/api/crm/push-broadcasts", headers=A, timeout=30).json()["items"]
        b = next((x for x in items if x["id"] == bid), None)
        if b and b["status"] not in ("sending",):
            return b
        time.sleep(1.5)
    return b


def send(title="TEST_ broadcast", **kw):
    body = {"title": title, "body": "TEST_ body text", "kind": "offer", "targeting": ONLY, **kw}
    return requests.post(f"{BASE_URL}/api/crm/push-broadcasts", headers=A, json=body, timeout=30)


# Settings
class TestSettings:
    def test_get_settings(self):
        r = requests.get(f"{BASE_URL}/api/crm/push-broadcasts/settings", headers=A, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert set(d["groups"]) >= {"bookings", "payments", "health", "club", "promo"}
        assert d["groups"]["club"] is False
        assert d["promo_quiet_from"] == 21 and d["promo_quiet_to"] == 8
        assert "labels" in d and isinstance(d["app_devices"], int) and isinstance(d["push_customers"], int)

    def test_put_persists(self):
        put_cfg({**DEFAULT_GROUPS, "health": False}, 22, 7)
        d = requests.get(f"{BASE_URL}/api/crm/push-broadcasts/settings", headers=A, timeout=30).json()
        assert d["groups"]["health"] is False and d["promo_quiet_from"] == 22 and d["promo_quiet_to"] == 7
        put_cfg()

    def test_put_invalid_hour(self):
        r = requests.put(f"{BASE_URL}/api/crm/push-broadcasts/settings", headers=A, timeout=30,
                         json={"groups": DEFAULT_GROUPS, "promo_quiet_from": 25, "promo_quiet_to": 8})
        assert r.status_code == 422

    def test_non_admin_forbidden(self):
        assert requests.get(f"{BASE_URL}/api/crm/push-broadcasts/settings", timeout=30).status_code in (401, 403)
        assert requests.get(f"{BASE_URL}/api/crm/push-broadcasts/settings", headers=C, timeout=30).status_code in (401, 403)


# Preview / targeting
class TestPreview:
    def p(self, body):
        r = requests.post(f"{BASE_URL}/api/crm/push-broadcasts/preview", headers=A, json=body, timeout=60)
        assert r.status_code == 200, r.text
        return r.json()["count"]

    def test_everyone_vs_phone(self):
        assert self.p({"mode": "all", "audience": "everyone"}) > 1000
        assert self.p({"mode": "all", "audience": "phone"}) == 0

    def test_only_selected(self):
        assert self.p(ONLY) == 1

    def test_exclude(self):
        assert self.p({**ONLY, "exclude_customer_ids": [CID]}) == 0
        total = self.p({"mode": "all", "audience": "everyone"})
        assert self.p({"mode": "all", "audience": "everyone", "exclude_customer_ids": [CID]}) == total - 1

    def test_rules_filters(self):
        n = self.p({"mode": "rules", "audience": "everyone", "customer_types": ["residential"],
                    "district_ids": ["77cdf278-8c6d-4501-bdc6-1a54f987f5b0"]})
        assert n >= 1
        assert self.p({"mode": "rules", "audience": "everyone", "customer_types": ["zzz_none"]}) == 0

    def test_members_only_includes_active_member(self):
        # test customer has an ACTIVE customer_memberships record
        assert self.p({**ONLY, "members_only": True}) == 1


# Broadcast create / send / schedule / cancel
class TestBroadcast:
    def test_validation(self):
        assert send(image_url="http://x.com/a.png").status_code == 422
        assert send(link="javascript:alert(1)").status_code == 422
        past = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        assert send(scheduled_at=past).status_code == 422
        assert send(title="x").status_code == 422

    def test_immediate_send_no_device(self):
        put_cfg(qf=0, qt=0)
        r = send(title="TEST_ immediate", image_url="https://example.com/a.png", link="/me/offers")
        assert r.status_code == 200, r.text
        bid = r.json()["id"]
        b = wait_done(bid)
        assert b["status"] == "sent", b
        assert b["stats"]["targeted"] == 1 and b["stats"]["no_device"] == 1
        import subprocess
        out = subprocess.run(["python", "/tmp/alert_check.py", bid], capture_output=True, text=True).stdout
        a = json.loads(out)
        assert a["event"] == "broadcast" and a["no_whatsapp"] is True and "whatsapp" not in a
        assert a["image_url"] == "https://example.com/a.png" and a["link"] == "/me/offers"

    def test_promo_group_off_skipped(self):
        put_cfg({**DEFAULT_GROUPS, "promo": False}, 0, 0)
        b = wait_done(send(title="TEST_ group off").json()["id"])
        assert b["status"] == "sent" and b["stats"]["skipped"] == 1, b
        put_cfg(qf=0, qt=0)

    def test_opt_out_skipped(self):
        put_cfg(qf=0, qt=0)
        assert requests.put(f"{BASE_URL}/api/me/alerts/prefs", headers=C, json={"promo_push": False}, timeout=30).status_code == 200
        assert requests.get(f"{BASE_URL}/api/me/alerts/prefs", headers=C, timeout=30).json()["promo_push"] is False
        b = wait_done(send(title="TEST_ opt out").json()["id"])
        assert b["stats"]["skipped"] == 1, b
        requests.put(f"{BASE_URL}/api/me/alerts/prefs", headers=C, json={"promo_push": True}, timeout=30)
        assert requests.get(f"{BASE_URL}/api/me/alerts/prefs", headers=C, timeout=30).json()["promo_push"] is True

    def test_quiet_hours_moves_to_scheduled(self):
        put_cfg(qf=0, qt=23)  # covers 00-22 IST
        h = datetime.now(timezone(timedelta(hours=5, minutes=30))).hour
        if h == 23:
            pytest.skip("hour 23 IST outside test window")
        bid = send(title="TEST_ quiet").json()["id"]
        b = wait_done(bid)
        assert b["status"] == "scheduled" and b.get("note") == "Moved out of quiet hours", b
        put_cfg()
        assert requests.post(f"{BASE_URL}/api/crm/push-broadcasts/{bid}/cancel", headers=A, timeout=30).status_code == 200

    def test_schedule_and_cancel(self):
        fut = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
        r = send(title="TEST_ scheduled", scheduled_at=fut)
        assert r.status_code == 200 and r.json()["status"] == "scheduled"
        bid = r.json()["id"]
        assert requests.post(f"{BASE_URL}/api/crm/push-broadcasts/{bid}/cancel", headers=A, timeout=30).status_code == 200
        b = wait_done(bid)
        assert b["status"] == "cancelled"
        assert requests.post(f"{BASE_URL}/api/crm/push-broadcasts/{bid}/cancel", headers=A, timeout=30).status_code == 400


# Account deletion
class TestDeletion:
    def test_app_flow_and_reject(self):
        requests.delete(f"{BASE_URL}/api/me/account/deletion", headers=C, timeout=30)
        r = requests.post(f"{BASE_URL}/api/me/account/deletion", headers=C, json={"reason": "TEST_ reason"}, timeout=30)
        assert r.status_code == 200 and r.json()["request"]["status"] == "pending"
        rid = r.json()["request"]["id"]
        assert requests.post(f"{BASE_URL}/api/me/account/deletion", headers=C, json={}, timeout=30).status_code == 400
        assert requests.get(f"{BASE_URL}/api/me/account/deletion", headers=C, timeout=30).json()["request"]["id"] == rid
        items = requests.get(f"{BASE_URL}/api/crm/account-deletions", headers=A, timeout=30).json()["items"]
        assert any(i["id"] == rid and "ip" not in i for i in items)
        assert requests.post(f"{BASE_URL}/api/crm/account-deletions/{rid}", headers=A, json={"action": "reject", "note": "TEST_"}, timeout=30).status_code == 200
        assert requests.get(f"{BASE_URL}/api/me/account/deletion", headers=C, timeout=30).json()["request"] is None
        assert requests.post(f"{BASE_URL}/api/crm/account-deletions/{rid}", headers=A, json={"action": "reject"}, timeout=30).status_code == 404
        assert requests.post(f"{BASE_URL}/api/crm/account-deletions/{rid}", headers=A, json={"action": "nuke"}, timeout=30).status_code == 422

    def test_withdraw(self):
        r = requests.post(f"{BASE_URL}/api/me/account/deletion", headers=C, json={"reason": "TEST_ w"}, timeout=30)
        assert r.status_code == 200
        assert requests.delete(f"{BASE_URL}/api/me/account/deletion", headers=C, timeout=30).status_code == 200
        assert requests.get(f"{BASE_URL}/api/me/account/deletion", headers=C, timeout=30).json()["request"] is None

    def test_public(self):
        r = requests.post(f"{BASE_URL}/api/public/account-deletion", json={"phone": "12345", "name": "TEST_"}, timeout=30)
        assert r.status_code == 422
        r = requests.post(f"{BASE_URL}/api/public/account-deletion", json={"phone": "+91 0000000001", "name": "TEST_ nobody", "reason": "TEST_"}, timeout=30)
        assert r.status_code == 200 and r.json()["ok"] is True and "7 days" in r.json()["message"]
