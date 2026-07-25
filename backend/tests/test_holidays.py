"""Iter 71 — holiday CRUD, scope matching, date filtering, SR guards, and routing."""
from __future__ import annotations

import asyncio
import os
import sys
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import jwt as pyjwt
import pytest
import requests
from pymongo import MongoClient

# Load protected service configuration while keeping public requests on the preview URL.
for env_path in ("/app/backend/.env", "/app/frontend/.env"):
    path = Path(env_path)
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

sys.path.insert(0, "/app/backend")

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
TENANT_ID = os.environ["DEFAULT_TENANT_ID"]
DB_NAME = os.environ["DB_NAME"]
DB = MongoClient(os.environ["MONGO_URL"])[DB_NAME]
JWT_SECRET = os.environ["JWT_SECRET"]
PREFIX = f"TEST_HOLIDAY_{uuid.uuid4().hex[:8]}"
CREATED_HOLIDAY_IDS: list[str] = []
CREATED_SR_IDS: list[str] = []
CREATED_ROUTE_IDS: list[str] = []


def future_iso(days: int) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def mint_access_token(user: dict) -> str:
    return pyjwt.encode(
        {
            "sub": user["id"],
            "email": user.get("email") or "",
            "role": user["role"],
            "tenant_id": user["tenant_id"],
            "type": "access",
            "exp": datetime.now(timezone.utc) + timedelta(hours=2),
        },
        JWT_SECRET,
        algorithm="HS256",
    )


def mint_customer_token(customer: dict) -> str:
    return pyjwt.encode(
        {
            "sub": customer["id"],
            "phone": customer["phone"],
            "tenant_id": customer["tenant_id"],
            "type": "customer",
            "exp": datetime.now(timezone.utc) + timedelta(hours=2),
        },
        JWT_SECRET,
        algorithm="HS256",
    )


def create_holiday(token: str, **overrides) -> dict:
    payload = {
        "name": f"{PREFIX}_default",
        "notes": "Created by iter 71 QA",
        "dates": [future_iso(10)],
        "all_scope": False,
        "district_ids": [],
        "lsgd_ids": [],
        "zone_ids": [],
        "recurring": False,
    }
    payload.update(overrides)
    response = requests.post(
        f"{API}/holidays", headers=auth_headers(token), json=payload, timeout=20
    )
    assert response.status_code == 200, response.text
    row = response.json()
    CREATED_HOLIDAY_IDS.append(row["id"])
    return row


@pytest.fixture(scope="module")
def entities() -> dict:
    admin = DB.users.find_one(
        {"tenant_id": TENANT_ID, "role": {"$in": ["admin", "superadmin"]}},
        {"_id": 0},
    )
    manager = DB.users.find_one(
        {"tenant_id": TENANT_ID, "role": "manager"}, {"_id": 0}
    )
    package = DB.packages.find_one(
        {"tenant_id": TENANT_ID, "status": {"$ne": "inactive"}}, {"_id": 0}
    )
    assert admin and manager and package, "Required admin, manager, or package fixture missing"

    suffix = uuid.uuid4().hex[:10]
    customer = {
        "id": f"test-holiday-customer-{suffix}",
        "tenant_id": TENANT_ID,
        "name": f"{PREFIX} Customer",
        "phone": f"7{suffix[:9]}",
        "customer_code": f"TH{suffix[:6].upper()}",
        "status": "active",
        "district_id": f"test-district-{suffix}",
        "lsgd_id": f"test-lsgd-{suffix}",
        "ward_id": f"test-ward-{suffix}",
        "zone_id": f"test-zone-{suffix}",
        "package_id": package["id"],
        "address": "TEST Holiday QA address",
        "latitude": 10.0,
        "longitude": 76.0,
        "vehicle_access": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    schedule = {
        "id": f"test-holiday-schedule-{suffix}",
        "tenant_id": TENANT_ID,
        "zone_id": customer["zone_id"],
        "ward_id": None,
        # Short names drive suggestion helpers; full names also cover scheduler lookup.
        "days": [
            "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun",
            "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
        ],
        "start_time": "06:00",
        "end_time": "10:00",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    DB.customers.insert_one(customer)
    DB.collection_schedules.insert_one(schedule)

    context = {
        "admin": admin,
        "manager": manager,
        "admin_token": mint_access_token(admin),
        "manager_token": mint_access_token(manager),
        "customer": customer,
        "customer_token": mint_customer_token(customer),
        "package": package,
        "schedule": schedule,
    }
    yield context

    DB.service_requests.delete_many({"customer_id": customer["id"], "tenant_id": TENANT_ID})
    DB.route_jobs.delete_many({"id": {"$in": CREATED_ROUTE_IDS}})
    DB.tasks.delete_many({"route_id": {"$in": CREATED_ROUTE_IDS}})
    DB.schedule_holidays.delete_many(
        {"$or": [{"id": {"$in": CREATED_HOLIDAY_IDS}}, {"name": {"$regex": f"^{PREFIX}"}}]}
    )
    DB.schedule_holidays.delete_many({"tenant_id": f"{TENANT_ID}-other", "name": PREFIX})
    DB.collection_schedules.delete_one({"id": schedule["id"]})
    DB.customers.delete_one({"id": customer["id"]})
    DB.audit_logs.delete_many(
        {"$or": [
            {"target": {"$in": CREATED_HOLIDAY_IDS + CREATED_SR_IDS + CREATED_ROUTE_IDS}},
            {"meta.customer_id": customer["id"]},
        ]}
    )


class TestHolidayCRUD:
    """Holiday validation, tenant listing, persistence, ordering, update, and delete."""

    def test_create_validation_missing_dates_and_scope(self, entities: dict):
        token = entities["admin_token"]
        no_dates = requests.post(
            f"{API}/holidays",
            headers=auth_headers(token),
            json={"name": f"{PREFIX}_no_dates", "dates": [], "all_scope": True},
            timeout=20,
        )
        assert no_dates.status_code == 400, no_dates.text
        assert "date" in no_dates.json()["detail"].lower()

        no_scope = requests.post(
            f"{API}/holidays",
            headers=auth_headers(token),
            json={"name": f"{PREFIX}_no_scope", "dates": [future_iso(5)]},
            timeout=20,
        )
        assert no_scope.status_code == 400, no_scope.text
        assert "scope" in no_scope.json()["detail"].lower()

    def test_rejects_impossible_calendar_date(self, entities: dict):
        response = requests.post(
            f"{API}/holidays",
            headers=auth_headers(entities["admin_token"]),
            json={
                "name": f"{PREFIX}_invalid_calendar",
                "dates": ["2026-99-99"],
                "all_scope": True,
            },
            timeout=20,
        )
        assert response.status_code == 400, response.text

    def test_crud_sorted_newest_first_and_tenant_isolated(self, entities: dict):
        token = entities["admin_token"]
        customer = entities["customer"]
        first = create_holiday(
            token,
            name=f"{PREFIX}_first",
            dates=[future_iso(8), future_iso(7), future_iso(8)],
            zone_ids=[customer["zone_id"]],
        )
        assert first["dates"] == [future_iso(7), future_iso(8)]
        assert first["zone_ids"] == [customer["zone_id"]]
        assert first["all_scope"] is False and first["recurring"] is False
        assert isinstance(first["id"], str) and "_id" not in first

        time.sleep(0.02)
        second = create_holiday(
            token,
            name=f"{PREFIX}_second",
            dates=[future_iso(9)],
            all_scope=True,
            zone_ids=["must-be-cleared"],
            recurring=True,
        )
        assert second["all_scope"] is True and second["zone_ids"] == []

        DB.schedule_holidays.insert_one(
            {
                "id": f"other-tenant-{uuid.uuid4()}",
                "tenant_id": f"{TENANT_ID}-other",
                "name": PREFIX,
                "dates": [future_iso(9)],
                "all_scope": True,
                "created_at": "9999-01-01T00:00:00+00:00",
            }
        )
        listing = requests.get(
            f"{API}/holidays", headers=auth_headers(token), timeout=20
        )
        assert listing.status_code == 200, listing.text
        rows = listing.json()
        ids = [row["id"] for row in rows]
        assert ids.index(second["id"]) < ids.index(first["id"])
        assert all(row.get("tenant_id") == TENANT_ID for row in rows)

        update_payload = {
            "name": f"{PREFIX}_first_updated",
            "notes": "Updated QA notes",
            "dates": [future_iso(11)],
            "all_scope": False,
            "district_ids": [customer["district_id"]],
            "lsgd_ids": [],
            "zone_ids": [],
            "recurring": True,
        }
        updated = requests.put(
            f"{API}/holidays/{first['id']}",
            headers=auth_headers(token),
            json=update_payload,
            timeout=20,
        )
        assert updated.status_code == 200 and updated.json() == {"success": True}
        persisted = requests.get(
            f"{API}/holidays", headers=auth_headers(token), timeout=20
        ).json()
        fetched = next(row for row in persisted if row["id"] == first["id"])
        assert fetched["name"] == update_payload["name"]
        assert fetched["notes"] == update_payload["notes"]
        assert fetched["dates"] == update_payload["dates"]
        assert fetched["district_ids"] == update_payload["district_ids"]
        assert fetched["recurring"] is True

        wrong_put = requests.put(
            f"{API}/holidays/not-a-real-id",
            headers=auth_headers(token),
            json=update_payload,
            timeout=20,
        )
        wrong_delete = requests.delete(
            f"{API}/holidays/not-a-real-id", headers=auth_headers(token), timeout=20
        )
        assert wrong_put.status_code == 404, wrong_put.text
        assert wrong_delete.status_code == 404, wrong_delete.text

        deleted = requests.delete(
            f"{API}/holidays/{first['id']}", headers=auth_headers(token), timeout=20
        )
        assert deleted.status_code == 200 and deleted.json() == {"success": True}
        after_delete = requests.get(
            f"{API}/holidays", headers=auth_headers(token), timeout=20
        ).json()
        assert first["id"] not in {row["id"] for row in after_delete}


class TestHolidayMatchingAndSuggestions:
    """Scope matrix, yearly recurrence, and customer/admin suggestion filtering."""

    def test_scope_matrix_and_recurring_helper(self, entities: dict):
        token = entities["admin_token"]
        customer = entities["customer"]
        cases = [
            ("zone", future_iso(14), {"zone_ids": [customer["zone_id"]]}),
            ("lsgd", future_iso(15), {"lsgd_ids": [customer["lsgd_id"]]}),
            ("district", future_iso(16), {"district_ids": [customer["district_id"]]}),
            ("all", future_iso(17), {"all_scope": True}),
        ]
        for label, target, scope in cases:
            create_holiday(token, name=f"{PREFIX}_{label}", dates=[target], **scope)

        outside = future_iso(18)
        create_holiday(
            token,
            name=f"{PREFIX}_outside",
            dates=[outside],
            zone_ids=["unrelated-zone"],
        )
        create_holiday(
            token,
            name=f"{PREFIX}_recurring",
            dates=["2026-01-26"],
            all_scope=True,
            recurring=True,
        )

        from master_routes import is_customer_holiday

        async def run_matrix():
            results = []
            for _, target, _ in cases:
                results.append(
                    await is_customer_holiday(TENANT_ID, customer["id"], target)
                )
            outside_result = await is_customer_holiday(
                TENANT_ID, customer["id"], outside
            )
            recurring_result = await is_customer_holiday(
                TENANT_ID, customer["id"], "2027-01-26"
            )
            missing_result = await is_customer_holiday(
                TENANT_ID, "missing-customer", future_iso(14)
            )
            return results, outside_result, recurring_result, missing_result

        matched, outside_result, recurring_result, missing_result = asyncio.run(run_matrix())
        assert matched == [True, True, True, True]
        assert outside_result is False
        assert recurring_result is True
        assert missing_result is False

    def test_next_dates_and_autofill_surface_but_omit_holiday(self, entities: dict):
        target = future_iso(4)
        create_holiday(
            entities["admin_token"],
            name=f"{PREFIX}_suggestion_filter",
            dates=[target],
            zone_ids=[entities["customer"]["zone_id"]],
        )

        me_response = requests.get(
            f"{API}/me/next-collection-dates",
            headers=auth_headers(entities["customer_token"]),
            timeout=20,
        )
        assert me_response.status_code == 200, me_response.text
        me_data = me_response.json()
        assert isinstance(me_data["dates"], list) and len(me_data["dates"]) == 5
        assert target in me_data["holidays"]
        assert target not in me_data["dates"]

        autofill = requests.get(
            f"{API}/service-requests-autofill/{entities['customer']['id']}",
            headers=auth_headers(entities["admin_token"]),
            timeout=20,
        )
        assert autofill.status_code == 200, autofill.text
        auto_data = autofill.json()
        assert target in auto_data["holidays"]
        assert target not in auto_data["next_5_dates"]
        assert auto_data["next_collection_date"] == auto_data["next_5_dates"][0]


class TestHolidayServiceRequestGuards:
    """Customer rejection, staff rejection, privileged override, and role enforcement."""

    def test_customer_and_admin_block_with_admin_override_only(self, entities: dict):
        target = future_iso(6)
        create_holiday(
            entities["admin_token"],
            name=f"{PREFIX}_sr_guard",
            dates=[target],
            all_scope=True,
        )
        base_payload = {
            "customer_id": entities["customer"]["id"],
            "service_category": "TEST_holiday_pickup",
            "service_category_type": "home_service",
            "waste_category": None,
            "preferred_date": target,
            "preferred_slot": "06:00-10:00",
            "priority": "NORMAL",
            "package_id": entities["package"]["id"],
            "description": "TEST holiday guard",
            "photos": [],
            "estimated_weight_kg": 1.0,
            "extra_charge_ids": [],
            "source": "admin",
        }
        customer_payload = {
            key: value for key, value in base_payload.items()
            if key not in {"customer_id", "extra_charge_ids", "source", "override_date"}
        }
        customer_payload["address"] = entities["customer"]["address"]
        customer_blocked = requests.post(
            f"{API}/me/service-requests",
            headers=auth_headers(entities["customer_token"]),
            json=customer_payload,
            timeout=20,
        )
        assert customer_blocked.status_code == 400, customer_blocked.text
        assert "holiday" in customer_blocked.json()["detail"].lower()
        assert target in customer_blocked.json()["detail"]

        admin_blocked = requests.post(
            f"{API}/service-requests",
            headers=auth_headers(entities["admin_token"]),
            json={**base_payload, "override_date": False},
            timeout=20,
        )
        assert admin_blocked.status_code == 400, admin_blocked.text
        assert "holiday" in admin_blocked.json()["detail"].lower()

        manager_blocked = requests.post(
            f"{API}/service-requests",
            headers=auth_headers(entities["manager_token"]),
            json={**base_payload, "override_date": True},
            timeout=20,
        )
        assert manager_blocked.status_code == 400, manager_blocked.text
        assert "holiday" in manager_blocked.json()["detail"].lower()

        overridden = requests.post(
            f"{API}/service-requests",
            headers=auth_headers(entities["admin_token"]),
            json={**base_payload, "override_date": True},
            timeout=20,
        )
        assert overridden.status_code == 200, overridden.text
        created = overridden.json()
        CREATED_SR_IDS.append(created["id"])
        assert created["preferred_date"] == target
        persisted = DB.service_requests.find_one(
            {"id": created["id"], "tenant_id": TENANT_ID}, {"_id": 0}
        )
        assert persisted and persisted["preferred_date"] == target


class TestRouteHolidayRegression:
    """Route creation must not include a customer on a scoped no-service date."""

    def test_route_job_skips_or_rejects_holiday_customer(self, entities: dict):
        target = future_iso(20)
        create_holiday(
            entities["admin_token"],
            name=f"{PREFIX}_route_guard",
            dates=[target],
            zone_ids=[entities["customer"]["zone_id"]],
        )
        payload = {
            "name": f"{PREFIX} route",
            "scheduled_date": target,
            "filters": {
                "lsgd_id": entities["customer"]["lsgd_id"],
                "zone_ids": [entities["customer"]["zone_id"]],
                "ward_ids": [],
                "vehicle_access": "any",
                "limit": 25,
            },
            "start": {"lat": 10.01, "lng": 76.01, "label": "TEST depot"},
            "end": {"lat": 10.01, "lng": 76.01, "label": "TEST depot"},
            "engine": "haversine",
            "customer_ids": [entities["customer"]["id"]],
        }
        response = requests.post(
            f"{API}/routes/jobs",
            headers=auth_headers(entities["admin_token"]),
            json=payload,
            timeout=20,
        )
        if response.status_code == 200:
            created = response.json()
            CREATED_ROUTE_IDS.append(created["id"])
            assert entities["customer"]["id"] not in {
                stop["customer_id"] for stop in created.get("stops", [])
            }, response.text
        else:
            assert response.status_code in (400, 409), response.text
            assert "holiday" in response.json().get("detail", "").lower()
