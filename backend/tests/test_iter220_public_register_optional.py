"""Iter 220 · Regression — Public self-signup no longer requires Haritha
Mithram ID nor a mapped Health Zone.

Both fields can be filled by admin during verification.
The registered customer lands in `pending_verification`; Hygiene is
gated on the frontend until verified.
"""
from __future__ import annotations

import os
import uuid

import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
TENANT = "tenant_rescigo_default"


def _pick_locations():
    client = MongoClient(os.environ["MONGO_URL"])
    try:
        db = client[os.environ["DB_NAME"]]
        state = db.locations.find_one({"tenant_id": TENANT, "type": "state"}, {"_id": 0})
        dist = db.locations.find_one({"tenant_id": TENANT, "type": "district"}, {"_id": 0})
        lsgd = db.locations.find_one({"tenant_id": TENANT, "type": "lsgd"}, {"_id": 0})
        ward = db.locations.find_one({"tenant_id": TENANT, "type": "ward"}, {"_id": 0})
        return state, dist, lsgd, ward
    finally:
        client.close()


def _unique_phone() -> str:
    # 10 digits, distinct on each run — deleted at the end of the test.
    return "78" + uuid.uuid4().hex[:8]


def _cleanup(phone: str):
    client = MongoClient(os.environ["MONGO_URL"])
    try:
        db = client[os.environ["DB_NAME"]]
        db.customers.delete_many({"tenant_id": TENANT, "phone": phone})
        db.otps.delete_many({"tenant_id": TENANT, "phone": phone})
    finally:
        client.close()


def test_public_register_without_haritha_and_without_zone_mapping():
    state, dist, lsgd, ward = _pick_locations()
    assert state and dist and lsgd and ward, "seeded locations missing"
    phone = _unique_phone()
    fake_ward_id = str(uuid.uuid4())  # not mapped to any Health Zone
    try:
        r = requests.post(f"{API}/public/otp/request", json={"phone": phone}, timeout=15)
        assert r.status_code == 200, r.text
        otp = r.json().get("dev_otp") or r.json().get("otp")
        assert otp, r.text
        r = requests.post(f"{API}/public/otp/verify",
                          json={"phone": phone, "otp": otp}, timeout=15)
        assert r.status_code == 200, r.text

        r = requests.post(f"{API}/public/register", json={
            "phone": phone, "otp": otp,
            "name": "Iter220 Tester",
            "email": None, "alternate_phone": None,
            "latitude": 10.0, "longitude": 76.5,
            "address": "Test", "landmark": "", "house_no": "", "house_name": "",
            "state_id": state["id"], "district_id": dist["id"],
            "lsgd_id": lsgd["id"], "ward_id": fake_ward_id,   # no zone mapping
            "haritha_mithram_id": None,                        # OPTIONAL now
            "property_ownership": "owner",
            "registration_cert_required": False,
            "vehicle_access": True, "vehicle_type": None,
            "waste_types": [], "primary_waste_types": [],
            "customer_type": "residential",
            "service_frequency": "weekly",
        }, timeout=20)
        assert r.status_code == 200, r.text
        doc = r.json()
        assert doc.get("status") == "pending_verification"
        assert doc.get("zone_id") in (None, "", 0)  # zone left blank for admin
        assert not doc.get("haritha_mithram_id")     # accepted as blank
    finally:
        _cleanup(phone)
