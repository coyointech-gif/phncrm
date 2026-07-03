"""Iter-16 — Service Requests module tests.

Covers admin-side CRUD, full state-machine workflow, SLA computation,
overdue filter, stats, and customer self-service endpoints.
"""
import os
import time
import uuid
from datetime import datetime, timezone, timedelta

import pytest
import requests
from dotenv import load_dotenv

# Load env from both .env files (pytest does not inherit shell env)
load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
MONGO_URL = (os.environ.get("MONGO_URL") or "").strip('"')
DB_NAME = (os.environ.get("DB_NAME") or "").strip('"')

# ---- Credentials (from conftest.py — env-driven with dev defaults) ----
from conftest import (
    TEST_ADMIN_EMAIL as ADMIN_EMAIL,
    TEST_ADMIN_PASSWORD as ADMIN_PASSWORD,
    TEST_COORD_EMAIL as COORD_EMAIL,
    TEST_COORD_PASSWORD as COORD_PASSWORD,
    TEST_HR_EMAIL as HR_EMAIL,
    TEST_HR_PASSWORD as HR_PASSWORD,
)
APPROVED_CUST_PHONE = os.environ.get("TEST_APPROVED_CUST_PHONE", "9019099999")


# ============================================================
# Fixtures
# ============================================================

@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{BASE_URL}/api/auth/login",
                      json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
                      timeout=15)
    assert r.status_code == 200, f"admin login failed: {r.text}"
    return r.json().get("access_token") or r.json().get("token")


@pytest.fixture(scope="module")
def admin_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}",
            "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def coord_token():
    r = requests.post(f"{BASE_URL}/api/auth/login",
                      json={"email": COORD_EMAIL, "password": COORD_PASSWORD},
                      timeout=15)
    if r.status_code != 200:
        pytest.skip(f"coord login failed: {r.status_code}")
    return r.json().get("access_token") or r.json().get("token")


@pytest.fixture(scope="module")
def hr_token():
    r = requests.post(f"{BASE_URL}/api/auth/login",
                      json={"email": HR_EMAIL, "password": HR_PASSWORD},
                      timeout=15)
    if r.status_code != 200:
        pytest.skip(f"hr login failed: {r.status_code}")
    return r.json().get("access_token") or r.json().get("token")


@pytest.fixture(scope="module")
def customer_token():
    # OTP login
    r = requests.post(f"{BASE_URL}/api/public/customer/login/otp",
                      json={"phone": APPROVED_CUST_PHONE}, timeout=15)
    assert r.status_code == 200, f"otp request failed: {r.text}"
    otp = r.json().get("dev_otp") or "123456"
    v = requests.post(f"{BASE_URL}/api/public/customer/login/verify",
                      json={"phone": APPROVED_CUST_PHONE, "otp": otp},
                      timeout=15)
    assert v.status_code == 200, f"otp verify failed: {v.text}"
    return v.json().get("access_token") or v.json().get("token")


@pytest.fixture(scope="module")
def customer_id(customer_token):
    r = requests.get(f"{BASE_URL}/api/me",
                     headers={"Authorization": f"Bearer {customer_token}"},
                     timeout=15)
    assert r.status_code == 200, r.text
    return r.json()["id"]


@pytest.fixture(scope="module")
def first_package(admin_headers):
    r = requests.get(f"{BASE_URL}/api/packages", headers=admin_headers, timeout=15)
    assert r.status_code == 200, r.text
    pkgs = r.json()
    assert len(pkgs) > 0, "no packages seeded"
    return pkgs[0]


@pytest.fixture(scope="module")
def first_customer(admin_headers):
    r = requests.get(f"{BASE_URL}/api/customers", headers=admin_headers, timeout=15)
    assert r.status_code == 200
    custs = r.json() if isinstance(r.json(), list) else r.json().get("items", [])
    assert custs, "no customers seeded"
    # use any active/approved customer
    for c in custs:
        if c.get("status") in ("approved", "active"):
            return c
    return custs[0]


@pytest.fixture(scope="module")
def field_staff(admin_headers):
    r = requests.get(f"{BASE_URL}/api/staff", headers=admin_headers, timeout=15)
    if r.status_code != 200:
        return None
    items = r.json() if isinstance(r.json(), list) else r.json().get("items", [])
    return items[0] if items else None


# ============================================================
# Tenant SLA settings
# ============================================================

class TestTenantSlaSettings:
    def test_settings_has_sla_keys(self, admin_headers):
        # PUT to set SLA fields, then GET to verify persistence
        put = requests.put(f"{BASE_URL}/api/settings/tenant",
                           headers=admin_headers,
                           json={"default_response_sla_hours": 4.0,
                                  "default_completion_sla_hours": 48.0},
                           timeout=15)
        assert put.status_code == 200, put.text
        r = requests.get(f"{BASE_URL}/api/settings/tenant",
                         headers=admin_headers, timeout=15)
        assert r.status_code == 200, r.text
        data = r.json()
        assert "default_response_sla_hours" in data, \
            f"SLA keys missing from tenant settings: {list(data.keys())}"
        assert "default_completion_sla_hours" in data
        assert float(data["default_response_sla_hours"]) == 4.0
        assert float(data["default_completion_sla_hours"]) == 48.0


# ============================================================
# Admin create + validation
# ============================================================

def _new_payload(customer_id, package_id, **kw):
    p = {
        "customer_id": customer_id,
        "service_category": "bulk_pickup",
        "preferred_date": (datetime.utcnow() + timedelta(days=2)).strftime("%Y-%m-%d"),
        "preferred_slot": "09:00-12:00",
        "address": "TEST_Iter16 Address Line, Kochi",
        "priority": "NORMAL",
        "package_id": package_id,
        "description": "Iter16 automated test request",
        "source": "admin",
    }
    p.update(kw)
    return p


class TestServiceRequestCreate:
    def test_create_success(self, admin_headers, first_customer, first_package):
        body = _new_payload(first_customer["id"], first_package["id"],
                            priority="HIGH")
        r = requests.post(f"{BASE_URL}/api/service-requests",
                          headers=admin_headers, json=body, timeout=15)
        assert r.status_code == 200, r.text
        d = r.json()
        # Auto request_no SRYY#####
        assert d["request_no"].startswith("SR")
        assert len(d["request_no"]) >= 7
        assert d["status"] == "NEW"
        assert d["priority"] == "HIGH"
        # SLA fields populated
        assert d["response_due_at"] is not None
        assert d["completion_due_at"] is not None
        assert d["is_overdue_response"] is False
        assert d["is_overdue_completion"] is False
        assert d["customer_name"] == first_customer["name"]
        assert d["package_name"] == first_package["name"]
        # stash for downstream
        pytest.created_id = d["id"]

    def test_create_missing_package_404(self, admin_headers, first_customer):
        body = _new_payload(first_customer["id"], "non-existent-pkg-id")
        r = requests.post(f"{BASE_URL}/api/service-requests",
                          headers=admin_headers, json=body, timeout=15)
        assert r.status_code == 404

    def test_create_missing_customer_404(self, admin_headers, first_package):
        body = _new_payload("non-existent-cust-id", first_package["id"])
        r = requests.post(f"{BASE_URL}/api/service-requests",
                          headers=admin_headers, json=body, timeout=15)
        assert r.status_code == 404

    def test_create_invalid_priority_400(self, admin_headers, first_customer,
                                          first_package):
        body = _new_payload(first_customer["id"], first_package["id"],
                            priority="WHATEVER")
        r = requests.post(f"{BASE_URL}/api/service-requests",
                          headers=admin_headers, json=body, timeout=15)
        assert r.status_code == 400


# ============================================================
# List + filters + stats
# ============================================================

class TestListAndStats:
    def test_list_returns_created(self, admin_headers):
        r = requests.get(f"{BASE_URL}/api/service-requests",
                         headers=admin_headers, timeout=15)
        assert r.status_code == 200, r.text
        rows = r.json()
        assert isinstance(rows, list)
        ids = {x["id"] for x in rows}
        assert pytest.created_id in ids

    def test_list_filter_status_new(self, admin_headers):
        r = requests.get(f"{BASE_URL}/api/service-requests?status=NEW",
                         headers=admin_headers, timeout=15)
        assert r.status_code == 200
        for r0 in r.json():
            assert r0["status"] == "NEW"

    def test_list_filter_priority(self, admin_headers):
        r = requests.get(f"{BASE_URL}/api/service-requests?priority=HIGH",
                         headers=admin_headers, timeout=15)
        assert r.status_code == 200
        for r0 in r.json():
            assert r0["priority"] == "HIGH"

    def test_stats_summary(self, admin_headers):
        r = requests.get(f"{BASE_URL}/api/service-requests-stats/summary",
                         headers=admin_headers, timeout=15)
        assert r.status_code == 200, r.text
        d = r.json()
        assert "by_status" in d and isinstance(d["by_status"], dict)
        assert "overdue_response" in d and "overdue_completion" in d
        assert d["total"] >= 1


# ============================================================
# Workflow state-machine
# ============================================================

class TestWorkflow:
    def test_quote(self, admin_headers):
        rid = pytest.created_id
        r = requests.post(f"{BASE_URL}/api/service-requests/{rid}/quote",
                          headers=admin_headers,
                          json={"quote_amount": 1500, "quote_notes": "iter16"},
                          timeout=15)
        assert r.status_code == 200, r.text
        # verify state
        g = requests.get(f"{BASE_URL}/api/service-requests/{rid}",
                         headers=admin_headers, timeout=15)
        assert g.json()["status"] == "QUOTED"
        assert g.json()["quote_amount"] == 1500

    def test_approve_invalid_state_rejected(self, admin_headers,
                                              first_customer, first_package):
        # Create a fresh NEW one and try to approve directly (not allowed)
        body = _new_payload(first_customer["id"], first_package["id"])
        c = requests.post(f"{BASE_URL}/api/service-requests",
                          headers=admin_headers, json=body, timeout=15).json()
        r = requests.post(f"{BASE_URL}/api/service-requests/{c['id']}/approve",
                          headers=admin_headers, timeout=15)
        assert r.status_code == 400  # only QUOTED can be approved

    def test_approve(self, admin_headers):
        rid = pytest.created_id
        r = requests.post(f"{BASE_URL}/api/service-requests/{rid}/approve",
                          headers=admin_headers, timeout=15)
        assert r.status_code == 200, r.text
        g = requests.get(f"{BASE_URL}/api/service-requests/{rid}",
                         headers=admin_headers, timeout=15).json()
        assert g["status"] == "APPROVED"

    def test_schedule_with_auto_task(self, admin_headers, field_staff):
        rid = pytest.created_id
        body = {
            "scheduled_date": (datetime.utcnow() + timedelta(days=3)).strftime("%Y-%m-%d"),
            "scheduled_slot": "10:00-12:00",
            "auto_create_task": True,
        }
        if field_staff:
            body["assigned_staff_id"] = field_staff["id"]
        r = requests.post(f"{BASE_URL}/api/service-requests/{rid}/schedule",
                          headers=admin_headers, json=body, timeout=15)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["task_id"] is not None
        pytest.task_id = d["task_id"]
        g = requests.get(f"{BASE_URL}/api/service-requests/{rid}",
                         headers=admin_headers, timeout=15).json()
        assert g["status"] == "SCHEDULED"
        assert g["task_id"] == d["task_id"]

    def test_convert_to_task_rejected_when_already_set(self, admin_headers):
        rid = pytest.created_id
        body = {
            "scheduled_date": datetime.utcnow().strftime("%Y-%m-%d"),
            "auto_create_task": False,
        }
        r = requests.post(f"{BASE_URL}/api/service-requests/{rid}/convert-to-task",
                          headers=admin_headers, json=body, timeout=15)
        assert r.status_code == 400

    def test_complete(self, admin_headers):
        rid = pytest.created_id
        r = requests.post(f"{BASE_URL}/api/service-requests/{rid}/complete",
                          headers=admin_headers, timeout=15)
        assert r.status_code == 200, r.text
        g = requests.get(f"{BASE_URL}/api/service-requests/{rid}",
                         headers=admin_headers, timeout=15).json()
        assert g["status"] == "COMPLETED"
        assert g["completed_at"] is not None

    def test_cannot_cancel_after_complete(self, admin_headers):
        rid = pytest.created_id
        r = requests.post(f"{BASE_URL}/api/service-requests/{rid}/cancel",
                          headers=admin_headers,
                          json={"reason": "should fail"}, timeout=15)
        assert r.status_code == 400


# ============================================================
# Cancel + manual convert + update guard
# ============================================================

class TestCancelAndUpdate:
    def test_cancel_cascades_task(self, admin_headers, first_customer,
                                    first_package, field_staff):
        # Create + approve-skip path: create → schedule (allowed from NEW) with task → cancel
        body = _new_payload(first_customer["id"], first_package["id"])
        c = requests.post(f"{BASE_URL}/api/service-requests",
                          headers=admin_headers, json=body, timeout=15).json()
        sched = {
            "scheduled_date": datetime.utcnow().strftime("%Y-%m-%d"),
            "scheduled_slot": "14:00-16:00",
            "auto_create_task": True,
        }
        if field_staff:
            sched["assigned_staff_id"] = field_staff["id"]
        s = requests.post(f"{BASE_URL}/api/service-requests/{c['id']}/schedule",
                          headers=admin_headers, json=sched, timeout=15).json()
        task_id = s["task_id"]
        assert task_id
        # cancel
        r = requests.post(f"{BASE_URL}/api/service-requests/{c['id']}/cancel",
                          headers=admin_headers,
                          json={"reason": "iter16 cancel test"}, timeout=15)
        assert r.status_code == 200, r.text
        # verify task is cancelled too
        # we can't directly hit /api/tasks/{id} maybe; check via mongo
        from motor.motor_asyncio import AsyncIOMotorClient
        import asyncio
        async def chk():
            cli = AsyncIOMotorClient(MONGO_URL)
            d = cli[DB_NAME]
            t = await d.tasks.find_one({"id": task_id}, {"_id": 0, "status": 1})
            cli.close()
            return t
        t = asyncio.run(chk())
        assert t and t["status"] == "cancelled"

    def test_update_only_in_new_or_quoted(self, admin_headers, first_customer,
                                           first_package):
        # create → schedule → try update should fail
        body = _new_payload(first_customer["id"], first_package["id"])
        c = requests.post(f"{BASE_URL}/api/service-requests",
                          headers=admin_headers, json=body, timeout=15).json()
        sched = {"scheduled_date": datetime.utcnow().strftime("%Y-%m-%d"),
                  "auto_create_task": False}
        requests.post(f"{BASE_URL}/api/service-requests/{c['id']}/schedule",
                      headers=admin_headers, json=sched, timeout=15)
        # now try update
        upd = _new_payload(first_customer["id"], first_package["id"],
                            priority="URGENT")
        r = requests.put(f"{BASE_URL}/api/service-requests/{c['id']}",
                         headers=admin_headers, json=upd, timeout=15)
        assert r.status_code == 400


# ============================================================
# SLA overdue simulation
# ============================================================

class TestSlaOverdue:
    def test_overdue_filter(self, admin_headers, first_customer, first_package):
        # Create new request, then push response_due_at to past via mongo
        body = _new_payload(first_customer["id"], first_package["id"])
        c = requests.post(f"{BASE_URL}/api/service-requests",
                          headers=admin_headers, json=body, timeout=15).json()
        rid = c["id"]
        from motor.motor_asyncio import AsyncIOMotorClient
        import asyncio
        async def mut():
            cli = AsyncIOMotorClient(MONGO_URL)
            d = cli[DB_NAME]
            past = (datetime.now(timezone.utc) - timedelta(hours=10)).isoformat()
            await d.service_requests.update_one(
                {"id": rid}, {"$set": {"response_due_at": past}}
            )
            cli.close()
        asyncio.run(mut())
        # query overdue
        r = requests.get(f"{BASE_URL}/api/service-requests?overdue=true",
                         headers=admin_headers, timeout=15)
        assert r.status_code == 200
        ids = {x["id"] for x in r.json()}
        assert rid in ids
        # individual record should also report is_overdue_response
        g = requests.get(f"{BASE_URL}/api/service-requests/{rid}",
                         headers=admin_headers, timeout=15).json()
        assert g["is_overdue_response"] is True


# ============================================================
# Customer self-service
# ============================================================

class TestCustomerSelfService:
    def test_admin_token_rejected_on_me_create(self, admin_headers, first_package):
        body = {
            "service_category": "bulk_pickup",
            "preferred_date": datetime.utcnow().strftime("%Y-%m-%d"),
            "address": "test",
            "priority": "NORMAL",
            "package_id": first_package["id"],
        }
        r = requests.post(f"{BASE_URL}/api/me/service-requests",
                          headers=admin_headers, json=body, timeout=15)
        assert r.status_code in (401, 403)

    def test_customer_create_request(self, customer_token, first_package):
        h = {"Authorization": f"Bearer {customer_token}",
             "Content-Type": "application/json"}
        body = {
            "service_category": "bulk_pickup",
            "preferred_date": datetime.utcnow().strftime("%Y-%m-%d"),
            "preferred_slot": "10:00-12:00",
            "address": "Customer self-service Iter16",
            "priority": "NORMAL",
            "package_id": first_package["id"],
            "description": "from customer app",
        }
        r = requests.post(f"{BASE_URL}/api/me/service-requests",
                          headers=h, json=body, timeout=15)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "NEW"
        assert d["source"] == "customer_app"
        pytest.cust_req_id = d["id"]

    def test_customer_list_only_own(self, customer_token, customer_id):
        h = {"Authorization": f"Bearer {customer_token}"}
        r = requests.get(f"{BASE_URL}/api/me/service-requests",
                         headers=h, timeout=15)
        assert r.status_code == 200
        rows = r.json()
        assert len(rows) >= 1
        for row in rows:
            assert row["customer_id"] == customer_id

    def test_customer_approve_quoted(self, admin_headers, customer_token):
        # Have admin quote the customer's request → customer approve
        rid = pytest.cust_req_id
        q = requests.post(f"{BASE_URL}/api/service-requests/{rid}/quote",
                          headers=admin_headers,
                          json={"quote_amount": 200}, timeout=15)
        assert q.status_code == 200, q.text
        h = {"Authorization": f"Bearer {customer_token}",
             "Content-Type": "application/json"}
        r = requests.post(f"{BASE_URL}/api/me/service-requests/{rid}/approve",
                          headers=h, timeout=15)
        assert r.status_code == 200, r.text
        g = requests.get(f"{BASE_URL}/api/service-requests/{rid}",
                         headers=admin_headers, timeout=15).json()
        assert g["status"] == "APPROVED"

    def test_customer_cancel_in_approved(self, customer_token):
        h = {"Authorization": f"Bearer {customer_token}",
             "Content-Type": "application/json"}
        r = requests.post(
            f"{BASE_URL}/api/me/service-requests/{pytest.cust_req_id}/cancel",
            headers=h, json={"reason": "changed mind"}, timeout=15
        )
        assert r.status_code == 200, r.text


# ============================================================
# HR role should NOT manage (verify role gate)
# ============================================================

class TestRoleGate:
    def test_hr_cannot_create(self, hr_token, first_customer, first_package):
        h = {"Authorization": f"Bearer {hr_token}",
             "Content-Type": "application/json"}
        body = _new_payload(first_customer["id"], first_package["id"])
        r = requests.post(f"{BASE_URL}/api/service-requests",
                          headers=h, json=body, timeout=15)
        assert r.status_code in (401, 403)

    def test_coord_can_create(self, coord_token, first_customer, first_package):
        h = {"Authorization": f"Bearer {coord_token}",
             "Content-Type": "application/json"}
        body = _new_payload(first_customer["id"], first_package["id"])
        r = requests.post(f"{BASE_URL}/api/service-requests",
                          headers=h, json=body, timeout=15)
        assert r.status_code == 200, r.text
