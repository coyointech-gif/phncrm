"""Find the item-count threshold at which the v2 renderer 500s."""
import json, uuid, requests
from dotenv import dotenv_values
from pymongo import MongoClient
fe = dotenv_values("/app/frontend/.env"); be = dotenv_values("/app/backend/.env")
API = fe["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
tok = json.load(open("/app/test_reports/token_iter167.json"))["token"]
h = {"Authorization": f"Bearer {tok}"}
db = MongoClient(be["MONGO_URL"])[be["DB_NAME"]]
src = db.invoices.find_one({"tenant_id": "tenant_rescigo_default"}, {"_id": 0})
for n in (25, 26, 28, 32):
    tmp = dict(src)
    tmp["id"] = f"TEST_thr_{uuid.uuid4().hex[:8]}"
    tmp["invoice_no"] = f"TEST-THR-{n}"
    tmp["items"] = [{"label": f"Line {i}", "qty": 1, "rate": 10.0, "amount": 10.0}
                    for i in range(n)]
    tmp["subtotal"] = 10.0 * n; tmp["gst_amount"] = 0.0; tmp["total"] = 10.0 * n
    db.invoices.insert_one(tmp)
    try:
        r = requests.get(f"{API}/finance/invoices/{tmp['id']}/pdf", headers=h, timeout=120)
        print(f"items={n:3d} -> {r.status_code}")
    finally:
        db.invoices.delete_one({"id": tmp["id"]})
