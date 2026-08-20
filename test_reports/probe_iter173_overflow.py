"""Overflow probe — 40-item invoice through the v2 renderer."""
import io, json, sys, uuid, requests
import pypdfium2 as pdfium
from dotenv import dotenv_values
from pymongo import MongoClient
fe = dotenv_values("/app/frontend/.env"); be = dotenv_values("/app/backend/.env")
API = fe["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
tok = json.load(open("/app/test_reports/token_iter167.json"))["token"]
h = {"Authorization": f"Bearer {tok}"}
db = MongoClient(be["MONGO_URL"])[be["DB_NAME"]]
src = db.invoices.find_one({"tenant_id": "tenant_rescigo_default"}, {"_id": 0})
tmp = dict(src)
tmp["id"] = f"TEST_ovf_{uuid.uuid4().hex[:8]}"
tmp["invoice_no"] = f"TEST-OVF-{uuid.uuid4().hex[:6].upper()}"
tmp["items"] = [{"label": f"Line item number {i} description", "qty": 1,
                 "rate": 10.0, "amount": 10.0} for i in range(1, 41)]
tmp["subtotal"] = 400.0; tmp["gst_amount"] = 0.0; tmp["total"] = 400.0
db.invoices.insert_one(tmp)
try:
    r = requests.get(f"{API}/finance/invoices/{tmp['id']}/pdf", headers=h, timeout=120)
    print("status:", r.status_code, "bytes:", len(r.content))
    if r.status_code == 200 and r.content[:4] == b"%PDF":
        doc = pdfium.PdfDocument(io.BytesIO(r.content))
        print("pages:", len(doc))
        txts = [doc[i].get_textpage().get_text_range() for i in range(min(len(doc), 3))]
        for i, t in enumerate(txts):
            nums = [f"number {n} " in t for n in (1, 20, 40)]
            print(f"page{i+1}: has item1={nums[0]} item20={nums[1]} item40={nums[2]}")
        doc[0].render(scale=1.2).to_pil().save("/tmp/iter173_ovf_p1.png")
        if len(doc) > 1:
            doc[1].render(scale=1.2).to_pil().save("/tmp/iter173_ovf_p2.png")
    else:
        print("BODY:", r.text[:500])
finally:
    db.invoices.delete_one({"id": tmp["id"]})
