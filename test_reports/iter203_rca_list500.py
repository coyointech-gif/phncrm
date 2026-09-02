"""Iter203 RCA: reproduce 500 on GET /api/me/service-requests after creating an SR."""
import json
import random
from datetime import datetime

import requests
from dotenv import dotenv_values
from pymongo import MongoClient

B = dotenv_values("/app/frontend/.env")["REACT_APP_BACKEND_URL"].rstrip("/")
be = dotenv_values("/app/backend/.env")
mc = MongoClient(be["MONGO_URL"])
db = mc[be["DB_NAME"]]

s = requests.Session()
otp = s.post(f"{B}/api/public/customer/login/otp", json={"phone": "9019069059"}, timeout=60).json()["dev_otp"]
tok = s.post(f"{B}/api/public/customer/login/verify", json={"phone": "9019069059", "otp": otp}, timeout=60).json()["token"]
s.headers.update({"Authorization": f"Bearer {tok}"})

print("list BEFORE:", s.get(f"{B}/api/me/service-requests", timeout=60).status_code)

payload = {
    "service_category_type": "home_service",
    "service_category": "bulk_pickup",
    "package_id": "30072fe4-af87-4e6b-bd92-802d347bfdeb",
    "address": "TEST_iter203 address",
    "priority": "NORMAL",
    "preferred_date": f"2026-12-{random.randint(1,28):02d}",
    "description": "TEST_iter203 rca",
    "paid_upfront": False,
    "extra_charge_ids": [],
}
r = s.post(f"{B}/api/me/service-requests", json=payload, timeout=90)
print("create:", r.status_code, r.text[:200])
sid = r.json().get("id") if r.status_code == 200 else None

lr = s.get(f"{B}/api/me/service-requests", timeout=60)
print("list AFTER:", lr.status_code, lr.text[:200])

if sid:
    row = db.service_requests.find_one({"id": sid}, {"_id": 0})
    for k in ["created_at", "responded_at", "completed_at", "response_due_at", "completion_due_at"]:
        v = row.get(k)
        kind = ("dt-NAIVE" if isinstance(v, datetime) and v.tzinfo is None
                else "dt-aware" if isinstance(v, datetime) else type(v).__name__)
        print(f"  {k}: {kind} -> {v}")
    db.service_requests.delete_one({"id": sid})
    print("cleaned up", sid)
    print("list AFTER CLEANUP:", s.get(f"{B}/api/me/service-requests", timeout=60).status_code)
mc.close()
