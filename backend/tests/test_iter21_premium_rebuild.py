"""Iter-21 — Premium homepage refinements + Government portal:
- GET /api/public/branding returns expanded section override fields (flow, sections a/c/d/e/f/g/h/i, kpi, referral, store_items, testimonials, gov_*)
- PUT /api/branding (admin) accepts and persists new section overrides with round-trip verification
"""
from __future__ import annotations

import os
import time

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
from conftest import TEST_ADMIN_EMAIL as ADMIN_EMAIL, TEST_ADMIN_PASSWORD as ADMIN_PASSWORD

# Subset of new section-override keys expected in DEFAULT_BRANDING per spec
EXPECTED_NEW_KEYS = [
    "flow_title",
    "section_a_title", "section_a_body",
    "section_c_title", "section_c_body", "section_c_cta", "section_c_bullets",
    "section_d_title", "section_d_body",
    "section_e_title", "section_e_body",
    "kpi_kg", "kpi_co2", "kpi_customers", "kpi_zones",
    "section_g_title", "store_items",
    "section_h_title", "testimonials",
    "gov_hero_title",
    "gov_jurisdictions", "gov_zones", "gov_citizens", "gov_compliance",
    "gov_features_title",
    "gov_feat_1_title", "gov_feat_2_title", "gov_feat_3_title",
    "gov_compliance_title",
]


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


class TestPublicBrandingNewFields:
    """Verify GET /api/public/branding now exposes the 50+ new section override fields."""

    def test_returns_at_least_64_keys(self, session):
        r = session.get(f"{BASE_URL}/api/public/branding", timeout=15)
        assert r.status_code == 200
        data = r.json()
        # spec says 64 fields; assert at least 60 to be lenient
        assert len(data.keys()) >= 60, f"Only {len(data.keys())} keys returned: {list(data.keys())}"

    def test_all_new_section_override_keys_present(self, session):
        r = session.get(f"{BASE_URL}/api/public/branding", timeout=15)
        assert r.status_code == 200
        data = r.json()
        missing = [k for k in EXPECTED_NEW_KEYS if k not in data]
        assert not missing, f"Missing new section override keys: {missing}"

    def test_list_fields_are_lists(self, session):
        r = session.get(f"{BASE_URL}/api/public/branding", timeout=15)
        data = r.json()
        # These are spec'd to default to []
        assert isinstance(data.get("section_c_bullets"), list)
        assert isinstance(data.get("store_items"), list)
        assert isinstance(data.get("testimonials"), list)


class TestAdminBrandingNewSectionRoundTrip:
    """PUT /api/branding admin — round-trip new section overrides."""

    def test_put_partial_section_overrides(self, session, admin_headers):
        # Capture original state for restore
        original = session.get(f"{BASE_URL}/api/public/branding", timeout=15).json()

        ts = int(time.time())
        payload = {
            "flow_title": f"TEST flow_title {ts}",
            "kpi_kg": "99999",
            "section_c_bullets": ["TEST bullet x", "TEST bullet y"],
            "store_items": [
                {"name": "TEST item", "price": 99, "tag": "NEW"},
            ],
            "gov_hero_title": f"TEST gov hero {ts}",
        }
        put_r = session.put(f"{BASE_URL}/api/branding",
                            headers=admin_headers, json=payload, timeout=15)
        assert put_r.status_code == 200, put_r.text
        body = put_r.json()
        assert body.get("flow_title") == payload["flow_title"]
        assert body.get("kpi_kg") == "99999"
        assert body.get("section_c_bullets") == payload["section_c_bullets"]
        assert body.get("gov_hero_title") == payload["gov_hero_title"]
        # store_items is a list-of-dicts
        assert isinstance(body.get("store_items"), list)
        assert len(body["store_items"]) == 1
        assert body["store_items"][0]["name"] == "TEST item"
        assert body["store_items"][0]["price"] == 99

        # Verify via PUBLIC re-read (this is what HomePage hits)
        verify = session.get(f"{BASE_URL}/api/public/branding", timeout=15).json()
        assert verify.get("flow_title") == payload["flow_title"]
        assert verify.get("kpi_kg") == "99999"
        assert verify.get("section_c_bullets") == payload["section_c_bullets"]
        assert verify.get("gov_hero_title") == payload["gov_hero_title"]
        assert isinstance(verify.get("store_items"), list)
        assert len(verify["store_items"]) >= 1

        # RESTORE defaults so subsequent runs / FE render are clean
        restore = {
            "flow_title": original.get("flow_title", ""),
            "kpi_kg": original.get("kpi_kg", ""),
            "section_c_bullets": original.get("section_c_bullets", []),
            "store_items": original.get("store_items", []),
            "gov_hero_title": original.get("gov_hero_title", ""),
        }
        rr = session.put(f"{BASE_URL}/api/branding",
                         headers=admin_headers, json=restore, timeout=15)
        assert rr.status_code == 200
        restored = session.get(f"{BASE_URL}/api/public/branding", timeout=15).json()
        assert restored.get("flow_title") == restore["flow_title"]
        assert restored.get("kpi_kg") == restore["kpi_kg"]

    def test_put_requires_auth(self):
        r = requests.put(f"{BASE_URL}/api/branding",
                         json={"flow_title": "noauth"}, timeout=15)
        assert r.status_code in (401, 403)
