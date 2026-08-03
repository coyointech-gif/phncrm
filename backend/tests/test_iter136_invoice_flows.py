"""Iteration 136 invoice creation, draft linkage, and GST regression tests.

Covers inclusive-GST create/preview/edit, draft finalization/list movement,
from-request persistence, duplicate prevention, and non-draft edit validation.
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


def invoice_payload(customer_id, package_id):
    return {
        "customer_id": customer_id,
        "package_id": package_id,
        "waste_lines": [],
        "product_lines": [],
        "extra_charge_ids": [],
        "distance_km": 0,
    }


@pytest.fixture(scope="module")
def api_context():
    mongo = MongoClient(MONGO_URL)
    db = mongo[DB_NAME]
    run = uuid.uuid4().hex[:10]
    prefix = f"TEST_iter136_flows_{run}"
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
    session.headers.update({
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    })

    customer_id = f"{prefix}_customer"
    package_id = f"{prefix}_package_380"
    draft_id = f"{prefix}_draft"
    issued_id = f"{prefix}_issued"
    sr_id = f"{prefix}_sr"

    db.customers.insert_one({
        "id": customer_id,
        "tenant_id": tid,
        "name": f"{prefix} Aditi",
        "phone": f"86{run[:8]}",
        "customer_code": f"TEST-CODE-{run.upper()}",
        "address": "QA test address",
        "package_id": package_id,
        "status": "approved",
        "created_at": now,
    })
    db.packages.insert_one({
        "id": package_id,
        "tenant_id": tid,
        "name": f"{prefix} Inclusive 380",
        "price": 380.0,
        "gst_percent": 18.0,
        "gst_inclusive": True,
        "status": "active",
        "items": [],
        "created_at": now,
    })

    base_invoice = {
        "tenant_id": tid,
        "customer_id": customer_id,
        "customer": {
            "id": customer_id,
            "name": f"{prefix} Aditi",
            "phone": f"86{run[:8]}",
            "address": "QA test address",
        },
        "package_id": package_id,
        "items": [{
            "label": f"Package: {prefix} Inclusive 380 (GST incl.)",
            "qty": 1,
            "rate": 380.0,
            "amount": 380.0,
            "package_id": package_id,
            "gst_percent": 18.0,
            "gst_inclusive": True,
        }],
        "subtotal": 380.0,
        "gst_rate": 18.0,
        "gst_amount": 57.97,
        "total": 380.0,
        "created_by": admin["id"],
        "created_by_name": admin.get("name") or admin["email"],
        "created_by_role": admin["role"],
        "created_at": now,
        "date": now[:10],
    }
    db.invoices.insert_many([
        {
            **base_invoice,
            "id": draft_id,
            "invoice_no": f"{prefix.upper()}-DRAFT",
            "status": "draft",
            "payment_status": "draft",
        },
        {
            **base_invoice,
            "id": issued_id,
            "invoice_no": f"{prefix.upper()}-ISSUED",
            "status": "issued",
            "payment_status": "unpaid",
        },
    ])
    db.service_requests.insert_one({
        "id": sr_id,
        "tenant_id": tid,
        "request_no": f"{prefix.upper()}-SR",
        "status": "COMPLETED",
        "customer_id": customer_id,
        "customer_name": f"{prefix} Aditi",
        "customer_code": f"TEST-CODE-{run.upper()}",
        "customer_phone": f"86{run[:8]}",
        "package_id": package_id,
        "package_name": f"{prefix} Inclusive 380",
        "priority": "NORMAL",
        "completed_at": now,
        "actuals": {"distance_km": 0, "waste_lines": []},
        "extra_charge_ids": [],
        "invoice_id": None,
        "created_at": now,
    })

    context = {
        "db": db,
        "session": session,
        "prefix": prefix,
        "tid": tid,
        "customer_id": customer_id,
        "package_id": package_id,
        "draft_id": draft_id,
        "issued_id": issued_id,
        "sr_id": sr_id,
        "created_invoice_ids": [],
    }
    yield context

    generated_ids = [
        row["id"]
        for row in db.invoices.find(
            {"tenant_id": tid, "$or": [
                {"id": {"$regex": f"^{prefix}"}},
                {"service_request_id": sr_id},
            ]},
            {"_id": 0, "id": 1},
        )
    ]
    generated_ids.extend(context["created_invoice_ids"])
    generated_ids = list(set(generated_ids))
    db.audit_logs.delete_many({"tenant_id": tid, "$or": [
        {"target": {"$in": generated_ids}},
        {"target": {"$regex": f"^{prefix.upper()}"}},
    ]})
    db.payouts.delete_many({"tenant_id": tid, "invoice_id": {"$in": generated_ids}})
    db.transactions.delete_many({"tenant_id": tid, "invoice_id": {"$in": generated_ids}})
    db.invoices.delete_many({"tenant_id": tid, "id": {"$in": generated_ids}})
    db.service_requests.delete_one({"tenant_id": tid, "id": sr_id})
    db.packages.delete_one({"tenant_id": tid, "id": package_id})
    db.customers.delete_one({"tenant_id": tid, "id": customer_id})
    mongo.close()


def assert_inclusive_gst(invoice):
    assert invoice["subtotal"] == pytest.approx(380.0, abs=0.01)
    assert invoice["gst_amount"] == pytest.approx(57.97, abs=0.01)
    assert invoice["total"] == pytest.approx(380.0, abs=0.01)
    assert invoice["gst_amount"] > 0


def test_manual_invoice_create_reports_embedded_gst_and_persists(api_context):
    response = api_context["session"].post(
        f"{API}/finance/invoices",
        json=invoice_payload(api_context["customer_id"], api_context["package_id"]),
    )
    assert response.status_code == 200, response.text
    invoice = response.json()
    api_context["created_invoice_ids"].append(invoice["id"])
    assert_inclusive_gst(invoice)
    assert invoice["package_id"] == api_context["package_id"]

    persisted = api_context["session"].get(f"{API}/finance/invoices/{invoice['id']}")
    assert persisted.status_code == 200, persisted.text
    assert persisted.json()["id"] == invoice["id"]
    assert_inclusive_gst(persisted.json())


def test_documented_manual_invoices_endpoint_supports_inclusive_gst(api_context):
    response = api_context["session"].post(
        f"{API}/finance/manual-invoices",
        json=invoice_payload(api_context["customer_id"], api_context["package_id"]),
    )
    assert response.status_code == 200, response.text
    invoice = response.json()
    api_context["created_invoice_ids"].append(invoice["id"])
    assert_inclusive_gst(invoice)


def test_customer_list_exposes_default_package_for_invoice_builder(api_context):
    response = api_context["session"].get(f"{API}/customers?status=approved")
    assert response.status_code == 200, response.text
    customer = next(
        row for row in response.json() if row["id"] == api_context["customer_id"]
    )
    assert customer["package_id"] == api_context["package_id"]


def test_draft_preview_reports_embedded_gst_without_mutating_invoice(api_context):
    before = api_context["db"].invoices.find_one(
        {"id": api_context["draft_id"], "tenant_id": api_context["tid"]}, {"_id": 0}
    )
    payload = {
        "waste_lines": [],
        "product_lines": [],
        "extra_charge_ids": [],
        "distance_km": 0,
        "notes": "preview only",
    }
    response = api_context["session"].post(
        f"{API}/finance/draft-invoices/{api_context['draft_id']}/preview", json=payload
    )
    assert response.status_code == 200, response.text
    assert_inclusive_gst(response.json())
    after = api_context["db"].invoices.find_one(
        {"id": api_context["draft_id"], "tenant_id": api_context["tid"]}, {"_id": 0}
    )
    assert after == before


def test_draft_put_reports_embedded_gst_and_persists(api_context):
    payload = {
        "waste_lines": [],
        "product_lines": [],
        "extra_charge_ids": [],
        "distance_km": 0,
        "notes": "TEST inclusive GST edit",
    }
    response = api_context["session"].put(
        f"{API}/finance/draft-invoices/{api_context['draft_id']}", json=payload
    )
    assert response.status_code == 200, response.text
    assert response.json()["distance_km"] == 0
    assert_inclusive_gst(response.json())
    persisted = api_context["session"].get(
        f"{API}/finance/draft-invoices/{api_context['draft_id']}"
    )
    assert persisted.status_code == 200, persisted.text
    assert_inclusive_gst(persisted.json()["invoice"])


def test_finalize_moves_draft_to_issued_main_list(api_context):
    response = api_context["session"].post(
        f"{API}/finance/draft-invoices/{api_context['draft_id']}/finalize",
        json={"notes": "TEST finalize"},
    )
    assert response.status_code == 200, response.text
    invoice = response.json()
    assert invoice["status"] == "issued"
    assert invoice["payment_status"] == "unpaid"

    drafts = api_context["session"].get(f"{API}/finance/draft-invoices")
    assert drafts.status_code == 200, drafts.text
    assert api_context["draft_id"] not in {row["id"] for row in drafts.json()}
    main = api_context["session"].get(f"{API}/finance/invoices")
    assert main.status_code == 200, main.text
    assert api_context["draft_id"] in {row["id"] for row in main.json()}


def test_from_request_creates_draft_and_links_only_draft_fields(api_context):
    response = api_context["session"].post(
        f"{API}/finance/invoices/from-request/{api_context['sr_id']}"
    )
    assert response.status_code == 200, response.text
    invoice = response.json()
    api_context["created_invoice_ids"].append(invoice["id"])
    assert invoice["status"] == "draft"
    assert invoice["payment_status"] == "draft"
    assert_inclusive_gst(invoice)

    sr = api_context["db"].service_requests.find_one(
        {"id": api_context["sr_id"], "tenant_id": api_context["tid"]}, {"_id": 0}
    )
    assert sr["draft_invoice_id"] == invoice["id"]
    assert sr["draft_invoice_no"] == invoice["invoice_no"]
    assert sr.get("invoice_id") is None

    editable = api_context["session"].get(f"{API}/finance/draft-invoices/{invoice['id']}")
    assert editable.status_code == 200, editable.text
    assert editable.json()["invoice"]["id"] == invoice["id"]


def test_from_request_rejects_duplicate_draft_for_same_service_request(api_context):
    first_id = api_context["db"].service_requests.find_one(
        {"id": api_context["sr_id"], "tenant_id": api_context["tid"]},
        {"_id": 0, "draft_invoice_id": 1},
    )["draft_invoice_id"]
    response = api_context["session"].post(
        f"{API}/finance/invoices/from-request/{api_context['sr_id']}"
    )
    assert response.status_code == 409, response.text
    assert "draft" in response.json()["detail"].lower()
    sr = api_context["db"].service_requests.find_one(
        {"id": api_context["sr_id"], "tenant_id": api_context["tid"]},
        {"_id": 0, "draft_invoice_id": 1},
    )
    assert sr["draft_invoice_id"] == first_id
    assert api_context["db"].invoices.count_documents({
        "tenant_id": api_context["tid"], "service_request_id": api_context["sr_id"]
    }) == 1


def test_put_still_rejects_non_draft(api_context):
    response = api_context["session"].put(
        f"{API}/finance/draft-invoices/{api_context['issued_id']}",
        json={
            "waste_lines": [],
            "product_lines": [],
            "extra_charge_ids": [],
            "distance_km": 0,
            "notes": "must fail",
        },
    )
    assert response.status_code == 400, response.text
    assert response.json()["detail"] == "Only draft invoices can be edited"
