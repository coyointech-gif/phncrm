"""Iteration 157 — chat helpers: global AI toggle, customer hints, conversation priority_tier."""
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
CUSTOMER_PHONE = "9019069059"


def _creds(section_name: str):
    content = Path("/app/memory/test_credentials.md").read_text(encoding="utf-8")
    if section_name not in content:
        pytest.fail(f"{section_name} missing from test_credentials.md")
    section = content.split(section_name, 1)[1].split("###", 1)[0]
    email = re.search(r"Email:\s*`([^`]+)`", section)
    password = re.search(r"Password:\s*`([^`]+)`", section)
    if not email or not password:
        pytest.fail(f"Credentials missing for {section_name}")
    return email.group(1), password.group(1)


@pytest.fixture(scope="module")
def mongo_db():
    client = MongoClient(os.environ["MONGO_URL"])
    database = client[os.environ["DB_NAME"]]
    yield database
    client.close()


def _login_2fa(mongo_db, email, password):
    started = datetime.now(timezone.utc).isoformat()
    ip = f"10.157.20.{int(time.time()) % 180 + 20}"
    login = requests.post(f"{API}/auth/login", json={"email": email, "password": password},
                          headers={"X-Forwarded-For": ip}, timeout=30)
    assert login.status_code == 200, login.text
    body = login.json()
    if body.get("access_token"):
        return {"Authorization": f"Bearer {body['access_token']}"}
    assert body.get("requires_otp") is True, body
    row = mongo_db.emails.find_one(
        {"template_kind": "login_otp", "to": email, "created_at": {"$gte": started}},
        sort=[("created_at", -1)],
    )
    assert row, f"OTP email audit row not found for {email}"
    match = re.search(r"(\d{4})\s+(\d{4})", row.get("subject", ""))
    assert match, row.get("subject")
    verified = requests.post(f"{API}/auth/login/verify-otp",
                              json={"challenge_id": body["challenge_id"],
                                    "otp": "".join(match.groups())}, timeout=30)
    assert verified.status_code == 200, verified.text
    token = verified.json().get("access_token")
    assert token
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def super_headers(mongo_db):
    email, password = _creds("### Superadmin")
    return _login_2fa(mongo_db, email, password)


@pytest.fixture(scope="module")
def admin_headers(mongo_db):
    email, password = _creds("### Admin")
    return _login_2fa(mongo_db, email, password)


@pytest.fixture(scope="module")
def vvip_customer(mongo_db):
    """Promote the test customer to vvip so hints/badges have data."""
    cust = mongo_db.customers.find_one({"phone": CUSTOMER_PHONE}, {"_id": 0, "id": 1, "priority_tier": 1})
    if not cust:
        pytest.fail(f"Test customer {CUSTOMER_PHONE} not found in DB")
    original = cust.get("priority_tier")
    mongo_db.customers.update_one({"id": cust["id"]}, {"$set": {"priority_tier": "vvip"}})
    yield cust["id"]
    if original:
        mongo_db.customers.update_one({"id": cust["id"]}, {"$set": {"priority_tier": original}})
    else:
        mongo_db.customers.update_one({"id": cust["id"]}, {"$unset": {"priority_tier": ""}})


# ── AI chat global toggle ──────────────────────────────────────────
class TestAiChatToggle:
    def test_get_returns_bool(self, super_headers):
        r = requests.get(f"{API}/crm/settings/ai-chat", headers=super_headers, timeout=30)
        assert r.status_code == 200, r.text
        body = r.json()
        assert isinstance(body.get("enabled"), bool), body

    def test_get_allowed_for_admin(self, admin_headers):
        r = requests.get(f"{API}/crm/settings/ai-chat", headers=admin_headers, timeout=30)
        assert r.status_code == 200, r.text
        assert isinstance(r.json().get("enabled"), bool)

    def test_put_forbidden_for_admin(self, admin_headers):
        r = requests.put(f"{API}/crm/settings/ai-chat", json={"enabled": False},
                          headers=admin_headers, timeout=30)
        assert r.status_code == 403, f"expected 403, got {r.status_code}: {r.text[:300]}"

    def test_put_requires_auth(self):
        r = requests.put(f"{API}/crm/settings/ai-chat", json={"enabled": False}, timeout=30)
        assert r.status_code in (401, 403), r.status_code

    def test_put_validation(self, super_headers):
        r = requests.put(f"{API}/crm/settings/ai-chat", json={}, headers=super_headers, timeout=30)
        assert r.status_code == 422, r.status_code

    def test_superadmin_toggle_persists(self, super_headers):
        original = requests.get(f"{API}/crm/settings/ai-chat", headers=super_headers, timeout=30).json()["enabled"]
        try:
            off = requests.put(f"{API}/crm/settings/ai-chat", json={"enabled": False},
                                headers=super_headers, timeout=30)
            assert off.status_code == 200, off.text
            assert off.json()["enabled"] is False
            assert requests.get(f"{API}/crm/settings/ai-chat", headers=super_headers,
                                 timeout=30).json()["enabled"] is False

            on = requests.put(f"{API}/crm/settings/ai-chat", json={"enabled": True},
                               headers=super_headers, timeout=30)
            assert on.status_code == 200, on.text
            assert requests.get(f"{API}/crm/settings/ai-chat", headers=super_headers,
                                 timeout=30).json()["enabled"] is True
        finally:
            requests.put(f"{API}/crm/settings/ai-chat", json={"enabled": original},
                          headers=super_headers, timeout=30)


# ── Customer hints ─────────────────────────────────────────────────
class TestCustomerHints:
    def test_hints_valid_customer(self, super_headers, vvip_customer):
        r = requests.get(f"{API}/crm/chat/customer-hints/{vvip_customer}",
                          headers=super_headers, timeout=30)
        assert r.status_code == 200, r.text
        body = r.json()
        for key in ("customer", "location", "last_service_request",
                     "active_health_request", "last_invoice", "due"):
            assert key in body, f"missing key {key} in {list(body)}"
        assert body["customer"]["id"] == vvip_customer
        assert body["customer"]["priority_tier"] == "vvip"
        assert isinstance(body["due"]["amount"], (int, float))
        assert isinstance(body["due"]["count"], int)
        assert "_id" not in str(body)

    def test_hints_bogus_customer_404(self, super_headers):
        r = requests.get(f"{API}/crm/chat/customer-hints/nope-does-not-exist-157",
                          headers=super_headers, timeout=30)
        assert r.status_code == 404, f"{r.status_code}: {r.text[:300]}"

    def test_hints_requires_auth(self, vvip_customer):
        r = requests.get(f"{API}/crm/chat/customer-hints/{vvip_customer}", timeout=30)
        assert r.status_code in (401, 403), r.status_code

    def test_hints_allowed_for_admin(self, admin_headers, vvip_customer):
        r = requests.get(f"{API}/crm/chat/customer-hints/{vvip_customer}",
                          headers=admin_headers, timeout=30)
        assert r.status_code == 200, r.text


# ── Conversations + regression ─────────────────────────────────────
class TestConversationsPriorityTier:
    def test_conversations_have_priority_tier(self, super_headers):
        r = requests.get(f"{API}/chat/conversations", headers=super_headers, timeout=60)
        assert r.status_code == 200, r.text
        convs = r.json()
        assert isinstance(convs, list)
        if not convs:
            pytest.skip("No conversations seeded")
        for c in convs:
            assert "customer_priority_tier" in c, f"conv {c.get('id')} missing customer_priority_tier"
            assert c["customer_priority_tier"] in ("regular", "priority", "vip", "vvip"), c["customer_priority_tier"]

    def test_conversations_reflect_vvip_seed(self, super_headers, vvip_customer):
        r = requests.get(f"{API}/chat/conversations", headers=super_headers, timeout=60)
        assert r.status_code == 200, r.text
        rows = [c for c in r.json() if c.get("customer_id") == vvip_customer]
        if not rows:
            pytest.skip("Test customer has no conversation")
        assert all(c["customer_priority_tier"] == "vvip" for c in rows), rows[0]

    def test_stats_ok(self, super_headers):
        r = requests.get(f"{API}/chat/stats", headers=super_headers, timeout=60)
        assert r.status_code == 200, r.text
        assert isinstance(r.json(), dict)

    def test_export_bulk_ok(self, super_headers):
        r = requests.get(f"{API}/chat/export-bulk", headers=super_headers, timeout=90)
        assert r.status_code == 200, f"{r.status_code}: {r.text[:300]}"
