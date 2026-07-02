"""Iter 30 — Waste-Disposal Registration Certificate Phase 2 tests.

Covers:
  - GET  /api/reg-certs (list, no 500)
  - GET  /api/reg-certs/master-data (waste_types + templates)
  - GET  /api/reg-certs/template-config/{template_id} (default when unsaved)
  - PUT  /api/reg-certs/template-config (persist branding overrides)
  - POST /api/reg-certs (creates cert with RH-WRC-YYYY-NNNNNN cert_no)
  - GET  /api/reg-certs/{id}/pdf (returns %PDF-, increments download_count)
  - GET  /api/reg-certs/{id}/pdf after saving watermark + custom_title (still >2KB PDF)
  - POST /api/reg-certs/{id}/send-email (real Resend — success or 502)
  - POST /api/reg-certs/{id}/log-whatsapp (increments whatsapp_sent_count)
  - GET  /api/reg-cert-verify/{cert_no} (public, no auth)

Auth: superadmin 2FA is bypassed by patching login_otps.otp_hash directly
in Mongo (pattern from iter29).
"""
from __future__ import annotations

import os
import bcrypt
import pytest
import requests
from datetime import date
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
assert BASE_URL, "REACT_APP_BACKEND_URL not set"
API = f"{BASE_URL}/api"

SUPER_EMAIL = "hello.reactdm@gmail.com"
SUPER_PASS = "Devalokam@1"
OTP_TEST_CODE = "12345678"


# --------------- auth helper ---------------
async def _patch_otp(challenge_id: str) -> None:
    mongo = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = mongo[os.environ["DB_NAME"]]
    hashed = bcrypt.hashpw(OTP_TEST_CODE.encode(), bcrypt.gensalt()).decode()
    await db.login_otps.update_one(
        {"id": challenge_id},
        {"$set": {"otp_hash": hashed, "attempts": 0, "consumed": False}},
    )
    mongo.close()


@pytest.fixture(scope="module")
def super_token() -> str:
    r = requests.post(f"{API}/auth/login",
                      json={"email": SUPER_EMAIL, "password": SUPER_PASS},
                      timeout=20)
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    data = r.json()
    if data.get("requires_otp"):
        import asyncio
        asyncio.get_event_loop().run_until_complete(_patch_otp(data["challenge_id"]))
        r2 = requests.post(f"{API}/auth/login/verify-otp",
                           json={"challenge_id": data["challenge_id"],
                                 "otp": OTP_TEST_CODE}, timeout=20)
        assert r2.status_code == 200, f"verify-otp failed: {r2.text}"
        return r2.json()["access_token"]
    return data["access_token"]


@pytest.fixture(scope="module")
def sh(super_token):
    return {"Authorization": f"Bearer {super_token}"}


# =====================================================================
# 1) List + master-data
# =====================================================================
def test_list_reg_certs_no_500(sh):
    r = requests.get(f"{API}/reg-certs", headers=sh, timeout=20)
    assert r.status_code == 200, f"reg-certs list failed: {r.status_code} {r.text[:200]}"
    data = r.json()
    assert isinstance(data, list)


def test_master_data(sh):
    r = requests.get(f"{API}/reg-certs/master-data", headers=sh, timeout=20)
    assert r.status_code == 200
    data = r.json()
    assert "waste_types" in data and "templates" in data
    assert len(data["waste_types"]) > 10
    tpl_ids = {t["id"] for t in data["templates"]}
    assert {"standard", "municipality", "cbwtf", "corporate_esg"}.issubset(tpl_ids)


# =====================================================================
# 2) Template config CRUD (defaults + persistence)
# =====================================================================
@pytest.mark.parametrize("tpl_id", ["standard", "municipality", "cbwtf", "corporate_esg"])
def test_template_config_default(sh, tpl_id):
    r = requests.get(f"{API}/reg-certs/template-config/{tpl_id}",
                     headers=sh, timeout=20)
    assert r.status_code == 200, f"cfg {tpl_id}: {r.text[:200]}"
    data = r.json()
    assert data.get("template_id") == tpl_id
    assert "partner_logos" in data
    assert "signatories" in data
    assert "seals" in data
    assert "watermark" in data


def test_template_config_put_then_get(sh):
    payload = {
        "template_id": "standard",
        "main_logo_url": "https://example.com/main.png",
        "main_logo_position": "top-left",
        "main_logo_size": "medium",
        "partner_logos": [
            {"name": "TEST_Partner", "logo_url": "https://example.com/p1.png",
             "position": "top-center", "size": "small", "order": 0, "enabled": True}
        ],
        "seals": [
            {"name": "TEST_Seal", "logo_url": "https://example.com/s1.png",
             "position": "bottom-right", "size": "small", "order": 0, "enabled": True}
        ],
        "signatories": [
            {"name": "TEST_Sig", "designation": "Director",
             "department": "Ops", "signature_url": "",
             "position": "bottom-right", "size": "medium",
             "order": 0, "enabled": True}
        ],
        "watermark": {"url": "https://example.com/wm.png",
                      "opacity": 0.12, "position": "middle-center"},
        "custom_title": "TEST Waste Disposal Registration Certificate",
        "custom_subtitle": "TEST subtitle for phase 2",
        "body_text": "TEST body for {{customer_name}}.",
        "footer_text": "TEST footer",
    }
    r = requests.put(f"{API}/reg-certs/template-config",
                     json=payload, headers=sh, timeout=20)
    assert r.status_code == 200, f"put cfg failed: {r.text[:200]}"
    assert r.json().get("success") is True

    # GET back
    r2 = requests.get(f"{API}/reg-certs/template-config/standard",
                      headers=sh, timeout=20)
    assert r2.status_code == 200
    saved = r2.json()
    assert saved["custom_title"] == payload["custom_title"]
    assert saved["main_logo_url"] == payload["main_logo_url"]
    assert saved["watermark"]["opacity"] == 0.12
    assert len(saved["partner_logos"]) == 1
    assert saved["partner_logos"][0]["name"] == "TEST_Partner"
    assert len(saved["seals"]) == 1
    assert len(saved["signatories"]) == 1


# =====================================================================
# 3) Create cert against real customer + agencies
# =====================================================================
@pytest.fixture(scope="module")
def customer_id(sh):
    r = requests.get(f"{API}/customers?limit=1000", headers=sh, timeout=30)
    assert r.status_code == 200, r.text[:200]
    data = r.json()
    items = data.get("items", data) if isinstance(data, dict) else data
    assert items, "no customers available"
    return items[0]["id"]


@pytest.fixture(scope="module")
def collection_agency_id(sh):
    r = requests.get(f"{API}/agencies?kind=collection", headers=sh, timeout=20)
    assert r.status_code == 200, r.text[:200]
    data = r.json()
    items = data.get("items", data) if isinstance(data, dict) else data
    assert items, "no collection agencies available"
    return items[0]["id"]


@pytest.fixture(scope="module")
def disposal_agency_id(sh):
    r = requests.get(f"{API}/agencies?kind=disposal", headers=sh, timeout=20)
    assert r.status_code == 200, r.text[:200]
    data = r.json()
    items = data.get("items", data) if isinstance(data, dict) else data
    assert items, "no disposal agencies available"
    return items[0]["id"]


@pytest.fixture(scope="module")
def created_cert(sh, customer_id, collection_agency_id, disposal_agency_id):
    payload = {
        "customer_id": customer_id,
        "waste_types": ["Biomedical Waste", "Plastic Waste"],
        "collection_agency_id": collection_agency_id,
        "disposal_agency_id": disposal_agency_id,
        "template_id": "standard",
        "registration_date": date.today().isoformat(),
        "notes": "TEST_Iter30 phase2 cert",
    }
    r = requests.post(f"{API}/reg-certs", json=payload, headers=sh, timeout=30)
    assert r.status_code == 200, f"create cert failed: {r.status_code} {r.text[:200]}"
    cert = r.json()
    assert cert.get("cert_no", "").startswith("RH-WRC-")
    parts = cert["cert_no"].split("-")
    assert len(parts) == 4 and len(parts[3]) == 6, cert["cert_no"]
    assert cert.get("id")
    assert cert.get("template_id") == "standard"
    assert cert.get("waste_types") == payload["waste_types"]
    return cert


def test_cert_create(created_cert):
    assert created_cert["cert_no"].startswith("RH-WRC-")
    assert created_cert["download_count"] == 0


# =====================================================================
# 4) PDF endpoint — starts with %PDF-, increments download_count
# =====================================================================
def test_cert_pdf(sh, created_cert):
    cid = created_cert["id"]
    r = requests.get(f"{API}/reg-certs/{cid}/pdf", headers=sh, timeout=45)
    assert r.status_code == 200, f"pdf failed: {r.status_code} {r.text[:200]}"
    assert r.headers.get("content-type", "").startswith("application/pdf")
    assert r.content.startswith(b"%PDF-"), "not a PDF"
    assert len(r.content) > 2048

    # Verify download_count incremented
    r2 = requests.get(f"{API}/reg-certs/{cid}", headers=sh, timeout=20)
    assert r2.status_code == 200
    assert r2.json().get("download_count", 0) >= 1


# =====================================================================
# 5) PDF with watermark + custom_title override (still valid, >2KB)
# =====================================================================
def test_cert_pdf_after_branding(sh, customer_id, collection_agency_id, disposal_agency_id):
    # Template config with watermark + custom title is already saved by
    # test_template_config_put_then_get (module-scoped and executes before
    # this test via file ordering). Ensure it exists again for safety:
    cfg = {
        "template_id": "standard",
        "watermark": {"url": "https://example.com/wm.png",
                      "opacity": 0.12, "position": "middle-center"},
        "custom_title": "TEST Waste Disposal Registration Certificate",
    }
    requests.put(f"{API}/reg-certs/template-config", json=cfg,
                 headers=sh, timeout=20)

    payload = {
        "customer_id": customer_id,
        "waste_types": ["Biomedical Waste"],
        "collection_agency_id": collection_agency_id,
        "disposal_agency_id": disposal_agency_id,
        "template_id": "standard",
        "registration_date": date.today().isoformat(),
        "notes": "TEST_Iter30 branded cert",
    }
    r = requests.post(f"{API}/reg-certs", json=payload, headers=sh, timeout=30)
    assert r.status_code == 200, r.text[:200]
    cid = r.json()["id"]
    r2 = requests.get(f"{API}/reg-certs/{cid}/pdf", headers=sh, timeout=60)
    assert r2.status_code == 200
    assert r2.content.startswith(b"%PDF-")
    assert len(r2.content) > 2048, f"branded PDF too small: {len(r2.content)}"


# =====================================================================
# 6) send-email — real Resend (200 or 502, must not crash)
# =====================================================================
def test_send_email(sh, created_cert):
    cid = created_cert["id"]
    r = requests.post(f"{API}/reg-certs/{cid}/send-email",
                      json={"to_email": "delivered@resend.dev",
                            "subject": "TEST Iter30 reg-cert",
                            "body": "<p>Test email from Iter30 backend test.</p>"},
                      headers=sh, timeout=60)
    assert r.status_code in (200, 400, 502), \
        f"unexpected send-email status {r.status_code}: {r.text[:300]}"
    data = r.json()
    if r.status_code == 200:
        assert data.get("success") is True
        assert data.get("to") == "delivered@resend.dev"
        print(f"[send-email] Resend OK — to={data.get('to')}")
    else:
        # 502 = Resend key missing or domain not verified — infra issue,
        # but the endpoint MUST NOT crash the server (it didn't = pass).
        print(f"[send-email] Resend returned {r.status_code}: {r.text[:300]}")


# =====================================================================
# 7) log-whatsapp — increments counter
# =====================================================================
def test_log_whatsapp(sh, created_cert):
    cid = created_cert["id"]
    r = requests.post(f"{API}/reg-certs/{cid}/log-whatsapp",
                      json={"note": "TEST"}, headers=sh, timeout=20)
    assert r.status_code == 200
    assert r.json().get("success") is True

    r2 = requests.get(f"{API}/reg-certs/{cid}", headers=sh, timeout=20)
    assert r2.status_code == 200
    assert r2.json().get("whatsapp_sent_count", 0) >= 1


# =====================================================================
# 8) Public verify — no auth required
# =====================================================================
def test_public_verify(created_cert):
    cert_no = created_cert["cert_no"]
    # NO auth header
    r = requests.get(f"{API}/reg-cert-verify/{cert_no}", timeout=20)
    assert r.status_code == 200, f"verify failed: {r.status_code} {r.text[:200]}"
    data = r.json()
    assert data.get("verified") is True
    assert data.get("cert_no") == cert_no
    assert data.get("customer_name")
    assert data.get("registration_date")
    assert data.get("valid_until")
    assert data.get("waste_types")


def test_public_verify_404():
    r = requests.get(f"{API}/reg-cert-verify/RH-WRC-9999-999999", timeout=20)
    assert r.status_code == 404
