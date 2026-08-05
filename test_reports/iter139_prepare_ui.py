"""Prepare and clean deterministic Iteration 139 finance/chat browser data."""
from __future__ import annotations

import json
import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import dotenv_values
from pymongo import MongoClient

backend_env = dotenv_values("/app/backend/.env")
frontend_env = dotenv_values("/app/frontend/.env")
os.environ.update({key: value for key, value in backend_env.items() if value is not None})
base_url = frontend_env["REACT_APP_BACKEND_URL"].rstrip("/")
api = f"{base_url}/api"
state_path = Path("/app/test_reports/iter139_ui_state.json")
client = MongoClient(os.environ["MONGO_URL"])
db = client[os.environ["DB_NAME"]]


def cleanup(state: dict) -> None:
    tid = state["tenant_id"]
    db.audit_logs.delete_many({"tenant_id": tid, "target": state["conversation_id"]})
    db.chat_messages.delete_many({"tenant_id": tid, "conversation_id": state["conversation_id"]})
    db.chat_conversations.delete_many({"tenant_id": tid, "id": state["conversation_id"]})
    db.invoices.delete_many({"tenant_id": tid, "id": {"$in": state["invoice_ids"]}})
    db.customers.delete_many({"tenant_id": tid, "id": state["customer_id"]})
    db.login_otps.delete_many({"id": state.get("challenge_id")})


if len(sys.argv) > 1 and sys.argv[1] == "cleanup":
    if state_path.exists():
        old_state = json.loads(state_path.read_text(encoding="utf-8"))
        cleanup(old_state)
        state_path.unlink()
    client.close()
    print("Iter139 UI cleanup complete")
    raise SystemExit(0)

if state_path.exists():
    cleanup(json.loads(state_path.read_text(encoding="utf-8")))

content = Path("/app/memory/test_credentials.md").read_text(encoding="utf-8")
section = content.split("### Admin", 1)[1].split("###", 1)[0]
email = re.search(r"Email:\s*`([^`]+)`", section).group(1)
password = re.search(r"Password:\s*`([^`]+)`", section).group(1)
admin = db.users.find_one({"email": email.lower()}, {"_id": 0})
assert admin, "Admin seed user missing"
tid = admin["tenant_id"]
run = uuid.uuid4().hex[:10]
prefix = f"TEST_ITER139_UI_{run}"
now = datetime.now(timezone.utc).isoformat()
customer_id = f"{prefix}_customer"
conversation_id = f"{prefix}_conversation"
invoice_ids = [f"{prefix}_invoice_{index}" for index in range(1, 4)]

db.customers.insert_one({
    "id": customer_id, "tenant_id": tid, "name": f"{prefix} Customer",
    "phone": f"93{run[:8]}", "status": "approved", "created_at": now,
})
for index, (status, amount, date) in enumerate([
    ("paid", 110.0, "2026-07-01"),
    ("unpaid", 220.0, "2026-07-15"),
    ("unpaid", 330.0, "2026-07-20"),
]):
    db.invoices.insert_one({
        "id": invoice_ids[index], "tenant_id": tid,
        "invoice_no": f"{prefix}-INV-{index + 1:03d}",
        "customer_id": customer_id,
        "customer": {"id": customer_id, "name": f"{prefix} Customer", "phone": f"93{run[:8]}"},
        "date": date, "service_date": date, "due_date": date,
        "items": [{"label": f"{prefix} Service", "qty": 1, "rate": amount, "amount": amount}],
        "subtotal": amount, "gst_rate": 0.0, "gst_amount": 0.0, "total": amount,
        "payment_status": status, "status": "issued",
        "payment_method": "upi" if status == "paid" else "",
        "created_by": admin["id"], "created_at": now,
    })

db.chat_conversations.insert_one({
    "id": conversation_id, "tenant_id": tid, "customer_id": customer_id,
    "customer_name": f"{prefix} Customer", "customer_phone": f"93{run[:8]}",
    "status": "human", "auto_ai_enabled": False,
    "last_message_at": now, "last_message_preview": "Can you explain my invoice?",
    "unread_count_customer": 0, "unread_count_staff": 1,
    "created_at": now,
})
db.chat_messages.insert_one({
    "id": f"{prefix}_message", "tenant_id": tid, "conversation_id": conversation_id,
    "sender": "customer", "sender_id": customer_id,
    "sender_name": f"{prefix} Customer", "text": "Can you explain my invoice?",
    "kind": "text", "created_at": now,
})

started = datetime.now(timezone.utc).isoformat()
login = requests.post(
    f"{api}/auth/login", json={"email": email, "password": password},
    headers={"X-Forwarded-For": f"10.139.2.{int(time.time()) % 180 + 20}"}, timeout=30,
)
login.raise_for_status()
challenge = login.json()
assert challenge.get("requires_otp") is True
email_row = None
for _ in range(30):
    email_row = db.emails.find_one(
        {"template_kind": "login_otp", "to": email, "created_at": {"$gte": started}},
        sort=[("created_at", -1)],
    )
    if email_row:
        break
    time.sleep(0.2)
assert email_row, "OTP email row not found"
otp_match = re.search(r"(\d{4})\s+(\d{4})", email_row.get("subject", ""))
assert otp_match, "OTP not found in email subject"

state = {
    "base_url": base_url,
    "email": email,
    "challenge_id": challenge["challenge_id"],
    "otp": "".join(otp_match.groups()),
    "tenant_id": tid,
    "prefix": prefix,
    "customer_id": customer_id,
    "conversation_id": conversation_id,
    "invoice_ids": invoice_ids,
}
state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
client.close()
print(json.dumps({key: value for key, value in state.items() if key != "otp"}, indent=2))
