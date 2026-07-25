"""Iter 69 — Special Health Zones CRUD, matching, annotations, and shared views."""
from __future__ import annotations

import asyncio
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import bcrypt
import jwt as pyjwt
import pytest
import requests
from motor.motor_asyncio import AsyncIOMotorClient

# Environment bootstrap for public preview URL and protected DB configuration.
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
JWT_SECRET = os.environ["JWT_SECRET"]
ADMIN_EMAIL = os.environ["ADMIN_EMAIL"]
ADMIN_PASSWORD = os.environ["ADMIN_PASSWORD"]
TEST_OTP = "12345678"

CREATED_DATE_IDS: list[str] = []
CREATED_ZONE_IDS: list[str] = []


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


async def patch_login_otp(challenge_id: str) -> None:
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    database = client[os.environ["DB_NAME"]]
    await database.login_otps.update_one(
        {"id": challenge_id},
        {"$set": {
            "otp_hash": bcrypt.hashpw(TEST_OTP.encode(), bcrypt.gensalt()).decode(),
            "attempts": 0,
            "consumed": False,
        }},
    )
    client.close()


def login_admin() -> str:
    response = requests.post(
        f"{API}/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
        timeout=20,
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    if payload.get("requires_otp"):
        asyncio.run(patch_login_otp(payload["challenge_id"]))
        response = requests.post(
            f"{API}/auth/login/verify-otp",
            json={"challenge_id": payload["challenge_id"], "otp": TEST_OTP},
            timeout=20,
        )
        assert response.status_code == 200, response.text
        payload = response.json()
    assert isinstance(payload.get("access_token"), str) and payload["access_token"]
    return payload["access_token"]


async def fetch_customer_and_staff() -> tuple[dict | None, dict | None]:
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    database = client[os.environ["DB_NAME"]]
    customer = await database.customers.find_one(
        {
            "tenant_id": TENANT_ID,
            "status": {"$in": ["active", "approved"]},
            "zone_id": {"$nin": [None, ""]},
            "district_id": {"$nin": [None, ""]},
        },
        {"_id": 0, "id": 1, "phone": 1, "zone_id": 1, "district_id": 1},
    )
    staff = await database.field_staff.find_one(
        {"tenant_id": TENANT_ID},
        {"_id": 0, "id": 1, "phone": 1},
    )
    client.close()
    return customer, staff


def mint_customer_token(customer: dict) -> str:
    return pyjwt.encode(
        {
            "sub": customer["id"],
            "phone": customer.get("phone") or "",
            "tenant_id": TENANT_ID,
            "type": "customer",
            "exp": datetime.now(timezone.utc) + timedelta(days=1),
        },
        JWT_SECRET,
        algorithm="HS256",
    )


def mint_staff_token(staff: dict) -> str:
    return pyjwt.encode(
        {
            "sub": staff["id"],
            "phone": staff.get("phone") or "0000000000",
            "tenant_id": TENANT_ID,
            "device_id": "",
            "type": "staff",
            "exp": datetime.now(timezone.utc) + timedelta(days=1),
        },
        JWT_SECRET,
        algorithm="HS256",
    )


def future_date(days: int) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


@pytest.fixture(scope="module")
def admin_token() -> str:
    return login_admin()


@pytest.fixture(scope="module")
def sample_entities() -> tuple[dict, dict | None]:
    customer, staff = asyncio.run(fetch_customer_and_staff())
    if not customer:
        pytest.skip("No active customer with district_id and zone_id is available")
    return customer, staff


@pytest.fixture(scope="module")
def special_groups(admin_token: str, sample_entities: tuple[dict, dict | None]) -> tuple[dict, dict]:
    customer, _ = sample_entities
    first_response = requests.post(
        f"{API}/special-health-zones",
        headers=auth_headers(admin_token),
        json={
            "name": "TEST_SZ_North_Belt",
            "notes": "Initial QA notes",
            "zone_ids": [customer["zone_id"]],
        },
        timeout=15,
    )
    assert first_response.status_code == 200, first_response.text
    first = first_response.json()
    CREATED_ZONE_IDS.append(first["id"])

    time.sleep(0.02)
    second_response = requests.post(
        f"{API}/special-health-zones",
        headers=auth_headers(admin_token),
        json={
            "name": "TEST_SZ_Second_Group",
            "notes": "Newest group",
            "zone_ids": [customer["zone_id"]],
        },
        timeout=15,
    )
    assert second_response.status_code == 200, second_response.text
    second = second_response.json()
    CREATED_ZONE_IDS.append(second["id"])
    return first, second


class TestSpecialHealthZoneCRUD:
    """Special-health-zone API validation, persistence, ordering, update and errors."""

    def test_create_rejects_empty_zone_ids(self, admin_token: str):
        response = requests.post(
            f"{API}/special-health-zones",
            headers=auth_headers(admin_token),
            json={"name": "TEST_SZ_Empty", "notes": "", "zone_ids": []},
            timeout=15,
        )
        assert response.status_code == 400, response.text
        assert "health zone" in response.json()["detail"].lower()

    def test_list_is_newest_first_and_tenant_rows_have_expected_shape(
        self, admin_token: str, special_groups: tuple[dict, dict]
    ):
        first, second = special_groups
        response = requests.get(
            f"{API}/special-health-zones",
            headers=auth_headers(admin_token),
            timeout=15,
        )
        assert response.status_code == 200, response.text
        rows = response.json()
        ids = [row["id"] for row in rows]
        assert ids.index(second["id"]) < ids.index(first["id"])
        fetched = next(row for row in rows if row["id"] == first["id"])
        assert fetched["name"] == "TEST_SZ_North_Belt"
        assert fetched["notes"] == "Initial QA notes"
        assert isinstance(fetched["zone_ids"], list)
        assert "_id" not in fetched

    def test_update_persists_and_wrong_ids_return_404(
        self, admin_token: str, special_groups: tuple[dict, dict], sample_entities
    ):
        first, _ = special_groups
        customer, _ = sample_entities
        update_payload = {
            "name": "TEST_SZ_North_Belt_Updated",
            "notes": "Updated QA notes",
            "zone_ids": [customer["zone_id"]],
        }
        response = requests.put(
            f"{API}/special-health-zones/{first['id']}",
            headers=auth_headers(admin_token),
            json=update_payload,
            timeout=15,
        )
        assert response.status_code == 200, response.text
        assert response.json() == {"success": True}

        listing = requests.get(
            f"{API}/special-health-zones",
            headers=auth_headers(admin_token),
            timeout=15,
        ).json()
        fetched = next(row for row in listing if row["id"] == first["id"])
        assert fetched["name"] == update_payload["name"]
        assert fetched["notes"] == update_payload["notes"]
        assert fetched["zone_ids"] == update_payload["zone_ids"]

        wrong_put = requests.put(
            f"{API}/special-health-zones/not-a-real-id",
            headers=auth_headers(admin_token),
            json=update_payload,
            timeout=15,
        )
        assert wrong_put.status_code == 404, wrong_put.text
        wrong_delete = requests.delete(
            f"{API}/special-health-zones/not-a-real-id",
            headers=auth_headers(admin_token),
            timeout=15,
        )
        assert wrong_delete.status_code == 404, wrong_delete.text


class TestSpecialZoneDateMatching:
    """Special-zone-only targeting, AND semantics, annotations, and delete guard."""

    def test_special_zone_only_rule_creates_matches_and_blocks_group_delete(
        self, admin_token: str, special_groups: tuple[dict, dict], sample_entities
    ):
        first, _ = special_groups
        customer, _ = sample_entities
        response = requests.post(
            f"{API}/special-collection-dates",
            headers=auth_headers(admin_token),
            json={
                "title": "TEST_SCD_Special_Only",
                "notes": "Matched through named special zone",
                "special_zone_ids": [first["id"]],
                "dates": [future_date(5)],
                "is_active": True,
            },
            timeout=15,
        )
        assert response.status_code == 200, response.text
        rule = response.json()
        CREATED_DATE_IDS.append(rule["id"])
        assert rule["special_zone_ids"] == [first["id"]]
        assert rule["district_ids"] == [] and rule["lsgd_ids"] == [] and rule["zone_ids"] == []

        customer_dates = requests.get(
            f"{API}/customers/{customer['id']}/special-collection-dates",
            headers=auth_headers(admin_token),
            timeout=15,
        )
        assert customer_dates.status_code == 200, customer_dates.text
        matched = next(row for row in customer_dates.json()["rules"] if row["id"] == rule["id"])
        assert matched["special_zones"] == [
            {"id": first["id"], "name": "TEST_SZ_North_Belt_Updated"}
        ]

        guarded_delete = requests.delete(
            f"{API}/special-health-zones/{first['id']}",
            headers=auth_headers(admin_token),
            timeout=15,
        )
        assert guarded_delete.status_code == 409, guarded_delete.text
        assert "used by" in guarded_delete.json()["detail"].lower()

    def test_customer_membership_endpoint_returns_name_and_notes(
        self, admin_token: str, special_groups: tuple[dict, dict], sample_entities
    ):
        first, second = special_groups
        customer, _ = sample_entities
        response = requests.get(
            f"{API}/customers/{customer['id']}/special-zones",
            headers=auth_headers(admin_token),
            timeout=15,
        )
        assert response.status_code == 200, response.text
        zones = response.json()["zones"]
        by_id = {row["id"]: row for row in zones}
        assert by_id[first["id"]]["name"] == "TEST_SZ_North_Belt_Updated"
        assert by_id[first["id"]]["notes"] == "Updated QA notes"
        assert by_id[second["id"]]["name"] == "TEST_SZ_Second_Group"

    def test_and_across_district_and_special_zone_and_empty_annotation_for_raw_rule(
        self, admin_token: str, special_groups: tuple[dict, dict], sample_entities
    ):
        first, _ = special_groups
        customer, _ = sample_entities
        match_payload = {
            "title": "TEST_SCD_AND_Match",
            "district_ids": [customer["district_id"]],
            "special_zone_ids": [first["id"]],
            "dates": [future_date(6)],
            "is_active": True,
        }
        nonmatch_payload = {
            **match_payload,
            "title": "TEST_SCD_AND_NoMatch",
            "district_ids": ["TEST_NONMATCH_DISTRICT"],
        }
        raw_payload = {
            "title": "TEST_SCD_Raw_Zone",
            "zone_ids": [customer["zone_id"]],
            "dates": [future_date(7)],
            "is_active": True,
        }
        created = []
        for payload in (match_payload, nonmatch_payload, raw_payload):
            response = requests.post(
                f"{API}/special-collection-dates",
                headers=auth_headers(admin_token),
                json=payload,
                timeout=15,
            )
            assert response.status_code == 200, response.text
            created.append(response.json())
            CREATED_DATE_IDS.append(response.json()["id"])

        response = requests.get(
            f"{API}/customers/{customer['id']}/special-collection-dates",
            headers=auth_headers(admin_token),
            timeout=15,
        )
        assert response.status_code == 200, response.text
        rules = {row["id"]: row for row in response.json()["rules"]}
        assert created[0]["id"] in rules
        assert created[1]["id"] not in rules
        assert rules[created[0]["id"]]["special_zones"][0]["name"] == "TEST_SZ_North_Belt_Updated"
        assert rules[created[2]["id"]]["special_zones"] == []

    def test_shared_me_and_staff_endpoints_include_special_zone_metadata(
        self, admin_token: str, special_groups: tuple[dict, dict], sample_entities
    ):
        first, _ = special_groups
        customer, staff = sample_entities
        # Reuse the special-only rule created by this module.
        office = requests.get(
            f"{API}/customers/{customer['id']}/special-collection-dates",
            headers=auth_headers(admin_token),
            timeout=15,
        ).json()["rules"]
        target = next(row for row in office if row["special_zones"] and row["special_zones"][0]["id"] == first["id"])

        customer_token = mint_customer_token(customer)
        me_response = requests.get(
            f"{API}/me/special-collection-dates",
            headers={"Authorization": f"Bearer {customer_token}"},
            timeout=15,
        )
        assert me_response.status_code == 200, me_response.text
        me_rule = next(row for row in me_response.json()["rules"] if row["id"] == target["id"])
        assert me_rule["special_zones"][0]["name"] == "TEST_SZ_North_Belt_Updated"

        if not staff:
            pytest.skip("No field staff fixture is available")
        staff_token = mint_staff_token(staff)
        staff_response = requests.get(
            f"{API}/staff-app/customers/{customer['id']}/special-collection-dates",
            headers={"Authorization": f"Bearer {staff_token}"},
            timeout=15,
        )
        assert staff_response.status_code == 200, staff_response.text
        staff_rule = next(row for row in staff_response.json()["rules"] if row["id"] == target["id"])
        assert staff_rule["special_zones"][0]["name"] == "TEST_SZ_North_Belt_Updated"


class TestRegressionCatalogAndHelper:
    """Regression for role catalog and explicit zone-axis union semantics."""

    def test_matches_customer_unions_raw_and_named_zones(self):
        from master_routes import _matches_customer

        rule = {
            "district_ids": [],
            "lsgd_ids": [],
            "zone_ids": ["raw-zone"],
            "special_zone_ids": ["special-group"],
        }
        special_map = {"special-group": ["named-zone-a", "named-zone-b"]}
        assert _matches_customer(rule, {"zone_id": "raw-zone"}, special_map) is True
        assert _matches_customer(rule, {"zone_id": "named-zone-b"}, special_map) is True
        assert _matches_customer(rule, {"zone_id": "outside-zone"}, special_map) is False

    def test_modules_catalog_still_exposes_special_dates(self, admin_token: str):
        response = requests.get(
            f"{API}/modules-catalog", headers=auth_headers(admin_token), timeout=15
        )
        assert response.status_code == 200, response.text
        keys = {
            sub.get("key")
            for module in response.json().get("modules", [])
            for sub in module.get("submodules", [])
        }
        assert "master.special_dates" in keys


@pytest.fixture(scope="module", autouse=True)
def cleanup_created_rows(admin_token: str):
    """Delete dates before groups so the reference guard remains meaningful."""
    yield
    for rule_id in reversed(CREATED_DATE_IDS):
        requests.delete(
            f"{API}/special-collection-dates/{rule_id}",
            headers=auth_headers(admin_token),
            timeout=15,
        )
    for group_id in reversed(CREATED_ZONE_IDS):
        requests.delete(
            f"{API}/special-health-zones/{group_id}",
            headers=auth_headers(admin_token),
            timeout=15,
        )
