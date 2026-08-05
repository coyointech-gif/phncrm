"""Prepare and clean deterministic Iteration 139 customer-list browser data."""
from __future__ import annotations

import json
import os
import re
import sys
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests
from dotenv import dotenv_values
from pymongo import MongoClient

backend_env = dotenv_values("/app/backend/.env")
frontend_env = dotenv_values("/app/frontend/.env")
os.environ.update({key: value for key, value in backend_env.items() if value is not None})
base_url = frontend_env["REACT_APP_BACKEND_URL"].rstrip("/")
api = f"{base_url}/api"
state_path = Path("/app/test_reports/iter139_customers_ui_state.json")
client = MongoClient(os.environ["MONGO_URL"])
db = client[os.environ["DB_NAME"]]


def cleanup(state: dict) -> None:
    prefix = state["prefix"]
    tid = state["tenant_id"]
    customer_ids = state["customer_ids"]
    db.audit_logs.delete_many({"tenant_id": tid, "target": {"$in": customer_ids}})
    db.service_requests.delete_many({"tenant_id": tid, "id": {"$regex": f"^{re.escape(prefix)}_"}})
    db.customers.delete_many({"tenant_id": tid, "id": {"$in": customer_ids}})
    db.packages.delete_many({"tenant_id": tid, "id": state["package_id"]})
    db.partners.delete_many({"tenant_id": tid, "id": state["partner_id"]})
    db.health_zones.delete_many({"tenant_id": tid, "id": state["zone_id"]})
    db.locations.delete_many({"tenant_id": tid, "id": {"$regex": f"^{re.escape(prefix)}_"}})
    if state.get("challenge_id"):
        db.login_otps.delete_many({"id": state["challenge_id"]})


if len(sys.argv) > 1 and sys.argv[1] == "cleanup":
    if state_path.exists():
        old = json.loads(state_path.read_text(encoding="utf-8"))
        cleanup(old)
        state_path.unlink()
    client.close()
    print("Iteration 139 customer UI cleanup complete")
    raise SystemExit(0)

if state_path.exists():
    cleanup(json.loads(state_path.read_text(encoding="utf-8")))

credentials = Path("/app/memory/test_credentials.md").read_text(encoding="utf-8")
section = credentials.split("### Admin", 1)[1].split("###", 1)[0]
email = re.search(r"Email:\s*`([^`]+)`", section).group(1)
password = re.search(r"Password:\s*`([^`]+)`", section).group(1)
admin = db.users.find_one({"email": email.lower()}, {"_id": 0})
assert admin, "Admin seed user missing"
tid = admin["tenant_id"]
prefix = f"TEST_ITER139_CUST_UI_{uuid.uuid4().hex[:8]}"
now = datetime.now(timezone.utc)
ids = {name: f"{prefix}_{name}" for name in (
    "district", "lsgd", "ward", "zone", "package", "partner",
    "missing", "filled", "service",
)}

db.locations.insert_many([
    {"id": ids["district"], "tenant_id": tid, "type": "district", "name": f"{prefix} District"},
    {"id": ids["lsgd"], "tenant_id": tid, "type": "lsgd", "parent_id": ids["district"], "name": f"{prefix} LSGD"},
    {"id": ids["ward"], "tenant_id": tid, "type": "ward", "parent_id": ids["lsgd"], "name": f"{prefix} Ward", "ward_no": "139"},
])
db.health_zones.insert_one({
    "id": ids["zone"], "tenant_id": tid, "name": f"{prefix} Zone", "active": True,
})
db.packages.insert_one({
    "id": ids["package"], "tenant_id": tid, "name": f"{prefix} Package", "price": 139,
})
db.partners.insert_one({
    "id": ids["partner"], "tenant_id": tid, "name": f"{prefix} Partner", "phone": "9000010139",
    "active": True, "created_at": now.isoformat(),
})
common = {
    "tenant_id": tid, "status": "active", "customer_type": "residential",
    "district_id": ids["district"], "lsgd_id": ids["lsgd"], "ward_id": ids["ward"],
    "zone_id": ids["zone"], "created_at": now.isoformat(), "updated_at": now.isoformat(),
}
db.customers.insert_many([
    {
        **common, "id": ids["missing"], "name": f"{prefix} Missing GPS Package",
        "phone": "9100010139", "latitude": 0.0, "longitude": 0.0, "package_id": None,
        "registration_source": "partner", "partner_id": ids["partner"],
        "referred_by_customer_id": ids["filled"], "vehicle_type": "3_wheeler",
        "service_frequency": "monthly", "service_status": "inactive",
    },
    {
        **common, "id": ids["filled"], "name": f"{prefix} Filled Customer",
        "phone": "9200010139", "latitude": 10.25, "longitude": 76.25,
        "package_id": ids["package"], "registration_source": "direct",
        "vehicle_type": "4_wheeler", "service_frequency": "weekly", "service_status": "active",
        "created_at": (now - timedelta(days=40)).isoformat(),
    },
])
db.service_requests.insert_one({
    "id": ids["service"], "tenant_id": tid, "customer_id": ids["filled"],
    "status": "COMPLETED", "completed_at": date.today().isoformat(),
    "scheduled_date": date.today().isoformat(),
})

# Mint a genuine server-side OTP challenge. Browser intercepts only the first
# response so React receives this exact challenge, then verifies it normally.
started = datetime.now(timezone.utc).isoformat()
login = requests.post(
    f"{api}/auth/login", json={"email": email, "password": password},
    headers={"X-Forwarded-For": f"10.139.4.{int(time.time()) % 180 + 20}"}, timeout=30,
)
login.raise_for_status()
challenge = login.json()
assert challenge.get("requires_otp") is True
email_row = db.emails.find_one(
    {"template_kind": "login_otp", "to": email, "created_at": {"$gte": started}},
    sort=[("created_at", -1)],
)
assert email_row, "OTP email row missing"
otp_match = re.search(r"(\d{4})\s+(\d{4})", email_row.get("subject", ""))
assert otp_match, "OTP missing from email subject"

state = {
    "base_url": base_url, "email": email, "password": password,
    "challenge_id": challenge["challenge_id"], "otp": "".join(otp_match.groups()),
    "challenge_payload": challenge, "tenant_id": tid, "prefix": prefix,
    "district_id": ids["district"], "lsgd_id": ids["lsgd"], "ward_id": ids["ward"],
    "zone_id": ids["zone"], "package_id": ids["package"], "partner_id": ids["partner"],
    "missing_customer_id": ids["missing"], "filled_customer_id": ids["filled"],
    "customer_ids": [ids["missing"], ids["filled"]],
}
state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
client.close()
print(json.dumps({key: value for key, value in state.items() if key not in {"otp", "password", "challenge_payload"}}, indent=2))
