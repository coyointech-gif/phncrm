"""Prepare an isolated admin browser session and zone for Iteration 140 UI tests."""
import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
base = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
api = f"{base}/api"
content = Path("/app/memory/test_credentials.md").read_text(encoding="utf-8")
section = content.split("### Admin", 1)[1].split("###", 1)[0]
email = re.search(r"Email:\s*`([^`]+)`", section).group(1)
password = re.search(r"Password:\s*`([^`]+)`", section).group(1)
client = MongoClient(os.environ["MONGO_URL"])
db = client[os.environ["DB_NAME"]]
started = datetime.now(timezone.utc).isoformat()
login = requests.post(
    f"{api}/auth/login", json={"email": email, "password": password},
    headers={"X-Forwarded-For": f"10.140.9.{uuid.uuid4().int % 180 + 20}"}, timeout=30,
)
login.raise_for_status()
challenge = login.json()
email_row = db.emails.find_one(
    {"template_kind": "login_otp", "to": email, "created_at": {"$gte": started}},
    sort=[("created_at", -1)],
)
match = re.search(r"(\d{4})\s+(\d{4})", email_row["subject"])
verify = requests.post(
    f"{api}/auth/login/verify-otp",
    json={"challenge_id": challenge["challenge_id"], "otp": "".join(match.groups())}, timeout=30,
)
verify.raise_for_status()
data = verify.json()
tid = data["user"]["tenant_id"]
zone_id = f"TEST_ITER140_UI_ZONE_{uuid.uuid4().hex[:8]}"
db.health_zones.insert_one({
    "id": zone_id, "tenant_id": tid, "name": f"TEST_ITER140 UI Zone {zone_id[-8:]}",
    "description": "Temporary UI fixture", "created_at": datetime.now(timezone.utc).isoformat(),
})
state = {
    "token": data["access_token"], "user": data["user"], "zone_id": zone_id,
    "zone_name": f"TEST_ITER140 UI Zone {zone_id[-8:]}", "tenant_id": tid,
}
Path("/app/test_reports/iter140_ui_state.json").write_text(json.dumps(state), encoding="utf-8")
print(json.dumps({"prepared": True, "zone_id": zone_id}))
client.close()
