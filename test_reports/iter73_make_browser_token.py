"""Create an ephemeral admin token for Iteration 73 browser-only CRM verification."""
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from pymongo import MongoClient

for env_path in ("/app/backend/.env", "/app/frontend/.env"):
    for line in Path(env_path).read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
user = db.users.find_one(
    {"email": os.environ["ADMIN_EMAIL"], "active": {"$ne": False}},
    {"_id": 0, "id": 1, "tenant_id": 1, "email": 1, "role": 1, "name": 1},
)
if not user:
    raise RuntimeError("Admin fixture missing")
token = jwt.encode(
    {
        "sub": user["id"],
        "tenant_id": user["tenant_id"],
        "email": user["email"],
        "role": user["role"],
        "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(minutes=30),
    },
    os.environ["JWT_SECRET"],
    algorithm="HS256",
)
Path("/tmp/iter73_admin_token.txt").write_text(token, encoding="utf-8")
Path("/tmp/iter73_admin_user.json").write_text(
    __import__("json").dumps(user), encoding="utf-8"
)
print("Ephemeral browser token ready")
