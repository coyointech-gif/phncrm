"""Iter 249 · /partner contact enquiries."""
import os, sys, datetime, uuid, jwt, httpx, pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

API = os.environ.get("BACKEND_URL") or "http://localhost:8001"
BASE = f"{API}/api"
TENANT = "tenant_rescigo_default"
JWT_SECRET = os.environ.get("JWT_SECRET") or (
    "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"
)
SUPER = "ae261b3a-cbc7-4e5b-aee9-cb953598d3e2"


def _hdrs():
    tok = jwt.encode({"sub": SUPER, "email": "x@x", "role": "superadmin",
                       "tenant_id": TENANT, "type": "access",
                       "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1)},
                       JWT_SECRET, algorithm="HS256")
    return {"Authorization": f"Bearer {tok}"}


def _mongo():
    from pymongo import MongoClient
    return MongoClient("mongodb://localhost:27017")["test_database"]


def _valid():
    return {
        "name": "Test Partner",
        "email": f"t{uuid.uuid4().hex[:6]}@example.com",
        "phone": "9876543210",
        "company": "Test Clinic",
        "category": "hospital_clinic",
        "city": "Kochi",
        "message": "We want to partner for ambulance dispatch coordination.",
    }


def test_submit_happy_path():
    r = httpx.post(f"{BASE}/public/partner-enquiry", timeout=10,
                      json=_valid())
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["ok"] is True
    assert j["id"]
    # Row persisted
    row = _mongo().partner_enquiries.find_one({"id": j["id"]})
    assert row and row["status"] == "new"
    _mongo().partner_enquiries.delete_one({"id": j["id"]})


def test_submit_rejects_missing_message():
    body = _valid()
    body["message"] = "x"           # too short — min_length=5
    r = httpx.post(f"{BASE}/public/partner-enquiry", timeout=10, json=body)
    assert r.status_code == 422


def test_submit_rejects_bad_email():
    body = _valid()
    body["email"] = "not-an-email"
    r = httpx.post(f"{BASE}/public/partner-enquiry", timeout=10, json=body)
    assert r.status_code == 422


def test_submit_rejects_invalid_category():
    body = _valid()
    body["category"] = "bogus"
    r = httpx.post(f"{BASE}/public/partner-enquiry", timeout=10, json=body)
    assert r.status_code == 422


def test_honeypot_silently_drops_spam():
    body = _valid()
    body["website"] = "https://spam.ru/promo"      # honeypot filled
    r = httpx.post(f"{BASE}/public/partner-enquiry", timeout=10, json=body)
    assert r.status_code == 200
    # No row persisted
    assert _mongo().partner_enquiries.count_documents(
        {"email": body["email"]}) == 0


def test_admin_list_and_status_patch():
    r = httpx.post(f"{BASE}/public/partner-enquiry", timeout=10, json=_valid())
    eid = r.json()["id"]
    try:
        # Unauth blocked
        bad = httpx.get(f"{BASE}/admin/partner-enquiries", timeout=10)
        assert bad.status_code == 401
        # Super lists it
        g = httpx.get(f"{BASE}/admin/partner-enquiries", headers=_hdrs(),
                         timeout=10)
        assert g.status_code == 200
        assert any(row["id"] == eid for row in g.json())
        # Patch status
        p = httpx.patch(f"{BASE}/admin/partner-enquiries/{eid}",
                            headers=_hdrs(), timeout=10,
                            json={"status": "contacted", "note": "Call booked"})
        assert p.status_code == 200
        row = _mongo().partner_enquiries.find_one({"id": eid})
        assert row["status"] == "contacted"
    finally:
        _mongo().partner_enquiries.delete_one({"id": eid})
