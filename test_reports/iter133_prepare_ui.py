"""Seed and clean isolated Iteration 133 records for public-URL Playwright checks."""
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
state_path = Path("/app/test_reports/iter133_ui_state.json")

if len(sys.argv) > 1 and sys.argv[1] == "cleanup":
    if state_path.exists():
        state = json.loads(state_path.read_text())
        prefix = state["prefix"]
        ticket_ids = state["ticket_ids"]
        db.ticket_replies.delete_many({"ticket_id": {"$in": ticket_ids}})
        db.ticket_ai_analysis.delete_many({"ticket_id": {"$in": ticket_ids}})
        db.tickets.delete_many({"id": {"$in": ticket_ids}})
        db.reply_templates.delete_many({"title": {"$regex": f"^{prefix}"}})
        if state.get("office_user_id"):
            db.users.delete_one({"id": state["office_user_id"]})
        if state.get("manager_user_id"):
            db.users.delete_one({"id": state["manager_user_id"]})
        original = state.get("original_setting")
        if original is None:
            db.tenant_settings.delete_one({"tenant_id": state["tenant_id"], "key": "crm_ai_auto_reply"})
        else:
            db.tenant_settings.replace_one(
                {"tenant_id": state["tenant_id"], "key": "crm_ai_auto_reply"},
                original, upsert=True,
            )
        state_path.unlink()
    print("Iter133 UI cleanup complete")
    raise SystemExit(0)

run = uuid.uuid4().hex[:8]
prefix = f"TEST Iter133 UI {run}"
tenant_id = os.environ["DEFAULT_TENANT_ID"]
admin = db.users.find_one({"email": os.environ["ADMIN_EMAIL"]}, {"_id": 0})
superadmin = db.users.find_one({"email": os.environ["SUPERADMIN_EMAIL"]}, {"_id": 0})
assert admin and superadmin


def token(user):
    return jwt.encode({
        "sub": user["id"], "email": user["email"], "role": user["role"],
        "tenant_id": user["tenant_id"], "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(hours=2),
    }, os.environ["JWT_SECRET"], algorithm="HS256")

now = datetime.now(timezone.utc).isoformat()
tickets = []
analyses = []
for label, priority, sentiment in (("A", "high", "angry"), ("B", "low", "neutral")):
    ticket_id = f"test_iter133_ui_{run}_{label.lower()}"
    ticket_no = f"TEST-133-{run}-{label}"
    tickets.append({
        "id": ticket_id, "tenant_id": tenant_id, "ticket_no": ticket_no,
        "customer_name": f"{prefix} Customer {label}", "phone": f"90000133{label == 'B'}",
        "email": f"iter133-{run}-{label.lower()}@example.test",
        "issue": f"{prefix} scoped grievance {label}", "priority": "medium",
        "status": "open", "source": "call", "mood": "angry" if label == "A" else "normal",
        "tags": [f"scope-{label.lower()}"], "assigned_to": [], "assigned_to_names": [],
        "is_walkin": True, "created_by": admin["id"], "created_by_name": admin.get("name"),
        "created_at": now, "activity_log": [],
    })
    analyses.append({
        "id": f"test_iter133_ui_analysis_{run}_{label.lower()}",
        "ticket_id": ticket_id, "tenant_id": tenant_id, "status": "ready",
        "priority": priority, "tag": f"scope-{label.lower()}", "sentiment": sentiment,
        "summary": f"{prefix} unique summary {label}",
        "investigation_report": f"{prefix} unique investigation {label}\nTicket scope is {ticket_no}",
        "superadmin_report": f"WHOSE MISTAKE: {prefix} {label}\nHOW: deterministic fixture\nWHAT: scoped issue {label}\nWHY: test\nWHO SHOULD RESOLVE: QA\nACTION: verify",
        "suggested_reply": f"{prefix} suggested reply for {ticket_no}",
        "model": "test:fixture", "generated_at": now, "sent_as_reply": False,
    })

db.tickets.insert_many(tickets)
db.ticket_ai_analysis.insert_many(analyses)
setting = db.tenant_settings.find_one({"tenant_id": tenant_id, "key": "crm_ai_auto_reply"})
if setting:
    setting.pop("_id", None)

state = {
    "prefix": prefix, "tenant_id": tenant_id,
    "ticket_ids": [t["id"] for t in tickets],
    "ticket_nos": [t["ticket_no"] for t in tickets],
    "admin_token": token(admin), "admin_user": {k: admin.get(k) for k in ("id", "email", "name", "role", "tenant_id", "permissions")},
    "super_token": token(superadmin), "super_user": {k: superadmin.get(k) for k in ("id", "email", "name", "role", "tenant_id", "permissions")},
    "original_setting": setting,
}

# Retest role-gated read-only suggested-reply UI with an isolated office user.
office = {
    "id": f"test_iter133_ui_office_{run}", "tenant_id": tenant_id,
    "email": f"test_iter133_ui_office_{run}@example.test",
    "name": "TEST Iter133 UI Office", "role": "office",
    "status": "active", "active": True, "permissions": [],
}
db.users.insert_one(office)
state["office_user_id"] = office["id"]
state["office_token"] = token(office)
state["office_user"] = {k: office.get(k) for k in ("id", "email", "name", "role", "tenant_id", "permissions")}

manager = {
    "id": f"test_iter133_ui_manager_{run}", "tenant_id": tenant_id,
    "email": f"test_iter133_ui_manager_{run}@example.test",
    "name": "TEST Iter133 UI Manager", "role": "manager",
    "status": "active", "active": True, "permissions": [],
}
db.users.insert_one(manager)
state["manager_user_id"] = manager["id"]
state["manager_token"] = token(manager)
state["manager_user"] = {k: manager.get(k) for k in ("id", "email", "name", "role", "tenant_id", "permissions")}
state_path.write_text(json.dumps(state, default=str))
print(state_path)
