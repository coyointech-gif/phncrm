"""Iter 214 — Phone-first POS: customer-context endpoint +
non-QR / extras path through `/staff-app/pos/create-invoice`.

Verifies:
  1. `GET /staff-app/pos/customer-context/{cid}` returns package,
     included_types, delivered assigned_bags, extra_charges, non-QR
     flags for a walk-up customer.
  2. `POST /staff-app/pos/create-invoice` accepts:
       · bags=[] with non_qr_lines=[{waste_type_id, quantity_kg}]
       · extras-only invoice (no bags, no non_qr) → 400
       · mixed bags + non_qr → invoice.field_bag_type == "mixed"
  3. Customer is required when no bag is provided (400).
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"


def _staff_token(staff: dict) -> str:
    """Field-staff bearer. Matches the payload shape produced by
    core.create_staff_token — get_current_staff only accepts `type=staff`."""
    payload = {
        "sub":       staff["id"],
        "phone":     staff.get("phone", ""),
        "tenant_id": staff["tenant_id"],
        "device_id": "test",
        "type":      "staff",
        "exp":       datetime.now(timezone.utc) + timedelta(hours=2),
    }
    return jwt.encode(payload, os.environ["JWT_SECRET"], algorithm="HS256")


@pytest.fixture(scope="module")
def mongo_db():
    client = MongoClient(os.environ["MONGO_URL"])
    yield client[os.environ["DB_NAME"]]
    client.close()


@pytest.fixture(scope="module")
def iter214(mongo_db):
    run  = uuid.uuid4().hex[:8]
    tid  = f"TEST_iter214_tenant_{run}"
    now  = datetime.now(timezone.utc).isoformat()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    staff = {
        "id": f"TEST_iter214_{run}_staff", "tenant_id": tid,
        "name": "TEST Iter214 Staff",
        "phone": f"90000{run[:5].ljust(5,'0')[:5]}",
        "role": "field_staff", "status": "on_duty", "active": True,
    }
    mongo_db.field_staff.insert_one(staff)
    # Active duty session so create-invoice passes the workforce guard.
    # The active-session query is `staff_duty_sessions.find_one({end_time: None})`.
    mongo_db.staff_duty_sessions.insert_one({
        "id": uuid.uuid4().hex, "tenant_id": tid, "staff_id": staff["id"],
        "date": today, "status": "ON_DUTY_ACTIVE",
        "start_time": now, "end_time": None,
        "events": [], "created_at": now,
    })

    # A waste_type + a package that only allows this type.
    waste = {
        "id": f"wt_{run}", "tenant_id": tid,
        "waste_name": "Iter214 Biodegradable", "category": "biodegradable",
        "customer_rate": 10.0, "rate_per_kg": 10.0,
        "transaction_type": "CHARGE",
    }
    mongo_db.waste_types.insert_one(waste)
    pkg = {
        "id": f"pkg_{run}", "tenant_id": tid,
        "name": "Iter214 Package",
        "price": 500,
        "items": [
            {"kind": "waste", "category": "biodegradable",
              "name": "Biodegradable", "allowed_quantity": 100,
              "excess_rate": 5.0},
        ],
    }
    mongo_db.packages.insert_one(pkg)

    # Finance settings — allow non-QR for biodegradable so the
    # customer-context returns non_qr_allowed=True.
    mongo_db.finance_settings.insert_one({
        "tenant_id": tid,
        "invoice_verification_required": True,
        "allow_non_qr_categories": ["biodegradable"],
        "invoice_prefix": "T214",
        "gst_rate": 0,
    })

    # Walk-up customer with package assigned + one delivered QR bag.
    phone_10 = "9" + (str(abs(hash(run)) % 10**9)).zfill(9)
    customer = {
        "id": f"cust_{run}", "tenant_id": tid,
        "name": "TEST Iter214 Customer",
        "phone": phone_10, "phone_normalized": phone_10,
        "customer_code": f"T214{run[:4]}",
        "package_id": pkg["id"],
        "status": "active",
    }
    mongo_db.customers.insert_one(customer)
    bag = {
        "id": f"bag_{run}", "tenant_id": tid,
        # Uppercase — the POS scan handler always uppercases incoming
        # codes before lookup, so a lowercase-hex `run` slug would miss.
        "qr_code": (f"T214{run[:4]}0001").upper(),
        "customer_id": customer["id"],
        "waste_type_id": waste["id"],
        "status": "delivered",
        "created_at": now, "updated_at": now,
    }
    mongo_db.qr_bags.insert_one(bag)

    # An extra charge in the tenant catalogue. Note: finance_routes reads
    # `ec['type']` (not `invoice_type`) when itemising extras.
    extra = {
        "id": f"ex_{run}", "tenant_id": tid,
        "name": "Iter214 Doorstep surcharge", "amount": 25,
        "status": "active", "type": "Doorstep surcharge",
    }
    mongo_db.extra_charges.insert_one(extra)

    state = {
        "run": run, "tid": tid,
        "staff": staff, "customer": customer, "bag": bag,
        "pkg": pkg, "waste": waste, "extra": extra,
        "headers": {"Authorization": f"Bearer {_staff_token(staff)}",
                    "Content-Type": "application/json"},
    }
    yield state

    for coll in ("field_staff", "staff_duty_sessions", "customers",
                  "qr_bags", "packages", "waste_types", "extra_charges",
                  "finance_settings", "invoices", "qr_chain_of_custody",
                  "alerts", "audit_logs"):
        mongo_db[coll].delete_many({"tenant_id": tid})


def test_pos_customer_context_returns_pkg_and_bag(iter214):
    r = requests.get(
        f"{API}/staff-app/pos/customer-context/{iter214['customer']['id']}",
        headers=iter214["headers"], timeout=15,
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["customer"]["id"] == iter214["customer"]["id"]
    assert d["package"]["id"] == iter214["pkg"]["id"]
    assert any(t["waste_type_id"] == iter214["waste"]["id"] for t in d["included_types"])
    assert any(b["qr_code"] == iter214["bag"]["qr_code"] for b in d["assigned_bags"])
    assert d["non_qr_allowed"] is True
    assert "biodegradable" in d["non_qr_categories"]
    assert any(e["id"] == iter214["extra"]["id"] for e in d["extra_charges"])
    assert d["use_qr_bags"] is True


def test_pos_customer_context_404_unknown(iter214):
    r = requests.get(
        f"{API}/staff-app/pos/customer-context/unknown-xyz",
        headers=iter214["headers"], timeout=10,
    )
    assert r.status_code == 404


def test_pos_create_invoice_non_qr_only(iter214, mongo_db):
    """Non-QR-only phone-first invoice — no bag scanned, just a loose
    weight entered against the biodegradable waste type + one extra."""
    r = requests.post(
        f"{API}/staff-app/pos/create-invoice",
        headers=iter214["headers"],
        json={
            "customer_id": iter214["customer"]["id"],
            "package_id":  iter214["pkg"]["id"],
            "bags": [],
            "non_qr_lines": [
                {"waste_type_id": iter214["waste"]["id"], "quantity_kg": 2.5},
            ],
            "extra_charge_ids": [iter214["extra"]["id"]],
        },
        timeout=20,
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["success"] is True
    assert d["invoice_no"].startswith("T214")
    # Assert MongoDB row
    inv = mongo_db.invoices.find_one({"id": d["invoice_id"]})
    assert inv["field_bag_type"] == "non_qr"
    assert inv["extra_charge_ids"] == [iter214["extra"]["id"]]


def test_pos_create_invoice_mixed(iter214, mongo_db):
    """Both a real QR bag AND a loose non-QR entry → field_bag_type=mixed."""
    # Reset the delivered bag so this test is idempotent when re-run.
    mongo_db.qr_bags.update_one(
        {"tenant_id": iter214["tid"], "qr_code": iter214["bag"]["qr_code"]},
        {"$set": {"status": "delivered", "collected_at": None,
                    "invoice_id": None, "invoice_no": None}},
    )
    r = requests.post(
        f"{API}/staff-app/pos/create-invoice",
        headers=iter214["headers"],
        json={
            "customer_id": iter214["customer"]["id"],
            "package_id":  iter214["pkg"]["id"],
            "bags": [{
                "qr_code": iter214["bag"]["qr_code"],
                "weight_kg": 1.5,
                "waste_type_id": iter214["waste"]["id"],
                "manual": False,
            }],
            "non_qr_lines": [
                {"waste_type_id": iter214["waste"]["id"], "quantity_kg": 0.8},
            ],
            "extra_charge_ids": [],
        },
        timeout=20,
    )
    assert r.status_code == 200, r.text
    d = r.json()
    inv = mongo_db.invoices.find_one({"id": d["invoice_id"]})
    assert inv["field_bag_type"] == "mixed"
    assert iter214["bag"]["qr_code"] in inv["field_bag_codes"]


def test_pos_create_invoice_empty_body_rejected(iter214):
    r = requests.post(
        f"{API}/staff-app/pos/create-invoice",
        headers=iter214["headers"],
        json={"customer_id": iter214["customer"]["id"],
              "package_id": iter214["pkg"]["id"],
              "bags": [], "non_qr_lines": [],
              "extra_charge_ids": []},
        timeout=10,
    )
    assert r.status_code == 400


def test_pos_create_invoice_missing_customer_400(iter214):
    r = requests.post(
        f"{API}/staff-app/pos/create-invoice",
        headers=iter214["headers"],
        json={"customer_id": None, "package_id": None,
              "bags": [],
              "non_qr_lines": [{"waste_type_id": iter214["waste"]["id"],
                                  "quantity_kg": 1.0}],
              "extra_charge_ids": []},
        timeout=10,
    )
    assert r.status_code == 400
    assert "customer" in r.text.lower()
