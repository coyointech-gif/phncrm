"""Probe: does the webhook TypeError leave a group partially flipped?"""
import hashlib
import hmac
import json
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
SECRET = be["RAZORPAY_WEBHOOK_SECRET"].encode()
PKG = "8cd167ba-21e7-4c52-aa5f-a5a4657db2d8"

r = requests.post(f"{BASE}/api/public/customer/login/otp", json={"phone": "9019069059"}, timeout=60)
otp = r.json()["dev_otp"]
tok = requests.post(f"{BASE}/api/public/customer/login/verify",
                    json={"phone": "9019069059", "otp": otp}, timeout=60).json()["token"]
s = requests.Session()
s.headers.update({"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})

base = random.randint(500, 800)
dates = [(date.today() + timedelta(days=base + i * 7)).isoformat() for i in range(3)]
mb = s.post(f"{BASE}/api/me/service-requests/multi-book", timeout=180, json={
    "service_category_type": "home_service", "service_category": "bulk_pickup",
    "package_id": PKG, "address": "TEST_iter202probe", "description": "TEST_iter202probe",
    "dates": dates,
}).json()
gid = mb["booking_group_id"]
print("group", gid, "created", mb["created_count"])
od = s.post(f"{BASE}/api/me/service-requests/group/{gid}/razorpay-order", timeout=120).json()
print("order", od["order_id"], od["amount"])
pid = f"pay_PROBE{random.randint(10**6,10**7)}"
body = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {
    "id": pid, "order_id": od["order_id"], "amount": od["amount"], "status": "captured"}}}}).encode()
sig = hmac.new(SECRET, body, hashlib.sha256).hexdigest()
w = requests.post(f"{BASE}/api/payments/razorpay/webhook", data=body, timeout=60,
                  headers={"Content-Type": "application/json", "X-Razorpay-Signature": sig})
print("webhook1", w.status_code, w.text[:200])
for d in db.service_requests.find({"booking_group_id": gid}, {"_id": 0, "id": 1, "paid_upfront": 1,
                                                             "payment_source": 1, "events": 1}):
    print(" SR", d["id"], "paid=", d.get("paid_upfront"), "src=", d.get("payment_source"),
          "n_events=", len(d.get("events") or []))
w2 = requests.post(f"{BASE}/api/payments/razorpay/webhook", data=body, timeout=60,
                   headers={"Content-Type": "application/json", "X-Razorpay-Signature": sig})
print("webhook2", w2.status_code, w2.text[:200])
for d in db.service_requests.find({"booking_group_id": gid}, {"_id": 0, "id": 1, "paid_upfront": 1}):
    print(" SR", d["id"], "paid=", d.get("paid_upfront"))
db.service_requests.delete_many({"booking_group_id": gid})
print("cleaned up")
