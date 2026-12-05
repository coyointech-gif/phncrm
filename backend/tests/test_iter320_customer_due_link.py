# Iter 320 — Customer full-due Razorpay link: list customer_due, /customers/{cid}/due-pay-link (+notify),
# settle_due_link (oldest-first, remainder, idempotency), signed webhook customer_dues branches.
# NOTE: Razorpay keys on preview are LIVE — tests never let the server create a real link:
# the "reuse" path is exercised by pre-inserting a matching db.due_pay_links row.
# Run: cd /app/backend && pytest tests/test_iter320_customer_due_link.py -p no:xdist
import asyncio
import hashlib
import hmac
import json
import os
import sys
import uuid

import pytest
import requests
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
sys.path.insert(0, "/app/backend")

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
T = "tenant_rescigo_default"
RUN = uuid.uuid4().hex[:6]
T2 = f"TEST_tenant_i320_{RUN}"
LOOP = asyncio.new_event_loop()
asyncio.set_event_loop(LOOP)

from core import db, create_access_token  # noqa: E402

CREATED = {"inv": [], "cust": [], "links": [], "pay_ids": []}


def run(c):
    return LOOP.run_until_complete(c)


def mk_cust(tid=T, name="Due", phone=None):
    cid = f"TEST_cust_i320_{uuid.uuid4().hex[:8]}"
    run(db.customers.insert_one({"id": cid, "tenant_id": tid, "name": f"TEST_I320 {name} {RUN}", "phone": phone,
                                 "status": "active", "customer_code": f"TESTI320{uuid.uuid4().hex[:5]}",
                                 "latitude": 10.5, "longitude": 76.2, "vehicle_type": "two_wheeler"}))
    CREATED["cust"].append(cid)
    return cid


def mk_inv(cid, total, date, tid=T, pstatus="unpaid", status="issued"):
    iid = f"TEST_inv_i320_{uuid.uuid4().hex[:8]}"
    run(db.invoices.insert_one({"id": iid, "tenant_id": tid, "customer_id": cid, "invoice_no": f"TEST-{iid[-6:]}",
                                "date": date, "total": total, "balance_due": total, "payment_status": pstatus,
                                "status": status, "customer": {"name": "TEST"}}))
    CREATED["inv"].append(iid)
    return iid


def mk_link(tid, cid, amount, ids):
    lid = f"plink_TEST{uuid.uuid4().hex[:10]}"
    run(db.due_pay_links.insert_one({"id": f"TEST_dl_{uuid.uuid4().hex[:8]}", "tenant_id": tid, "customer_id": cid,
                                     "link_id": lid, "short_url": f"https://rzp.io/TEST/{lid}", "amount": amount,
                                     "invoice_ids": ids, "status": "created", "created_at": "2026-12-01T00:00:00"}))
    CREATED["links"].append(lid)
    return lid


@pytest.fixture(scope="module")
def admin():
    u = run(db.users.find_one({"role": "superadmin", "tenant_id": T, "deleted_at": None}, {"_id": 0}))
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {create_access_token(u['id'], u['email'], u['role'], u['tenant_id'])}"})
    return s


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    from service_delay import invalidate
    run(db.invoices.delete_many({"id": {"$in": CREATED["inv"]}}))
    run(db.customers.delete_many({"id": {"$in": CREATED["cust"]}}))
    run(db.due_pay_links.delete_many({"link_id": {"$in": CREATED["links"]}}))
    run(db.payments.delete_many({"razorpay_payment_id": {"$in": CREATED["pay_ids"]}}))
    run(db.transactions.delete_many({"razorpay_payment_id": {"$in": CREATED["pay_ids"]}}))
    run(db.payments.delete_many({"tenant_id": T2}))
    run(db.transactions.delete_many({"tenant_id": T2}))
    run(db.audit_logs.delete_many({"tenant_id": T2}))
    invalidate(T)


# ---------- customer list ----------
class TestList:
    def test_customer_due_in_list(self, admin):
        cid = mk_cust(name="List")
        mk_inv(cid, 300.0, "2026-11-01")
        mk_inv(cid, 200.0, "2026-11-20")
        mk_inv(cid, 999.0, "2026-10-01", status="cancelled")
        mk_inv(cid, 50.0, "2026-09-01", pstatus="paid")
        from service_delay import invalidate
        invalidate(T)
        r = admin.get(f"{BASE}/customers", params={"search": f"TEST_I320 List {RUN}"})
        assert r.status_code == 200
        row = next((x for x in r.json() if x["id"] == cid), None)
        if row is None:  # search may not filter; fall back to full list
            row = next(x for x in admin.get(f"{BASE}/customers", params={"limit": 5000}).json() if x["id"] == cid)
        cd = row["customer_due"]
        assert cd["amount"] == 500.0 and cd["count"] == 2 and cd["oldest_date"] == "2026-11-01"
        assert isinstance(cd["days"], int) and cd["days"] > 0


# ---------- due-pay-link endpoint ----------
class TestDueLink:
    def test_no_dues_paid_true(self, admin):
        cid = mk_cust(name="Nodue")
        r = admin.post(f"{BASE}/customers/{cid}/due-pay-link")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["paid"] is True and d["amount"] == 0 and d["payment_link_url"] is None
        assert d["invoice_no"] == "0 unpaid bills"

    def test_unknown_customer_404(self, admin):
        assert admin.post(f"{BASE}/customers/nope_{RUN}/due-pay-link").status_code == 404

    def test_requires_auth(self):
        assert requests.post(f"{BASE}/customers/x/due-pay-link").status_code in (401, 403)

    def test_reuse_existing_link(self, admin):
        cid = mk_cust(name="Reuse", phone="9876543210")
        a = mk_inv(cid, 100.0, "2026-10-01")
        b = mk_inv(cid, 250.5, "2026-11-01")
        lid = mk_link(T, cid, 350.5, [a, b])
        # safety precheck: the server must take the reuse path (never create a LIVE link)
        from customer_due_link_routes import _unpaid
        from invoice_prepaid import payable
        invs = run(_unpaid(T, cid))
        assert [i["id"] for i in invs] == [a, b] and round(sum(payable(i) for i in invs), 2) == 350.5
        for _ in range(2):
            r = admin.post(f"{BASE}/customers/{cid}/due-pay-link")
            assert r.status_code == 200, r.text
            d = r.json()
            assert d["paid"] is False and d["amount"] == 350.5
            assert d["payment_link_url"] == f"https://rzp.io/TEST/{lid}" == d["qr_url"]
            assert d["invoice_no"] == "2 unpaid bills" and d["wa_phone"] == "919876543210"
            assert "350.50" in d["whatsapp_text"] and lid in d["whatsapp_text"]
            assert d["link_mode"] == "razorpay"
        assert run(db.due_pay_links.count_documents({"customer_id": cid, "status": "created"})) == 1

    def test_notify_no_link_404(self, admin):
        cid = mk_cust(name="Nolink")
        r = admin.post(f"{BASE}/customers/{cid}/due-pay-link/notify")
        assert r.status_code == 404 and "Create the payment link first" in r.json()["detail"]

    def test_notify_fake_link_502(self, admin):
        # fake plink id -> Razorpay rejects -> clear 502 (nobody is messaged)
        cid = mk_cust(name="Notify")
        mk_link(T, cid, 10.0, [])
        r = admin.post(f"{BASE}/customers/{cid}/due-pay-link/notify")
        # KNOWN ISSUE (iter320): public ingress/Cloudflare swaps 502 bodies for an HTML page, so the
        # JSON detail never reaches the UI. Backend should use a 4xx (e.g. 400/424) instead.
        assert r.status_code in (400, 409, 422, 424, 502)
        if r.status_code != 502:
            assert "Razorpay" in r.json()["detail"]


# ---------- settle_due_link (separate tenant, direct call) ----------
class TestSettle:
    def test_partial_oldest_first_and_idempotent(self):
        from customer_due_link_routes import settle_due_link
        cid = mk_cust(tid=T2, name="Settle")
        i1 = mk_inv(cid, 100.0, "2026-09-01", tid=T2)
        i2 = mk_inv(cid, 200.0, "2026-10-01", tid=T2)
        i3 = mk_inv(cid, 300.0, "2026-11-01", tid=T2)
        lid = mk_link(T2, cid, 600.0, [i3, i1, i2])
        pid = f"pay_TEST{RUN}a"
        CREATED["pay_ids"].append(pid)
        assert run(settle_due_link(lid, pid, "order_TEST", 350.0, "test")) is True
        st = {i["id"]: i["payment_status"] for i in run(db.invoices.find({"id": {"$in": [i1, i2, i3]}}).to_list(5))}
        assert st[i1] == "paid" and st[i2] == "paid" and st[i3] == "unpaid"
        dl = run(db.due_pay_links.find_one({"link_id": lid}))
        assert dl["status"] == "paid" and dl["unallocated"] == 50.0 and len(dl["settled_invoices"]) == 2
        assert run(db.transactions.count_documents({"tenant_id": T2, "razorpay_payment_id": pid})) == 2
        # replay
        assert run(settle_due_link(lid, pid, "order_TEST", 350.0, "test")) is True
        assert run(db.transactions.count_documents({"tenant_id": T2, "razorpay_payment_id": pid})) == 2

    def test_concurrent_settle_no_double(self):
        from customer_due_link_routes import settle_due_link
        cid = mk_cust(tid=T2, name="Conc")
        i1 = mk_inv(cid, 100.0, "2026-09-01", tid=T2)
        i2 = mk_inv(cid, 200.0, "2026-10-01", tid=T2)
        lid = mk_link(T2, cid, 300.0, [i1, i2])
        pid = f"pay_TEST{RUN}c"
        CREATED["pay_ids"].append(pid)

        async def both():
            return await asyncio.gather(*(settle_due_link(lid, pid, None, 300.0, f"t{k}") for k in range(3)))
        run(both())
        assert run(db.transactions.count_documents({"tenant_id": T2, "razorpay_payment_id": pid})) == 2
        amts = sorted(t["amount"] for t in run(db.transactions.find({"tenant_id": T2, "razorpay_payment_id": pid}).to_list(5)))
        assert amts == [100.0, 200.0]

    def test_unknown_link_false(self):
        from customer_due_link_routes import settle_due_link
        assert run(settle_due_link("plink_none_TEST", "pay_x", None, 1.0, "t")) is False


# ---------- signed webhook ----------
def _signed(body):
    raw = json.dumps(body).encode()
    sig = hmac.new(os.environ["RAZORPAY_WEBHOOK_SECRET"].encode(), raw, hashlib.sha256).hexdigest()
    return requests.post(f"{BASE}/payments/razorpay/webhook", data=raw,
                         headers={"Content-Type": "application/json", "X-Razorpay-Signature": sig})


class TestWebhook:
    def test_payment_link_paid_then_captured(self):
        if not os.environ.get("RAZORPAY_WEBHOOK_SECRET"):
            pytest.skip("no webhook secret")
        cid = mk_cust(tid=T2, name="Wh")
        i1 = mk_inv(cid, 120.0, "2026-09-01", tid=T2)
        i2 = mk_inv(cid, 80.0, "2026-10-01", tid=T2)
        lid = mk_link(T2, cid, 200.0, [i1, i2])
        pid = f"pay_TEST{RUN}w"
        CREATED["pay_ids"].append(pid)
        notes = {"kind": "customer_dues", "customer_id": cid, "tenant_id": T2}
        pe = {"id": pid, "order_id": f"order_TEST{RUN}w", "amount": 20000, "status": "captured", "method": "upi",
              "notes": notes}
        body = {"event": "payment_link.paid", "payload": {
            "payment_link": {"entity": {"id": lid, "amount_paid": 20000, "notes": notes, "status": "paid"}},
            "payment": {"entity": pe}}}
        r = _signed(body)
        assert r.status_code == 200 and r.json().get("dues_settled") is True, r.text
        assert run(db.due_pay_links.find_one({"link_id": lid}))["status"] == "paid"
        assert run(db.invoices.count_documents({"id": {"$in": [i1, i2]}, "payment_status": "paid"})) == 2
        assert _signed(body).json().get("dues_settled") is True  # replay
        r3 = _signed({"event": "payment.captured", "payload": {"payment": {"entity": pe}}})
        assert r3.status_code == 200
        assert run(db.transactions.count_documents({"tenant_id": T2, "razorpay_payment_id": pid})) == 2
        assert run(db.payments.count_documents({"razorpay_payment_id": pid, "status": "orphan"})) == 0, r3.json()

    def test_payment_captured_first(self):
        if not os.environ.get("RAZORPAY_WEBHOOK_SECRET"):
            pytest.skip("no webhook secret")
        cid = mk_cust(tid=T2, name="Cap")
        i1 = mk_inv(cid, 150.0, "2026-09-01", tid=T2)
        lid = mk_link(T2, cid, 150.0, [i1])
        pid = f"pay_TEST{RUN}p"
        CREATED["pay_ids"].append(pid)
        pe = {"id": pid, "order_id": f"order_TEST{RUN}p", "amount": 15000, "status": "captured",
              "notes": {"kind": "customer_dues", "customer_id": cid, "tenant_id": T2}}
        r = _signed({"event": "payment.captured", "payload": {"payment": {"entity": pe}}})
        assert r.status_code == 200 and r.json().get("dues_settled") is True, r.text
        assert run(db.due_pay_links.find_one({"link_id": lid}))["status"] == "paid"
        assert run(db.transactions.count_documents({"tenant_id": T2, "razorpay_payment_id": pid})) == 1
