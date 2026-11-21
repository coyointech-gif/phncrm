# Waste Reports: filter options, filters on report/csv/pdf, customers drill-down
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE_URL:
    for ln in open("/app/frontend/.env"):
        if ln.startswith("REACT_APP_BACKEND_URL="):
            BASE_URL = ln.split("=", 1)[1].strip().rstrip("/")
TOK = open("/app/memory/.sa_tok").read().strip()
WT = "b92d8b4f-47b9-47f5-8379-9510cc28eefd"
RANGE = {"period": "custom", "from_": "2026-01-01", "to": "2026-12-31"}


@pytest.fixture(scope="module")
def s():
    x = requests.Session()
    x.headers.update({"Authorization": f"Bearer {TOK}"})
    return x


@pytest.fixture(scope="module")
def opts(s):
    r = s.get(f"{BASE_URL}/api/waste-types/report/filter-options")
    assert r.status_code == 200, r.text
    return r.json()


def _row(s, **p):
    r = s.get(f"{BASE_URL}/api/waste-types/report", params={**RANGE, **p})
    assert r.status_code == 200, r.text
    d = r.json()
    return d, next((x for x in d["rows"] if x["waste_type_id"] == WT), None)


def _cust(s, **p):
    r = s.get(f"{BASE_URL}/api/waste-types/report/customers", params={**RANGE, "waste_type_id": WT, **p})
    assert r.status_code == 200, r.text
    return r.json()


# filter-options
def test_filter_options_shape(opts):
    for k in ("states", "districts", "lsgds", "wards", "zones", "field_staff"):
        assert k in opts and isinstance(opts[k], list)
    assert opts["states"] and opts["districts"] and opts["lsgds"] and opts["wards"]
    assert all({"id", "name", "parent_id"} <= set(o) for o in opts["zones"])
    assert all({"id", "name"} <= set(o) for o in opts["field_staff"])
    assert any(z["name"] and "Pettah" in z["name"] for z in opts["zones"])


def test_filter_options_requires_auth():
    r = requests.get(f"{BASE_URL}/api/waste-types/report/filter-options")
    assert r.status_code in (401, 403)


# date_basis
def test_date_basis_invoice_vs_service(s):
    d1, r1 = _row(s, date_basis="invoice")
    d2, r2 = _row(s, date_basis="service")
    assert r1["billed_kg"] == pytest.approx(21.83, abs=0.01)
    assert r2["billed_kg"] == pytest.approx(7.18, abs=0.01)
    assert d1["date_basis"].startswith("invoice date")
    assert d2["date_basis"].startswith("service date")


def test_date_basis_invalid(s):
    for ep in ("report", "report.csv", "report.pdf", "report/customers"):
        r = s.get(f"{BASE_URL}/api/waste-types/{ep}", params={**RANGE, "date_basis": "foo", "waste_type_id": WT})
        assert r.status_code == 400, (ep, r.status_code)


# location filters
def test_location_filters(s):
    c = _cust(s)
    assert c["rows"][0]["customer_code"] == "TH26D0001"
    import sys
    sys.path.insert(0, "/app/backend")
    lsgd_name = c["rows"][0]["lsgd"]
    assert "Thiruvananthapuram" in lsgd_name
    # get ids from filter-options
    o = s.get(f"{BASE_URL}/api/waste-types/report/filter-options").json()
    lsgd = next(x for x in o["lsgds"] if x["name"] == lsgd_name)
    dist = next(x for x in o["districts"] if x["id"] == lsgd["parent_id"])
    state = next(x for x in o["states"] if x["id"] == dist["parent_id"])
    zone = next(x for x in o["zones"] if x["name"] == c["rows"][0]["health_zone"])
    ward = next(x for x in o["wards"] if x["name"] == c["rows"][0]["ward"])
    for k, v in (("states", state["id"]), ("districts", dist["id"]), ("lsgds", lsgd["id"]),
                 ("zones", zone["id"]), ("wards", ward["id"])):
        _, r = _row(s, **{k: v})
        assert r["billed_kg"] == pytest.approx(21.83, abs=0.01), k
    other = next(x for x in o["lsgds"] if x["id"] != lsgd["id"])
    d, r = _row(s, lsgds=other["id"])
    assert r["billed_kg"] == 0
    # multi comma-separated
    _, r = _row(s, lsgds=f"{other['id']},{lsgd['id']}")
    assert r["billed_kg"] == pytest.approx(21.83, abs=0.01)


def test_field_staff_filter(s, opts):
    # 'sam' (7a11c9d5...) is on bills but NOT in filter-options (orphan field_staff_id) - use raw id
    sam = ["7a11c9d5-8baa-455b-86d5-d510cfe21ee8"]
    arun = [f["id"] for f in opts["field_staff"] if f["name"] == "Arun Kumar"]
    if not arun:
        pytest.skip("staff not found")
    _, r = _row(s, field_staff=arun[0])
    assert r["billed_kg"] == pytest.approx(0.65, abs=0.01)
    _, r = _row(s, field_staff=sam[0])
    assert r["billed_kg"] == pytest.approx(14.0, abs=0.01)
    _, r = _row(s, field_staff=f"{sam[0]},{arun[0]}")
    assert r["billed_kg"] == pytest.approx(14.65, abs=0.01)
    c = _cust(s, field_staff=sam[0])
    assert c["totals"]["qty_kg"] == pytest.approx(14.0, abs=0.01)


def test_csv_pdf_accept_filters(s, opts):
    lid = opts["lsgds"][0]["id"]
    r = s.get(f"{BASE_URL}/api/waste-types/report.csv", params={**RANGE, "date_basis": "service", "lsgds": lid})
    assert r.status_code == 200 and "text/csv" in r.headers["content-type"]
    assert "TOTALS" in r.text
    r = s.get(f"{BASE_URL}/api/waste-types/report.pdf", params={**RANGE, "date_basis": "service", "lsgds": lid})
    assert r.status_code == 200 and r.content[:4] == b"%PDF"


# customers drill
def test_customers_shape_and_totals(s):
    c = _cust(s, txn="all")
    keys = {"customer_name", "customer_code", "phone", "address", "lsgd", "ward", "health_zone", "field_staff",
            "billed_by", "invoice_count", "invoice_nos", "dates", "qty_kg", "rate", "amount", "bill_amount",
            "balance_due", "payment_status"}
    assert len(c["rows"]) == 1
    row = c["rows"][0]
    assert keys <= set(row)
    assert row["invoice_count"] == 4
    assert row["qty_kg"] == pytest.approx(21.83, abs=0.01)
    assert row["payment_status"] == "Part paid (1/4)"
    assert "PETTAH" in (row["ward"] or "").upper()
    for k in ("qty_kg", "amount", "bill_amount", "balance_due", "invoice_count", "customers", "rate"):
        assert k in c["totals"]
    assert c["totals"]["customers"] == 1
    assert c["waste_name"]


def test_customers_sum_matches_report(s):
    for basis in ("invoice", "service"):
        _, r = _row(s, date_basis=basis)
        for txn, key in (("all", "billed_kg"), ("charge", "charge_kg"), ("pay", "pay_kg")):
            c = _cust(s, txn=txn, date_basis=basis)
            assert sum(x["qty_kg"] for x in c["rows"]) == pytest.approx(r[key], abs=0.02), (basis, txn)


def test_customers_sum_matches_report_all_types(s):
    d, _ = _row(s)
    for r in [x for x in d["rows"] if x["billed_kg"] > 0][:15]:
        c = s.get(f"{BASE_URL}/api/waste-types/report/customers",
                  params={**RANGE, "waste_type_id": r["waste_type_id"]}).json()
        assert c["totals"].get("qty_kg", 0) == pytest.approx(r["billed_kg"], abs=0.05), r["waste_name"]


def test_customers_invalid_txn(s):
    r = s.get(f"{BASE_URL}/api/waste-types/report/customers", params={**RANGE, "waste_type_id": WT, "txn": "x"})
    assert r.status_code == 400


def test_customers_empty_result(s):
    c = _cust(s, txn="pay")
    assert c["rows"] == [] and c["totals"]["customers"] == 0
