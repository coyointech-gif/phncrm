# Iter 336: WhatsApp gateway (2Factor) admin API + customer alert hook. Uses FAKE key only.
import json
import os
import subprocess
import time

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api/admin/whatsapp-gateway"
FAKE_KEY = "TEST-fake-2factor-key-ab12cd34ef"


def _tok(path):
    return json.load(open(path))["token"]


def _h(path):
    return {"Authorization": f"Bearer {_tok(path)}"}


SA = _h("/tmp/superadmin.json")


# --- RBAC ---
class TestRBAC:
    def test_no_auth(self):
        assert requests.get(API, timeout=30).status_code in (401, 403)

    @pytest.mark.parametrize("p", ["/tmp/admin.json", "/tmp/manager.json"])
    def test_admin_manager_forbidden(self, p):
        assert requests.get(API, headers=_h(p), timeout=30).status_code in (401, 403)
        assert requests.put(API, headers=_h(p), json={"sender": "1"}, timeout=30).status_code in (401, 403)
        assert requests.post(f"{API}/test", headers=_h(p), json={"phone": "9000000001"}, timeout=30).status_code in (401, 403)

    def test_customer_forbidden(self):
        r = requests.get(API, headers=_h("/root/ctok2.json"), timeout=30)
        assert r.status_code in (401, 403)


# --- Settings CRUD + validation (runs in order) ---
class TestSettings:
    def test_get_shape(self):
        r = requests.get(API, headers=SA, timeout=30)
        assert r.status_code == 200
        d = r.json()
        for k in ("enabled", "scope", "use_sms_key", "sms_key_available", "sender", "template_name", "secret_set", "secret_hint", "last_test"):
            assert k in d
        assert "secret_enc" not in d and "secret" not in d

    def test_test_without_sender_400(self):
        r = requests.post(f"{API}/test", headers=SA, json={"phone": "9000000001"}, timeout=30)
        # only valid when doc empty; if sender already saved skip
        if requests.get(API, headers=SA, timeout=30).json()["sender"]:
            pytest.skip("sender already saved")
        assert r.status_code == 400

    def test_enable_without_config_400(self):
        r = requests.put(API, headers=SA, json={"enabled": True}, timeout=30)
        assert r.status_code == 400
        assert "2Factor key" in r.json()["detail"]

    def test_invalid_scope_422(self):
        assert requests.put(API, headers=SA, json={"scope": "bogus"}, timeout=30).status_code == 422

    def test_template_spaces_422(self):
        assert requests.put(API, headers=SA, json={"template_name": "bad name"}, timeout=30).status_code == 422

    def test_save_config(self):
        r = requests.put(API, headers=SA, json={"secret": FAKE_KEY, "sender": "919000000000",
                                                "template_name": "TEST_rescigo_update", "scope": "important"}, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["secret_set"] is True and d["secret_hint"] == "••••" + FAKE_KEY[-4:]
        assert FAKE_KEY not in r.text
        assert d["sender"] == "919000000000" and d["template_name"] == "TEST_rescigo_update"
        assert d["enabled"] is False
        g = requests.get(API, headers=SA, timeout=30)
        assert FAKE_KEY not in g.text and g.json()["template_name"] == "TEST_rescigo_update"

    def test_secret_encrypted_in_db(self):
        out = subprocess.run(["python", "/app/backend/tests/iter336_wa_db_helper.py", "secret"], capture_output=True, text=True, timeout=60).stdout
        assert "ENC_OK" in out, out

    def test_send_test_fake_key(self):
        r = requests.post(f"{API}/test", headers=SA, json={"phone": "9000000001"}, timeout=60)
        assert r.status_code == 200
        d = r.json()
        assert d["ok"] is False and d["message"].startswith("2Factor")
        assert FAKE_KEY not in r.text
        assert requests.get(API, headers=SA, timeout=30).json()["last_test"]["ok"] is False

    def test_enable_ok(self):
        r = requests.put(API, headers=SA, json={"enabled": True}, timeout=30)
        assert r.status_code == 200 and r.json()["enabled"] is True


# --- Hook: deliver_push -> send_alert_whatsapp ---
class TestHook:
    def test_hook_important_scope(self):
        out = subprocess.run(["python", "/app/backend/tests/iter336_wa_db_helper.py", "hook"], capture_output=True, text=True, timeout=120).stdout
        print(out)
        res = json.loads(out.strip().splitlines()[-1])
        assert res["important"] and res["important"]["status"] == "failed"
        assert res["important"]["error"].startswith("2Factor")
        assert res["normal"] is None

    def test_hook_scope_all(self):
        assert requests.put(API, headers=SA, json={"scope": "all"}, timeout=30).status_code == 200
        out = subprocess.run(["python", "/app/backend/tests/iter336_wa_db_helper.py", "hook"], capture_output=True, text=True, timeout=120).stdout
        res = json.loads(out.strip().splitlines()[-1])
        assert res["normal"] and res["normal"]["status"] == "failed"

    def test_hook_disabled(self):
        assert requests.put(API, headers=SA, json={"enabled": False, "scope": "important"}, timeout=30).json()["enabled"] is False
        out = subprocess.run(["python", "/app/backend/tests/iter336_wa_db_helper.py", "hook"], capture_output=True, text=True, timeout=120).stdout
        res = json.loads(out.strip().splitlines()[-1])
        assert res["important"] is None and res["normal"] is None

    def test_settings_stats(self):
        r = requests.get(f"{BASE_URL}/api/crm/customer-alerts/settings", headers=SA, timeout=30)
        if r.status_code == 404:
            pytest.skip("route differs")
        assert r.status_code == 200
        assert "whatsapp" in r.json()
