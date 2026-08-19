import json
from dotenv import dotenv_values
from pymongo import MongoClient

be = dotenv_values("/app/backend/.env")
db = MongoClient(be["MONGO_URL"])[be["DB_NAME"]]
inv = db.invoices.find_one({"task_id": "FE170_task"}, {"_id": 0})
print("invoice_no", inv and inv.get("invoice_no"), "total", inv and inv.get("total"),
      "subtotal", inv and inv.get("subtotal"), "bags", inv and inv.get("field_bag_codes"))
print("items:", json.dumps((inv or {}).get("items"), indent=1, default=str)[:1200])
for b in db.qr_bags.find({"qr_code": {"$regex": "^FE170_"}}, {"_id": 0, "qr_code": 1, "status": 1,
                                                             "collected_weight_kg": 1, "waste_type_id": 1,
                                                             "co2_kg": 1, "waste_name": 1}):
    print("BAG", b)
