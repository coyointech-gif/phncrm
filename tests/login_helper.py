"""Helper: log in as superadmin using OTP bypass via direct Mongo write.
Returns access_token and user JSON."""
import os
import sys
import bcrypt
import requests
from pymongo import MongoClient

BASE = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
API = f"{BASE}/api"


def superadmin_token():
    r = requests.post(f"{API}/auth/login",
                       json={"email": "hello.reactdm@gmail.com",
                             "password": "Devalokam@1"},
                       timeout=15)
    r.raise_for_status()
    j = r.json()
    if not j.get("requires_otp"):
        return j["access_token"], j["user"]
    cid = j["challenge_id"]
    otp = "12345678"
    hashed = bcrypt.hashpw(otp.encode(), bcrypt.gensalt(rounds=10)).decode()
    client = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
    db = client[os.environ.get("DB_NAME", "test_database")]
    db.login_otps.update_one({"id": cid},
                              {"$set": {"otp_hash": hashed, "attempts": 0}})
    r2 = requests.post(f"{API}/auth/login/verify-otp",
                       json={"challenge_id": cid, "otp": otp}, timeout=15)
    r2.raise_for_status()
    j2 = r2.json()
    return j2["access_token"], j2["user"]


if __name__ == "__main__":
    os.environ.setdefault("REACT_APP_BACKEND_URL",
                          "https://rescigo-master-panel.preview.emergentagent.com")
    tok, user = superadmin_token()
    print(f"TOKEN={tok}")
    print(f"USER={user}")
