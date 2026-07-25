"""Seed and clean iter69 browser fixtures without modifying production code."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

import requests
from motor.motor_asyncio import AsyncIOMotorClient

for env_path in ("/app/backend/.env", "/app/frontend/.env"):
    for line in Path(env_path).read_text().splitlines():
        if "=" in line and not line.strip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

OUT = Path("/app/test_reports/iter69_ui_seed.json")
TOKENS = Path("/app/test_reports/iter64_ui_tokens.json")


async def customer_fixture() -> dict:
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    database = client[os.environ["DB_NAME"]]
    customer = await database.customers.find_one(
        {
            "tenant_id": os.environ["DEFAULT_TENANT_ID"],
            "status": {"$in": ["active", "approved"]},
            "zone_id": {"$nin": [None, ""]},
            "district_id": {"$nin": [None, ""]},
        },
        {"_id": 0, "id": 1, "zone_id": 1, "name": 1},
    )
    client.close()
    if not customer:
        raise RuntimeError("No suitable customer fixture")
    return customer


def main() -> None:
    token_data = json.loads(TOKENS.read_text())
    token = token_data["super_token"]
    api = token_data["api"]
    headers = {"Authorization": f"Bearer {token}"}
    customer = asyncio.run(customer_fixture())
    group_response = requests.post(
        f"{api}/special-health-zones",
        headers=headers,
        json={
            "name": "TEST_UI_North_Belt",
            "notes": "Customer and SR banner browser fixture",
            "zone_ids": [customer["zone_id"]],
        },
        timeout=15,
    )
    group_response.raise_for_status()
    group = group_response.json()
    rule_response = requests.post(
        f"{api}/special-collection-dates",
        headers=headers,
        json={
            "title": "TEST_UI_Upcoming_Collection",
            "special_zone_ids": [group["id"]],
            "dates": [(date.today() + timedelta(days=9)).isoformat()],
            "is_active": True,
        },
        timeout=15,
    )
    rule_response.raise_for_status()
    rule = rule_response.json()
    OUT.write_text(json.dumps({
        "token": token,
        "api": api,
        "customer": customer,
        "group": group,
        "rule": rule,
    }, indent=2))
    print(OUT)


if __name__ == "__main__":
    main()
