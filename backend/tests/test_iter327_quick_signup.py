# Iter 327 — Quick health sign-up (OTP, verify, saved places, complete-profile, CMS switch, admin list filter)
import os
import sys
import time
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv('/app/backend/.env')
load_dotenv('/app/frontend/.env')
sys.path.insert(0, '/app/backend')
import core  # noqa: E402

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL').rstrip('/')
TID = "tenant_rescigo_default"
SUPER_ID = "ae261b3a-cbc7-4e5b-aee9-cb953598d3e2"
MANAGER_ID = "a0c632c2-14df-4c83-8eec-261c2bd0019d"
LSGD_ID = "829b3124-77fb-465c-83bb-7bba5f644b43"
PH_MAIN = "9876512301"
PH_ATT = "9876512302"
PH_EXP = "9876512303"
PIN = "482917"
mdb = MongoClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]


def admin_h(uid, email, role):
    return {"Authorization": f"Bearer {core.create_access_token(uid, email, role, TID)}"}


SUPER = admin_h(SUPER_ID, "hello.reactdm@gmail.com", "superadmin")
MANAGER = admin_h(MANAGER_ID, "manager@rescigo.health", "manager")


def _cleanup():
    for p in (PH_MAIN, PH_ATT, PH_EXP):
        mdb.customers.delete_many({"phone": p, "source": "quick_signup"})
        mdb.otps.delete_many({"phone": p})


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    _cleanup()
    yield
    _cleanup()


@pytest.fixture(scope="module")
def state():
    return {}


def body(phone=PH_MAIN, **kw):
    b = {"name": "TEST_Quick User", "phone": phone, "email": "", "pin": PIN}
    b.update(kw)
    return b


# --- OTP request validation
class TestQuickOtp:
    @pytest.mark.parametrize("phone", ["12345", "5876512301", "98765"])
    def test_bad_phone(self, phone):
        r = requests.post(f"{BASE_URL}/api/public/quick-signup/otp", json=body(phone=phone))
        assert r.status_code == 400, r.text

    @pytest.mark.parametrize("pin", ["111111", "123456", "12345", "abcdef"])
    def test_bad_pin(self, pin):
        r = requests.post(f"{BASE_URL}/api/public/quick-signup/otp", json=body(pin=pin))
        assert r.status_code in (400, 422), r.text

    def test_bad_email(self):
        r = requests.post(f"{BASE_URL}/api/public/quick-signup/otp", json=body(email="nope@"))
        assert r.status_code == 400

    def test_existing_phone_409(self):
        r = requests.post(f"{BASE_URL}/api/public/quick-signup/otp", json=body(phone="9876500011"))
        assert r.status_code == 409, r.text
        assert r.json()["detail"]["code"] == "phone_already_registered"

    def test_otp_success_then_429(self, state):
        r = requests.post(f"{BASE_URL}/api/public/quick-signup/otp", json=body())
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["sent"] is True and "masked_phone" in d and "sent_via" in d
        assert "dev_otp" in d and len(d["dev_otp"]) == 6
        db_otp = mdb.otps.find_one({"phone": PH_MAIN, "purpose": "quick_signup"})
        assert db_otp["otp"] == d["dev_otp"]
        state["otp"] = d["dev_otp"]
        r2 = requests.post(f"{BASE_URL}/api/public/quick-signup/otp", json=body())
        assert r2.status_code == 429


# --- verify
class TestQuickVerify:
    def test_wrong_attempts_lockout(self):
        r = requests.post(f"{BASE_URL}/api/public/quick-signup/otp", json=body(phone=PH_ATT))
        assert r.status_code == 200
        real = r.json()["dev_otp"]
        wrong = "000000" if real != "000000" else "111112"
        codes = []
        for _ in range(5):
            codes.append(requests.post(f"{BASE_URL}/api/public/quick-signup/verify",
                                       json=body(phone=PH_ATT, otp=wrong)).status_code)
        assert codes == [400] * 5, codes
        r = requests.post(f"{BASE_URL}/api/public/quick-signup/verify", json=body(phone=PH_ATT, otp=real))
        assert r.status_code == 429, r.text

    def test_expired(self):
        r = requests.post(f"{BASE_URL}/api/public/quick-signup/otp", json=body(phone=PH_EXP))
        real = r.json()["dev_otp"]
        mdb.otps.update_one({"phone": PH_EXP}, {"$set": {"created_at": "2020-01-01T00:00:00+00:00"}})
        r = requests.post(f"{BASE_URL}/api/public/quick-signup/verify", json=body(phone=PH_EXP, otp=real))
        assert r.status_code == 400 and "expired" in r.text.lower()

    def test_verify_success(self, state):
        r = requests.post(f"{BASE_URL}/api/public/quick-signup/verify", json=body(otp=state["otp"]))
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["has_pin"] is True and d["token"]
        assert d["customer"]["status"] == "health_only"
        state["token"] = d["token"]
        state["cid"] = d["customer"]["id"]
        # otp consumed
        assert mdb.otps.find_one({"phone": PH_MAIN}) is None

    def test_pin_login(self, state):
        r = requests.post(f"{BASE_URL}/api/public/customer/login/pin", json={"phone": PH_MAIN, "pin": PIN})
        assert r.status_code == 200, r.text
        assert r.json().get("token") or r.json().get("access_token")

    def test_otp_again_now_409(self):
        mdb.otps.delete_many({"phone": PH_MAIN})
        r = requests.post(f"{BASE_URL}/api/public/quick-signup/otp", json=body())
        assert r.status_code == 409


# --- saved places, /me, guards, complete-profile
class TestHealthOnly:
    def h(self, state):
        return {"Authorization": f"Bearer {state['token']}"}

    def test_custom_without_name(self, state):
        r = requests.post(f"{BASE_URL}/api/me/saved-places", headers=self.h(state),
                          json={"latitude": 9.97, "longitude": 76.28, "address": "x", "label": "custom"})
        assert r.status_code == 400

    def test_bad_label(self, state):
        r = requests.post(f"{BASE_URL}/api/me/saved-places", headers=self.h(state),
                          json={"latitude": 9.97, "longitude": 76.28, "label": "palace"})
        assert r.status_code == 400

    def test_save_place_replace(self, state):
        for addr in ("TEST addr 1", "TEST addr 2"):
            r = requests.post(f"{BASE_URL}/api/me/saved-places", headers=self.h(state),
                              json={"latitude": 9.9712, "longitude": 76.2851, "address": addr, "label": "home"})
            assert r.status_code == 200, r.text
        c = r.json()["customer"]
        assert len([p for p in c["saved_places"] if p["name"] == "Home"]) == 1
        assert c["latitude"] == 9.9712 and c["address"] == "TEST addr 2"
        r = requests.post(f"{BASE_URL}/api/me/saved-places", headers=self.h(state),
                          json={"latitude": 9.98, "longitude": 76.29, "label": "custom", "custom_label": "Gym"})
        assert r.status_code == 200
        assert {p["name"] for p in r.json()["customer"]["saved_places"]} == {"Home", "Gym"}

    def test_me(self, state):
        r = requests.get(f"{BASE_URL}/api/me", headers=self.h(state))
        assert r.status_code == 200, r.text
        d = r.json()
        d = d.get("customer", d)
        assert d["status"] == "health_only"
        assert d["profile_complete"] is False
        assert len(d["saved_places"]) == 2

    def test_service_request_blocked(self, state):
        r = requests.post(f"{BASE_URL}/api/me/service-requests", headers=self.h(state), json={"address": "TEST", "package_id": "x"})
        assert r.status_code == 403, r.text
        assert "Complete your profile" in r.text

    def test_admin_list_excludes(self, state):
        r = requests.get(f"{BASE_URL}/api/customers", headers=SUPER, params={"search": PH_MAIN, "limit": 200})
        assert r.status_code == 200
        items = r.json() if isinstance(r.json(), list) else r.json().get("items", r.json().get("customers", []))
        assert state["cid"] not in [c["id"] for c in items]
        r = requests.get(f"{BASE_URL}/api/customers", headers=SUPER, params={"status": "health_only", "limit": 200})
        items = r.json() if isinstance(r.json(), list) else r.json().get("items", r.json().get("customers", []))
        assert state["cid"] in [c["id"] for c in items]

    def test_complete_profile(self, state):
        payload = {"name": "TEST_Quick User", "phone": PH_MAIN, "latitude": 9.9712, "longitude": 76.2851,
                   "address": "TEST addr 2", "lsgd_id": LSGD_ID, "registration_cert_required": False,
                   "property_ownership": "owner", "customer_type": "residential"}
        r = requests.post(f"{BASE_URL}/api/me/complete-profile", headers=self.h(state), json=payload)
        assert r.status_code == 200, r.text
        c = r.json()["customer"]
        assert c["status"] == "pending_verification" and c["customer_code"]
        doc = mdb.customers.find_one({"id": state["cid"]})
        assert doc["profile_complete"] is True
        assert doc.get("pin_hash"), "pin must survive"
        r2 = requests.post(f"{BASE_URL}/api/me/complete-profile", headers=self.h(state), json=payload)
        assert r2.status_code == 400
        me = requests.get(f"{BASE_URL}/api/me", headers=self.h(state)).json()
        me = me.get("customer", me)
        assert me["profile_complete"] is True

    def test_complete_profile_non_health_only(self):
        c = mdb.customers.find_one({"phone": "9019069059"}) or mdb.customers.find_one({"status": "active"})
        tok = core.create_customer_token(c["id"], c["phone"], TID)
        r = requests.post(f"{BASE_URL}/api/me/complete-profile", headers={"Authorization": f"Bearer {tok}"},
                          json={"name": "x", "phone": c["phone"], "latitude": 1, "longitude": 1, "lsgd_id": LSGD_ID})
        assert r.status_code == 400


# --- Customer-app CMS switch
class TestCmsSwitch:
    def _get(self, h):
        return requests.get(f"{BASE_URL}/api/crm/cms/customer-app", headers=h).json()

    def _put(self, h, val):
        cfg = self._get(h)
        b = {"pages": cfg["pages"], "features": cfg["features"],
             "unavailable_overlays": cfg.get("unavailable_overlays"), "quick_signup_browse_all": val}
        return requests.put(f"{BASE_URL}/api/crm/cms/customer-app", headers=h, json=b)

    def test_switch(self):
        cust_tok = core.create_customer_token("x", "9876500011",
                                              TID)
        c = mdb.customers.find_one({"phone": "9876500011"})
        ch = {"Authorization": f"Bearer {core.create_customer_token(c['id'], c['phone'], TID)}"}
        r = requests.get(f"{BASE_URL}/api/me/cms/customer-app", headers=ch)
        assert r.status_code == 200 and r.json()["quick_signup_browse_all"] is False
        try:
            assert self._put(MANAGER, True).status_code == 200
            assert requests.get(f"{BASE_URL}/api/me/cms/customer-app", headers=ch).json()["quick_signup_browse_all"] is False
            assert self._put(SUPER, True).status_code == 200
            assert requests.get(f"{BASE_URL}/api/me/cms/customer-app", headers=ch).json()["quick_signup_browse_all"] is True
            # manager save keeps True
            assert self._put(MANAGER, False).status_code == 200
            assert requests.get(f"{BASE_URL}/api/me/cms/customer-app", headers=ch).json()["quick_signup_browse_all"] is True
        finally:
            assert self._put(SUPER, False).status_code == 200
        assert requests.get(f"{BASE_URL}/api/me/cms/customer-app", headers=ch).json()["quick_signup_browse_all"] is False
        del cust_tok
