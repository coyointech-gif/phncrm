# Iter 310 seed: TEST_ customers + SCHEDULED SRs for SR->invoice prefill test (cleanup via --cleanup)
import os, sys, asyncio, json, uuid
from datetime import datetime, timezone, timedelta
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
from motor.motor_asyncio import AsyncIOMotorClient
TID = "tenant_rescigo_default"
STATE = "/tmp/iter310_state.json"

async def main():
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    if "--cleanup" in sys.argv:
        st = json.load(open(STATE))
        for c in st["customers"]:
            print("del cust", (await db.customers.delete_one({"id": c})).deleted_count)
        for s in st["srs"]:
            print("del sr", (await db.service_requests.delete_one({"id": s})).deleted_count)
        # any auto-scheduled follow-ups / tasks / events for our test customers
        print("del extra srs", (await db.service_requests.delete_many({"customer_id": {"$in": st["customers"]}})).deleted_count)
        print("del tasks", (await db.tasks.delete_many({"service_request_id": {"$in": st["srs"]}})).deleted_count)
        print("del invoices", (await db.invoices.delete_many({"customer_id": {"$in": st["customers"]}})).deleted_count)
        return
    staff = await db.field_staff.find({"tenant_id": TID, "$or": [{"deleted_at": None}, {"deleted_at": ""}]},
                                      {"_id": 0, "id": 1, "name": 1}).to_list(5)
    print("STAFF", staff)
    sample_sr = await db.service_requests.find_one({"status": "SCHEDULED", "tenant_id": TID}, {"_id": 0})
    sample_c = await db.customers.find_one({"tenant_id": TID, "package_id": {"$nin": [None, ""]}}, {"_id": 0})
    A, B = staff[0], staff[1]
    today = (datetime.now(timezone.utc) + timedelta(minutes=330)).date()
    past = (today - timedelta(days=3)).isoformat()
    custs, srs = [], []
    for i, cust_staff in enumerate([None, A["id"]]):
        cid = str(uuid.uuid4())
        keep = ["tenant_id", "package_id", "package_name", "preferred_service_category", "status", "customer_type",
                "type", "category", "zone_id", "ward_id", "lsgd_id", "district_id", "state_id", "service_status",
                "billing_cycle", "address", "hierarchy", "created_at"]
        c = {k: sample_c.get(k) for k in keep}
        c.update({"phone_normalized": f"91900000310{i}", "email_normalized": f"test_iter310_{i}@example.com",
                  "name_normalized": f"test_srinv cust{i+1}", "wallet_balance": 0})
        c.update({"id": cid, "name": f"TEST_SRInv Cust{i+1}", "phone": f"+91900000310{i}",
                  "email": f"test_iter310_{i}@example.com", "customer_code": f"TEST310{i}",
                  "assigned_field_staff_id": cust_staff, "auto_schedule": False,
                  "recurring_enabled": False, "whatsapp_opt_in": False})
        await db.customers.insert_one(c)
        custs.append(cid)
        sid = str(uuid.uuid4())
        s = dict(sample_sr)
        s.update({"id": sid, "customer_id": cid, "customer_name": c["name"], "customer_phone": c["phone"],
                  "status": "SCHEDULED", "scheduled_date": past, "scheduled_slot": "09:00-12:00",
                  "preferred_date": (today + timedelta(days=5)).isoformat(),
                  "assigned_staff_id": B["id"], "assigned_staff_name": B["name"],
                  "service_date": None, "completed_at": None, "task_id": None,
                  "field_completed_by_staff_id": None, "invoice_id": None,
                  "package_id": c.get("package_id"),
                  "created_at": datetime.now(timezone.utc).isoformat()})
        await db.service_requests.insert_one(s)
        srs.append(sid)
    json.dump({"customers": custs, "srs": srs, "A": A, "B": B, "past": past}, open(STATE, "w"))
    print(json.dumps({"customers": custs, "srs": srs, "A": A, "B": B, "past": past}))

asyncio.run(main())
