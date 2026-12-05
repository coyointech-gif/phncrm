# Iter 320 UI fixture — 2 TEST_ customers (active 2W with dues + pre-made due link so no LIVE Razorpay call; inactive 4W).
# Usage: python ui_fixture_iter320_duelink.py seed|clean   (state in /tmp/iter320_ui.json)
import json
import os
import sys
import uuid

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
sys.path.insert(0, "/app/backend")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
T = "tenant_rescigo_default"
STATE = "/tmp/iter320_ui.json"


def seed():
    from core import create_access_token
    run = uuid.uuid4().hex[:6]
    a, b = f"TEST_cust_i320ui_a{run}", f"TEST_cust_i320ui_b{run}"
    db.customers.insert_many([
        {"id": a, "tenant_id": T, "name": f"TEST_DueMap A {run}", "phone": "9000000000", "status": "active",
         "customer_code": f"TESTDMA{run}", "latitude": 10.52, "longitude": 76.21, "vehicle_type": "two_wheeler",
         "created_at": "2026-12-06T00:00:00+00:00"},
        {"id": b, "tenant_id": T, "name": f"TEST_DueMap B {run}", "phone": "9000000001", "status": "inactive",
         "customer_code": f"TESTDMB{run}", "latitude": 9.95, "longitude": 76.30, "vehicle_type": "4_wheeler",
         "created_at": "2026-12-06T00:00:00+00:00"}])
    invs = []
    for tot, dt in ((400.0, "2026-10-01"), (250.0, "2026-11-15")):
        iid = f"TEST_inv_i320ui_{uuid.uuid4().hex[:8]}"
        db.invoices.insert_one({"id": iid, "tenant_id": T, "customer_id": a, "invoice_no": f"TEST-{iid[-6:]}",
                                "date": dt, "total": tot, "balance_due": tot, "payment_status": "unpaid",
                                "status": "issued", "customer": {"name": "TEST"}})
        invs.append(iid)
    lid = f"plink_TESTui{run}"
    db.due_pay_links.insert_one({"id": f"TEST_dl_ui{run}", "tenant_id": T, "customer_id": a, "link_id": lid,
                                 "short_url": f"https://rzp.io/TEST/{lid}", "amount": 650.0, "invoice_ids": invs,
                                 "status": "created", "created_at": "2026-12-06T00:00:00"})
    u = db.users.find_one({"role": "superadmin", "tenant_id": T, "deleted_at": None}, {"_id": 0, "password_hash": 0})
    tok = create_access_token(u["id"], u["email"], u["role"], u["tenant_id"])
    st = {"a": a, "b": b, "run": run, "invs": invs, "lid": lid, "token": tok,
          "user": {k: u.get(k) for k in ("id", "email", "role", "tenant_id", "name")}}
    json.dump(st, open(STATE, "w"))
    from service_delay import invalidate  # noqa: F401 (cache is in server process; TTL handles it)
    print(json.dumps({k: v for k, v in st.items() if k != "token"}))


def clean():
    st = json.load(open(STATE))
    db.invoices.delete_many({"id": {"$in": st["invs"]}})
    db.customers.delete_many({"id": {"$in": [st["a"], st["b"]]}})
    db.due_pay_links.delete_many({"link_id": st["lid"]})
    print("cleaned")


if __name__ == "__main__":
    seed() if sys.argv[1] == "seed" else clean()
