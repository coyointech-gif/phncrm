"""Iter 220 — Hygiene gate for unverified customers.

Regression:
  1. Pending / rejected customers can now log in (previously 403).
  2. Login response `customer.status` is populated so the frontend gate can
     decide whether to lock /me/hygiene.
  3. `/api/me` also returns the current status (used by the "I've been
     verified — refresh" button).
"""
from __future__ import annotations

import os

import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"


def _pick_pending_customer():
    client = MongoClient(os.environ["MONGO_URL"])
    try:
        db = client[os.environ["DB_NAME"]]
        cust = db.customers.find_one(
            {"tenant_id": "tenant_rescigo_default",
             "status": {"$in": ["pending_verification", "pending"]}},
            {"_id": 0, "phone": 1, "id": 1, "status": 1},
        )
        return cust
    finally:
        client.close()


def test_pending_customer_can_login_and_status_surfaces():
    cust = _pick_pending_customer()
    assert cust, "expected a pending_verification customer for regression"
    phone = cust["phone"]

    # 1) OTP request no longer 403s for pending customers.
    r = requests.post(f"{API}/public/customer/login/otp", json={"phone": phone}, timeout=15)
    assert r.status_code == 200, r.text
    otp = r.json().get("dev_otp")
    assert otp, "dev_otp missing"

    # 2) Verify returns token + status
    r = requests.post(f"{API}/public/customer/login/verify",
                      json={"phone": phone, "otp": otp}, timeout=15)
    assert r.status_code == 200, r.text
    body = r.json()
    token = body["token"]
    assert body["customer"]["status"] in ("pending_verification", "pending")

    # 3) /api/me also carries the status
    me = requests.get(f"{API}/me",
                      headers={"Authorization": f"Bearer {token}"}, timeout=15)
    assert me.status_code == 200, me.text
    assert me.json().get("status") in ("pending_verification", "pending")
