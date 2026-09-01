import asyncio, json
from dotenv import dotenv_values
from motor.motor_asyncio import AsyncIOMotorClient
be = dotenv_values("/app/backend/.env")

async def main():
    db = AsyncIOMotorClient(be["MONGO_URL"])[be["DB_NAME"]]
    inv = await db.invoices.find_one({"task_id": "TEST187-TASK"}, {"_id": 0})
    if not inv:
        print("NO INVOICE"); return
    print(json.dumps({"invoice_no": inv["invoice_no"], "status": inv["status"],
                      "subtotal": inv["subtotal"], "gst_rate": inv["gst_rate"],
                      "gst_amount": inv["gst_amount"], "total": inv["total"],
                      "extra_charge_ids": inv.get("extra_charge_ids"),
                      "items": inv["items"]}, indent=1))
asyncio.run(main())
