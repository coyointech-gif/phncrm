import os, sys, json, jwt
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv; load_dotenv("/app/backend/.env")
from pymongo import MongoClient
db=MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TID="tenant_rescigo_default"; S=os.environ["JWT_SECRET"]
CID="TEST_walui_292"; PHONE="9811292292"; IID="TEST_invui_292"; NO="TEST-WALUI-292"
if sys.argv[1]=="seed":
    db.customers.insert_one({"id":CID,"tenant_id":TID,"name":"TEST_WalletUI","phone":PHONE,"status":"approved","wallet_balance":100.5,"created_at":datetime.now(timezone.utc).isoformat()})
    db.invoices.insert_one({"id":IID,"tenant_id":TID,"invoice_no":NO,"customer_id":CID,"customer":{"id":CID,"name":"TEST_WalletUI","phone":PHONE},
      "items":[{"description":"TEST service","quantity":1,"unit":"nos","rate":150.75,"amount":150.75}],"subtotal":150.75,"gst_rate":0,"gst_amount":0,"total":150.75,
      "date":"2026-01-10","status":"issued","payment_status":"unpaid","created_at":datetime.now(timezone.utc).isoformat()})
    u=db.users.find_one({"email":"hello.reactdm@gmail.com"},{"_id":0,"password_hash":0})
    tok=jwt.encode({"sub":u["id"],"email":u["email"],"role":u["role"],"tenant_id":TID,"type":"access","exp":datetime.now(timezone.utc)+timedelta(hours=3)},S,algorithm="HS256")
    ct=jwt.encode({"sub":CID,"phone":PHONE,"tenant_id":TID,"type":"customer","exp":datetime.now(timezone.utc)+timedelta(days=1)},S,algorithm="HS256")
    cust=db.customers.find_one({"id":CID},{"_id":0})
    json.dump({"tok":tok,"user":u,"ct":ct,"cust":cust},open("/tmp/ui292.json","w"),default=str)
elif sys.argv[1]=="state":
    print(db.invoices.find_one({"id":IID},{"_id":0,"payment_status":1,"balance_due":1,"wallet_paid_amount":1}), db.customers.find_one({"id":CID},{"_id":0,"wallet_balance":1}))
else:
    db.invoices.delete_many({"id":{"$in":[IID,IID+"b"]},"tenant_id":TID}); db.transactions.delete_many({"invoice_id":{"$in":[IID,IID+"b"]},"tenant_id":TID})
    db.customer_wallet_txns.delete_many({"customer_id":CID,"tenant_id":TID}); db.customer_popups.delete_many({"customer_id":CID,"tenant_id":TID})
    db.customers.delete_one({"id":CID,"tenant_id":TID}); print("cleaned")
