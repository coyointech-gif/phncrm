"""Iter197 seed: (a) biomedical/D-BMW package with full details so the
biohazard-note + allowance-table branches render, (b) a non-biomed Plastic
package so the negative case can be asserted.
Usage: python iter197_seed.py inspect|add|cleanup
"""
import sys
from datetime import datetime, timezone

from dotenv import dotenv_values
from pymongo import MongoClient

be = dotenv_values("/app/backend/.env")
TID = "tenant_rescigo_default"
BIO_ID = "TEST197-DBMW-PKG"
PLA_ID = "TEST197-PLASTIC-PKG"
NOW = datetime.now(timezone.utc).isoformat()

BIO = {
    "id": BIO_ID, "tenant_id": TID,
    "name": "TEST197 D-BMW Household Package",
    "price": 499.0,
    "service_category_type": "home_service",
    "billing_cycle": "monthly",
    "waste_categories": ["biomedical"],
    "description": "TEST197 line one about the package.\nTEST197 line two after newline.",
    "items": [
        {"kind": "waste", "category": "D-BMW", "name": "Biomedical sanitary"},
        {"kind": "waste", "category": "D-BMW", "name": "Diapers"},
        {"kind": "bag", "name": "TEST197 Biohazard bag 55 micron"},
    ],
    "category_allowances": [
        {"category": "D-BMW", "allowed_quantity_kg": 2, "excess_rate_per_kg": 50},
        {"category": "Medical", "allowed_quantity_kg": 1.5, "excess_rate_per_kg": 35},
    ],
    "status": "active", "deleted_at": None, "created_at": NOW,
}

PLA = {
    "id": PLA_ID, "tenant_id": TID,
    "name": "TEST197 Green Plastic Package",
    "price": 199.0,
    "service_category_type": "home_service",
    "billing_cycle": "quarterly",
    "waste_categories": ["plastic"],
    "description": "TEST197 plastic line one.\nTEST197 plastic line two.",
    "items": [
        {"kind": "waste", "category": "Plastic", "name": "PET bottles"},
        {"kind": "consumable", "name": "TEST197 Blue collection sack"},
    ],
    "category_allowances": [
        {"category": "Plastic", "allowed_quantity_kg": 10, "excess_rate_per_kg": 5},
    ],
    "status": "active", "deleted_at": None, "created_at": NOW,
}

mc = MongoClient(be["MONGO_URL"])
db = mc[be["DB_NAME"]]
mode = sys.argv[1] if len(sys.argv) > 1 else "inspect"

if mode == "inspect":
    for p in db.packages.find({"tenant_id": TID}, {"_id": 0}):
        print(p.get("id"), "|", p.get("name"), "|", p.get("service_category_type"),
              "| allow:", p.get("category_allowances"), "| items:", p.get("items"))
elif mode == "cleanup":
    print("deleted", db.packages.delete_many({"id": {"$regex": "^TEST197"}}).deleted_count)
else:
    for doc in (BIO, PLA):
        db.packages.replace_one({"id": doc["id"]}, doc, upsert=True)
        print("upserted", doc["id"])
mc.close()
