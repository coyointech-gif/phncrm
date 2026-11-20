# Iter 296 · Staff-wise "All staff" collection list + public pay-all link + bundle verify
import hashlib
import hmac
import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TID = "tenant_rescigo_default"
P = {"from_date": "2026-01-01", "to_date": "2026-12-31"}


def tok_for(email):
    u = db.users.find_one({"email": email}, {"_id": 0, "password_hash": 0})
    t = jwt.encode({"sub": u["id"], "email": u["email"], "role": u["role"], "tenant_id": u.get("tenant_id") or TID,
                    "type": "access", "exp": datetime.now(timezone.utc) + timedelta(hours=2)},
                   os.environ["JWT_SECRET"], algorithm="HS256")
    s = requests.Session(); s.headers["Authorization"] = f"Bearer {t}"
    return s


@pytest.fixture(scope="module")
def sa():
    return tok_for("hello.reactdm@gmail.com")


@pytest.fixture(scope="module")
def dues(sa):
    r = sa.get(f"{API}/finance/invoice-analytics/staff-billing/dues", params={**P, "staff_key": "__all__"}, timeout=90)
    assert r.status_code == 200, r.text
    return r.json()


# ---- Staff dues __all__ ----
class TestAllStaffDues:
    def test_all_staff_name_and_totals(self, sa, dues):
        assert dues["staff"] == "All staff"
        sb = sa.get(f"{API}/finance/invoice-analytics/staff-billing", params=P, timeout=90).json()
        assert abs(dues["totals"]["due"] - sb["totals"]["due"]) < 0.02, (dues["totals"], sb["totals"])
        assert abs(sum(s["due"] for s in sb["staff"]) - dues["totals"]["due"]) < 0.02
        assert dues["totals"]["customers"] == len(dues["customers"]) > 0

    def test_customer_fields(self, dues):
        for c in dues["customers"]:
            assert "Not recorded" not in c["field_staff_names"]
            assert all("field_staff" in b for b in c["bills"])
            assert abs(sum(b["due"] for b in c["bills"]) - c["due"]) < 0.02
            if c["customer_id"] != "—":
                assert isinstance(c["pay_token"], str) and len(c["pay_token"]) > 10

    def test_pay_token_stable(self, sa, dues):
        r2 = sa.get(f"{API}/finance/invoice-analytics/staff-billing/dues", params={**P, "staff_key": "__all__"}, timeout=90).json()
        a = {c["customer_id"]: c["pay_token"] for c in dues["customers"]}
        b = {c["customer_id"]: c["pay_token"] for c in r2["customers"]}
        assert a == b

    def test_single_staff_still_works(self, sa):
        sb = sa.get(f"{API}/finance/invoice-analytics/staff-billing", params=P, timeout=90).json()
        row = next((s for s in sb["staff"] if s["due"] > 0), None)
        if not row:
            pytest.skip("no staff with due")
        r = sa.get(f"{API}/finance/invoice-analytics/staff-billing/dues", params={**P, "staff_key": row["staff_key"]}, timeout=90)
        assert r.status_code == 200
        assert abs(r.json()["totals"]["due"] - row["due"]) < 0.02
        assert r.json()["staff"] == row["staff"]

    def test_requires_auth(self):
        r = requests.get(f"{API}/finance/invoice-analytics/staff-billing/dues", params={**P, "staff_key": "__all__"})
        assert r.status_code in (401, 403)


# ---- Public pay-all page (read-only on real token) ----
class TestPublicPayAll:
    def test_info_matches_unpaid(self, dues):
        c = max((c for c in dues["customers"] if c.get("pay_token")), key=lambda c: len(c["bills"]))
        r = requests.get(f"{API}/public/pay-all/{c['pay_token']}")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["customer_name"] == c["name"]
        assert abs(d["total_due"] - sum(b["due"] for b in d["bills"])) < 0.02
        nos = {b["invoice_no"] for b in d["bills"]}
        assert {b["invoice_no"] for b in c["bills"]} <= nos  # pay-all covers all unpaid bills (any date)
        assert "*" in (d["phone"] or "*")

    def test_invalid_token(self):
        r = requests.get(f"{API}/public/pay-all/not-a-real-token-xyz")
        assert r.status_code == 404
        r = requests.post(f"{API}/payments/razorpay/public-pay-all-order", json={"token": "not-a-real-token-xyz"})
        assert r.status_code == 404


# ---- Bundle order + verify on TEST data ----
@pytest.fixture(scope="module")
def test_cust():
    cid = f"TEST_PAYALL_{uuid.uuid4().hex[:8]}"
    tok = f"TEST_tok_{uuid.uuid4().hex}"
    db.customers.insert_one({"id": cid, "tenant_id": TID, "name": "TEST_PayAll Customer", "customer_code": "TEST-PA1",
                             "phone": "9000099999", "created_at": datetime.now(timezone.utc).isoformat()})
    invs = [{"id": f"{cid}-inv{i}", "tenant_id": TID, "customer_id": cid, "invoice_no": f"TEST-PA-{cid[-8:]}-{i}",
             "date": f"2026-03-0{i}", "total": t, "balance_due": bd, "payment_status": "unpaid", "status": "issued"}
            for i, t, bd in [(1, 100.0, 60.0), (2, 250.5, None), (3, 40.0, 40.0)]]
    db.invoices.insert_many([dict(x) for x in invs])
    db.customer_pay_links.insert_one({"token": tok, "tenant_id": TID, "customer_id": cid, "created_at": "x"})
    yield cid, tok, invs
    ids = [i["id"] for i in invs]
    db.invoices.delete_many({"id": {"$in": ids}})
    db.transactions.delete_many({"invoice_id": {"$in": ids}})
    db.payments.delete_many({"customer_id": cid})
    db.customer_pay_links.delete_many({"token": tok})
    db.customers.delete_one({"id": cid})


class TestBundle:
    def test_info_total(self, test_cust):
        _, tok, _ = test_cust
        d = requests.get(f"{API}/public/pay-all/{tok}").json()
        assert len(d["bills"]) == 3
        assert d["total_due"] == pytest.approx(60 + 250.5 + 40)

    def test_order_creates_bundle_row(self, test_cust):
        cid, tok, invs = test_cust
        r = requests.post(f"{API}/payments/razorpay/public-pay-all-order", json={"token": tok}, timeout=30)
        if r.status_code == 502:
            pytest.skip(f"Razorpay unreachable: {r.text}")
        assert r.status_code == 200, r.text
        o = r.json()
        assert o["amount"] == 35050 and o["order_id"].startswith("order_")
        p = db.payments.find_one({"razorpay_order_id": o["order_id"]}, {"_id": 0})
        assert p["kind"] == "bundle" and sorted(p["invoice_ids"]) == sorted(i["id"] for i in invs)
        assert p["amount"] == pytest.approx(350.5) and p["status"] == "created"

    def test_verify_marks_all_paid(self, test_cust):
        cid, tok, invs = test_cust
        oid, pid = f"order_TEST{uuid.uuid4().hex[:10]}", f"pay_TEST{uuid.uuid4().hex[:10]}"
        ids = [i["id"] for i in invs]
        db.payments.insert_one({"id": f"TEST_{oid}", "tenant_id": TID, "invoice_id": ids[0], "invoice_ids": ids,
                                "invoice_no": "BUNDLE", "customer_id": cid, "razorpay_order_id": oid, "amount": 350.5,
                                "status": "created", "kind": "bundle", "events": []})
        bad = requests.post(f"{API}/payments/razorpay/public-verify",
                            json={"razorpay_order_id": oid, "razorpay_payment_id": pid, "razorpay_signature": "deadbeef"})
        assert bad.status_code == 400
        sig = hmac.new(os.environ["RAZORPAY_KEY_SECRET"].encode(), f"{oid}|{pid}".encode(), hashlib.sha256).hexdigest()
        r = requests.post(f"{API}/payments/razorpay/public-verify",
                          json={"razorpay_order_id": oid, "razorpay_payment_id": pid, "razorpay_signature": sig})
        assert r.status_code == 200, r.text
        pid_ok = []
        exp = {ids[0]: 60.0, ids[1]: 250.5, ids[2]: 40.0}
        for iid, amt in exp.items():
            inv = db.invoices.find_one({"id": iid}, {"_id": 0})
            assert inv["payment_status"] == "paid" and inv["balance_due"] == 0.0
            pid_ok.append(inv.get("razorpay_payment_id") == pid)
            tx = list(db.transactions.find({"invoice_id": iid}, {"_id": 0}))
            assert len(tx) == 1 and tx[0]["amount"] == pytest.approx(amt), tx
        # idempotent replay
        r2 = requests.post(f"{API}/payments/razorpay/public-verify",
                           json={"razorpay_order_id": oid, "razorpay_payment_id": pid, "razorpay_signature": sig})
        assert r2.status_code == 200 and r2.json().get("already_captured")
        assert db.transactions.count_documents({"invoice_id": {"$in": ids}}) == 3
        # page now shows no bills; order creation refused
        d = requests.get(f"{API}/public/pay-all/{tok}").json()
        assert d["bills"] == [] and d["total_due"] == 0
        assert requests.post(f"{API}/payments/razorpay/public-pay-all-order", json={"token": tok}).status_code == 400
        assert all(pid_ok), "BUG: public_verify passes stale pay dict -> invoice/transaction razorpay_payment_id is None"
