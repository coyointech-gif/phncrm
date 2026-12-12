from dotenv import load_dotenv; load_dotenv("/app/backend/.env")
import sys; sys.path.insert(0, "/app/backend")
import asyncio, json
from core import db, new_id, now_iso
from sms_gateway import _dec
CID = "59a94cea-2ccd-407f-836d-0c2adac64db0"; TID = "tenant_rescigo_default"
async def m(mode):
    if mode == "secret":
        d = await db.whatsapp_gateway.find_one({"tenant_id": TID})
        enc = d.get("secret_enc", "")
        print("ENC_OK" if enc and "TEST-fake" not in enc and _dec(enc).startswith("TEST-fake") and "secret" not in d else "ENC_BAD")
        return
    from customer_alerts import deliver_push
    cust = await db.customers.find_one({"id": CID}, {"_id": 0, "phone": 1})
    await db.customers.update_one({"id": CID}, {"$set": {"phone": "9000000001"}})
    out = {}
    try:
        for key, imp in (("important", True), ("normal", False)):
            a = {"id": new_id(), "tenant_id": TID, "customer_id": CID, "event": "partner_on_the_way" if imp else "request_submitted",
                 "title": "TEST_ alert", "body": "TEST_ body", "next_step": "x", "link": "/me", "important": imp,
                 "action_required": False, "dedupe_key": "TEST_wa_" + new_id(), "created_at": now_iso(),
                 "read_at": now_iso(), "popup_shown_at": now_iso(), "push": {"status": "pending", "attempts": 0}}
            await db.customer_alerts.insert_one(dict(a))
            await deliver_push(a)
            d = await db.customer_alerts.find_one({"id": a["id"]}, {"_id": 0})
            out[key] = d.get("whatsapp")
            await db.customer_alerts.delete_one({"id": a["id"]})
    finally:
        await db.customers.update_one({"id": CID}, {"$set": {"phone": cust.get("phone")}})
    print(json.dumps(out))
asyncio.run(m(sys.argv[1]))
