"""Iter 9 — Customer 360 profile + notes + customer fields round-trip"""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL") or "http://localhost:8001"
BASE_URL = BASE_URL.rstrip("/")
API = f"{BASE_URL}/api"

ADMIN = {"email": "admin@rescigo.health", "password": "Admin@123"}
SEED_PHONE = "9123456789"


@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{API}/auth/login", json=ADMIN, timeout=20)
    assert r.status_code == 200, r.text
    j = r.json()
    return j.get("access_token") or j.get("token")


@pytest.fixture(scope="module")
def headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}", "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def seed_customer_id(headers):
    r = requests.get(f"{API}/customers?q={SEED_PHONE}", headers=headers, timeout=20)
    assert r.status_code == 200, r.text
    items = r.json()
    assert items, f"No seeded customer for phone {SEED_PHONE}"
    return items[0]["id"]


# ---------- Profile ----------
class TestProfile:
    def test_profile_keys(self, headers, seed_customer_id):
        r = requests.get(f"{API}/customers/{seed_customer_id}/profile", headers=headers, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ("customer", "activity", "services", "waste", "payments", "qr_bags",
                  "complaints", "risk", "communications", "notes"):
            assert k in d, f"Missing key: {k}"
        # services
        assert "counts" in d["services"] and "items" in d["services"]
        for c in ("pending", "in_progress", "completed", "missed"):
            assert c in d["services"]["counts"]
        # waste
        for k in ("total_kg", "total_co2_kg", "total_bags", "by_waste"):
            assert k in d["waste"]
        # payments
        for k in ("invoices", "paid_count", "unpaid_count", "total_paid", "total_due", "transactions"):
            assert k in d["payments"]
        # risk
        for k in ("score", "open_alerts", "alerts"):
            assert k in d["risk"]
        # risk clamp
        assert 0 <= d["risk"]["score"] <= 100

    def test_profile_risk_formula(self, headers, seed_customer_id):
        r = requests.get(f"{API}/customers/{seed_customer_id}/profile", headers=headers, timeout=30)
        d = r.json()
        open_a = d["risk"]["open_alerts"]
        missed = d["services"]["counts"].get("missed", 0)
        expected = max(0, 100 - min(60, open_a * 10) - min(30, missed * 5))
        assert d["risk"]["score"] == expected

    def test_profile_unknown_404(self, headers):
        r = requests.get(f"{API}/customers/does-not-exist/profile", headers=headers, timeout=15)
        assert r.status_code == 404


# ---------- Notes ----------
class TestNotes:
    created_note_id = None

    def test_list_notes(self, headers, seed_customer_id):
        r = requests.get(f"{API}/customers/{seed_customer_id}/notes", headers=headers, timeout=15)
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_create_note(self, headers, seed_customer_id):
        r = requests.post(
            f"{API}/customers/{seed_customer_id}/notes",
            headers=headers,
            json={"body": "TEST_iter9 note", "tag": "action"},
            timeout=15,
        )
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["body"] == "TEST_iter9 note"
        assert d["tag"] == "action"
        assert d["author_name"]
        assert d["created_at"]
        assert "id" in d
        TestNotes.created_note_id = d["id"]

        # verify persisted
        lst = requests.get(f"{API}/customers/{seed_customer_id}/notes", headers=headers, timeout=15).json()
        assert any(n["id"] == d["id"] for n in lst)

    def test_empty_body_422(self, headers, seed_customer_id):
        r = requests.post(
            f"{API}/customers/{seed_customer_id}/notes",
            headers=headers,
            json={"body": "", "tag": "note"},
            timeout=15,
        )
        assert r.status_code == 422

    def test_delete_note(self, headers, seed_customer_id):
        nid = TestNotes.created_note_id
        assert nid, "create failed earlier"
        r = requests.delete(
            f"{API}/customers/{seed_customer_id}/notes/{nid}", headers=headers, timeout=15
        )
        assert r.status_code == 200
        # verify gone
        lst = requests.get(f"{API}/customers/{seed_customer_id}/notes", headers=headers, timeout=15).json()
        assert not any(n["id"] == nid for n in lst)


# ---------- Customer round-trip new fields ----------
class TestCustomerRoundTrip:
    def test_create_update_and_read(self, headers):
        payload = {
            "name": "TEST_iter9_cust",
            "phone": "9911887766",
            "latitude": 10.01,
            "longitude": 76.31,
            "address": "Street",
            "state_id": "state_x",
            "district_id": "district_x",
            "haritha_mithram_id": "HM-TEST-001",
            "vehicle_access": True,
            "vehicle_type": "3_wheeler",
            "customer_type": "residential",
            "service_frequency": "weekly",
            "waste_types": [],
        }
        r = requests.post(f"{API}/customers", headers=headers, json=payload, timeout=15)
        assert r.status_code == 200, r.text
        c = r.json()
        cid = c["id"]
        assert c["haritha_mithram_id"] == "HM-TEST-001"
        assert c["vehicle_access"] is True
        assert c["vehicle_type"] == "3_wheeler"
        assert c["state_id"] == "state_x"
        assert c["district_id"] == "district_x"

        # GET
        g = requests.get(f"{API}/customers/{cid}", headers=headers, timeout=15).json()
        assert g["haritha_mithram_id"] == "HM-TEST-001"
        assert g["vehicle_type"] == "3_wheeler"

        # PUT update
        payload.update({"vehicle_access": False, "vehicle_type": None,
                        "haritha_mithram_id": "HM-TEST-002"})
        u = requests.put(f"{API}/customers/{cid}", headers=headers, json=payload, timeout=15)
        assert u.status_code == 200, u.text

        g2 = requests.get(f"{API}/customers/{cid}", headers=headers, timeout=15).json()
        assert g2["haritha_mithram_id"] == "HM-TEST-002"
        assert g2["vehicle_access"] is False

        # Cleanup
        requests.delete(f"{API}/customers/{cid}", headers=headers, timeout=15)
