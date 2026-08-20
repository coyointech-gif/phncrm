"""Iter 173 — Live geo endpoint fixes + redesigned A4 Tax Invoice PDF.

Covers:
  * GET /api/live/staff-locations  (0,0 + orphan row filtering)
  * GET /api/live/customer-locations (explicit None coord picks)
  * GET /api/finance/invoices/{id}/pdf  (v2 red design on a4, legacy on a5)
  * PDF regressions: detailed=1 appends audit page, PAY/refund rows
  * Spot checks: /api/staff-app/nearby, /api/staff-app/tasks/{id}/customer-bags
"""
import io
import json
import os
import uuid

import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

fe = dotenv_values("/app/frontend/.env")
BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL") or fe.get("REACT_APP_BACKEND_URL")).rstrip("/")
API = f"{BASE_URL}/api"

be = dotenv_values("/app/backend/.env")
MONGO_URL = be.get("MONGO_URL")
DB_NAME = be.get("DB_NAME")
TENANT = "tenant_rescigo_default"


@pytest.fixture(scope="session")
def mdb():
    cl = MongoClient(MONGO_URL)
    yield cl[DB_NAME]
    cl.close()


@pytest.fixture(scope="session")
def admin_token():
    with open("/app/test_reports/token_iter167.json") as f:
        return json.load(f)["token"]


@pytest.fixture(scope="session")
def client(admin_token):
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {admin_token}",
                      "Content-Type": "application/json"})
    return s


# ---------------- live/staff-locations ----------------
class TestStaffLocations:
    def test_no_zero_coords_and_no_orphans(self, client, mdb):
        r = client.get(f"{API}/live/staff-locations", timeout=60)
        assert r.status_code == 200, r.text
        rows = r.json()
        assert isinstance(rows, list)
        raw_count = mdb.staff_tracking.count_documents({"tenant_id": TENANT})
        assert len(rows) <= raw_count, f"API {len(rows)} > raw {raw_count}"
        staff_ids = {s["id"] for s in mdb.field_staff.find({"tenant_id": TENANT}, {"id": 1})}
        for row in rows:
            lat, lng = float(row["latitude"]), float(row["longitude"])
            assert not (abs(lat) < 0.001 and abs(lng) < 0.001), f"0,0 row leaked: {row}"
            assert row.get("staff_name"), f"unresolved staff_name: {row}"
            assert row["staff_id"] in staff_ids, f"orphan row: {row}"
            assert "role" in row and "phone" in row
        print(f"staff-locations: {len(rows)} clean rows / {raw_count} raw tracking docs")

    def test_seeded_zero_and_orphan_rows_are_dropped(self, client, mdb):
        zero_id = f"TEST_zero_{uuid.uuid4().hex[:8]}"
        orphan_id = f"TEST_orphan_{uuid.uuid4().hex[:8]}"
        # zero_id gets a real field_staff doc but 0,0 coords
        mdb.field_staff.insert_one({"id": zero_id, "tenant_id": TENANT,
                                    "name": "TEST_ZeroStaff", "phone": "9999900001",
                                    "role": "collector", "status": "active"})
        mdb.staff_tracking.insert_many([
            {"tenant_id": TENANT, "staff_id": zero_id, "latitude": 0.0,
             "longitude": 0.0, "activity": "idle", "updated_at": "2026-07-01T00:00:00Z"},
            {"tenant_id": TENANT, "staff_id": orphan_id, "latitude": 9.95,
             "longitude": 76.28, "activity": "idle", "updated_at": "2026-07-01T00:00:00Z"},
        ])
        try:
            rows = client.get(f"{API}/live/staff-locations", timeout=60).json()
            ids = [r["staff_id"] for r in rows]
            assert zero_id not in ids, "0,0 ping not filtered"
            assert orphan_id not in ids, "orphan tracking row not filtered"
        finally:
            mdb.staff_tracking.delete_many({"staff_id": {"$in": [zero_id, orphan_id]}})
            mdb.field_staff.delete_one({"id": zero_id})


# ---------------- live/customer-locations ----------------
class TestCustomerLocations:
    def test_legit_zero_latitude_not_overridden(self, client, mdb):
        cid = f"TEST_cust_{uuid.uuid4().hex[:8]}"
        mdb.customers.insert_one({
            "id": cid, "tenant_id": TENANT, "name": "TEST_ZeroLat Customer",
            "phone": "9999900002", "customer_code": "TESTZL1", "status": "approved",
            "latitude": 0.0, "longitude": 76.0,
            "last_location": {"lat": 9.9312, "lng": 76.2673},
        })
        try:
            r = client.get(f"{API}/live/customer-locations", timeout=90)
            assert r.status_code == 200, r.text
            rows = r.json()
            row = next((x for x in rows if x["id"] == cid), None)
            assert row is not None, "seeded customer missing from response"
            assert row["latitude"] == 0.0, f"lat fell through to last_location: {row}"
            assert row["longitude"] == 76.0
            for x in rows:
                assert isinstance(x["latitude"], (int, float))
        finally:
            mdb.customers.delete_one({"id": cid})


# ---------------- Invoice PDF v2 ----------------
@pytest.fixture(scope="session")
def any_invoice(mdb):
    inv = mdb.invoices.find_one({"tenant_id": TENANT}, {"_id": 0, "id": 1, "invoice_no": 1})
    if not inv:
        pytest.skip("no invoices in db")
    return inv


def _text_of_page(pdf_bytes, page=0):
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(io.BytesIO(pdf_bytes))
    tp = doc[page].get_textpage()
    return tp.get_text_range()


class TestInvoicePdfV2:
    def test_a4_returns_new_design(self, client, any_invoice):
        r = client.get(f"{API}/finance/invoices/{any_invoice['id']}/pdf", timeout=90)
        assert r.status_code == 200, r.text
        assert r.headers["content-type"].startswith("application/pdf")
        pdf = r.content
        assert pdf[:4] == b"%PDF"
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(io.BytesIO(pdf))
        assert len(doc) == 1, f"expected 1 page, got {len(doc)}"
        img = doc[0].render(scale=1.5).to_pil()
        assert abs(img.size[0] - 893) <= 3 and abs(img.size[1] - 1263) <= 3, img.size
        text = _text_of_page(pdf)
        for token in ("TAX INVOICE", "BILL TO", "AMOUNT IN WORDS",
                      "TOTAL PAYABLE", "SCAN TO PAY"):
            assert token in text.upper(), f"missing '{token}' in v2 PDF text"
        assert text.count(any_invoice["invoice_no"]) == 1, \
            f"invoice_no appears {text.count(any_invoice['invoice_no'])} times"

    def test_a5_still_legacy(self, client, any_invoice):
        r = client.get(f"{API}/finance/invoices/{any_invoice['id']}/pdf?paper=a5", timeout=90)
        assert r.status_code == 200, r.text
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(io.BytesIO(r.content))
        w, h = doc[0].get_size()
        assert abs(w - 420) < 5 and abs(h - 595) < 5, f"not A5: {w}x{h}"
        text = _text_of_page(r.content).upper()
        assert "TAX INVOICE" in text
        assert "TOTAL PAYABLE" not in text, "A5 unexpectedly used the v2 layout"

    def test_detailed_appends_audit_pages(self, client, any_invoice):
        r = client.get(f"{API}/finance/invoices/{any_invoice['id']}/pdf?detailed=1", timeout=90)
        assert r.status_code == 200, r.text
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(io.BytesIO(r.content))
        assert len(doc) >= 2, f"detailed PDF has only {len(doc)} page(s)"
        p1 = _text_of_page(r.content, 0).upper()
        p2 = _text_of_page(r.content, 1).upper()
        assert "TOTAL PAYABLE" in p1, "page 1 is not the redesigned layout"
        assert "DETAILED INVOICE" in p2, "audit page missing"

    def test_long_item_list_overflow(self, client, mdb, any_invoice):
        """DEFECT (iter173): invoice_pdf_v2.draw_invoice_v2 recurses from the
        top of the page on overflow -> RecursionError -> HTTP 500 for any
        invoice with >=27 line items. Legacy a5/thermal paths are fine."""
        src = mdb.invoices.find_one({"id": any_invoice["id"]}, {"_id": 0})
        tmp = dict(src)
        tmp["id"] = f"TEST_ovf_{uuid.uuid4().hex[:8]}"
        tmp["invoice_no"] = f"TEST-OVF-{uuid.uuid4().hex[:6].upper()}"
        tmp["items"] = [{"label": f"Line item {i}", "qty": 1, "rate": 10.0,
                         "amount": 10.0} for i in range(32)]
        tmp["subtotal"] = 320.0; tmp["gst_amount"] = 0.0; tmp["total"] = 320.0
        mdb.invoices.insert_one(tmp)
        try:
            a4 = client.get(f"{API}/finance/invoices/{tmp['id']}/pdf", timeout=120)
            a5 = client.get(f"{API}/finance/invoices/{tmp['id']}/pdf?paper=a5", timeout=120)
            assert a5.status_code == 200, "legacy a5 also broken"
            assert a4.status_code == 200, \
                f"A4 v2 layout 500s on 32-item invoice (a5={a5.status_code})"
        finally:
            mdb.invoices.delete_one({"id": tmp["id"]})

    def test_refund_invoice_renders(self, client, mdb, any_invoice):
        """Seeds a temp invoice with a PAY (refund) line and asserts the
        redesigned card shows a Refund row."""
        src = mdb.invoices.find_one({"id": any_invoice["id"]}, {"_id": 0})
        tmp = dict(src)
        tmp["id"] = f"TEST_inv_{uuid.uuid4().hex[:8]}"
        tmp["invoice_no"] = f"TEST-REFUND-{uuid.uuid4().hex[:6].upper()}"
        tmp["items"] = [
            {"label": "Collection charge", "qty": 1, "rate": 200.0, "amount": 200.0},
            {"label": "PAY Scrap paper", "qty": 5, "rate": 12.0, "amount": -60.0,
             "transaction_type": "PAY"},
        ]
        tmp["subtotal"] = 140.0
        tmp["gst_amount"] = 0.0
        tmp["total"] = 140.0
        mdb.invoices.insert_one(tmp)
        try:
            r = client.get(f"{API}/finance/invoices/{tmp['id']}/pdf", timeout=90)
            assert r.status_code == 200, r.text
            text = _text_of_page(r.content).upper()
            assert "REFUND" in text, f"refund label missing. text={text[:600]}"
        finally:
            mdb.invoices.delete_one({"id": tmp["id"]})


# ---------------- regression spot checks ----------------
class TestSpotChecks:
    @pytest.fixture(scope="class")
    def staff_token(self):
        r = requests.post(f"{API}/public/staff/login/otp", json={"phone": "9447739059"}, timeout=60)
        assert r.status_code == 200, r.text
        otp = r.json().get("dev_otp")
        assert otp, r.text
        v = requests.post(f"{API}/public/staff/login/verify",
                          json={"phone": "9447739059", "otp": otp}, timeout=60)
        assert v.status_code == 200, v.text
        return v.json()["token"]

    def test_nearby_four_layers(self, staff_token):
        h = {"Authorization": f"Bearer {staff_token}"}
        r = requests.get(f"{API}/staff-app/nearby?lat=9.9312&lng=76.2673&radius_m=5000",
                         headers=h, timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ("customers", "field_staff", "drop_locations", "godowns"):
            assert k in d, f"missing layer '{k}' — keys={list(d.keys())}"

    def test_customer_bags_for_owned_task(self, staff_token, mdb):
        h = {"Authorization": f"Bearer {staff_token}"}
        tasks = requests.get(f"{API}/staff-app/tasks", headers=h, timeout=60)
        assert tasks.status_code == 200, tasks.text
        rows = tasks.json()
        rows = rows if isinstance(rows, list) else rows.get("tasks", [])
        if not rows:
            pytest.skip("no tasks assigned to test staff")
        tid = rows[0].get("id")
        r = requests.get(f"{API}/staff-app/tasks/{tid}/customer-bags", headers=h, timeout=60)
        assert r.status_code == 200, f"{r.status_code}: {r.text[:300]}"
