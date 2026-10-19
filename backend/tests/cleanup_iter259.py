import asyncio
from core import db
CID = "8769131f-db26-4a8c-b8e3-564634ef5e17"
ORIG = 1551


async def m():
    rids = [r["id"] async for r in db.wallet_refund_requests.find({"customer_id": CID}, {"id": 1})]
    t = await db.customer_wallet_txns.delete_many({"customer_id": CID, "refund_request_id": {"$in": rids}})
    r = await db.wallet_refund_requests.delete_many({"customer_id": CID})
    a = await db.audit_logs.delete_many({"target": CID, "action": {"$regex": "^wallet_refund"}})
    await db.customers.update_one({"id": CID}, {"$set": {"wallet_balance": ORIG}})
    c = await db.customers.find_one({"id": CID}, {"_id": 0, "wallet_balance": 1})
    print("deleted txns", t.deleted_count, "refunds", r.deleted_count, "audits", a.deleted_count, "balance", c)

asyncio.run(m())
