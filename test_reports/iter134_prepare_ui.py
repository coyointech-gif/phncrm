"""Seed and clean isolated Iteration 134 records for public-URL Playwright checks."""
import json
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import jwt
from dotenv import dotenv_values
from pymongo import MongoClient

backend_env = dotenv_values("/app/backend/.env")
os.environ.update({k: v for k, v in backend_env.items() if v is not None})
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
state_path = Path("/app/test_reports/iter134_ui_state.json")

if len(sys.argv) > 1 and sys.argv[1] == "cleanup":
    if state_path.exists():
        state = json.loads(state_path.read_text())
        prefix = state["prefix"]
        tenant_id = state["tenant_id"]
        manager_tenant_id = state.get("manager_tenant_id")
        db.expenses.delete_many({"tenant_id": tenant_id, "department": {"$regex": f"^{prefix}"}})
        if manager_tenant_id:
            db.expenses.delete_many({"tenant_id": manager_tenant_id})
            db.audit_logs.delete_many({"tenant_id": manager_tenant_id})
            db.tenants.delete_many({"id": manager_tenant_id})
        db.audit_logs.delete_many({"tenant_id": tenant_id, "meta.ui_test_prefix": prefix})
        db.users.delete_many({"id": {"$in": state["temp_user_ids"]}})
        original = state.get("original_briefing")
        if original:
            db.daily_briefings.replace_one(
                {"tenant_id": tenant_id, "date": state["today"]}, original, upsert=True,
            )
        else:
            db.daily_briefings.delete_one({"tenant_id": tenant_id, "date": state["today"]})
        assert db.expenses.count_documents({
            "tenant_id": tenant_id,
            "department": {"$regex": f"^{prefix}"},
        }) == 0
        assert db.users.count_documents({"id": {"$in": state["temp_user_ids"]}}) == 0
        if manager_tenant_id:
            assert db.expenses.count_documents({"tenant_id": manager_tenant_id}) == 0
            assert db.tenants.count_documents({"id": manager_tenant_id}) == 0

        state_path.unlink()
    print("Iter134 UI cleanup complete")
    raise SystemExit(0)

run = uuid.uuid4().hex[:8]
prefix = f"TEST Iter134 UI {run}"
tenant_id = os.environ["DEFAULT_TENANT_ID"]
manager_tenant_id = f"test_iter134_ui_manager_tenant_{run}"
admin = db.users.find_one({"email": os.environ["ADMIN_EMAIL"]}, {"_id": 0})
assert admin

db.tenants.insert_one({
    "id": manager_tenant_id,
    "name": f"{prefix} Manager Tenant",
    "status": "active",
    "created_at": datetime.now(timezone.utc).isoformat(),
})


def token(user):
    return jwt.encode(
        {
            "sub": user["id"],
            "email": user["email"],
            "role": user["role"],
            "tenant_id": user["tenant_id"],
            "type": "access",
            "exp": datetime.now(timezone.utc) + timedelta(hours=2),
        },
        os.environ["JWT_SECRET"],
        algorithm="HS256",
    )


manager = {
    "id": f"test_iter134_ui_manager_{run}",
    "tenant_id": manager_tenant_id,
    "email": f"test_iter134_ui_manager_{run}@example.test",
    "name": "TEST Iter134 UI Manager",
    "role": "manager",
    "status": "active",
    "active": True,
    "permissions": ["*"],
}
office = {
    "id": f"test_iter134_ui_office_{run}",
    "tenant_id": tenant_id,
    "email": f"test_iter134_ui_office_{run}@example.test",
    "name": "TEST Iter134 UI Office",
    "role": "office",
    "status": "active",
    "active": True,
    "permissions": ["*"],
}
db.users.insert_many([manager, office])

today = date.today().isoformat()
now = datetime.now(timezone.utc).isoformat()
expenses = [
    {
        "id": f"test_iter134_ui_pending_{run}",
        "tenant_id": tenant_id,
        "expense_date": today,
        "expense_type": "Office",
        "department": f"{prefix} Operations",
        "staff_id": None,
        "staff_name": None,
        "vehicle_id": None,
        "vehicle_no": None,
        "description": f"{prefix} pending expense",
        "amount": 1341.0,
        "payment_method": "Cash",
        "vendor": f"{prefix} Vendor",
        "remarks": "Pending UI fixture",
        "bill_url": None,
        "approval_status": "Pending",
        "approval_actor_id": None,
        "approval_actor_name": None,
        "approval_at": None,
        "approval_note": None,
        "linked_source": None,
        "linked_source_id": None,
        "created_by": admin["id"],
        "created_by_name": admin.get("name"),
        "created_at": now,
        "updated_at": now,
    },
    {
        "id": f"test_iter134_ui_approved_{run}",
        "tenant_id": tenant_id,
        "expense_date": today,
        "expense_type": "Travel",
        "department": f"{prefix} Sales",
        "staff_id": None,
        "staff_name": None,
        "vehicle_id": None,
        "vehicle_no": None,
        "description": f"{prefix} approved expense",
        "amount": 2682.0,
        "payment_method": "UPI",
        "vendor": f"{prefix} Travel Vendor",
        "remarks": "Approved UI fixture",
        "bill_url": None,
        "approval_status": "Approved",
        "approval_actor_id": admin["id"],
        "approval_actor_name": admin.get("name"),
        "approval_at": now,
        "approval_note": None,
        "linked_source": None,
        "linked_source_id": None,
        "created_by": admin["id"],
        "created_by_name": admin.get("name"),
        "created_at": now,
        "updated_at": now,
    },
]
manager_expense = {
    **expenses[0],
    "id": f"test_iter134_ui_manager_pending_{run}",
    "tenant_id": manager_tenant_id,
    "department": f"{prefix} Manager Operations",
    "description": f"{prefix} manager approval expense",
    "vendor": f"{prefix} Manager Vendor",
    "created_by": manager["id"],
    "created_by_name": manager["name"],
}
expenses.append(manager_expense)

db.expenses.insert_many(expenses)
original_briefing = db.daily_briefings.find_one({"tenant_id": tenant_id, "date": today})
if original_briefing:
    original_briefing.pop("_id", None)

state = {
    "prefix": prefix,
    "tenant_id": tenant_id,
    "manager_tenant_id": manager_tenant_id,
    "today": today,
    "pending_id": expenses[0]["id"],
    "approved_id": expenses[1]["id"],
    "manager_pending_id": manager_expense["id"],
    "admin_token": token(admin),
    "manager_token": token(manager),
    "office_token": token(office),
    "temp_user_ids": [manager["id"], office["id"]],
    "original_briefing": original_briefing,
}
state_path.write_text(json.dumps(state, default=str))
print(state_path)
