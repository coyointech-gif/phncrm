from datetime import datetime, timedelta, timezone
from dotenv import dotenv_values
from pymongo import MongoClient

be = dotenv_values("/app/backend/.env")
db = MongoClient(be["MONGO_URL"])[be["DB_NAME"]]
CUST = "8769131f-db26-4a8c-b8e3-564634ef5e17"
since = (datetime.now(timezone.utc) - timedelta(minutes=90)).isoformat()
rows = list(db.service_requests.find(
    {"customer_id": CUST, "created_at": {"$gte": since}},
    {"_id": 0, "id": 1, "request_no": 1, "booking_group_id": 1, "booking_group_size": 1,
     "preferred_date": 1, "razorpay_order_id": 1, "razorpay_order_amount_paise": 1,
     "paid_upfront": 1, "created_at": 1, "description": 1, "address": 1},
).sort("created_at", 1))
print("count", len(rows))
for r in rows:
    print(r["created_at"], r["request_no"], r.get("preferred_date"), "grp=", r.get("booking_group_id"),
          "size=", r.get("booking_group_size"), "ord=", r.get("razorpay_order_id"),
          "paise=", r.get("razorpay_order_amount_paise"), "addr=", repr(r.get("address")))
