"""Iter 253 · Auto health-booking payments, SR revenue summary, payment exports."""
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
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))


def _admin():
    tok = jwt.encode({"sub": SUPER, "email": "x@x", "role": "superadmin", "tenant_id": TENANT,
                      "type": "access", "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1)},
                     JWT_SECRET, algorithm="HS256")
    return {"Authorization": f"Bearer {tok}"}


def _customer(cid):
    tok = jwt.encode({"sub": cid, "role": "customer", "tenant_id": TENANT, "type": "customer",
                      "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1)},
                     JWT_SECRET, algorithm="HS256")
    return {"Authorization": f"Bearer {tok}"}


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _seed(balance=2000, amount=800):
    cid = "TEST_iter253_c_" + uuid.uuid4().hex[:6]
    bid = "TEST_iter253_b_" + uuid.uuid4().hex[:6]
    DB.customers.insert_one({"id": cid, "tenant_id": TENANT, "name": "T253", "phone": "9" + uuid.uuid4().hex[:9],
                             "wallet_balance": balance, "status": "active", "phone_verified": True})
    DB.health_bookings.insert_one({"id": bid, "no": bid, "tenant_id": TENANT, "customer_id": cid,
                                   "type": "doctor", "status": "requested", "amount": amount,
                                   "details": {}, "timeline": [], "created_at": _now()})
    return cid, bid


def _cleanup(cid, bid):
    DB.customers.delete_one({"id": cid})
    DB.health_bookings.delete_one({"id": bid})
    DB.customer_wallet_txns.delete_many({"customer_id": cid})


def _cust_hdrs(cid):
    h = _customer(cid)
    r = httpx.get(f"{BASE}/me/health/bookings", headers=h, timeout=10)
    assert r.status_code == 200, f"customer token rejected: {r.status_code} {r.text}"
    return h


def test_wallet_pay_marks_paid_and_cancel_refunds():
    cid, bid = _seed()
    try:
        h = _cust_hdrs(cid)
        r = httpx.post(f"{BASE}/me/health/bookings/{bid}/pay/wallet", headers=h, timeout=10)
        assert r.status_code == 200, r.text
        assert r.json()["payment_status"] == "paid"
        assert DB.customers.find_one({"id": cid})["wallet_balance"] == 1200
        b = DB.health_bookings.find_one({"id": bid})
        assert b["payment_status"] == "paid" and b["payment"]["source"] == "wallet"
        assert b["payment"]["payment_id"] == r.json()["payment_id"] and b["payment"]["prepaid"] is True
        again = httpx.post(f"{BASE}/me/health/bookings/{bid}/pay/wallet", headers=h, timeout=10)
        assert again.json().get("already_paid") is True
        assert DB.customers.find_one({"id": cid})["wallet_balance"] == 1200
        adm = httpx.get(f"{BASE}/health-services/bookings?q={bid}", headers=_admin()).json()
        assert adm["bookings"][0]["payment_summary"]["state"] == "paid"
        c = httpx.post(f"{BASE}/me/health/bookings/{bid}/cancel", headers=h, timeout=10)
        assert c.status_code == 200 and c.json()["refunded"] is True
        assert DB.customers.find_one({"id": cid})["wallet_balance"] == 2000
        assert DB.health_bookings.find_one({"id": bid})["payment_status"] == "refunded"
        adm = httpx.get(f"{BASE}/health-services/bookings?q={bid}", headers=_admin()).json()
        assert adm["bookings"][0]["payment_summary"]["state"] == "refunded"
    finally:
        _cleanup(cid, bid)


def test_wallet_insufficient_balance():
    cid, bid = _seed(balance=100)
    try:
        r = httpx.post(f"{BASE}/me/health/bookings/{bid}/pay/wallet", headers=_cust_hdrs(cid), timeout=10)
        assert r.status_code == 400
        assert DB.health_bookings.find_one({"id": bid}).get("payment_status") != "paid"
    finally:
        _cleanup(cid, bid)


def test_razorpay_verify_rejects_bad_signature_and_wrong_order():
    cid, bid = _seed()
    try:
        h = _cust_hdrs(cid)
        DB.health_bookings.update_one({"id": bid}, {"$set": {"razorpay_order_id": "order_TEST253",
                                                            "razorpay_order_amount_paise": 80000}})
        bad = {"razorpay_order_id": "order_TEST253", "razorpay_payment_id": "pay_x", "razorpay_signature": "nope"}
        assert httpx.post(f"{BASE}/me/health/bookings/{bid}/pay/razorpay-verify", headers=h, json=bad).status_code == 400
        bad["razorpay_order_id"] = "order_OTHER"
        assert httpx.post(f"{BASE}/me/health/bookings/{bid}/pay/razorpay-verify", headers=h, json=bad).status_code == 400
        assert DB.health_bookings.find_one({"id": bid}).get("payment_status") != "paid"
    finally:
        _cleanup(cid, bid)


def test_other_customer_cannot_pay():
    cid, bid = _seed()
    cid2, bid2 = _seed()
    try:
        r = httpx.post(f"{BASE}/me/health/bookings/{bid}/pay/wallet", headers=_cust_hdrs(cid2), timeout=10)
        assert r.status_code == 404
    finally:
        _cleanup(cid, bid)
        _cleanup(cid2, bid2)


def test_revenue_summary_and_export():
    sid = "TEST_iter253_sr_" + uuid.uuid4().hex[:6]
    today = datetime.datetime.now(IST).date().isoformat()
    DB.service_requests.insert_one({"id": sid, "tenant_id": TENANT, "request_no": sid, "status": "NEW",
                                    "priority": "NORMAL", "created_at": _now(), "paid_upfront": True,
                                    "paid_at": _now(), "payment_status": "paid",
                                    "payment_source": "pay_and_book_razorpay",
                                    "razorpay_payment_id": "pay_T253", "razorpay_order_amount_paise": 12345})
    try:
        base = httpx.get(f"{BASE}/service-requests-stats/payments?period=today", headers=_admin(), timeout=60).json()
        assert base["from_date"] == today and base["prepaid"]["count"] >= 1 and base["prepaid"]["amount"] >= 123.45
        for p in ("week", "month"):
            j = httpx.get(f"{BASE}/service-requests-stats/payments?period={p}", headers=_admin(), timeout=60).json()
            assert j["prepaid"]["count"] >= base["prepaid"]["count"]
        assert httpx.get(f"{BASE}/service-requests-stats/payments?period=year", headers=_admin()).status_code == 422
        r = httpx.get(f"{BASE}/service-requests-export/payments.csv?from_date={today}&to_date={today}",
                      headers=_admin(), timeout=60)
        assert r.status_code == 200 and "text/csv" in r.headers["content-type"]
        assert "attachment" in r.headers["content-disposition"]
        assert "SR No" in r.text and sid in r.text and "pay_T253" in r.text and "razorpay" in r.text
        assert httpx.get(f"{BASE}/service-requests-export/payments.csv?from_date=2026-02-01&to_date=2026-01-01",
                         headers=_admin()).status_code == 400
        assert httpx.get(f"{BASE}/service-requests-export/payments.csv").status_code in (401, 403)
    finally:
        DB.service_requests.delete_one({"id": sid})


def test_health_exports():
    for path, col in (("hsr", "HSR No"), ("bookings", "Booking No")):
        r = httpx.get(f"{BASE}/health-services/{path}/export.csv", headers=_admin(), timeout=30)
        assert r.status_code == 200 and col in r.text
