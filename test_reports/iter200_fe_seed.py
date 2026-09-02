"""Iter200 FE helper.

Usage:
  python iter200_fe_seed.py tokens          -> admin + customer tokens/users JSON
  python iter200_fe_seed.py flag on|off     -> toggle tenant pay_and_book flag
  python iter200_fe_seed.py pick            -> an SR id that has task + invoice
  python iter200_fe_seed.py paid <sr_id>    -> mark SR paid (simulates verify)
  python iter200_fe_seed.py cleanup         -> delete TEST_iter200 SRs
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

import requests
from dotenv import dotenv_values
from pymongo import MongoClient

B = dotenv_values("/app/frontend/.env")["REACT_APP_BACKEND_URL"].rstrip("/")
be = dotenv_values("/app/backend/.env")
mc = MongoClient(be["MONGO_URL"])
db = mc[be["DB_NAME"]]
TID = "tenant_rescigo_default"
mode = sys.argv[1]

if mode == "tokens":
    out = subprocess.run(["python", "/app/test_reports/iter179_seed.py", "token"],
                         capture_output=True, text=True, timeout=180)
    admin = json.loads([l for l in out.stdout.splitlines() if l.startswith("{")][-1])
    r = requests.post(f"{B}/api/public/customer/login/otp",
                      json={"phone": "9019069059"}, timeout=60)
    otp = r.json()["dev_otp"]
    v = requests.post(f"{B}/api/public/customer/login/verify",
                      json={"phone": "9019069059", "otp": otp}, timeout=60).json()
    print(json.dumps({"admin": admin,
                      "cust_token": v["token"], "cust_user": v["customer"]}))
elif mode == "flag":
    on = sys.argv[2] == "on"
    db.feature_flags.update_one({"tenant_id": TID},
                                {"$set": {f"features.pay_and_book": on}}, upsert=True)
    print("pay_and_book =", on)
elif mode == "pick":
    q = {"tenant_id": TID, "task_id": {"$ne": None}, "invoice_id": {"$ne": None}}
    for d in db.service_requests.find(q, {"_id": 0, "id": 1, "request_no": 1,
                                          "task_id": 1, "invoice_id": 1,
                                          "paid_upfront": 1, "source": 1}).limit(5):
        print(json.dumps(d))
elif mode == "paid":
    now = datetime.now(timezone.utc).isoformat()
    print(db.service_requests.update_one(
        {"id": sys.argv[2]},
        {"$set": {"paid_upfront": True, "payment_status": "paid", "paid_at": now,
                  "payment_source": "pay_and_book_razorpay",
                  "razorpay_payment_id": "pay_TESTiter200"}}).modified_count)
elif mode == "cleanup":
    print(db.service_requests.delete_many({"description": "TEST_iter200"}).deleted_count)
mc.close()
