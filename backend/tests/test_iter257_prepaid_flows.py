"""Iter 257 · Extra coverage: finalize/approve, pay flows balance, dues, ebill."""
import os, datetime, uuid, jwt, httpx
from pymongo import MongoClient

API = os.environ.get("BACKEND_URL") or "http://localhost:8001"
BASE = f"{API}/api"
TENANT = "tenant_rescigo_default"
JWT_SECRET = os.environ.get("JWT_SECRET") or (
    "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"
)
SUPER = "ae261b3a-cbc7-4e5b-aee9-cb953598d3e2"
DB = MongoClient("mongodb://localhost:27017")["test_database"]


def _h():
    tok = jwt.encode({"sub": SUPER, "email": "x@x", "role": "superadmin", "tenant_id": TENANT,
                      "type": "access", "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1)},
                     JWT_SECRET, algorithm="HS256")
    return {"Authorization": f"Bearer {tok}"}


def _seed(prepaid_paise, invoice_total):
    tag = uuid.uuid4().hex[:6]
    cid, sid, iid = f"TEST_i257f_c_{tag}", f"TEST_i257f_s_{tag}", f"TEST_i257f_i_{tag}"
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    DB.customers.insert_one({"id": cid, "tenant_id": TENANT, "name": f"I257F {tag}",
                             "phone": "5" + tag + "444", "status": "active"})
    DB.service_requests.insert_one({"id": sid, "tenant_id": TENANT, "request_no": sid, "customer_id": cid,
                                    "status": "COMPLETED", "priority": "NORMAL", "created_at": now,
                                    "paid_upfront": True, "payment_status": "paid", "paid_at": now,
                                    "payment_source": "pay_and_book_razorpay",
                                    "razorpay_payment_id": f"pay_I257F{tag}",
                                    "razorpay_order_amount_paise": prepaid_paise})
    DB.invoices.insert_one({
        "id": iid, "tenant_id": TENANT, "customer_id": cid, "invoice_no": f"TEST-{tag}",
        "service_request_id": sid, "status": "draft", "payment_status": "draft",
        "subtotal": invoice_total, "total": invoice_total, "tax_total": 0,
        "items": [{"label": "Service", "qty": 1, "rate": invoice_total, "amount": invoice_total}],
        "created_at": now, "updated_at": now,
    })
    return cid, sid, iid


def _clean(cid, sid, iid):
    DB.customers.delete_one({"id": cid})
    DB.service_requests.delete_one({"id": sid})
    DB.invoices.delete_one({"id": iid})


def test_finalize_partial_prepaid_leaves_unpaid_with_balance():
    # prepaid ₹50 (5000 paise), invoice ₹200 → balance 150, unpaid
    cid, sid, iid = _seed(5000, 200)
    try:
        r = httpx.post(f"{BASE}/finance/draft-invoices/{iid}/finalize",
                       headers=_h(), timeout=30, json={"notes": "test"})
        assert r.status_code == 200, r.text
        inv = DB.invoices.find_one({"id": iid}, {"_id": 0})
        assert inv["payment_status"] == "unpaid", inv.get("payment_status")
        assert abs(inv["balance_due"] - 150.0) < 0.01, inv.get("balance_due")
        assert inv["prepaid_amount"] == 50
    finally:
        _clean(cid, sid, iid)


def test_finalize_fully_prepaid_marks_paid():
    cid, sid, iid = _seed(50000, 200)  # prepaid ₹500 covers ₹200
    try:
        r = httpx.post(f"{BASE}/finance/draft-invoices/{iid}/finalize",
                       headers=_h(), timeout=30, json={})
        assert r.status_code == 200, r.text
        inv = DB.invoices.find_one({"id": iid}, {"_id": 0})
        assert inv["payment_status"] == "paid"
        assert inv["balance_due"] == 0
        assert inv.get("payment_method") == "prepaid"
    finally:
        _clean(cid, sid, iid)


def test_dues_uses_balance_due():
    cid, sid, iid = _seed(5000, 200)
    try:
        httpx.post(f"{BASE}/finance/draft-invoices/{iid}/finalize", headers=_h(),
                   timeout=30, json={})
        r = httpx.get(f"{BASE}/finance/dues", headers=_h(), params={"customer_id": cid},
                      timeout=30)
        assert r.status_code == 200
        data = r.json()
        rows = data if isinstance(data, list) else (data.get("rows") or data.get("items") or [])
        found = next((row for row in rows if row.get("customer_id") == cid), None)
        assert found is not None, f"customer {cid} not in dues: {rows}"
        assert abs(float(found.get("outstanding", 0)) - 150.0) < 0.01, found
    finally:
        _clean(cid, sid, iid)


def test_public_ebill_exposes_prepaid_and_balance():
    cid, sid, iid = _seed(5000, 200)
    try:
        httpx.post(f"{BASE}/finance/draft-invoices/{iid}/finalize", headers=_h(),
                   timeout=30, json={})
        inv = DB.invoices.find_one({"id": iid}, {"_id": 0})
        no = inv["invoice_no"]
        r = httpx.get(f"{BASE}/ebill/{no}", timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d.get("prepaid_amount") == 50
        assert abs(float(d.get("balance_due") or 0) - 150.0) < 0.01
        assert d.get("prepaid_payment_id", "").startswith("pay_I257F")
    finally:
        _clean(cid, sid, iid)


def test_razorpay_order_uses_balance():
    cid, sid, iid = _seed(5000, 200)
    try:
        httpx.post(f"{BASE}/finance/draft-invoices/{iid}/finalize", headers=_h(),
                   timeout=30, json={})
        r = httpx.post(f"{BASE}/payments/razorpay/order", headers=_h(), timeout=30,
                       json={"invoice_id": iid})
        # Order creation may fail (live keys), but validate amount in response/error context
        if r.status_code == 200:
            d = r.json()
            amt_paise = d.get("amount") or d.get("order", {}).get("amount")
            if amt_paise:
                assert int(amt_paise) == 15000, d  # 150 INR = 15000 paise
        else:
            # Accept 502/500 from razorpay but not 400 "no payable amount"
            assert "no payable" not in r.text.lower(), r.text
    finally:
        _clean(cid, sid, iid)
