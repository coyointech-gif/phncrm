"""Seed/cleanup iter70 customer wizard browser fixtures without app-code changes."""
from __future__ import annotations

import asyncio
import json
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import jwt
import requests
from motor.motor_asyncio import AsyncIOMotorClient

for env_path in ("/app/backend/.env", "/app/frontend/.env"):
    for line in Path(env_path).read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

OUT = Path("/app/test_reports/iter70_ui_seed.json")
TENANT_ID = os.environ["DEFAULT_TENANT_ID"]
API = f"{os.environ['REACT_APP_BACKEND_URL'].rstrip('/')}/api"


async def fetch_fixture(mode: str) -> dict:
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    database = client[os.environ["DB_NAME"]]
    if mode == "seed":
        projection = {
            "_id": 0, "id": 1, "name": 1, "phone": 1, "zone_id": 1,
            "district_id": 1, "lsgd_id": 1, "ward_id": 1, "address": 1,
            "package_id": 1,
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
        if not customer:
            raise RuntimeError("No suitable customer")
        package_query = {
            "tenant_id": TENANT_ID,
            "status": {"$ne": "inactive"},
            "$or": [
                {"service_category_type": "home_service"},
                {"service_category_type": {"$in": [None, ""]}},
                {"service_category_type": {"$exists": False}},
            ],
        }
        if customer.get("package_id"):
            package_query["id"] = customer["package_id"]
        package = await database.packages.find_one(package_query, {"_id": 0})
        if not package:
            raise RuntimeError("Customer has no available home-service package")
        categories = [
            item.get("category")
            for item in package.get("items", [])
            if item.get("kind") == "waste" and item.get("category")
        ]
        if not categories:
            raise RuntimeError("Available package has no waste category")
        result = {"customer": customer, "package": package, "category": categories[0]}
    else:
        result = {}
    client.close()
    return result


def minted_admin_token() -> str:
    async def user_id() -> str:
        client = AsyncIOMotorClient(os.environ["MONGO_URL"])
        database = client[os.environ["DB_NAME"]]
        user = await database.users.find_one(
            {"tenant_id": TENANT_ID, "email": os.environ["SUPERADMIN_EMAIL"]},
            {"_id": 0, "id": 1, "email": 1, "role": 1},
        )
        client.close()
        if not user:
            raise RuntimeError("Superadmin fixture missing")
        return jwt.encode(
            {
                "sub": user["id"], "email": user["email"], "role": user["role"],
                "tenant_id": TENANT_ID, "type": "access",
                "exp": datetime.now(timezone.utc) + timedelta(hours=2),
            },
            os.environ["JWT_SECRET"], algorithm="HS256",
        )

    return asyncio.run(user_id())


def customer_token(customer: dict) -> str:
    return jwt.encode(
        {
            "sub": customer["id"], "phone": customer.get("phone") or "",
            "tenant_id": TENANT_ID, "type": "customer",
            "exp": datetime.now(timezone.utc) + timedelta(hours=2),
        },
        os.environ["JWT_SECRET"], algorithm="HS256",
    )


def seed() -> None:
    fixture = asyncio.run(fetch_fixture("seed"))
    token = minted_admin_token()
    auth = {"Authorization": f"Bearer {token}"}
    customer = fixture["customer"]

    group_response = requests.post(
        f"{API}/special-health-zones",
        headers=auth,
        json={
            "name": "TEST_UI_ITER70 Purple Group",
            "notes": "UI group membership fixture",
            "zone_ids": [customer["zone_id"]],
        },
        timeout=15,
    )
    group_response.raise_for_status()
    group = group_response.json()

    multi_dates = [
        (date.today() + timedelta(days=3)).isoformat(),
        (date.today() + timedelta(days=10)).isoformat(),
        (date.today() + timedelta(days=17)).isoformat(),
    ]
    multi_response = requests.post(
        f"{API}/special-collection-dates",
        headers=auth,
        json={
            "title": "TEST UI Multi Special Collection",
            "notes": "Multi-date rule notes",
            "special_zone_ids": [group["id"]],
            "dates": multi_dates,
            "is_active": True,
        },
        timeout=15,
    )
    multi_response.raise_for_status()
    multi = multi_response.json()

    single_date = (date.today() + timedelta(days=2)).isoformat()
    single_response = requests.post(
        f"{API}/special-collection-dates",
        headers=auth,
        json={
            "title": "TEST UI District Single Collection",
            "notes": "Single-date district notes",
            "district_ids": [customer["district_id"]],
            "dates": [single_date],
            "is_active": True,
        },
        timeout=15,
    )
    single_response.raise_for_status()
    single = single_response.json()

    OUT.write_text(json.dumps({
        "api": API,
        "customer": customer,
        "customer_token": customer_token(customer),
        "package": {"id": fixture["package"]["id"], "name": fixture["package"].get("name")},
        "category": fixture["category"],
        "group": group,
        "multi": multi,
        "multi_dates": multi_dates,
        "single": single,
        "single_date": single_date,
    }, indent=2), encoding="utf-8")
    print(OUT)


def cleanup() -> None:
    if not OUT.exists():
        return
    payload = json.loads(OUT.read_text(encoding="utf-8"))
    auth = {"Authorization": f"Bearer {minted_admin_token()}"}
    for rule_key in ("single", "multi"):
        response = requests.delete(
            f"{API}/special-collection-dates/{payload[rule_key]['id']}",
            headers=auth,
            timeout=15,
        )
        print(rule_key, response.status_code)
    response = requests.delete(
        f"{API}/special-health-zones/{payload['group']['id']}",
        headers=auth,
        timeout=15,
    )
    print("group", response.status_code)


if __name__ == "__main__":
    import sys
    cleanup() if len(sys.argv) > 1 and sys.argv[1] == "cleanup" else seed()
