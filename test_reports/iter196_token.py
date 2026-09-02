"""Mint an access token for any seeded admin-panel user by email.
Usage: python iter196_token.py hr@rescigo.health
"""
import json
import os
import sys
from datetime import datetime, timezone

import jwt
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
mc = MongoClient(os.environ["MONGO_URL"])
db = mc[os.environ["DB_NAME"]]
email = sys.argv[1]
u = db.users.find_one({"email": email}, {"_id": 0})
if not u:
    raise SystemExit(f"no user {email}")
token = jwt.encode({
    "sub": u["id"], "email": u["email"], "role": u["role"],
    "tenant_id": u["tenant_id"], "type": "access",
    "exp": datetime.now(timezone.utc).timestamp() + 7200,
}, os.environ["JWT_SECRET"], algorithm="HS256")
print(json.dumps({"token": token, "user": {
    "id": u["id"], "email": u["email"], "name": u.get("name"),
    "role": u["role"], "tenant_id": u["tenant_id"]}}))
