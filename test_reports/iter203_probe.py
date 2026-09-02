"""Iter203 probe: inspect golden SR + find customer SRs with invoice / paid states."""
import json
import sys

from dotenv import dotenv_values
from pymongo import MongoClient

be = dotenv_values("/app/backend/.env")
mc = MongoClient(be["MONGO_URL"])
db = mc[be["DB_NAME"]]
TID = "tenant_rescigo_default"
mode = sys.argv[1] if len(sys.argv) > 1 else "info"

cust = db.customers.find_one({"tenant_id": TID, "phone": "9019069059"}, {"_id": 0, "id": 1, "name": 1, "latitude": 1, "longitude": 1})
print("customer:", json.dumps(cust))

if mode == "info":
    for sid in ["af900cfd-ed98-42cd-b490-251bda25332a", "2fbdf09a-0b4c-4049-89df-8c2873977236"]:
        sr = db.service_requests.find_one({"id": sid}, {"_id": 0, "id": 1, "request_no": 1, "status": 1, "customer_id": 1,
                                                        "package_id": 1, "package_name": 1, "task_id": 1, "invoice_id": 1,
                                                        "draft_invoice_id": 1, "paid_upfront": 1, "payment_status": 1,
                                                        "extra_charge_ids": 1, "quote_amount": 1, "preferred_date": 1})
        print("SR:", json.dumps(sr))
    t = db.tasks.find_one({"id": "65d7daca-abb9-45e1-8d35-6772f53deaa1"}, {"_id": 0, "id": 1, "status": 1,
                                                                            "assigned_staff_id": 1, "assigned_vehicle_id": 1,
                                                                            "customer_id": 1, "service_request_id": 1, "date": 1})
    print("task:", json.dumps(t))

if mode == "candidates":
    cid = cust["id"]
    q = {"tenant_id": TID, "customer_id": cid}
    rows = list(db.service_requests.find(q, {"_id": 0, "id": 1, "request_no": 1, "status": 1, "task_id": 1,
                                              "invoice_id": 1, "draft_invoice_id": 1, "paid_upfront": 1,
                                              "package_id": 1, "extra_charge_ids": 1}).sort("created_at", -1).limit(40))
    for r in rows:
        print(json.dumps(r))
    print("total SRs:", db.service_requests.count_documents(q))

if mode == "vehicle":
    # attach a vehicle to the golden task so the vehicle block can be validated
    veh = db.vehicles.find_one({"tenant_id": TID}, {"_id": 0, "id": 1, "vehicle_no": 1, "type": 1, "capacity_kg": 1})
    print("vehicle:", json.dumps(veh))
    if veh:
        db.tasks.update_one({"id": "65d7daca-abb9-45e1-8d35-6772f53deaa1"},
                            {"$set": {"assigned_vehicle_id": veh["id"]}})
        print("attached")

mc.close()
