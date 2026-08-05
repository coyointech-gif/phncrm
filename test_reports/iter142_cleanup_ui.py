"""Clean manual CRM Phone rows created by iteration 142 browser tests."""
from dotenv import dotenv_values
from pymongo import MongoClient

ENV = dotenv_values("/app/backend/.env")
client = MongoClient(ENV["MONGO_URL"])
db = client[ENV["DB_NAME"]]
try:
    query = {
        "tenant_id": "tenant_rescigo_default",
        "notes": {"$regex": "^TEST_ITER142_UI_"},
    }
    rows = list(db.phone_calls.find(query, {"_id": 0, "id": 1, "dedup_key": 1}))
    targets = [value for row in rows for value in (row.get("id"), row.get("dedup_key")) if value]
    deleted_calls = db.phone_calls.delete_many(query).deleted_count
    deleted_audits = db.audit_logs.delete_many({
        "tenant_id": "tenant_rescigo_default",
        "target": {"$in": targets},
        "action": {"$in": ["crm.phone.log", "crm.phone.outcome"]},
    }).deleted_count if targets else 0
    print({"deleted_calls": deleted_calls, "deleted_audits": deleted_audits})
finally:
    client.close()
