"""Iter 200 backend verification — real Razorpay Orders for Pay & Book.

Covers:
  * POST /api/me/service-requests no longer trusts client paid_upfront
    (persists paid_upfront=False, payment_status=unpaid, pay_and_book_intent=True)
  * POST /api/me/service-requests/{id}/razorpay-order (shape, amount, persistence)
  * Idempotency of razorpay-order (same order_id + reused:true)
  * POST /api/me/service-requests/{id}/razorpay-verify with a bad signature -> 400
  * already_paid short-circuits on both endpoints
  * CANCELLED / REJECTED SR -> razorpay-order 400
  * _enrich attaches payable_total + task snapshot + invoice snapshot
"""
from __future__ import annotations

import json
import os
import random
import subprocess
from datetime import date, timedelta

import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

frontend_env = dotenv_values("/app/frontend/.env")
base_url = os.environ.get("REACT_APP_BACKEND_URL") or frontend_env.get("REACT_APP_BACKEND_URL")
if not base_url:
    raise RuntimeError("REACT_APP_BACKEND_URL missing")
BASE_URL = base_url.rstrip("/")

backend_env = dotenv_values("/app/backend/.env")
MONGO_URL = os.environ.get("MONGO_URL") or backend_env.get("MONGO_URL")
DB_NAME = os.environ.get("DB_NAME") or backend_env.get("DB_NAME")

CUSTOMER_PHONE = "9019069059"
TENANT = "tenant_rescigo_default"
RED500_PKG = "8cd167ba-21e7-4c52-aa5f-a5a4657db2d8"
# SR known to have both a linked task_id and an invoice (per iter199 report)
SR_WITH_TASK_INVOICE = "9938ad3d-13ee-4562-8505-4bed26ed5d02"

CREATED_SR_IDS: list = []


# ------------------------- fixtures -------------------------
@pytest.fixture(scope="session")
def mongo():
    client = MongoClient(MONGO_URL)
    yield client[DB_NAME]
    client.close()


@pytest.fixture(scope="session")
def admin_client():
    out = subprocess.run(
        ["python", "/app/test_reports/iter179_seed.py", "token"],
        capture_output=True, text=True, timeout=180,
    )
    lines = [l for l in out.stdout.strip().splitlines() if l.startswith("{")]
    if not lines:
        pytest.fail(f"could not mint admin token: {out.stdout[-400:]} {out.stderr[-400:]}")
    token = json.loads(lines[-1])["token"]
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json",
                      "Authorization": f"Bearer {token}"})
    return s


@pytest.fixture(scope="session")
def customer_client():
    r = requests.post(f"{BASE_URL}/api/public/customer/login/otp",
                      json={"phone": CUSTOMER_PHONE}, timeout=60)
    assert r.status_code == 200, r.text[:300]
    otp = r.json().get("dev_otp")
    if not otp:
        pytest.fail("dev_otp not returned by customer OTP endpoint")
    v = requests.post(f"{BASE_URL}/api/public/customer/login/verify",
                      json={"phone": CUSTOMER_PHONE, "otp": otp}, timeout=60)
    assert v.status_code == 200, v.text[:300]
    tok = v.json().get("token")
    assert tok
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json",
                      "Authorization": f"Bearer {tok}"})
    return s


@pytest.fixture(scope="session", autouse=True)
def cleanup(mongo):
    yield
    if CREATED_SR_IDS:
        mongo.service_requests.delete_many({"id": {"$in": CREATED_SR_IDS}})


def _create_sr(client, pay_intent=True, extra_ids=None):
    """Create a fresh customer SR, retrying past the duplicate-date guard."""
    last = None
    for _ in range(12):
        d = (date.today() + timedelta(days=random.randint(50, 120))).isoformat()
        r = client.post(f"{BASE_URL}/api/me/service-requests", timeout=120, json={
            "service_category_type": "home_service",
            "service_category": "bulk_pickup",
            "package_id": RED500_PKG,
            "address": "TEST_iter200",
            "priority": "NORMAL",
            "preferred_date": d,
            "description": "TEST_iter200",
            "paid_upfront": pay_intent,
            "extra_charge_ids": extra_ids or [],
        })
        last = r
        if r.status_code == 200:
            sr = r.json()
            CREATED_SR_IDS.append(sr["id"])
            return sr
    pytest.fail(f"could not create SR: {last.status_code} {last.text[:400]}")


# ============================================================
# 1. Client cannot trust-mark payment
# ============================================================
class TestNoClientTrust:
    def test_paid_upfront_true_is_ignored(self, customer_client, mongo):
        sr = _create_sr(customer_client, pay_intent=True)
        assert sr["paid_upfront"] is False
        assert sr["payment_status"] == "unpaid"
        assert sr["pay_and_book_intent"] is True
        assert "_id" not in sr

        doc = mongo.service_requests.find_one({"id": sr["id"]})
        assert doc["paid_upfront"] is False
        assert doc["payment_status"] == "unpaid"
        assert doc["pay_and_book_intent"] is True

    def test_no_intent_flag_when_not_requested(self, customer_client):
        sr = _create_sr(customer_client, pay_intent=False)
        assert sr["paid_upfront"] is False
        assert sr["pay_and_book_intent"] is False
        assert sr["payment_status"] == "unpaid"


# ============================================================
# 2 & 3. Razorpay order creation + idempotency
# ============================================================
class TestRazorpayOrder:
    def test_order_shape_amount_and_persistence(self, customer_client, mongo):
        sr = _create_sr(customer_client, pay_intent=True)
        r = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/{sr['id']}/razorpay-order",
            timeout=120,
        )
        assert r.status_code == 200, r.text[:400]
        d = r.json()
        assert d.get("order_id"), d
        assert d["currency"] == "INR"
        assert d.get("key_id"), "key_id must be returned for Standard Checkout"
        totals = d["totals"]
        for k in ("package_price", "charges", "charges_total", "grand_total"):
            assert k in totals, f"missing totals.{k}"
        assert d["amount"] == int(round(totals["grand_total"] * 100)), (
            f"amount {d['amount']} != grand_total*100 {totals['grand_total']*100}"
        )
        prefill = d["prefill"]
        assert set(["name", "email", "contact"]).issubset(prefill.keys())
        assert prefill["contact"] == CUSTOMER_PHONE

        # server-recomputed total must match the enriched payable_total
        assert round(totals["grand_total"], 2) == round(
            float(sr.get("package_price") or 0) + float(sr.get("extra_charges_total") or 0), 2,
        )

        doc = mongo.service_requests.find_one({"id": sr["id"]})
        assert doc["razorpay_order_id"] == d["order_id"]
        assert doc["razorpay_order_amount_paise"] == d["amount"]
        assert doc.get("paid_upfront") is False

    def test_order_is_idempotent(self, customer_client):
        sr = _create_sr(customer_client, pay_intent=True)
        u = f"{BASE_URL}/api/me/service-requests/{sr['id']}/razorpay-order"
        a = customer_client.post(u, timeout=120)
        assert a.status_code == 200, a.text[:400]
        b = customer_client.post(u, timeout=120)
        assert b.status_code == 200, b.text[:400]
        assert b.json()["order_id"] == a.json()["order_id"]
        assert b.json().get("reused") is True
        assert b.json()["amount"] == a.json()["amount"]


# ============================================================
# 4. Signature verification must reject forgeries
# ============================================================
class TestRazorpayVerify:
    def test_bad_signature_rejected(self, customer_client, mongo):
        sr = _create_sr(customer_client, pay_intent=True)
        o = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/{sr['id']}/razorpay-order",
            timeout=120,
        )
        assert o.status_code == 200, o.text[:400]
        order_id = o.json()["order_id"]
        r = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/{sr['id']}/razorpay-verify",
            timeout=120,
            json={"razorpay_order_id": order_id,
                  "razorpay_payment_id": "pay_FAKE_iter200",
                  "razorpay_signature": "deadbeef" * 8},
        )
        assert r.status_code == 400, f"{r.status_code} {r.text[:300]}"
        assert "signature verification failed" in r.text.lower()
        doc = mongo.service_requests.find_one({"id": sr["id"]})
        assert doc["paid_upfront"] is False
        assert doc["payment_status"] == "unpaid"

    def test_order_id_mismatch_rejected(self, customer_client):
        sr = _create_sr(customer_client, pay_intent=True)
        customer_client.post(
            f"{BASE_URL}/api/me/service-requests/{sr['id']}/razorpay-order", timeout=120,
        )
        r = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/{sr['id']}/razorpay-verify",
            timeout=120,
            json={"razorpay_order_id": "order_NOT_MINE",
                  "razorpay_payment_id": "pay_x",
                  "razorpay_signature": "x"},
        )
        assert r.status_code == 400
        assert "mismatch" in r.text.lower()


# ============================================================
# 5. already_paid short circuits
# ============================================================
class TestAlreadyPaid:
    def test_already_paid_short_circuit(self, customer_client, mongo):
        sr = _create_sr(customer_client, pay_intent=True)
        mongo.service_requests.update_one(
            {"id": sr["id"]},
            {"$set": {"paid_upfront": True, "payment_status": "paid",
                      "razorpay_order_id": "order_TEST_iter200"}},
        )
        o = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/{sr['id']}/razorpay-order", timeout=120,
        )
        assert o.status_code == 200, o.text[:300]
        assert o.json().get("already_paid") is True
        assert o.json().get("order_id") == "order_TEST_iter200"

        v = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/{sr['id']}/razorpay-verify",
            timeout=120,
            json={"razorpay_order_id": "order_TEST_iter200",
                  "razorpay_payment_id": "p", "razorpay_signature": "s"},
        )
        assert v.status_code == 200, v.text[:300]
        assert v.json().get("already_paid") is True


# ============================================================
# 6. Terminal states cannot be paid
# ============================================================
class TestTerminalStates:
    @pytest.mark.parametrize("status", ["CANCELLED", "REJECTED"])
    def test_cancelled_or_rejected_cannot_pay(self, customer_client, mongo, status):
        sr = _create_sr(customer_client, pay_intent=True)
        mongo.service_requests.update_one({"id": sr["id"]}, {"$set": {"status": status}})
        r = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/{sr['id']}/razorpay-order", timeout=120,
        )
        assert r.status_code == 400, f"{r.status_code} {r.text[:300]}"
        assert status.lower() in r.text.lower()

    def test_foreign_sr_is_404(self, customer_client):
        r = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/does-not-exist-xyz/razorpay-order",
            timeout=120,
        )
        assert r.status_code == 404


# ============================================================
# 7. _enrich snapshots (payable_total / task / invoice)
# ============================================================
class TestEnrichSnapshots:
    def test_payable_total_on_customer_list(self, customer_client):
        rows = customer_client.get(f"{BASE_URL}/api/me/service-requests", timeout=120).json()
        assert isinstance(rows, list) and rows
        for r in rows[:25]:
            assert "payable_total" in r, r.get("request_no")
            assert r["payable_total"] == round(
                float(r.get("package_price") or 0) + float(r.get("extra_charges_total") or 0), 2,
            )
            assert "_id" not in r

    def test_task_and_invoice_snapshot_on_admin_detail(self, admin_client, mongo):
        doc = mongo.service_requests.find_one({"id": SR_WITH_TASK_INVOICE})
        if not doc:
            # fall back to any SR that has both a task and an invoice
            doc = mongo.service_requests.find_one(
                {"tenant_id": TENANT, "task_id": {"$ne": None},
                 "invoice_id": {"$ne": None}},
            )
        if not doc:
            pytest.skip("no SR with both task_id and invoice_id in DB")
        r = admin_client.get(
            f"{BASE_URL}/api/service-requests/{doc['id']}", timeout=120,
        )
        assert r.status_code == 200, r.text[:300]
        sr = r.json()
        assert "_id" not in sr
        assert "payable_total" in sr

        if doc.get("task_id"):
            task = mongo.tasks.find_one({"id": doc["task_id"]})
            if task:
                assert "task" in sr, "task snapshot missing on enriched SR"
                for k in ("id", "status", "started_at",
                          "started_by_staff_name", "completed_at", "arrival_time"):
                    assert k in sr["task"], f"task.{k} missing"
                assert sr["task"]["id"] == doc["task_id"]

        inv_id = doc.get("invoice_id") or doc.get("draft_invoice_id")
        if inv_id and mongo.invoices.find_one({"id": inv_id}):
            assert "invoice" in sr, "invoice snapshot missing on enriched SR"
            inv = sr["invoice"]
            for k in ("invoice_no", "status", "payment_status", "total"):
                assert k in inv, f"invoice.{k} missing"
            assert "_id" not in inv
