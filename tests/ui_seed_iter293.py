import os, sys, json, jwt
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv; load_dotenv("/app/backend/.env")
from pymongo import MongoClient
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TID = "tenant_rescigo_default"; S = os.environ["JWT_SECRET"]
CID = "TEST_iabills_293"; PHONE = "9811293293"; IIDS = ["TEST_iabill_293a", "TEST_iabill_293b"]
today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
d1 = today.replace(day=1).isoformat(); d2 = today.isoformat()
if sys.argv[1] == "seed":
    db.customers.insert_one({"id": CID, "tenant_id": TID, "name": "TEST_IABills", "phone": PHONE, "customer_code": "TESTIA293",
                             "status": "approved", "wallet_balance": 250.456, "created_at": datetime.now(timezone.utc).isoformat()})
    for iid, no, amt, d in [(IIDS[0], "TEST-IA-293A", 400.0, d1), (IIDS[1], "TEST-IA-293B", 150.75, d2)]:
        db.invoices.insert_one({"id": iid, "tenant_id": TID, "invoice_no": no, "customer_id": CID,
            "customer": {"id": CID, "name": "TEST_IABills", "phone": PHONE},
            "items": [{"description": "TEST svc", "quantity": 1, "unit": "nos", "rate": amt, "amount": amt}],
            "subtotal": amt, "gst_rate": 0, "gst_amount": 0, "total": amt, "balance_due": amt,
            "date": d, "service_date": d, "status": "issued", "payment_status": "unpaid",
            "created_at": datetime.now(timezone.utc).isoformat()})
    u = db.users.find_one({"email": "hello.reactdm@gmail.com"}, {"_id": 0, "password_hash": 0})
    tok = jwt.encode({"sub": u["id"], "email": u["email"], "role": u["role"], "tenant_id": TID, "type": "access",
                      "exp": datetime.now(timezone.utc) + timedelta(hours=3)}, S, algorithm="HS256")
    json.dump({"tok": tok, "user": u}, open("/tmp/ui293.json", "w"), default=str)
    print("seeded", d1, d2)
elif sys.argv[1] == "state":
    for iid in IIDS:
        print(db.invoices.find_one({"id": iid}, {"_id": 0, "invoice_no": 1, "payment_status": 1, "balance_due": 1, "payment_method": 1, "wallet_paid_amount": 1}))
    print(db.customers.find_one({"id": CID}, {"_id": 0, "wallet_balance": 1}))
else:
    db.invoices.delete_many({"id": {"$in": IIDS}, "tenant_id": TID})
    db.transactions.delete_many({"invoice_id": {"$in": IIDS}, "tenant_id": TID})
    db.customer_wallet_txns.delete_many({"customer_id": CID, "tenant_id": TID})
    db.customer_popups.delete_many({"customer_id": CID, "tenant_id": TID})
    db.customers.delete_one({"id": CID, "tenant_id": TID}); print("cleaned")
