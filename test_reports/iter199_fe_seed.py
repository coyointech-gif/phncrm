"""Create one customer_app SR (paid_upfront + extra charge) for FE testing.
Usage: python iter199_fe_seed.py create | delete <sr_id>
"""
import json
import os
import random
import sys

import requests
from dotenv import dotenv_values
from pymongo import MongoClient

B = dotenv_values("/app/frontend/.env")["REACT_APP_BACKEND_URL"].rstrip("/")
be = dotenv_values("/app/backend/.env")
PKG = "8cd167ba-21e7-4c52-aa5f-a5a4657db2d8"


def cust_token():
    r = requests.post(f"{B}/api/public/customer/login/otp", json={"phone": "9019069059"}, timeout=60)
    otp = r.json()["dev_otp"]
    v = requests.post(f"{B}/api/public/customer/login/verify",
                      json={"phone": "9019069059", "otp": otp}, timeout=60)
    return v.json()["token"]


def create():
    t = cust_token()
    h = {"Authorization": f"Bearer {t}"}
    charges = requests.get(f"{B}/api/me/extra-charges-list", headers=h, timeout=60).json()
    pick = charges[0]["id"]
    for _ in range(8):
        d = f"2026-12-{random.randint(1,28):02d}"
        r = requests.post(f"{B}/api/me/service-requests", headers=h, timeout=90, json={
            "service_category_type": "home_service", "service_category": "bulk_pickup",
            "package_id": PKG, "address": "TEST_iter199 FE", "priority": "NORMAL",
            "preferred_date": d, "description": "TEST_iter199 FE",
            "paid_upfront": True, "extra_charge_ids": [pick],
        })
        if r.status_code == 200:
            sr = r.json()
            print(json.dumps({"id": sr["id"], "request_no": sr["request_no"],
                              "extra_charges": sr["extra_charges"],
                              "extra_charges_total": sr["extra_charges_total"],
                              "package_name": sr["package_name"],
                              "package_price": sr["package_price"]}))
            return
    print("FAILED", r.status_code, r.text[:300])


def delete(sr_id):
    c = MongoClient(be["MONGO_URL"])
    db = c[be["DB_NAME"]]
    print(db.service_requests.delete_many({"id": sr_id}).deleted_count)


if __name__ == "__main__":
    if sys.argv[1] == "create":
        create()
    else:
        delete(sys.argv[2])
