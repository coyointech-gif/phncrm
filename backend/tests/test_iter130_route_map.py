"""Iteration 130 route-customer and field route-deviation API tests."""
from __future__ import annotations

import os
import re
import time
import uuid
from datetime import datetime, timezone

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
ADMIN_EMAIL = "reactdms@gmail.com"
ADMIN_PASSWORD = "Kingsman@1"
STAFF_PHONE = "9447739059"
TENANT_ID = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")


@pytest.fixture(scope="session")
def mongo_db():
    client = MongoClient(os.environ["MONGO_URL"])
    yield client[os.environ["DB_NAME"]]
    client.close()


@pytest.fixture(scope="session")
def admin_token(mongo_db):
    """Complete the real password + emailed OTP login flow."""
    started = datetime.now(timezone.utc).isoformat()
    login = requests.post(
        f"{API}/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
        headers={"X-Forwarded-For": f"10.130.1.{int(time.time()) % 200 + 20}"},
        timeout=30,
    )
    assert login.status_code == 200, login.text
    challenge = login.json()
    assert challenge["requires_otp"] is True
    assert challenge["ttl_seconds"] == 600

    email_row = mongo_db.emails.find_one(
        {
            "template_kind": "login_otp",
            "to": ADMIN_EMAIL,
            "created_at": {"$gte": started},
        },
        sort=[("created_at", -1)],
    )
    assert email_row, "Login OTP email record was not persisted"
    otp_match = re.search(r"(\d{4})\s+(\d{4})", email_row.get("subject", ""))
    assert otp_match, f"OTP not found in persisted email subject: {email_row.get('subject')}"
    otp = "".join(otp_match.groups())

    verify = requests.post(
        f"{API}/auth/login/verify-otp",
        json={"challenge_id": challenge["challenge_id"], "otp": otp},
        timeout=30,
    )
    assert verify.status_code == 200, verify.text
    data = verify.json()
    assert data["user"]["email"] == ADMIN_EMAIL
    assert data["user"]["role"] == "admin"
    assert isinstance(data["access_token"], str) and data["access_token"]
    return data["access_token"]


@pytest.fixture(scope="session")
def admin_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


@pytest.fixture(scope="session")
def staff_login():
    otp_response = requests.post(
        f"{API}/public/staff/login/otp", json={"phone": STAFF_PHONE}, timeout=20
    )
    assert otp_response.status_code == 200, otp_response.text
    otp_data = otp_response.json()
    assert otp_data["sent"] is True
    assert re.fullmatch(r"\d{6}", otp_data["dev_otp"])

    verify = requests.post(
        f"{API}/public/staff/login/verify",
        json={"phone": STAFF_PHONE, "otp": otp_data["dev_otp"]},
        timeout=20,
    )
    assert verify.status_code == 200, verify.text
    data = verify.json()
    assert data["staff"]["phone"] == STAFF_PHONE
    assert data["token"]
    return data


@pytest.fixture(scope="session")
def staff_headers(staff_login):
    return {"Authorization": f"Bearer {staff_login['token']}"}


@pytest.fixture(scope="session")
def route_task(mongo_db, staff_login, admin_headers):
    """Use an assigned open GPS task or create a disposable one if absent."""
    rows_response = requests.get(f"{API}/staff-app/tasks", headers={
        "Authorization": f"Bearer {staff_login['token']}"
    }, timeout=30)
    assert rows_response.status_code == 200, rows_response.text
    for task in rows_response.json():
        customer = task.get("customer") or {}
        if (
            task.get("status") in ("pending", "in_progress")
            and customer.get("latitude") is not None
            and customer.get("longitude") is not None
        ):
            yield {"id": task["id"], "created": False}
            return

    customers_response = requests.get(
        f"{API}/routes/all-customers", headers=admin_headers, timeout=30
    )
    assert customers_response.status_code == 200, customers_response.text
    customers = customers_response.json()
    assert customers, "A GPS customer is required to create the disposable route task"
    customer = customers[0]
    task_id = f"TEST_iter130_{uuid.uuid4()}"
    now = datetime.now(timezone.utc).isoformat()
    mongo_db.tasks.insert_one({
        "id": task_id,
        "tenant_id": staff_login["staff"].get("tenant_id", TENANT_ID),
        "customer_id": customer["id"],
        "customer_name": f"TEST_{customer.get('name') or 'Route customer'}",
        "assigned_staff_id": staff_login["staff"]["id"],
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "status": "pending",
        "sequence": 9999,
        "created_at": now,
        "updated_at": now,
    })
    try:
        yield {"id": task_id, "created": True}
    finally:
        mongo_db.tasks.delete_one({"id": task_id})


class TestAllCustomers:
    """GPS customer projection and access control."""

    REMOVED_INVALID_CUSTOMER_ID = "4cb780f0-1872-43a6-aca9-ce8232a8b79a"

    def test_requires_authentication(self):
        response = requests.get(f"{API}/routes/all-customers", timeout=20)
        assert response.status_code == 401
        assert response.json()["detail"] == "Not authenticated"

    def test_admin_gets_nonempty_customer_projection(self, admin_headers):
        response = requests.get(
            f"{API}/routes/all-customers", headers=admin_headers, timeout=30
        )
        assert response.status_code == 200, response.text
        customers = response.json()
        assert isinstance(customers, list)
        assert len(customers) > 0, "Route planner still has no GPS customers"
        required = {
            "id", "name", "lat", "lng", "ward_id", "zone_id", "lsgd_id",
            "service_frequency", "vehicle_type",
        }
        assert self.REMOVED_INVALID_CUSTOMER_ID not in {
            customer["id"] for customer in customers
        }, "Brieuk Cross with nulled GPS must not be returned"
        for customer in customers:
            assert required.issubset(customer), customer
            assert isinstance(customer["id"], str) and customer["id"]
            assert isinstance(customer["lat"], float)
            assert isinstance(customer["lng"], float)
            assert -90 <= customer["lat"] <= 90
            assert -180 <= customer["lng"] <= 180
            assert not (customer["lat"] == 0 and customer["lng"] == 0)
            assert customer["has_gps"] is True


class TestRouteDeviation:
    """Staff alert creation, five-minute de-duplication, listing, and filtering."""

    def test_endpoints_require_staff_auth(self):
        create = requests.post(
            f"{API}/staff-app/route-deviation",
            json={
                "task_id": "TEST_no_auth", "latitude": 10.0, "longitude": 76.0,
                "distance_km": 1.0, "trend_km": 0.1,
            },
            timeout=20,
        )
        listing = requests.get(f"{API}/office-alerts", timeout=20)
        assert create.status_code == 401
        assert listing.status_code == 401

    def test_create_dedupe_and_only_open_filter(
        self, mongo_db, staff_login, staff_headers, route_task
    ):
        task_id = route_task["id"]
        payload = {
            "task_id": task_id,
            "latitude": 10.123456,
            "longitude": 76.654321,
            "distance_km": 2.34567,
            "trend_km": 0.23456,
        }
        first = requests.post(
            f"{API}/staff-app/route-deviation",
            headers=staff_headers,
            json=payload,
            timeout=20,
        )
        assert first.status_code == 200, first.text
        first_data = first.json()
        assert first_data["success"] is True
        assert isinstance(first_data.get("alert_id"), str)
        alert_id = first_data["alert_id"]

        try:
            second = requests.post(
                f"{API}/staff-app/route-deviation",
                headers=staff_headers,
                json=payload,
                timeout=20,
            )
            assert second.status_code == 200, second.text
            assert second.json() == {"success": True, "deduped": True}
            assert mongo_db.office_alerts.count_documents({
                "staff_id": staff_login["staff"]["id"], "task_id": task_id,
                "type": "route_deviation",
            }) == 1

            open_response = requests.get(
                f"{API}/office-alerts", headers=staff_headers, timeout=20
            )
            assert open_response.status_code == 200, open_response.text
            alert = next((a for a in open_response.json() if a["id"] == alert_id), None)
            assert alert is not None
            assert alert["type"] == "route_deviation"
            assert alert["severity"] == "warning"
            assert alert["staff_id"] == staff_login["staff"]["id"]
            assert alert["task_id"] == task_id
            assert alert["latitude"] == payload["latitude"]
            assert alert["longitude"] == payload["longitude"]
            assert alert["distance_km"] == 2.346
            assert alert["trend_km"] == 0.235
            assert alert["acknowledged"] is False
            assert isinstance(alert["message"], str) and "moving away" in alert["message"]

            mongo_db.office_alerts.update_one(
                {"id": alert_id}, {"$set": {"acknowledged": True}}
            )
            only_open = requests.get(
                f"{API}/office-alerts", headers=staff_headers, timeout=20
            )
            all_alerts = requests.get(
                f"{API}/office-alerts?only_open=false", headers=staff_headers, timeout=20
            )
            assert only_open.status_code == 200
            assert all_alerts.status_code == 200
            assert all(a["id"] != alert_id for a in only_open.json())
            assert any(a["id"] == alert_id for a in all_alerts.json())
        finally:
            mongo_db.office_alerts.delete_many({"task_id": task_id})

    def test_rejects_task_not_assigned_to_authenticated_staff(self, staff_headers, mongo_db):
        bogus_task = f"TEST_unassigned_{uuid.uuid4()}"
        response = requests.post(
            f"{API}/staff-app/route-deviation",
            headers=staff_headers,
            json={
                "task_id": bogus_task,
                "latitude": 10.0,
                "longitude": 76.0,
                "distance_km": 1.0,
                "trend_km": 0.1,
            },
            timeout=20,
        )
        try:
            assert response.status_code == 404, (
                "Authenticated staff can create office alerts for a nonexistent/unassigned task: "
                f"{response.status_code} {response.text}"
            )
        finally:
            mongo_db.office_alerts.delete_many({"task_id": bogus_task})

    @pytest.mark.parametrize(
        ("field", "value"),
        [("latitude", 200), ("longitude", 99999), ("distance_km", -5)],
    )
    def test_rejects_invalid_coordinate_and_distance_values(
        self, staff_headers, route_task, field, value
    ):
        payload = {
            "task_id": route_task["id"],
            "latitude": 10.0,
            "longitude": 76.0,
            "distance_km": 1.0,
            "trend_km": 0.1,
        }
        payload[field] = value
        response = requests.post(
            f"{API}/staff-app/route-deviation",
            headers=staff_headers,
            json=payload,
            timeout=20,
        )
        assert response.status_code == 422, response.text
        detail = response.json().get("detail")
        assert isinstance(detail, list) and detail
        assert any(item.get("loc", [])[-1] == field for item in detail)

    def test_rejects_task_assigned_to_different_staff(
        self, staff_headers, staff_login, mongo_db
    ):
        other_staff = mongo_db.field_staff.find_one(
            {
                "tenant_id": TENANT_ID,
                "id": {"$ne": staff_login["staff"]["id"]},
            },
            {"_id": 0, "id": 1},
        )
        assert other_staff, "A second staff fixture is required for ownership testing"
        task_id = f"TEST_other_staff_{uuid.uuid4()}"
        now = datetime.now(timezone.utc).isoformat()
        mongo_db.tasks.insert_one({
            "id": task_id,
            "tenant_id": TENANT_ID,
            "customer_name": "TEST_Other staff customer",
            "assigned_staff_id": other_staff["id"],
            "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "status": "pending",
            "created_at": now,
            "updated_at": now,
        })
        try:
            response = requests.post(
                f"{API}/staff-app/route-deviation",
                headers=staff_headers,
                json={
                    "task_id": task_id,
                    "latitude": 10.0,
                    "longitude": 76.0,
                    "distance_km": 1.0,
                    "trend_km": 0.1,
                },
                timeout=20,
            )
            assert response.status_code == 403, response.text
            assert response.json()["detail"] == "Task not assigned to you"
            assert mongo_db.office_alerts.count_documents({"task_id": task_id}) == 0
        finally:
            mongo_db.office_alerts.delete_many({"task_id": task_id})
            mongo_db.tasks.delete_one({"id": task_id})
