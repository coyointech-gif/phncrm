"""Iter 238 · Duplicate-bill guardrail — /finance/invoices/nearby +
source_sr_id passthrough on manual invoice creation.
"""
import os, sys, datetime, uuid, jwt, httpx, pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

API  = os.environ.get("BACKEND_URL") or "http://localhost:8001"
BASE = f"{API}/api"
TENANT = "tenant_rescigo_default"
JWT_SECRET = os.environ.get("JWT_SECRET") or "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"


def _admin_token():
    return jwt.encode({
        "sub":"ae261b3a-cbc7-4e5b-aee9-cb953598d3e2","email":"x@x",
        "role":"superadmin","tenant_id":TENANT,"type":"access",
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, JWT_SECRET, algorithm="HS256")


@pytest.fixture
def hdrs(): return {"Authorization": f"Bearer {_admin_token()}"}


@pytest.fixture
def cust(hdrs):
    """Pick any existing customer."""
    r = httpx.get(f"{BASE}/customers?limit=1", headers=hdrs, timeout=10)
    rows = r.json()
    assert rows, "No customers seeded"
    return rows[0]


@pytest.fixture
def seeded_invoice(hdrs, cust):
    """Create one manual invoice for a known customer + service_date so
    we can test the nearby lookup. Cleans up after test."""
    svc = "2026-05-15"
    r = httpx.post(f"{BASE}/finance/invoices", headers=hdrs, timeout=15,
        json={"customer_id": cust["id"], "service_date": svc,
                "due_date": svc, "product_lines": [],
                "waste_lines": [], "extra_charge_ids": [],
                "distance_km": 0, "consolidated_segments": [],
                "attach_qr_bags": []})
    assert r.status_code == 200, r.text
    inv = r.json()
    yield {"invoice": inv, "service_date": svc, "customer_id": cust["id"]}
    from pymongo import MongoClient
    MongoClient("mongodb://localhost:27017")["test_database"] \
        .invoices.delete_one({"id": inv["id"]})


# =========================================================
# Nearby endpoint — happy path
# =========================================================
def test_nearby_same_day_match(hdrs, seeded_invoice):
    q = (f"customer_id={seeded_invoice['customer_id']}"
          f"&service_date={seeded_invoice['service_date']}&window_days=2")
    r = httpx.get(f"{BASE}/finance/invoices/nearby?{q}",
                    headers=hdrs, timeout=10)
    assert r.status_code == 200
    j = r.json()
    assert j["count"] >= 1
    assert j["same_day"] >= 1
    # Our seeded invoice must be in the rows
    ids = {row["id"] for row in j["rows"]}
    assert seeded_invoice["invoice"]["id"] in ids
    match = next(row for row in j["rows"]
                   if row["id"] == seeded_invoice["invoice"]["id"])
    assert match["same_day"] is True
    assert match["days_from_target"] == 0
    assert match["billed_by_name"]      # human name resolved
    assert match["total"] is not None
    assert match["payment_status"] in ("unpaid", "paid")


def test_nearby_window_edges(hdrs, seeded_invoice):
    """service_date offset by ±2 days still catches the invoice at
    window_days=2 but NOT at window_days=1."""
    d = datetime.datetime.strptime(seeded_invoice["service_date"], "%Y-%m-%d").date()
    two_days_later = (d + datetime.timedelta(days=2)).isoformat()
    r2 = httpx.get(
        f"{BASE}/finance/invoices/nearby?customer_id={seeded_invoice['customer_id']}"
        f"&service_date={two_days_later}&window_days=2",
        headers=hdrs, timeout=10)
    assert r2.status_code == 200
    ids2 = {row["id"] for row in r2.json()["rows"]}
    assert seeded_invoice["invoice"]["id"] in ids2

    r1 = httpx.get(
        f"{BASE}/finance/invoices/nearby?customer_id={seeded_invoice['customer_id']}"
        f"&service_date={two_days_later}&window_days=1",
        headers=hdrs, timeout=10)
    ids1 = {row["id"] for row in r1.json()["rows"]}
    assert seeded_invoice["invoice"]["id"] not in ids1


def test_nearby_no_matches_for_unrelated_date(hdrs, seeded_invoice):
    """A date far from the seeded invoice returns count=0."""
    r = httpx.get(
        f"{BASE}/finance/invoices/nearby?customer_id={seeded_invoice['customer_id']}"
        f"&service_date=2020-01-01&window_days=2",
        headers=hdrs, timeout=10)
    assert r.status_code == 200
    ids = {row["id"] for row in r.json()["rows"]}
    assert seeded_invoice["invoice"]["id"] not in ids


def test_nearby_bad_date_returns_400(hdrs, cust):
    r = httpx.get(
        f"{BASE}/finance/invoices/nearby?customer_id={cust['id']}"
        f"&service_date=not-a-date",
        headers=hdrs, timeout=10)
    assert r.status_code == 400


def test_nearby_requires_token():
    r = httpx.get(f"{BASE}/finance/invoices/nearby?customer_id=x"
                    f"&service_date=2026-01-01", timeout=10)
    assert r.status_code == 401


def test_nearby_response_shape(hdrs, seeded_invoice):
    """Contract: rows have the fields the heads-up modal renders."""
    r = httpx.get(
        f"{BASE}/finance/invoices/nearby?customer_id={seeded_invoice['customer_id']}"
        f"&service_date={seeded_invoice['service_date']}&window_days=2",
        headers=hdrs, timeout=10)
    row = next(x for x in r.json()["rows"]
                 if x["id"] == seeded_invoice["invoice"]["id"])
    for key in ("id", "invoice_no", "service_date", "days_from_target",
                  "same_day", "field_staff_id", "field_staff_name",
                  "billed_by_id", "billed_by_name", "package_id",
                  "package_name", "package_lines", "total", "subtotal",
                  "gst_amount", "payment_status", "status"):
        assert key in row, f"Missing {key} in nearby row"


# =========================================================
# source_sr_id passthrough
# =========================================================
def test_invoice_records_source_sr_id(hdrs, cust):
    fake_sr = f"sr-iter238-{uuid.uuid4().hex[:8]}"
    r = httpx.post(f"{BASE}/finance/invoices", headers=hdrs, timeout=15,
        json={"customer_id": cust["id"], "service_date": "2026-05-20",
                "due_date": "2026-05-20", "product_lines": [],
                "waste_lines": [], "extra_charge_ids": [],
                "distance_km": 0, "consolidated_segments": [],
                "attach_qr_bags": [], "source_sr_id": fake_sr})
    assert r.status_code == 200
    inv_id = r.json()["id"]
    try:
        got = httpx.get(f"{BASE}/finance/invoices/{inv_id}",
                          headers=hdrs, timeout=10).json()
        assert got["source_sr_id"] == fake_sr
    finally:
        from pymongo import MongoClient
        MongoClient("mongodb://localhost:27017")["test_database"] \
            .invoices.delete_one({"id": inv_id})
