# Helper for UI test: `setup` creates TEST_ batch + TEST_ customer; `cleanup` removes them by recorded ids
import json, os, random, sys, uuid
import requests
from pymongo import MongoClient

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
SA = {"Authorization": "Bearer " + open("/app/memory/.sa_tok").read().strip()}
TID = "tenant_rescigo_default"
STATE = "/tmp/qs_ui_state.json"
mdb = MongoClient("mongodb://localhost:27017")["test_database"]

if sys.argv[1] == "setup":
    start = random.randint(100000, 900000)
    r = requests.post(f"{API}/qr-batches", headers=SA, json={"waste_category": "BMW", "colour_code": "yellow",
                      "prefix": "TQU", "start_number": start, "count": 60, "price_per_bag": 10,
                      "batch_label": "TEST_QS UI batch"})
    r.raise_for_status()
    cid = str(uuid.uuid4())
    mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": "TEST_UI Store Buyer", "phone": "9000000777",
                              "customer_code": "TESTQSUI", "status": "active", "address": "TEST addr"})
    st = {"bid": r.json()["id"], "cid": cid, "start": start}
    json.dump(st, open(STATE, "w"))
    print(st)
else:
    st = json.load(open(STATE))
    ch = [c["id"] for c in mdb.delivery_challans.find({"customer_id": st["cid"]}, {"id": 1})]
    print("challans", mdb.delivery_challans.delete_many({"id": {"$in": ch}}).deleted_count)
    print("inv", mdb.invoices.delete_many({"customer_id": st["cid"], "source": "qr_store_sale"}).deleted_count)
    print("pk", mdb.qr_packets.delete_many({"batch_id": st["bid"]}).deleted_count)
    print("bags", mdb.qr_bags.delete_many({"batch_id": st["bid"]}).deleted_count)
    print("batch", mdb.qr_batches.delete_many({"id": st["bid"]}).deleted_count)
    print("cust", mdb.customers.delete_many({"id": st["cid"]}).deleted_count)
