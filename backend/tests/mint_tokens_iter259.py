import asyncio, json
from core import db, create_access_token

CID = "8769131f-db26-4a8c-b8e3-564634ef5e17"


async def m():
    out = {}
    for role in ("superadmin", "admin", "office_staff"):
        u = await db.users.find_one({"role": role, "tenant_id": "tenant_rescigo_default"})
        if u:
            out[role] = create_access_token(u["id"], u["email"], u["role"], u["tenant_id"])
    c = await db.customers.find_one({"id": CID}, {"_id": 0, "wallet_balance": 1, "wallet_closed": 1, "name": 1, "tenant_id": 1})
    out["customer"] = c
    out["audit"] = await db.audit_logs.count_documents({"target": CID})
    out["srs"] = await db.service_requests.count_documents({"customer_id": CID})
    out["refunds"] = await db.wallet_refund_requests.count_documents({"customer_id": CID})
    print(json.dumps(out, default=str))

asyncio.run(m())
