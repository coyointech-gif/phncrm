"""Iter 202 backend verification — Multi-date Pay & Book + payment reconciliation.

Covers:
  * POST /api/me/service-requests/multi-book  (shape, DB fields, validation)
  * POST /api/me/service-requests/group/{gid}/razorpay-order (shape, amount, idempotency)
  * POST /api/me/service-requests/group/{gid}/refresh-payment
  * POST /api/me/service-requests/{id}/refresh-payment
  * POST /api/payments/razorpay/webhook  (HMAC signed payment.captured -> paid_upfront flip)
  * Regression: single-SR razorpay-order still works
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import random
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
WEBHOOK_SECRET = os.environ.get("RAZORPAY_WEBHOOK_SECRET") or backend_env.get("RAZORPAY_WEBHOOK_SECRET")

CUSTOMER_PHONE = "9019069059"
RED500_PKG = "8cd167ba-21e7-4c52-aa5f-a5a4657db2d8"

CREATED_SR_IDS: list = []
CREATED_GROUPS: list = []


# ------------------------- fixtures -------------------------
@pytest.fixture(scope="session")
def mongo():
    client = MongoClient(MONGO_URL)
    yield client[DB_NAME]
    client.close()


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
    if CREATED_GROUPS:
        mongo.service_requests.delete_many({"booking_group_id": {"$in": CREATED_GROUPS}})


def _fresh_dates(n=3):
    base = random.randint(150, 400)
    return [(date.today() + timedelta(days=base + i * 7)).isoformat() for i in range(n)]


def _multi_book(client, dates):
    return client.post(f"{BASE_URL}/api/me/service-requests/multi-book", timeout=180, json={
        "service_category_type": "home_service",
        "service_category": "bulk_pickup",
        "package_id": RED500_PKG,
        "address": "TEST_iter202 multi",
        "description": "TEST_iter202",
        "dates": dates,
    })


@pytest.fixture(scope="module")
def group3(customer_client):
    """A fresh 3-date booking group."""
    last = None
    for _ in range(6):
        dates = _fresh_dates(3)
        r = _multi_book(customer_client, dates)
        last = r
        if r.status_code == 200 and r.json().get("created_count") == 3:
            data = r.json()
            CREATED_GROUPS.append(data["booking_group_id"])
            for s in data["service_requests"]:
                CREATED_SR_IDS.append(s["id"])
            return data
    pytest.fail(f"multi-book failed: {last.status_code} {last.text[:500]}")


# ============================================================
# 1. multi-book
# ============================================================
class TestMultiBook:
    def test_multi_book_shape(self, group3):
        assert group3["created_count"] == 3
        assert group3["failed_count"] == 0
        assert len(group3["requested_dates"]) == 3
        assert len(group3["service_requests"]) == 3
        assert isinstance(group3["booking_group_id"], str)
        for s in group3["service_requests"]:
            assert s["id"] and s["request_no"] and s["preferred_date"]

    def test_multi_book_db_fields(self, group3, mongo):
        gid = group3["booking_group_id"]
        docs = list(mongo.service_requests.find({"booking_group_id": gid}))
        assert len(docs) == 3, f"expected 3 group SRs, got {len(docs)}"
        for d in docs:
            assert d["booking_group_id"] == gid
            assert d["booking_group_size"] == 3
            assert d["priority"] == "NORMAL"
            assert d["paid_upfront"] is False
            assert d["pay_and_book_intent"] is True

    def test_dates_match_requested(self, group3):
        got = sorted(s["preferred_date"][:10] for s in group3["service_requests"])
        assert got == sorted(group3["requested_dates"])

    def test_single_date_rejected_400(self, customer_client):
        d = _fresh_dates(1)[0]
        r = _multi_book(customer_client, [d, d])
        # duplicate dates dedupe to 1 -> 400
        if r.status_code == 200:
            data = r.json()
            CREATED_GROUPS.append(data["booking_group_id"])
            for s in data["service_requests"]:
                CREATED_SR_IDS.append(s["id"])
        assert r.status_code == 400, f"{r.status_code} {r.text[:300]}"

    def test_seven_dates_rejected_422(self, customer_client):
        r = _multi_book(customer_client, _fresh_dates(7))
        assert r.status_code == 422, f"{r.status_code} {r.text[:300]}"

    def test_one_date_payload_rejected_422(self, customer_client):
        r = _multi_book(customer_client, _fresh_dates(1))
        assert r.status_code == 422, f"{r.status_code} {r.text[:300]}"


# ============================================================
# 2. group razorpay-order
# ============================================================
class TestGroupOrder:
    def test_group_order_shape_and_amount(self, customer_client, group3, mongo):
        gid = group3["booking_group_id"]
        r = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/group/{gid}/razorpay-order", timeout=120)
        assert r.status_code == 200, f"{r.status_code} {r.text[:500]}"
        d = r.json()
        assert d["currency"] == "INR"
        assert d["booking_group_id"] == gid
        assert d["order_id"].startswith("order_"), d["order_id"]
        assert d["key_id"]
        assert len(d["per_sr"]) == 3
        expected = round(sum(p["grand_total"] for p in d["per_sr"]), 2)
        assert abs(d["grand_total"] - expected) < 0.01
        assert d["amount"] == int(round(d["grand_total"] * 100))
        # persistence across all siblings
        docs = list(mongo.service_requests.find({"booking_group_id": gid}))
        for doc in docs:
            assert doc["razorpay_order_id"] == d["order_id"]
            assert doc["razorpay_order_amount_paise"] == d["amount"]
        group3["_order"] = d

    def test_group_order_idempotent(self, customer_client, group3):
        gid = group3["booking_group_id"]
        first = group3.get("_order")
        if not first:
            pytest.skip("order creation test did not run")
        r = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/group/{gid}/razorpay-order", timeout=120)
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        assert d.get("reused") is True, d
        assert d["order_id"] == first["order_id"]
        assert d["amount"] == first["amount"]

    def test_group_order_unknown_group_404(self, customer_client):
        r = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/group/does-not-exist/razorpay-order",
            timeout=60)
        assert r.status_code == 404, r.status_code


# ============================================================
# 3. refresh-payment polls
# ============================================================
class TestRefreshPayment:
    def test_group_refresh_no_capture(self, customer_client, group3):
        gid = group3["booking_group_id"]
        r = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/group/{gid}/refresh-payment", timeout=120)
        assert r.status_code == 200, f"{r.status_code} {r.text[:400]}"
        d = r.json()
        assert d["already_paid"] is False, d
        assert d.get("attempted_payments") == 0, d

    def test_group_refresh_no_order(self, customer_client, mongo):
        """Group without razorpay-order ever called -> reason=no_order"""
        last = None
        for _ in range(6):
            r = _multi_book(customer_client, _fresh_dates(2))
            last = r
            if r.status_code == 200 and r.json().get("created_count") == 2:
                break
        assert last.status_code == 200, last.text[:400]
        data = last.json()
        gid = data["booking_group_id"]
        CREATED_GROUPS.append(gid)
        for s in data["service_requests"]:
            CREATED_SR_IDS.append(s["id"])
        r = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/group/{gid}/refresh-payment", timeout=60)
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        assert d["already_paid"] is False
        assert d.get("reason") == "no_order", d

    def test_single_sr_refresh_no_order(self, customer_client):
        sr = _create_single_sr(customer_client)
        r = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/{sr['id']}/refresh-payment", timeout=60)
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        assert d["already_paid"] is False
        assert d.get("reason") == "no_order", d

    def test_single_sr_refresh_after_order(self, customer_client):
        sr = _create_single_sr(customer_client)
        o = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/{sr['id']}/razorpay-order", timeout=120)
        assert o.status_code == 200, o.text[:400]
        r = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/{sr['id']}/refresh-payment", timeout=120)
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        assert d["already_paid"] is False, d
        assert d.get("attempted_payments") == 0, d

    def test_refresh_unknown_sr_404(self, customer_client):
        r = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/nope-nope/refresh-payment", timeout=60)
        assert r.status_code == 404


def _create_single_sr(client):
    last = None
    for _ in range(12):
        d = (date.today() + timedelta(days=random.randint(150, 400))).isoformat()
        r = client.post(f"{BASE_URL}/api/me/service-requests", timeout=120, json={
            "service_category_type": "home_service",
            "service_category": "bulk_pickup",
            "package_id": RED500_PKG,
            "address": "TEST_iter202",
            "priority": "NORMAL",
            "preferred_date": d,
            "description": "TEST_iter202",
            "paid_upfront": True,
        })
        last = r
        if r.status_code == 200:
            sr = r.json()
            CREATED_SR_IDS.append(sr["id"])
            return sr
    pytest.fail(f"could not create SR: {last.status_code} {last.text[:400]}")


# ============================================================
# 4. Webhook
# ============================================================
WEBHOOK_PATHS = ["/api/payments/razorpay/webhook", "/api/payments/webhook"]


def _post_webhook(path, body: dict, secret=None):
    raw = json.dumps(body).encode()
    sec = (secret or WEBHOOK_SECRET or "").encode()
    sig = hmac.new(sec, raw, hashlib.sha256).hexdigest()
    return requests.post(f"{BASE_URL}{path}", data=raw, timeout=60, headers={
        "Content-Type": "application/json",
        "X-Razorpay-Signature": sig,
    })


def _payment_captured_body(order_id, amount_paise, payment_id):
    return {
        "event": "payment.captured",
        "payload": {"payment": {"entity": {
            "id": payment_id, "order_id": order_id, "amount": amount_paise,
            "status": "captured", "method": "upi", "currency": "INR",
        }}},
    }


class TestWebhookRouting:
    def test_webhook_bad_signature_400(self):
        body = _payment_captured_body("order_FAKE_BADSIG", 1000, "pay_FAKE")
        raw = json.dumps(body).encode()
        r = requests.post(f"{BASE_URL}{WEBHOOK_PATHS[0]}", data=raw, timeout=60, headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": "deadbeef",
        })
        assert r.status_code == 400, f"{r.status_code} {r.text[:200]}"

    def test_webhook_live_path_is_payments_razorpay_webhook(self):
        """Documents the real mount point. The spec text says
        POST /api/payments/webhook but the router prefix is
        /payments/razorpay, so only /api/payments/razorpay/webhook
        accepts POST (the other returns 405)."""
        body = _payment_captured_body("order_FAKE_PATHCHK", 1000, "pay_FAKE")
        spec = _post_webhook("/api/payments/webhook", body)
        live = _post_webhook("/api/payments/razorpay/webhook", body)
        assert live.status_code in (200, 400), live.status_code
        assert spec.status_code == 405, (
            f"expected /api/payments/webhook to be unroutable for POST, got {spec.status_code}")


class TestWebhookSrFlip:
    def test_single_sr_webhook_flip_and_idempotency(self, customer_client, mongo):
        sr = _create_single_sr(customer_client)
        o = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/{sr['id']}/razorpay-order", timeout=120)
        assert o.status_code == 200, o.text[:400]
        od = o.json()
        pid = f"pay_TEST202_{random.randint(10**6, 10**7)}"
        body = _payment_captured_body(od["order_id"], od["amount"], pid)

        r1 = _post_webhook(WEBHOOK_PATHS[0], body)
        assert r1.status_code == 200, f"{r1.status_code} {r1.text[:300]}"
        d1 = r1.json()
        assert d1.get("sr_hits") == 1, d1

        doc = mongo.service_requests.find_one({"id": sr["id"]})
        assert doc["paid_upfront"] is True
        assert doc["payment_status"] == "paid"
        assert doc["payment_source"] == "pay_and_book_razorpay_webhook"
        assert doc["razorpay_payment_id"] == pid

        # idempotency — second delivery flips nothing
        r2 = _post_webhook(WEBHOOK_PATHS[0], body)
        assert r2.status_code == 200, r2.text[:300]
        assert r2.json().get("sr_hits", 0) == 0, r2.json()
        doc2 = mongo.service_requests.find_one({"id": sr["id"]})
        assert doc2["razorpay_payment_id"] == pid
        assert doc2["paid_at"] == doc["paid_at"]

    def test_webhook_amount_mismatch_no_flip(self, customer_client, mongo):
        sr = _create_single_sr(customer_client)
        o = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/{sr['id']}/razorpay-order", timeout=120)
        assert o.status_code == 200, o.text[:400]
        od = o.json()
        body = _payment_captured_body(od["order_id"], od["amount"] - 100,
                                      f"pay_TEST202_{random.randint(10**6, 10**7)}")
        r = _post_webhook(WEBHOOK_PATHS[0], body)
        assert r.status_code == 200, r.text[:300]
        doc = mongo.service_requests.find_one({"id": sr["id"]})
        assert doc.get("paid_upfront") is not True, "flipped despite amount mismatch"

    def test_group_webhook_flips_all_siblings(self, customer_client, mongo):
        last = None
        for _ in range(6):
            r = _multi_book(customer_client, _fresh_dates(3))
            last = r
            if r.status_code == 200 and r.json().get("created_count") == 3:
                break
        assert last.status_code == 200, last.text[:400]
        data = last.json()
        gid = data["booking_group_id"]
        CREATED_GROUPS.append(gid)
        for s in data["service_requests"]:
            CREATED_SR_IDS.append(s["id"])
        o = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/group/{gid}/razorpay-order", timeout=120)
        assert o.status_code == 200, o.text[:400]
        od = o.json()
        pid = f"pay_TEST202G_{random.randint(10**6, 10**7)}"
        r1 = _post_webhook(WEBHOOK_PATHS[0],
                           _payment_captured_body(od["order_id"], od["amount"], pid))
        assert r1.status_code == 200, r1.text[:300]
        assert r1.json().get("sr_hits") == 3, r1.json()
        docs = list(mongo.service_requests.find({"booking_group_id": gid}))
        assert len(docs) == 3
        for d in docs:
            assert d["paid_upfront"] is True, d["id"]
            assert d["payment_source"] == "pay_and_book_razorpay_webhook"
        # idempotent replay
        r2 = _post_webhook(WEBHOOK_PATHS[0],
                           _payment_captured_body(od["order_id"], od["amount"], pid))
        assert r2.json().get("sr_hits", 0) == 0, r2.json()

    def test_order_paid_event_flips_group(self, customer_client, mongo):
        """order.paid event carries payload.order.entity in Razorpay's real
        payloads; verify the handler copes (this is the 'never stuck' ask)."""
        last = None
        for _ in range(6):
            r = _multi_book(customer_client, _fresh_dates(2))
            last = r
            if r.status_code == 200 and r.json().get("created_count") == 2:
                break
        assert last.status_code == 200, last.text[:400]
        data = last.json()
        gid = data["booking_group_id"]
        CREATED_GROUPS.append(gid)
        for s in data["service_requests"]:
            CREATED_SR_IDS.append(s["id"])
        o = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/group/{gid}/razorpay-order", timeout=120)
        assert o.status_code == 200, o.text[:400]
        od = o.json()
        pid = f"pay_TEST202O_{random.randint(10**6, 10**7)}"
        body = {
            "event": "order.paid",
            "payload": {
                "order": {"entity": {"id": od["order_id"], "amount": od["amount"],
                                     "status": "paid"}},
                "payment": {"entity": {"id": pid, "order_id": od["order_id"],
                                       "amount": od["amount"], "status": "captured"}},
            },
        }
        r = _post_webhook(WEBHOOK_PATHS[0], body)
        assert r.status_code == 200, r.text[:300]
        assert r.json().get("sr_hits") == 2, r.json()

    def test_order_paid_without_payment_entity(self, customer_client, mongo):
        """Razorpay's real order.paid payload nests only payload.order.entity
        plus payload.payment.entity; some integrations send order-only.
        Documented behaviour check."""
        sr = _create_single_sr(customer_client)
        o = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/{sr['id']}/razorpay-order", timeout=120)
        assert o.status_code == 200, o.text[:400]
        od = o.json()
        body = {"event": "order.paid", "payload": {"order": {"entity": {
            "id": od["order_id"], "amount": od["amount"], "status": "paid"}}}}
        r = _post_webhook(WEBHOOK_PATHS[0], body)
        assert r.status_code == 200, r.text[:300]
        doc = mongo.service_requests.find_one({"id": sr["id"]})
        assert doc["paid_upfront"] is True, (
            "order.paid with only payload.order.entity did NOT flip the SR "
            f"(webhook response={r.json()})")


# ============================================================
# 5. Regression — single SR order still fine
# ============================================================
class TestSingleOrderRegression:
    def test_single_order_shape(self, customer_client):
        sr = _create_single_sr(customer_client)
        r = customer_client.post(
            f"{BASE_URL}/api/me/service-requests/{sr['id']}/razorpay-order", timeout=120)
        assert r.status_code == 200, r.text[:400]
        d = r.json()
        assert d["currency"] == "INR"
        assert d["order_id"].startswith("order_")
        assert d["amount"] == int(round(d["totals"]["grand_total"] * 100))
