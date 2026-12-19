# Helper: mint admin + customer tokens for UI tests (iter 366)
import os, json, bcrypt, requests
from pymongo import MongoClient
API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
r = requests.post(f"{API}/auth/login", json={"email": "hello.reactdm@gmail.com", "password": "Devalokam@1"}, timeout=30).json()
mdb.login_otps.update_one({"id": r["challenge_id"]}, {"$set": {"otp_hash": bcrypt.hashpw(b"12345678", bcrypt.gensalt()).decode(), "attempts": 0, "consumed": False}})
a = requests.post(f"{API}/auth/login/verify-otp", json={"challenge_id": r["challenge_id"], "otp": "12345678"}, timeout=30).json()
phone = "7014424796"
r = requests.post(f"{API}/public/customer/login/otp", json={"phone": phone}, timeout=30).json()
otp = r.get("dev_otp") or mdb.otps.find_one({"tenant_id": "tenant_rescigo_default", "phone": phone})["otp"]
c = requests.post(f"{API}/public/customer/login/verify", json={"phone": phone, "otp": otp}, timeout=30).json()
json.dump({"admin_token": a["access_token"], "admin_user": a["user"], "cust_token": c["token"], "cust_user": c.get("customer") or c.get("user")},
          open("/tmp/iter366_tok.json", "w"))
print("ok", list(c.keys()))
