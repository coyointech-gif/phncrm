# Seeds/cleans TEST WA template with extras + TEST conversation with 40 messages for UI checks. Usage: seed | clean
from dotenv import load_dotenv; load_dotenv('/app/backend/.env')
import asyncio, sys
from datetime import datetime, timezone, timedelta
sys.path.insert(0, '/app/backend')
from core import db

TID = "tenant_rescigo_default"
TPL_ID, CONV_ID, PHONE = "TEST_tpl_358", "TEST_conv_358", "919999900358"


async def seed():
    await db.wa_templates.insert_one({"id": TPL_ID, "tenant_id": TID, "name": "test_358_invoice_btn", "language": "en",
        "category": "utility", "header_type": "none", "body": "Dear {{1}}, your invoice {{2}} is ready.", "var_count": 2,
        "status": "APPROVED", "extras": [{"kind": "button", "index": 0, "base": "https://rescigo.in/", "label": "Button 'Review and pay' link"}],
        "unsupported_button": None, "created_at": datetime.now(timezone.utc).isoformat()})
    now = datetime.now(timezone.utc)
    await db.wa_conversations.insert_one({"id": CONV_ID, "tenant_id": TID, "phone": PHONE, "status": "open", "unread": 0, "opted_out": False,
        "name": "TEST_Scroll Chat 358", "created_at": (now - timedelta(hours=2)).isoformat(), "last_message_at": now.isoformat(),
        "last_preview": "TEST msg 40", "last_direction": "in"})
    for i in range(40):
        await db.wa_messages.insert_one({"id": f"TEST_msg_358_{i}", "tenant_id": TID, "conversation_id": CONV_ID, "phone": PHONE,
            "direction": "in" if i % 2 else "out", "type": "text", "body": f"TEST msg {i+1} " + "lorem ipsum " * 6,
            "status": "sent", "created_at": (now - timedelta(minutes=40 - i)).isoformat()})
    print("seeded")


async def clean():
    a = await db.wa_templates.delete_one({"id": TPL_ID})
    b = await db.wa_conversations.delete_one({"id": CONV_ID})
    c = await db.wa_messages.delete_many({"id": {"$in": [f"TEST_msg_358_{i}" for i in range(40)]}})
    print("cleaned", a.deleted_count, b.deleted_count, c.deleted_count)

asyncio.run(seed() if sys.argv[1] == "seed" else clean())
