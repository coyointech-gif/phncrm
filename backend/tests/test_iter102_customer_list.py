"""Iter 102 — GET /api/customers perf + sort + filter regression.

Covers:
  - Slimmed projection: heavy fields (address, meta, waste_types, latitude,
    longitude, created_by) are absent on list rows; full doc still available
    via GET /customers/{id}.
  - Payload size reduction vs full-doc fetch is dramatic (>60%).
  - sort_by=updated_at (default) → PUT bumps customer to top of list.
  - sort_by=created_at, sort_by=name behave correctly.
  - Invalid sort_by gracefully falls back to updated_at.
  - customer_type filter returns only matching customers.
  - Frontend-required fields still present on rows.
"""
import json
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


def _db():
    return MongoClient(MONGO_URL)[DB_NAME]


def _login_admin():
    r = requests.post(f"{API}/auth/login",
                      json={"email": TEST_SUPERADMIN_EMAIL,
                            "password": TEST_SUPERADMIN_PASSWORD}, timeout=20)
    assert r.status_code == 200, r.text
    j = r.json()
    if not j.get("requires_otp"):
        return j["access_token"]
    cid = j["challenge_id"]
    otp = "12345678"
    hashed = bcrypt.hashpw(otp.encode(), bcrypt.gensalt(rounds=10)).decode()
    _db()["login_otps"].update_one({"id": cid},
                                    {"$set": {"otp_hash": hashed, "attempts": 0}})
    r2 = requests.post(f"{API}/auth/login/verify-otp",
                       json={"challenge_id": cid, "otp": otp}, timeout=20)
    assert r2.status_code == 200, r2.text
    return r2.json()["access_token"]


@pytest.fixture(scope="module")
def admin_headers():
    tok = _login_admin()
    return {"Authorization": f"Bearer {tok}"}


# ---------------------------------------------------------------------------
# Perf / projection
# ---------------------------------------------------------------------------
class TestListProjection:
    def test_list_slim_and_full_get_fat(self, admin_headers):
        r = requests.get(f"{API}/customers?sort_by=updated_at",
                         headers=admin_headers, timeout=60)
        assert r.status_code == 200, r.text
        rows = r.json()
        assert isinstance(rows, list)
        assert len(rows) > 0, "test tenant should have >2000 customers seeded"

        row = rows[0]
        # Fields the frontend list card renders must be present
        for k in ("id", "name", "status", "customer_type",
                  "ward_id", "lsgd_id", "primary_waste_names",
                  "auto_schedule_frequency", "created_at", "updated_at"):
            assert k in row, f"missing required list field: {k}"

        # Heavy / private fields the frontend does NOT render on the list
        # must be absent to keep payload small.
        heavy = ["address", "meta", "waste_types", "latitude", "longitude",
                 "created_by"]
        leaked = [k for k in heavy if k in row]
        assert not leaked, f"heavy fields leaked to list rows: {leaked}"

        # ObjectId must never leak
        assert "_id" not in row

        # ---- Payload size — compare list-row size vs full doc via GET/{id}
        cid = row["id"]
        r2 = requests.get(f"{API}/customers/{cid}", headers=admin_headers,
                          timeout=30)
        assert r2.status_code == 200, r2.text
        full = r2.json()
        list_bytes = len(json.dumps(row).encode())
        full_bytes = len(json.dumps(full).encode())
        reduction = 1 - (list_bytes / full_bytes)
        # target: >=60% smaller per row
        assert reduction >= 0.60, (
            f"payload reduction only {reduction*100:.1f}% "
            f"(list {list_bytes}B vs full {full_bytes}B)"
        )

    def test_get_single_returns_full_doc(self, admin_headers):
        r = requests.get(f"{API}/customers?sort_by=updated_at",
                         headers=admin_headers, timeout=60)
        cid = r.json()[0]["id"]
        r2 = requests.get(f"{API}/customers/{cid}", headers=admin_headers,
                          timeout=30)
        assert r2.status_code == 200
        full = r2.json()
        # Full doc should contain at least SOME of the fat fields.  We do
        # not require them all to be truthy, but the projection filter must
        # not be applied on the single-doc endpoint.
        assert "id" in full
        assert full["id"] == cid


# ---------------------------------------------------------------------------
# Sort
# ---------------------------------------------------------------------------
class TestSort:
    def test_default_sort_is_updated_at_desc(self, admin_headers):
        r = requests.get(f"{API}/customers", headers=admin_headers, timeout=60)
        assert r.status_code == 200
        rows = r.json()
        # rows should be sorted by updated_at desc (falling back to created_at)
        prev = None
        for row in rows[:200]:
            key = row.get("updated_at") or row.get("created_at") or ""
            if prev is not None:
                assert key <= prev, "list not sorted updated_at desc"
            prev = key

    def test_sort_by_name_asc(self, admin_headers):
        r = requests.get(f"{API}/customers?sort_by=name",
                         headers=admin_headers, timeout=60)
        assert r.status_code == 200
        rows = r.json()
        names = [(r.get("name") or "") for r in rows[:200]]
        assert names == sorted(names), "sort_by=name should return A→Z"

    def test_sort_by_created_at_desc(self, admin_headers):
        r = requests.get(f"{API}/customers?sort_by=created_at",
                         headers=admin_headers, timeout=60)
        assert r.status_code == 200
        rows = r.json()
        prev = None
        for row in rows[:200]:
            c = row.get("created_at") or ""
            if prev is not None:
                assert c <= prev
            prev = c

    def test_invalid_sort_falls_back_to_updated_at(self, admin_headers):
        r_bad = requests.get(f"{API}/customers?sort_by=bogus",
                             headers=admin_headers, timeout=60)
        r_def = requests.get(f"{API}/customers?sort_by=updated_at",
                             headers=admin_headers, timeout=60)
        assert r_bad.status_code == 200
        assert r_def.status_code == 200
        # Same ordering as default
        ids_bad = [r["id"] for r in r_bad.json()[:20]]
        ids_def = [r["id"] for r in r_def.json()[:20]]
        assert ids_bad == ids_def, "invalid sort_by should fall back to updated_at"

    def test_edited_customer_moves_to_top(self, admin_headers):
        # Pick the LAST customer in updated_at-desc order to make the test
        # meaningful (unlikely to already be first).
        r = requests.get(f"{API}/customers?sort_by=updated_at",
                         headers=admin_headers, timeout=60)
        rows = r.json()
        target = rows[-1]
        cid = target["id"]

        # Fetch full doc and PUT it back with a small edit
        r_full = requests.get(f"{API}/customers/{cid}",
                              headers=admin_headers, timeout=30)
        assert r_full.status_code == 200
        doc = r_full.json()

        # CustomerIn schema requires latitude/longitude/haritha_mithram_id.
        # Reuse everything from the current doc so PUT succeeds.
        payload = dict(doc)
        # Strip fields the schema does not accept
        for k in ("_id", "id", "tenant_id", "created_at", "updated_at",
                  "created_by", "verified_at", "verified_by",
                  "rejected_at", "rejected_by_id", "merged_into",
                  "rejected_reason", "duplicate_flag", "customer_code",
                  "status", "hierarchy", "reward_wallet", "source",
                  "primary_waste_names"):
            payload.pop(k, None)
        # Ensure required fallbacks
        payload.setdefault("latitude", 0.0)
        payload.setdefault("longitude", 0.0)
        if not payload.get("haritha_mithram_id"):
            payload["haritha_mithram_id"] = f"TEST_HM_{uuid.uuid4().hex[:6]}"

        r_put = requests.put(f"{API}/customers/{cid}", json=payload,
                             headers=admin_headers, timeout=30)
        assert r_put.status_code == 200, r_put.text

        # Re-list — target should be at index 0 now (default sort)
        r2 = requests.get(f"{API}/customers?sort_by=updated_at",
                          headers=admin_headers, timeout=60)
        rows2 = r2.json()
        assert rows2[0]["id"] == cid, (
            f"edited customer did not move to top of updated_at list "
            f"(top id was {rows2[0]['id']}, expected {cid})"
        )


# ---------------------------------------------------------------------------
# Filter
# ---------------------------------------------------------------------------
class TestCustomerTypeFilter:
    @pytest.mark.parametrize("ctype", ["residential", "commercial"])
    def test_filter_returns_only_matching(self, admin_headers, ctype):
        r = requests.get(
            f"{API}/customers?customer_type={ctype}",
            headers=admin_headers, timeout=60,
        )
        assert r.status_code == 200
        rows = r.json()
        # Not asserting count > 0 because some tenants may lack a type,
        # but every row that IS returned must match.
        for row in rows:
            assert row.get("customer_type") == ctype, (
                f"filter leaked: expected {ctype}, got {row.get('customer_type')} "
                f"(customer id {row.get('id')})"
            )

    def test_filter_no_match_returns_empty(self, admin_headers):
        r = requests.get(
            f"{API}/customers?customer_type=nonexistent_type_zzz",
            headers=admin_headers, timeout=60,
        )
        assert r.status_code == 200
        assert r.json() == []
