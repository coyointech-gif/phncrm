"""Iter 199 backend verification.

Covers:
  * POST /api/me/service-requests persists extra_charge_ids + paid_upfront
  * _enrich attaches extra_charges / extra_charges_total / package_price
  * _next_request_no no longer collides with existing request numbers
  * GET /api/me/chat/notify-poll (customer) + /api/chat/notify-poll (admin)
  * create_invoice_from_request stamps prepaid; finalize -> payment_status paid
"""
from __future__ import annotations

import json
import os
import random
import subprocess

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


# ------------------------- fixtures -------------------------
@pytest.fixture(scope="session")
def mongo():
    client = MongoClient(MONGO_URL)
    yield client[DB_NAME]
    client.close()


@pytest.fixture(scope="session")
def admin_token():
    out = subprocess.run(
        ["python", "/app/test_reports/iter179_seed.py", "token"],
        capture_output=True, text=True, timeout=120,
    )
    line = [l for l in out.stdout.strip().splitlines() if l.startswith("{")][-1]
    token = json.loads(line)["token"]
    assert token
    return token


@pytest.fixture(scope="session")
def admin_client(admin_token):
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json",
                      "Authorization": f"Bearer {admin_token}"})
    return s


@pytest.fixture(scope="session")
def customer_token():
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
    return tok


@pytest.fixture(scope="session")
def cust_client(customer_token):
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json",
                      "Authorization": f"Bearer {customer_token}"})
    return s


@pytest.fixture(scope="session")
def created_sr_ids():
    return []


@pytest.fixture(scope="session", autouse=True)
def cleanup(mongo, created_sr_ids):
    yield
    ids = list(created_sr_ids)
    if ids:
        invs = list(mongo.invoices.find({"service_request_id": {"$in": ids}}, {"_id": 0, "id": 1}))
        if invs:
            mongo.invoices.delete_many({"id": {"$in": [i["id"] for i in invs]}})
        # also drafts linked via draft_invoice_id
        for sr in mongo.service_requests.find({"id": {"$in": ids}}, {"_id": 0, "draft_invoice_id": 1}):
            if sr.get("draft_invoice_id"):
                mongo.invoices.delete_many({"id": sr["draft_invoice_id"]})
        mongo.service_requests.delete_many({"id": {"$in": ids}})


def _fresh_date():
    return f"2026-11-{random.randint(1, 28):02d}"


def _create_sr(cust_client, created_sr_ids, *, paid_upfront=False, extra_ids=None,
               date=None, tries=6):
    last = None
    for _ in range(tries):
        payload = {
            "service_category_type": "home_service",
            "service_category": "bulk_pickup",
            "package_id": RED500_PKG,
            "address": "TEST_iter199 address",
            "priority": "NORMAL",
            "preferred_date": date or _fresh_date(),
            "description": "TEST_iter199",
            "paid_upfront": paid_upfront,
            "extra_charge_ids": extra_ids or [],
        }
        r = cust_client.post(f"{BASE_URL}/api/me/service-requests", json=payload, timeout=90)
        if r.status_code == 200:
            created_sr_ids.append(r.json()["id"])
            return r.json()
        last = r
        if r.status_code != 409:
            break
    pytest.fail(f"SR create failed {last.status_code}: {last.text[:400]}")


# ------------------- me/service-requests create -------------------
class TestCustomerSrCreate:
    def test_wallet_precondition(self, cust_client):
        r = cust_client.get(f"{BASE_URL}/api/me/profile", timeout=60)
        if r.status_code != 200:
            pytest.skip("no /me/profile endpoint")
        bal = int(r.json().get("wallet_balance") or 0)
        assert bal >= 1000, f"Wallet balance {bal} < 1000, cannot book"

    def test_extra_charge_ids_and_paid_upfront_persist(self, cust_client, mongo, created_sr_ids):
        lst = cust_client.get(f"{BASE_URL}/api/me/extra-charges-list", timeout=60)
        assert lst.status_code == 200, lst.text[:300]
        charges = lst.json()
        assert isinstance(charges, list) and charges, "no extra charges available to select"
        pick = charges[0]
        sr = _create_sr(cust_client, created_sr_ids, paid_upfront=True,
                        extra_ids=[pick["id"]])

        # response assertions — Iter200: client paid_upfront is INTENT only
        assert sr["paid_upfront"] is False
        assert sr["payment_status"] == "unpaid"
        assert sr["pay_and_book_intent"] is True
        assert pick["id"] in sr["extra_charge_ids"]
        assert sr["package_name"]
        assert float(sr["package_price"]) > 0
        labels = {x["label"]: x for x in sr["extra_charges"]}
        assert any(x["id"] == pick["id"] for x in sr["extra_charges"]), sr["extra_charges"]
        for x in sr["extra_charges"]:
            assert "label" in x and "amount" in x and "priority" in x
        assert sr["extra_charges_total"] == pytest.approx(
            round(sum(x["amount"] for x in sr["extra_charges"]), 2))
        assert labels

        # DB persistence
        doc = mongo.service_requests.find_one({"id": sr["id"]}, {"_id": 0})
        assert doc is not None
        assert pick["id"] in doc["extra_charge_ids"]
        assert doc["paid_upfront"] is False
        assert doc["payment_status"] == "unpaid"
        assert doc["pay_and_book_intent"] is True

        # list endpoint enrichment
        rows = cust_client.get(f"{BASE_URL}/api/me/service-requests", timeout=60)
        assert rows.status_code == 200
        row = next((x for x in rows.json() if x["id"] == sr["id"]), None)
        assert row is not None
        assert row["paid_upfront"] is False
        assert row["extra_charges_total"] >= pick["amount"]
        assert row["package_price"] > 0

    def test_paid_upfront_false_defaults_unpaid(self, cust_client, created_sr_ids):
        sr = _create_sr(cust_client, created_sr_ids, paid_upfront=False)
        assert sr["paid_upfront"] is False
        assert sr["payment_status"] == "unpaid"


# ------------------- request_no collision -------------------
class TestRequestNoUnique:
    def test_two_fresh_srs_get_unique_request_nos(self, cust_client, mongo, created_sr_ids):
        a = _create_sr(cust_client, created_sr_ids)
        b = _create_sr(cust_client, created_sr_ids)
        assert a["request_no"] != b["request_no"]
        for rn in (a["request_no"], b["request_no"]):
            n = mongo.service_requests.count_documents({"tenant_id": TENANT, "request_no": rn})
            assert n == 1, f"{rn} exists {n} times"


# ------------------- notify-poll -------------------
class TestNotifyPoll:
    def test_customer_notify_poll(self, cust_client):
        r = cust_client.get(f"{BASE_URL}/api/me/chat/notify-poll", timeout=60)
        assert r.status_code == 200, f"{r.status_code}: {r.text[:300]}"
        data = r.json()
        assert "unread" in data and isinstance(data["unread"], int)

    def test_customer_notify_poll_requires_customer_jwt(self, admin_client):
        r = admin_client.get(f"{BASE_URL}/api/me/chat/notify-poll", timeout=60)
        assert r.status_code in (401, 403), r.status_code

    def test_admin_notify_poll_still_works(self, admin_client):
        r = admin_client.get(f"{BASE_URL}/api/chat/notify-poll", timeout=60)
        assert r.status_code == 200, r.text[:300]
        assert "pending" in r.json()


# ------------------- prepaid invoice flow -------------------
class TestPrepaidInvoice:
    def _complete(self, mongo, sr_id):
        mongo.service_requests.update_one(
            {"id": sr_id},
            {"$set": {"status": "COMPLETED", "completed_at": "2026-07-01T00:00:00+00:00"}},
        )

    def test_prepaid_sr_invoice_is_paid_after_finalize(self, cust_client, admin_client,
                                                        mongo, created_sr_ids):
        sr = _create_sr(cust_client, created_sr_ids, paid_upfront=True)
        # Iter200: paid_upfront is now only set by razorpay-verify. Simulate a
        # verified payment so the prepaid-invoice flow can still be exercised.
        mongo.service_requests.update_one(
            {"id": sr["id"]},
            {"$set": {"paid_upfront": True, "payment_status": "paid",
                      "payment_source": "pay_and_book_razorpay"}},
        )
        self._complete(mongo, sr["id"])
        r = admin_client.post(f"{BASE_URL}/api/finance/invoices/from-request/{sr['id']}", timeout=90)
        assert r.status_code == 200, f"{r.status_code}: {r.text[:400]}"
        inv = r.json()
        assert inv["status"] == "draft"
        # NOTE: create_invoice_from_request applies the prepaid linkage with a
        # $set AFTER building the response dict, so the API response omits
        # prepaid/prepaid_source. Verify against the DB (persisted) state.
        db_inv = mongo.invoices.find_one({"id": inv["id"]}, {"_id": 0})
        assert db_inv.get("prepaid") is True
        assert db_inv.get("prepaid_source") == "pay_and_book"
        assert db_inv.get("service_request_id") == sr["id"]

        f = admin_client.post(
            f"{BASE_URL}/api/finance/draft-invoices/{inv['id']}/finalize",
            json={}, timeout=90)
        assert f.status_code == 200, f"{f.status_code}: {f.text[:400]}"
        out = f.json()
        assert out["payment_status"] == "paid"
        assert out["status"] == "issued"
        assert out.get("paid_at")
        assert out.get("payment_source") == "prepaid_pay_and_book"

        got = admin_client.get(f"{BASE_URL}/api/finance/invoices/{inv['id']}", timeout=60)
        assert got.status_code == 200
        assert got.json()["payment_status"] == "paid"

    def test_non_prepaid_sr_invoice_stays_unpaid(self, cust_client, admin_client,
                                                  mongo, created_sr_ids):
        sr = _create_sr(cust_client, created_sr_ids, paid_upfront=False)
        self._complete(mongo, sr["id"])
        r = admin_client.post(f"{BASE_URL}/api/finance/invoices/from-request/{sr['id']}", timeout=90)
        assert r.status_code == 200, f"{r.status_code}: {r.text[:400]}"
        inv = r.json()
        assert not inv.get("prepaid")
        f = admin_client.post(
            f"{BASE_URL}/api/finance/draft-invoices/{inv['id']}/finalize",
            json={}, timeout=90)
        assert f.status_code == 200, f.text[:400]
        assert f.json()["payment_status"] == "unpaid"


# ------------------- admin SR detail payload (FE panel source) -------------------
class TestAdminSrDetail:
    def test_admin_detail_exposes_customer_confirmed_fields(self, cust_client, admin_client,
                                                             mongo, created_sr_ids):
        lst = cust_client.get(f"{BASE_URL}/api/me/extra-charges-list", timeout=60)
        pick = lst.json()[0]
        sr = _create_sr(cust_client, created_sr_ids, paid_upfront=True, extra_ids=[pick["id"]])
        # Iter200: simulate the server-verified Razorpay payment
        mongo.service_requests.update_one(
            {"id": sr["id"]},
            {"$set": {"paid_upfront": True, "payment_status": "paid"}},
        )
        r = admin_client.get(f"{BASE_URL}/api/service-requests/{sr['id']}", timeout=60)
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        assert d["source"] == "customer_app"
        assert d["paid_upfront"] is True
        assert d["payment_status"] == "paid"
        assert d["priority"] == "NORMAL"
        assert d["package_name"] and d["package_price"] > 0
        assert d["extra_charges_total"] > 0
        assert any(x["id"] == pick["id"] for x in d["extra_charges"])
        assert "_id" not in d
