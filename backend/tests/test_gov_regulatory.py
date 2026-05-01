"""Gov Regulatory Module — full backend test suite (iter 22)."""
import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://rescigo-master-panel.preview.emergentagent.com").rstrip("/")
JWT_SECRET = os.environ.get("JWT_SECRET", "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812")
TENANT = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "test_database")

mongo = MongoClient(MONGO_URL)
dbx = mongo[DB_NAME]


def _mint(user_doc, role):
    payload = {
        "sub": user_doc["id"], "email": user_doc["email"],
        "tenant_id": user_doc["tenant_id"], "role": role,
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


# ============ ADMIN GOV-USER CRUD ============
class TestAdminGovUserCRUD:
    created_id = None
    created_email = None

    def test_list(self, admin_headers):
        r = requests.get(f"{BASE_URL}/api/admin/gov-users", headers=admin_headers)
        assert r.status_code == 200, r.text
        assert isinstance(r.json(), list)

    def test_create_rejects_short_password(self, admin_headers):
        r = requests.post(f"{BASE_URL}/api/admin/gov-users", headers=admin_headers, json={
            "name": "TEST_Short", "email": f"TEST_short_{uuid.uuid4().hex[:6]}@example.com",
            "password": "short",
        })
        assert r.status_code == 400, r.text

    def test_create_rejects_bad_role(self, admin_headers):
        r = requests.post(f"{BASE_URL}/api/admin/gov-users", headers=admin_headers, json={
            "name": "TEST_BadRole",
            "email": f"TEST_badrole_{uuid.uuid4().hex[:6]}@example.com",
            "password": "LongEnough1!", "gov_role": "evil_overlord",
        })
        assert r.status_code == 400

    def test_create_and_fetch(self, admin_headers):
        email = f"TEST_gov_{uuid.uuid4().hex[:8]}@example.com".lower()
        r = requests.post(f"{BASE_URL}/api/admin/gov-users", headers=admin_headers, json={
            "name": "TEST_Gov", "email": email, "password": "LongEnough1!",
            "gov_role": "district_officer",
            "gov_states": ["KL"], "gov_districts": ["dist_TEST"],
        })
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["email"] == email
        assert body["role"] == "govt"
        assert body["gov_districts"] == ["dist_TEST"]
        assert "password_hash" not in body
        TestAdminGovUserCRUD.created_id = body["id"]
        TestAdminGovUserCRUD.created_email = email

        # GET by id
        r2 = requests.get(f"{BASE_URL}/api/admin/gov-users/{body['id']}", headers=admin_headers)
        assert r2.status_code == 200
        assert r2.json()["email"] == email

    def test_create_rejects_duplicate_email(self, admin_headers):
        assert TestAdminGovUserCRUD.created_email, "prior create failed"
        r = requests.post(f"{BASE_URL}/api/admin/gov-users", headers=admin_headers, json={
            "name": "TEST_Dup", "email": TestAdminGovUserCRUD.created_email,
            "password": "LongEnough1!",
        })
        assert r.status_code == 400, r.text

    def test_update_and_password_change(self, admin_headers):
        uid = TestAdminGovUserCRUD.created_id
        r = requests.put(f"{BASE_URL}/api/admin/gov-users/{uid}", headers=admin_headers, json={
            "name": "TEST_Gov_Updated", "email": TestAdminGovUserCRUD.created_email,
            "gov_role": "lsgd_officer",
            "gov_states": ["KL"], "gov_districts": ["dist_TEST"],
            "gov_lsgds": ["lsgd_TEST"], "gov_wards": [],
            "password": "NewPass123!",
        })
        assert r.status_code == 200, r.text
        assert r.json()["gov_role"] == "lsgd_officer"
        # verify persisted
        r2 = requests.get(f"{BASE_URL}/api/admin/gov-users/{uid}", headers=admin_headers)
        assert r2.json()["name"] == "TEST_Gov_Updated"

    def test_deactivate_retains_row(self, admin_headers):
        uid = TestAdminGovUserCRUD.created_id
        r = requests.delete(f"{BASE_URL}/api/admin/gov-users/{uid}", headers=admin_headers)
        assert r.status_code == 200
        r2 = requests.get(f"{BASE_URL}/api/admin/gov-users/{uid}", headers=admin_headers)
        assert r2.status_code == 200
        assert r2.json()["status"] == "inactive"

    def test_cleanup(self, admin_headers):
        if TestAdminGovUserCRUD.created_id:
            dbx.users.delete_one({"id": TestAdminGovUserCRUD.created_id})


# ============ GOV PORTAL READS ============
class TestGovPortalReads:
    def test_me(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(f"{BASE_URL}/api/gov/me", headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["role"] == "govt"
        j = body["jurisdiction"]
        assert set(["states", "districts", "lsgds", "wards", "scope"]).issubset(j.keys())
        assert j["scope"] in ("national", "state", "district", "lsgd", "ward")

    def test_dashboard_keys(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(f"{BASE_URL}/api/gov/dashboard", headers=headers)
        assert r.status_code == 200, r.text
        k = r.json()
        for f in ["total_generators", "pending_generators", "waste_30d_bags",
                  "waste_30d_kg", "co2_30d_kg", "missed_pickups_30d",
                  "disposal_certificates", "compliance_score_pct", "zones",
                  "wards", "complaints_open"]:
            assert f in k, f"missing {f}"

    def test_bmw_analytics_buckets(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(f"{BASE_URL}/api/gov/bmw-analytics?period=monthly", headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        buckets = body["buckets"]
        for color in ("yellow", "red", "white", "blue"):
            assert color in buckets
            b = buckets[color]
            for fld in ("label", "hex", "contents", "bags", "kg", "share_pct"):
                assert fld in b, f"{color} missing {fld}"
        assert "unclassified" in body
        assert "total_bags" in body and "total_kg" in body
        assert "segregation_compliance_pct" in body

    def test_compliance(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(f"{BASE_URL}/api/gov/compliance", headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert "rows" in body
        # sort-asc check
        rows = body["rows"]
        if len(rows) > 1:
            assert rows[0]["compliance_pct"] <= rows[-1]["compliance_pct"]

    def test_audit_trail(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(f"{BASE_URL}/api/gov/audit-trail?limit=10", headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert "rows" in body and "count" in body

    def test_cert_verify_unknown(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(f"{BASE_URL}/api/gov/certificates/verify/UNKNOWN-{uuid.uuid4().hex[:6]}",
                         headers=headers)
        assert r.status_code == 200
        assert r.json()["valid"] is False

    def test_cert_verify_seeded(self, gov_headers):
        headers, _ = gov_headers
        seed = dbx.certificates.find_one({"tenant_id": TENANT})
        if not seed:
            pytest.skip("No seeded certificate to verify")
        cid = seed.get("certificate_no") or seed.get("id")
        r = requests.get(f"{BASE_URL}/api/gov/certificates/verify/{cid}", headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert "valid" in body and body.get("certificate_no") or body.get("cert_type")

    def test_sustainability(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(f"{BASE_URL}/api/gov/sustainability", headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert "months" in body and "totals" in body
        assert len(body["months"]) == 12
        for m in body["months"]:
            assert "month" in m and "kg" in m and "co2_kg" in m and "bags" in m

    def test_waste_report_csv(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(f"{BASE_URL}/api/gov/waste-report?period=monthly&format=csv",
                         headers=headers)
        assert r.status_code == 200
        assert "text/csv" in r.headers.get("content-type", "")
        assert "attachment" in r.headers.get("content-disposition", "").lower()

    def test_waste_report_pdf(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(f"{BASE_URL}/api/gov/waste-report?period=monthly&format=pdf",
                         headers=headers)
        assert r.status_code == 200
        assert r.headers.get("content-type", "").startswith("application/pdf")
        assert len(r.content) > 500

    def test_complaints(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(f"{BASE_URL}/api/gov/complaints", headers=headers)
        assert r.status_code == 200
        assert isinstance(r.json(), list)


# ============ AUDIT LOGGING ============
class TestAuditLogging:
    def test_audit_entries_created(self, gov_headers):
        headers, gov = gov_headers
        before = dbx.gov_audit_logs.count_documents({"user_id": gov["id"]})
        requests.get(f"{BASE_URL}/api/gov/me", headers=headers)
        requests.get(f"{BASE_URL}/api/gov/dashboard", headers=headers)
        requests.get(f"{BASE_URL}/api/gov/compliance", headers=headers)
        after = dbx.gov_audit_logs.count_documents({"user_id": gov["id"]})
        assert after - before >= 3, f"Expected >=3 new audit entries, got {after - before}"
        latest = list(dbx.gov_audit_logs.find({"user_id": gov["id"]})
                      .sort("created_at", -1).limit(1))[0]
        for k in ("user_id", "user_email", "action", "ip", "user_agent", "created_at"):
            assert k in latest


# ============ RBAC ============
class TestRBAC:
    def test_admin_cannot_call_gov_portal(self, admin_headers):
        r = requests.get(f"{BASE_URL}/api/gov/dashboard", headers=admin_headers)
        assert r.status_code == 403, r.text

    def test_gov_cannot_call_admin_gov_users(self, gov_headers):
        headers, _ = gov_headers
        r = requests.get(f"{BASE_URL}/api/admin/gov-users", headers=headers)
        assert r.status_code == 403, r.text


# ============ JURISDICTION SCOPING ============
class TestJurisdictionScoping:
    def test_district_scope_filters_customers(self, admin_headers):
        """Create scoped gov user on a synthetic district; verify /gov/customers
        returns only rows whose district_id matches."""
        # Seed 2 TEST customers, different districts
        d1 = f"dist_A_{uuid.uuid4().hex[:6]}"
        d2 = f"dist_B_{uuid.uuid4().hex[:6]}"
        c1 = {"id": str(uuid.uuid4()), "tenant_id": TENANT,
              "name": "TEST_CustA", "status": "active",
              "district_id": d1, "phone": "9" + uuid.uuid4().hex[:9],
              "created_at": datetime.now(timezone.utc).isoformat()}
        c2 = {"id": str(uuid.uuid4()), "tenant_id": TENANT,
              "name": "TEST_CustB", "status": "active",
              "district_id": d2, "phone": "9" + uuid.uuid4().hex[:9],
              "created_at": datetime.now(timezone.utc).isoformat()}
        dbx.customers.insert_many([c1, c2])

        # Create scoped gov user via admin API
        email = f"TEST_govscope_{uuid.uuid4().hex[:6]}@example.com".lower()
        r = requests.post(f"{BASE_URL}/api/admin/gov-users", headers=admin_headers, json={
            "name": "TEST_Scoped", "email": email, "password": "LongEnough1!",
            "gov_districts": [d1],
        })
        assert r.status_code == 200, r.text
        gov_doc = dbx.users.find_one({"email": email})
        assert gov_doc, f"gov user not found for {email}"
        try:
            gov_token = _mint(gov_doc, "govt")
            r = requests.get(f"{BASE_URL}/api/gov/customers",
                             headers={"Authorization": f"Bearer {gov_token}"})
            assert r.status_code == 200, r.text
            ids = [c["id"] for c in r.json()]
            assert c1["id"] in ids, "Scoped district customer missing"
            assert c2["id"] not in ids, "Customer from other district leaked!"
        finally:
            dbx.users.delete_one({"id": gov_doc["id"]})
            dbx.customers.delete_many({"id": {"$in": [c1["id"], c2["id"]]}})


# ============ LMS REGRESSION ============
class TestLMSRegression:
    def test_lms_catalog_unchanged(self):
        r = requests.get(f"{BASE_URL}/api/training/public/course-catalog")
        assert r.status_code == 200
        names = [c.get("name") for c in r.json()]
        assert any("Biomedical" in (n or "") for n in names), f"Seed regression: {names}"
