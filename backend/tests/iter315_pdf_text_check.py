# Iter 315: render a QRG (bill_kind qr_bag) invoice through the default A4 (v2) and A5/legacy PDF paths and dump text
import io
from pypdf import PdfReader
from qr_billing import gst_split, bill_item, bill_totals
from pdf_service import generate_invoice_pdf

batch = {"id": "b1", "label": "TEST_ZG Batch", "waste_category": "BMW", "colour_code": "yellow", "price_per_bag": 18}
sp = gst_split(18, 10, 18, True)
inv = {"id": "i1", "tenant_id": "t", "invoice_no": "QRG-2026-000999", "date": "2026-12-02", "delivery_date": "2026-12-02",
       "challan_no": "DC-000999", "items": [bill_item(batch, "ZG100000 → ZG100009", 10, sp, "DC-000999")],
       **bill_totals(sp), "customer": {"name": "TEST"}, "status": "issued", "payment_status": "unpaid"}
for paper, cfg in (("a4", None), ("a4", {"legacy_layout": True})):
    pdf = generate_invoice_pdf(inv, {"name": "Rescigo"}, {"name": "TEST"}, "https://x", {}, paper, cfg)
    txt = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    print("=====", paper, cfg)
    for k in ("Challan", "Delivery", "Batch", "GST 18", "→", "QR-coded", "152.54", "27.46", "180"):
        print(f"  {k!r}: {k in txt}")
