"""Iter 138 · Pending Invoice Editor extras.

Verifies GET /finance/draft-invoices/{id} exposes:
- customer's primary_waste_tags (with resolved names)
- sr_meta (assigned/completed staff, vehicle_no, completed_at)
- all_waste_types (excluding categories already covered by the package)
- all_products
- ad-hoc waste + product lines round-trip through PUT
"""
import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from pymongo import MongoClient

from conftest import TEST_JWT_SECRET as JWT_SECRET

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ["DB_NAME"]


@pytest.fixture(scope="module")
def ctx():
    client = MongoClient(MONGO_URL)
    db = client[DB_NAME]
    run = uuid.uuid4().hex[:10]
    prefix = f"TEST_iter138draft_{run}"
    admin = db.users.find_one({"email": "reactdms@gmail.com"}, {"_id": 0})
    assert admin, "Required admin fixture is missing"
    tid = admin["tenant_id"]
    now = datetime.now(timezone.utc).isoformat()

    token = jwt.encode(
        {
            "sub": admin["id"],
            "email": admin["email"],
            "role": admin["role"],
            "tenant_id": tid,
            "type": "access",
            "exp": datetime.now(timezone.utc) + timedelta(hours=2),
        },
        JWT_SECRET,
        algorithm="HS256",
    )
    session = requests.Session()
    session.headers.update(
        {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    )

    customer_id = f"{prefix}_customer"
    package_id = f"{prefix}_package"
    waste_id_covered = f"{prefix}_waste_covered"
    waste_id_extra = f"{prefix}_waste_extra"  # NOT covered by package
    product_id = f"{prefix}_product"
    invoice_id = f"{prefix}_draft"
    sr_id = f"{prefix}_sr"
    covered_cat = f"{prefix}_covered"
    extra_cat = f"{prefix}_extra"

    db.customers.insert_one({
        "id": customer_id,
        "tenant_id": tid,
        "name": f"{prefix} Customer",
        "customer_code": "TH-QA-138",
        "phone": f"99{run[:8]}",
        "primary_waste_types": [waste_id_covered, waste_id_extra],
        "status": "approved",
        "created_at": now,
    })
    db.waste_types.insert_many([
        {
            "id": waste_id_covered, "tenant_id": tid,
            "category": covered_cat, "waste_name": "Baby Diaper",
            "customer_rate": 12.0, "transaction_type": "CHARGE",
            "status": "active", "created_at": now,
        },
        {
            "id": waste_id_extra, "tenant_id": tid,
            "category": extra_cat, "waste_name": "Adult Diaper",
            "customer_rate": 20.0, "transaction_type": "CHARGE",
            "status": "active", "created_at": now,
        },
    ])
    db.products.insert_one({
        "id": product_id, "tenant_id": tid,
        "name": "Compost Bin 5L", "price": 250.0, "sku": "CB-5L",
        "unit": "pc", "status": "active", "created_at": now,
    })
    db.packages.insert_one({
        "id": package_id, "tenant_id": tid,
        "name": f"{prefix} Package", "price": 100.0,
        "gst_inclusive": True, "gst_percent": 0,
        "status": "active",
        "items": [{
            "kind": "waste", "category": covered_cat,
            "allowed_quantity": 10.0, "excess_rate": 20.0,
        }],
        "created_at": now,
    })
    db.service_requests.insert_one({
        "id": sr_id, "tenant_id": tid,
        "request_no": "SR-QA-138",
        "status": "COMPLETED",
        "customer_id": customer_id,
        "customer_name": f"{prefix} Customer",
        "assigned_staff_name": "QA Staff Alice",
        "field_completed_by_staff_name": "QA Staff Alice",
        "assigned_vehicle_no": "KL-07-QA-1138",
        "scheduled_date": now[:10],
        "completed_at": now,
        "created_at": now,
    })
    db.invoices.insert_one({
        "id": invoice_id, "tenant_id": tid,
        "invoice_no": "QA-138-DRAFT",
        "customer_id": customer_id,
        "customer": {"id": customer_id, "name": f"{prefix} Customer",
                      "phone": f"99{run[:8]}"},
        "package_id": package_id,
        "service_request_id": sr_id,
        "items": [{
            "label": f"Package: {prefix} Package (GST incl.)",
            "qty": 1, "rate": 100.0, "amount": 100.0,
            "package_id": package_id, "gst_inclusive": True,
        }],
        "subtotal": 100.0, "gst_rate": 18.0, "gst_amount": 0.0,
        "total": 100.0,
        "status": "draft", "payment_status": "draft",
        "source": "pos_field",
        "field_bag_codes": [], "extra_charge_ids": [],
        "distance_km": 0.0,
        "created_by": admin["id"], "created_at": now,
        "date": now[:10],
    })

    yield {
        "session": session, "prefix": prefix, "tid": tid,
        "customer_id": customer_id, "package_id": package_id,
        "waste_id_covered": waste_id_covered,
        "waste_id_extra": waste_id_extra,
        "product_id": product_id,
        "invoice_id": invoice_id, "sr_id": sr_id,
        "covered_cat": covered_cat, "extra_cat": extra_cat,
    }

    # cleanup
    db.audit_logs.delete_many({"tenant_id": tid, "target": invoice_id})
    db.invoices.delete_one({"id": invoice_id, "tenant_id": tid})
    db.service_requests.delete_one({"id": sr_id, "tenant_id": tid})
    db.packages.delete_one({"id": package_id, "tenant_id": tid})
    db.waste_types.delete_many({
        "tenant_id": tid,
        "id": {"$in": [waste_id_covered, waste_id_extra]},
    })
    db.products.delete_one({"id": product_id, "tenant_id": tid})
    db.customers.delete_one({"id": customer_id, "tenant_id": tid})
    client.close()


def test_get_returns_primary_waste_tags(ctx):
    r = ctx["session"].get(f"{API}/finance/draft-invoices/{ctx['invoice_id']}")
    assert r.status_code == 200, r.text
    data = r.json()
    tags = data.get("primary_waste_tags") or []
    assert len(tags) == 2
    names = {t["waste_name"] for t in tags}
    assert names == {"Baby Diaper", "Adult Diaper"}


def test_get_returns_sr_meta_with_staff_vehicle_date(ctx):
    r = ctx["session"].get(f"{API}/finance/draft-invoices/{ctx['invoice_id']}")
    assert r.status_code == 200
    sr = r.json().get("sr_meta") or {}
    assert sr.get("field_completed_by_staff_name") == "QA Staff Alice"
    assert sr.get("vehicle_no") == "KL-07-QA-1138"
    assert sr.get("completed_at")
    assert sr.get("request_no") == "SR-QA-138"


def test_sr_meta_falls_back_to_assigned_staff_and_invoice_vehicle(ctx):
    client = MongoClient(MONGO_URL)
    db = client[DB_NAME]
    try:
        db.service_requests.update_one(
            {"id": ctx["sr_id"], "tenant_id": ctx["tid"]},
            {"$unset": {
                "field_completed_by_staff_name": "",
                "assigned_vehicle_no": "",
            }},
        )
        db.invoices.update_one(
            {"id": ctx["invoice_id"], "tenant_id": ctx["tid"]},
            {"$set": {"field_vehicle_no": "KL-01-FALLBACK-138"}},
        )
        response = ctx["session"].get(
            f"{API}/finance/draft-invoices/{ctx['invoice_id']}"
        )
        assert response.status_code == 200, response.text
        sr_meta = response.json()["sr_meta"]
        assert sr_meta["field_completed_by_staff_name"] == "QA Staff Alice"
        assert sr_meta["vehicle_no"] == "KL-01-FALLBACK-138"
    finally:
        db.service_requests.update_one(
            {"id": ctx["sr_id"], "tenant_id": ctx["tid"]},
            {"$set": {
                "field_completed_by_staff_name": "QA Staff Alice",
                "assigned_vehicle_no": "KL-07-QA-1138",
            }},
        )
        db.invoices.update_one(
            {"id": ctx["invoice_id"], "tenant_id": ctx["tid"]},
            {"$unset": {"field_vehicle_no": ""}},
        )
        client.close()


def test_get_returns_all_products_and_uncovered_waste_types(ctx):
    r = ctx["session"].get(f"{API}/finance/draft-invoices/{ctx['invoice_id']}")
    assert r.status_code == 200
    data = r.json()
    prod_ids = {p["id"] for p in data.get("all_products") or []}
    assert ctx["product_id"] in prod_ids
    waste_ids = {w["waste_type_id"] for w in data.get("all_waste_types") or []}
    # Extra (uncovered) waste type must appear in all_waste_types.
    assert ctx["waste_id_extra"] in waste_ids
    # Covered waste type belongs to included_types, NOT all_waste_types.
    assert ctx["waste_id_covered"] not in waste_ids
    inc_ids = {w["waste_type_id"] for w in data.get("included_types") or []}
    assert ctx["waste_id_covered"] in inc_ids


def test_put_accepts_adhoc_waste_and_product_lines(ctx):
    payload = {
        "waste_lines": [
            {"waste_type_id": ctx["waste_id_covered"], "quantity_kg": 3.0},
            {"waste_type_id": ctx["waste_id_extra"], "quantity_kg": 1.5},
        ],
        "product_lines": [
            {"product_id": ctx["product_id"], "quantity": 2},
        ],
        "extra_charge_ids": [],
        "distance_km": 0,
        "notes": "iter138 add-items smoke",
    }
    r = ctx["session"].put(
        f"{API}/finance/draft-invoices/{ctx['invoice_id']}", json=payload
    )
    assert r.status_code == 200, r.text
    inv = r.json()
    labels = [it.get("label", "") for it in inv.get("items", [])]
    # Ad-hoc waste line preserved (not the "covered by package" one)
    assert any("Adult Diaper" in lab for lab in labels)
    # Product line preserved
    assert any("Compost Bin" in lab for lab in labels)
    product_item = next(
        it for it in inv.get("items", []) if it.get("product_id") == ctx["product_id"]
    )
    assert product_item["label"] == "Compost Bin 5L"
    assert product_item["qty"] == 2
    assert product_item["rate"] == 250.0
    assert product_item["amount"] == 500.0
    # Package ₹100 + ad-hoc waste ₹30 + product ₹500 = ₹630 subtotal.
    # The package explicitly has 0% GST; ad-hoc waste + product use 18% default GST.
    assert inv["subtotal"] == 630.0
    assert inv["gst_amount"] == 95.4
    assert inv["total"] == 725.4

    # Reload and confirm rebuilt slots
    r2 = ctx["session"].get(f"{API}/finance/draft-invoices/{ctx['invoice_id']}")
    assert r2.status_code == 200
    d2 = r2.json()
    adhoc_ids = {l["waste_type_id"] for l in d2.get("current_adhoc_waste_lines") or []}
    assert ctx["waste_id_extra"] in adhoc_ids
    prod_ids = {l["product_id"] for l in d2.get("current_product_lines") or []}
    assert ctx["product_id"] in prod_ids
