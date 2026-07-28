"""Clean isolated Iteration 131 browser fixtures and jobs."""
from __future__ import annotations

import json
import os
from pathlib import Path

from pymongo import MongoClient

for env_path in ("/app/backend/.env", "/app/frontend/.env"):
    for line in Path(env_path).read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

state = json.loads(Path("/app/test_reports/iter131_ui_state.json").read_text(encoding="utf-8"))
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
customer_ids = state["customer_ids"]
job_ids = [row["id"] for row in db.route_jobs.find(
    {"stops.customer_id": {"$in": customer_ids}}, {"_id": 0, "id": 1}
)]
db.tasks.delete_many({"route_id": {"$in": job_ids}})
db.route_jobs.delete_many({"id": {"$in": job_ids}})
db.service_requests.delete_many({
    "$or": [
        {"id": state["sr_id"]},
        {"customer_id": {"$in": customer_ids}, "source": "route_auto"},
    ]
})
db.customers.delete_many({"id": {"$in": customer_ids}})
db.health_zone_wards.delete_many({"zone_id": state["zone_id"]})
db.health_zones.delete_one({"id": state["zone_id"]})
db.locations.delete_many({"id": {"$in": [state["lsgd_id"], state["ward_id"]]}})
db.field_staff.delete_one({"id": state["staff_id"]})
db.vehicles.delete_one({"id": state["vehicle_id"]})
print(json.dumps({"jobs_removed": len(job_ids), "customers_removed": len(customer_ids)}))
