# iter355: suggest on a conversation with zero inbound messages should be 400 (inserts + removes one TEST conv)
import os, asyncio, uuid, requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient
load_dotenv("/app/frontend/.env"); load_dotenv("/app/backend/.env")
API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api/crm/whatsapp"
OFF = {"Authorization": f"Bearer {open('/root/wa_office_staff.tok').read().strip()}"}
cid = "TEST_conv_" + uuid.uuid4().hex[:8]


async def run(fn):
    c = AsyncIOMotorClient(os.environ["MONGO_URL"]); db = c[os.environ["DB_NAME"]]
    try:
        return await fn(db)
    finally:
        c.close()

async def ins(db):
    s = await db.wa_settings.find_one({}, {"_id": 0, "tenant_id": 1})
    await db.wa_conversations.insert_one({"id": cid, "tenant_id": s["tenant_id"], "phone": "919999000113", "status": "open", "unread": 0,
                                          "name": "TEST_empty", "created_at": "2026-12-15T00:00:00", "last_message_at": "2026-12-15T00:00:00"})
asyncio.run(run(ins))
try:
    r = requests.post(f"{API}/conversations/{cid}/suggest", headers=OFF, json={}, timeout=60)
    print("empty conv suggest:", r.status_code, r.text[:200])
finally:
    asyncio.run(run(lambda db: db.wa_conversations.delete_one({"id": cid})))
