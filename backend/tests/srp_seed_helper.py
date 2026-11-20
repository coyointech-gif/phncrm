# SR Route Planner test data helper: `seed` creates TEST_ customers/staff/SRs; `cleanup` deletes only what was created (by id)
import asyncio
import json
import sys
import os
import uuid
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dotenv import load_dotenv  # noqa: E402
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
from core import db, create_access_token, create_customer_token  # noqa: E402

SEED = "/tmp/srp_seed.json"
TID = "tenant_rescigo_default"
DATE = "2026-11-23"


def nid():
    return str(uuid.uuid4())


async def seed():
    now = datetime.now(timezone.utc).isoformat()
    admin = await db.users.find_one({"email": "hello.reactdm@gmail.com"}, {"_id": 0})
    staff_a, staff_b = nid(), nid()
    for sid, nm, ph in ((staff_a, "TEST_SRP Staff A", "9999900001"), (staff_b, "TEST_SRP Staff B", "9999900002")):
        await db.field_staff.insert_one({"id": sid, "tenant_id": TID, "name": nm, "phone": ph,
                                         "status": "active", "created_at": now})
    await db.staff_tracking.insert_one({"staff_id": staff_a, "tenant_id": TID, "activity": "active",
                                        "latitude": 10.53, "longitude": 76.22, "updated_at": now, "_test": True})
    pts = [(10.55, 76.25), (10.50, 76.20), (10.60, 76.30), (10.52, 76.215)]
    custs, srs = [], []
    for i, (la, ln) in enumerate(pts):
        cid = nid()
        custs.append(cid)
        await db.customers.insert_one({"id": cid, "tenant_id": TID, "name": f"TEST_SRP Cust {i}",
                                       "phone": f"99999000{10 + i}", "latitude": la, "longitude": ln,
                                       "created_at": now})
    # no-GPS customer
    nogps = nid()
    custs.append(nogps)
    await db.customers.insert_one({"id": nogps, "tenant_id": TID, "name": "TEST_SRP NoGPS",
                                   "phone": "9999900099", "created_at": now})
    for i, cid in enumerate(custs):
        rid = nid()
        st = "SCHEDULED" if i == 3 else "NEW"
        doc = {"id": rid, "tenant_id": TID, "request_no": f"TEST_SRP{i}", "customer_id": cid,
               "customer_name": f"TEST_SRP Cust {i}", "customer_phone": f"99999000{10 + i}",
               "source": "customer_app", "status": st, "preferred_date": DATE, "service_category": "TEST",
               "created_at": now, "deleted_at": None, "invoice_id": None, "invoice_no": None}
        if st == "SCHEDULED":
            doc.update(scheduled_date=DATE, scheduled_slot="10:00", assigned_staff_id=staff_b,
                       assigned_staff_name="TEST_SRP Staff B")
        await db.service_requests.insert_one(doc)
        srs.append(rid)
    out = {"admin_token": create_access_token(admin["id"], admin["email"], admin["role"], admin["tenant_id"]),
           "admin_user": {k: admin.get(k) for k in ("id", "email", "name", "role", "tenant_id")},
           "cust_token": create_customer_token(custs[0], "9999900010", TID),
           "staff_a": staff_a, "staff_b": staff_b, "customers": custs, "srs": srs, "date": DATE}
    json.dump(out, open(SEED, "w"))
    print(json.dumps({k: v for k, v in out.items() if "token" not in k}, indent=1))


async def cleanup():
    s = json.load(open(SEED))
    srs = s["srs"]
    extra = json.load(open("/tmp/srp_extra.json")) if os.path.exists("/tmp/srp_extra.json") else {}
    r = {}
    r["tasks"] = (await db.tasks.delete_many({"service_request_id": {"$in": srs}})).deleted_count
    r["popups"] = (await db.customer_popups.delete_many({"service_request_id": {"$in": srs}})).deleted_count
    r["resched"] = (await db.sr_reschedule_history.delete_many({"service_request_id": {"$in": srs}})).deleted_count
    r["reassign"] = (await db.sr_reassign_history.delete_many({"service_request_id": {"$in": srs}})).deleted_count
    r["notifs"] = (await db.notifications.delete_many({"service_request_id": {"$in": srs}})).deleted_count
    r["plans"] = (await db.sr_route_plans.delete_many({"staff_id": {"$in": [s["staff_a"], s["staff_b"]]}})).deleted_count
    r["srs"] = (await db.service_requests.delete_many({"id": {"$in": srs}})).deleted_count
    r["custs"] = (await db.customers.delete_many({"id": {"$in": s["customers"]}})).deleted_count
    r["staff"] = (await db.field_staff.delete_many({"id": {"$in": [s["staff_a"], s["staff_b"]]}})).deleted_count
    r["track"] = (await db.staff_tracking.delete_many({"staff_id": {"$in": [s["staff_a"], s["staff_b"]]}})).deleted_count
    r["depots"] = (await db.route_depots.delete_many({"id": {"$in": extra.get("depots", [])}})).deleted_count
    print(r)


if __name__ == "__main__":
    asyncio.run(seed() if sys.argv[1] == "seed" else cleanup())
