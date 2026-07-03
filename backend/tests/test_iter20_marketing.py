"""Iter-20 — Public marketing surface tests:
- GET /api/public/branding (no auth, defaults)
- POST /api/public/leads (idempotent on duplicate phone, writes db.leads with 'notes')
- GET /api/leads (admin CRM listing — same lead surfaces with status='new')
- GET /api/branding (auth) merged with override
- PUT /api/branding (admin) — round-trip
"""
from __future__ import annotations

import os
import time

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://rescigo-master-panel.preview.emergentagent.com").rstrip("/")
from conftest import TEST_ADMIN_EMAIL as ADMIN_EMAIL, TEST_ADMIN_PASSWORD as ADMIN_PASSWORD

DEFAULT_LOGO = "/brand/rescigo-logo.png"
DEFAULT_LOGO_WHITE = "/brand/rescigo-logo-white.png"
DEFAULT_FAVICON = "/brand/favicon.png"
DEFAULT_TAGLINE = "India's Smart Waste Management Infrastructure"


@pytest.fixture(scope="session")
def session():
    return requests.Session()


@pytest.fixture(scope="session")
def admin_token(session):
    r = session.post(f"{BASE_URL}/api/auth/login",
                     json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
                     timeout=15)
    if r.status_code != 200:
        pytest.skip(f"Admin login failed: {r.status_code} {r.text}")
    body = r.json()
    return body.get("access_token") or body.get("token")


@pytest.fixture(scope="session")
def admin_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


# ---------- Public branding ----------
class TestPublicBranding:
    def test_get_returns_defaults(self, session):
        r = session.get(f"{BASE_URL}/api/public/branding", timeout=15)
        assert r.status_code == 200
        data = r.json()
        assert data["logo_url"] == DEFAULT_LOGO
        assert data["logo_white_url"] == DEFAULT_LOGO_WHITE
        assert data["favicon_url"] == DEFAULT_FAVICON
        assert data["tagline"] == DEFAULT_TAGLINE
        assert "footer_text" in data
        assert "Not just waste collection" in data["footer_text"]

    def test_no_auth_required(self, session):
        # Explicitly without Authorization header
        r = requests.get(f"{BASE_URL}/api/public/branding", timeout=15)
        assert r.status_code == 200


# ---------- Public lead capture ----------
class TestPublicLeads:
    @pytest.fixture(scope="class")
    def unique_phone(self):
        # 10-digit unique phone for this run
        return f"9{int(time.time()) % 1000000000:09d}"

    def test_create_lead_success(self, session, unique_phone):
        payload = {
            "name": "TEST_Aanya Mehta",
            "phone": unique_phone,
            "email": "test_aanya@example.com",
            "organisation": "TEST Co.",
            "role": "institution",
            "message": "Need bulk biomedical waste pickup for clinic.",
        }
        r = session.post(f"{BASE_URL}/api/public/leads", json=payload, timeout=15)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["success"] is True
        assert "id" in body and isinstance(body["id"], str)
        assert "duplicate" not in body or body.get("duplicate") is False
        # Stash for later tests
        pytest.lead_id = body["id"]
        pytest.lead_phone = unique_phone

    def test_duplicate_phone_returns_existing(self, session, unique_phone):
        payload = {
            "name": "TEST_Aanya Mehta v2",
            "phone": unique_phone,
            "role": "customer",
            "message": "Updated message text.",
        }
        r = session.post(f"{BASE_URL}/api/public/leads", json=payload, timeout=15)
        assert r.status_code == 200
        body = r.json()
        assert body["success"] is True
        assert body.get("duplicate") is True
        assert body["id"] == getattr(pytest, "lead_id", None)

    def test_invalid_email_rejected(self, session):
        r = session.post(f"{BASE_URL}/api/public/leads", json={
            "name": "TEST_Bad Email",
            "phone": f"9{int(time.time())%1000000000:09d}1",
            "email": "not-an-email",
            "role": "other",
        }, timeout=15)
        assert r.status_code == 400

    def test_lead_visible_in_admin_crm(self, session, admin_headers):
        lead_id = getattr(pytest, "lead_id", None)
        assert lead_id, "lead must have been created"
        r = session.get(f"{BASE_URL}/api/leads", headers=admin_headers, timeout=15)
        assert r.status_code == 200
        body = r.json()
        if isinstance(body, list):
            leads = body
        elif isinstance(body, dict):
            leads = body.get("items") or body.get("leads") or []
        else:
            leads = []
        assert any(l.get("id") == lead_id for l in leads), \
            f"public lead {lead_id} not found in /api/leads listing (got {len(leads)} leads)"
        # Find the lead and verify fields
        match = next((l for l in leads if l.get("id") == lead_id), None)
        assert match is not None
        assert match.get("status") == "new"
        assert match.get("source") == "homepage"
        # CRM-compatible field
        assert "notes" in match
        # role from latest update was 'customer'
        assert match.get("role") in ("customer", "institution")


# ---------- Admin branding round-trip ----------
class TestAdminBranding:
    def test_get_branding_merged(self, session, admin_headers):
        r = session.get(f"{BASE_URL}/api/branding", headers=admin_headers, timeout=15)
        assert r.status_code == 200
        data = r.json()
        assert data["logo_url"]
        assert data["tagline"]

    def test_put_branding_round_trip(self, session, admin_headers):
        original_r = session.get(f"{BASE_URL}/api/branding", headers=admin_headers, timeout=15)
        original = original_r.json()
        original_tagline = original.get("tagline", DEFAULT_TAGLINE)

        new_tag = f"TEST tagline {int(time.time())}"
        put_r = session.put(
            f"{BASE_URL}/api/branding",
            headers=admin_headers,
            json={"tagline": new_tag, "support_phone": "+91-9999000011"},
            timeout=15,
        )
        assert put_r.status_code == 200, put_r.text
        body = put_r.json()
        assert body.get("tagline") == new_tag
        assert body.get("support_phone") == "+91-9999000011"

        # Verify via GET
        verify_r = session.get(f"{BASE_URL}/api/branding", headers=admin_headers, timeout=15)
        assert verify_r.status_code == 200
        verify = verify_r.json()
        assert verify["tagline"] == new_tag
        assert verify["support_phone"] == "+91-9999000011"

        # Restore original tagline so spec'd default is preserved
        restore = session.put(
            f"{BASE_URL}/api/branding",
            headers=admin_headers,
            json={"tagline": original_tagline, "support_phone": original.get("support_phone", "")},
            timeout=15,
        )
        assert restore.status_code == 200
        restored = restore.json()
        assert restored["tagline"] == original_tagline

    def test_put_branding_requires_auth(self):
        # Use a clean session with no cookies/auth to verify endpoint enforces auth.
        r = requests.put(f"{BASE_URL}/api/branding", json={"tagline": "noauth"}, timeout=15)
        assert r.status_code in (401, 403)
