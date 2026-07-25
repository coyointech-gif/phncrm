"""Focused bug verification for iter 71 backend follow-ups.

Checks:
- Route jobs skip customers whose scoped holiday matches scheduled_date and
  reject an all-holiday customer list.
- Holiday POST/PUT reject impossible calendar dates, while leap-day remains valid.
- Route jobs with no matching holidays return all requested customers and an
  empty skipped_holiday_customer_ids list.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone, date
from pathlib import Path

import jwt as pyjwt
import pytest
import requests
from pymongo import MongoClient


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
PREFIX = f"BUGVERIFY_ITER71_{uuid.uuid4().hex[:8]}"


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


def create_customer(suffix: str, zone_suffix: str, lat: float, lng: float) -> dict:
    return {
        "id": f"{PREFIX}-customer-{suffix}",
        "tenant_id": TENANT_ID,
        "name": f"{PREFIX} Customer {suffix}",
        "phone": f"79{uuid.uuid4().hex[:8]}",
        "customer_code": f"BV{suffix.upper()}{uuid.uuid4().hex[:4].upper()}",
        "status": "active",
        "district_id": f"{PREFIX}-district-{zone_suffix}",
        "lsgd_id": f"{PREFIX}-lsgd-{zone_suffix}",
        "ward_id": f"{PREFIX}-ward-{zone_suffix}",
        "zone_id": f"{PREFIX}-zone-{zone_suffix}",
        "address": f"{PREFIX} address {suffix}",
        "latitude": lat,
        "longitude": lng,
        "vehicle_access": True,
        "vehicle_type": "any",
        "service_frequency": "weekly",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


def route_payload(name: str, scheduled_date: str, customer_ids: list[str], lsgd_id: str, zone_id: str) -> dict:
    return {
        "name": name,
        "scheduled_date": scheduled_date,
        "filters": {
            "lsgd_id": lsgd_id,
            "zone_ids": [zone_id],
            "ward_ids": [],
            "vehicle_access": "any",
            "limit": 25,
        },
        "start": {"lat": 10.01, "lng": 76.01, "label": "BUGVERIFY depot"},
        "end": {"lat": 10.01, "lng": 76.01, "label": "BUGVERIFY depot"},
        "engine": "haversine",
        "customer_ids": customer_ids,
    }


def create_holiday(token: str, payload: dict) -> dict:
    response = requests.post(f"{API}/holidays", headers=auth_headers(token), json=payload, timeout=20)
    assert response.status_code == 200, response.text
    return response.json()


def matching_holiday_for_customer(iso_date: str, holiday: dict, customer: dict) -> bool:
    dates = holiday.get("dates") or []
    date_match = iso_date in dates or (
        holiday.get("recurring") and len(iso_date) == 10 and any(len(d) == 10 and d[5:] == iso_date[5:] for d in dates)
    )
    if not date_match:
        return False
    return bool(
        holiday.get("all_scope")
        or customer.get("district_id") in (holiday.get("district_ids") or [])
        or customer.get("lsgd_id") in (holiday.get("lsgd_ids") or [])
        or customer.get("zone_id") in (holiday.get("zone_ids") or [])
    )


def find_non_holiday_date(customers: list[dict]) -> str:
    holidays = DB.schedule_holidays.find({"tenant_id": TENANT_ID}, {"_id": 0})
    holiday_rows = list(holidays)
    start = date(2031, 1, 2)
    for offset in range(0, 365 * 3):
        candidate = (start + timedelta(days=offset)).isoformat()
        if not any(matching_holiday_for_customer(candidate, h, c) for h in holiday_rows for c in customers):
            return candidate
    pytest.fail("Could not find a future date without a matching holiday for isolated test customers")


@pytest.fixture(scope="module")
def context() -> dict:
    admin = DB.users.find_one(
        {"tenant_id": TENANT_ID, "role": {"$in": ["admin", "superadmin"]}}, {"_id": 0}
    )
    assert admin, "Required admin/superadmin fixture missing"
    token = mint_access_token(admin)
    holiday_customer = create_customer("holiday", "holiday", 10.10, 76.10)
    open_customer = create_customer("open", "open", 10.20, 76.20)
    DB.customers.insert_many([holiday_customer, open_customer])
    created_holiday_ids: list[str] = []
    created_route_ids: list[str] = []

    ctx = {
        "admin": admin,
        "token": token,
        "holiday_customer": holiday_customer,
        "open_customer": open_customer,
        "created_holiday_ids": created_holiday_ids,
        "created_route_ids": created_route_ids,
    }
    yield ctx

    DB.route_jobs.delete_many({"id": {"$in": created_route_ids}, "tenant_id": TENANT_ID})
    DB.tasks.delete_many({"route_id": {"$in": created_route_ids}, "tenant_id": TENANT_ID})
    DB.schedule_holidays.delete_many(
        {"tenant_id": TENANT_ID, "$or": [{"id": {"$in": created_holiday_ids}}, {"name": {"$regex": f"^{PREFIX}"}}]}
    )
    DB.customers.delete_many({"tenant_id": TENANT_ID, "id": {"$in": [holiday_customer["id"], open_customer["id"]]}})
    DB.audit_logs.delete_many({"tenant_id": TENANT_ID, "target": {"$in": created_holiday_ids + created_route_ids}})


def test_route_job_skips_scoped_holiday_customer_and_persists_skipped_ids(context: dict):
    target = "2026-12-25"
    token = context["token"]
    holiday_customer = context["holiday_customer"]
    open_customer = context["open_customer"]
    holiday = create_holiday(
        token,
        {
            "name": f"{PREFIX}_route_zone_holiday",
            "dates": [target],
            "all_scope": False,
            "district_ids": [],
            "lsgd_ids": [],
            "zone_ids": [holiday_customer["zone_id"]],
            "recurring": False,
        },
    )
    context["created_holiday_ids"].append(holiday["id"])

    response = requests.post(
        f"{API}/routes/jobs",
        headers=auth_headers(token),
        json=route_payload(
            f"{PREFIX} mixed holiday route",
            target,
            [holiday_customer["id"], open_customer["id"]],
            holiday_customer["lsgd_id"],
            holiday_customer["zone_id"],
        ),
        timeout=20,
    )
    assert response.status_code == 200, response.text
    created = response.json()
    context["created_route_ids"].append(created["id"])

    stop_ids = [stop["customer_id"] for stop in created["stops"]]
    assert stop_ids == [open_customer["id"]]
    assert created["stop_count"] == 1
    assert created.get("skipped_holiday_customer_ids") == [holiday_customer["id"]]

    persisted = DB.route_jobs.find_one({"id": created["id"], "tenant_id": TENANT_ID}, {"_id": 0})
    assert persisted["skipped_holiday_customer_ids"] == [holiday_customer["id"]]
    assert [stop["customer_id"] for stop in persisted["stops"]] == [open_customer["id"]]


def test_route_job_rejects_when_all_selected_customers_are_holiday_scoped(context: dict):
    target = "2026-12-25"
    token = context["token"]
    holiday_customer = context["holiday_customer"]
    response = requests.post(
        f"{API}/routes/jobs",
        headers=auth_headers(token),
        json=route_payload(
            f"{PREFIX} all holiday route",
            target,
            [holiday_customer["id"]],
            holiday_customer["lsgd_id"],
            holiday_customer["zone_id"],
        ),
        timeout=20,
    )
    assert response.status_code == 400, response.text
    detail = response.json().get("detail", "")
    assert target in detail
    assert "holiday" in detail.lower()


@pytest.mark.parametrize("bad_date", ["2026-99-99", "2026-13-01", "2026-02-30"])
def test_post_holidays_rejects_impossible_calendar_dates_without_persisting(context: dict, bad_date: str):
    name = f"{PREFIX}_invalid_{bad_date}"
    response = requests.post(
        f"{API}/holidays",
        headers=auth_headers(context["token"]),
        json={"name": name, "dates": [bad_date], "all_scope": True},
        timeout=20,
    )
    assert response.status_code == 400, response.text
    assert "invalid calendar date" in response.json().get("detail", "").lower()
    assert DB.schedule_holidays.count_documents({"tenant_id": TENANT_ID, "name": name}) == 0


def test_put_holidays_rejects_impossible_calendar_date_and_preserves_existing_row(context: dict):
    token = context["token"]
    valid = create_holiday(
        token,
        {"name": f"{PREFIX}_valid_for_put", "dates": ["2028-02-29"], "all_scope": True, "recurring": False},
    )
    context["created_holiday_ids"].append(valid["id"])
    response = requests.put(
        f"{API}/holidays/{valid['id']}",
        headers=auth_headers(token),
        json={"name": f"{PREFIX}_put_invalid", "dates": ["2026-02-30"], "all_scope": True},
        timeout=20,
    )
    assert response.status_code == 400, response.text
    assert "invalid calendar date" in response.json().get("detail", "").lower()
    persisted = DB.schedule_holidays.find_one({"id": valid["id"], "tenant_id": TENANT_ID}, {"_id": 0})
    assert persisted["name"] == valid["name"]
    assert persisted["dates"] == ["2028-02-29"]


def test_valid_leap_day_all_scope_holiday_is_still_accepted(context: dict):
    holiday = create_holiday(
        context["token"],
        {"name": f"{PREFIX}_leap_day", "dates": ["2028-02-29"], "all_scope": True, "recurring": False},
    )
    context["created_holiday_ids"].append(holiday["id"])
    assert holiday["dates"] == ["2028-02-29"]
    assert holiday["all_scope"] is True


def test_route_job_with_no_matching_holidays_keeps_all_customers_and_empty_skipped_list(context: dict):
    token = context["token"]
    holiday_customer = context["holiday_customer"]
    open_customer = context["open_customer"]
    safe_date = find_non_holiday_date([holiday_customer, open_customer])
    response = requests.post(
        f"{API}/routes/jobs",
        headers=auth_headers(token),
        json=route_payload(
            f"{PREFIX} no holiday route",
            safe_date,
            [holiday_customer["id"], open_customer["id"]],
            holiday_customer["lsgd_id"],
            holiday_customer["zone_id"],
        ),
        timeout=20,
    )
    assert response.status_code == 200, response.text
    created = response.json()
    context["created_route_ids"].append(created["id"])
    assert created.get("skipped_holiday_customer_ids") == []
    assert created["stop_count"] == 2
    assert {stop["customer_id"] for stop in created["stops"]} == {holiday_customer["id"], open_customer["id"]}