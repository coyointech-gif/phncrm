"""Iter 70 — customer Special Collection Dates surface API and regressions."""
from __future__ import annotations

import asyncio
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import bcrypt
import jwt as pyjwt
import pytest
import requests
from motor.motor_asyncio import AsyncIOMotorClient

# Load public preview URL and protected backend configuration.
for env_path in ("/app/backend/.env", "/app/frontend/.env"):
    for line in Path(env_path).read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
TENANT_ID = os.environ["DEFAULT_TENANT_ID"]
JWT_SECRET = os.environ["JWT_SECRET"]
TEST_OTP = "12345678"
CREATED_RULE_IDS: list[str] = []
CREATED_GROUP_IDS: list[str] = []


def headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


async def _patch_admin_otp(challenge_id: str) -> None:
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


def _login_superadmin() -> str:
    response = requests.post(
        f"{API}/auth/login",
        json={
            "email": os.environ["SUPERADMIN_EMAIL"],
            "password": os.environ["SUPERADMIN_PASSWORD"],
        },
        timeout=20,
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    if payload.get("requires_otp"):
        asyncio.run(_patch_admin_otp(payload["challenge_id"]))
        response = requests.post(
            f"{API}/auth/login/verify-otp",
            json={"challenge_id": payload["challenge_id"], "otp": TEST_OTP},
            timeout=20,
        )
        assert response.status_code == 200, response.text
        payload = response.json()
    assert isinstance(payload.get("access_token"), str) and payload["access_token"]
    return payload["access_token"]


async def _fetch_customer() -> dict | None:
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    database = client[os.environ["DB_NAME"]]
    projection = {
        "_id": 0,
        "id": 1,
        "phone": 1,
        "zone_id": 1,
        "district_id": 1,
        "lsgd_id": 1,
        "status": 1,
    }
    preferred = await database.customers.find_one(
        {
            "id": "8769131f-db26-4a8c-b8e3-564634ef5e17",
            "tenant_id": TENANT_ID,
            "status": {"$in": ["active", "approved"]},
            "zone_id": {"$nin": [None, ""]},
            "district_id": {"$nin": [None, ""]},
        },
        projection,
    )
    customer = preferred or await database.customers.find_one(
        {
            "tenant_id": TENANT_ID,
            "status": {"$in": ["active", "approved"]},
            "zone_id": {"$nin": [None, ""]},
            "district_id": {"$nin": [None, ""]},
        },
        projection,
    )
    client.close()
    return customer


def _mint_customer_token(customer: dict) -> str:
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


def future(days: int) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


@pytest.fixture(scope="module")
def admin_token() -> str:
    return _login_superadmin()


@pytest.fixture(scope="module")
def customer() -> dict:
    row = asyncio.run(_fetch_customer())
    if not row:
        pytest.skip("No active customer with zone_id and district_id exists")
    return row


@pytest.fixture(scope="module")
def customer_token(customer: dict) -> str:
    return _mint_customer_token(customer)


@pytest.fixture(scope="module")
def special_date_fixtures(admin_token: str, customer: dict) -> dict:
    group_response = requests.post(
        f"{API}/special-health-zones",
        headers=headers(admin_token),
        json={
            "name": "TEST_ITER70_Special_Health_Zone",
            "notes": "Iter 70 customer wizard fixture",
            "zone_ids": [customer["zone_id"]],
        },
        timeout=15,
    )
    assert group_response.status_code == 200, group_response.text
    group = group_response.json()
    CREATED_GROUP_IDS.append(group["id"])

    multi_dates = [future(3), future(10), future(17)]
    multi_response = requests.post(
        f"{API}/special-collection-dates",
        headers=headers(admin_token),
        json={
            "title": "TEST_ITER70 Multi Date Drive",
            "notes": "Choose any offered day",
            "special_zone_ids": [group["id"]],
            "dates": multi_dates,
            "is_active": True,
        },
        timeout=15,
    )
    assert multi_response.status_code == 200, multi_response.text
    multi = multi_response.json()
    CREATED_RULE_IDS.append(multi["id"])

    single_date = future(2)
    single_response = requests.post(
        f"{API}/special-collection-dates",
        headers=headers(admin_token),
        json={
            "title": "TEST_ITER70 District Single Date",
            "notes": "District-only collection",
            "district_ids": [customer["district_id"]],
            "dates": [single_date],
            "is_active": True,
        },
        timeout=15,
    )
    assert single_response.status_code == 200, single_response.text
    single = single_response.json()
    CREATED_RULE_IDS.append(single["id"])
    return {
        "group": group,
        "multi": multi,
        "multi_dates": multi_dates,
        "single": single,
        "single_date": single_date,
    }


class TestMeSpecialCollectionDates:
    """Customer endpoint authentication, response contract, matching and regressions."""

    def test_requires_customer_authentication(self):
        response = requests.get(f"{API}/me/special-collection-dates", timeout=15)
        assert response.status_code == 401, response.text
        assert response.json()["detail"] == "Not authenticated"

    def test_returns_zone_group_and_district_rules_with_exact_shape(
        self,
        customer_token: str,
        special_date_fixtures: dict,
    ):
        response = requests.get(
            f"{API}/me/special-collection-dates",
            headers=headers(customer_token),
            timeout=15,
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        assert isinstance(payload, dict) and isinstance(payload.get("rules"), list)
        by_id = {rule["id"]: rule for rule in payload["rules"]}

        multi = by_id[special_date_fixtures["multi"]["id"]]
        assert set(multi) == {"id", "title", "notes", "dates", "special_zones"}
        assert multi["title"] == "TEST_ITER70 Multi Date Drive"
        assert multi["notes"] == "Choose any offered day"
        assert multi["dates"] == special_date_fixtures["multi_dates"]
        assert len(multi["dates"]) == 3
        assert multi["special_zones"] == [{
            "id": special_date_fixtures["group"]["id"],
            "name": "TEST_ITER70_Special_Health_Zone",
        }]

        single = by_id[special_date_fixtures["single"]["id"]]
        assert set(single) == {"id", "title", "notes", "dates", "special_zones"}
        assert single["dates"] == [special_date_fixtures["single_date"]]
        assert single["special_zones"] == []
        assert payload["rules"].index(single) < payload["rules"].index(multi)

    def test_next_collection_dates_contract_is_unaffected(self, customer_token: str):
        response = requests.get(
            f"{API}/me/next-collection-dates",
            headers=headers(customer_token),
            timeout=15,
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        assert isinstance(payload, dict)
        assert isinstance(payload.get("dates"), list)
        assert all(isinstance(value, str) for value in payload["dates"])


@pytest.fixture(scope="module", autouse=True)
def cleanup(admin_token: str):
    """Delete collection dates before the referenced special health zone."""
    yield
    for rule_id in reversed(CREATED_RULE_IDS):
        response = requests.delete(
            f"{API}/special-collection-dates/{rule_id}",
            headers=headers(admin_token),
            timeout=15,
        )
        assert response.status_code in (200, 404), response.text
    for group_id in reversed(CREATED_GROUP_IDS):
        response = requests.delete(
            f"{API}/special-health-zones/{group_id}",
            headers=headers(admin_token),
            timeout=15,
        )
        assert response.status_code in (200, 404), response.text
