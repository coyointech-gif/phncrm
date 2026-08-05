"""Remove Iteration 140 browser fixtures."""
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
state = json.loads(Path("/app/test_reports/iter140_ui_state.json").read_text(encoding="utf-8"))
client = MongoClient(os.environ["MONGO_URL"])
db = client[os.environ["DB_NAME"]]
tid = state["tenant_id"]
db.health_zone_wards.delete_many({"tenant_id": tid, "zone_id": state["zone_id"]})
db.health_zones.delete_one({"tenant_id": tid, "id": state["zone_id"]})
db.chat_ai_knowledge.delete_many({"tenant_id": tid, "title": {"$regex": "^TEST_ITER140_UI_"}})
db.chat_ai_blocked_terms.delete_many({"tenant_id": tid, "term": {"$regex": "^TEST_ITER140_UI_"}})
print("Iteration 140 UI fixtures removed")
client.close()
