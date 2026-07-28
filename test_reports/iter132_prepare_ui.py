"""Prepare isolated Iteration 132 browser fixtures and login tokens."""
import json
import os
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE}/api"
TENANT = os.environ["DEFAULT_TENANT_ID"]
client = MongoClient(os.environ["MONGO_URL"])
db = client[os.environ["DB_NAME"]]
run = uuid.uuid4().hex[:8]
prefix = f"TEST_iter132_ui_{run}"
now = datetime.now(timezone.utc)
today = now.date().isoformat()

content = Path("/app/memory/test_credentials.md").read_text()
section = content.split("### Admin", 1)[1].split("###", 1)[0]
email = re.search(r"Email:\s*`([^`]+)`", section).group(1)
password = re.search(r"Password:\s*`([^`]+)`", section).group(1)
started = now.isoformat()
login = requests.post(
    f"{API}/auth/login", json={"email": email, "password": password},
    headers={"X-Forwarded-For": f"10.132.132.{int(time.time()) % 100 + 50}"}, timeout=30,
)
login.raise_for_status()
challenge = login.json()
row = db.emails.find_one(
    {"template_kind": "login_otp", "to": email, "created_at": {"$gte": started}},
    sort=[("created_at", -1)],
)
match = re.search(r"(\d{4})\s+(\d{4})", row["subject"])
verify = requests.post(
    f"{API}/auth/login/verify-otp",
    json={"challenge_id": challenge["challenge_id"], "otp": "".join(match.groups())},
    timeout=30,
)
verify.raise_for_status()
admin = verify.json()

package = db.packages.find_one({"tenant_id": TENANT, "status": {"$ne": "inactive"}}, {"_id": 0})
customer = {
    "id": f"{prefix}_customer", "tenant_id": TENANT,
    "name": f"TEST Iter132 UI {run}", "customer_code": f"T132UI{run[:4]}",
    "phone": f"845132{run[:4]}", "address": "TEST Iter132 UI address",
    "status": "active", "zone_id": f"{prefix}_zone", "ward_id": f"{prefix}_ward",
    "package_id": package["id"], "latitude": 9.96, "longitude": 76.29,
    "created_at": now.isoformat(),
}
db.customers.insert_one(customer)
db.service_requests.insert_one({
    "id": f"{prefix}_completed", "tenant_id": TENANT,
    "request_no": f"TEST-UI-C-{run}", "customer_id": customer["id"],
    "customer_name": customer["name"], "status": "COMPLETED",
    "completed_at": (now - timedelta(days=35)).isoformat(),
    "preferred_date": (now - timedelta(days=35)).date().isoformat(),
    "created_at": (now - timedelta(days=36)).isoformat(),
})

staff = {
    "id": f"{prefix}_staff", "tenant_id": TENANT, "name": "TEST Iter132 UI Staff",
    "phone": f"846132{run[:4]}", "status": "active", "role": "collector",
    "created_at": now.isoformat(),
}
db.field_staff.insert_one(staff)
task = {
    "id": f"{prefix}_task", "tenant_id": TENANT,
    "customer_id": customer["id"], "customer_name": customer["name"],
    "assigned_staff_id": staff["id"], "date": today, "status": "pending",
    "sequence": 1, "created_at": now.isoformat(),
}
db.tasks.insert_one(task)
challan = {
    "id": f"{prefix}_challan", "tenant_id": TENANT,
    "challan_no": f"TEST-UI-CH-{run}", "customer_id": customer["id"],
    "customer_name": customer["name"], "customer_phone": customer["phone"],
    "customer_address": customer["address"], "assigned_staff_id": staff["id"],
    "delivery_date": today, "status": "assigned", "count": 4,
    "delivery_pin": "132132", "bag_ids": [], "created_at": now.isoformat(),
}
db.delivery_challans.insert_one(challan.copy())
start = requests.post(f"{API}/public/staff/login/otp", json={"phone": staff["phone"]}, timeout=20)
start.raise_for_status()
staff_verify = requests.post(
    f"{API}/public/staff/login/verify",
    json={"phone": staff["phone"], "otp": start.json()["dev_otp"],
          "device_id": f"iter132-ui-{run}"}, timeout=20,
)
staff_verify.raise_for_status()

state = {
    "prefix": prefix, "admin_token": admin["access_token"], "admin_user": admin["user"],
    "staff_token": staff_verify.json()["token"], "staff_user": staff_verify.json()["staff"],
    "customer": customer, "task": task, "challan": challan,
}
Path("/app/test_reports/iter132_ui_state.json").write_text(json.dumps(state, indent=2, default=str))
print(json.dumps({"customer_id": customer["id"], "task_id": task["id"], "challan_id": challan["id"]}))
client.close()
