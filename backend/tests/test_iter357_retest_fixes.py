# Iter 357: retest of iter356 fixes — direct_rx exclusion, force_logout long-token revocation, op_desk rx denial, public partner-site partner_id
import os
import sys
import pytest
import requests

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402
load_dotenv("/app/backend/.env")

BASE_URL = open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0].rstrip("/")
API = f"{BASE_URL}/api"
DOC_PID = "b7f321c1-3c1d-4c91-a21f-7b8e85292b6a"
T = 60


def tok(n):
    return open(f"/root/{n}_tok.txt").read().strip()


def H(n):
    return {"Authorization": f"Bearer {tok(n)}"}


def _db():
    from pymongo import MongoClient
    return MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def _long_token():
    from service_partners_routes import create_service_partner_token
    pu = _db().service_partner_users.find_one({"email": "dr.vikram.test@rescigo.in"}, {"_id": 0})
    return create_service_partner_token(pu["id"], pu["partner_id"], pu["email"], pu["tenant_id"], False)


def _set_fl(v):
    r = requests.put(f"{API}/admin/service-partners/{DOC_PID}", headers=H("sa"), json={"force_logout": v}, timeout=T)
    assert r.status_code == 200, r.text


# ---- direct-rx bookings excluded from queue/today/schedule/dashboard
class TestDirectRxExcluded:
    @pytest.fixture(scope="class")
    def qrx(self):
        r = requests.post(f"{API}/service-partners/me/care/quick-rx", headers=H("doc"),
                          json={"phone": "9000000357", "name": "TEST_Iter357 DirectRx", "age": 40, "gender": "male"}, timeout=T)
        assert r.status_code == 200, r.text
        d = r.json()
        yield d
        _db().health_bookings.update_one({"id": d["booking_id"]}, {"$set": {"status": "cancelled", "details.cancel_reason": "TEST cleanup"}})

    def test_rx_builder_loads(self, qrx):
        r = requests.get(f"{API}/service-partners/me/care/consults/{qrx['booking_id']}/rx-builder", headers=H("doc"), timeout=T)
        assert r.status_code == 200, r.text

    def test_not_in_queue(self, qrx):
        r = requests.get(f"{API}/service-partners/me/care/queue", headers=H("doc"), timeout=T)
        assert r.status_code == 200, r.text
        assert qrx["booking_id"] not in r.text and qrx["no"] not in r.text

    def test_not_in_today(self, qrx):
        r = requests.get(f"{API}/service-partners/me/care/today", headers=H("doc"), timeout=T)
        assert r.status_code == 200, r.text
        assert qrx["booking_id"] not in r.text

    def test_not_in_schedule(self, qrx):
        r = requests.get(f"{API}/service-partners/me/care/schedule", headers=H("doc"), timeout=T)
        assert r.status_code == 200, r.text
        assert qrx["booking_id"] not in r.text

    def test_not_in_dashboard(self, qrx):
        r = requests.get(f"{API}/service-partners/me/care/dashboard", headers=H("doc"), timeout=T)
        assert r.status_code == 200, r.text
        d = r.json()
        assert all(x["id"] != qrx["booking_id"] for x in d["today"])
        assert d["stats"]["appointments"] == len(d["today"])


# ---- force logout revokes long tokens
class TestForceLogoutRevocation:
    @pytest.fixture(scope="class", autouse=True)
    def restore(self):
        yield
        _set_fl(False)

    def test_long_token_works_when_off(self):
        _set_fl(False)
        r = requests.get(f"{API}/service-partners/me", headers={"Authorization": f"Bearer {_long_token()}"}, timeout=T)
        assert r.status_code == 200, r.text

    def test_long_token_401_when_on_short_ok(self):
        lt = _long_token()
        _set_fl(True)
        r = requests.get(f"{API}/service-partners/me", headers={"Authorization": f"Bearer {lt}"}, timeout=T)
        assert r.status_code == 401 and "Session ended by admin" in r.json().get("detail", ""), r.text
        r = requests.post(f"{API}/service-partners/me/session-refresh", headers={"Authorization": f"Bearer {lt}"}, timeout=T)
        assert r.status_code == 401
        r = requests.get(f"{API}/service-partners/me", headers=H("doc"), timeout=T)  # short token
        assert r.status_code == 200
        r = requests.get(f"{API}/service-partners/me", headers=H("op"), timeout=T)  # op_desk short token same partner
        assert r.status_code == 200

    def test_off_restores_sliding(self):
        lt = _long_token()
        _set_fl(False)
        r = requests.get(f"{API}/service-partners/me", headers={"Authorization": f"Bearer {lt}"}, timeout=T)
        assert r.status_code == 200
        r = requests.post(f"{API}/service-partners/me/session-refresh", headers=H("doc"), timeout=T)
        assert r.status_code == 200 and r.json()["force_logout"] is False and r.json()["access_token"]


# ---- op desk prescribe denial (backend side)
class TestOpDeskDenied:
    def test_quick_rx_and_builder_403(self):
        r = requests.post(f"{API}/service-partners/me/care/quick-rx", headers=H("op"), json={"phone": "9000000357", "name": "TEST_x"}, timeout=T)
        assert r.status_code == 403
        r = requests.get(f"{API}/service-partners/me/care/consults/nonexistent/rx-builder", headers=H("op"), timeout=T)
        assert r.status_code == 403

    def test_me_returns_op_role(self):
        r = requests.get(f"{API}/service-partners/me", headers=H("op"), timeout=T)
        assert r.status_code == 200 and r.json()["user"]["role"] == "op_desk"


# ---- public partner-site exposes partner_id/kind
class TestPublicSite:
    @pytest.mark.parametrize("slug,kind", [("apollo-pharmacy-mg-road", "pharmacy"), ("trivandrum-diagnostics", "lab")])
    def test_partner_id(self, slug, kind):
        r = requests.get(f"{API}/public/partner-site/{slug}", timeout=T)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["kind"] == kind and isinstance(d["partner_id"], str) and d["partner_id"]
