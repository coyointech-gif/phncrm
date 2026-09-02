"""Inspect the most recent multi-book groups for customer 9019069059 and clean up."""
import sys
from dotenv import dotenv_values
from pymongo import MongoClient

be = dotenv_values("/app/backend/.env")
db = MongoClient(be["MONGO_URL"])[be["DB_NAME"]]
CUST = "8769131f-db26-4a8c-b8e3-564634ef5e17"

rows = list(db.service_requests.find(
    {"customer_id": CUST, "booking_group_id": {"$ne": None}},
    {"_id": 0, "id": 1, "request_no": 1, "booking_group_id": 1, "booking_group_size": 1,
     "preferred_date": 1, "razorpay_order_id": 1, "razorpay_order_amount_paise": 1,
     "paid_upfront": 1, "pay_and_book_intent": 1, "priority": 1, "created_at": 1,
     "description": 1, "address": 1},
).sort("created_at", -1).limit(12))
for r in rows:
    print(r)

if len(sys.argv) > 1 and sys.argv[1] == "cleanup":
    gids = {r["booking_group_id"] for r in rows if (r.get("description") or "") != "TEST_iter202"}
    print("deleting groups:", gids)
    print("deleted:", db.service_requests.delete_many({"booking_group_id": {"$in": list(gids)}}).deleted_count)
