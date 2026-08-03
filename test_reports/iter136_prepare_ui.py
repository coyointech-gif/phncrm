"""Seed/cleanup deterministic Invoice Pending records for Iteration 136 UI checks."""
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
state_path = Path("/app/test_reports/iter136_ui_state.json")


def cleanup(state):
    tenant_id = state["tenant_id"]
    ids = [
        state["draft_save_id"], state["draft_approve_id"], state["sr_id"],
    ]
    generated = list(db.invoices.find(
        {"tenant_id": tenant_id, "$or": [
            {"service_request_id": state["sr_id"]},
            {"customer.name": {"$regex": f"^{state['prefix']}"}},
        ]},
        {"_id": 0, "id": 1},
    ))
    invoice_ids = [state["draft_save_id"], state["draft_approve_id"]]
    invoice_ids.extend(row["id"] for row in generated)
    db.audit_logs.delete_many({
        "tenant_id": tenant_id,
        "$or": [
            {"target": {"$in": invoice_ids}},
            {"target": {"$regex": f"^{state['prefix'].upper()}"}},
        ],
    })
    db.payouts.delete_many({"tenant_id": tenant_id, "invoice_id": {"$in": invoice_ids}})
    db.transactions.delete_many({"tenant_id": tenant_id, "invoice_id": {"$in": invoice_ids}})
    db.invoices.delete_many({"tenant_id": tenant_id, "id": {"$in": invoice_ids}})
    db.service_requests.delete_many({"tenant_id": tenant_id, "id": {"$in": ids}})
    db.packages.delete_many({"tenant_id": tenant_id, "id": {"$in": [
        state["package_id"], state.get("alt_package_id"),
    ]}})
    db.waste_types.delete_one({"tenant_id": tenant_id, "id": state["waste_id"]})
    db.customers.delete_many({"tenant_id": tenant_id, "id": {"$in": [
        state["customer_id"], state.get("no_pkg_customer_id"),
    ]}})


if len(sys.argv) > 1 and sys.argv[1] == "cleanup":
    if state_path.exists():
        state = json.loads(state_path.read_text())
        cleanup(state)
        assert db.invoices.count_documents({
            "tenant_id": state["tenant_id"],
            "id": {"$in": [state["draft_save_id"], state["draft_approve_id"]]},
        }) == 0
        state_path.unlink()
    print("Iter136 UI cleanup complete")
    raise SystemExit(0)

run = uuid.uuid4().hex[:10]
prefix = f"TEST_iter136_ui_{run}"
admin = db.users.find_one({"email": os.environ["ADMIN_EMAIL"].lower()}, {"_id": 0})
assert admin
tenant_id = admin["tenant_id"]
now = datetime.now(timezone.utc).isoformat()
customer_id = f"{prefix}_customer"
no_pkg_customer_id = f"{prefix}_customer_no_package"
package_id = f"{prefix}_package"
alt_package_id = f"{prefix}_package_alt"
waste_id = f"{prefix}_waste"
draft_save_id = f"{prefix}_draft_save"
draft_approve_id = f"{prefix}_draft_approve"
sr_id = f"{prefix}_sr"
category = f"{prefix}_category"

token = jwt.encode(
    {
        "sub": admin["id"],
        "email": admin["email"],
        "role": admin["role"],
        "tenant_id": tenant_id,
        "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(hours=2),
    },
    os.environ["JWT_SECRET"],
    algorithm="HS256",
)

db.customers.insert_many([
    {
        "id": customer_id, "tenant_id": tenant_id,
        "name": f"{prefix} Aditi Customer", "phone": "8712345678",
        "customer_code": f"TEST-CODE-{run.upper()}",
        "address": "QA test address", "package_id": package_id,
        "status": "approved", "created_at": now,
    },
    {
        "id": no_pkg_customer_id, "tenant_id": tenant_id,
        "name": f"{prefix} No Package", "phone": "8612345678",
        "customer_code": f"TEST-NOPKG-{run.upper()}",
        "address": "QA test address", "package_id": None,
        "status": "approved", "created_at": now,
    },
])
db.waste_types.insert_one({
    "id": waste_id, "tenant_id": tenant_id, "category": category,
    "waste_name": f"{prefix} Waste", "customer_rate": 12.0,
    "transaction_type": "CHARGE", "status": "active", "created_at": now,
})
db.packages.insert_many([
    {
        "id": package_id, "tenant_id": tenant_id, "name": f"{prefix} Package",
        "price": 100.0, "gst_inclusive": True, "gst_percent": 0,
        "status": "active", "created_at": now,
        "items": [{"kind": "waste", "category": category,
                   "allowed_quantity": 10.0, "excess_rate": 20.0}],
    },
    {
        "id": alt_package_id, "tenant_id": tenant_id,
        "name": f"{prefix} Alternate Package", "price": 240.0,
        "gst_inclusive": True, "gst_percent": 18,
        "status": "active", "created_at": now, "items": [],
    },
])


def draft(iid, suffix):
    return {
        "id": iid, "tenant_id": tenant_id,
        "invoice_no": f"{prefix.upper()}-{suffix}",
        "customer_id": customer_id,
        "customer": {"id": customer_id, "name": f"{prefix} Customer",
                     "phone": "8712345678", "address": "QA test address"},
        "package_id": package_id,
        "items": [
            {"label": f"Package: {prefix} Package (GST incl.)", "qty": 1,
             "rate": 100.0, "amount": 100.0, "package_id": package_id,
             "gst_inclusive": True},
            {"label": f"{prefix} Waste (covered by package)", "qty": "1.0 kg",
             "qty_kg": 1.0, "rate": 0, "amount": 0,
             "transaction_type": "CHARGE", "waste_type_id": waste_id,
             "category": category, "package_covered": True},
        ],
        "subtotal": 100.0, "gst_rate": 18.0, "gst_amount": 0.0, "total": 100.0,
        "status": "draft", "payment_status": "draft", "source": "pos_field",
        "field_staff_name": "TEST Iter136 Field Staff", "field_bag_codes": [],
        "extra_charge_ids": [], "distance_km": 0.0,
        "created_by": admin["id"], "created_by_name": admin.get("name") or admin["email"],
        "created_by_role": admin["role"], "created_at": now, "date": now[:10],
    }


db.invoices.insert_many([draft(draft_save_id, "SAVE"), draft(draft_approve_id, "APPROVE")])
db.service_requests.insert_one({
    "id": sr_id, "tenant_id": tenant_id, "request_no": f"{prefix.upper()}-SR",
    "status": "COMPLETED", "customer_id": customer_id,
    "customer_name": f"{prefix} Customer", "customer_code": f"{prefix.upper()}-C",
    "customer_phone": "8712345678", "service_category": "Collection",
    "service_category_type": "home_service", "waste_category": category,
    "package_id": package_id, "package_name": f"{prefix} Package",
    "priority": "NORMAL", "completed_at": now,
    "assigned_staff_name": "TEST Iter136 Field Staff",
    "actuals": {"distance_km": 4.0, "waste_lines": [
        {"waste_type_id": waste_id, "quantity_kg": 1.25}
    ]},
    "extra_charge_ids": [], "created_at": now,
})

state = {
    "prefix": prefix, "tenant_id": tenant_id, "token": token,
    "customer_id": customer_id, "package_id": package_id,
    "alt_package_id": alt_package_id, "no_pkg_customer_id": no_pkg_customer_id,
    "waste_id": waste_id,
    "draft_save_id": draft_save_id, "draft_approve_id": draft_approve_id,
    "sr_id": sr_id,
}
state_path.write_text(json.dumps(state))
print(state_path)
