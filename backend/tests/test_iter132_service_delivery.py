"""Iteration 132 duplicate SR, service-history, and pending bag-delivery tests."""
from __future__ import annotations

import os
import re
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
TENANT_ID = os.environ["DEFAULT_TENANT_ID"]


def _admin_credentials() -> tuple[str, str]:
    content = Path("/app/memory/test_credentials.md").read_text(encoding="utf-8")
    section = content.split("### Admin", 1)[1].split("###", 1)[0]
    email = re.search(r"Email:\s*`([^`]+)`", section)
    password = re.search(r"Password:\s*`([^`]+)`", section)
    if not email or not password:
        pytest.fail("Admin credentials missing from /app/memory/test_credentials.md")
    return email.group(1), password.group(1)


@pytest.fixture(scope="session")
def mongo_db():
    client = MongoClient(os.environ["MONGO_URL"])
    yield client[os.environ["DB_NAME"]]
    client.close()


@pytest.fixture(scope="session")
def admin_login(mongo_db):
    """Use the production password + persisted email-OTP login flow."""
    email, password = _admin_credentials()
    started = datetime.now(timezone.utc).isoformat()
    response = requests.post(
        f"{API}/auth/login",
        json={"email": email, "password": password},
        headers={"X-Forwarded-For": f"10.132.1.{int(time.time()) % 180 + 20}"},
        timeout=30,
    )
    assert response.status_code == 200, response.text
    challenge = response.json()
    assert challenge["requires_otp"] is True
    row = mongo_db.emails.find_one(
        {"template_kind": "login_otp", "to": email, "created_at": {"$gte": started}},
        sort=[("created_at", -1)],
    )
    assert row, "OTP email audit row not persisted"
    match = re.search(r"(\d{4})\s+(\d{4})", row.get("subject", ""))
    assert match, row.get("subject")
    verified = requests.post(
        f"{API}/auth/login/verify-otp",
        json={"challenge_id": challenge["challenge_id"], "otp": "".join(match.groups())},
        timeout=30,
    )
    assert verified.status_code == 200, verified.text
    assert "httponly" in verified.headers.get("set-cookie", "").lower()
    data = verified.json()
    assert data["user"]["role"] == "admin"
    return data


@pytest.fixture(scope="session")
def admin_headers(admin_login):
    return {"Authorization": f"Bearer {admin_login['access_token']}"}


@pytest.fixture(scope="session")
def iter132_seed(mongo_db):
    """Seed isolated customers, history, tasks, and canonical challans."""
    run = uuid.uuid4().hex[:10]
    now = datetime.now(timezone.utc)
    today = now.date()
    future = (today + timedelta(days=41)).isoformat()
    completed_date = (today - timedelta(days=10)).isoformat()
    recent_invoice_date = (today - timedelta(days=2)).isoformat()
    invoice_only_date = (today - timedelta(days=21)).isoformat()
    prefix = f"TEST_iter132_{run}"

    package_a = {
        "id": f"{prefix}_package_a", "tenant_id": TENANT_ID,
        "name": "TEST Iter132 Package A", "price": 100.0,
        "status": "active", "service_category_type": "home_service", "items": [],
    }
    package_b = {
        "id": f"{prefix}_package_b", "tenant_id": TENANT_ID,
        "name": "TEST Iter132 Package B", "price": 200.0,
        "status": "active", "service_category_type": "home_service", "items": [],
    }
    mongo_db.packages.insert_many([package_a, package_b])

    def customer(suffix: str, phone_tail: str) -> dict:
        return {
            "id": f"{prefix}_customer_{suffix}", "tenant_id": TENANT_ID,
            "name": f"TEST Iter132 Customer {suffix}",
            "customer_code": f"T132{run[:4]}{suffix}",
            "phone": f"811320{phone_tail}", "address": "TEST Iter132 address",
            "status": "active", "zone_id": f"{prefix}_zone",
            "ward_id": f"{prefix}_ward", "package_id": package_a["id"],
            "latitude": 9.95, "longitude": 76.28,
            "created_at": now.isoformat(),
        }

    history_customer = customer("history", "0001")
    invoice_customer = customer("invoice", "0002")
    empty_customer = customer("empty", "0003")
    staff_customer = customer("staff", "0004")
    mismatch_customer = customer("mismatch", "0005")
    customers = [history_customer, invoice_customer, empty_customer,
                 staff_customer, mismatch_customer]
    mongo_db.customers.insert_many(customers)

    completed_sr = {
        "id": f"{prefix}_completed_sr", "tenant_id": TENANT_ID,
        "request_no": f"TEST-SR-C-{run}", "customer_id": history_customer["id"],
        "customer_name": history_customer["name"], "status": "COMPLETED",
        "completed_at": f"{completed_date}T08:00:00+00:00",
        "preferred_date": completed_date, "created_at": (now - timedelta(days=12)).isoformat(),
    }
    mongo_db.service_requests.insert_one(completed_sr)
    invoices = [
        {
            "id": f"{prefix}_invoice_history", "tenant_id": TENANT_ID,
            "invoice_no": f"TEST-I-H-{run}", "customer_id": history_customer["id"],
            "date": recent_invoice_date,
            "created_at": f"{recent_invoice_date}T11:00:00+00:00",
        },
        {
            "id": f"{prefix}_invoice_only", "tenant_id": TENANT_ID,
            "invoice_no": f"TEST-I-O-{run}", "customer_id": invoice_customer["id"],
            # Canonical finance schema uses `date`; created_at intentionally differs.
            "date": invoice_only_date,
            "created_at": (now - timedelta(days=1)).isoformat(),
        },
    ]
    mongo_db.invoices.insert_many(invoices)

    staff = {
        "id": f"{prefix}_staff", "tenant_id": TENANT_ID,
        "name": "TEST Iter132 Staff", "phone": f"82{run[:8]}",
        "status": "active", "role": "collector", "created_at": now.isoformat(),
    }
    other_staff = {
        "id": f"{prefix}_other_staff", "tenant_id": TENANT_ID,
        "name": "TEST Iter132 Other Staff", "phone": f"83{run[:8]}",
        "status": "active", "role": "collector", "created_at": now.isoformat(),
    }
    mongo_db.field_staff.insert_many([staff, other_staff])
    tasks = [
        {
            "id": f"{prefix}_task_match", "tenant_id": TENANT_ID,
            "customer_id": staff_customer["id"], "customer_name": staff_customer["name"],
            "assigned_staff_id": staff["id"], "date": today.isoformat(),
            "status": "pending", "sequence": 1, "created_at": now.isoformat(),
        },
        {
            "id": f"{prefix}_task_no_match", "tenant_id": TENANT_ID,
            "customer_id": mismatch_customer["id"], "customer_name": mismatch_customer["name"],
            "assigned_staff_id": staff["id"], "date": today.isoformat(),
            "status": "pending", "sequence": 2, "created_at": now.isoformat(),
        },
    ]
    mongo_db.tasks.insert_many(tasks)
    challan = {
        "id": f"{prefix}_challan", "tenant_id": TENANT_ID,
        "challan_no": f"TEST-CH-{run}", "customer_id": staff_customer["id"],
        "customer_name": staff_customer["name"], "customer_phone": staff_customer["phone"],
        "customer_address": staff_customer["address"], "assigned_staff_id": staff["id"],
        "delivery_date": today.isoformat(), "status": "assigned", "count": 7,
        "delivery_pin": "132132", "bag_ids": [], "created_at": now.isoformat(),
    }
    mongo_db.delivery_challans.insert_one(challan)
    wrong_staff_challan = {
        **challan,
        "id": f"{prefix}_wrong_staff_challan",
        "challan_no": f"TEST-CH-W-{run}",
        "customer_id": mismatch_customer["id"],
        "assigned_staff_id": other_staff["id"],
    }
    wrong_staff_challan.pop("_id", None)
    mongo_db.delivery_challans.insert_one(wrong_staff_challan)

    seed = {
        "prefix": prefix, "future": future, "packages": [package_a, package_b],
        "customers": customers, "history_customer": history_customer,
        "invoice_customer": invoice_customer, "empty_customer": empty_customer,
        "staff_customer": staff_customer, "mismatch_customer": mismatch_customer,
        "completed_date": completed_date, "recent_invoice_date": recent_invoice_date,
        "invoice_only_date": invoice_only_date, "staff": staff, "other_staff": other_staff,
        "tasks": tasks, "challan": challan,
    }
    yield seed

    mongo_db.audit_logs.delete_many({"target": {"$regex": prefix}})
    mongo_db.login_attempts.delete_many({"identifier": {"$regex": "iter132"}})
    mongo_db.otps.delete_many({"phone": {"$in": [staff["phone"], other_staff["phone"]]}})
    mongo_db.delivery_challans.delete_many({"id": {"$regex": f"^{prefix}"}})
    mongo_db.tasks.delete_many({"id": {"$regex": f"^{prefix}"}})
    mongo_db.invoices.delete_many({"id": {"$regex": f"^{prefix}"}})
    mongo_db.service_requests.delete_many({
        "tenant_id": TENANT_ID,
        "$or": [{"id": {"$regex": f"^{prefix}"}},
                {"customer_id": {"$in": [c["id"] for c in customers]}}],
    })
    mongo_db.customers.delete_many({"id": {"$regex": f"^{prefix}"}})
    mongo_db.field_staff.delete_many({"id": {"$regex": f"^{prefix}"}})
    mongo_db.packages.delete_many({"id": {"$regex": f"^{prefix}"}})


@pytest.fixture(scope="session")
def staff_headers(iter132_seed):
    phone = iter132_seed["staff"]["phone"]
    start = requests.post(f"{API}/public/staff/login/otp", json={"phone": phone}, timeout=20)
    assert start.status_code == 200, start.text
    otp = start.json().get("dev_otp")
    assert otp
    verified = requests.post(
        f"{API}/public/staff/login/verify",
        json={"phone": phone, "otp": otp, "device_id": f"iter132-{uuid.uuid4().hex[:6]}"},
        timeout=20,
    )
    assert verified.status_code == 200, verified.text
    return {"Authorization": f"Bearer {verified.json()['token']}"}


def _sr_payload(seed, package_index: int, *, mode: str = "home_service", override=False):
    return {
        "customer_id": seed["history_customer"]["id"],
        "service_category": "bulk_pickup", "service_category_type": mode,
        "waste_category": "TEST", "preferred_date": seed["future"],
        "preferred_slot": "09:00-12:00", "priority": "NORMAL",
        "package_id": seed["packages"][package_index]["id"],
        "description": "TEST Iter132 duplicate guard", "override_date": override,
    }


class TestDuplicateServiceRequest:
    """Same-customer/day guard, drop exemption, and privileged override."""

    def test_duplicate_different_package_returns_409_with_first_request_no(
        self, admin_headers, iter132_seed, mongo_db
    ):
        first = requests.post(
            f"{API}/service-requests", headers=admin_headers,
            json=_sr_payload(iter132_seed, 0), timeout=30,
        )
        assert first.status_code == 200, first.text
        first_data = first.json()
        assert first_data["status"] == "NEW"
        second = requests.post(
            f"{API}/service-requests", headers=admin_headers,
            json=_sr_payload(iter132_seed, 1), timeout=30,
        )
        assert second.status_code == 409, second.text
        detail = second.json()["detail"]
        assert "Duplicate SR" in detail
        assert first_data["request_no"] in detail
        assert mongo_db.service_requests.count_documents({
            "tenant_id": TENANT_ID,
            "customer_id": iter132_seed["history_customer"]["id"],
            "preferred_date": iter132_seed["future"],
            "service_category_type": {"$ne": "drop"},
            "status": {"$in": ["NEW", "QUOTED", "APPROVED", "SCHEDULED", "IN_PROGRESS"]},
        }) == 1

    def test_drop_mode_is_exempt(self, admin_headers, iter132_seed):
        response = requests.post(
            f"{API}/service-requests", headers=admin_headers,
            json=_sr_payload(iter132_seed, 1, mode="drop"), timeout=30,
        )
        assert response.status_code == 200, response.text
        assert response.json()["service_category_type"] == "drop"

    def test_admin_override_bypasses_guard(self, admin_headers, iter132_seed):
        response = requests.post(
            f"{API}/service-requests", headers=admin_headers,
            json=_sr_payload(iter132_seed, 1, override=True), timeout=30,
        )
        assert response.status_code == 200, response.text
        assert response.json()["customer_id"] == iter132_seed["history_customer"]["id"]

    def test_non_admin_override_does_not_bypass_guard(self, iter132_seed, mongo_db):
        """The force lever is specified for superadmin/admin only."""
        user_id = f"{iter132_seed['prefix']}_office_user"
        mongo_db.users.insert_one({
            "id": user_id, "tenant_id": TENANT_ID,
            "email": f"{user_id}@example.test", "name": "TEST Iter132 Office",
            "role": "office", "status": "active",
        })
        import jwt
        token = jwt.encode({
            "sub": user_id, "email": f"{user_id}@example.test", "role": "office",
            "tenant_id": TENANT_ID, "type": "access",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
        }, os.environ["JWT_SECRET"], algorithm="HS256")
        try:
            response = requests.post(
                f"{API}/service-requests",
                headers={"Authorization": f"Bearer {token}"},
                json=_sr_payload(iter132_seed, 0, override=True), timeout=30,
            )
            assert response.status_code == 409, (
                "Non-admin role bypassed the same-day duplicate guard with override_date=true: "
                f"{response.status_code} {response.text}"
            )
        finally:
            mongo_db.users.delete_one({"id": user_id})


class TestLastServiceHistory:
    """Autofill and bulk history endpoint date precedence and null behavior."""

    def test_autofill_completed_sr_wins_over_newer_invoice(self, admin_headers, iter132_seed):
        response = requests.get(
            f"{API}/service-requests-autofill/{iter132_seed['history_customer']['id']}",
            headers=admin_headers, timeout=30,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["last_service_date"] == iter132_seed["completed_date"]
        assert data["last_invoice_date"] == iter132_seed["recent_invoice_date"]
        assert data["days_since_last_service"] == 10

    def test_autofill_invoice_only_uses_canonical_invoice_date(self, admin_headers, iter132_seed):
        response = requests.get(
            f"{API}/service-requests-autofill/{iter132_seed['invoice_customer']['id']}",
            headers=admin_headers, timeout=30,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["last_service_date"] is None
        assert data["last_invoice_date"] == iter132_seed["invoice_only_date"]
        assert data["days_since_last_service"] == 21

    def test_autofill_no_history_returns_three_nulls(self, admin_headers, iter132_seed):
        response = requests.get(
            f"{API}/service-requests-autofill/{iter132_seed['empty_customer']['id']}",
            headers=admin_headers, timeout=30,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["last_service_date"] is None
        assert data["last_invoice_date"] is None
        assert data["days_since_last_service"] is None

    def test_bulk_map_has_history_customers_only_and_correct_values(
        self, admin_headers, iter132_seed
    ):
        response = requests.get(
            f"{API}/service-request-helpers/customer-last-service",
            headers=admin_headers, timeout=30,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        history_id = iter132_seed["history_customer"]["id"]
        invoice_id = iter132_seed["invoice_customer"]["id"]
        empty_id = iter132_seed["empty_customer"]["id"]
        assert data[history_id] == {
            "last_service_date": iter132_seed["completed_date"],
            "last_invoice_date": iter132_seed["recent_invoice_date"],
            "days_since_last_service": 10,
        }
        assert data[invoice_id] == {
            "last_service_date": None,
            "last_invoice_date": iter132_seed["invoice_only_date"],
            "days_since_last_service": 21,
        }
        assert empty_id not in data


class TestPendingBagDelivery:
    """Task list/detail/context pending delivery matching and shape consistency."""

    def test_task_list_matches_same_staff_customer_and_date(
        self, staff_headers, iter132_seed
    ):
        response = requests.get(f"{API}/staff-app/tasks", headers=staff_headers, timeout=30)
        assert response.status_code == 200, response.text
        by_id = {row["id"]: row for row in response.json()}
        matched = by_id[iter132_seed["tasks"][0]["id"]]["pending_bag_delivery"]
        assert matched["id"] == iter132_seed["challan"]["id"]
        assert matched["challan_no"] == iter132_seed["challan"]["challan_no"]
        assert matched["delivery_date"] == date.today().isoformat()
        assert matched["bag_count"] == 7
        assert matched["status"] == "assigned"
        # Same date/customer but assigned to another staff must not match.
        assert by_id[iter132_seed["tasks"][1]["id"]]["pending_bag_delivery"] is None

    @pytest.mark.parametrize("suffix", ["", "/collection-context"])
    def test_detail_and_collection_context_attach_same_shape(
        self, suffix, staff_headers, iter132_seed
    ):
        task_id = iter132_seed["tasks"][0]["id"]
        response = requests.get(
            f"{API}/staff-app/tasks/{task_id}{suffix}", headers=staff_headers, timeout=30,
        )
        assert response.status_code == 200, response.text
        pending = response.json()["pending_bag_delivery"]
        assert pending == {
            "id": iter132_seed["challan"]["id"],
            "challan_no": iter132_seed["challan"]["challan_no"],
            "bag_count": 7,
            "delivery_date": date.today().isoformat(),
            "status": "assigned",
        }


class TestAuthPlaybookBasics:
    """Non-destructive checks requested by the auth playbook."""

    def test_admin_hash_is_bcrypt_2b(self, mongo_db):
        email, _ = _admin_credentials()
        user = mongo_db.users.find_one({"email": email}, {"_id": 0, "password_hash": 1})
        assert user and user["password_hash"].startswith("$2b$")

    def test_lockout_after_five_failures(self, mongo_db):
        email = f"iter132-{uuid.uuid4().hex[:8]}@example.com"
        ip = f"10.132.250.{int(time.time()) % 180 + 20}"
        headers = {"X-Forwarded-For": ip}
        identifier = f"{ip}:{email}"
        try:
            for _ in range(5):
                response = requests.post(
                    f"{API}/auth/login", headers=headers,
                    json={"email": email, "password": "wrong"}, timeout=20,
                )
                assert response.status_code == 401, response.text
            locked = requests.post(
                f"{API}/auth/login", headers=headers,
                json={"email": email, "password": "wrong"}, timeout=20,
            )
            assert locked.status_code == 429, locked.text
        finally:
            mongo_db.login_attempts.delete_one({"identifier": identifier})
