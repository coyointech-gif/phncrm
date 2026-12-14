# Checks webhook status updates are monotonic (sent->read, then delivered must not downgrade)
import os, time, uuid, asyncio, requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient
load_dotenv("/app/backend/.env")
B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
S = {"Authorization": "Bearer " + open("/root/wa_superadmin.tok").read().strip()}


async def main():
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    s = requests.get(f"{B}/api/crm/whatsapp/settings", headers=S).json()
    tid = (await db.wa_settings.find_one({"webhook_token": s["verify_token"]}))["tenant_id"]
    ref, mid = f"TEST_ref_{uuid.uuid4().hex}", f"TEST_{uuid.uuid4().hex}"
    await db.wa_messages.insert_one({"id": mid, "tenant_id": tid, "provider_ref": ref, "status": "sent", "direction": "out", "created_at": "2000-01-01"})
    url = f"{B}/api/public/whatsapp/webhook/{s['verify_token']}"
    for st in ("read", "delivered"):
        requests.post(url, json={"entry": [{"changes": [{"value": {"statuses": [{"id": ref, "status": st}]}}]}]})
        time.sleep(1.5)
        print(st, "->", (await db.wa_messages.find_one({"id": mid}))["status"])
    await db.wa_messages.delete_one({"id": mid})

asyncio.run(main())
