"""Remove Iteration 141 frontend fixtures and restore the tenant toggle."""
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
state_path = Path("/app/test_reports/iter141_ui_state.json")
if not state_path.exists():
    raise SystemExit("No Iteration 141 UI state file")
state = json.loads(state_path.read_text(encoding="utf-8"))
client = MongoClient(os.environ["MONGO_URL"])
db = client[os.environ["DB_NAME"]]
tid = state["tenant_id"]
prefix = state["prefix"]
db.chat_messages.delete_many({"tenant_id": tid, "id": {"$regex": f"^{prefix}"}})
db.chat_conversations.delete_many({"tenant_id": tid, "id": state["conversation_id"]})
db.customers.delete_many({"tenant_id": tid, "id": state["customer_id"]})
db.tickets.delete_many({"tenant_id": tid, "id": state["ticket_id"]})
db.audit_logs.delete_many({"tenant_id": tid, "$or": [
    {"target": {"$in": [state["conversation_id"], state["ticket_id"]]}},
    {"updated_by_name": prefix},
]})
db.tenant_settings.delete_one({"tenant_id": tid, "key": "tickets_auto_assign_enabled"})
if state.get("original_setting"):
    db.tenant_settings.insert_one(state["original_setting"])
remaining = {
    "customer": db.customers.count_documents({"id": state["customer_id"]}),
    "conversation": db.chat_conversations.count_documents({"id": state["conversation_id"]}),
    "ticket": db.tickets.count_documents({"id": state["ticket_id"]}),
}
print(remaining)
client.close()
state_path.unlink()
