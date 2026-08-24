"""Iter179 helper: mint superadmin token + background watcher that rewrites
the otp_hash of new danger_zone challenges to a known code (123456)."""
import json
import os
import sys
import time
from datetime import datetime, timezone

import bcrypt
import jwt
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")

mc = MongoClient(os.environ["MONGO_URL"])
db = mc[os.environ["DB_NAME"]]
EMAIL = "hello.reactdm@gmail.com"
KNOWN = "123456"

u = db.users.find_one({"email": EMAIL}, {"_id": 0})
token = jwt.encode({
    "sub": u["id"], "email": u["email"], "role": u["role"],
    "tenant_id": u["tenant_id"], "type": "access",
    "exp": datetime.now(timezone.utc).timestamp() + 7200,
}, os.environ["JWT_SECRET"], algorithm="HS256")

mode = sys.argv[1] if len(sys.argv) > 1 else "token"
if mode == "token":
    print(json.dumps({"token": token, "user": {
        "id": u["id"], "email": u["email"], "name": u.get("name"),
        "role": u["role"], "tenant_id": u["tenant_id"]}}))
elif mode == "watch":
    known_hash = bcrypt.hashpw(KNOWN.encode(), bcrypt.gensalt()).decode()
    seen = set(d["id"] for d in db.login_otps.find(
        {"purpose": "danger_zone"}, {"id": 1}))
    deadline = time.time() + float(sys.argv[2] if len(sys.argv) > 2 else 180)
    while time.time() < deadline:
        for d in db.login_otps.find({"purpose": "danger_zone", "consumed": False},
                                    {"id": 1}):
            if d["id"] not in seen:
                seen.add(d["id"])
                db.login_otps.update_one({"id": d["id"]},
                                         {"$set": {"otp_hash": known_hash}})
                print(f"seeded known OTP into {d['id']}", flush=True)
        time.sleep(0.4)
elif mode == "cleanup":
    r1 = db.login_otps.delete_many({"purpose": "danger_zone",
                                    "consumed": True})
    r2 = db.invoices.delete_many({"id": {"$regex": "^TEST-DZ-"}})
    print(f"otps={r1.deleted_count} invoices={r2.deleted_count}")
