"""Seed and clean deterministic Iteration 138 draft-invoice UI data."""
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from dotenv import dotenv_values
from pymongo import MongoClient

backend_env = dotenv_values("/app/backend/.env")
os.environ.update({k: v for k, v in backend_env.items() if v is not None})
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
state_path = Path("/app/test_reports/iter138_ui_state.json")


def cleanup(state):
    tid = state["tenant_id"]
    invoice_id = state["invoice_id"]
    db.audit_logs.delete_many({"tenant_id": tid, "target": invoice_id})
    db.invoices.delete_many({"tenant_id": tid, "id": invoice_id})
    db.service_requests.delete_many({"tenant_id": tid, "id": state["sr_id"]})
    db.packages.delete_many({"tenant_id": tid, "id": state["package_id"]})
    db.waste_types.delete_many({
        "tenant_id": tid,
        "id": {"$in": [state["covered_waste_id"], state["adhoc_waste_id"]]},
    })
    db.products.delete_many({"tenant_id": tid, "id": state["product_id"]})
    db.customers.delete_many({"tenant_id": tid, "id": state["customer_id"]})


if len(sys.argv) > 1 and sys.argv[1] == "cleanup":
    if state_path.exists():
        old_state = json.loads(state_path.read_text(encoding="utf-8"))
        cleanup(old_state)
        state_path.unlink()
    print("Iter138 UI cleanup complete")
    raise SystemExit(0)

if state_path.exists():
    cleanup(json.loads(state_path.read_text(encoding="utf-8")))

run = uuid.uuid4().hex[:10]
prefix = f"TEST_iter138_ui_{run}"
admin = db.users.find_one({"email": os.environ["ADMIN_EMAIL"].lower()}, {"_id": 0})
assert admin, "Admin seed user missing"
tid = admin["tenant_id"]
now = datetime.now(timezone.utc).isoformat()
customer_id = f"{prefix}_customer"
package_id = f"{prefix}_package"
covered_waste_id = f"{prefix}_covered"
adhoc_waste_id = f"{prefix}_adhoc"
product_id = f"{prefix}_product"
invoice_id = f"{prefix}_draft"
sr_id = f"{prefix}_sr"
covered_category = f"{prefix}_covered_category"
adhoc_category = f"{prefix}_adhoc_category"

token = jwt.encode(
    {
        "sub": admin["id"],
        "email": admin["email"],
        "role": admin["role"],
        "tenant_id": tid,
        "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(hours=2),
    },
    os.environ["JWT_SECRET"],
    algorithm="HS256",
)

db.customers.insert_one({
    "id": customer_id,
    "tenant_id": tid,
    "name": f"{prefix} Customer",
    "customer_code": f"QA-{run.upper()}",
    "phone": "9990010138",
    "primary_waste_types": [covered_waste_id, adhoc_waste_id],
    "package_id": package_id,
    "status": "approved",
    "created_at": now,
})
db.waste_types.insert_many([
    {
        "id": covered_waste_id,
        "tenant_id": tid,
        "category": covered_category,
        "waste_name": "Baby Diaper",
        "customer_rate": 12.0,
        "transaction_type": "CHARGE",
        "status": "active",
        "created_at": now,
    },
    {
        "id": adhoc_waste_id,
        "tenant_id": tid,
        "category": adhoc_category,
        "waste_name": "Adult Diaper",
        "customer_rate": 20.0,
        "transaction_type": "CHARGE",
        "status": "active",
        "created_at": now,
    },
])
db.products.insert_one({
    "id": product_id,
    "tenant_id": tid,
    "name": "Compost Bin 5L",
    "price": 250.0,
    "sku": "CB-5L",
    "unit": "pc",
    "status": "active",
    "created_at": now,
})
db.packages.insert_one({
    "id": package_id,
    "tenant_id": tid,
    "name": f"{prefix} Package",
    "price": 100.0,
    "gst_inclusive": True,
    "gst_percent": 0,
    "status": "active",
    "items": [{
        "kind": "waste",
        "category": covered_category,
        "allowed_quantity": 10.0,
        "excess_rate": 20.0,
    }],
    "created_at": now,
})
db.service_requests.insert_one({
    "id": sr_id,
    "tenant_id": tid,
    "request_no": "SR-QA-UI-138",
    "status": "COMPLETED",
    "customer_id": customer_id,
    "customer_name": f"{prefix} Customer",
    "assigned_staff_name": "QA Staff Alice",
    "field_completed_by_staff_name": "QA Staff Alice",
    "assigned_vehicle_no": "KL-07-QA-1138",
    "scheduled_date": now[:10],
    "completed_at": now,
    "created_at": now,
})
db.invoices.insert_one({
    "id": invoice_id,
    "tenant_id": tid,
    "invoice_no": f"QA-UI-138-{run.upper()}",
    "customer_id": customer_id,
    "customer": {
        "id": customer_id,
        "name": f"{prefix} Customer",
        "phone": "9990010138",
    },
    "package_id": package_id,
    "service_request_id": sr_id,
    "service_request_no": "SR-QA-UI-138",
    "items": [{
        "label": f"Package: {prefix} Package (GST incl.)",
        "qty": 1,
        "rate": 100.0,
        "amount": 100.0,
        "package_id": package_id,
        "gst_inclusive": True,
        "line_gst_percent": 0,
        "line_gst_inclusive": True,
    }],
    "subtotal": 100.0,
    "gst_rate": 18.0,
    "gst_amount": 0.0,
    "total": 100.0,
    "status": "draft",
    "payment_status": "draft",
    "source": "pos_field",
    "field_staff_name": "QA Staff Alice",
    "field_bag_codes": [],
    "extra_charge_ids": [],
    "distance_km": 0.0,
    "created_by": admin["id"],
    "created_by_name": admin.get("name") or admin["email"],
    "created_by_role": admin["role"],
    "created_at": now,
    "date": now[:10],
})

state = {
    "prefix": prefix,
    "tenant_id": tid,
    "token": token,
    "customer_id": customer_id,
    "package_id": package_id,
    "covered_waste_id": covered_waste_id,
    "adhoc_waste_id": adhoc_waste_id,
    "product_id": product_id,
    "invoice_id": invoice_id,
    "sr_id": sr_id,
}
state_path.write_text(json.dumps(state), encoding="utf-8")
print(state_path)
