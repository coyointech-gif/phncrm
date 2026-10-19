import asyncio
from core import db
CID = "8769131f-db26-4a8c-b8e3-564634ef5e17"


async def m():
    print("sr statuses", await db.service_requests.distinct("status", {"customer_id": CID}))
    print("all tenant sr statuses", await db.service_requests.distinct("status", {}))
    print("task statuses", await db.tasks.distinct("status", {"customer_id": CID}))
    print("audit actions", await db.audit_logs.distinct("action", {"target": CID, "action": {"$regex": "^wallet_refund"}}))
    print("refunds", await db.wallet_refund_requests.count_documents({"customer_id": CID}))

asyncio.run(m())
