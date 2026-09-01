"""Iter189.1 FE helper: point TEST189-CUST-A at a REAL lsgd + special health
zone so the /operations/timing dropdown options can actually be selected.
Usage: python iter189_1_fe_seed.py [seed|cleanup]
"""
import asyncio
import json
import sys

from dotenv import dotenv_values
from motor.motor_asyncio import AsyncIOMotorClient

be = dotenv_values("/app/backend/.env")
TID = "tenant_rescigo_default"


async def main(mode):
    mc = AsyncIOMotorClient(be["MONGO_URL"])
    db = mc[be["DB_NAME"]]
    lsgd = await db.locations.find_one({"tenant_id": TID, "type": "lsgd"},
                                       {"_id": 0, "id": 1, "name": 1})
    zone = await db.special_health_zones.find_one({"tenant_id": TID},
                                                  {"_id": 0, "id": 1, "name": 1})
    if mode == "cleanup":
        await db.customers.update_one(
            {"id": "TEST189-CUST-A"},
            {"$set": {"lsgd_id": "TEST189-LSGD-A",
                      "health_zone_id": "TEST189-ZONE-A"}})
        print("reverted")
        mc.close()
        return
    await db.customers.update_one(
        {"id": "TEST189-CUST-A"},
        {"$set": {"lsgd_id": lsgd["id"], "health_zone_id": zone["id"]}})
    print(json.dumps({"lsgd": lsgd, "zone": zone}, indent=1))
    mc.close()


asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "seed"))
