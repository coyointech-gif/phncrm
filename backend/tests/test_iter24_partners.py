"""Iter24 — Training Partner infrastructure tests.

Covers:
  - Admin partner CRUD (list/create/update/deactivate)
  - Validation (tier, category, slug uniqueness)
  - Aggregates (user_count / certificate_count)
  - Seed admin + magic link
  - CSV bulk upload + template download
  - Partner passwordless auth (magic + OTP)
  - Partner portal endpoints + RBAC + scoping
  - Public co-branded landing
"""
from __future__ import annotations

import io
import os
import time
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests

BASE_URL = os.environ.get(
    "REACT_APP_BACKEND_URL",
    "https://rescigo-master-panel.preview.emergentagent.com",
).rstrip("/")
JWT_SECRET = "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"
TENANT_ID = "tenant_rescigo_default"
API = f"{BASE_URL}/api"


# ---- Fixtures --------------------------------------------------------
def _craft_admin_token() -> str:
    """Bypass 2FA by signing an admin JWT with the known secret. The
    server's /api/auth/me will reject if the user_id doesn't exist, but
    require_roles only checks the decoded role on tokens that pass
    decode + user lookup. We therefore lookup the seeded admin id via
    /api/auth/users — simpler: log in via the password+otp flow is gated;
    instead use the seeded admin user id by hitting the public health
    endpoint and falling back to crafting via the env-known admin id.
    Real admin id is in DB — fetch via authenticated proxy by signing
    a JWT for the email we know.
    """
    # We must use a real user_id from db.users. We don't have direct
    # mongo access here — but we know the admin email. Sign with email
    # as sub will fail user lookup. So we fetch users via an admin
    # endpoint... which requires auth. Catch-22. Solution: query mongo
    # via the local pymongo driver.
    raise NotImplementedError


@pytest.fixture(scope="session")
def admin_token():
    """Get a valid admin token by querying mongo for the admin user id
    and signing a JWT directly with JWT_SECRET (decode_token + lookup
    in db.users will succeed)."""
    from pymongo import MongoClient
    client = MongoClient("mongodb://localhost:27017")
    db = client["test_database"]
    u = db.users.find_one({"email": "reactdms@gmail.com"}) \
        or db.users.find_one({"role": "admin"}) \
        or db.users.find_one({"role": "superadmin"})
    if not u:
        pytest.skip("No admin user found in DB")
    payload = {
        "sub": u["id"], "email": u["email"], "role": u["role"],
        "tenant_id": u.get("tenant_id", TENANT_ID), "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(hours=2),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


@pytest.fixture(scope="session")
def admin_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}",
            "Content-Type": "application/json"}


@pytest.fixture(scope="session")
def created_partners():
    """Track partner ids for cleanup."""
    ids = []
    yield ids
    # Cleanup at session end
    from pymongo import MongoClient
    client = MongoClient("mongodb://localhost:27017")
    db = client["test_database"]
    if ids:
        db.training_partners.delete_many({"id": {"$in": ids}})
        db.training_partner_users.delete_many({"partner_id": {"$in": ids}})
        db.partner_login_otps.delete_many({})


# ---- Admin CRUD ------------------------------------------------------
class TestAdminCRUD:
    def test_list_partners_smoke(self, admin_headers):
        r = requests.get(f"{API}/admin/training-partners", headers=admin_headers)
        assert r.status_code == 200, r.text
        rows = r.json()
        assert isinstance(rows, list)
        # If any partners exist, they should have the aggregate keys
        for row in rows:
            if "id" in row:
                assert "user_count" in row
                assert "certificate_count" in row

    def test_create_partner_full(self, admin_headers, created_partners):
        body = {
            "name": f"TEST_Hospital_{uuid.uuid4().hex[:8]}",
            "category": "hospital", "tier": "professional",
            "license_number": "KMC-9988",
            "contact_person": "Dr Test", "contact_email": "ct@test.com",
            "primary_color": "#0B4F8C",
            "intro_message": "Welcome",
            "assigned_course_ids": [],
        }
        r = requests.post(f"{API}/admin/training-partners",
                          headers=admin_headers, json=body)
        assert r.status_code == 200, r.text
        p = r.json()
        assert p["name"] == body["name"]
        assert p["tier"] == "professional"
        assert p["category"] == "hospital"
        assert "slug" in p and p["slug"]
        assert p["status"] == "active"
        created_partners.append(p["id"])

    def test_create_rejects_invalid_tier(self, admin_headers):
        body = {"name": "TEST_BadTier", "tier": "platinum", "category": "hospital"}
        r = requests.post(f"{API}/admin/training-partners",
                          headers=admin_headers, json=body)
        assert r.status_code == 400, r.text

    def test_create_rejects_invalid_category(self, admin_headers):
        body = {"name": "TEST_BadCat", "tier": "basic", "category": "spa"}
        r = requests.post(f"{API}/admin/training-partners",
                          headers=admin_headers, json=body)
        assert r.status_code == 400, r.text

    def test_slug_uniqueness(self, admin_headers, created_partners):
        name = f"TEST_Slug_{uuid.uuid4().hex[:6]}"
        body = {"name": name, "category": "hospital", "tier": "basic"}
        r1 = requests.post(f"{API}/admin/training-partners",
                           headers=admin_headers, json=body)
        r2 = requests.post(f"{API}/admin/training-partners",
                           headers=admin_headers, json=body)
        assert r1.status_code == 200 and r2.status_code == 200
        s1, s2 = r1.json()["slug"], r2.json()["slug"]
        assert s1 != s2
        assert s2.endswith("-2")
        created_partners.extend([r1.json()["id"], r2.json()["id"]])

    def test_slug_format(self, admin_headers, created_partners):
        body = {"name": "Amrita Institute of Medical Sciences TEST",
                "category": "medical_college", "tier": "enterprise"}
        r = requests.post(f"{API}/admin/training-partners",
                          headers=admin_headers, json=body)
        assert r.status_code == 200
        slug = r.json()["slug"]
        assert slug.startswith("amrita-institute-of-medical-sciences-test")
        created_partners.append(r.json()["id"])

    def test_update_and_deactivate(self, admin_headers, created_partners):
        # create
        body = {"name": f"TEST_UD_{uuid.uuid4().hex[:6]}",
                "category": "ngo", "tier": "basic"}
        r = requests.post(f"{API}/admin/training-partners",
                          headers=admin_headers, json=body)
        assert r.status_code == 200
        pid = r.json()["id"]
        created_partners.append(pid)
        # update
        body2 = {**body, "tier": "professional", "intro_message": "Updated"}
        r2 = requests.put(f"{API}/admin/training-partners/{pid}",
                          headers=admin_headers, json=body2)
        assert r2.status_code == 200
        assert r2.json()["tier"] == "professional"
        assert r2.json()["intro_message"] == "Updated"
        # deactivate
        r3 = requests.delete(f"{API}/admin/training-partners/{pid}",
                             headers=admin_headers)
        assert r3.status_code == 200
        # verify status=inactive retained
        r4 = requests.get(f"{API}/admin/training-partners/{pid}",
                          headers=admin_headers)
        assert r4.status_code == 200
        assert r4.json()["status"] == "inactive"

    def test_filters(self, admin_headers):
        r = requests.get(f"{API}/admin/training-partners?category=hospital&tier=basic",
                         headers=admin_headers)
        assert r.status_code == 200
        for row in r.json():
            assert row["category"] == "hospital"
            assert row["tier"] == "basic"


# ---- Seed admin + magic ----------------------------------------------
class TestSeedAdminAndAuth:
    @pytest.fixture(scope="class")
    def partner_with_admin(self, admin_headers, created_partners):
        body = {"name": f"TEST_Auth_{uuid.uuid4().hex[:6]}",
                "category": "hospital", "tier": "professional"}
        r = requests.post(f"{API}/admin/training-partners",
                          headers=admin_headers, json=body)
        assert r.status_code == 200
        pid = r.json()["id"]
        created_partners.append(pid)
        email = f"test_admin_{uuid.uuid4().hex[:6]}@test.example"
        r2 = requests.post(f"{API}/admin/training-partners/{pid}/seed-admin",
                           headers=admin_headers,
                           json={"email": email, "name": "Test Admin",
                                 "role": "partner_admin"})
        assert r2.status_code == 200, r2.text
        seeded = r2.json()
        assert "magic_token" in seeded
        assert "activate_url" in seeded
        assert seeded["activate_url"].endswith(f"magic={seeded['magic_token']}")
        return {"pid": pid, "email": email, "magic": seeded["magic_token"],
                "uid": seeded["id"]}

    def test_seed_duplicate_rejected(self, admin_headers, partner_with_admin):
        r = requests.post(
            f"{API}/admin/training-partners/{partner_with_admin['pid']}/seed-admin",
            headers=admin_headers,
            json={"email": partner_with_admin["email"], "name": "dup",
                  "role": "partner_admin"})
        assert r.status_code == 400

    def test_magic_link_login(self, partner_with_admin):
        r = requests.post(f"{API}/public/partner/auth/login-otp",
                          json={"email": partner_with_admin["email"],
                                "magic": partner_with_admin["magic"]})
        assert r.status_code == 200, r.text
        data = r.json()
        assert data.get("via") == "magic"
        assert "access_token" in data
        assert data["user"]["email"] == partner_with_admin["email"]
        # Save token for later test
        partner_with_admin["token"] = data["access_token"]

    def test_otp_request(self, partner_with_admin):
        r = requests.post(f"{API}/public/partner/auth/login-otp",
                          json={"email": partner_with_admin["email"]})
        assert r.status_code == 200, r.text
        data = r.json()
        assert "challenge_id" in data
        assert data["email"] == partner_with_admin["email"]
        assert data["ttl_seconds"] > 0
        partner_with_admin["challenge_id"] = data["challenge_id"]

    def test_otp_verify_wrong(self, partner_with_admin):
        r = requests.post(f"{API}/public/partner/auth/login-verify",
                          json={"challenge_id": partner_with_admin["challenge_id"],
                                "otp": "00000000"})
        assert r.status_code == 401

    def test_login_unknown_email(self):
        r = requests.post(f"{API}/public/partner/auth/login-otp",
                          json={"email": f"nobody_{uuid.uuid4().hex}@x.com"})
        assert r.status_code == 403

    def test_partner_me(self, partner_with_admin):
        token = partner_with_admin["token"]
        r = requests.get(f"{API}/partner/me",
                         headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200
        data = r.json()
        assert "user" in data and "partner" in data
        assert data["user"]["email"] == partner_with_admin["email"]
        assert data["partner"]["id"] == partner_with_admin["pid"]

    def test_partner_dashboard(self, partner_with_admin):
        token = partner_with_admin["token"]
        r = requests.get(f"{API}/partner/dashboard",
                         headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200
        data = r.json()
        for k in ("total_users", "active_users", "total_enrollments",
                  "completion_pct", "certificate_count", "expiring_30d"):
            assert k in data

    def test_partner_users_crud(self, partner_with_admin):
        token = partner_with_admin["token"]
        h = {"Authorization": f"Bearer {token}",
             "Content-Type": "application/json"}
        # list
        r = requests.get(f"{API}/partner/users", headers=h)
        assert r.status_code == 200
        # create as admin
        new_email = f"learner_{uuid.uuid4().hex[:6]}@test.example"
        r2 = requests.post(f"{API}/partner/users", headers=h,
                           json={"name": "L1", "email": new_email,
                                 "role": "partner_learner"})
        assert r2.status_code == 200
        uid = r2.json()["id"]
        # delete
        r3 = requests.delete(f"{API}/partner/users/{uid}", headers=h)
        assert r3.status_code == 200

    def test_partner_branding_round_trip(self, partner_with_admin):
        token = partner_with_admin["token"]
        h = {"Authorization": f"Bearer {token}",
             "Content-Type": "application/json"}
        r = requests.get(f"{API}/partner/branding", headers=h)
        assert r.status_code == 200
        # update
        r2 = requests.put(f"{API}/partner/branding", headers=h,
                          json={"primary_color": "#FF0000",
                                "intro_message": "Hi"})
        assert r2.status_code == 200
        r3 = requests.get(f"{API}/partner/branding", headers=h)
        assert r3.json()["primary_color"] == "#FF0000"

    def test_partner_programs(self, partner_with_admin):
        token = partner_with_admin["token"]
        r = requests.get(f"{API}/partner/programs",
                         headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_partner_progress_certs(self, partner_with_admin):
        token = partner_with_admin["token"]
        h = {"Authorization": f"Bearer {token}"}
        r1 = requests.get(f"{API}/partner/progress", headers=h)
        r2 = requests.get(f"{API}/partner/certificates", headers=h)
        assert r1.status_code == 200 and isinstance(r1.json(), list)
        assert r2.status_code == 200 and isinstance(r2.json(), list)


# ---- CSV upload ------------------------------------------------------
class TestCSV:
    @pytest.fixture(scope="class")
    def csv_partner(self, admin_headers, created_partners):
        r = requests.post(f"{API}/admin/training-partners",
                          headers=admin_headers,
                          json={"name": f"TEST_CSV_{uuid.uuid4().hex[:6]}",
                                "category": "hospital", "tier": "basic"})
        pid = r.json()["id"]
        created_partners.append(pid)
        return pid

    def test_csv_template(self, admin_token, csv_partner):
        r = requests.get(
            f"{API}/admin/training-partners/{csv_partner}/users/template.csv",
            headers={"Authorization": f"Bearer {admin_token}"})
        assert r.status_code == 200
        ct = r.headers.get("content-type", "")
        assert "csv" in ct or "octet-stream" in ct
        assert "name" in r.text and "email" in r.text

    def test_csv_upload_ok(self, admin_token, csv_partner):
        csv_data = (
            "name,email,phone,department,role\n"
            f"User One,csvuser1_{uuid.uuid4().hex[:4]}@t.com,123,Lab,partner_learner\n"
            f"User Two,csvuser2_{uuid.uuid4().hex[:4]}@t.com,456,IT,partner_learner\n"
        )
        r = requests.post(
            f"{API}/admin/training-partners/{csv_partner}/users/csv",
            headers={"Authorization": f"Bearer {admin_token}"},
            files={"file": ("u.csv", csv_data, "text/csv")},
        )
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["created"] == 2
        assert d["error_count"] == 0

    def test_csv_missing_columns(self, admin_token, csv_partner):
        bad_csv = "fullname,emailaddr\nA,a@b.com\n"
        r = requests.post(
            f"{API}/admin/training-partners/{csv_partner}/users/csv",
            headers={"Authorization": f"Bearer {admin_token}"},
            files={"file": ("u.csv", bad_csv, "text/csv")},
        )
        assert r.status_code == 400


# ---- Public landing --------------------------------------------------
class TestPublicLanding:
    def test_landing_404_unknown(self):
        r = requests.get(f"{API}/public/partner/hospital/no-such-slug-xyz")
        assert r.status_code == 404

    def test_landing_inactive_404(self, admin_headers, created_partners):
        body = {"name": f"TEST_Inactive_{uuid.uuid4().hex[:6]}",
                "category": "hospital", "tier": "basic"}
        r = requests.post(f"{API}/admin/training-partners",
                          headers=admin_headers, json=body)
        pid = r.json()["id"]
        slug = r.json()["slug"]
        created_partners.append(pid)
        # deactivate
        requests.delete(f"{API}/admin/training-partners/{pid}",
                        headers=admin_headers)
        r2 = requests.get(f"{API}/public/partner/hospital/{slug}")
        assert r2.status_code == 404

    def test_landing_active_ok(self, admin_headers, created_partners):
        body = {"name": f"TEST_Public_{uuid.uuid4().hex[:6]}",
                "category": "hospital", "tier": "professional",
                "primary_color": "#FF8800", "intro_message": "Hi"}
        r = requests.post(f"{API}/admin/training-partners",
                          headers=admin_headers, json=body)
        pid = r.json()["id"]
        slug = r.json()["slug"]
        created_partners.append(pid)
        r2 = requests.get(f"{API}/public/partner/hospital/{slug}")
        assert r2.status_code == 200
        d = r2.json()
        assert "partner" in d and "courses" in d and "course_count" in d
        assert d["partner"]["slug"] == slug
        assert d["partner"]["primary_color"] == "#FF8800"


# ---- RBAC cross checks -----------------------------------------------
class TestRBAC:
    def test_admin_token_on_partner_route_rejected(self, admin_token):
        r = requests.get(f"{API}/partner/me",
                         headers={"Authorization": f"Bearer {admin_token}"})
        assert r.status_code == 401

    def test_partner_token_on_admin_route_rejected(self, admin_headers,
                                                     created_partners):
        # Create partner + seed → magic login → use that token on admin
        body = {"name": f"TEST_RBAC_{uuid.uuid4().hex[:6]}",
                "category": "hospital", "tier": "basic"}
        r = requests.post(f"{API}/admin/training-partners",
                          headers=admin_headers, json=body)
        pid = r.json()["id"]
        created_partners.append(pid)
        email = f"rbac_{uuid.uuid4().hex[:6]}@t.example"
        r2 = requests.post(f"{API}/admin/training-partners/{pid}/seed-admin",
                           headers=admin_headers,
                           json={"email": email, "name": "X",
                                 "role": "partner_admin"})
        magic = r2.json()["magic_token"]
        r3 = requests.post(f"{API}/public/partner/auth/login-otp",
                           json={"email": email, "magic": magic})
        token = r3.json()["access_token"]
        r4 = requests.get(f"{API}/admin/training-partners",
                          headers={"Authorization": f"Bearer {token}"})
        assert r4.status_code == 401

    def test_partner_learner_cannot_create_user(self, admin_headers,
                                                  created_partners):
        body = {"name": f"TEST_Learner_{uuid.uuid4().hex[:6]}",
                "category": "hospital", "tier": "basic"}
        r = requests.post(f"{API}/admin/training-partners",
                          headers=admin_headers, json=body)
        pid = r.json()["id"]
        created_partners.append(pid)
        email = f"learn_{uuid.uuid4().hex[:6]}@t.example"
        r2 = requests.post(f"{API}/admin/training-partners/{pid}/seed-admin",
                           headers=admin_headers,
                           json={"email": email, "name": "Le",
                                 "role": "partner_learner"})
        magic = r2.json()["magic_token"]
        r3 = requests.post(f"{API}/public/partner/auth/login-otp",
                           json={"email": email, "magic": magic})
        token = r3.json()["access_token"]
        h = {"Authorization": f"Bearer {token}",
             "Content-Type": "application/json"}
        r4 = requests.post(f"{API}/partner/users", headers=h,
                           json={"name": "x", "email": "x@x.com",
                                 "role": "partner_learner"})
        assert r4.status_code == 403
        # branding update also forbidden
        r5 = requests.put(f"{API}/partner/branding", headers=h,
                          json={"primary_color": "#000"})
        assert r5.status_code == 403


# ---- Cross-partner isolation -----------------------------------------
class TestPartnerScoping:
    def test_partner_a_cannot_see_b(self, admin_headers, created_partners):
        # partner A
        rA = requests.post(f"{API}/admin/training-partners",
                           headers=admin_headers,
                           json={"name": f"TEST_A_{uuid.uuid4().hex[:6]}",
                                 "category": "hospital", "tier": "basic"})
        pidA = rA.json()["id"]
        created_partners.append(pidA)
        emailA = f"a_{uuid.uuid4().hex[:6]}@t.example"
        sA = requests.post(f"{API}/admin/training-partners/{pidA}/seed-admin",
                           headers=admin_headers,
                           json={"email": emailA, "name": "A",
                                 "role": "partner_admin"})
        magicA = sA.json()["magic_token"]
        tokA = requests.post(f"{API}/public/partner/auth/login-otp",
                             json={"email": emailA,
                                   "magic": magicA}).json()["access_token"]
        # partner B + a learner
        rB = requests.post(f"{API}/admin/training-partners",
                           headers=admin_headers,
                           json={"name": f"TEST_B_{uuid.uuid4().hex[:6]}",
                                 "category": "hospital", "tier": "basic"})
        pidB = rB.json()["id"]
        created_partners.append(pidB)
        emailB = f"b_{uuid.uuid4().hex[:6]}@t.example"
        requests.post(f"{API}/admin/training-partners/{pidB}/seed-admin",
                      headers=admin_headers,
                      json={"email": emailB, "name": "B",
                            "role": "partner_admin"})
        # users seen by A must not include B
        r = requests.get(f"{API}/partner/users",
                         headers={"Authorization": f"Bearer {tokA}"})
        assert r.status_code == 200
        emails = [u["email"] for u in r.json()]
        assert emailA in emails
        assert emailB not in emails
