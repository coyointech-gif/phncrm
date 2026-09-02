"""Probe: multi-book partial failure + all-fail error shape."""
import os
import random
from datetime import date, timedelta

import requests
from dotenv import dotenv_values
from pymongo import MongoClient

fe = dotenv_values("/app/frontend/.env")
be = dotenv_values("/app/backend/.env")
BASE = (os.environ.get("REACT_APP_BACKEND_URL") or fe["REACT_APP_BACKEND_URL"]).rstrip("/")
db = MongoClient(be["MONGO_URL"])[be["DB_NAME"]]
PKG = "8cd167ba-21e7-4c52-aa5f-a5a4657db2d8"

otp = requests.post(f"{BASE}/api/public/customer/login/otp", json={"phone": "9019069059"}, timeout=60).json()["dev_otp"]
tok = requests.post(f"{BASE}/api/public/customer/login/verify",
                    json={"phone": "9019069059", "otp": otp}, timeout=60).json()["token"]
s = requests.Session()
s.headers.update({"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
made = []

b = random.randint(900, 1200)
d1 = (date.today() + timedelta(days=b)).isoformat()
d2 = (date.today() + timedelta(days=b + 7)).isoformat()
d3 = (date.today() + timedelta(days=b + 14)).isoformat()

# occupy d1 and d2 with single SRs
for d in (d1, d2):
    r = s.post(f"{BASE}/api/me/service-requests", timeout=120, json={
        "service_category_type": "home_service", "service_category": "bulk_pickup",
        "package_id": PKG, "address": "TEST_iter202probe2", "priority": "NORMAL",
        "preferred_date": d, "description": "TEST_iter202probe2"})
    print("occupy", d, r.status_code)
    if r.status_code == 200:
        made.append(r.json()["id"])

# 1) partial: d1 (dup) + d3 (free)
r = s.post(f"{BASE}/api/me/service-requests/multi-book", timeout=180, json={
    "service_category_type": "home_service", "service_category": "bulk_pickup",
    "package_id": PKG, "address": "TEST_iter202probe2", "description": "TEST_iter202probe2",
    "dates": [d1, d3]})
print("PARTIAL:", r.status_code, r.text[:400])
if r.status_code == 200:
    g = r.json()["booking_group_id"]
    o = s.post(f"{BASE}/api/me/service-requests/group/{g}/razorpay-order", timeout=120)
    print("  group order:", o.status_code, o.text[:250])
    for row in db.service_requests.find({"booking_group_id": g}, {"_id": 0, "id": 1, "booking_group_size": 1}):
        print("  member:", row)
        made.append(row["id"])

# 2) all-fail: d1 + d2 both dup
r = s.post(f"{BASE}/api/me/service-requests/multi-book", timeout=180, json={
    "service_category_type": "home_service", "service_category": "bulk_pickup",
    "package_id": PKG, "address": "TEST_iter202probe2", "description": "TEST_iter202probe2",
    "dates": [d1, d2]})
print("ALL-FAIL:", r.status_code, r.text[:500])

print("cleanup:", db.service_requests.delete_many({"description": "TEST_iter202probe2"}).deleted_count)
