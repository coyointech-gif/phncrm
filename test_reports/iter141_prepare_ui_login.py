"""Create one real admin OTP challenge for the Iteration 141 UI login test."""
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
base = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
content = Path("/app/memory/test_credentials.md").read_text(encoding="utf-8")
section = content.split("### Admin", 1)[1].split("###", 1)[0]
email = re.search(r"Email:\s*`([^`]+)`", section).group(1)
password = re.search(r"Password:\s*`([^`]+)`", section).group(1)
started = datetime.now(timezone.utc).isoformat()
response = requests.post(f"{base}/api/auth/login", json={"email": email, "password": password}, timeout=30)
response.raise_for_status()
challenge = response.json()
client = MongoClient(os.environ["MONGO_URL"])
db = client[os.environ["DB_NAME"]]
row = db.emails.find_one(
    {"template_kind": "login_otp", "to": email, "created_at": {"$gte": started}},
    sort=[("created_at", -1)],
)
match = re.search(r"(\d{4})\s+(\d{4})", row["subject"])
state = {"email": email, "password": password, "otp": "".join(match.groups()), "challenge": challenge}
Path("/app/test_reports/iter141_ui_login_state.json").write_text(json.dumps(state), encoding="utf-8")
print(json.dumps({"email": email, "challenge_id": challenge["challenge_id"]}))
client.close()
