"""Iter 23 — Gov Regulatory Enhanced (Hierarchy / Performance / Dashboard PDF).

Tests new endpoints added on top of iter 22 baseline:
  GET /api/gov/hierarchy
  GET /api/gov/dashboard?level=&scope_id=
  GET /api/gov/performance?level=&sort=
  GET /api/gov/dashboard/report.pdf
Plus audit-logging + RBAC + regression smoke for iter22 endpoints.
"""
import os
import time
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get(
    "REACT_APP_BACKEND_URL",
    "https://rescigo-master-panel.preview.emergentagent.com",
).rstrip("/")
JWT_SECRET = os.environ.get(
    "JWT_SECRET",
    "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812",
)
TENANT = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "test_database")

mongo = MongoClient(MONGO_URL)
dbx = mongo[DB_NAME]


def _mint(user_doc, role):
    payload = {
        "sub": user_doc["id"],
        "email": user_doc["email"],
        "tenant_id": user_doc["tenant_id"],
        "role": role,
        "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(hours=1),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


@pytest.fixture(scope="module")
def admin_headers():
    admin = dbx.users.find_one({"email": "reactdms@gmail.com"})
    assert admin, "Admin not seeded"
    return {"Authorization": f"Bearer {_mint(admin, admin['role'])}"}


@pytest.fixture(scope="module")
def gov_headers():
    gov = dbx.users.find_one({"email": "gov@kerala.gov.in"})
    assert gov, "gov@kerala.gov.in not seeded"
    return {"Authorization": f"Bearer {_mint(gov, 'govt')}"}, gov


# ============ /api/gov/hierarchy ============
class TestHierarchy:
    def test_returns_4_buckets(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(f"{BASE_URL}/api/gov/hierarchy", headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        for k in ("states", "districts", "lsgds", "wards"):
            assert k in body, f"missing key: {k}"
            assert isinstance(body[k], list)

    def test_node_shape(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(f"{BASE_URL}/api/gov/hierarchy", headers=headers)
        body = r.json()
        # Pick one populated bucket and assert shape
        for bucket in ("states", "districts", "lsgds", "wards"):
            if body[bucket]:
                node = body[bucket][0]
                assert "id" in node and "name" in node and "type" in node
                break
        else:
            pytest.skip("No hierarchy nodes seeded")

    def test_admin_forbidden(self, admin_headers):
        r = requests.get(f"{BASE_URL}/api/gov/hierarchy", headers=admin_headers)
        assert r.status_code == 403, r.text


# ============ /api/gov/dashboard?level=&scope_id= ============
class TestDashboardScoping:
    def test_unfiltered_baseline(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(f"{BASE_URL}/api/gov/dashboard", headers=headers)
        assert r.status_code == 200
        assert "total_generators" in r.json()

    def test_district_scope_filters(self, gov_headers):
        headers, _ = gov_headers
        # Get a district id from hierarchy
        h = requests.get(f"{BASE_URL}/api/gov/hierarchy", headers=headers).json()
        if not h.get("districts"):
            pytest.skip("No districts seeded")
        did = h["districts"][0]["id"]
        base = requests.get(f"{BASE_URL}/api/gov/dashboard", headers=headers).json()
        scoped = requests.get(
            f"{BASE_URL}/api/gov/dashboard?level=district&scope_id={did}",
            headers=headers,
        )
        assert scoped.status_code == 200, scoped.text
        s = scoped.json()
        # Scoped count must be <= base count
        assert s["total_generators"] <= base["total_generators"]


# ============ /api/gov/performance ============
class TestPerformance:
    def test_default_compliance_desc(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(
            f"{BASE_URL}/api/gov/performance?level=district&sort=compliance_desc",
            headers=headers,
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["level"] == "district"
        assert body["sort"] == "compliance_desc"
        for k in ("rows", "totals"):
            assert k in body
        if len(body["rows"]) > 1:
            assert (
                body["rows"][0]["compliance_pct"]
                >= body["rows"][-1]["compliance_pct"]
            )
        # Row shape
        if body["rows"]:
            row = body["rows"][0]
            for k in (
                "id", "name", "level", "total_generators", "active_generators",
                "pending_generators", "compliance_pct", "waste_bags_30d",
                "waste_kg_30d", "rating",
            ):
                assert k in row, f"row missing {k}"
            assert row["rating"] in ("excellent", "good", "moderate", "at_risk")

    def test_invalid_level_400(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(
            f"{BASE_URL}/api/gov/performance?level=country&sort=compliance_desc",
            headers=headers,
        )
        assert r.status_code == 400, r.text

    def test_compliance_asc_flips_order(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(
            f"{BASE_URL}/api/gov/performance?level=district&sort=compliance_asc",
            headers=headers,
        )
        assert r.status_code == 200
        rows = r.json()["rows"]
        if len(rows) > 1:
            assert rows[0]["compliance_pct"] <= rows[-1]["compliance_pct"]

    def test_waste_desc_orders_by_waste(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(
            f"{BASE_URL}/api/gov/performance?level=district&sort=waste_desc",
            headers=headers,
        )
        assert r.status_code == 200
        rows = r.json()["rows"]
        if len(rows) > 1:
            assert rows[0]["waste_kg_30d"] >= rows[-1]["waste_kg_30d"]

    def test_all_levels_accepted(self, gov_headers):
        headers, _ = gov_headers
        for lvl in ("state", "district", "lsgd", "ward"):
            r = requests.get(
                f"{BASE_URL}/api/gov/performance?level={lvl}", headers=headers,
            )
            assert r.status_code == 200, f"{lvl} -> {r.status_code} {r.text[:200]}"
            assert r.json()["level"] == lvl

    def test_admin_forbidden(self, admin_headers):
        r = requests.get(
            f"{BASE_URL}/api/gov/performance?level=district", headers=admin_headers,
        )
        assert r.status_code == 403


# ============ /api/gov/dashboard/report.pdf ============
class TestDashboardPdf:
    def test_returns_pdf(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(
            f"{BASE_URL}/api/gov/dashboard/report.pdf", headers=headers,
        )
        assert r.status_code == 200, r.text[:500]
        assert r.headers.get("content-type", "").startswith("application/pdf")
        cd = r.headers.get("content-disposition", "").lower()
        assert "attachment" in cd
        assert len(r.content) > 2000, f"PDF too small: {len(r.content)} bytes"
        # Magic bytes check
        assert r.content[:4] == b"%PDF"

    def test_accepts_level_scope_params(self, gov_headers):
        headers, _ = gov_headers
        h = requests.get(f"{BASE_URL}/api/gov/hierarchy", headers=headers).json()
        params = "?level=district"
        if h.get("districts"):
            params += f"&scope_id={h['districts'][0]['id']}"
        r = requests.get(
            f"{BASE_URL}/api/gov/dashboard/report.pdf{params}", headers=headers,
        )
        assert r.status_code == 200, r.text[:500]
        assert r.headers.get("content-type", "").startswith("application/pdf")
        assert len(r.content) > 2000

    def test_admin_forbidden(self, admin_headers):
        r = requests.get(
            f"{BASE_URL}/api/gov/dashboard/report.pdf", headers=admin_headers,
        )
        assert r.status_code == 403


# ============ AUDIT LOGGING for new endpoints ============
class TestAuditNewEndpoints:
    def test_logs_created_for_new_endpoints(self, gov_headers):
        headers, gov = gov_headers
        before = dbx.gov_audit_logs.count_documents({"user_id": gov["id"]})
        requests.get(f"{BASE_URL}/api/gov/hierarchy", headers=headers)
        requests.get(
            f"{BASE_URL}/api/gov/performance?level=district", headers=headers,
        )
        requests.get(f"{BASE_URL}/api/gov/dashboard/report.pdf", headers=headers)
        time.sleep(0.5)
        after = dbx.gov_audit_logs.count_documents({"user_id": gov["id"]})
        assert after - before >= 3, f"expected >=3 audit rows, got {after - before}"

        # Action strings
        actions = set()
        for doc in dbx.gov_audit_logs.find(
            {"user_id": gov["id"]}
        ).sort("created_at", -1).limit(20):
            actions.add(doc.get("action"))
        assert "gov.hierarchy" in actions
        assert "gov.performance" in actions
        assert "gov.dashboard.pdf" in actions or "gov.dashboard_pdf" in actions \
            or any(a and "pdf" in a for a in actions), \
            f"PDF action not found in {actions}"


# ============ REGRESSION: iter22 endpoints still alive ============
class TestRegression:
    def test_iter22_dashboard_still_works(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(f"{BASE_URL}/api/gov/dashboard", headers=headers)
        assert r.status_code == 200
        for f in ("total_generators", "compliance_score_pct", "waste_30d_kg"):
            assert f in r.json()

    def test_bmw_analytics(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(
            f"{BASE_URL}/api/gov/bmw-analytics?period=monthly", headers=headers,
        )
        assert r.status_code == 200
        assert "buckets" in r.json()

    def test_compliance(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(f"{BASE_URL}/api/gov/compliance", headers=headers)
        assert r.status_code == 200

    def test_audit_trail(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(
            f"{BASE_URL}/api/gov/audit-trail?limit=5", headers=headers,
        )
        assert r.status_code == 200

    def test_admin_gov_users_still_works(self, admin_headers):
        r = requests.get(
            f"{BASE_URL}/api/admin/gov-users", headers=admin_headers,
        )
        assert r.status_code == 200
        assert isinstance(r.json(), list)
