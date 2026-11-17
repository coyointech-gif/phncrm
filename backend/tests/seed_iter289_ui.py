"""Iter 289 UI helper: `python seed_iter289_ui.py check|seed|clean` in the DEFAULT tenant (TEST_ docs only)."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import jwt
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TID = "tenant_rescigo_default"
IDS = ["TEST_ui289_draft", "TEST_ui289_issued"]
su = db.users.find_one({"email": "hello.reactdm@gmail.com"}, {"_id": 0, "password_hash": 0})
tok = jwt.encode({"sub": su["id"], "email": su["email"], "role": su["role"], "tenant_id": su["tenant_id"],
                  "type": "access", "exp": datetime.now(timezone.utc) + timedelta(hours=3)},
                 os.environ["JWT_SECRET"], algorithm="HS256")
H = {"Authorization": f"Bearer {tok}"}
cmd = sys.argv[1]
if cmd == "check":
    d = requests.get(f"{API}/finance/gst-fix/drafts", headers=H, timeout=30).json()
    i = requests.get(f"{API}/finance/gst-fix/issued-check", headers=H, timeout=60).json()
    print("drafts", d["scanned"], [(r["invoice_no"], r["old_total"], r["correct_total"]) for r in d["rows"]])
    print("issued", i["scanned"], len(i["rows"]), i["paid_count"], i["total_delta"])
elif cmd == "token":
    print(json.dumps({"token": tok, "user": su}))
elif cmd == "seed":
    items = [
        {"label": "Package: TEST pkg (GST incl.)", "qty": 1, "rate": 380, "amount": 380,
         "line_gst_percent": 5, "line_gst_inclusive": True},
        {"label": "Excess: biodegradable (10 kg × Rs 50/kg)", "qty": "10 kg", "rate": 50, "amount": 500,
         "package_excess": True, "line_gst_percent": 5, "line_gst_inclusive": True},
        {"label": "Extra: Bag", "qty": 1, "rate": 54, "amount": 54},
    ]
    now = datetime.now(timezone.utc).isoformat()
    for iid, st, pay in (("TEST_ui289_draft", "draft", "draft"), ("TEST_ui289_issued", "issued", "unpaid")):
        db.invoices.insert_one({"id": iid, "tenant_id": TID, "invoice_no": iid.upper(), "items": items,
                                "customer": {"id": "TEST_c", "name": "TEST_UI289 Customer"},
                                "customer_id": "TEST_c", "subtotal": 934, "gst_rate": 18, "gst_amount": 99.72,
                                "total": 1033.72, "status": st, "payment_status": pay, "source": "staff_field",
                                "field_staff_name": "TEST Staff", "created_by_role": "field_staff",
                                "created_at": now, "date": now[:10]})
    print("seeded")
elif cmd == "clean":
    print(db.invoices.delete_many({"id": {"$in": IDS}, "tenant_id": TID}).deleted_count)
    print(db.audit_logs.delete_many({"tenant_id": TID, "action": "invoice.gst_recalc",
                                     "target": {"$in": [i.upper() for i in IDS]}}).deleted_count)
