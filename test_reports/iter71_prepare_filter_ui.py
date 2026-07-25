"""Seed one customer-scoped holiday and browser auth states for UI filtering checks."""
from __future__ import annotations

import json
import os
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import jwt
from pymongo import MongoClient

for env_path in ("/app/backend/.env", "/app/frontend/.env"):
    path = Path(env_path)
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
tid = os.environ["DEFAULT_TENANT_ID"]
customer = db.customers.find_one(
    {"tenant_id": tid, "status": {"$in": ["active", "approved"]},
     "zone_id": {"$nin": [None, ""]}, "package_id": {"$nin": [None, ""]}},
    {"_id": 0, "password_hash": 0},
)
admin = db.users.find_one(
    {"tenant_id": tid, "role": {"$in": ["admin", "superadmin"]}},
    {"_id": 0, "password_hash": 0},
)
if not customer or not admin:
    raise RuntimeError("Customer/admin fixture unavailable")

def token(payload):
    return jwt.encode(
        {**payload, "tenant_id": tid,
         "exp": datetime.now(timezone.utc) + timedelta(hours=2)},
        os.environ["JWT_SECRET"], algorithm="HS256",
    )

cust_token = token({"sub": customer["id"], "phone": customer.get("phone") or "", "type": "customer"})
admin_token = token({"sub": admin["id"], "email": admin.get("email") or "", "role": admin["role"], "type": "access"})

# Determine a date guaranteed to appear in the current customer's regular suggestions.
days = set()
query = {"tenant_id": tid}
if customer.get("zone_id") and customer.get("ward_id"):
    query["$or"] = [{"zone_id": customer["zone_id"]}, {"ward_id": customer["ward_id"]}]
elif customer.get("zone_id"):
    query["zone_id"] = customer["zone_id"]
else:
    query["ward_id"] = customer["ward_id"]
for sched in db.collection_schedules.find(query, {"_id": 0, "days": 1}):
    days.update((item or "").strip().lower()[:3] for item in sched.get("days", []))
weekday = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
target = None
for offset in range(1, 30):
    candidate = date.today() + timedelta(days=offset)
    if weekday[candidate.weekday()] in days:
        target = candidate.isoformat()
        break
if not target:
    raise RuntimeError("Customer fixture has no regular collection suggestion")

holiday_id = f"test-ui-holiday-filter-{uuid.uuid4()}"
db.schedule_holidays.insert_one({
    "id": holiday_id, "tenant_id": tid,
    "name": "TEST_UI_ITER71_FILTER", "notes": "Temporary UI filter proof",
    "dates": [target], "all_scope": False,
    "district_ids": [], "lsgd_ids": [], "zone_ids": [customer["zone_id"]],
    "recurring": False, "created_by": admin["id"],
    "created_at": datetime.now(timezone.utc).isoformat(),
})

Path("/app/test_reports/iter71_filter_state.json").write_text(json.dumps({
    "customer_token": cust_token, "customer": customer,
    "admin_token": admin_token, "admin": admin,
    "target": target, "holiday_id": holiday_id,
}, default=str), encoding="utf-8")
