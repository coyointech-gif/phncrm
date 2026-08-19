"""Seed / cleanup fixtures for iteration 170 frontend Playwright testing.

usage: python seed_iter170_fe.py seed|clean
"""
import json
import sys
from datetime import date, datetime, timezone

import requests
from dotenv import dotenv_values
from pymongo import MongoClient

fe = dotenv_values("/app/frontend/.env")
be = dotenv_values("/app/backend/.env")
API = fe["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
db = MongoClient(be["MONGO_URL"])[be["DB_NAME"]]

SAM_ID = "7a11c9d5-8baa-455b-86d5-d510cfe21ee8"
SAM_PHONE = "9447739059"
TENANT = "tenant_rescigo_default"
PFX = "FE170_"
TODAY = date.today().isoformat()


def now():
    return datetime.now(timezone.utc).isoformat()


def token():
    r = requests.post(f"{API}/public/staff/login/otp", json={"phone": SAM_PHONE}, timeout=30)
    otp = r.json()["dev_otp"]
    v = requests.post(f"{API}/public/staff/login/verify",
                      json={"phone": SAM_PHONE, "otp": otp}, timeout=30).json()
    return v["token"], v["staff"]


def clean():
    db.tasks.delete_many({"source": PFX})
    db.qr_bags.delete_many({"qr_code": {"$regex": f"^{PFX}"}})
    db.drop_locations.delete_many({"id": {"$regex": f"^{PFX}"}})
    print("cleaned")


def seed():
    clean()
    cust = db.customers.find_one({"tenant_id": TENANT,
                                  "responsible_field_staff_id": SAM_ID,
                                  "phone": {"$exists": True, "$ne": None}},
                                 {"_id": 0, "id": 1, "name": 1, "phone": 1,
                                  "latitude": 1, "longitude": 1})
    assert cust, "no customer with phone for sam"
    tid = PFX + "task"
    db.tasks.insert_one({
        "id": tid, "tenant_id": TENANT, "customer_id": cust["id"],
        "customer_name": cust.get("name"), "date": TODAY, "status": "in_progress",
        "assigned_staff_id": SAM_ID,
        "latitude": cust.get("latitude") or 8.4668,
        "longitude": cust.get("longitude") or 77.0022,
        "priority": "NORMAL", "start_time": now(), "created_at": now(),
        "source": PFX,
    })
    bags = []
    for i in range(3):
        bags.append({"id": f"{PFX}bag{i}", "tenant_id": TENANT,
                     "qr_code": f"{PFX}QR{i}", "seq": i + 1,
                     "customer_id": cust["id"], "status": "delivered",
                     "weight_kg": 1.25, "color": "yellow",
                     "waste_category": "yellow", "waste_name": "Yellow waste",
                     "delivered_at": now(), "chain_of_custody": []})
    db.qr_bags.insert_many(bags)
    # a nearby godown + drop close to the customer so the map layers have data
    for name, access, dlat, dlng in (
        (PFX + "Godown", "private", 8.47, 77.01),
        (PFX + "Drop", "public", 8.472, 77.005),
    ):
        db.drop_locations.insert_one({
            "id": PFX + access, "tenant_id": TENANT, "name": name,
            "latitude": dlat, "longitude": dlng, "access": access,
            "available_days": ["MON"], "start_time": "09:00", "end_time": "18:00",
            "created_at": now(),
        })
    tok, staff = token()
    out = {"token": tok, "staff": staff, "task_id": tid, "customer": cust,
           "qr_codes": [b["qr_code"] for b in bags]}
    with open("/app/test_reports/seed_iter170_fe.json", "w") as f:
        json.dump(out, f, indent=2, default=str)
    ctx = requests.get(f"{API}/staff-app/tasks/{tid}/collection-context",
                       headers={"Authorization": f"Bearer {tok}"}, timeout=30)
    print("ctx status", ctx.status_code,
          "use_qr_bags", ctx.json().get("use_qr_bags") if ctx.ok else ctx.text[:300])
    cb = requests.get(f"{API}/staff-app/tasks/{tid}/customer-bags",
                      headers={"Authorization": f"Bearer {tok}"}, timeout=30)
    print("customer-bags", cb.status_code, cb.json().get("totals") if cb.ok else cb.text[:200])
    print("customer phone", cust.get("phone"), "task", tid)


if __name__ == "__main__":
    (seed if sys.argv[1] == "seed" else clean)()
