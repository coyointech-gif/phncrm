"""Iter-22: Homepage contact-submissions round-trip.
POST /api/public/leads → GET /api/leads → POST /api/leads/{id}/status → DELETE /api/leads/{id}
"""
import os
import time
import pytest
import requests

BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL") or "https://rescigo-master-panel.preview.emergentagent.com").rstrip("/")

ADMIN_EMAIL = "admin@rescigo.health"
ADMIN_PWD = "Admin@123"


@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PWD}, timeout=15)
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    return r.json().get("access_token") or r.json().get("token")


@pytest.fixture(scope="module")
def auth_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}", "Content-Type": "application/json"}


def test_public_lead_create_and_lifecycle(auth_headers):
    ts = int(time.time())
    phone = f"9{ts % 1000000000:09d}"
    payload = {
        "name": f"TEST_iter22 {ts}",
        "phone": phone,
        "email": f"test_iter22_{ts}@example.com",
        "organisation": "TEST Hospital",
        "role": "institution",
        "message": "Iter-22 round-trip homepage submission",
    }
    # 1. Public submit
    r = requests.post(f"{BASE_URL}/api/public/leads", json=payload, timeout=15)
    assert r.status_code in (200, 201), f"public POST failed: {r.status_code} {r.text}"
    body = r.json()
    lid = body.get("id") or body.get("lead", {}).get("id")
    assert lid, f"no id in response: {body}"

    # 2. Listed in /api/leads with source=homepage and status=new
    r = requests.get(f"{BASE_URL}/api/leads", headers=auth_headers, timeout=15)
    assert r.status_code == 200
    leads = r.json()
    found = next((x for x in leads if x.get("id") == lid), None)
    assert found is not None, "submitted lead not found in /api/leads"
    assert found.get("source") == "homepage", f"expected source=homepage got {found.get('source')}"
    assert found.get("status") == "new"
    assert found.get("phone") == phone
    assert found.get("name") == payload["name"]

    # 3. Status update
    r = requests.post(f"{BASE_URL}/api/leads/{lid}/status",
                      headers=auth_headers, json={"status": "contacted"}, timeout=15)
    assert r.status_code == 200, f"status update failed: {r.status_code} {r.text}"

    # Verify persisted
    r = requests.get(f"{BASE_URL}/api/leads", headers=auth_headers, timeout=15)
    found = next((x for x in r.json() if x.get("id") == lid), None)
    assert found and found.get("status") == "contacted"

    # 4. Delete
    r = requests.delete(f"{BASE_URL}/api/leads/{lid}", headers=auth_headers, timeout=15)
    assert r.status_code in (200, 204)

    # Verify removed
    r = requests.get(f"{BASE_URL}/api/leads", headers=auth_headers, timeout=15)
    found = next((x for x in r.json() if x.get("id") == lid), None)
    assert found is None, "lead still present after DELETE"


def test_admin_login_role_is_not_govt(auth_headers):
    """Used to validate /gov/login restricted-to-officers gate."""
    r = requests.get(f"{BASE_URL}/api/auth/me", headers=auth_headers, timeout=15)
    assert r.status_code == 200
    assert r.json().get("role") == "admin"
