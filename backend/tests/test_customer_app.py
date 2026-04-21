"""Tests for Customer Mobile App Dashboard endpoints (iteration 5)."""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://rescigo-master-panel.preview.emergentagent.com").rstrip("/")
TEST_PHONE = "9123456789"


@pytest.fixture(scope="session")
def session():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


@pytest.fixture(scope="session")
def admin_token(session):
    r = session.post(f"{BASE_URL}/api/auth/login",
                     json={"email": "admin@rescigo.health", "password": "Admin@123"})
    assert r.status_code == 200, r.text
    return r.json().get("access_token") or r.json().get("token")


@pytest.fixture(scope="session")
def customer_token(session):
    # Request OTP
    r1 = session.post(f"{BASE_URL}/api/public/customer/login/otp", json={"phone": TEST_PHONE})
    assert r1.status_code == 200, r1.text
    dev_otp = r1.json().get("dev_otp")
    assert dev_otp and len(dev_otp) == 6
    # Verify
    r2 = session.post(f"{BASE_URL}/api/public/customer/login/verify",
                      json={"phone": TEST_PHONE, "otp": dev_otp})
    assert r2.status_code == 200, r2.text
    data = r2.json()
    assert data.get("token")
    assert data.get("customer", {}).get("phone") == TEST_PHONE
    return data["token"], data["customer"]


def _h(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


# ============ OTP Login ============
class TestOTPLogin:
    def test_otp_send_success(self, session):
        r = session.post(f"{BASE_URL}/api/public/customer/login/otp", json={"phone": TEST_PHONE})
        assert r.status_code == 200
        assert r.json().get("dev_otp")
        assert r.json().get("sent") is True

    def test_otp_phone_not_registered(self, session):
        r = session.post(f"{BASE_URL}/api/public/customer/login/otp",
                         json={"phone": "9999999001"})
        assert r.status_code == 404

    def test_otp_verify_wrong(self, session):
        session.post(f"{BASE_URL}/api/public/customer/login/otp", json={"phone": TEST_PHONE})
        r = session.post(f"{BASE_URL}/api/public/customer/login/verify",
                        json={"phone": TEST_PHONE, "otp": "000000"})
        assert r.status_code == 400

    def test_public_catalog(self, session):
        r = session.get(f"{BASE_URL}/api/public/catalog")
        assert r.status_code == 200
        assert "waste_types" in r.json()


# ============ Token Isolation ============
class TestTokenIsolation:
    def test_customer_token_rejected_on_admin_endpoint(self, session, customer_token):
        tok, _ = customer_token
        r = session.get(f"{BASE_URL}/api/customers", headers=_h(tok))
        assert r.status_code == 401, f"expected 401 got {r.status_code}: {r.text[:200]}"

    def test_admin_token_rejected_on_me_endpoint(self, session, admin_token):
        r = session.get(f"{BASE_URL}/api/me", headers=_h(admin_token))
        assert r.status_code == 401

    def test_no_token_rejected(self, session):
        r = session.get(f"{BASE_URL}/api/me")
        assert r.status_code == 401


# ============ Profile / Summary / Schedule ============
class TestProfile:
    def test_me_profile(self, session, customer_token):
        tok, cust = customer_token
        r = session.get(f"{BASE_URL}/api/me", headers=_h(tok))
        assert r.status_code == 200
        data = r.json()
        assert data["id"] == cust["id"]
        assert data["phone"] == TEST_PHONE

    def test_me_summary(self, session, customer_token):
        tok, _ = customer_token
        r = session.get(f"{BASE_URL}/api/me/summary", headers=_h(tok))
        assert r.status_code == 200
        d = r.json()
        for k in ("dues", "impact", "completed_tasks", "open_tickets", "certificates"):
            assert k in d
        assert "amount" in d["dues"] and "count" in d["dues"]
        assert "kg" in d["impact"] and "co2_kg" in d["impact"] and "bags" in d["impact"]

    def test_me_schedule(self, session, customer_token):
        tok, _ = customer_token
        r = session.get(f"{BASE_URL}/api/me/schedule", headers=_h(tok))
        assert r.status_code == 200
        d = r.json()
        assert "schedules" in d and "upcoming" in d
        assert isinstance(d["upcoming"], list)


# ============ Pickup requests ============
class TestPickupRequests:
    _rid = None

    def test_create_pickup(self, session, customer_token):
        tok, _ = customer_token
        r = session.post(f"{BASE_URL}/api/me/pickup-requests",
                         headers=_h(tok),
                         json={"waste_type_ids": [], "preferred_slot": "morning",
                               "notes": "TEST_pickup iteration5"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "pending"
        assert d["customer_id"]
        TestPickupRequests._rid = d["id"]

    def test_list_pickups_includes_created(self, session, customer_token):
        tok, cust = customer_token
        r = session.get(f"{BASE_URL}/api/me/pickup-requests", headers=_h(tok))
        assert r.status_code == 200
        items = r.json()
        assert any(x["id"] == TestPickupRequests._rid for x in items)
        for x in items:
            assert x["customer_id"] == cust["id"]

    def test_cancel_pickup(self, session, customer_token):
        tok, _ = customer_token
        assert TestPickupRequests._rid
        r = session.delete(f"{BASE_URL}/api/me/pickup-requests/{TestPickupRequests._rid}",
                           headers=_h(tok))
        assert r.status_code == 200
        # verify
        lst = session.get(f"{BASE_URL}/api/me/pickup-requests", headers=_h(tok)).json()
        matched = [x for x in lst if x["id"] == TestPickupRequests._rid]
        assert matched and matched[0]["status"] == "cancelled"

    def test_cancel_non_cancellable_status_returns_400(self, session, customer_token):
        # already cancelled from previous test → should 400
        tok, _ = customer_token
        if not TestPickupRequests._rid:
            pytest.skip("no rid")
        r = session.delete(f"{BASE_URL}/api/me/pickup-requests/{TestPickupRequests._rid}",
                           headers=_h(tok))
        assert r.status_code == 400


# ============ Tasks / Invoices / Certs / Tickets (listing + isolation) ============
class TestListings:
    def test_tasks_list_scoped(self, session, customer_token):
        tok, cust = customer_token
        r = session.get(f"{BASE_URL}/api/me/tasks", headers=_h(tok))
        assert r.status_code == 200
        for t in r.json():
            assert t.get("customer_id") == cust["id"]

    def test_tracking_foreign_task_404(self, session, customer_token):
        tok, _ = customer_token
        r = session.get(f"{BASE_URL}/api/me/tasks/__does_not_exist__/tracking", headers=_h(tok))
        assert r.status_code == 404

    def test_invoices_list(self, session, customer_token):
        tok, cust = customer_token
        r = session.get(f"{BASE_URL}/api/me/invoices", headers=_h(tok))
        assert r.status_code == 200
        for inv in r.json():
            assert inv.get("customer_id") == cust["id"]

    def test_invoice_pdf_foreign_404(self, session, customer_token):
        tok, _ = customer_token
        r = session.get(f"{BASE_URL}/api/me/invoices/__nope__/pdf", headers=_h(tok))
        assert r.status_code == 404

    def test_certificates_list(self, session, customer_token):
        tok, cust = customer_token
        r = session.get(f"{BASE_URL}/api/me/certificates", headers=_h(tok))
        assert r.status_code == 200
        for c in r.json():
            assert c.get("customer_id") == cust["id"]

    def test_cert_pdf_foreign_404(self, session, customer_token):
        tok, _ = customer_token
        r = session.get(f"{BASE_URL}/api/me/certificates/__nope__/pdf", headers=_h(tok))
        assert r.status_code == 404


# ============ Tickets customer-side ============
class TestTickets:
    def test_create_ticket(self, session, customer_token):
        tok, _ = customer_token
        r = session.post(f"{BASE_URL}/api/me/tickets",
                         headers=_h(tok),
                         json={"issue": "TEST_ticket iteration5 - please ignore", "priority": "low"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["source"] == "customer_app"
        assert d["status"] == "open"
        assert d["ticket_no"].startswith("TKT-")
        # format TKT-YYYY-NNNNNN
        parts = d["ticket_no"].split("-")
        assert len(parts) == 3 and len(parts[1]) == 4 and len(parts[2]) == 6

    def test_list_tickets_scoped(self, session, customer_token):
        tok, cust = customer_token
        r = session.get(f"{BASE_URL}/api/me/tickets", headers=_h(tok))
        assert r.status_code == 200
        data = r.json()
        assert len(data) >= 1
        for t in data:
            assert t.get("customer_id") == cust["id"]

    def test_invalid_priority_400(self, session, customer_token):
        tok, _ = customer_token
        r = session.post(f"{BASE_URL}/api/me/tickets",
                         headers=_h(tok),
                         json={"issue": "TEST bad priority", "priority": "urgent"})
        assert r.status_code == 400
