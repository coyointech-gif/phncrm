"""Iter 252 · Payment visibility on SR / HSR / health-booking lists."""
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


def _hdrs():
    tok = jwt.encode({"sub": SUPER, "email": "x@x", "role": "superadmin",
                      "tenant_id": TENANT, "type": "access",
                      "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1)},
                     JWT_SECRET, algorithm="HS256")
    return {"Authorization": f"Bearer {tok}"}


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def test_sr_list_has_payment_and_filters():
    sid = "TEST_iter252_" + uuid.uuid4().hex[:8]
    DB.service_requests.insert_one({
        "id": sid, "tenant_id": TENANT, "request_no": sid, "status": "NEW",
        "priority": "NORMAL", "created_at": _now(), "paid_upfront": True,
        "payment_status": "paid", "paid_at": _now(), "payment_source": "pay_and_book_razorpay",
        "razorpay_payment_id": "pay_TEST252", "razorpay_order_amount_paise": 45000,
    })
    try:
        rows = httpx.get(f"{BASE}/service-requests", headers=_hdrs(), timeout=60).json()
        assert all("payment" in r for r in rows)
        mine = next(r for r in rows if r["id"] == sid)
        p = mine["payment"]
        assert p["state"] == "prepaid" and p["amount"] == 450 and p["source"] == "razorpay"
        assert p["payment_id"] == "pay_TEST252" and p["paid_at"] and mine["prepaid"] is True
        pre = httpx.get(f"{BASE}/service-requests?payment=prepaid", headers=_hdrs(), timeout=60).json()
        assert sid in [r["id"] for r in pre] and all(r["payment"]["state"] == "prepaid" for r in pre)
        paid = httpx.get(f"{BASE}/service-requests?payment=paid", headers=_hdrs(), timeout=60).json()
        assert sid in [r["id"] for r in paid]
        unpaid = httpx.get(f"{BASE}/service-requests?payment=unpaid", headers=_hdrs(), timeout=60).json()
        assert sid not in [r["id"] for r in unpaid]
        assert httpx.get(f"{BASE}/service-requests?payment=bogus", headers=_hdrs()).status_code == 422
    finally:
        DB.service_requests.delete_one({"id": sid})


def test_sr_wallet_invoice_payment_source():
    rows = httpx.get(f"{BASE}/service-requests?payment=paid", headers=_hdrs(), timeout=60).json()
    for r in rows:
        assert r["payment"]["source"] in ("wallet", "razorpay", "upi", "cash", "card", "manual", "bank_transfer", None)


def test_daily_list_rows_have_payment():
    d = httpx.get(f"{BASE}/daily-service-requests", headers=_hdrs(), timeout=30).json()
    for z in d["zones"]:
        for r in z["rows"]:
            assert "payment" in r


def test_hsr_record_payment():
    hid = "TEST_iter252_" + uuid.uuid4().hex[:8]
    DB.health_service_requests.insert_one({"id": hid, "hsr_no": hid, "tenant_id": TENANT,
                                           "status": "new", "created_at": _now()})
    try:
        r = httpx.get(f"{BASE}/health-services/hsr?q={hid}", headers=_hdrs()).json()
        assert r["hsrs"][0]["payment_summary"]["state"] == "unpaid"
        body = {"amount": 750, "source": "upi", "payment_id": "UPI123", "prepaid": True}
        r = httpx.post(f"{BASE}/health-services/hsr/{hid}/payment", headers=_hdrs(), json=body)
        assert r.status_code == 200, r.text
        assert r.json()["state"] == "paid" and r.json()["amount"] == 750 and r.json()["source"] == "upi"
        assert httpx.post(f"{BASE}/health-services/hsr/{hid}/payment", headers=_hdrs(), json=body).status_code == 409
        row = httpx.get(f"{BASE}/health-services/hsr?q={hid}", headers=_hdrs()).json()["hsrs"][0]
        assert row["payment_summary"]["payment_id"] == "UPI123"
        bad = httpx.post(f"{BASE}/health-services/hsr/{hid}/payment", headers=_hdrs(), json={"amount": 0, "source": "upi"})
        assert bad.status_code == 422
    finally:
        DB.health_service_requests.delete_one({"id": hid})


def test_health_bookings_list_and_payment():
    bid = "TEST_iter252_" + uuid.uuid4().hex[:8]
    DB.health_bookings.insert_one({"id": bid, "no": bid, "tenant_id": TENANT, "type": "lab",
                                   "status": "requested", "amount": 1200, "created_at": _now(),
                                   "details": {"patient_name": "T"}})
    try:
        r = httpx.get(f"{BASE}/health-services/bookings?q={bid}", headers=_hdrs()).json()
        assert r["count"] == 1 and r["bookings"][0]["payment_summary"]["amount"] == 1200
        r = httpx.post(f"{BASE}/health-services/bookings/{bid}/payment", headers=_hdrs(),
                       json={"amount": 1200, "source": "cash"})
        assert r.status_code == 200 and r.json()["state"] == "paid"
        paid = httpx.get(f"{BASE}/health-services/bookings?payment=paid&q={bid}", headers=_hdrs()).json()
        assert paid["count"] == 1
        unpaid = httpx.get(f"{BASE}/health-services/bookings?payment=unpaid&q={bid}", headers=_hdrs()).json()
        assert unpaid["count"] == 0
        assert httpx.get(f"{BASE}/health-services/bookings").status_code in (401, 403)
    finally:
        DB.health_bookings.delete_one({"id": bid})
