"""Remove all Iteration 132 browser fixtures."""
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv('/app/backend/.env')
state_path = Path('/app/test_reports/iter132_ui_state.json')
if not state_path.exists():
    raise SystemExit('No iter132 UI state')
state = json.loads(state_path.read_text())
prefix = state['prefix']
client = MongoClient(os.environ['MONGO_URL'])
db = client[os.environ['DB_NAME']]
customer_id = state['customer']['id']
for collection, query in [
    ('delivery_challans', {'$or': [{'id': {'$regex': f'^{prefix}'}}, {'customer_id': customer_id}]}),
    ('tasks', {'$or': [{'id': {'$regex': f'^{prefix}'}}, {'customer_id': customer_id}]}),
    ('invoices', {'customer_id': customer_id}),
    ('service_requests', {'customer_id': customer_id}),
    ('collection_schedules', {'id': {'$regex': f'^{prefix}'}}),
    ('customers', {'id': {'$regex': f'^{prefix}'}}),
    ('field_staff', {'id': {'$regex': f'^{prefix}'}}),
    ('packages', {'id': {'$regex': f'^{prefix}'}}),
]:
    result = db[collection].delete_many(query)
    print(collection, result.deleted_count)
client.close()
