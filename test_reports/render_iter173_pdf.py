import io, json, os
import requests, pypdfium2 as pdfium
from dotenv import dotenv_values
fe = dotenv_values("/app/frontend/.env")
API = fe["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
tok = json.load(open("/app/test_reports/token_iter167.json"))["token"]
h = {"Authorization": f"Bearer {tok}"}
from pymongo import MongoClient
be = dotenv_values("/app/backend/.env")
db = MongoClient(be["MONGO_URL"])[be["DB_NAME"]]
inv = db.invoices.find_one({"tenant_id": "tenant_rescigo_default"}, {"_id":0,"id":1,"invoice_no":1})
print(inv)
r = requests.get(f"{API}/finance/invoices/{inv['id']}/pdf", headers=h, timeout=90)
doc = pdfium.PdfDocument(io.BytesIO(r.content))
doc[0].render(scale=1.5).to_pil().save("/tmp/iter173_v2_page1.png")
print("saved", os.path.getsize("/tmp/iter173_v2_page1.png"))
print(doc[0].get_textpage().get_text_range()[:1500])
