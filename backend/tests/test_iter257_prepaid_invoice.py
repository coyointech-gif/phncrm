"""Iter 257 · Prepaid amount applied on invoices + manual discount (before GST)."""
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
    tok = jwt.encode({"sub": SUPER, "email": "x@x", "role": "superadmin", "tenant_id": TENANT, "type": "access",
                      "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1)}, JWT_SECRET, algorithm="HS256")
    return {"Authorization": f"Bearer {tok}"}


EC = DB.extra_charges.find_one({"tenant_id": TENANT, "amount": {"$gt": 0}}, {"_id": 0, "id": 1, "amount": 1})


def _seed(prepaid_paise):
    tag = uuid.uuid4().hex[:6]
    cid, sid = f"TEST_iter257_c_{tag}", f"TEST_iter257_s_{tag}"
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    DB.customers.insert_one({"id": cid, "tenant_id": TENANT, "name": f"I257 {tag}", "phone": "4" + tag + "333",
                             "status": "active"})
    DB.service_requests.insert_one({"id": sid, "tenant_id": TENANT, "request_no": sid, "customer_id": cid,
                                    "status": "COMPLETED", "priority": "NORMAL", "created_at": now,
                                    "paid_upfront": True, "payment_status": "paid", "paid_at": now,
                                    "payment_source": "pay_and_book_razorpay", "razorpay_payment_id": f"pay_I257{tag}",
                                    "razorpay_order_amount_paise": prepaid_paise})
    return cid, sid


def _clean(cid, sid, iid=None):
    DB.customers.delete_one({"id": cid})
    DB.service_requests.delete_one({"id": sid})
    if iid:
        DB.invoices.delete_one({"id": iid})


def _create(cid, sid, **extra):
    return httpx.post(f"{BASE}/finance/invoices", headers=_h(), timeout=30, json={
        "customer_id": cid, "extra_charge_ids": [EC["id"]], "source_sr_id": sid, **extra})


def test_sr_prepaid_endpoint():
    cid, sid = _seed(38000)
    try:
        p = httpx.get(f"{BASE}/finance/sr-prepaid/{sid}", headers=_h()).json()["prepaid"]
        assert p["amount"] == 380 and p["payment_id"].startswith("pay_I257") and p["source"] == "razorpay"
        assert httpx.get(f"{BASE}/finance/sr-prepaid/nope", headers=_h()).json()["prepaid"] is None
    finally:
        _clean(cid, sid)


def test_prepaid_covers_invoice_marks_paid():
    cid, sid = _seed(10_000_000)
    iid = None
    try:
        r = _create(cid, sid)
        assert r.status_code == 200, r.text
        inv = r.json(); iid = inv["id"]
        assert inv["payment_status"] == "paid" and inv["balance_due"] == 0 and inv["payment_method"] == "prepaid"
        assert inv["prepaid_payment_id"].startswith("pay_I257")
    finally:
        _clean(cid, sid, iid)


def test_partial_prepaid_leaves_balance_and_discount_before_gst():
    cid, sid = _seed(5000)  # ₹50 prepaid
    iid = None
    try:
        base = _create(cid, sid).json()
        DB.invoices.delete_one({"id": base["id"]})
        r = _create(cid, sid, discount_type="percent", discount_value=10, discount_reason="loyal customer")
        assert r.status_code == 200, r.text
        inv = r.json(); iid = inv["id"]
        assert abs(inv["total"] - round(base["total"] * 0.9, 2)) <= 0.02  # 10% off taxable → GST scales too
        assert inv["discount"]["type"] == "percent" and inv["discount"]["reason"] == "loyal customer"
        assert inv["payment_status"] == "unpaid" and inv["prepaid_amount"] == 50
        assert abs(inv["balance_due"] - (inv["total"] - 50)) < 0.01
        assert any(i.get("is_discount") for i in inv["items"])
    finally:
        _clean(cid, sid, iid)


def test_discount_validation():
    cid, sid = _seed(5000)
    try:
        assert _create(cid, sid, discount_type="amount", discount_value=20).status_code == 400
        assert _create(cid, sid, discount_type="percent", discount_value=150, discount_reason="x").status_code == 400
    finally:
        _clean(cid, sid)
        DB.invoices.delete_many({"source_sr_id": sid})


def test_manual_invoice_picks_customer_prepaid_sr_and_apply_to_existing():
    cid, sid = _seed(5000)
    ids = []
    try:
        opts = httpx.get(f"{BASE}/finance/customers/{cid}/prepaid-srs", headers=_h()).json()["items"]
        assert [o["sr_id"] for o in opts] == [sid] and opts[0]["amount"] == 50
        r = httpx.post(f"{BASE}/finance/invoices", headers=_h(), timeout=30,
                       json={"customer_id": cid, "extra_charge_ids": [EC["id"]], "prepaid_sr_id": sid})
        assert r.status_code == 200, r.text
        inv = r.json(); ids.append(inv["id"])
        assert inv["prepaid_amount"] == 50 and inv["prepaid_sr_id"] == sid
        assert abs(inv["balance_due"] - (inv["total"] - 50)) < 0.01
        # prepaid is now used → no longer offered, cannot be applied twice
        assert httpx.get(f"{BASE}/finance/customers/{cid}/prepaid-srs", headers=_h()).json()["items"] == []
        r2 = httpx.post(f"{BASE}/finance/invoices", headers=_h(), timeout=30,
                        json={"customer_id": cid, "extra_charge_ids": [EC["id"]]})
        ids.append(r2.json()["id"])
        assert httpx.post(f"{BASE}/finance/invoices/{ids[1]}/apply-prepaid", headers=_h(),
                          json={"sr_id": sid}).status_code == 400
        # free it up and apply onto the existing invoice instead
        DB.invoices.delete_one({"id": ids[0]})
        a = httpx.post(f"{BASE}/finance/invoices/{ids[1]}/apply-prepaid", headers=_h(), json={"sr_id": sid})
        assert a.status_code == 200 and a.json()["prepaid_amount"] == 50 and a.json()["payment_status"] == "unpaid"
        pdf = httpx.get(f"{BASE}/finance/invoices/{ids[1]}/pdf", headers=_h(), timeout=30)
        assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
        pdf = httpx.get(f"{BASE}/finance/invoices/{ids[1]}/pdf?detailed=1", headers=_h(), timeout=30)
        assert pdf.status_code == 200
    finally:
        _clean(cid, sid)
        DB.invoices.delete_many({"id": {"$in": ids}})
