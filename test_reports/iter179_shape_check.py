"""Quick shape check for the data-reset response 'deleted' map (iter179)."""
import os
import sys
from datetime import datetime, timezone

import bcrypt
import jwt
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
sys.path.insert(0, "/app/backend")
mc = MongoClient(os.environ["MONGO_URL"])
db = mc[os.environ["DB_NAME"]]
API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
u = db.users.find_one({"email": "hello.reactdm@gmail.com"}, {"_id": 0})
tok = jwt.encode({"sub": u["id"], "email": u["email"], "role": u["role"],
                  "tenant_id": u["tenant_id"], "type": "access",
                  "exp": datetime.now(timezone.utc).timestamp() + 600},
                 os.environ["JWT_SECRET"], algorithm="HS256")
H = {"Authorization": f"Bearer {tok}"}
cid = "TEST-DZ-SHAPE-CHECK"
db.login_otps.insert_one({
    "id": cid, "user_id": u["id"], "tenant_id": u["tenant_id"],
    "email": u["email"], "otp_hash": bcrypt.hashpw(b"123456", bcrypt.gensalt()).decode(),
    "expires_at": "2099-01-01T00:00:00+00:00", "attempts": 0, "consumed": False,
    "purpose": "danger_zone", "action": "data_reset",
    "created_at": datetime.now(timezone.utc).isoformat()})
r = requests.post(f"{API}/admin/data-reset", headers=H,
                  json={"scopes": ["otps"], "confirm": "RESET",
                        "challenge_id": cid, "otp": "123456"}, timeout=60)
print(r.status_code, r.text[:400])
db.login_otps.delete_one({"id": cid})
