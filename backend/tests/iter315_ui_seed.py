# Iter 315 UI seed: TEST_ZGU customer batch (10 bags, no cost) + 1 assigned challan inserted directly (no Razorpay link),
# TEST_ customer (no phone). Writes /tmp/iter315_ui.json. `--cleanup` removes everything created (by id) incl. UI-made batches.
import json, os, random, sys, uuid, requests
from pymongo import MongoClient
from core import create_access_token, create_customer_token, now_iso

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
TID = "tenant_rescigo_default"
STATE = "/tmp/iter315_ui.json"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def seed():
    u = mdb.users.find_one({"role": "superadmin", "tenant_id": TID, "is_active": {"$ne": False},
                            "deleted_at": {"$in": [None, ""]}}, {"_id": 0, "password_hash": 0})
    tok = create_access_token(u["id"], u["email"], u["role"], u["tenant_id"])
    h = {"Authorization": f"Bearer {tok}"}
    start = random.randint(100000, 899999)
    b = requests.post(f"{API}/qr-batches", headers=h, json={
        "waste_category": "BMW", "colour_code": "yellow", "prefix": "ZGU", "start_number": start, "count": 10,
        "price_per_bag": 10, "batch_label": f"TEST_ZGU {start}", "gst_rate": 18, "gst_inclusive": True,
        "cost_per_bag": 0}).json()
    cid = str(uuid.uuid4())
    mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": "TEST_ZGU Customer", "phone": "", "email": "",
                              "status": "approved", "customer_code": f"TESTZGU{start % 1000}", "address": "TEST"})
    bags = list(mdb.qr_bags.find({"batch_id": b["id"]}, {"_id": 0, "id": 1, "qr_code": 1}).sort("seq", 1))[:5]
    mdb.qr_bags.update_many({"id": {"$in": [x["id"] for x in bags]}}, {"$set": {"status": "assigned", "customer_id": cid}})
    chid = str(uuid.uuid4())
    mdb.delivery_challans.insert_one({"id": chid, "tenant_id": TID, "challan_no": f"TEST-DC-{start}", "customer_id": cid,
                                      "customer_name": "TEST_ZGU Customer", "bag_ids": [x["id"] for x in bags],
                                      "first_code": bags[0]["qr_code"], "last_code": bags[-1]["qr_code"], "count": 5,
                                      "waste_category": "BMW", "colour_code": "yellow", "price_per_bag": 10,
                                      "total_cost": 50, "status": "assigned", "delivery_pin": "123456",
                                      "created_at": now_iso()})
    ctok = create_customer_token(cid, "", TID)
    json.dump({"token": tok, "user": u, "bid": b["id"], "start": start, "cid": cid, "chid": chid, "ctok": ctok,
               "staff_tok": open("/app/memory/.staff_tok").read().strip()}, open(STATE, "w"), default=str)
    print("seeded", b["id"], chid, cid)


def cleanup():
    s = json.load(open(STATE))
    bids = [s["bid"]] + [x["id"] for x in mdb.qr_batches.find({"label": {"$regex": "^TEST_ZGUI"}}, {"id": 1})]
    mdb.expenses.delete_many({"linked_source": "qr_batch", "linked_source_id": {"$in": bids}})
    mdb.qr_bags.delete_many({"batch_id": {"$in": bids}})
    mdb.qr_batches.delete_many({"id": {"$in": bids}})
    mdb.delivery_challans.delete_many({"id": s["chid"]})
    mdb.bag_requests.delete_many({"customer_id": s["cid"]})
    mdb.customers.delete_many({"id": s["cid"]})
    print("cleaned", bids)


cleanup() if "--cleanup" in sys.argv else seed()
