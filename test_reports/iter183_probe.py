import asyncio, os
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import dotenv_values
be = dotenv_values("/app/backend/.env")

async def main():
    mc = AsyncIOMotorClient(be["MONGO_URL"]); db = mc[be["DB_NAME"]]
    n = await db.service_requests.count_documents({"source": "customer_app"})
    print("customer_app SRs:", n)
    async for s in db.service_requests.find({"source": "customer_app"}, {"_id":0,"id":1,"preferred_date":1,"scheduled_date":1,"customer_id":1,"status":1}).sort("created_at",-1).limit(10):
        print(s)
    print("--- customers with field staff ---")
    async for c in db.customers.find({"responsible_field_staff_name": {"$nin":[None,""]}}, {"_id":0,"id":1,"name":1,"responsible_field_staff_name":1,"responsible_office_staff_name":1,"location":1,"last_location":1,"lat":1,"lng":1}):
        print(c)
    print("--- active field agents (staff w/ recent gps) ---")
    n2 = await db.gps_pings.count_documents({})
    print("gps_pings:", n2)
    mc.close()
asyncio.run(main())
