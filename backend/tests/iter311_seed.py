# Iter 311 seed: TEST_ customers + customer_app SRs (NEW/SCHEDULED/COMPLETED/prepaid) for SR inbox filters test (cleanup via --cleanup)
import os, sys, asyncio, json, uuid
from datetime import datetime, timezone, timedelta
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
from motor.motor_asyncio import AsyncIOMotorClient
TID = "tenant_rescigo_default"
STATE = "/tmp/iter311_state.json"
DIST_TVM, LSGD_TVM, LSGD_ATT = "77cdf278-8c6d-4501-bdc6-1a54f987f5b0", "d7d0bee6-a9b0-4df8-bc81-ba1ab381c6c7", "8e68d3cb-2391-428a-ac1a-63adf68285d3"
DIST_EKM, LSGD_KOCHI = "2f3a4ea6-98ed-42a5-99a1-b1399de51400", "829b3124-77fb-465c-83bb-7bba5f644b43"
WARD = "f1c871a7-c4a8-4bec-a58f-ab3630e0de13"
HZ1, HZ2 = "95034042-75c2-481c-acd4-42900a086e89", "c13c65f3-82cb-4ad2-b414-102be27723da"
PK1, PK2 = "75834932-a25b-45f9-b2be-03d4c14bbde0", "30072fe4-af87-4e6b-bd92-802d347bfdeb"
ARUN, SURESH = "475612d3-665d-4c63-b386-91201b86649f", "de81496b-5017-4992-8ec7-063397f9a674"
OFFICE = "4a499d41-b863-47b7-b8d9-c91e7e41e17d"
VEH_REAL = None  # looked up


async def main():
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    if "--cleanup" in sys.argv:
        st = json.load(open(STATE))
        print("del cust", (await db.customers.delete_many({"id": {"$in": st["customers"]}})).deleted_count)
        print("del sr", (await db.service_requests.delete_many({"id": {"$in": st["srs"]}})).deleted_count)
        print("del tasks", (await db.tasks.delete_many({"service_request_id": {"$in": st["srs"]}})).deleted_count)
        print("del vehicle", (await db.vehicles.delete_many({"id": {"$in": st["vehicles"]}})).deleted_count)
        return
    real_veh = await db.vehicles.find_one({"tenant_id": TID, "vehicle_no": "KL 21 M 5374"}, {"_id": 0, "id": 1})
    today = datetime.now(timezone.utc).date()
    mon = today - timedelta(days=today.weekday())
    day = lambda i: (mon + timedelta(days=i)).isoformat()
    now = datetime.now(timezone.utc).isoformat()
    # TEST vehicle (4-wheeler) so suitable-first sorting is observable
    tv = str(uuid.uuid4())
    await db.vehicles.insert_one({"id": tv, "tenant_id": TID, "vehicle_no": "TEST_KL01 4W 311", "type": "4_wheeler",
                                  "status": "active", "capacity_kg": 900, "created_at": now})
    loc = {"lat": 8.524, "lng": 76.937}
    custs_def = [
        # name, vehicle_access, vehicle_type, district, lsgd, zone, package, field staff, office staff
        ("A", True, "two_wheeler", DIST_TVM, LSGD_TVM, HZ1, PK1, ARUN, OFFICE),
        ("B", True, "four_wheeler", DIST_TVM, LSGD_ATT, HZ2, PK2, SURESH, None),
        ("C", False, None, DIST_EKM, LSGD_KOCHI, None, PK1, None, None),
    ]
    cids = {}
    for i, (n, va, vt, d, l, z, p, fs, os_) in enumerate(custs_def):
        cid = str(uuid.uuid4()); cids[n] = cid
        await db.customers.insert_one({
            "id": cid, "tenant_id": TID, "name": f"TEST_SRF Cust{n}", "phone": f"+91900000311{i}",
            "email": f"test_iter311_{i}@example.com", "customer_code": f"TEST311{n}", "status": "active",
            "vehicle_access": va, "vehicle_type": vt, "district_id": d, "lsgd_id": l, "zone_id": z, "ward_id": WARD,
            "package_id": p, "responsible_field_staff_id": fs,
            "responsible_field_staff_name": {ARUN: "Arun Kumar", SURESH: "Suresh T"}.get(fs),
            "responsible_office_staff_id": os_, "responsible_office_staff_name": "Office Staff" if os_ else None,
            "location": loc, "auto_schedule": False, "whatsapp_opt_in": False, "created_at": now})
    srs = {}
    base = {"tenant_id": TID, "source": "customer_app", "priority": "NORMAL", "service_category": "TEST_Bio waste",
            "description": "TEST iter311", "created_at": now, "events": [], "deleted_at": None}
    sr_def = [
        # key, cust, status, preferred, scheduled, extra
        ("new_mon", "A", "NEW", day(0), None, {}),
        ("sched_wed", "B", "SCHEDULED", day(1), day(2), {"scheduled_slot": "09:00-11:00", "assigned_staff_id": SURESH,
                                                          "assigned_staff_name": "Suresh T", "assigned_vehicle_id": real_veh["id"],
                                                          "assigned_vehicle_no": "KL 21 M 5374"}),
        ("done_fri", "C", "COMPLETED", day(4), None, {"completed_at": (datetime.combine(mon + timedelta(days=4), datetime.min.time(), timezone.utc) + timedelta(hours=6)).isoformat(),
                                                      "assigned_staff_id": ARUN, "assigned_staff_name": "Arun Kumar",
                                                      "invoice_no": "TEST-INV-311"}),
        ("prepaid_sun", "A", "NEW", day(6), None, {"paid_upfront": True, "prepaid_amount": 250}),
        ("to_sched_thu", "A", "NEW", day(3), None, {"preferred_slot": "10:00-12:00"}),
    ]
    for i, (k, c, st, pref, sch, extra) in enumerate(sr_def):
        sid = str(uuid.uuid4()); srs[k] = sid
        doc = dict(base, id=sid, request_no=f"TEST-SR-311-{i}", customer_id=cids[c],
                   customer_name=f"TEST_SRF Cust{c}", customer_phone=f"+91900000311{'ABC'.index(c)}",
                   status=st, preferred_date=pref, scheduled_date=sch)
        doc.update(extra)
        await db.service_requests.insert_one(doc)
    st = {"customers": list(cids.values()), "srs": list(srs.values()), "sr": srs, "cust": cids,
          "vehicles": [tv], "test_vehicle": tv, "real_vehicle": real_veh["id"], "days": [day(i) for i in range(7)]}
    json.dump(st, open(STATE, "w"))
    print(json.dumps(st, indent=1))

asyncio.run(main())
