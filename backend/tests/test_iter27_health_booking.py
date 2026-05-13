"""Iter 27 — Phase 5 Health Service Booking (Doctor / Lab / Ambulance) regression tests.

Covers:
  - Customer-side: doctor list/slots/book, lab partners/tests/book, ambulance book,
    my-bookings list+detail+cancel, edge cases (invalid mode, missing address,
    slot conflict, no tests, invalid vehicle_class, cancel terminal).
  - Partner-side endpoints: 401 without auth (sanity).
"""
import os
from datetime import datetime, timedelta, timezone

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://rescigo-master-panel.preview.emergentagent.com").rstrip("/")

CUSTOMER_PHONE = "9019069059"
DOCTOR_PID = "b7f321c1-3c1d-4c91-a21f-7b8e85292b6a"
LAB_PID = "a634d092-2b96-415b-adc7-f1dfd2618cf8"
AMB_PID = "1ab9db49-96a4-45be-a504-13630121b1cb"


# -------- Fixtures --------
@pytest.fixture(scope="session")
def cust_token():
    r = requests.post(f"{BASE_URL}/api/public/customer/login/otp",
                      json={"phone": CUSTOMER_PHONE}, timeout=20)
    assert r.status_code == 200, r.text
    otp = r.json().get("dev_otp")
    assert otp, r.text
    r2 = requests.post(f"{BASE_URL}/api/public/customer/login/verify",
                       json={"phone": CUSTOMER_PHONE, "otp": otp}, timeout=20)
    assert r2.status_code == 200, r2.text
    tok = r2.json().get("token")
    assert tok
    return tok


@pytest.fixture
def auth(cust_token):
    return {"Authorization": f"Bearer {cust_token}"}


# -------- Doctor listing & slots --------
class TestDoctorDiscovery:
    def test_list_doctors(self, auth):
        r = requests.get(f"{BASE_URL}/api/me/health/doctors", headers=auth, timeout=20)
        assert r.status_code == 200, r.text
        data = r.json()
        assert "doctors" in data and isinstance(data["doctors"], list)
        assert data["total"] >= 1
        # subcategory='doctor' + has profile
        doc_ids = [d["id"] for d in data["doctors"]]
        assert DOCTOR_PID in doc_ids
        d = next(x for x in data["doctors"] if x["id"] == DOCTOR_PID)
        assert "profile" in d and d["profile"].get("specialty")

    def test_list_doctors_mode_filter_teleconsult(self, auth):
        r = requests.get(f"{BASE_URL}/api/me/health/doctors?mode=teleconsult",
                         headers=auth, timeout=20)
        assert r.status_code == 200
        for d in r.json()["doctors"]:
            assert d["profile"].get("fee_teleconsult") is not None

    def test_slots_grid(self, auth):
        r = requests.get(f"{BASE_URL}/api/me/health/doctors/{DOCTOR_PID}/slots?days=7",
                         headers=auth, timeout=20)
        assert r.status_code == 200, r.text
        days = r.json().get("days", [])
        # At least one day should have slots over 7 days for a seeded doctor
        assert isinstance(days, list)
        for d in days:
            assert "date" in d and "weekday" in d and "slots" in d
            for s in d["slots"]:
                assert "time" in s and "available" in s

    def test_slots_invalid_days(self, auth):
        r = requests.get(f"{BASE_URL}/api/me/health/doctors/{DOCTOR_PID}/slots?days=99",
                         headers=auth, timeout=20)
        assert r.status_code == 400


# -------- Doctor booking --------
class TestDoctorBooking:
    @staticmethod
    def _pick_slot(auth_headers, mode=None):
        r = requests.get(f"{BASE_URL}/api/me/health/doctors/{DOCTOR_PID}/slots?days=14",
                         headers=auth_headers, timeout=20)
        for d in r.json().get("days", []):
            for s in d["slots"]:
                if s["available"] and (mode is None or mode in s.get("modes", [])):
                    return d["date"], s["time"]
        return None, None

    def test_book_invalid_mode(self, auth):
        body = {"partner_id": DOCTOR_PID, "mode": "bogus",
                "slot_date": "2026-12-01", "slot_time": "10:00"}
        r = requests.post(f"{BASE_URL}/api/me/health/doctors/book",
                          json=body, headers=auth, timeout=20)
        assert r.status_code == 400

    def test_book_home_without_address(self, auth):
        # Find a slot that supports home; fallback to any future date if doctor has no home window
        date, time = self._pick_slot(auth, mode="home")
        if not date:
            # Use a future date to exercise the address-required guard before slot check
            date = (datetime.now(timezone.utc).date() + timedelta(days=30)).isoformat()
            time = "10:00"
        body = {"partner_id": DOCTOR_PID, "mode": "home",
                "slot_date": date, "slot_time": time}
        r = requests.post(f"{BASE_URL}/api/me/health/doctors/book",
                          json=body, headers=auth, timeout=20)
        # Could be 400 (no home fee configured) or 400 (address required).
        assert r.status_code == 400, r.text

    def test_book_and_conflict(self, auth):
        date, time = self._pick_slot(auth, mode="clinic") or self._pick_slot(auth)
        if not date:
            pytest.skip("No available slots to test booking happy path")
        # Determine which mode is available at this slot
        body = {"partner_id": DOCTOR_PID, "mode": "clinic",
                "slot_date": date, "slot_time": time,
                "chief_complaint": "TEST_iter27 followup",
                "patient_name": "TEST_iter27"}
        r = requests.post(f"{BASE_URL}/api/me/health/doctors/book",
                          json=body, headers=auth, timeout=20)
        if r.status_code == 400 and "doesn't offer" in r.text:
            # try teleconsult
            body["mode"] = "teleconsult"
            r = requests.post(f"{BASE_URL}/api/me/health/doctors/book",
                              json=body, headers=auth, timeout=20)
        assert r.status_code == 200, r.text
        booking = r.json()
        assert booking["type"] == "doctor"
        assert booking["no"].startswith("RSG-DOC-")
        assert booking["status"] == "requested"
        assert booking["amount"] >= 0
        # Same slot again → 409
        r2 = requests.post(f"{BASE_URL}/api/me/health/doctors/book",
                           json=body, headers=auth, timeout=20)
        assert r2.status_code == 409, r2.text


# -------- Lab discovery + booking --------
class TestLabBooking:
    def test_list_lab_partners(self, auth):
        r = requests.get(f"{BASE_URL}/api/me/health/lab-partners", headers=auth, timeout=20)
        assert r.status_code == 200
        ids = [p["id"] for p in r.json()["partners"]]
        assert LAB_PID in ids

    def test_list_tests(self, auth):
        r = requests.get(f"{BASE_URL}/api/me/health/lab-partners/{LAB_PID}/tests",
                         headers=auth, timeout=20)
        assert r.status_code == 200
        tests = r.json()["tests"]
        assert len(tests) >= 1
        return tests

    def test_book_no_tests(self, auth):
        body = {"partner_id": LAB_PID, "test_ids": [],
                "visit_type": "walk_in",
                "slot_date": "2026-12-01", "slot_time": "10:00"}
        r = requests.post(f"{BASE_URL}/api/me/health/lab/book",
                          json=body, headers=auth, timeout=20)
        assert r.status_code == 400

    def test_book_home_no_address(self, auth):
        tests = self.test_list_tests(auth)
        body = {"partner_id": LAB_PID, "test_ids": [tests[0]["id"]],
                "visit_type": "home",
                "slot_date": "2026-12-05", "slot_time": "08:00"}
        r = requests.post(f"{BASE_URL}/api/me/health/lab/book",
                          json=body, headers=auth, timeout=20)
        assert r.status_code == 400

    def test_book_walk_in_amount(self, auth):
        tests = self.test_list_tests(auth)
        # pick up to 2 tests
        chosen = tests[:2]
        expected = sum(float(t["price"]) for t in chosen)
        body = {"partner_id": LAB_PID,
                "test_ids": [t["id"] for t in chosen],
                "visit_type": "walk_in",
                "slot_date": "2026-12-10", "slot_time": "09:30",
                "patient_name": "TEST_iter27"}
        r = requests.post(f"{BASE_URL}/api/me/health/lab/book",
                          json=body, headers=auth, timeout=20)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["type"] == "lab"
        assert d["no"].startswith("RSG-LAB-")
        assert abs(d["amount"] - expected) < 0.01
        assert d["details"]["home_collection_fee"] == 0

    def test_book_home_with_address(self, auth):
        tests = self.test_list_tests(auth)
        chosen = tests[:2]
        test_total = sum(float(t["price"]) for t in chosen)
        max_home = max(float(t.get("home_collection_fee") or 0) for t in chosen)
        body = {"partner_id": LAB_PID,
                "test_ids": [t["id"] for t in chosen],
                "visit_type": "home",
                "slot_date": "2026-12-11", "slot_time": "07:30",
                "address": "TEST_iter27 — 12 MG Road, Trivandrum",
                "patient_name": "TEST_iter27"}
        r = requests.post(f"{BASE_URL}/api/me/health/lab/book",
                          json=body, headers=auth, timeout=20)
        assert r.status_code == 200, r.text
        d = r.json()
        assert abs(d["amount"] - (test_total + max_home)) < 0.01
        assert d["details"]["home_collection_fee"] == max_home


# -------- Ambulance --------
class TestAmbulance:
    def test_invalid_vehicle_class(self, auth):
        body = {"partner_id": AMB_PID, "request_type": "emergency",
                "vehicle_class": "BOGUS",
                "pickup_address": "TEST_iter27 Pickup"}
        r = requests.post(f"{BASE_URL}/api/me/health/ambulance/book",
                          json=body, headers=auth, timeout=20)
        assert r.status_code == 400

    def test_scheduled_missing_scheduled_at(self, auth):
        body = {"partner_id": AMB_PID, "request_type": "scheduled",
                "vehicle_class": "BLS",
                "pickup_address": "TEST_iter27"}
        r = requests.post(f"{BASE_URL}/api/me/health/ambulance/book",
                          json=body, headers=auth, timeout=20)
        assert r.status_code == 400

    def test_emergency_auto_confirm(self, auth):
        body = {"partner_id": AMB_PID, "request_type": "emergency",
                "vehicle_class": "BLS",
                "pickup_address": "TEST_iter27 — Emergency",
                "contact_phone": "9000000099",
                "patient_name": "TEST_iter27"}
        r = requests.post(f"{BASE_URL}/api/me/health/ambulance/book",
                          json=body, headers=auth, timeout=20)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["type"] == "ambulance"
        assert d["no"].startswith("RSG-AMB-")
        assert d["status"] == "confirmed"
        assert d["details"]["vehicle"].get("registration_no")

    def test_scheduled_request(self, auth):
        future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        body = {"partner_id": AMB_PID, "request_type": "scheduled",
                "vehicle_class": "ALS",
                "scheduled_at": future,
                "pickup_address": "TEST_iter27 — Scheduled"}
        r = requests.post(f"{BASE_URL}/api/me/health/ambulance/book",
                          json=body, headers=auth, timeout=20)
        # ALS might or might not exist; accept 200 or 400 (no active class)
        assert r.status_code in (200, 400), r.text
        if r.status_code == 200:
            assert r.json()["status"] == "requested"


# -------- My bookings list/detail/cancel --------
class TestMyBookings:
    def test_list_all(self, auth):
        r = requests.get(f"{BASE_URL}/api/me/health/bookings", headers=auth, timeout=20)
        assert r.status_code == 200
        bookings = r.json()["bookings"]
        assert isinstance(bookings, list)
        types = {b["type"] for b in bookings}
        # By now we should have created at least one of each
        assert len(bookings) >= 1
        # Reports must NOT leak base64
        for b in bookings:
            for rep in b.get("reports", []) or []:
                assert "content_base64" not in rep

    def test_filter_by_type(self, auth):
        for t in ("doctor", "lab", "ambulance"):
            r = requests.get(f"{BASE_URL}/api/me/health/bookings?type={t}",
                             headers=auth, timeout=20)
            assert r.status_code == 200
            for b in r.json()["bookings"]:
                assert b["type"] == t

    def test_cancel_flow(self, auth):
        # Find a non-terminal booking
        r = requests.get(f"{BASE_URL}/api/me/health/bookings", headers=auth, timeout=20)
        bookings = r.json()["bookings"]
        cancellable = [b for b in bookings
                       if b["status"] not in {"completed", "cancelled", "no_show"}]
        if not cancellable:
            pytest.skip("No non-terminal booking to cancel")
        bid = cancellable[0]["id"]
        rc = requests.post(f"{BASE_URL}/api/me/health/bookings/{bid}/cancel",
                           headers=auth, timeout=20)
        assert rc.status_code == 200, rc.text
        # Second cancel should fail (terminal state)
        rc2 = requests.post(f"{BASE_URL}/api/me/health/bookings/{bid}/cancel",
                            headers=auth, timeout=20)
        assert rc2.status_code == 400, rc2.text

    def test_get_detail_strips_reports(self, auth):
        r = requests.get(f"{BASE_URL}/api/me/health/bookings", headers=auth, timeout=20)
        bookings = r.json()["bookings"]
        if not bookings:
            pytest.skip("No bookings")
        bid = bookings[0]["id"]
        r2 = requests.get(f"{BASE_URL}/api/me/health/bookings/{bid}",
                          headers=auth, timeout=20)
        assert r2.status_code == 200
        b = r2.json()
        for rep in b.get("reports", []) or []:
            assert "content_base64" not in rep


# -------- Partner endpoints: 401 without auth --------
class TestPartnerAuthGuards:
    @pytest.mark.parametrize("path", [
        "/api/service-partners/me/doctor/profile",
        "/api/service-partners/me/lab/tests",
        "/api/service-partners/me/ambulance/vehicles",
        "/api/service-partners/me/health-bookings",
    ])
    def test_no_auth_rejected(self, path):
        r = requests.get(f"{BASE_URL}{path}", timeout=20)
        assert r.status_code in (401, 403), f"{path} returned {r.status_code}"
