"""Probe: do invoice docs carry a top-level waste_lines array (used by
operations_timing_routes.inv_agg)?"""
import asyncio
from dotenv import dotenv_values
from motor.motor_asyncio import AsyncIOMotorClient

be = dotenv_values("/app/backend/.env")
TID = "tenant_rescigo_default"


async def main():
    mc = AsyncIOMotorClient(be["MONGO_URL"])
    db = mc[be["DB_NAME"]]
    total = await db.invoices.count_documents({"tenant_id": TID})
    with_wl = await db.invoices.count_documents(
        {"tenant_id": TID, "waste_lines": {"$exists": True}})
    nonempty = await db.invoices.count_documents(
        {"tenant_id": TID, "waste_lines": {"$exists": True, "$ne": []}})
    with_task = await db.invoices.count_documents(
        {"tenant_id": TID, "task_id": {"$exists": True, "$ne": None}})
    print("invoices:", total, "| waste_lines field:", with_wl,
          "| waste_lines non-empty:", nonempty, "| task_id set:", with_task)
    doc = await db.invoices.find_one(
        {"tenant_id": TID, "task_id": {"$exists": True, "$ne": None},
         "source": "staff_field"},
        {"_id": 0}, sort=[("created_at", -1)])
    if doc:
        print("latest staff_field invoice keys:", sorted(doc.keys()))
        print("items sample:", (doc.get("items") or [])[:4])
    mc.close()


asyncio.run(main())
