# Iter 319 — Razorpay payment-link reconciliation (record_invoice_payment, webhook, handle_payment_link_paid,
# reconcile-links, cron), _mark_invoice_paid atomicity, customer dues (/customers/{cid}/dues, /me/dues, SR list),
# finance invoices service-date filter. Run: cd /app/backend && pytest tests/test_iter319_rzp_reconcile_dues.py -p no:xdist
import asyncio
import hashlib
import hmac
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
sys.path.insert(0, "/app/backend")

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
T = "tenant_rescigo_default"
RUN = uuid.uuid4().hex[:6]
LOOP = asyncio.new_event_loop()
asyncio.set_event_loop(LOOP)

from core import db, create_access_token, create_customer_token  # noqa: E402

CREATED = {"inv": [], "cust": [], "sr": [], "pay_ids": []}


def run(c):
    return LOOP.run_until_complete(c)


def today(off=0):
    return (datetime.now(timezone.utc) + timedelta(hours=5.5) + timedelta(days=off)).date().isoformat()


@pytest.fixture(scope="module")
def admin():
    u = run(db.users.find_one({"role": "superadmin", "tenant_id": T, "deleted_at": None}, {"_id": 0}))
    tok = create_access_token(u["id"], u["email"], u["role"], u["tenant_id"])
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {tok}"})
    return s


@pytest.fixture(scope="module")
def cust():
    cid = f"TEST_cust_i319_{RUN}"
    phone = "86" + str(uuid.uuid4().int)[:8]
    run(db.customers.insert_one({"id": cid, "tenant_id": T, "name": f"TEST_I319 {RUN}", "phone": phone,
                                 "status": "active", "customer_code": f"TESTI319{RUN}"}))
    CREATED["cust"].append(cid)
    return {"id": cid, "phone": phone}


def mk_inv(cid, total=500.0, date=None, service_date=None, status="issued", pstatus="unpaid", balance=None):
    iid = f"TEST_inv_i319_{uuid.uuid4().hex[:8]}"
    doc = {"id": iid, "tenant_id": T, "invoice_no": f"TEST-I319-{iid[-6:]}", "customer_id": cid,
           "customer": {"name": f"TEST_I319 {RUN}", "phone": "0000000000"}, "total": total,
           "balance_due": total if balance is None else balance, "payment_status": pstatus, "status": status,
           "date": date or today(), "service_date": service_date, "created_at": datetime.now(timezone.utc).isoformat(),
           "items": []}
    run(db.invoices.insert_one(doc))
    CREATED["inv"].append(iid)
    doc.pop("_id", None)
    return doc


def counts(iid, pid=None):
    p = run(db.payments.count_documents({"invoice_id": iid} if not pid else {"razorpay_payment_id": pid}))
    t = run(db.transactions.count_documents({"invoice_id": iid}))
    return p, t


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    ids = CREATED["inv"]
    run(db.payments.delete_many({"invoice_id": {"$in": ids}}))
    run(db.payments.delete_many({"razorpay_payment_id": {"$in": CREATED["pay_ids"]}}))
    run(db.transactions.delete_many({"invoice_id": {"$in": ids}}))
    run(db.invoices.delete_many({"id": {"$in": ids}}))
    run(db.service_requests.delete_many({"id": {"$in": CREATED["sr"]}}))
    run(db.customers.delete_many({"id": {"$in": CREATED["cust"]}}))


# ---------- record_invoice_payment ----------
class TestRecordInvoicePayment:
    def test_underpaid_not_paid_mismatch_pushed(self, cust):
        from razorpay_reconcile import record_invoice_payment
        inv = mk_inv(cust["id"], 500)
        pid = f"pay_TEST_{uuid.uuid4().hex[:10]}"
        CREATED["pay_ids"].append(pid)
        ok = run(record_invoice_payment(inv, pid, "order_TEST_x", 300.0, "test"))
        assert ok is False
        d = run(db.invoices.find_one({"id": inv["id"]}, {"_id": 0}))
        assert d["payment_status"] == "unpaid"
        assert d["payment_link_mismatches"][0]["amount"] == 300.0
        assert counts(inv["id"]) == (0, 0)

    def test_full_amount_concurrent_4(self, cust):
        from razorpay_reconcile import record_invoice_payment
        inv = mk_inv(cust["id"], 750)
        pid = f"pay_TEST_{uuid.uuid4().hex[:10]}"
        CREATED["pay_ids"].append(pid)

        async def go():
            return await asyncio.gather(*[record_invoice_payment(inv, pid, f"order_TEST_{RUN}", 750.0, "test",
                                                                 link_id="plink_TEST") for _ in range(4)])
        res = run(go())
        assert all(res)
        d = run(db.invoices.find_one({"id": inv["id"]}, {"_id": 0}))
        assert d["payment_status"] == "paid" and d["balance_due"] == 0.0
        assert d["razorpay_payment_id"] == pid
        rows = run(db.payments.find({"razorpay_payment_id": pid}, {"_id": 0}).to_list(10))
        assert len(rows) == 1
        assert rows[0]["kind"] == "payment_link" and rows[0]["status"] == "captured"
        assert rows[0]["amount"] == 750.0 and rows[0]["invoice_id"] == inv["id"]
        assert len(rows[0]["events"]) == 4
        assert run(db.transactions.count_documents({"invoice_id": inv["id"]})) == 1

    def test_mark_invoice_paid_atomic(self, cust):
        from payment_routes import _mark_invoice_paid
        inv = mk_inv(cust["id"], 200)
        pay = {"tenant_id": T, "invoice_id": inv["id"], "amount": 200.0, "razorpay_payment_id": "pay_TEST_atomic",
               "razorpay_order_id": "order_TEST_atomic", "customer_id": cust["id"]}

        async def go():
            await asyncio.gather(*[_mark_invoice_paid(T, inv["id"], pay) for _ in range(3)])
            await _mark_invoice_paid(T, inv["id"], pay)
        run(go())
        assert run(db.transactions.count_documents({"invoice_id": inv["id"]})) == 1
        assert run(db.invoices.find_one({"id": inv["id"]}))["payment_status"] == "paid"


# ---------- handle_payment_link_paid ----------
def _pl_payload(inv, amt_paise, link_id, tenant=None, pid=None):
    pid = pid or f"pay_TEST_{uuid.uuid4().hex[:10]}"
    CREATED["pay_ids"].append(pid)
    return {"event": "payment_link.paid", "payload": {
        "payment_link": {"entity": {"id": link_id, "amount_paid": amt_paise, "order_id": f"order_TEST_{pid[-6:]}",
                                    "notes": {"invoice_id": inv["id"], "tenant_id": tenant or inv["tenant_id"],
                                              "kind": "invoice"}}},
        "payment": {"entity": {"id": pid, "amount": amt_paise, "order_id": f"order_TEST_{pid[-6:]}",
                               "method": "upi", "vpa": "test@upi", "status": "captured"}}}}, pid


class TestPaymentLinkPaid:
    def test_stale_old_link_accepted(self, cust):
        from invoice_paylink_routes import handle_payment_link_paid
        inv = mk_inv(cust["id"], 400)
        run(db.invoices.update_one({"id": inv["id"]}, {"$set": {"rzp_payment_link_id": "plink_TEST_new",
                                                                  "rzp_payment_link_ids_old": ["plink_TEST_old"]}}))
        payload, pid = _pl_payload(inv, 40000, "plink_TEST_old")
        assert run(handle_payment_link_paid(payload)) is True
        d = run(db.invoices.find_one({"id": inv["id"]}))
        assert d["payment_status"] == "paid"
        p = run(db.payments.find_one({"razorpay_payment_id": pid}, {"_id": 0}))
        assert p["razorpay_payment_link_id"] == "plink_TEST_old" and p["source"] == "payment_link.paid"
        assert p["method"] == "upi" and p["vpa"] == "test@upi"
        # replay is idempotent
        assert run(handle_payment_link_paid(payload)) is True
        assert counts(inv["id"]) == (1, 1)

    def test_tenant_mismatch_rejected(self, cust):
        from invoice_paylink_routes import handle_payment_link_paid
        inv = mk_inv(cust["id"], 400)
        payload, pid = _pl_payload(inv, 40000, "plink_TEST_x", tenant="tenant_other_TEST")
        assert run(handle_payment_link_paid(payload)) is False
        assert run(db.invoices.find_one({"id": inv["id"]}))["payment_status"] == "unpaid"
        assert counts(inv["id"]) == (0, 0)

    def test_underpaid_link_rejected(self, cust):
        from invoice_paylink_routes import handle_payment_link_paid
        inv = mk_inv(cust["id"], 400)
        payload, _ = _pl_payload(inv, 10000, "plink_TEST_u")
        assert run(handle_payment_link_paid(payload)) is False
        assert run(db.invoices.find_one({"id": inv["id"]}))["payment_status"] == "unpaid"


# ---------- Webhook over HTTP ----------
def _signed_post(body: dict):
    raw = json.dumps(body).encode()
    sig = hmac.new(os.environ["RAZORPAY_WEBHOOK_SECRET"].encode(), raw, hashlib.sha256).hexdigest()
    return requests.post(f"{BASE}/payments/razorpay/webhook", data=raw,
                         headers={"Content-Type": "application/json", "X-Razorpay-Signature": sig})


class TestWebhook:
    def test_payment_captured_notes_invoice(self, cust):
        if not os.environ.get("RAZORPAY_WEBHOOK_SECRET"):
            pytest.skip("no webhook secret")
        inv = mk_inv(cust["id"], 321.5)
        pid = f"pay_TEST_{uuid.uuid4().hex[:10]}"
        oid = f"order_TEST_{uuid.uuid4().hex[:10]}"
        CREATED["pay_ids"].append(pid)
        body = {"event": "payment.captured", "payload": {"payment": {"entity": {
            "id": pid, "order_id": oid, "amount": 32150, "status": "captured", "method": "upi",
            "notes": {"invoice_id": inv["id"], "tenant_id": T}}}}}
        r = _signed_post(body)
        assert r.status_code == 200, r.text
        assert r.json().get("invoice_paid") is True
        assert run(db.invoices.find_one({"id": inv["id"]}))["payment_status"] == "paid"
        p = run(db.payments.find_one({"razorpay_payment_id": pid}, {"_id": 0}))
        assert p and p["status"] == "captured" and p["razorpay_order_id"] == oid and p["amount"] == 321.5
        # Replay: now the payments row exists by order_id → existing path, still single txn
        r2 = _signed_post(body)
        assert r2.status_code == 200
        assert counts(inv["id"]) == (1, 1)
        assert run(db.payments.count_documents({"razorpay_order_id": oid, "status": "orphan"})) == 0

    def test_payment_link_paid_http(self, cust):
        inv = mk_inv(cust["id"], 100)
        payload, pid = _pl_payload(inv, 10000, "plink_TEST_http")
        r = _signed_post(payload)
        assert r.status_code == 200 and r.json().get("invoice_paid") is True
        # then payment.captured for same order arrives — must not double-insert
        pe = payload["payload"]["payment"]["entity"]
        r2 = _signed_post({"event": "payment.captured", "payload": {"payment": {"entity": {
            **pe, "notes": {"invoice_id": inv["id"], "tenant_id": T}}}}})
        assert r2.status_code == 200
        assert counts(inv["id"]) == (1, 1)

    def test_bad_signature(self):
        r = requests.post(f"{BASE}/payments/razorpay/webhook", data=b'{"event":"x"}',
                          headers={"Content-Type": "application/json", "X-Razorpay-Signature": "bad"})
        assert r.status_code == 400


# ---------- Reconcile endpoints ----------
class TestReconcile:
    def test_reconcile_links_admin(self, admin):
        r = admin.post(f"{BASE}/payments/reconcile-links", timeout=120)
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ("checked", "paid", "errors", "invoices"):
            assert isinstance(d[k], int)

    def test_reconcile_links_unauth(self):
        assert requests.post(f"{BASE}/payments/reconcile-links").status_code in (401, 403)

    def test_cron_no_bearer(self):
        assert requests.post(f"{BASE}/payments/razorpay/cron/razorpay-reconcile").status_code == 401
        r = requests.post(f"{BASE}/payments/razorpay/cron/razorpay-reconcile",
                          headers={"Authorization": "Bearer wrong"})
        assert r.status_code == 401

    def test_cron_with_bearer(self):
        r = requests.post(f"{BASE}/payments/razorpay/cron/razorpay-reconcile",
                          headers={"Authorization": f"Bearer {os.environ['WEBHOOK_CRON_SECRET']}",
                                   "X-Webhook-Id": f"TEST_{RUN}"})
        assert r.status_code == 200 and r.json() == {"accepted": True}
        r2 = requests.post(f"{BASE}/payments/razorpay/cron/razorpay-reconcile",
                           headers={"Authorization": f"Bearer {os.environ['WEBHOOK_CRON_SECRET']}",
                                    "X-Webhook-Id": f"TEST_{RUN}"})
        assert r2.json().get("duplicate") is True
        run(db.cron_runs.delete_one({"key": f"rzp-reconcile:TEST_{RUN}"}))


# ---------- Dues ----------
class TestDues:
    def test_customer_and_me_dues(self, admin, cust):
        mk_inv(cust["id"], 300, date=today(-10))
        mk_inv(cust["id"], 200, date=today(-3), pstatus="partial", balance=120)
        mk_inv(cust["id"], 999, date=today(-40), status="cancelled")  # ignored
        mk_inv(cust["id"], 999, date=today(-50), pstatus="paid", balance=0)  # ignored
        r = admin.get(f"{BASE}/customers/{cust['id']}/dues")
        assert r.status_code == 200
        d = r.json()
        # earlier tests leave some unpaid TEST invoices on this customer; compute expected from DB
        exp = sum(float(i["balance_due"]) for i in run(db.invoices.find(
            {"customer_id": cust["id"], "payment_status": {"$in": ["unpaid", "partial", "overdue"]},
             "status": {"$nin": ["cancelled"]}}).to_list(100)))
        assert d["amount"] == round(exp, 2)
        assert d["oldest_date"] == today(-10) and d["days"] == 10
        ctok = create_customer_token(cust["id"], cust["phone"], T)
        r2 = requests.get(f"{BASE}/me/dues", headers={"Authorization": f"Bearer {ctok}"})
        assert r2.status_code == 200 and r2.json() == d

    def test_sr_list_and_inbox_customer_due(self, admin, cust):
        sid = f"TEST_sr_i319_{RUN}"
        run(db.service_requests.insert_one({
            "id": sid, "tenant_id": T, "request_no": f"TEST_I319{RUN}", "customer_id": cust["id"],
            "customer_name": f"TEST_I319 {RUN}", "customer_phone": cust["phone"], "status": "NEW",
            "source": "customer_app", "service_category": "D-BMW", "priority": "NORMAL",
            "preferred_date": today(), "deleted_at": None, "created_at": datetime.now(timezone.utc).isoformat()}))
        CREATED["sr"].append(sid)
        r = admin.get(f"{BASE}/service-requests", params={"q": f"TEST_I319{RUN}", "limit": 50})
        assert r.status_code == 200
        body = r.json()
        rows = body if isinstance(body, list) else (body.get("items") or body.get("rows") or [])
        row = next((x for x in rows if x["id"] == sid), None)
        assert row is not None, "SR not in list"
        assert "customer_due" in row and set(row["customer_due"]) >= {"amount", "count", "oldest_date", "days"}
        r2 = admin.get(f"{BASE}/operations/sr-inbox", params={"view": "day"})
        assert r2.status_code == 200
        items = [x for d in r2.json()["days"] for x in d["requests"]]
        hit = next((x for x in items if x.get("id") == sid), None)
        assert hit is not None, "SR not in inbox"
        assert hit["customer_due"]["amount"] == row["customer_due"]["amount"]
        assert set(hit["customer_due"]) >= {"amount", "count", "oldest_date", "days"}


# ---------- Service date filter ----------
class TestServiceDateFilter:
    def test_service_from_to(self, admin, cust):
        a = mk_inv(cust["id"], 10, service_date="2026-03-05")
        b = mk_inv(cust["id"], 10, service_date="2026-03-20")
        r = admin.get(f"{BASE}/finance/invoices", params={"service_from": "2026-03-01", "service_to": "2026-03-10",
                                                          "customer_id": cust["id"], "limit": 200})
        assert r.status_code == 200, r.text
        body = r.json()
        items = body if isinstance(body, list) else (body.get("items") or body.get("rows") or [])
        ids = {i["id"] for i in items}
        assert a["id"] in ids and b["id"] not in ids
        assert all("2026-03-01" <= (i.get("service_date") or i.get("service_completed_at") or "")[:10] <= "2026-03-10"
                   for i in items)


# ---------- reconcile_invoice_links with mocked Razorpay fetch (no real API) ----------
class TestReconcileMocked:
    def test_reconcile_old_link_paid(self, cust, monkeypatch):
        import razorpay_reconcile as rr
        inv = mk_inv(cust["id"], 260)
        new_l, old_l = f"plink_TEST_n{RUN}", f"plink_TEST_o{RUN}"
        run(db.invoices.update_one({"id": inv["id"]}, {"$set": {"rzp_payment_link_id": new_l,
                                                                  "rzp_payment_link_ids_old": [old_l]}}))
        pid = f"pay_TEST_r{RUN}"
        CREATED["pay_ids"].append(pid)
        calls = []

        def fake(lid):
            calls.append(lid)
            if lid == old_l:
                return {"status": "paid", "amount_paid": 26000, "order_id": f"order_TEST_r{RUN}",
                        "notes": {"invoice_id": inv["id"]},
                        "payments": [{"payment_id": pid, "status": "captured", "method": "upi"}]}
            if lid == new_l:
                return {"status": "created", "amount_paid": 0}
            raise RuntimeError("not a test link")
        monkeypatch.setattr(rr, "_fetch_link", fake)
        stats = run(rr.reconcile_invoice_links(T))
        assert stats["paid"] >= 1
        assert new_l in calls and old_l in calls
        assert run(db.invoices.find_one({"id": inv["id"]}))["payment_status"] == "paid"
        p = run(db.payments.find_one({"razorpay_payment_id": pid}, {"_id": 0}))
        assert p["source"] == "reconcile_payment_link" and p["razorpay_payment_link_id"] == old_l
        # second run: invoice no longer unpaid → no extra rows
        run(rr.reconcile_invoice_links(T))
        assert counts(inv["id"]) == (1, 1)

    def test_reconcile_note_mismatch_skipped(self, cust, monkeypatch):
        import razorpay_reconcile as rr
        inv = mk_inv(cust["id"], 90)
        lid = f"plink_TEST_m{RUN}"
        run(db.invoices.update_one({"id": inv["id"]}, {"$set": {"rzp_payment_link_id": lid}}))

        def fake(l):
            if l == lid:
                return {"status": "paid", "amount_paid": 9000, "notes": {"invoice_id": "other_inv"},
                        "payments": [{"payment_id": "pay_TEST_other", "status": "captured"}]}
            raise RuntimeError("x")
        monkeypatch.setattr(rr, "_fetch_link", fake)
        run(rr.reconcile_invoice_links(T))
        assert run(db.invoices.find_one({"id": inv["id"]}))["payment_status"] == "unpaid"
