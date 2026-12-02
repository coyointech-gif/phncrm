# Iter 315: refresh-payment on a cancelled Razorpay link flips awaiting_payment -> payment_failed (no new link minted)
import os, sys, uuid, requests
from pymongo import MongoClient
from core import create_customer_token

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
TID = "tenant_rescigo_default"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
plid = sys.argv[1]
cid, rid = str(uuid.uuid4()), str(uuid.uuid4())
mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": "TEST_ZG Refresh", "phone": "", "status": "approved"})
mdb.bag_requests.insert_one({"id": rid, "tenant_id": TID, "customer_id": cid, "status": "awaiting_payment",
                             "payment_status": "unpaid", "rzp_payment_link_id": plid, "request_no": "TEST_BR"})
try:
    h = {"Authorization": f"Bearer {create_customer_token(cid, '', TID)}"}
    r = requests.post(f"{API}/me/bag-requests/{rid}/refresh-payment", headers=h)
    print(r.status_code, r.json())
    print("status now:", mdb.bag_requests.find_one({"id": rid})["status"])
finally:
    mdb.bag_requests.delete_one({"id": rid}); mdb.customers.delete_one({"id": cid})
