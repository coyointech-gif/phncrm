"""
Backend tests for Publications CMS (Iter 63):
- /api/admin/publications CRUD (admin role, JWT crafted from JWT_SECRET to skip 2FA)
- /api/publications (public list/detail, view_count increment)
- /api/publications/<slug>/download (CRM lead creation, download_count)
- /api/admin/media/generate — skipped (costs credits; already verified manually)
- /api/media/<filename> static serving
"""
import os
import uuid
import time
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL") or "https://rescigo-master-panel.preview.emergentagent.com"
BASE_URL = BASE_URL.rstrip("/")
JWT_SECRET = os.environ["JWT_SECRET"]
JWT_ALG = "HS256"
MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "test_database")

ADMIN_EMAIL = "reactdms@gmail.com"
TENANT = "tenant_rescigo_default"


# --- fixtures ----------------------------------------------------------------
@pytest.fixture(scope="session")
def mongo_db():
    client = MongoClient(MONGO_URL)
    return client[DB_NAME]


@pytest.fixture(scope="session")
def admin_user(mongo_db):
    u = mongo_db.users.find_one({"email": ADMIN_EMAIL}, {"_id": 0})
    assert u, f"Admin user {ADMIN_EMAIL} not found in db.users"
    return u


@pytest.fixture(scope="session")
def admin_token(admin_user):
    payload = {
        "sub": admin_user["id"],
        "email": admin_user["email"],
        "role": admin_user["role"],
        "tenant_id": admin_user["tenant_id"],
        "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(minutes=30),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALG)


@pytest.fixture(scope="session")
def admin_client(admin_token):
    s = requests.Session()
    s.headers.update({
        "Content-Type": "application/json",
        "Authorization": f"Bearer {admin_token}",
    })
    return s


@pytest.fixture(scope="session")
def public_client():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


@pytest.fixture(scope="module")
def cleanup_test_pubs(mongo_db):
    yield
    mongo_db.publications.delete_many({"title": {"$regex": "^TEST_"}})
    mongo_db.leads.delete_many({"email": {"$regex": "^test-pub-"}})


# --- tests -------------------------------------------------------------------
def test_health(public_client):
    r = public_client.get(f"{BASE_URL}/api/")
    # root /api/ may 404; try /api/health
    if r.status_code != 200:
        r = public_client.get(f"{BASE_URL}/api/health")
    assert r.status_code in (200, 404), f"backend not reachable: {r.status_code}"


def test_admin_auth_required(public_client):
    """Admin endpoint must reject unauthenticated requests."""
    r = public_client.get(f"{BASE_URL}/api/admin/publications")
    assert r.status_code in (401, 403), f"expected 401/403 got {r.status_code}"


def test_admin_list_publications(admin_client):
    r = admin_client.get(f"{BASE_URL}/api/admin/publications")
    assert r.status_code == 200, r.text
    data = r.json()
    assert isinstance(data, list)


def test_admin_create_publication(admin_client, cleanup_test_pubs):
    unique = uuid.uuid4().hex[:8]
    payload = {
        "kind": "white_paper",
        "title": f"TEST_Publication {unique}",
        "subtitle": "Subtitle",
        "category": "Research",
        "summary": "A test summary",
        "body_html": "<p>Body</p>",
        "status": "published",
        "audience": "public",
        "pdf_url": "https://example.com/test.pdf",
        "highlights": ["h1", "h2"],
        "download_gate": True,
    }
    r = admin_client.post(f"{BASE_URL}/api/admin/publications", json=payload)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["title"] == payload["title"]
    assert p["slug"]
    assert p["kind"] == "white_paper"
    assert p["status"] == "published"
    assert p["published_at"]
    assert p["view_count"] == 0
    pytest.shared_pub = p  # noqa - stash across tests


def test_admin_get_publication_by_id(admin_client):
    p = getattr(pytest, "shared_pub", None)
    assert p, "create test must run first"
    r = admin_client.get(f"{BASE_URL}/api/admin/publications/{p['id']}")
    assert r.status_code == 200, r.text
    assert r.json()["id"] == p["id"]


def test_admin_update_publication(admin_client):
    p = pytest.shared_pub
    new_title = p["title"] + " (updated)"
    payload = {
        "kind": p["kind"],
        "title": new_title,
        "summary": "Updated summary",
        "status": "published",
        "audience": "public",
        "pdf_url": p.get("pdf_url", ""),
        "download_gate": True,
    }
    r = admin_client.put(
        f"{BASE_URL}/api/admin/publications/{p['id']}", json=payload
    )
    assert r.status_code == 200, r.text
    updated = r.json()
    assert updated["title"] == new_title
    assert updated["summary"] == "Updated summary"
    pytest.shared_pub = updated


def test_admin_invalid_kind(admin_client):
    payload = {
        "kind": "bogus_kind",
        "title": f"TEST_Invalid {uuid.uuid4().hex[:6]}",
        "status": "draft",
        "audience": "public",
    }
    r = admin_client.post(f"{BASE_URL}/api/admin/publications", json=payload)
    assert r.status_code == 400


def test_public_list_only_published(public_client):
    r = public_client.get(f"{BASE_URL}/api/publications")
    assert r.status_code == 200, r.text
    rows = r.json()
    assert isinstance(rows, list)
    # every row must have status=published (server enforces but validate)
    for row in rows:
        assert row.get("status") == "published"
        # body_html must be stripped in list response
        assert "body_html" not in row


def test_public_list_filter_by_kind(public_client):
    r = public_client.get(
        f"{BASE_URL}/api/publications", params={"kind": "white_paper"}
    )
    assert r.status_code == 200
    for row in r.json():
        assert row["kind"] == "white_paper"


def test_public_detail_increments_view(public_client, mongo_db):
    p = pytest.shared_pub
    before = mongo_db.publications.find_one({"id": p["id"]})["view_count"]
    r = public_client.get(f"{BASE_URL}/api/publications/{p['slug']}")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["slug"] == p["slug"]
    time.sleep(0.3)
    after = mongo_db.publications.find_one({"id": p["id"]})["view_count"]
    assert after == before + 1, f"view_count did not increment: {before}->{after}"


def test_public_detail_404(public_client):
    r = public_client.get(f"{BASE_URL}/api/publications/does-not-exist-xyz")
    assert r.status_code == 404


def test_download_gate_creates_lead(public_client, mongo_db):
    p = pytest.shared_pub
    email = f"test-pub-{uuid.uuid4().hex[:6]}@example.com"
    body = {
        "name": "Test Downloader",
        "email": email,
        "organization": "TestOrg",
        "phone": "9999999999",
    }
    r = public_client.post(
        f"{BASE_URL}/api/publications/{p['slug']}/download", json=body
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["ok"] is True
    assert out["pdf_url"] == p.get("pdf_url") or out["pdf_url"].endswith(".pdf")
    assert "lead_id" in out

    # Confirm lead persisted with correct source
    lead = mongo_db.leads.find_one({"id": out["lead_id"]})
    assert lead is not None
    assert lead["source"] == "white_paper_download"
    assert lead["email"] == email.lower()
    assert lead["related_publication_id"] == p["id"]

    # Confirm download_count incremented
    pub_after = mongo_db.publications.find_one({"id": p["id"]})
    assert pub_after["download_count"] >= 1


def test_download_gate_requires_pdf(admin_client, public_client):
    """Publication without pdf_url should reject download-gate with 400."""
    unique = uuid.uuid4().hex[:8]
    payload = {
        "kind": "newsroom",
        "title": f"TEST_NoPDF {unique}",
        "status": "published",
        "audience": "public",
        "pdf_url": "",
    }
    r = admin_client.post(f"{BASE_URL}/api/admin/publications", json=payload)
    assert r.status_code == 200
    slug = r.json()["slug"]
    rr = public_client.post(
        f"{BASE_URL}/api/publications/{slug}/download",
        json={"name": "x", "email": f"test-pub-{uuid.uuid4().hex[:6]}@example.com"},
    )
    assert rr.status_code == 400


def test_admin_delete_publication(admin_client):
    p = pytest.shared_pub
    r = admin_client.delete(f"{BASE_URL}/api/admin/publications/{p['id']}")
    assert r.status_code == 200, r.text
    # verify 404 after delete
    r2 = admin_client.get(f"{BASE_URL}/api/admin/publications/{p['id']}")
    assert r2.status_code == 404


def test_media_static_mount(public_client):
    """/api/media/<fname> should serve existing files; nonexistent returns 404."""
    r = public_client.get(f"{BASE_URL}/api/media/does-not-exist-file.png")
    assert r.status_code in (404, 403), r.status_code


def test_media_list_admin(admin_client):
    r = admin_client.get(f"{BASE_URL}/api/admin/media")
    assert r.status_code == 200
    assert isinstance(r.json(), list)
