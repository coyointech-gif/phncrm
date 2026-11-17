"""Seed / cleanup TEST_ data for iter287 UI test. usage: python seed_iter287_ui.py seed|cleanup|setcode <otp_id>"""
import hashlib, json, os, sys, uuid
from datetime import datetime, timezone
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
sys.path.insert(0, "/app/backend")
from pymongo import MongoClient
from core import create_access_token

TID = "tenant_rescigo_default"
d = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
STATE = "/tmp/iter287_ui.json"
now = datetime.now(timezone.utc).isoformat()

if sys.argv[1] == "seed":
    u = d.users.find_one({"role": "superadmin", "tenant_id": TID, "deleted_at": None}, {"_id": 0, "password_hash": 0})
    st = {"srs": [], "drafts": [], "draft_srs": []}
    for i in range(2):
        sid = str(uuid.uuid4())
        d.service_requests.insert_one({"id": sid, "tenant_id": TID, "request_no": f"TEST_SR-UI{i}", "customer_name": "TEST_UI Cust",
                                       "status": "COMPLETED", "completed_at": now, "priority": "NORMAL", "events": []})
        st["srs"].append(sid)
        sid2, iid = str(uuid.uuid4()), str(uuid.uuid4())
        d.service_requests.insert_one({"id": sid2, "tenant_id": TID, "request_no": f"TEST_SR-DR{i}", "customer_name": "TEST_UI Cust",
                                       "status": "COMPLETED", "completed_at": now, "priority": "NORMAL", "events": [],
                                       "draft_invoice_id": iid})
        d.invoices.insert_one({"id": iid, "tenant_id": TID, "invoice_no": f"TEST_DRAFT-UI{i}", "status": "draft",
                               "payment_status": "draft", "total": 100.0 + i, "customer_name": "TEST_UI Cust",
                               "service_request_id": sid2, "created_at": now})
        st["drafts"].append(iid); st["draft_srs"].append(sid2)
    st["token"] = create_access_token(u["id"], u["email"], u["role"], u["tenant_id"])
    st["user"] = u
    json.dump(st, open(STATE, "w"), default=str)
    print(json.dumps({k: v for k, v in st.items() if k != "user"}))
elif sys.argv[1] == "setcode":
    oid = sys.argv[2]
    r = d.bulk_delete_otps.update_one({"id": oid}, {"$set": {"code_hash": hashlib.sha256(f"{oid}:654321".encode()).hexdigest()}})
    print("updated", r.modified_count)
elif sys.argv[1] == "latest":
    st = json.load(open(STATE))
    o = d.bulk_delete_otps.find_one({"user_id": st["user"]["id"]}, {"_id": 0, "code_hash": 0}, sort=[("created_at", -1)])
    print(json.dumps(o, default=str))
elif sys.argv[1] == "status":
    st = json.load(open(STATE))
    print([(s["request_no"], s["status"], s.get("billing_closed")) for s in d.service_requests.find({"id": {"$in": st["srs"] + st["draft_srs"]}})])
    print("drafts left", d.invoices.count_documents({"id": {"$in": st["drafts"]}}), "archived", d.deleted_invoices.count_documents({"id": {"$in": st["drafts"]}}))
elif sys.argv[1] == "cleanup":
    st = json.load(open(STATE))
    d.service_requests.delete_many({"id": {"$in": st["srs"] + st["draft_srs"]}})
    d.invoices.delete_many({"id": {"$in": st["drafts"]}})
    d.deleted_invoices.delete_many({"id": {"$in": st["drafts"]}})
    print("cleaned")
