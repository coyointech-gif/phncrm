"""Iter 45 backend regression: /staff-app/tasks/{tid}/collection-context

Validates the schema change:
  - included_types[] entries no longer contain allowed_quantity_kg or excess_rate_per_kg
  - New top-level array category_allowances[] returned with per-category totals
  - For task 17fa39f8-... (RED STAR, D-BMW), exactly ONE D-BMW category_allowance
    with 5 kg / ₹50 excess, shared across 3 D-BMW waste types.
"""
import os
import asyncio
import pytest
import requests
from motor.motor_asyncio import AsyncIOMotorClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
STAFF_PHONE = "9447739059"
TASK_ID = "17fa39f8-3636-414b-8249-f44cc59695d8"
MONGO_URL = os.environ.get("MONGO_URL")
DB_NAME = os.environ.get("DB_NAME")


@pytest.fixture(scope="module")
def staff_token():
    # Reset device_id so login works headlessly
    async def reset_device():
        client = AsyncIOMotorClient(MONGO_URL)
        db = client[DB_NAME]
        await db.field_staff.update_one({"phone": STAFF_PHONE}, {"$set": {"device_id": None}})
        client.close()

    asyncio.get_event_loop().run_until_complete(reset_device())

    r = requests.post(f"{BASE_URL}/api/public/staff/login/otp", json={"phone": STAFF_PHONE})
    assert r.status_code == 200, r.text
    otp = r.json()["dev_otp"]
    r = requests.post(f"{BASE_URL}/api/public/staff/login/verify",
                      json={"phone": STAFF_PHONE, "otp": otp, "device_id": "iter45-test"})
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def ctx(staff_token):
    r = requests.get(f"{BASE_URL}/api/staff-app/tasks/{TASK_ID}/collection-context",
                     headers={"Authorization": f"Bearer {staff_token}"})
    assert r.status_code == 200, r.text
    return r.json()


def test_collection_context_has_category_allowances_key(ctx):
    assert "category_allowances" in ctx, "top-level `category_allowances` missing"
    assert isinstance(ctx["category_allowances"], list)


def test_included_types_no_longer_has_allowance_fields(ctx):
    included = ctx.get("included_types") or []
    assert len(included) > 0, "expected some included_types on RED STAR package"
    banned = {"allowed_quantity_kg", "excess_rate_per_kg"}
    for it in included:
        leaking = banned & set(it.keys())
        assert not leaking, f"included_types[] leaks banned per-item fields: {leaking} in {it}"


def test_category_allowance_matches_expected_dbmw(ctx):
    cas = ctx["category_allowances"]
    dbmw = [c for c in cas if c.get("category") == "D-BMW"]
    assert len(dbmw) == 1, f"expected exactly one D-BMW allowance, got {len(dbmw)}: {cas}"
    d = dbmw[0]
    assert d["allowed_quantity_kg"] == 5.0, d
    assert d["excess_rate_per_kg"] == 50.0, d
    assert "package_name_label" in d


def test_included_types_dbmw_count(ctx):
    dbmw_types = [it for it in ctx["included_types"] if it.get("category") == "D-BMW"]
    assert len(dbmw_types) >= 3, (
        f"expected >=3 D-BMW waste_types (Baby/Adult Diapers, Sanitary Pads), got {len(dbmw_types)}"
    )


def test_category_allowance_schema_fields(ctx):
    for ca in ctx["category_allowances"]:
        assert set(ca.keys()) >= {"category", "package_name_label",
                                    "allowed_quantity_kg", "excess_rate_per_kg"}
        assert isinstance(ca["allowed_quantity_kg"], (int, float))
        assert isinstance(ca["excess_rate_per_kg"], (int, float))
