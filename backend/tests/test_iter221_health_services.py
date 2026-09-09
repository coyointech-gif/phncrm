"""Iter 221 · Health Services foundation regression tests.

Covers:
  - Boot-time seed & backfill (services_catalogue + service_partners.arm)
  - Catalogue CRUD
  - HSR create + list + patch
  - InstaBook tier + fairness endpoints
  - Trust vault CRUD
  - Command centre summary tiles
"""
import os
import sys
import pytest
import jwt
import datetime
import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))


API = os.environ.get("BACKEND_URL") or "http://localhost:8001"
BASE = f"{API}/api"


def _token(user_id="ae261b3a-cbc7-4e5b-aee9-cb953598d3e2",
             role="superadmin",
             tenant="tenant_rescigo_default"):
    secret = os.environ.get("JWT_SECRET") or \
      "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"
    return jwt.encode({
        "sub": user_id, "email": "hello.reactdm@gmail.com",
        "role": role, "tenant_id": tenant,
        "type": "access",
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, secret, algorithm="HS256")


@pytest.fixture
def hdrs():
    return {"Authorization": f"Bearer {_token()}"}


def test_summary_renders(hdrs):
    r = httpx.get(f"{BASE}/health-services/summary", headers=hdrs, timeout=10)
    assert r.status_code == 200
    d = r.json()
    for k in ("services_active", "partners_health", "hsr_open", "hsr_total", "trust_expiring"):
        assert k in d


def test_catalogue_seeded(hdrs):
    r = httpx.get(f"{BASE}/health-services/catalogue?arm=health&active=true",
                    headers=hdrs, timeout=10)
    assert r.status_code == 200
    d = r.json()
    # At least the Wave-1 seed should be present
    assert d["count"] >= 20
    codes = {s["code"] for s in d["services"]}
    for expected in ["gp_consult", "ambulance_bls", "home_nurse_visit", "op_appointment"]:
        assert expected in codes


def test_catalogue_crud(hdrs):
    payload = {"code": "iter221_test_svc", "name": "Test service iter221",
                "arm": "health", "category": "consult", "base_price": 199,
                "mode": "hybrid"}
    # Create
    r = httpx.post(f"{BASE}/health-services/catalogue", headers=hdrs, json=payload, timeout=10)
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    # Duplicate rejected
    r2 = httpx.post(f"{BASE}/health-services/catalogue", headers=hdrs, json=payload, timeout=10)
    assert r2.status_code == 409
    # Patch
    r3 = httpx.patch(f"{BASE}/health-services/catalogue/{sid}",
                       headers=hdrs, json={"base_price": 249}, timeout=10)
    assert r3.status_code == 200
    assert r3.json()["base_price"] == 249
    # Delete
    r4 = httpx.delete(f"{BASE}/health-services/catalogue/{sid}",
                        headers=hdrs, timeout=10)
    assert r4.status_code == 200


def test_hsr_pipeline(hdrs):
    # Create
    body = {"customer_name": "Iter221 patient", "customer_phone": "9990001111",
             "service_code": "gp_consult", "urgency": "priority"}
    r = httpx.post(f"{BASE}/health-services/hsr", headers=hdrs, json=body, timeout=10)
    assert r.status_code == 200, r.text
    d = r.json()
    hid = d["id"]
    assert d["status"] == "new"
    assert d["service_name"] == "GP Consultation"
    assert d["hsr_no"].startswith("HSR")
    # List
    lr = httpx.get(f"{BASE}/health-services/hsr", headers=hdrs, timeout=10)
    assert lr.status_code == 200
    codes = {h["id"] for h in lr.json()["hsrs"]}
    assert hid in codes
    # Patch — advance status
    pr = httpx.patch(f"{BASE}/health-services/hsr/{hid}",
                       headers=hdrs, json={"status": "triaged"}, timeout=10)
    assert pr.status_code == 200
    assert pr.json()["status"] == "triaged"
    # Bad status rejected
    br = httpx.patch(f"{BASE}/health-services/hsr/{hid}",
                       headers=hdrs, json={"status": "bogus_status"}, timeout=10)
    assert br.status_code == 400
    # Bad service code
    br2 = httpx.post(f"{BASE}/health-services/hsr", headers=hdrs,
                       json={**body, "service_code": "does_not_exist"}, timeout=10)
    assert br2.status_code == 400


def test_instabook_endpoints(hdrs):
    r = httpx.get(f"{BASE}/health-services/instabook/tiers", headers=hdrs, timeout=10)
    assert r.status_code == 200
    tiers = r.json()["tiers"]
    assert len(tiers) == 3
    codes = {t["code"] for t in tiers}
    assert codes == {"swift", "priority", "urgent"}
    r2 = httpx.get(f"{BASE}/health-services/instabook/fairness", headers=hdrs, timeout=10)
    assert r2.status_code == 200
    assert "buckets" in r2.json()


def test_trust_vault_crud(hdrs):
    payload = {
        "subject_type": "partner",
        "subject_id": "iter221-partner",
        "subject_name": "Test partner",
        "doc_type": "medical_council",
        "doc_no": "MCI-TEST-001",
    }
    r = httpx.post(f"{BASE}/health-services/trust", headers=hdrs, json=payload, timeout=10)
    assert r.status_code == 200
    tid = r.json()["id"]
    # List
    lr = httpx.get(f"{BASE}/health-services/trust?subject_id=iter221-partner",
                     headers=hdrs, timeout=10)
    assert lr.status_code == 200
    ids = {d["id"] for d in lr.json()["docs"]}
    assert tid in ids
    # Delete
    dr = httpx.delete(f"{BASE}/health-services/trust/{tid}", headers=hdrs, timeout=10)
    assert dr.status_code == 200


def test_partners_health_slice(hdrs):
    r = httpx.get(f"{BASE}/health-services/partners", headers=hdrs, timeout=10)
    assert r.status_code == 200
    d = r.json()
    # All returned partners must be health-slice
    for p in d["partners"]:
        assert p.get("arm") == "health" or p.get("category") == "health"


def test_unauthorized_denied():
    """No token = 401."""
    r = httpx.get(f"{BASE}/health-services/summary", timeout=10)
    assert r.status_code in (401, 403)
