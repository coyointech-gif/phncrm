# Iter 311 probe: inspect data shapes for SR inbox tests (read-only)
import os, asyncio
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
from motor.motor_asyncio import AsyncIOMotorClient
TID = "tenant_rescigo_default"

async def main():
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    print("active staff", await db.field_staff.count_documents({"tenant_id": TID, "status": "active", "deleted_at": {"$in": [None, ""]}}))
    print("tracking", await db.staff_tracking.count_documents({"tenant_id": TID}))
    async for t in db.staff_tracking.find({"tenant_id": TID}, {"_id": 0, "staff_id": 1, "latitude": 1, "longitude": 1, "updated_at": 1}).sort("updated_at", -1).limit(5):
        print(" ", t)
    print("vehicles", [ (v.get("vehicle_no"), v.get("type"), v.get("status")) async for v in db.vehicles.find({"tenant_id": TID}, {"_id": 0}).limit(15)])
    print("vehicle_type values", await db.customers.distinct("vehicle_type", {"tenant_id": TID}))
    print("vehicle_access values", await db.customers.distinct("vehicle_access", {"tenant_id": TID}))
    c = await db.customers.find_one({"tenant_id": TID, "district_id": {"$nin": [None, ""]}, "lsgd_id": {"$nin": [None, ""]}, "zone_id": {"$nin": [None, ""]}, "package_id": {"$nin": [None, ""]}, "location.lat": {"$exists": True}}, {"_id": 0, "id": 1, "name": 1, "district_id": 1, "lsgd_id": 1, "zone_id": 1, "ward_id": 1, "package_id": 1, "location": 1, "vehicle_type": 1})
    print("sample cust", c)
    if c:
        for coll in ("locations", "zones", "health_zones", "packages"):
            for k in ("district_id", "lsgd_id", "zone_id", "ward_id", "package_id"):
                d = await db[coll].find_one({"id": c.get(k)}, {"_id": 0, "id": 1, "name": 1})
                if d: print(" ", coll, k, d)
    print("customer_app SRs", await db.service_requests.count_documents({"tenant_id": TID, "source": "customer_app"}))
    sr = await db.service_requests.find_one({"tenant_id": TID, "source": "customer_app"}, {"_id": 0})
    print("sample sr keys", sorted((sr or {}).keys()))
    print("sample sr payment", (sr or {}).get("payment"))
    p = await db.sr_payments.find_one({}, {"_id": 0}) if "sr_payments" in await db.list_collection_names() else None
    print("sr_payments sample", p)

asyncio.run(main())
