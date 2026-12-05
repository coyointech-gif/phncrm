# Iter 319 UI fixture — TEST_ customer with unpaid invoices + customer_app SR (today) + admin/customer tokens.
# Usage: python ui_fixture_iter319_dues.py seed|clean   (state in /tmp/iter319_ui.json)
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
sys.path.insert(0, "/app/backend")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
T = "tenant_rescigo_default"
PKG = "30072fe4-af87-4e6b-bd92-802d347bfdeb"
STATE = "/tmp/iter319_ui.json"
now = datetime.now(timezone.utc) + timedelta(hours=5.5)
d = lambda off: (now + timedelta(days=off)).date().isoformat()


def seed():
    from core import create_access_token, create_customer_token
    run = uuid.uuid4().hex[:6]
    cid = f"TEST_cust_i319ui_{run}"
    phone = "85" + str(uuid.uuid4().int)[:8]
    cust = {"id": cid, "tenant_id": T, "name": f"TEST_DueUI {run}", "phone": phone, "status": "active",
            "customer_code": f"TESTDUE{run}", "package_id": PKG, "address": "TEST addr",
            "latitude": 10.52, "longitude": 76.21, "location": {"lat": 10.52, "lng": 76.21},
            "created_at": datetime.now(timezone.utc).isoformat()}
    db.customers.insert_one(cust)
    invs = []
    for amt, off, sd in ((1500.0, -12, "2026-03-05"), (700.0, -4, "2026-03-20")):
        iid = f"TEST_inv_i319ui_{uuid.uuid4().hex[:8]}"
        db.invoices.insert_one({"id": iid, "tenant_id": T, "invoice_no": f"TEST-DUE-{iid[-6:]}", "customer_id": cid,
                                "customer": {"name": cust["name"], "phone": phone}, "total": amt, "balance_due": amt,
                                "payment_status": "unpaid", "status": "issued", "date": d(off), "service_date": sd,
                                "items": [], "created_at": datetime.now(timezone.utc).isoformat()})
        invs.append(iid)
    sid = str(uuid.uuid4())
    db.service_requests.insert_one({
        "id": sid, "tenant_id": T, "request_no": f"TEST_DUE{run}", "customer_id": cid, "customer_name": cust["name"],
        "customer_phone": phone, "status": "NEW", "source": "customer_app", "service_category": "D-BMW",
        "priority": "NORMAL", "preferred_date": d(0), "deleted_at": None,
        "created_at": datetime.now(timezone.utc).isoformat()})
    u = db.users.find_one({"role": "superadmin", "tenant_id": T, "deleted_at": None}, {"_id": 0})
    st = {"cid": cid, "phone": phone, "name": cust["name"], "invs": invs, "sr": sid, "run": run,
          "admin_token": create_access_token(u["id"], u["email"], u["role"], T),
          "admin_user": {k: u.get(k) for k in ("id", "email", "role", "tenant_id", "name")},
          "cust_token": create_customer_token(cid, phone, T),
          "cust_user": {"id": cid, "name": cust["name"], "phone": phone, "status": "active", "tenant_id": T}}
    json.dump(st, open(STATE, "w"))
    print(json.dumps({k: st[k] for k in ("cid", "sr", "invs", "run")}))


def clean():
    s = json.load(open(STATE))
    for coll in ("tasks", "notifications", "customer_popups"):
        db[coll].delete_many({"service_request_id": s["sr"]})
    db.service_requests.delete_many({"customer_id": s["cid"], "tenant_id": T})
    db.invoices.delete_many({"id": {"$in": s["invs"]}})
    db.customers.delete_one({"id": s["cid"]})
    print("cleaned")


if __name__ == "__main__":
    {"seed": seed, "clean": clean}[sys.argv[1]]()
