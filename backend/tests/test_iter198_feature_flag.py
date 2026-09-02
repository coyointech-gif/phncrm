"""Iter 198 — pay_and_book feature flag.

Covers:
  * GET  /api/settings/features        → includes pay_and_book (bool)
  * PUT  /api/settings/features        → persists pay_and_book, GET reflects it
  * GET  /api/settings/features        → 401 without token
  * GET  /api/me/feature-flags         → customer JWT, mirrors tenant flag
  * GET  /api/me/feature-flags         → 401 without token
"""
import json
import os
import subprocess

import pytest
import requests
from dotenv import dotenv_values

fe = dotenv_values("/app/frontend/.env")
BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL")
            or fe.get("REACT_APP_BACKEND_URL"))
if not BASE_URL:
    raise RuntimeError("REACT_APP_BACKEND_URL missing")
BASE_URL = BASE_URL.rstrip("/")
API = f"{BASE_URL}/api"
CUSTOMER_PHONE = "9019069059"


@pytest.fixture(scope="module")
def admin_token():
    out = subprocess.run(
        ["python", "/app/test_reports/iter179_seed.py", "token"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return json.loads(out)["token"]


@pytest.fixture(scope="module")
def admin_client(admin_token):
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {admin_token}",
                      "Content-Type": "application/json"})
    return s


@pytest.fixture(scope="module")
def customer_token():
    r = requests.post(f"{API}/public/customer/login/otp",
                      json={"phone": CUSTOMER_PHONE}, timeout=30)
    if r.status_code != 200:
        pytest.fail(f"OTP request failed {r.status_code}: {r.text[:300]}")
    otp = r.json().get("dev_otp")
    assert otp, "dev_otp not returned"
    v = requests.post(f"{API}/public/customer/login/verify",
                      json={"phone": CUSTOMER_PHONE, "otp": otp}, timeout=30)
    if v.status_code != 200:
        pytest.fail(f"OTP verify failed {v.status_code}: {v.text[:300]}")
    tok = v.json().get("token")
    assert isinstance(tok, str) and tok
    return tok


@pytest.fixture(scope="module")
def customer_client(customer_token):
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {customer_token}"})
    return s


@pytest.fixture(scope="module", autouse=True)
def restore_flag(admin_client):
    """Snapshot pay_and_book and restore it after this module runs."""
    r = admin_client.get(f"{API}/settings/features", timeout=30)
    original = bool(r.json().get("pay_and_book", False)) if r.ok else False
    yield original
    admin_client.put(f"{API}/settings/features",
                     json={"features": {"pay_and_book": original}}, timeout=30)


def _set_flag(client, value: bool):
    r = client.put(f"{API}/settings/features",
                   json={"features": {"pay_and_book": value}}, timeout=30)
    assert r.status_code == 200, f"{r.status_code}: {r.text[:300]}"
    assert r.json().get("success") is True


# ---------- /settings/features ----------
class TestSettingsFeatures:
    def test_features_contains_pay_and_book(self, admin_client):
        r = admin_client.get(f"{API}/settings/features", timeout=30)
        assert r.status_code == 200, r.text[:300]
        data = r.json()
        assert "pay_and_book" in data, f"pay_and_book missing: {list(data)}"
        assert isinstance(data["pay_and_book"], bool)
        # other known flags still present (no regression)
        for k in ("crm", "finance", "mobile_customer"):
            assert k in data

    def test_default_is_false_when_unset(self, admin_client):
        """After resetting to False the API must report False."""
        _set_flag(admin_client, False)
        r = admin_client.get(f"{API}/settings/features", timeout=30)
        assert r.status_code == 200
        assert r.json()["pay_and_book"] is False

    def test_toggle_on_persists(self, admin_client):
        _set_flag(admin_client, True)
        r = admin_client.get(f"{API}/settings/features", timeout=30)
        assert r.status_code == 200
        assert r.json()["pay_and_book"] is True
        # toggle back off and re-verify persistence both ways
        _set_flag(admin_client, False)
        assert admin_client.get(
            f"{API}/settings/features", timeout=30).json()["pay_and_book"] is False

    def test_unknown_flag_ignored(self, admin_client):
        r = admin_client.put(
            f"{API}/settings/features",
            json={"features": {"totally_bogus_flag": True}}, timeout=30)
        assert r.status_code == 200
        assert "totally_bogus_flag" not in admin_client.get(
            f"{API}/settings/features", timeout=30).json()

    def test_requires_auth(self):
        r = requests.get(f"{API}/settings/features", timeout=30)
        assert r.status_code in (401, 403), r.status_code

    def test_customer_token_cannot_read_admin_features(self, customer_token):
        r = requests.get(f"{API}/settings/features",
                         headers={"Authorization": f"Bearer {customer_token}"},
                         timeout=30)
        assert r.status_code in (401, 403), \
            f"customer JWT accepted on admin endpoint: {r.status_code}"


# ---------- /me/feature-flags ----------
class TestMeFeatureFlags:
    def test_requires_customer_jwt(self):
        r = requests.get(f"{API}/me/feature-flags", timeout=30)
        assert r.status_code in (401, 403), r.status_code

    def test_rejects_admin_jwt(self, admin_token):
        r = requests.get(f"{API}/me/feature-flags",
                         headers={"Authorization": f"Bearer {admin_token}"},
                         timeout=30)
        assert r.status_code in (401, 403), \
            f"admin JWT accepted on customer endpoint: {r.status_code}"

    def test_shape_and_false_default(self, admin_client, customer_client):
        _set_flag(admin_client, False)
        r = customer_client.get(f"{API}/me/feature-flags", timeout=30)
        assert r.status_code == 200, r.text[:300]
        data = r.json()
        assert set(data.keys()) == {"pay_and_book"}, data
        assert data["pay_and_book"] is False

    def test_reflects_tenant_patch(self, admin_client, customer_client):
        _set_flag(admin_client, True)
        r = customer_client.get(f"{API}/me/feature-flags", timeout=30)
        assert r.status_code == 200
        assert r.json()["pay_and_book"] is True
        _set_flag(admin_client, False)
        r2 = customer_client.get(f"{API}/me/feature-flags", timeout=30)
        assert r2.json()["pay_and_book"] is False


# ---------- Iter 197 regression: package details on /me/packages ----------
class TestIter197PackagesRegression:
    def test_me_packages_shape(self, customer_client):
        r = customer_client.get(f"{API}/me/packages", timeout=30)
        assert r.status_code == 200, r.text[:300]
        rows = r.json()
        assert isinstance(rows, list)
        for p in rows:
            assert "_id" not in p
            assert "id" in p and "name" in p
            assert "price" in p


# ---------- Iter 194 regression: delivered-only bag filter ----------
class TestIter194BagsRegression:
    def test_bag_summary(self, customer_client):
        r = customer_client.get(f"{API}/me/bags/summary", timeout=30)
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        for k in ("available_bags", "total_assigned", "total_collected",
                  "pending_requests"):
            assert k in d and isinstance(d[k], int)
