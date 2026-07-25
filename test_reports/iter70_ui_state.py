"""Temporarily alter iter70 customer fixture state, with explicit restoration."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from motor.motor_asyncio import AsyncIOMotorClient

for env_path in ("/app/backend/.env", "/app/frontend/.env"):
    for line in Path(env_path).read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

SEED = Path("/app/test_reports/iter70_ui_seed.json")
STATE = Path("/app/test_reports/iter70_ui_temp_state.json")


async def apply(mode: str) -> None:
    seed = json.loads(SEED.read_text(encoding="utf-8"))
    customer = seed["customer"]
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    database = client[os.environ["DB_NAME"]]
    state: dict = {"mode": mode}
    if mode == "no_schedule":
        query = {
            "tenant_id": os.environ["DEFAULT_TENANT_ID"],
            "$or": [
                {"zone_id": customer["zone_id"]},
                {"ward_id": customer.get("ward_id")},
            ],
        }
        rows = await database.collection_schedules.find(query, {"_id": 0}).to_list(100)
        state["schedules"] = rows
        ids = [row["id"] for row in rows]
        if ids:
            await database.collection_schedules.update_many(
                {"id": {"$in": ids}},
                {"$set": {"zone_id": "TEST_ITER70_HIDDEN", "ward_id": "TEST_ITER70_HIDDEN"}},
            )
    elif mode == "drop_package":
        package = await database.packages.find_one(
            {"id": seed["package"]["id"], "tenant_id": os.environ["DEFAULT_TENANT_ID"]},
            {"_id": 0, "id": 1, "service_category_type": 1},
        )
        if not package:
            raise RuntimeError("Package fixture missing")
        state["package"] = package
        await database.packages.update_one(
            {"id": package["id"]},
            {"$set": {"service_category_type": "drop"}},
        )
    else:
        raise ValueError(mode)
    STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    client.close()
    print(f"applied {mode}")


async def restore() -> None:
    if not STATE.exists():
        print("nothing to restore")
        return
    state = json.loads(STATE.read_text(encoding="utf-8"))
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    database = client[os.environ["DB_NAME"]]
    if state["mode"] == "no_schedule":
        for row in state.get("schedules", []):
            await database.collection_schedules.update_one(
                {"id": row["id"]},
                {"$set": {
                    "zone_id": row.get("zone_id"),
                    "ward_id": row.get("ward_id"),
                }},
            )
    elif state["mode"] == "drop_package":
        package = state["package"]
        if "service_category_type" in package:
            update = {"$set": {"service_category_type": package["service_category_type"]}}
        else:
            update = {"$unset": {"service_category_type": ""}}
        await database.packages.update_one({"id": package["id"]}, update)
    client.close()
    STATE.unlink()
    print(f"restored {state['mode']}")


if __name__ == "__main__":
    asyncio.run(restore() if sys.argv[1] == "restore" else apply(sys.argv[1]))
