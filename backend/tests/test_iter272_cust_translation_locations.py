# Iter 272 · customer chat translation switch (superadmin-only) + typed /locations lookups for all staff roles
import json
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
TOKS = json.load(open("/tmp/toks.json"))


def h(k):
    return {"Authorization": f"Bearer {TOKS[k]['token']}"}


@pytest.fixture(scope="module", autouse=True)
def restore_off():
    yield
    requests.put(f"{BASE_URL}/api/chat/assist/customer-translation", json={"enabled": False}, headers=h("super"))


# Switch: GET default / PUT permissions
class TestSwitch:
    def test_get_default_off_for_staff(self):
        for k in ("super", "admin", "manager"):
            r = requests.get(f"{BASE_URL}/api/chat/assist/customer-translation", headers=h(k), timeout=30)
            assert r.status_code == 200, (k, r.text)
            assert r.json()["enabled"] is False

    def test_put_forbidden_non_super(self):
        for k in ("admin", "manager"):
            r = requests.put(f"{BASE_URL}/api/chat/assist/customer-translation", json={"enabled": True}, headers=h(k), timeout=30)
            assert r.status_code == 403, (k, r.status_code)

    def test_customer_cannot_read_staff_endpoint(self):
        r = requests.get(f"{BASE_URL}/api/chat/assist/customer-translation", headers=h("cust"), timeout=30)
        assert r.status_code in (401, 403)

    def test_off_gates_customer(self):
        r = requests.get(f"{BASE_URL}/api/me/chat/translation-enabled", headers=h("cust"), timeout=30)
        assert r.status_code == 200 and r.json()["enabled"] is False
        r = requests.post(f"{BASE_URL}/api/me/chat/translate", json={"text": "Hello", "target": "ml"}, headers=h("cust"), timeout=30)
        assert r.status_code == 403
        assert "off" in r.json().get("detail", "").lower()

    def test_on_enables_customer_then_off(self):
        r = requests.put(f"{BASE_URL}/api/chat/assist/customer-translation", json={"enabled": True}, headers=h("super"), timeout=30)
        assert r.status_code == 200 and r.json()["enabled"] is True
        g = requests.get(f"{BASE_URL}/api/chat/assist/customer-translation", headers=h("admin"), timeout=30).json()
        assert g["enabled"] is True and g["updated_by_name"]
        r = requests.get(f"{BASE_URL}/api/me/chat/translation-enabled", headers=h("cust"), timeout=30)
        assert r.json()["enabled"] is True
        r = requests.post(f"{BASE_URL}/api/me/chat/translate", json={"text": "Your pickup is tomorrow", "target": "ml"}, headers=h("cust"), timeout=90)
        assert r.status_code == 200, r.text
        assert r.json()["text"] and r.json()["text"] != "Your pickup is tomorrow"
        # foreign message id → 404
        r = requests.post(f"{BASE_URL}/api/me/chat/translate", json={"text": "x", "target": "ml", "message_id": "nope"}, headers=h("cust"), timeout=30)
        assert r.status_code == 404
        r = requests.put(f"{BASE_URL}/api/chat/assist/customer-translation", json={"enabled": False}, headers=h("super"), timeout=30)
        assert r.json()["enabled"] is False
        r = requests.post(f"{BASE_URL}/api/me/chat/translate", json={"text": "Hello", "target": "ml"}, headers=h("cust"), timeout=30)
        assert r.status_code == 403

    def test_staff_translate_independent_of_switch(self):
        r = requests.post(f"{BASE_URL}/api/chat/assist/translate", json={"text": "Thank you", "target": "ml"}, headers=h("manager"), timeout=90)
        assert r.status_code == 200, r.text
        assert r.json()["text"]


# Typed /locations for every staff role
class TestLocations:
    @pytest.mark.parametrize("k", ["super", "admin", "manager"])
    def test_typed_locations(self, k):
        for t, minimum in (("state", 1), ("district", 1), ("lsgd", 1), ("ward", 1)):
            r = requests.get(f"{BASE_URL}/api/locations", params={"type": t}, headers=h(k), timeout=45)
            assert r.status_code == 200, (k, t, r.status_code)
            d = r.json()
            assert len(d) >= minimum and all(x["type"] == t for x in d)
            assert "_id" not in d[0]
