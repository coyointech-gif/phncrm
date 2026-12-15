# iter355 helper: insert/remove a PENDING + REJECTED wa_template for selector-exclusion UI checks. usage: python iter355_pending_tpl.py add|rm
import os, sys, asyncio
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient
load_dotenv("/app/backend/.env")
IDS = ["TEST_iter355_pending", "TEST_iter355_rejected"]


async def main(op):
    c = AsyncIOMotorClient(os.environ["MONGO_URL"]); db = c[os.environ["DB_NAME"]]
    if op == "add":
        for i, st in zip(IDS, ["PENDING", "REJECTED"]):
            await db.wa_templates.update_one({"id": i}, {"$set": {"id": i, "tenant_id": "tenant_rescigo_default", "name": f"zz_{st.lower()}_ui", "language": "en",
                                              "category": "utility", "header_type": "none", "body": f"Hi {st}", "var_count": 0, "status": st,
                                              "rejected_reason": "INVALID_FORMAT" if st == "REJECTED" else None, "created_at": "2026-12-15T00:00:00"}}, upsert=True)
    else:
        print("removed", (await db.wa_templates.delete_many({"id": {"$in": IDS}})).deleted_count)
    print([ (t["name"], t.get("status")) async for t in db.wa_templates.find({"tenant_id": "tenant_rescigo_default"}, {"_id": 0, "name": 1, "status": 1})])
    c.close()

asyncio.run(main(sys.argv[1]))
