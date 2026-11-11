# Iter 286 — GST-inclusive products, per-line GST rounding, PDF GST SUMMARY table, old invoices untouched
# Prereq: python /app/test_reports/iter286_seed.py  (cleanup: --cleanup)
import io, json, os, hashlib
import pytest, requests
from pypdf import PdfReader

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL")
if not BASE_URL:
    for ln in open("/app/frontend/.env"):
        if ln.startswith("REACT_APP_BACKEND_URL="):
            BASE_URL = ln.split("=", 1)[1].strip()
BASE_URL = BASE_URL.rstrip("/")
TOK = json.load(open("/tmp/toks286.json"))
TRACK = "/tmp/iter286_invoices.json"
H = {"Authorization": f"Bearer {TOK['super']}"}


def _track(iid):
    ids = json.load(open(TRACK)) if os.path.exists(TRACK) else []
    ids.append(iid); json.dump(ids, open(TRACK, "w"))


def _create(payload):
    r = requests.post(f"{BASE_URL}/api/finance/invoices", json=payload, headers=H, timeout=30)
    assert r.status_code == 200, r.text
    inv = r.json(); _track(inv["id"])
    return inv


def _pdf_text(iid):
    r = requests.get(f"{BASE_URL}/api/finance/invoices/{iid}/pdf?paper=a4", headers=H, timeout=60)
    assert r.status_code == 200, r.text[:300]
    assert r.headers["content-type"].startswith("application/pdf")
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(r.content)).pages)


STORE = {}


# ---- Product GST modes ----
def test_inclusive_product_18():
    inv = _create({"walkin_name": "TEST_GST286 incl", "product_lines": [{"product_id": "TEST_gst286_p_incl", "quantity": 1}],
                   "service_date": "2019-04-01"})
    assert inv["subtotal"] == 18 and inv["gst_added"] == 0
    assert inv["gst_embedded"] == 2.75 and inv["gst_amount"] == 2.75 and inv["total"] == 18
    g = requests.get(f"{BASE_URL}/api/finance/invoices/{inv['id']}", headers=H, timeout=30)
    if g.status_code == 200:
        assert g.json()["total"] == 18
    STORE["single"] = inv["id"]


def test_exclusive_product_18():
    inv = _create({"walkin_name": "TEST_GST286 excl", "product_lines": [{"product_id": "TEST_gst286_p_excl", "quantity": 1}],
                   "service_date": "2019-04-01"})
    assert inv["gst_added"] == 3.24 and inv["gst_embedded"] == 0 and inv["total"] == 21.24


def test_non_gst_product_legacy_default():
    inv = _create({"walkin_name": "TEST_GST286 nogst", "product_lines": [{"product_id": "TEST_gst286_p_nogst", "quantity": 1}],
                   "service_date": "2019-04-01"})
    # tenant default 18% exclusive
    assert inv["gst_added"] == 18.0 and inv["total"] == 118.0
    assert inv["gst_breakdown"][0]["mode"] == "exclusive"


def test_inclusive_product_qty3():
    inv = _create({"walkin_name": "TEST_GST286 qty3", "product_lines": [{"product_id": "TEST_gst286_p_incl", "quantity": 3}],
                   "service_date": "2019-04-01"})
    assert inv["total"] == 54 and inv["gst_embedded"] == 8.24  # 54 - 54/1.18 = 8.237


# ---- Mixed package 5% incl + product 18% incl ----
def test_mixed_package_and_product():
    inv = _create({"walkin_name": "TEST_GST286 mixed", "package_id": "TEST_gst286_pkg",
                   "product_lines": [{"product_id": "TEST_gst286_p_incl", "quantity": 1}], "service_date": "2019-04-02"})
    assert inv["total"] == 398 and inv["gst_amount"] == 20.85 and inv["gst_added"] == 0
    rates = sorted({b["gst_percent"] for b in inv["gst_breakdown"]})
    assert rates == [5.0, 18.0]
    STORE["mixed"] = inv["id"]


def test_pdf_mixed_has_gst_summary():
    iid = STORE.get("mixed") or pytest.skip("no mixed invoice")
    txt = _pdf_text(iid)
    assert "GST SUMMARY" in txt, txt[-800:]
    assert "GST (total)" in txt
    assert "5%" in txt and "18%" in txt
    assert "18.10" in txt and "2.75" in txt and "20.85" in txt
    print(txt[-1500:])


def test_pdf_single_rate_label():
    iid = STORE.get("single") or pytest.skip()
    txt = _pdf_text(iid)
    assert "GST SUMMARY" in txt and "GST (18%)" in txt


def test_pdf_package_only_5pct_label():
    inv = _create({"walkin_name": "TEST_GST286 pkgonly", "package_id": "TEST_gst286_pkg", "service_date": "2019-04-03"})
    assert inv["total"] == 380 and inv["gst_amount"] == 18.10
    txt = _pdf_text(inv["id"])
    assert "GST (5%)" in txt and "GST SUMMARY" in txt


def test_pdf_a5_and_thermal_ok():
    iid = STORE.get("mixed") or pytest.skip()
    for paper in ("a5", "thermal"):
        r = requests.get(f"{BASE_URL}/api/finance/invoices/{iid}/pdf?paper={paper}", headers=H, timeout=60)
        assert r.status_code == 200, (paper, r.text[:200])


# ---- Old invoices untouched ----
def test_old_invoice_not_recalculated():
    import sys; sys.path.insert(0, "/app/backend")
    from dotenv import load_dotenv; load_dotenv("/app/backend/.env")
    from pymongo import MongoClient
    db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    old = db.invoices.find_one({"tenant_id": "tenant_rescigo_default", "id": {"$not": {"$regex": "^TEST_"}},
                                "created_at": {"$lt": "2026-01-01"}}, {"_id": 0})
    if not old:
        old = db.invoices.find_one({"tenant_id": "tenant_rescigo_default"}, {"_id": 0}, sort=[("created_at", 1)])
    before = hashlib.md5(json.dumps(old, sort_keys=True, default=str).encode()).hexdigest()
    txt = _pdf_text(old["id"])
    assert old["invoice_no"] in txt or "INVOICE" in txt
    after_doc = db.invoices.find_one({"id": old["id"]}, {"_id": 0})
    after = hashlib.md5(json.dumps(after_doc, sort_keys=True, default=str).encode()).hexdigest()
    assert before == after
