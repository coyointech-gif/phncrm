"""Iter 286 seed/cleanup: TEST_ products/package/customer for GST-inclusive product + GST table tests. Usage: python iter286_seed.py [--cleanup]"""
import os, sys, json
sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
from pymongo import MongoClient
from core import create_access_token, create_customer_token
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
T = "tenant_rescigo_default"
NOW = "2026-01-10T05:00:00+00:00"
PRODUCTS = [
    {"id": "TEST_gst286_p_incl", "name": "TEST_GST286 Incl18", "price": 18.0, "gst_enabled": True, "gst_percent": 18.0, "gst_inclusive": True},
    {"id": "TEST_gst286_p_excl", "name": "TEST_GST286 Excl18", "price": 18.0, "gst_enabled": True, "gst_percent": 18.0, "gst_inclusive": False},
    {"id": "TEST_gst286_p_nogst", "name": "TEST_GST286 NoGST", "price": 100.0, "gst_enabled": False, "gst_percent": 0},
]
PKG = {"id": "TEST_gst286_pkg", "name": "TEST_GST286 Pkg380", "price": 380.0, "gst_percent": 5.0, "gst_inclusive": True,
       "items": [], "status": "active", "active": True}
CUS = {"id": "TEST_gst286_c1", "tenant_id": T, "name": "TEST_GST286 Cust", "phone": "9000028601", "customer_code": "TG286", "status": "active"}
TRACK = "/tmp/iter286_invoices.json"

db.products.delete_many({"id": {"$in": [p["id"] for p in PRODUCTS]}})
db.packages.delete_many({"id": PKG["id"]})
db.customers.delete_many({"id": CUS["id"]})
if os.path.exists(TRACK):
    ids = json.load(open(TRACK))
    if ids:
        r = db.invoices.delete_many({"id": {"$in": ids}, "tenant_id": T})
        print("deleted invoices", r.deleted_count)
    os.remove(TRACK)
if "--cleanup" in sys.argv:
    print("cleaned"); sys.exit()
db.products.insert_many([{**p, "tenant_id": T, "stock": 100, "created_at": NOW} for p in PRODUCTS])
db.packages.insert_one({**PKG, "tenant_id": T, "created_at": NOW})
db.customers.insert_one(dict(CUS))
json.dump([], open(TRACK, "w"))
u = db.users.find_one({"email": "hello.reactdm@gmail.com"}, {"_id": 0})
out = {"super": create_access_token(u["id"], u["email"], u["role"], u["tenant_id"]),
       "c1": create_customer_token(CUS["id"], CUS["phone"], T)}
json.dump(out, open("/tmp/toks286.json", "w"))
print("seeded")
