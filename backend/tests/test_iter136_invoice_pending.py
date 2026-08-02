"""Iteration 136 invoice-pending edit regression tests through the public API.

Covers draft GET/PUT/finalize, non-draft validation, audit trail, pending SR
listing, and creation of an editable draft from a completed service request.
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
def api_context():
    client = MongoClient(MONGO_URL)
    db = client[DB_NAME]
    run = uuid.uuid4().hex[:10]
    prefix = f"TEST_iter136_{run}"
    admin = db.users.find_one({"email": "reactdms@gmail.com"}, {"_id": 0})
    assert admin, "Required admin fixture is missing"
    tenant_id = admin["tenant_id"]
    now = datetime.now(timezone.utc).isoformat()

    token = jwt.encode(
        {
            "sub": admin["id"],
            "email": admin["email"],
            "role": admin["role"],
            "tenant_id": tenant_id,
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
    package_id = f"{prefix}_package"
    waste_id = f"{prefix}_waste"
    draft_save_id = f"{prefix}_draft_save"
    draft_approve_id = f"{prefix}_draft_approve"
    issued_id = f"{prefix}_issued"
    sr_id = f"{prefix}_sr"
    category = f"{prefix}_category"

    db.customers.insert_one({
        "id": customer_id,
        "tenant_id": tenant_id,
        "name": f"{prefix} Customer",
        "phone": f"88{run[:8]}",
        "address": "QA test address",
        "package_id": package_id,
        "status": "approved",
        "created_at": now,
    })
    db.waste_types.insert_one({
        "id": waste_id,
        "tenant_id": tenant_id,
        "category": category,
        "waste_name": f"{prefix} Waste",
        "customer_rate": 12.0,
        "transaction_type": "CHARGE",
        "status": "active",
        "created_at": now,
    })
    db.packages.insert_one({
        "id": package_id,
        "tenant_id": tenant_id,
        "name": f"{prefix} Package",
        "price": 100.0,
        "gst_inclusive": True,
        "gst_percent": 0,
        "status": "active",
        "items": [{
            "kind": "waste",
            "category": category,
            "allowed_quantity": 10.0,
            "excess_rate": 20.0,
        }],
        "created_at": now,
    })

    def draft_doc(iid, suffix):
        return {
            "id": iid,
            "tenant_id": tenant_id,
            "invoice_no": f"{prefix.upper()}-{suffix}",
            "customer_id": customer_id,
            "customer": {
                "id": customer_id,
                "name": f"{prefix} Customer",
                "phone": f"88{run[:8]}",
                "address": "QA test address",
            },
            "package_id": package_id,
            "items": [
                {
                    "label": f"Package: {prefix} Package (GST incl.)",
                    "qty": 1,
                    "rate": 100.0,
                    "amount": 100.0,
                    "package_id": package_id,
                    "gst_inclusive": True,
                },
                {
                    "label": f"{prefix} Waste (covered by package)",
                    "qty": "1.0 kg",
                    "qty_kg": 1.0,
                    "rate": 0,
                    "amount": 0,
                    "transaction_type": "CHARGE",
                    "waste_type_id": waste_id,
                    "category": category,
                    "package_covered": True,
                },
            ],
            "subtotal": 100.0,
            "gst_rate": 18.0,
            "gst_amount": 0.0,
            "total": 100.0,
            "status": "draft",
            "payment_status": "draft",
            "source": "pos_field",
            "field_staff_name": "TEST Iter136 Field Staff",
            "field_bag_codes": [],
            "extra_charge_ids": [],
            "distance_km": 0.0,
            "created_by": admin["id"],
            "created_by_name": admin.get("name") or admin["email"],
            "created_by_role": admin["role"],
            "created_at": now,
            "date": now[:10],
        }

    db.invoices.insert_many([
        draft_doc(draft_save_id, "SAVE"),
        draft_doc(draft_approve_id, "APPROVE"),
        {
            **draft_doc(issued_id, "ISSUED"),
            "status": "issued",
            "payment_status": "unpaid",
        },
    ])
    db.service_requests.insert_one({
        "id": sr_id,
        "tenant_id": tenant_id,
        "request_no": f"{prefix.upper()}-SR",
        "status": "COMPLETED",
        "customer_id": customer_id,
        "customer_name": f"{prefix} Customer",
        "customer_code": f"{prefix.upper()}-C",
        "customer_phone": f"88{run[:8]}",
        "service_category": "Collection",
        "service_category_type": "home_service",
        "waste_category": category,
        "package_id": package_id,
        "package_name": f"{prefix} Package",
        "priority": "NORMAL",
        "completed_at": now,
        "assigned_staff_name": "TEST Iter136 Field Staff",
        "actuals": {
            "distance_km": 4.0,
            "waste_lines": [{
                "waste_type_id": waste_id,
                "quantity_kg": 1.25,
            }],
        },
        "extra_charge_ids": [],
        "created_at": now,
    })

    context = {
        "db": db,
        "session": session,
        "prefix": prefix,
        "tenant_id": tenant_id,
        "customer_id": customer_id,
        "package_id": package_id,
        "waste_id": waste_id,
        "draft_save_id": draft_save_id,
        "draft_approve_id": draft_approve_id,
        "issued_id": issued_id,
        "sr_id": sr_id,
        "from_request_invoice_id": None,
    }
    yield context

    invoice_ids = [draft_save_id, draft_approve_id, issued_id]
    if context.get("from_request_invoice_id"):
        invoice_ids.append(context["from_request_invoice_id"])
    db.audit_logs.delete_many({
        "tenant_id": tenant_id,
        "$or": [
            {"target": {"$in": invoice_ids}},
            {"target": {"$regex": f"^{prefix.upper()}"}},
        ],
    })
    db.payouts.delete_many({"tenant_id": tenant_id, "invoice_id": {"$in": invoice_ids}})
    db.transactions.delete_many({"tenant_id": tenant_id, "invoice_id": {"$in": invoice_ids}})
    db.invoices.delete_many({"tenant_id": tenant_id, "id": {"$in": invoice_ids}})
    db.service_requests.delete_one({"id": sr_id, "tenant_id": tenant_id})
    db.packages.delete_one({"id": package_id, "tenant_id": tenant_id})
    db.waste_types.delete_one({"id": waste_id, "tenant_id": tenant_id})
    db.customers.delete_one({"id": customer_id, "tenant_id": tenant_id})
    client.close()


def test_pending_and_draft_lists_expose_seeded_rows(api_context):
    session = api_context["session"]
    pending = session.get(f"{API}/finance/pending-invoices")
    assert pending.status_code == 200, pending.text
    pending_rows = pending.json()
    sr = next(row for row in pending_rows if row["id"] == api_context["sr_id"])
    assert sr["request_no"].startswith(api_context["prefix"].upper())
    assert sr["customer_id"] == api_context["customer_id"]

    drafts = session.get(f"{API}/finance/draft-invoices")
    assert drafts.status_code == 200, drafts.text
    draft_ids = {row["id"] for row in drafts.json()}
    assert api_context["draft_save_id"] in draft_ids
    assert api_context["draft_approve_id"] in draft_ids
    assert api_context["issued_id"] not in draft_ids


def test_get_and_put_draft_persist_distance_and_notes(api_context):
    session = api_context["session"]
    iid = api_context["draft_save_id"]
    before = session.get(f"{API}/finance/draft-invoices/{iid}")
    assert before.status_code == 200, before.text
    data = before.json()
    assert data["invoice"]["id"] == iid
    assert data["current_waste_lines"][0]["waste_type_id"] == api_context["waste_id"]
    assert any(x["waste_type_id"] == api_context["waste_id"] for x in data["included_types"])

    payload = {
        "waste_lines": [{
            "waste_type_id": api_context["waste_id"],
            "quantity_kg": 2.5,
        }],
        "product_lines": [],
        "extra_charge_ids": [],
        "distance_km": 8.0,
        "notes": f"{api_context['prefix']} save-only edit",
    }
    saved = session.put(f"{API}/finance/draft-invoices/{iid}", json=payload)
    assert saved.status_code == 200, saved.text
    saved_data = saved.json()
    assert saved_data["id"] == iid
    assert saved_data["distance_km"] == 8.0
    assert saved_data["field_notes"] == payload["notes"]
    assert isinstance(saved_data["total"], (int, float))

    verify = session.get(f"{API}/finance/draft-invoices/{iid}")
    assert verify.status_code == 200, verify.text
    persisted = verify.json()["invoice"]
    assert persisted["distance_km"] == 8.0
    assert persisted["field_notes"] == payload["notes"]
    assert persisted["edited_by"]


def test_audit_trail_opens_for_draft(api_context):
    response = api_context["session"].get(
        f"{API}/finance/invoices/{api_context['draft_save_id']}/audit-trail"
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["invoice_id"] == api_context["draft_save_id"]
    assert data["status"] == "draft"
    assert isinstance(data["trail"], list)
    assert data["trail"][0]["action"] == "invoice.create"


def test_put_rejects_non_draft_invoice(api_context):
    payload = {
        "waste_lines": [],
        "product_lines": [],
        "extra_charge_ids": [],
        "distance_km": 0,
        "notes": "must be rejected",
    }
    response = api_context["session"].put(
        f"{API}/finance/draft-invoices/{api_context['issued_id']}", json=payload
    )
    assert response.status_code == 400, response.text
    assert response.json()["detail"] == "Only draft invoices can be edited"


def test_save_and_approve_flips_status_to_issued(api_context):
    iid = api_context["draft_approve_id"]
    response = api_context["session"].post(
        f"{API}/finance/draft-invoices/{iid}/finalize", json={"notes": "iter136 approve"}
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["id"] == iid
    assert data["payment_status"] == "unpaid"
    assert data["status"] == "issued"


def test_from_request_creates_a_draft_invoice(api_context):
    response = api_context["session"].post(
        f"{API}/finance/invoices/from-request/{api_context['sr_id']}"
    )
    assert response.status_code == 200, response.text
    data = response.json()
    api_context["from_request_invoice_id"] = data["id"]
    assert data["invoice_no"]
    assert data["status"] == "draft"
    assert data["payment_status"] == "draft"


def test_from_request_result_can_load_in_draft_editor(api_context):
    iid = api_context.get("from_request_invoice_id")
    assert iid, "from-request invoice was not created by the preceding API test"
    response = api_context["session"].get(f"{API}/finance/draft-invoices/{iid}")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["invoice"]["id"] == iid
    assert isinstance(data["included_types"], list)
    assert data["included_types"]

    drafts = api_context["session"].get(f"{API}/finance/draft-invoices")
    assert drafts.status_code == 200, drafts.text
    assert iid in {row["id"] for row in drafts.json()}
