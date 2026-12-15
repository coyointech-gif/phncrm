# Cleanup of data created by iteration_355 tests (fake numbers 919999000111/112/113 + zz_ test templates), by id only
import os, asyncio
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient
load_dotenv("/app/backend/.env")
TID = "tenant_rescigo_default"
SINCE = "2026-12-15T10:14"


async def main():
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    convs = [c["id"] async for c in db.wa_conversations.find({"tenant_id": TID, "phone": {"$in": ["919999000111", "919999000112", "919999000113"]}}, {"id": 1})]
    print("convs", convs)
    print("msgs", (await db.wa_messages.delete_many({"tenant_id": TID, "conversation_id": {"$in": convs}})).deleted_count)
    print("convs del", (await db.wa_conversations.delete_many({"id": {"$in": convs}})).deleted_count)
    print("tpls", (await db.wa_templates.delete_many({"tenant_id": TID, "id": {"$in": ["TEST_iter355_pending", "TEST_iter355_rejected"]}})).deleted_count)
    left = [t["name"] async for t in db.wa_templates.find({"tenant_id": TID, "name": {"$regex": "^zz_"}}, {"name": 1})]
    print("zz templates left", left)
    print("hooks", (await db.wa_webhook_events.delete_many({"tenant_id": TID, "at": {"$gte": SINCE}, "body": {"$regex": "wamid.TEST_"}})).deleted_count)
    await db.wa_settings.update_one({"tenant_id": TID}, {"$set": {"mode": "cloud", "cloud_base": "https://api.2factor.in", "ai_suggest": True,
                                                                 "auto.master": False, "last_webhook_at": "2026-12-15T10:13:14.925515+00:00"}})
    print(await db.wa_settings.find_one({"tenant_id": TID}, {"_id": 0, "mode": 1, "cloud_base": 1, "ai_suggest": 1, "auto.master": 1, "last_webhook_at": 1}))

asyncio.run(main())
