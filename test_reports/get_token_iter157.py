import json
import os
import re
import time
from datetime import datetime, timezone

import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]

EMAIL, PW = "hello.reactdm@gmail.com", "Devalokam@1"
started = datetime.now(timezone.utc).isoformat()
ip = f"10.157.99.{int(time.time()) % 180 + 20}"
r = requests.post(f"{API}/auth/login", json={"email": EMAIL, "password": PW},
                  headers={"X-Forwarded-For": ip}, timeout=30)
body = r.json()
if body.get("access_token"):
    out = body
else:
    row = db.emails.find_one({"template_kind": "login_otp", "to": EMAIL,
                              "created_at": {"$gte": started}},
                             sort=[("created_at", -1)])
    m = re.search(r"(\d{4})\s+(\d{4})", row["subject"])
    v = requests.post(f"{API}/auth/login/verify-otp",
                      json={"challenge_id": body["challenge_id"], "otp": "".join(m.groups())},
                      timeout=30)
    out = v.json()

print(json.dumps({"token": out["access_token"], "user": out["user"]}))
