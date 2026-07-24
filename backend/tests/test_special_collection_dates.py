"""Iter 68 — Special Collection Dates: expand + match helpers + CRUD +
customer/staff endpoints. Uses the same OTP-bypass technique from iter67.
"""
from __future__ import annotations

import asyncio
import os
import sys
from datetime import date, timedelta
from pathlib import Path

import bcrypt
import jwt as pyjwt
import pytest
import requests
from motor.motor_asyncio import AsyncIOMotorClient

# --- env bootstrap (mirrors iter67 tests) --------------------------------
for env_path in ("/app/backend/.env", "/app/frontend/.env", "/app/backend/tests/.env.test"):
    p = Path(env_path)
    if p.exists():
        for line in p.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

sys.path.insert(0, "/app/backend")

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
ADMIN_EMAIL = os.environ.get("TEST_ADMIN_EMAIL", "reactdms@gmail.com")
ADMIN_PASS = os.environ.get("TEST_ADMIN_PASSWORD", "Kingsman@1")
OTP = "12345678"
TENANT_ID = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
JWT_SECRET = os.environ["JWT_SECRET"]


# --- OTP-bypass admin login ---------------------------------------------
async def _patch_otp(challenge_id: str) -> None:
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = client[os.environ["DB_NAME"]]
    await db.login_otps.update_one(
        {"id": challenge_id},
        {"$set": {"otp_hash": bcrypt.hashpw(OTP.encode(), bcrypt.gensalt()).decode(),
                  "attempts": 0, "consumed": False}},
    )
    client.close()


def _login_admin() -> str:
    r = requests.post(f"{API}/auth/login",
                       json={"email": ADMIN_EMAIL, "password": ADMIN_PASS}, timeout=20)
    assert r.status_code == 200, r.text
    data = r.json()
    if data.get("requires_otp"):
        asyncio.run(_patch_otp(data["challenge_id"]))
        r = requests.post(f"{API}/auth/login/verify-otp",
                           json={"challenge_id": data["challenge_id"], "otp": OTP},
                           timeout=20)
        assert r.status_code == 200, r.text
        data = r.json()
    return data["access_token"]


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def admin_token() -> str:
    return _login_admin()


# ---- helpers to mint customer / staff JWT (bypass OTP) ------------------
def _mint_customer_token(cid: str, phone: str) -> str:
    from datetime import datetime, timezone, timedelta as _td
    return pyjwt.encode(
        {"sub": cid, "phone": phone, "tenant_id": TENANT_ID,
         "type": "customer", "exp": datetime.now(timezone.utc) + _td(days=1)},
        JWT_SECRET, algorithm="HS256",
    )


def _mint_staff_token(sid: str, phone: str) -> str:
    from datetime import datetime, timezone, timedelta as _td
    return pyjwt.encode(
        {"sub": sid, "phone": phone, "tenant_id": TENANT_ID, "device_id": "",
         "type": "staff", "exp": datetime.now(timezone.utc) + _td(days=1)},
        JWT_SECRET, algorithm="HS256",
    )


# ---- fetch a real active customer ---------------------------------------
async def _fetch_first_active_customer() -> dict | None:
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = client[os.environ["DB_NAME"]]
    doc = await db.customers.find_one(
        {"tenant_id": TENANT_ID, "status": {"$in": ["active", "approved"]},
         "district_id": {"$ne": None}, "lsgd_id": {"$ne": None}},
        {"_id": 0, "id": 1, "phone": 1, "district_id": 1, "lsgd_id": 1, "zone_id": 1},
    )
    client.close()
    return doc


@pytest.fixture(scope="module")
def sample_customer() -> dict:
    c = asyncio.run(_fetch_first_active_customer())
    if not c:
        pytest.skip("No active customer with district_id/lsgd_id found for tests")
    return c


# ---- fetch a staff (any) ------------------------------------------------
async def _fetch_first_staff() -> dict | None:
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = client[os.environ["DB_NAME"]]
    doc = await db.field_staff.find_one(
        {"tenant_id": TENANT_ID}, {"_id": 0, "id": 1, "phone": 1},
    )
    client.close()
    return doc


# ---- clean-up state -----------------------------------------------------
CREATED_IDS: list[str] = []


def _cleanup_ids(token: str) -> None:
    for sid in CREATED_IDS:
        try:
            requests.delete(f"{API}/special-collection-dates/{sid}", headers=_h(token), timeout=15)
        except Exception:
            pass


# =========================================================================
# Helper unit tests (imported directly)
# =========================================================================
class TestExpandDates:
    def test_range_expansion_and_merge(self):
        from master_routes import _expand_special_dates, SpecialCollectionDateIn
        body = SpecialCollectionDateIn(
            title="t", dates=["2030-01-01", "2030-01-05"],
            range_start="2030-01-03", range_end="2030-01-06",
            all_districts=True,
        )
        out = _expand_special_dates(body)
        assert out == ["2030-01-01", "2030-01-03", "2030-01-04", "2030-01-05", "2030-01-06"]

    def test_range_reverse_order_ok(self):
        from master_routes import _expand_special_dates, SpecialCollectionDateIn
        body = SpecialCollectionDateIn(title="t",
                                        range_start="2030-01-06", range_end="2030-01-03",
                                        all_districts=True)
        out = _expand_special_dates(body)
        assert out == ["2030-01-03", "2030-01-04", "2030-01-05", "2030-01-06"]

    def test_range_too_long_rejected(self):
        from fastapi import HTTPException
        from master_routes import _expand_special_dates, SpecialCollectionDateIn
        body = SpecialCollectionDateIn(title="t",
                                        range_start="2030-01-01", range_end="2031-06-01",
                                        all_districts=True)
        with pytest.raises(HTTPException):
            _expand_special_dates(body)


class TestMatchesCustomer:
    def test_all_districts_matches_any(self):
        from master_routes import _matches_customer
        rule = {"all_districts": True, "all_lsgds": False, "all_zones": False,
                 "district_ids": [], "lsgd_ids": [], "zone_ids": []}
        assert _matches_customer(rule, {"district_id": "X"}) is True

    def test_district_id_match(self):
        from master_routes import _matches_customer
        rule = {"district_ids": ["D1"], "lsgd_ids": [], "zone_ids": []}
        assert _matches_customer(rule, {"district_id": "D1"}) is True
        assert _matches_customer(rule, {"district_id": "D2"}) is False

    def test_combined_all_axes_must_match(self):
        from master_routes import _matches_customer
        rule = {"district_ids": ["D1"], "lsgd_ids": ["L1"], "zone_ids": []}
        assert _matches_customer(rule, {"district_id": "D1", "lsgd_id": "L1"}) is True
        assert _matches_customer(rule, {"district_id": "D1", "lsgd_id": "L2"}) is False


# =========================================================================
# CRUD via live API
# =========================================================================
def _future(days: int) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


class TestCRUD:
    def test_create_requires_target(self, admin_token):
        r = requests.post(f"{API}/special-collection-dates",
                           headers=_h(admin_token),
                           json={"title": "no target",
                                  "dates": [_future(2)]},
                           timeout=15)
        assert r.status_code == 400, r.text

    def test_create_requires_dates(self, admin_token):
        r = requests.post(f"{API}/special-collection-dates",
                           headers=_h(admin_token),
                           json={"title": "no dates", "all_districts": True},
                           timeout=15)
        assert r.status_code == 400, r.text

    def test_create_and_list_and_upcoming_only(self, admin_token):
        payload = {
            "title": "TEST_SCD_all_dist",
            "notes": "auto",
            "all_districts": True,
            "dates": [_future(3), _future(5)],
            "range_start": _future(10), "range_end": _future(12),
            "is_active": True,
        }
        r = requests.post(f"{API}/special-collection-dates",
                           headers=_h(admin_token), json=payload, timeout=15)
        assert r.status_code == 200, r.text
        row = r.json()
        assert row["title"] == "TEST_SCD_all_dist"
        assert row["all_districts"] is True
        assert len(row["dates"]) == 5  # 2 discrete + 3 in range
        assert row["dates"] == sorted(row["dates"])
        CREATED_IDS.append(row["id"])

        # list contains it
        r = requests.get(f"{API}/special-collection-dates",
                          headers=_h(admin_token), timeout=15)
        assert r.status_code == 200
        ids = [x["id"] for x in r.json()]
        assert row["id"] in ids

        # upcoming_only=true — all our dates are future so still returned
        r = requests.get(f"{API}/special-collection-dates?upcoming_only=true",
                          headers=_h(admin_token), timeout=15)
        assert r.status_code == 200
        assert row["id"] in [x["id"] for x in r.json()]

    def test_upcoming_only_filters_past_and_inactive(self, admin_token):
        past = (date.today() - timedelta(days=5)).isoformat()
        payload = {
            "title": "TEST_SCD_past_only",
            "all_districts": True,
            "dates": [past],
            "is_active": True,
        }
        r = requests.post(f"{API}/special-collection-dates",
                           headers=_h(admin_token), json=payload, timeout=15)
        assert r.status_code == 200, r.text
        sid = r.json()["id"]
        CREATED_IDS.append(sid)

        r = requests.get(f"{API}/special-collection-dates?upcoming_only=true",
                          headers=_h(admin_token), timeout=15)
        ids = [x["id"] for x in r.json()]
        assert sid not in ids  # past date filtered out

    def test_update_and_delete(self, admin_token):
        payload = {"title": "TEST_SCD_upd", "all_districts": True,
                    "dates": [_future(4)], "is_active": True}
        r = requests.post(f"{API}/special-collection-dates",
                           headers=_h(admin_token), json=payload, timeout=15)
        assert r.status_code == 200
        sid = r.json()["id"]

        # PUT
        payload["title"] = "TEST_SCD_upd_v2"
        payload["dates"] = [_future(6)]
        r = requests.put(f"{API}/special-collection-dates/{sid}",
                          headers=_h(admin_token), json=payload, timeout=15)
        assert r.status_code == 200

        # verify persisted
        r = requests.get(f"{API}/special-collection-dates",
                          headers=_h(admin_token), timeout=15)
        rows = [x for x in r.json() if x["id"] == sid]
        assert rows and rows[0]["title"] == "TEST_SCD_upd_v2"
        assert rows[0]["dates"] == [_future(6)]

        # 404 wrong id on PUT
        r = requests.put(f"{API}/special-collection-dates/does-not-exist",
                          headers=_h(admin_token), json=payload, timeout=15)
        assert r.status_code == 404

        # DELETE
        r = requests.delete(f"{API}/special-collection-dates/{sid}",
                             headers=_h(admin_token), timeout=15)
        assert r.status_code == 200

        # 404 wrong id on DELETE
        r = requests.delete(f"{API}/special-collection-dates/does-not-exist",
                             headers=_h(admin_token), timeout=15)
        assert r.status_code == 404


# =========================================================================
# Customer-specific views: /customers/{cid}/..., /me/..., /staff-app/...
# =========================================================================
class TestCustomerViews:
    def test_office_endpoint_all_districts_matches(self, admin_token, sample_customer):
        payload = {"title": "TEST_SCD_office_all", "all_districts": True,
                    "dates": [_future(7)], "is_active": True}
        r = requests.post(f"{API}/special-collection-dates",
                           headers=_h(admin_token), json=payload, timeout=15)
        assert r.status_code == 200
        sid = r.json()["id"]
        CREATED_IDS.append(sid)

        r = requests.get(
            f"{API}/customers/{sample_customer['id']}/special-collection-dates",
            headers=_h(admin_token), timeout=15,
        )
        assert r.status_code == 200, r.text
        ids = [x["id"] for x in r.json().get("rules", [])]
        assert sid in ids

    def test_office_endpoint_district_targeting(self, admin_token, sample_customer):
        # Matching rule
        r = requests.post(f"{API}/special-collection-dates",
                           headers=_h(admin_token),
                           json={"title": "TEST_SCD_district_match",
                                  "district_ids": [sample_customer["district_id"]],
                                  "dates": [_future(8)], "is_active": True},
                           timeout=15)
        assert r.status_code == 200
        sid_match = r.json()["id"]; CREATED_IDS.append(sid_match)

        # Non-matching rule
        r = requests.post(f"{API}/special-collection-dates",
                           headers=_h(admin_token),
                           json={"title": "TEST_SCD_district_nomatch",
                                  "district_ids": ["some-nonexistent-district"],
                                  "dates": [_future(8)], "is_active": True},
                           timeout=15)
        assert r.status_code == 200
        sid_no = r.json()["id"]; CREATED_IDS.append(sid_no)

        r = requests.get(
            f"{API}/customers/{sample_customer['id']}/special-collection-dates",
            headers=_h(admin_token), timeout=15,
        )
        assert r.status_code == 200
        ids = [x["id"] for x in r.json().get("rules", [])]
        assert sid_match in ids
        assert sid_no not in ids

    def test_me_endpoint_customer_jwt(self, admin_token, sample_customer):
        payload = {"title": "TEST_SCD_me_all", "all_districts": True,
                    "dates": [_future(9)], "is_active": True}
        r = requests.post(f"{API}/special-collection-dates",
                           headers=_h(admin_token), json=payload, timeout=15)
        assert r.status_code == 200
        sid = r.json()["id"]; CREATED_IDS.append(sid)

        tok = _mint_customer_token(sample_customer["id"], sample_customer["phone"])
        r = requests.get(f"{API}/me/special-collection-dates",
                          headers={"Authorization": f"Bearer {tok}"}, timeout=15)
        assert r.status_code == 200, r.text
        ids = [x["id"] for x in r.json().get("rules", [])]
        assert sid in ids

    def test_staff_app_endpoint(self, admin_token, sample_customer):
        staff = asyncio.run(_fetch_first_staff())
        if not staff:
            pytest.skip("No staff row available")
        payload = {"title": "TEST_SCD_staff_all", "all_districts": True,
                    "dates": [_future(11)], "is_active": True}
        r = requests.post(f"{API}/special-collection-dates",
                           headers=_h(admin_token), json=payload, timeout=15)
        sid = r.json()["id"]; CREATED_IDS.append(sid)

        tok = _mint_staff_token(staff["id"], staff.get("phone") or "0000000000")
        r = requests.get(
            f"{API}/staff-app/customers/{sample_customer['id']}/special-collection-dates",
            headers={"Authorization": f"Bearer {tok}"}, timeout=15,
        )
        assert r.status_code == 200, r.text
        ids = [x["id"] for x in r.json().get("rules", [])]
        assert sid in ids


# =========================================================================
# Modules-catalog exposes master.special_dates + /roles/matrix
# =========================================================================
class TestModulesCatalog:
    def test_modules_catalog_has_special_dates(self, admin_token):
        r = requests.get(f"{API}/modules-catalog", headers=_h(admin_token), timeout=15)
        assert r.status_code == 200, r.text
        keys = []
        for mod in r.json().get("modules", []):
            for sub in mod.get("submodules", []):
                keys.append(sub.get("key"))
        assert "master.special_dates" in keys

    def test_roles_matrix_reachable(self, admin_token):
        r = requests.get(f"{API}/roles/matrix", headers=_h(admin_token), timeout=15)
        assert r.status_code == 200


# =========================================================================
# Autouse cleanup — remove every rule the tests seeded.
# =========================================================================
@pytest.fixture(scope="module", autouse=True)
def _teardown(admin_token):
    yield
    _cleanup_ids(admin_token)
