"""Render a 100-item and a 27-item invoice PDF to PNGs for visual audit."""
import io, json, os, uuid
import requests
from dotenv import dotenv_values
from pymongo import MongoClient
import pypdfium2 as pdfium

fe = dotenv_values("/app/frontend/.env")
API = (os.environ.get("REACT_APP_BACKEND_URL") or fe.get("REACT_APP_BACKEND_URL")).rstrip("/") + "/api"
be = dotenv_values("/app/backend/.env")
cl = MongoClient(be["MONGO_URL"]); db = cl[be["DB_NAME"]]
tok = json.load(open("/app/test_reports/token_iter167.json"))["token"]
h = {"Authorization": f"Bearer {tok}"}
TENANT = "tenant_rescigo_default"

src = db.invoices.find_one({"tenant_id": TENANT}, {"_id": 0})
ids = []
for n in (27, 100):
    tmp = dict(src)
    tmp["id"] = f"TEST_vis_{uuid.uuid4().hex[:8]}"
    tmp["invoice_no"] = f"TEST-VIS-{n}"
    tmp["items"] = [{"label": f"Service line {i} for visual audit", "qty": i % 5 + 1,
                     "rate": 12.5, "amount": 12.5} for i in range(n)]
    tmp["subtotal"] = 12.5 * n; tmp["gst_amount"] = 0.0; tmp["gst_rate"] = 0
    tmp["total"] = 12.5 * n
    db.invoices.insert_one(tmp); ids.append(tmp["id"])
    r = requests.get(f"{API}/finance/invoices/{tmp['id']}/pdf?paper=a4", headers=h, timeout=180)
    print(n, "items ->", r.status_code, len(r.content), "bytes")
    doc = pdfium.PdfDocument(io.BytesIO(r.content))
    print("   pages:", len(doc))
    for i in range(len(doc)):
        txt = doc[i].get_textpage().get_text_range()
        rows = txt.count("Service line")
        print(f"   page {i+1}: rows={rows} billto={'BILL TO' in txt} "
              f"cont={'(continued)' in txt} bottom={'TOTAL PAYABLE' in txt}")
        doc[i].render(scale=1.3).to_pil().save(f"/app/test_reports/iter174_{n}items_p{i+1}.png")

db.invoices.delete_many({"id": {"$in": ids}})
print("cleaned", ids)
