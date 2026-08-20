"""Confirm the 28-item overflow 500 is v2-specific (a5 legacy should pass)."""
import json, uuid, requests
from dotenv import dotenv_values
from pymongo import MongoClient
fe = dotenv_values("/app/frontend/.env"); be = dotenv_values("/app/backend/.env")
API = fe["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
tok = json.load(open("/app/test_reports/token_iter167.json"))["token"]
h = {"Authorization": f"Bearer {tok}"}
db = MongoClient(be["MONGO_URL"])[be["DB_NAME"]]
src = db.invoices.find_one({"tenant_id": "tenant_rescigo_default"}, {"_id": 0})
tmp = dict(src)
tmp["id"] = f"TEST_ovf2_{uuid.uuid4().hex[:8]}"
tmp["invoice_no"] = "TEST-OVF2"
tmp["items"] = [{"label": f"Line {i}", "qty": 1, "rate": 10.0, "amount": 10.0} for i in range(32)]
tmp["subtotal"] = 320.0; tmp["gst_amount"] = 0.0; tmp["total"] = 320.0
db.invoices.insert_one(tmp)
try:
    for q in ("", "?paper=a5", "?paper=thermal", "?detailed=1"):
        r = requests.get(f"{API}/finance/invoices/{tmp['id']}/pdf{q}", headers=h, timeout=120)
        print(f"32 items {q or '(a4 default)'} -> {r.status_code}")
finally:
    db.invoices.delete_one({"id": tmp["id"]})
