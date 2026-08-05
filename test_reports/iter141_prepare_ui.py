"""Prepare isolated Iteration 141 frontend fixtures and an authenticated admin session."""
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
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE}/api"
PREFIX = f"TEST_ITER141_UI_{uuid.uuid4().hex[:8]}"
credentials = Path("/app/memory/test_credentials.md").read_text(encoding="utf-8")
section = credentials.split("### Admin", 1)[1].split("###", 1)[0]
email = re.search(r"Email:\s*`([^`]+)`", section).group(1)
password = re.search(r"Password:\s*`([^`]+)`", section).group(1)
client = MongoClient(os.environ["MONGO_URL"])
db = client[os.environ["DB_NAME"]]
started = datetime.now(timezone.utc).isoformat()
login = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=30)
login.raise_for_status()
challenge = login.json()
email_row = db.emails.find_one(
    {"template_kind": "login_otp", "to": email, "created_at": {"$gte": started}},
    sort=[("created_at", -1)],
)
match = re.search(r"(\d{4})\s+(\d{4})", email_row["subject"])
verified = requests.post(
    f"{API}/auth/login/verify-otp",
    json={"challenge_id": challenge["challenge_id"], "otp": "".join(match.groups())},
    timeout=30,
)
verified.raise_for_status()
auth = verified.json()
tid = auth["user"]["tenant_id"]
now = datetime.now(timezone.utc).isoformat()
customer_id = f"{PREFIX}_customer"
conversation_id = f"{PREFIX}_conversation"
ticket_id = f"{PREFIX}_ticket"
original_setting = db.tenant_settings.find_one(
    {"tenant_id": tid, "key": "tickets_auto_assign_enabled"}, {"_id": 0},
)
db.tenant_settings.update_one(
    {"tenant_id": tid, "key": "tickets_auto_assign_enabled"},
    {"$set": {"value": False, "updated_at": now, "updated_by_name": PREFIX}},
    upsert=True,
)
db.customers.insert_one({
    "id": customer_id, "tenant_id": tid, "name": f"{PREFIX} Customer",
    "phone": "9111114141", "customer_code": "UI-141", "service_status": "inactive",
    "security_flag_reason": "sensitive_data", "status": "active", "created_at": now,
})
db.chat_conversations.insert_one({
    "id": conversation_id, "tenant_id": tid, "customer_id": customer_id,
    "safety_flag": True, "safety_reason": "sensitive_data", "safety_matched": "123456",
    "safety_flagged_at": now, "status": "pending", "created_at": now,
})
db.chat_messages.insert_one({
    "id": f"{PREFIX}_message", "tenant_id": tid, "conversation_id": conversation_id,
    "sender": "customer", "text": "my private code is 123456 please help", "created_at": now,
})
db.tickets.insert_one({
    "id": ticket_id, "tenant_id": tid, "ticket_no": f"UI-{uuid.uuid4().int % 1000000:06d}",
    "customer_name": f"{PREFIX} Ticket Customer", "phone": "9222224141",
    "issue": "billing delivery assistance", "category": "billing", "tags": ["delivery"],
    "priority": "medium", "status": "open", "source": "call", "mood": "normal",
    "assigned_to": [], "assigned_to_names": [], "activity_log": [], "created_at": now,
})
state = {
    "prefix": PREFIX, "token": auth["access_token"], "user": auth["user"],
    "tenant_id": tid, "customer_id": customer_id, "conversation_id": conversation_id,
    "ticket_id": ticket_id, "original_setting": original_setting,
}
Path("/app/test_reports/iter141_ui_state.json").write_text(json.dumps(state), encoding="utf-8")
print(json.dumps({k: v for k, v in state.items() if k not in ("token", "user", "original_setting")}))
client.close()
