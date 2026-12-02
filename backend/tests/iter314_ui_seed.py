# Iter 314 UI seed: TEST_ customers with GPS, TEST_ZRA customer batch (60 bags), 3 challans assigned to field staff
# Suresh T, and 3 partner delivery tasks with delivery_lat/lng. Writes /tmp/iter314_ui.json. `--cleanup` removes all of it.
import asyncio, json, sys, random, os
import requests, jwt
from core import db, create_access_token, new_id, now_iso
from service_partners_routes import create_service_partner_token

TID = "tenant_rescigo_default"
STATE = "/tmp/iter314_ui.json"
API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
PTS = [("A", 10.60, 76.30), ("B", 10.53, 76.22), ("C", 10.56, 76.26)]  # far, near, mid from (10.52, 76.21)


async def seed():
    u = await db.users.find_one({"role": "superadmin", "tenant_id": TID, "is_active": {"$ne": False}}, {"_id": 0, "password_hash": 0})
    tok = create_access_token(u["id"], u["email"], u["role"], u["tenant_id"])
    h = {"Authorization": f"Bearer {tok}"}
    staff_tok = open("/app/memory/.staff_tok").read().strip()
    staff_id = jwt.decode(staff_tok, options={"verify_signature": False})["sub"]
    sfx = random.randint(1000, 9999)
    cust_ids = []
    for tag, la, ln in PTS:
        cid = new_id()
        await db.customers.insert_one({"id": cid, "tenant_id": TID, "name": f"TEST_RouteCust{tag}{sfx}",
                                       "phone": f"90000{sfx}{ord(tag) % 10}", "customer_code": f"TESTRC{sfx}{tag}",
                                       "status": "approved", "latitude": la, "longitude": ln,
                                       "address": f"TEST addr {tag}", "created_at": now_iso()})
        cust_ids.append(cid)
    start = random.randint(100000, 800000)
    b = requests.post(f"{API}/qr-batches", headers=h, json={
        "waste_category": "BMW", "colour_code": "yellow", "prefix": "ZRA", "start_number": start,
        "count": 60, "price_per_bag": 5, "batch_label": f"TEST_ZRA batch {sfx}"}).json()
    challans = []
    for i, cid in enumerate(cust_ids):
        r = requests.post(f"{API}/qr-bags/assign-range", headers=h, json={
            "customer_id": cid, "batch_id": b["id"], "start_number": start + 40 + i * 5, "count": 5}).json()
        challans.append(r["challan_id"] if "challan_id" in r else r.get("challan", {}).get("id") or r.get("id"))
    # find challan ids by customer
    ch_ids = [c["id"] async for c in db.delivery_challans.find({"customer_id": {"$in": cust_ids}}, {"_id": 0, "id": 1})]
    ba = requests.post(f"{API}/delivery-challans/bulk-assign", headers=h, json={
        "challan_ids": ch_ids, "assignee_kind": "field_staff", "assignee_id": staff_id,
        "delivery_date": __import__("datetime").date.today().isoformat()}).json()
    # partner tasks
    pu = await db.service_partner_users.find_one({"partner_id": "2954eaef-0159-48e9-a3a6-c9c4f4cb81b4", "is_active": {"$ne": False}}, {"_id": 0})
    ptok = create_service_partner_token(pu["id"], pu["partner_id"], pu.get("email"), TID)
    task_ids = []
    for tag, la, ln in PTS:
        t = new_id()
        await db.delivery_tasks.insert_one({"id": t, "tenant_id": TID, "partner_id": pu["partner_id"], "order_id": None,
                                            "order_no": f"TEST_ORD{sfx}{tag}", "customer_name": f"TEST_PCust{tag}",
                                            "delivery_address": f"TEST paddr {tag}", "amount_to_collect": 0,
                                            "items_summary": [], "status": "pending", "otp": "123456", "events": [],
                                            "gps_pings": [], "delivery_lat": la, "delivery_lng": ln,
                                            "created_at": now_iso(), "updated_at": now_iso()})
        task_ids.append(t)
    json.dump({"token": tok, "user": u, "staff_tok": staff_tok, "staff_id": staff_id, "ptok": ptok, "bid": b["id"],
               "start": start, "cust_ids": cust_ids, "cust_names": [f"TEST_RouteCust{t}{sfx}" for t, _, _ in PTS],
               "challan_ids": ch_ids, "task_ids": task_ids, "bulk": ba}, open(STATE, "w"), default=str)
    print("seeded", b["id"], start, ch_ids, ba, task_ids)


async def cleanup():
    s = json.load(open(STATE))
    r1 = await db.delivery_challans.delete_many({"customer_id": {"$in": s["cust_ids"]}})
    r2 = await db.qr_bags.delete_many({"batch_id": s["bid"]})
    await db.qr_batches.delete_one({"id": s["bid"]})
    await db.invoices.delete_many({"customer_id": {"$in": s["cust_ids"]}})
    await db.customers.delete_many({"id": {"$in": s["cust_ids"]}})
    await db.delivery_tasks.delete_many({"id": {"$in": s["task_ids"]}})
    print("cleaned", r1.deleted_count, r2.deleted_count)


asyncio.run(cleanup() if "--cleanup" in sys.argv else seed())
