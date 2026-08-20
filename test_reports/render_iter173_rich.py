import io, json
import requests, pypdfium2 as pdfium
from dotenv import dotenv_values
from pymongo import MongoClient
fe = dotenv_values("/app/frontend/.env"); be = dotenv_values("/app/backend/.env")
API = fe["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
tok = json.load(open("/app/test_reports/token_iter167.json"))["token"]
h = {"Authorization": f"Bearer {tok}"}
db = MongoClient(be["MONGO_URL"])[be["DB_NAME"]]
inv = db.invoices.find_one({"tenant_id":"tenant_rescigo_default","invoice_no":"RSG-INV-2026-000120"}, {"_id":0})
if not inv:
    inv = db.invoices.find_one({"tenant_id":"tenant_rescigo_default","items.3":{"$exists":True}}, {"_id":0})
print(inv["invoice_no"], "items=", len(inv.get("items") or []), "customer=", inv.get("customer"))
r = requests.get(f"{API}/finance/invoices/{inv['id']}/pdf", headers=h, timeout=90)
doc = pdfium.PdfDocument(io.BytesIO(r.content))
doc[0].render(scale=1.5).to_pil().save("/tmp/iter173_v2_rich.png")
print(doc[0].get_textpage().get_text_range()[:2500])
# also check an invoice with many items to test overflow / pagination
big = db.invoices.find_one({"tenant_id":"tenant_rescigo_default","items.14":{"$exists":True}}, {"_id":0,"id":1,"invoice_no":1,"items":1})
if big:
    print("BIG:", big["invoice_no"], len(big["items"]))
    rb = requests.get(f"{API}/finance/invoices/{big['id']}/pdf", headers=h, timeout=90)
    db2 = pdfium.PdfDocument(io.BytesIO(rb.content))
    print("pages:", len(db2))
    db2[0].render(scale=1.5).to_pil().save("/tmp/iter173_v2_big.png")
else:
    print("no invoice with >14 items")
