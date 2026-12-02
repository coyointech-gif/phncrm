# Mint superadmin/manager tokens for iter312 tests (writes /tmp/iter312_tokens.json)
import asyncio, json
from core import db, create_access_token


async def m():
    out = {}
    for role in ("superadmin", "manager", "office_staff"):
        u = await db.users.find_one({"role": role, "tenant_id": "tenant_rescigo_default", "is_active": {"$ne": False}})
        if u:
            out[role] = create_access_token(u["id"], u["email"], u["role"], u["tenant_id"])
    fs = await db.users.find_one({"role": "field_staff", "tenant_id": "tenant_rescigo_default", "is_active": {"$ne": False}}, {"_id": 0, "id": 1, "name": 1})
    out["field_staff"] = fs
    json.dump(out, open("/tmp/iter312_tokens.json", "w"), default=str)
    print(json.dumps({k: (v if not isinstance(v, str) else v[:20]) for k, v in out.items()}, default=str))

asyncio.run(m())
