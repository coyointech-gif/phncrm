"""Iter353 UI fixture: `create` makes a TEST doctor booking for CID with a prefilled Rx draft (meds + tests); `clean <bid>...` removes it and its eRx."""
import asyncio, os, sys, uuid
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv
load_dotenv('/app/backend/.env')
sys.path.insert(0, '/app/backend')
from motor.motor_asyncio import AsyncIOMotorClient
DOC_PID = 'b7f321c1-3c1d-4c91-a21f-7b8e85292b6a'
CID = 'b6e7915f-54f5-4356-bfe8-a112dbfc086b'
SRC_BK = 'bc24bdfa-a8b8-4bf2-b78d-b52476207c10'
DOLO = 'dc209104-893e-4af3-b94c-b581daf244d7'


async def main():
    db = AsyncIOMotorClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
    if sys.argv[1] == 'create':
        src = await db.health_bookings.find_one({"id": SRC_BK}, {"_id": 0})
        today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat()
        draft = {"complaints": "TEST_353 fever", "diagnosis": "TEST_353 Viral fever", "medicines": [{"name": "Dolo 650", "strength": "650 mg", "dose": "1-0-1", "food": "after", "days": 2, "qty": 4, "route": "oral", "medicine_id": DOLO}],
                 "tests": ["Complete Blood Count (CBC)", "Lipid Profile"], "advice": "Rest"}
        d = {**src["details"], "patient_name": "TEST_353 UI Patient", "erx_id": None, "rx_draft": draft, "rx_versions": [], "slot_date": today}
        d.pop("vitals", None)
        b = {**src, "id": str(uuid.uuid4()), "no": f"TEST-DOC-353-{uuid.uuid4().hex[:4]}", "partner_id": DOC_PID, "customer_id": CID,
             "status": "confirmed", "payment_status": "pending", "details": d, "created_at": datetime.now(timezone.utc).isoformat()}
        await db.health_bookings.insert_one(b)
        print(b["id"])
    else:
        for bid in sys.argv[2:]:
            b = await db.health_bookings.find_one({"id": bid}, {"_id": 0, "details.erx_id": 1})
            eid = b and (b.get("details") or {}).get("erx_id")
            if eid:
                await db.customer_alerts.delete_many({"ref_id": eid})
                await db.mdb_partner_alerts.delete_many({"dedupe": {"$regex": f"^rxsent:{eid}:"}})
                await db.prescriptions.delete_many({"erx_id": eid})
                await db.care_followups.delete_many({"erx_id": eid})
                await db.e_prescriptions.delete_many({"id": eid})
            await db.health_bookings.delete_one({"id": bid})
            print("cleaned", bid, eid)
asyncio.run(main())
