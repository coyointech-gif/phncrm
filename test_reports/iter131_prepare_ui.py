"""Prepare isolated browser state for Iteration 131 route UI testing."""
from __future__ import annotations

import json
import os
import uuid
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
tenant_id = os.environ["DEFAULT_TENANT_ID"]
run = uuid.uuid4().hex[:10]
now = datetime.now(timezone.utc).isoformat()
admin = db.users.find_one(
    {"email": "reactdms@gmail.com", "active": {"$ne": False}},
    {"_id": 0, "password_hash": 0},
)
if not admin:
    raise RuntimeError("Admin fixture missing")
token = jwt.encode(
    {
        "sub": admin["id"], "email": admin["email"], "role": admin["role"],
        "tenant_id": admin["tenant_id"], "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(minutes=45),
    },
    os.environ["JWT_SECRET"], algorithm="HS256",
)

lsgd_id = f"TEST_iter131_ui_lsgd_{run}"
zone_id = f"TEST_iter131_ui_zone_{run}"
ward_id = f"TEST_iter131_ui_ward_{run}"
db.locations.insert_many([
    {
        "id": lsgd_id, "tenant_id": tenant_id, "name": "TEST Iter131 UI LSGD",
        "type": "lsgd", "parent_id": None, "lsgd_type": "municipality",
        "created_at": now,
    },
    {
        "id": ward_id, "tenant_id": tenant_id, "name": "TEST Iter131 UI Ward",
        "type": "ward", "parent_id": lsgd_id, "ward_no": "131",
        "created_at": now,
    },
])
db.health_zones.insert_one({
    "id": zone_id, "tenant_id": tenant_id, "name": "TEST Iter131 UI Zone",
    "lsgd_id": lsgd_id, "district_id": None, "created_at": now,
})
db.health_zone_wards.insert_one({
    "id": f"TEST_iter131_ui_zone_link_{run}", "tenant_id": tenant_id,
    "zone_id": zone_id, "ward_id": ward_id,
})
customer_ids = []
for index, access in enumerate(["2_wheeler", "4_wheeler", "6_wheeler_truck", "any"]):
    customer_id = f"TEST_iter131_ui_customer_{run}_{index}"
    customer_ids.append(customer_id)
    db.customers.insert_one({
        "id": customer_id,
        "tenant_id": tenant_id,
        "name": f"TEST UI Route Customer {index}",
        "customer_code": f"TESTUI131{index}",
        "phone": f"90001310{index}",
        "address": "TEST browser route address",
        "status": "active",
        "latitude": 9.93 + index * 0.003,
        "longitude": 76.26 + index * 0.003,
        "lsgd_id": lsgd_id,
        "zone_id": zone_id,
        "ward_id": ward_id,
        "vehicle_access": access,
        "vehicle_type": access,
        "service_frequency": "weekly",
        "created_at": now,
    })

sr_id = f"TEST_iter131_ui_sr_{run}"
db.service_requests.insert_one({
    "id": sr_id,
    "tenant_id": tenant_id,
    "request_no": f"TEST-UI-SR-{run}",
    "customer_id": customer_ids[0],
    "customer_name": "TEST UI Route Customer 0",
    "status": "NEW",
    "priority": "HIGH",
    "source": "customer",
    "created_at": now,
    "events": [],
})

staff_id = f"TEST_iter131_ui_staff_{run}"
db.field_staff.insert_one({
    "id": staff_id,
    "tenant_id": tenant_id,
    "name": "TEST UI Iter131 Staff",
    "phone": f"81131{run[:5]}",
    "status": "active",
    "created_at": now,
})
vehicle_id = f"TEST_iter131_ui_vehicle_{run}"
db.vehicles.insert_one({
    "id": vehicle_id,
    "tenant_id": tenant_id,
    "vehicle_no": f"TEST-UI-131-{run[:4]}",
    "vehicle_type": "4_wheeler",
    "status": "active",
    "created_at": now,
})

out = {
    "base_url": os.environ["REACT_APP_BACKEND_URL"].rstrip("/"),
    "admin_token": token,
    "admin_user": {k: admin.get(k) for k in ("id", "email", "name", "role", "tenant_id", "permissions")},
    "run": run,
    "lsgd_id": lsgd_id,
    "zone_id": zone_id,
    "ward_id": ward_id,
    "customer_ids": customer_ids,
    "sr_id": sr_id,
    "staff_id": staff_id,
    "vehicle_id": vehicle_id,
}
Path("/app/test_reports/iter131_ui_state.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
print(json.dumps({"run": run, "customers": len(customer_ids)}))
