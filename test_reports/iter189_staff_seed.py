"""Iter189 FE staff-app seed addendum:
 - re-seed iter187 base (staff/customer/task/bags)
 - add a delivery_challan (status=assigned) for the customer TODAY so
   ctx.pending_bag_delivery is populated
 - add one assigned bag WITHOUT waste_type_id so the ScanModal shows the
   full (primary-filtered) included list
Usage: python iter189_staff_seed.py seed|cleanup|info
"""
import asyncio
import json
import sys
from datetime import date, datetime, timezone

from dotenv import dotenv_values
from motor.motor_asyncio import AsyncIOMotorClient

be = dotenv_values("/app/backend/.env")
TID = "tenant_rescigo_default"
PFX = "TEST187"
STAFF = f"{PFX}-STAFF"
CUST = f"{PFX}-CUST"
CHALLAN = "TEST189-CHALLAN"
NOWT_BAG = "TEST187BAGNOWT"


async def main(mode):
    mc = AsyncIOMotorClient(be["MONGO_URL"])
    db = mc[be["DB_NAME"]]
    today = date.today().isoformat()
    now = datetime.now(timezone.utc)

    if mode == "cleanup":
        for coll, q in ((db.delivery_challans, {"id": CHALLAN}),
                        (db.qr_bags, {"qr_code": NOWT_BAG})):
            r = await coll.delete_many(q)
            print(coll.name, "deleted", r.deleted_count)
        mc.close()
        return

    if mode == "info":
        cust = await db.customers.find_one({"id": CUST}, {"_id": 0, "primary_waste_types": 1})
        wts = await db.waste_types.find({"tenant_id": TID}, {"_id": 0, "id": 1, "waste_name": 1, "category": 1}).to_list(500)
        prim = (cust or {}).get("primary_waste_types") or []
        pw = [w for w in wts if w["id"] in prim]
        cat = pw[0]["category"] if pw else None
        same = [w for w in wts if w["category"] == cat]
        print(json.dumps({"primary": pw, "category": cat,
                          "same_cat_count": len(same),
                          "same_cat": [w["waste_name"] for w in same]}, indent=1))
        mc.close()
        return

    await db.delivery_challans.replace_one({"id": CHALLAN}, {
        "id": CHALLAN, "tenant_id": TID, "challan_no": "CH-TEST189-01",
        "assigned_staff_id": STAFF, "customer_id": CUST,
        "delivery_date": today, "status": "assigned", "count": 3,
        "bag_count": 3, "created_at": now.isoformat(),
    }, upsert=True)

    cust = await db.customers.find_one({"id": CUST}, {"_id": 0, "primary_waste_types": 1})
    prim = (cust or {}).get("primary_waste_types") or []
    wt = await db.waste_types.find_one({"tenant_id": TID, "id": prim[0]}, {"_id": 0}) if prim else None
    cat = wt["category"] if wt else None

    await db.qr_bags.replace_one({"qr_code": NOWT_BAG}, {
        "id": "TEST189-BAG-NOWT", "tenant_id": TID, "qr_code": NOWT_BAG,
        "seq": 99, "prefix": PFX, "status": "assigned",
        "color": "Yellow", "bag_type": "reusable",
        "waste_type_id": None, "waste_category": cat, "waste_name": None,
        "customer_id": CUST, "assigned_at": now.isoformat(), "task_id": None,
    }, upsert=True)
    print(json.dumps({"seeded": True, "challan": CHALLAN, "nowt_bag": NOWT_BAG,
                      "primary": prim, "category": cat}, indent=1))
    mc.close()


asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "seed"))
