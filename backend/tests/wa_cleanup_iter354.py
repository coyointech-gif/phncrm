# Cleanup of data created by iteration_354 WhatsApp CRM tests (by collected ids only)
import os, asyncio
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient
load_dotenv("/app/backend/.env")

ORIG_TOKEN = "y2YK7hG0ipYoCj-OIMHEU7WdQ7AEnyMj"


async def main():
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    s = await db.wa_settings.find_one({}, {"_id": 0, "tenant_id": 1})
    tid = s["tenant_id"]
    since = "2026-12-14T16:50"  # test session start (UTC)
    convs = [c["id"] async for c in db.wa_conversations.find({"tenant_id": tid, "created_at": {"$gte": since}}, {"id": 1})]
    bcs = [b["id"] async for b in db.wa_broadcasts.find({"tenant_id": tid, "name": {"$regex": "^TEST_"}, "created_at": {"$gte": since}}, {"id": 1})]
    tpls = [t["id"] async for t in db.wa_templates.find({"tenant_id": tid, "name": {"$regex": "^test_"}, "created_at": {"$gte": since}}, {"id": 1})]
    tks = [t["id"] async for t in db.tickets.find({"tenant_id": tid, "source": "whatsapp", "created_at": {"$gte": since}}, {"id": 1})]
    leads = [l["id"] async for l in db.leads.find({"tenant_id": tid, "source": "whatsapp", "name": {"$regex": "^TEST_"}, "created_at": {"$gte": since}}, {"id": 1})]
    print("convs", len(convs), "bcs", len(bcs), "tpls", len(tpls), "tickets", len(tks), "leads", len(leads))
    print("msgs", (await db.wa_messages.delete_many({"tenant_id": tid, "$or": [{"conversation_id": {"$in": convs}}, {"broadcast_id": {"$in": bcs}}]})).deleted_count)
    print("convs", (await db.wa_conversations.delete_many({"id": {"$in": convs}})).deleted_count)
    print("bcs", (await db.wa_broadcasts.delete_many({"id": {"$in": bcs}})).deleted_count)
    print("tpls", (await db.wa_templates.delete_many({"id": {"$in": tpls}})).deleted_count)
    print("tickets", (await db.tickets.delete_many({"id": {"$in": tks}})).deleted_count)
    print("leads", (await db.leads.delete_many({"id": {"$in": leads}})).deleted_count)
    print("qr", (await db.wa_quick_replies.delete_many({"tenant_id": tid, "title": {"$regex": "^TEST_"}, "created_at": {"$gte": since}})).deleted_count)
    print("optouts", (await db.wa_optouts.delete_many({"tenant_id": tid, "at": {"$gte": since}})).deleted_count)
    print("files", (await db.wa_files.delete_many({"tenant_id": tid, "name": {"$in": ["test.pdf"]}, "at": {"$gte": since}})).deleted_count)
    print("hooks", (await db.wa_webhook_events.delete_many({"tenant_id": tid, "at": {"$gte": since}})).deleted_count)
    evs = {k: {"on": False, "template_id": None, "mapping": []} for k in ("invoice", "pickup", "due", "report")}
    await db.wa_settings.update_one({"tenant_id": tid}, {"$set": {"mode": "cloud", "cloud_base": "https://api.2factor.in", "webhook_token": ORIG_TOKEN,
                                    "auto": {"master": False, "events": evs, "due": {"before_days": 3, "after_every_days": 7, "hour": 10}}},
                                    "$unset": {"last_webhook_at": "", "first_inbound_at": "", "last_test": ""}})
    print("settings reset", await db.wa_settings.find_one({"tenant_id": tid}, {"_id": 0, "mode": 1, "auto.master": 1}))

asyncio.run(main())
