"""Iter 285 seed/cleanup: TEST_ customers + invoices for due-reminder & service-date tests. Usage: python iter285_seed.py [--cleanup]"""
import os, sys, json
sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
from pymongo import MongoClient
from core import create_access_token, create_customer_token
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
T = "tenant_rescigo_default"
CUS = [
    {"id": "TEST_dr285_c1", "tenant_id": T, "name": "TEST_DR Alpha", "phone": "9000022221", "email": "delivered@resend.dev", "customer_code": "TDR1", "status": "active"},
    {"id": "TEST_dr285_c2", "tenant_id": T, "name": "TEST_DR Beta", "phone": "9000022222", "customer_code": "TDR2", "status": "active"},
]
INV = [
    {"id": "TEST_dr285_i1", "invoice_no": "TDR285-1", "customer_id": "TEST_dr285_c1", "customer": {"name": "TEST_DR Alpha", "phone": "9000022221"},
     "date": "2019-03-15", "service_date": "2019-03-10", "total": 400, "subtotal": 400, "payment_status": "unpaid", "status": "issued"},
    {"id": "TEST_dr285_i2", "invoice_no": "TDR285-2", "customer_id": "TEST_dr285_c1", "customer": {"name": "TEST_DR Alpha"},
     "date": "2019-03-16", "service_completed_at": "2019-03-11T09:00:00+00:00", "total": 250, "subtotal": 250, "balance_due": 100,
     "payment_status": "unpaid", "status": "issued"},
    {"id": "TEST_dr285_i3", "invoice_no": "TDR285-3", "customer_id": "TEST_dr285_c2", "customer": {"name": "TEST_DR Beta", "phone": "9000022222"},
     "date": "2019-03-17", "service_date": "2019-03-12", "total": 150, "subtotal": 150, "payment_status": "unpaid", "status": "issued"},
    {"id": "TEST_dr285_i4", "invoice_no": "TDR285-4", "customer_id": "TEST_dr285_c2", "customer": {"name": "TEST_DR Beta"},
     "date": "2019-03-18", "service_date": "2019-03-12", "total": 80, "subtotal": 80, "payment_status": "paid", "status": "issued"},
    {"id": "TEST_dr285_i5", "invoice_no": "TDR285-5", "customer": {"name": "TEST_DR Walkin"},
     "date": "2019-03-19", "service_date": "2019-03-13", "total": 60, "subtotal": 60, "payment_status": "unpaid", "status": "issued"},
]
ids_c = [c["id"] for c in CUS]; ids_i = [i["id"] for i in INV]
db.customers.delete_many({"id": {"$in": ids_c}})
db.invoices.delete_many({"id": {"$in": ids_i}})
db.customer_popups.delete_many({"customer_id": {"$in": ids_c}})
db.users.delete_many({"id": {"$in": ["TEST_iter285_office", "TEST_iter285_hr"]}})
if "--cleanup" in sys.argv:
    print("cleaned"); sys.exit()
db.customers.insert_many([dict(c) for c in CUS])
db.invoices.insert_many([{**i, "tenant_id": T, "created_at": i["date"] + "T05:00:00+00:00"} for i in INV])
u = db.users.find_one({"email": "hello.reactdm@gmail.com"}, {"_id": 0})
out = {"super": create_access_token(u["id"], u["email"], u["role"], u["tenant_id"])}
for uid, role in [("TEST_iter285_office", "office_staff"), ("TEST_iter285_hr", "hr")]:
    db.users.insert_one({"id": uid, "email": uid.lower() + "@example.com", "name": uid, "role": role, "status": "active", "tenant_id": T})
    out[role] = create_access_token(uid, uid.lower() + "@example.com", role, T)
out["c1"] = create_customer_token("TEST_dr285_c1", "9000022221", T)
out["c2"] = create_customer_token("TEST_dr285_c2", "9000022222", T)
json.dump(out, open("/tmp/toks285.json", "w"))
print("seeded")
