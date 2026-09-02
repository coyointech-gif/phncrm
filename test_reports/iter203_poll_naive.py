"""Poll mongo for SR rows with naive/mixed datetimes while another test suite runs."""
import time
from datetime import datetime

from dotenv import dotenv_values
from pymongo import MongoClient

be = dotenv_values("/app/backend/.env")
mc = MongoClient(be["MONGO_URL"])
db = mc[be["DB_NAME"]]
seen = set()
end = time.time() + 45
while time.time() < end:
    for r in db.service_requests.find({}, {"_id": 0, "id": 1, "request_no": 1, "status": 1,
                                            "created_at": 1, "completed_at": 1, "responded_at": 1,
                                            "response_due_at": 1, "completion_due_at": 1}):
        bad = []
        for k in ["created_at", "completed_at", "responded_at", "response_due_at", "completion_due_at"]:
            v = r.get(k)
            if isinstance(v, datetime) and v.tzinfo is None:
                bad.append((k, "dt-NAIVE", str(v)))
            elif isinstance(v, datetime):
                bad.append((k, "dt-aware", str(v)))
            elif isinstance(v, str) and v and "+" not in v[10:] and not v.endswith("Z"):
                bad.append((k, "str-naive", v))
        if bad and r["id"] not in seen:
            seen.add(r["id"])
            print("BAD:", r.get("request_no"), r["id"], r.get("status"), bad, flush=True)
    time.sleep(0.3)
print("done, found", len(seen))
mc.close()
