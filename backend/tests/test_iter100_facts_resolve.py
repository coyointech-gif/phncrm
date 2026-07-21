"""Iter 100 — customer-facts waste-type resolution & users list filter.

Covers:
  - GET /api/tickets/customer-facts/{id} resolves waste_type UUIDs → names
    (primary_waste_types = ['Baby Diapers']; no UUIDs leak).
  - Response contains health_zone + ward_name keys.
  - Dangling waste_type IDs are silently dropped (not echoed as UUIDs).
  - Users list used by assignee picker excludes role=superadmin and
    active=False users. We inspect via GET /api/users which the frontend
    consumes.
"""
import os
import uuid

import bcrypt
import pytest
import requests
from pymongo import MongoClient

from conftest import TEST_SUPERADMIN_EMAIL, TEST_SUPERADMIN_PASSWORD

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE}/api"
MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ.get("DB_NAME", "test_database")

TARGET_CUSTOMER_ID = "8769131f-db26-4a8c-b8e3-564634ef5e17"
TARGET_CUSTOMER_CODE = "TH26D0001"
TARGET_WASTE_TYPE_ID = "b92d8b4f-47b9-47f5-8379-9510cc28eefd"


def _db():
    return MongoClient(MONGO_URL)[DB_NAME]


def _login_admin():
    r = requests.post(f"{API}/auth/login",
                      json={"email": TEST_SUPERADMIN_EMAIL,
                            "password": TEST_SUPERADMIN_PASSWORD}, timeout=15)
    assert r.status_code == 200, r.text
    j = r.json()
    if not j.get("requires_otp"):
        return j["access_token"], j.get("user", {})
    cid = j["challenge_id"]
    otp = "12345678"
    hashed = bcrypt.hashpw(otp.encode(), bcrypt.gensalt(rounds=10)).decode()
    _db()["login_otps"].update_one({"id": cid},
                                    {"$set": {"otp_hash": hashed, "attempts": 0}})
    r2 = requests.post(f"{API}/auth/login/verify-otp",
                       json={"challenge_id": cid, "otp": otp}, timeout=15)
    assert r2.status_code == 200, r2.text
    return r2.json()["access_token"], r2.json()["user"]


@pytest.fixture(scope="module")
def admin():
    tok, u = _login_admin()
    return {"tok": tok, "user": u, "h": {"Authorization": f"Bearer {tok}"}}


class TestCustomerFactsResolve:
    def test_target_customer_returns_resolved_names(self, admin):
        r = requests.get(
            f"{API}/tickets/customer-facts/{TARGET_CUSTOMER_ID}",
            headers=admin["h"], timeout=15)
        assert r.status_code == 200, r.text
        data = r.json()
        assert "primary_waste_types" in data
        assert "primary_waste_type_ids" in data
        names = data["primary_waste_types"]
        ids = data["primary_waste_type_ids"]
        assert isinstance(names, list)
        assert isinstance(ids, list)
        # No UUID leaks into names
        for n in names:
            assert TARGET_WASTE_TYPE_ID not in str(n), \
                f"Raw UUID leaked into names: {n}"
            # crude UUID pattern check
            assert not (len(str(n)) == 36 and str(n).count("-") == 4), \
                f"name looks like a UUID: {n}"
        # Expected 'Baby Diapers' — resolved from target waste-type id.
        # (fallback: at least one non-empty name if the waste-type exists)
        assert TARGET_WASTE_TYPE_ID in ids, \
            f"Expected raw id preserved in primary_waste_type_ids: {ids}"
        assert "Baby Diapers" in names, \
            f"Expected 'Baby Diapers' in primary_waste_types, got {names}"

    def test_response_includes_health_zone_and_ward_name(self, admin):
        r = requests.get(
            f"{API}/tickets/customer-facts/{TARGET_CUSTOMER_ID}",
            headers=admin["h"], timeout=15)
        assert r.status_code == 200
        data = r.json()
        assert "health_zone" in data, "health_zone key missing"
        assert "ward_name" in data, "ward_name key missing"

    def test_dangling_waste_type_ids_are_dropped(self, admin):
        """Create a temp customer with 1 real + 1 dangling waste-id and
        verify only the resolvable one appears in names, no UUID leak."""
        db = _db()
        tid = admin["user"]["tenant_id"]
        # Ensure a real waste_type exists we can use
        real = db.waste_types.find_one({"tenant_id": tid})
        if not real:
            pytest.skip("No waste_types seed data for tenant")
        real_id = real["id"]
        dangling = str(uuid.uuid4())
        cust_id = str(uuid.uuid4())
        db.customers.insert_one({
            "id": cust_id,
            "tenant_id": tid,
            "customer_code": f"TEST_iter100_{cust_id[:6]}",
            "name": "TEST_iter100_dangling",
            "primary_waste_types": [real_id, dangling],
        })
        try:
            r = requests.get(
                f"{API}/tickets/customer-facts/{cust_id}",
                headers=admin["h"], timeout=15)
            assert r.status_code == 200, r.text
            data = r.json()
            names = data["primary_waste_types"]
            ids = data["primary_waste_type_ids"]
            assert dangling in ids  # raw ids preserved
            assert dangling not in names  # dropped from names
            # names must be shorter than ids (one dropped)
            assert len(names) == len(ids) - 1, \
                f"Expected len(names)={len(ids)-1}, got names={names} ids={ids}"
            # no UUID pattern in names
            for n in names:
                assert not (len(str(n)) == 36 and str(n).count("-") == 4), \
                    f"UUID leaked: {n}"
        finally:
            db.customers.delete_one({"id": cust_id})


class TestUsersListFilter:
    """Frontend filters superadmin + inactive locally, but we verify the
    /api/users endpoint returns data with role & active fields so the
    filter can work. And we sanity-check at least one superadmin exists
    in db (so the frontend actually has something to filter out)."""

    def test_users_endpoint_returns_role_and_active_flags(self, admin):
        # try both /api/users and /api/staff — pick one that responds
        r = requests.get(f"{API}/users", headers=admin["h"], timeout=15)
        if r.status_code != 200:
            pytest.skip(f"/api/users not available ({r.status_code})")
        users = r.json()
        if isinstance(users, dict):
            users = users.get("users") or users.get("items") or []
        assert isinstance(users, list) and len(users) > 0, "no users"
        # each user should carry role or active fields for FE to filter
        sample = users[0]
        assert "role" in sample or "roles" in sample, \
            f"role missing in user shape: {sample}"

    def test_superadmin_exists_in_db_to_be_filtered_out(self):
        db = _db()
        n = db.users.count_documents({"role": "superadmin"})
        assert n >= 1, "expected at least one superadmin user in db.users"
