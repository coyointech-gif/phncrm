"""Iter 220g — Registration Certification sub-module.

Regression:
  1. `POST /public/register` accepts a payload without
     `haritha_mithram_id` (already covered in 220b) and now also with
     `property_ownership="rented"` + `registration_cert_required=false`
     — matching the new form defaults.
  2. `GET /reg-certs/requests` returns customers with
     `registration_cert_required=true` (and no cert yet) and joins the
     already-issued certs when `include_issued=true`.
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
TENANT = "tenant_rescigo_default"


def _admin_token() -> str:
    client = MongoClient(os.environ["MONGO_URL"])
    try:
        db = client[os.environ["DB_NAME"]]
        u = db.users.find_one(
            {"tenant_id": TENANT, "role": "superadmin"}, {"_id": 0},
        )
        assert u
        payload = {
            "sub": u["id"], "email": u["email"], "role": u["role"],
            "tenant_id": u["tenant_id"], "type": "access",
            "exp": datetime.now(timezone.utc) + timedelta(hours=1),
        }
        return jwt.encode(payload, os.environ["JWT_SECRET"], algorithm="HS256")
    finally:
        client.close()


def _pick_location():
    client = MongoClient(os.environ["MONGO_URL"])
    try:
        db = client[os.environ["DB_NAME"]]
        return {k: db.locations.find_one({"tenant_id": TENANT, "type": k}, {"_id": 0})
                for k in ("state", "district", "lsgd", "ward")}
    finally:
        client.close()


def _cleanup(phone: str):
    client = MongoClient(os.environ["MONGO_URL"])
    try:
        db = client[os.environ["DB_NAME"]]
        db.customers.delete_many({"tenant_id": TENANT, "phone": phone})
        db.otps.delete_many({"tenant_id": TENANT, "phone": phone})
    finally:
        client.close()


def test_public_register_accepts_new_defaults():
    loc = _pick_location()
    phone = "78" + uuid.uuid4().hex[:8]
    try:
        r = requests.post(f"{API}/public/otp/request", json={"phone": phone}, timeout=15)
        otp = r.json().get("dev_otp") or r.json().get("otp")
        assert otp
        requests.post(f"{API}/public/otp/verify",
                      json={"phone": phone, "otp": otp}, timeout=15)
        payload = {
            "phone": phone, "otp": otp,
            "name": "Iter220g Rented Tester",
            "latitude": 10.0, "longitude": 76.5,
            "address": "A", "landmark": "", "house_no": "", "house_name": "",
            "state_id": loc["state"]["id"], "district_id": loc["district"]["id"],
            "lsgd_id": loc["lsgd"]["id"], "ward_id": loc["ward"]["id"],
            "haritha_mithram_id": None,
            # New defaults from the form
            "property_ownership": "rented",
            "registration_cert_required": False,
            "vehicle_access": True, "vehicle_type": None,
            "waste_types": [], "primary_waste_types": [],
            "customer_type": "residential",
            "service_frequency": "weekly",
        }
        r = requests.post(f"{API}/public/register", json=payload, timeout=20)
        assert r.status_code == 200, r.text
        doc = r.json()
        assert doc["property_ownership"] == "rented"
        assert doc["registration_cert_required"] is False
    finally:
        _cleanup(phone)


def test_reg_cert_requests_endpoint():
    tok = _admin_token()
    r = requests.get(f"{API}/reg-certs/requests",
                     headers={"Authorization": f"Bearer {tok}"}, timeout=15)
    assert r.status_code == 200, r.text
    rows = r.json()
    assert isinstance(rows, list)
    # Every row must be an opted-in customer with no cert
    for row in rows:
        assert row.get("has_cert") is False
        # Only fields the UI relies on need to exist — name / phone / code
        assert "name" in row and "phone" in row

    # include_issued=true — the set should be equal or larger
    r2 = requests.get(f"{API}/reg-certs/requests?include_issued=true",
                     headers={"Authorization": f"Bearer {tok}"}, timeout=15)
    assert r2.status_code == 200
    assert len(r2.json()) >= len(rows)
