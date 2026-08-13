"""Iteration 144 — ambulance road fares/map routing, EmDispatch auth/permissions, and CMS CRUD."""
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
CUSTOMER_PHONE = "9019069059"
AMBULANCE_PARTNER_ID = "1ab9db49-96a4-45be-a504-13630121b1cb"
EMD_EMAIL = "dispatcher@kims.example.com"
EMD_PASSWORD = "emd12345"
PICKUP = {"lat": 8.50327, "lng": 76.95539}
DROP = {"lat": 12.92719, "lng": 77.56159}


def _admin_credentials():
    content = Path("/app/memory/test_credentials.md").read_text(encoding="utf-8")
    section = content.split("### Admin", 1)[1].split("###", 1)[0]
    email = re.search(r"Email:\s*`([^`]+)`", section)
    password = re.search(r"Password:\s*`([^`]+)`", section)
    if not email or not password:
        pytest.fail("Admin credentials missing from test_credentials.md")
    return email.group(1), password.group(1)


@pytest.fixture(scope="module")
def mongo_db():
    client = MongoClient(os.environ["MONGO_URL"])
    database = client[os.environ["DB_NAME"]]
    yield database
    database.health_bookings.delete_many({"details.pickup_address": {"$regex": "^TEST_iter144"}})
    database.emdispatch_incidents.delete_many({"patient_name": {"$regex": "^TEST_iter144"}})
    database.hospital_users.delete_many({"email": {"$regex": "^test.iter144."}})
    client.close()


@pytest.fixture(scope="module")
def customer_headers():
    otp_response = requests.post(
        f"{API}/public/customer/login/otp",
        json={"phone": CUSTOMER_PHONE},
        timeout=30,
    )
    assert otp_response.status_code == 200, otp_response.text
    otp = otp_response.json().get("dev_otp")
    assert isinstance(otp, str) and len(otp) == 6
    verify = requests.post(
        f"{API}/public/customer/login/verify",
        json={"phone": CUSTOMER_PHONE, "otp": otp},
        timeout=30,
    )
    assert verify.status_code == 200, verify.text
    token = verify.json().get("token")
    assert isinstance(token, str) and token
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def admin_headers(mongo_db):
    email, password = _admin_credentials()
    started = datetime.now(timezone.utc).isoformat()
    ip = f"10.144.20.{int(time.time()) % 180 + 20}"
    login = requests.post(
        f"{API}/auth/login",
        json={"email": email, "password": password},
        headers={"X-Forwarded-For": ip},
        timeout=30,
    )
    assert login.status_code == 200, login.text
    challenge = login.json()
    assert challenge.get("requires_otp") is True
    email_row = mongo_db.emails.find_one(
        {"template_kind": "login_otp", "to": email, "created_at": {"$gte": started}},
        sort=[("created_at", -1)],
    )
    assert email_row, "Admin OTP email audit row not found"
    match = re.search(r"(\d{4})\s+(\d{4})", email_row.get("subject", ""))
    assert match, email_row.get("subject")
    verified = requests.post(
        f"{API}/auth/login/verify-otp",
        json={"challenge_id": challenge["challenge_id"], "otp": "".join(match.groups())},
        timeout=30,
    )
    assert verified.status_code == 200, verified.text
    token = verified.json().get("access_token")
    assert token
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def emdispatch_headers():
    response = requests.post(
        f"{API}/public/emdispatch/login",
        json={"email": EMD_EMAIL, "password": EMD_PASSWORD},
        timeout=30,
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert isinstance(data.get("token"), str) and data["token"]
    assert data["user"]["email"] == EMD_EMAIL
    assert isinstance(data["user"].get("permissions"), list)
    return {"Authorization": f"Bearer {data['token']}"}


class TestAmbulanceRoadFare:
    def test_quote_uses_pickup_to_drop_road_distance(self, customer_headers):
        response = requests.post(
            f"{API}/me/health/ambulance/quote",
            headers=customer_headers,
            json={
                "partner_id": AMBULANCE_PARTNER_ID,
                "vehicle_class": "BLS",
                "pickup_lat": PICKUP["lat"],
                "pickup_lng": PICKUP["lng"],
                "drop_lat": DROP["lat"],
                "drop_lng": DROP["lng"],
            },
            timeout=45,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["partner_id"] == AMBULANCE_PARTNER_ID
        assert data["vehicle_class"] == "BLS"
        assert data["vehicle_available"] is True
        assert data["trip_km"] > 500, data
        assert data["dead_head_km"] is not None and data["dead_head_km"] < 20
        assert data["base_fare"] == 800.0
        assert data["per_km_rate"] == 15.0
        assert data["distance_charge"] == round(data["trip_km"] * 15.0, 2)
        assert data["total"] == round(800.0 + data["distance_charge"], 2)
        if data["source"] == "osrm":
            assert data["trip_km"] == pytest.approx(664.06, abs=1.0)
            assert data["total"] == pytest.approx(10760.90, abs=15.0)

    def test_quote_without_drop_returns_dead_head_only(self, customer_headers):
        response = requests.post(
            f"{API}/me/health/ambulance/quote",
            headers=customer_headers,
            json={
                "partner_id": AMBULANCE_PARTNER_ID,
                "vehicle_class": "BLS",
                "pickup_lat": PICKUP["lat"],
                "pickup_lng": PICKUP["lng"],
            },
            timeout=30,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["dead_head_km"] is not None
        assert data["trip_km"] is None
        assert data["trip_min"] is None
        assert data["distance_charge"] == 0.0
        assert data["total"] == data["base_fare"] == 800.0

    def test_generic_route_returns_real_road_distance_and_duration(self, customer_headers):
        response = requests.post(
            f"{API}/me/partners/route",
            headers=customer_headers,
            json={
                "from_lat": PICKUP["lat"],
                "from_lng": PICKUP["lng"],
                "to_lat": DROP["lat"],
                "to_lng": DROP["lng"],
            },
            timeout=30,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["distance_km"] > 500
        assert data["duration_min"] > 300
        assert data["source"] in {"osrm", "fallback"}
        if data["source"] == "osrm":
            assert data["distance_km"] == pytest.approx(664.06, abs=1.0)

    def test_booking_persists_coordinates_payment_and_fare(self, customer_headers, mongo_db):
        fare_total = 10760.90
        response = requests.post(
            f"{API}/me/health/ambulance/book",
            headers=customer_headers,
            json={
                "partner_id": AMBULANCE_PARTNER_ID,
                "request_type": "emergency",
                "vehicle_class": "BLS",
                "pickup_address": "TEST_iter144 Trivandrum pickup",
                "pickup_lat": PICKUP["lat"],
                "pickup_lng": PICKUP["lng"],
                "drop_address": "TEST_iter144 Bengaluru drop",
                "drop_lat": DROP["lat"],
                "drop_lng": DROP["lng"],
                "payment_method": "razorpay",
                "fare_total": fare_total,
            },
            timeout=30,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["amount"] == fare_total
        assert data["details"]["payment_method"] == "razorpay"
        assert data["details"]["pickup_lat"] == PICKUP["lat"]
        assert data["details"]["drop_lng"] == DROP["lng"]
        persisted = mongo_db.health_bookings.find_one({"id": data["id"]}, {"_id": 0})
        assert persisted["amount"] == fare_total
        assert persisted["details"]["payment_method"] == "razorpay"

    def test_booking_rejects_unsupported_payment_method(self, customer_headers):
        response = requests.post(
            f"{API}/me/health/ambulance/book",
            headers=customer_headers,
            json={
                "partner_id": AMBULANCE_PARTNER_ID,
                "request_type": "emergency",
                "vehicle_class": "BLS",
                "pickup_address": "TEST_iter144 invalid payment",
                "payment_method": "free-credit",
                "fare_total": 10760.90,
            },
            timeout=30,
        )
        assert response.status_code in {400, 422}, response.text

    def test_booking_rejects_negative_client_supplied_fare(self, customer_headers):
        response = requests.post(
            f"{API}/me/health/ambulance/book",
            headers=customer_headers,
            json={
                "partner_id": AMBULANCE_PARTNER_ID,
                "request_type": "emergency",
                "vehicle_class": "BLS",
                "pickup_address": "TEST_iter144 negative fare",
                "payment_method": "cash",
                "fare_total": -1,
            },
            timeout=30,
        )
        assert response.status_code in {400, 422}, response.text


class TestEmDispatchAuthAndPermissions:
    def test_password_login_and_authenticated_profile(self, emdispatch_headers):
        response = requests.get(f"{API}/emdispatch/me", headers=emdispatch_headers, timeout=30)
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["user"]["email"] == EMD_EMAIL
        assert data["hospital"]["name"] == "KIMS Health Trivandrum"

    def test_email_otp_send_verify_and_one_time_use(self, mongo_db):
        started = datetime.now(timezone.utc).isoformat()
        sent = requests.post(
            f"{API}/public/emdispatch/login/otp",
            json={"email": EMD_EMAIL},
            timeout=30,
        )
        assert sent.status_code == 200, sent.text
        assert sent.json() == {"sent": True}
        email_row = mongo_db.emails.find_one(
            {"template_kind": "emdispatch_login_otp", "to": EMD_EMAIL, "created_at": {"$gte": started}},
            sort=[("created_at", -1)],
        )
        assert email_row, "EmDispatch OTP email audit row not found"
        match = re.search(r"(\d{3})\s+(\d{3})", email_row.get("subject", ""))
        assert match, email_row.get("subject")
        payload = {"email": EMD_EMAIL, "otp": "".join(match.groups())}
        verified = requests.post(f"{API}/public/emdispatch/login/verify", json=payload, timeout=30)
        assert verified.status_code == 200, verified.text
        assert verified.json()["user"]["email"] == EMD_EMAIL
        assert isinstance(verified.json()["token"], str)
        replay = requests.post(f"{API}/public/emdispatch/login/verify", json=payload, timeout=30)
        assert replay.status_code == 401, replay.text

    def test_admin_hospital_user_crud_persists_permissions(self, admin_headers, mongo_db):
        hospital = mongo_db.hospitals.find_one({"name": "KIMS Health Trivandrum"}, {"_id": 0})
        assert hospital
        email = f"test.iter144.{uuid.uuid4().hex[:8]}@example.com"
        created = requests.post(
            f"{API}/admin/hospitals/{hospital['id']}/users",
            headers=admin_headers,
            json={
                "name": "TEST_iter144 Dispatcher",
                "email": email,
                "password": "TestPass144!",
                "role": "dispatcher",
                "permissions": ["view"],
                "send_credentials_email": False,
            },
            timeout=30,
        )
        assert created.status_code == 200, created.text
        user = created.json()
        assert user["permissions"] == ["view"]
        assert "password_hash" not in user
        updated = requests.put(
            f"{API}/admin/hospitals/{hospital['id']}/users/{user['id']}",
            headers=admin_headers,
            json={"permissions": ["view", "triage"]},
            timeout=30,
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["permissions"] == ["view", "triage"]
        listed = requests.get(
            f"{API}/admin/hospitals/{hospital['id']}/users",
            headers=admin_headers,
            timeout=30,
        )
        assert listed.status_code == 200
        listed_user = next(row for row in listed.json()["users"] if row["id"] == user["id"])
        assert listed_user["permissions"] == ["view", "triage"]
        deleted = requests.delete(
            f"{API}/admin/hospitals/{hospital['id']}/users/{user['id']}",
            headers=admin_headers,
            timeout=30,
        )
        assert deleted.status_code == 200, deleted.text
        assert mongo_db.hospital_users.find_one({"id": user["id"]}) is None

    def test_view_only_user_cannot_create_incident(self, admin_headers, mongo_db):
        hospital = mongo_db.hospitals.find_one({"name": "KIMS Health Trivandrum"}, {"_id": 0})
        email = f"test.iter144.{uuid.uuid4().hex[:8]}@example.com"
        password = "TestPass144!"
        created = requests.post(
            f"{API}/admin/hospitals/{hospital['id']}/users",
            headers=admin_headers,
            json={
                "name": "TEST_iter144 View Only",
                "email": email,
                "password": password,
                "permissions": ["view"],
                "send_credentials_email": False,
            },
            timeout=30,
        )
        assert created.status_code == 200, created.text
        user = created.json()
        try:
            login = requests.post(
                f"{API}/public/emdispatch/login",
                json={"email": email, "password": password},
                timeout=30,
            )
            assert login.status_code == 200, login.text
            token_headers = {"Authorization": f"Bearer {login.json()['token']}"}
            incident = requests.post(
                f"{API}/emdispatch/incidents",
                headers=token_headers,
                json={
                    "patient_name": "TEST_iter144 permissions",
                    "chief_complaint": "routine transfer",
                },
                timeout=45,
            )
            assert incident.status_code == 403, incident.text
        finally:
            mongo_db.emdispatch_incidents.delete_many({"patient_name": "TEST_iter144 permissions"})
            requests.delete(
                f"{API}/admin/hospitals/{hospital['id']}/users/{user['id']}",
                headers=admin_headers,
                timeout=30,
            )


class TestHealthRegression:
    def test_doctor_and_lab_discovery_still_work(self, customer_headers):
        doctors = requests.get(f"{API}/me/health/doctors", headers=customer_headers, timeout=30)
        labs = requests.get(f"{API}/me/health/lab-partners", headers=customer_headers, timeout=30)
        assert doctors.status_code == 200, doctors.text
        assert isinstance(doctors.json().get("doctors"), list)
        assert doctors.json().get("total") == len(doctors.json()["doctors"])
        assert labs.status_code == 200, labs.text
        assert isinstance(labs.json().get("partners"), list)
