# Helpers for iter334: mint admin tokens + compute expected Rigo context values from DB
import asyncio, json, sys
sys.path.insert(0, "/app/backend")
from core import db, create_access_token  # noqa


async def main():
    out = {}
    for key, q in (("superadmin", {"role": "superadmin"}), ("admin", {"role": "admin"}),
                   ("manager", {"email": "manager@rescigo.health"}), ("office", {"role": "office_staff"})):
        u = await db.users.find_one({**q, "tenant_id": "tenant_rescigo_default", "deleted_at": {"$in": [None, ""]}}, {"_id": 0, "password_hash": 0})
        if u:
            out[key] = {"token": create_access_token(u["id"], u.get("email", ""), u["role"], u["tenant_id"]),
                        "user": {k: u.get(k) for k in ("id", "email", "name", "role", "tenant_id")}}
    json.dump(out, open("/tmp/iter334_tokens.json", "w"))
    print({k: v["user"]["email"] for k, v in out.items()})
    from chat_ai_service import _customer_context, _context_lines
    ctx = await _customer_context("8769131f-db26-4a8c-b8e3-564634ef5e17", "tenant_rescigo_default")
    print("\n".join(_context_lines(ctx)))
    cms = await db.customer_app_cms.find_one({"tenant_id": "tenant_rescigo_default"}, {"_id": 0, "ticket_rating_enabled": 1})
    print("cms", cms)
    print("existing rated", await db.tickets.count_documents({"customer_rating": {"$exists": True}}))
    cfg = await db.chat_settings.find_one({"tenant_id": "tenant_rescigo_default"}, {"_id": 0, "ai_chat_enabled": 1, "auto_ai_investigate_mode": 1, "auto_ai_show_as_ai": 1})
    print("chatcfg", cfg)

asyncio.run(main())
