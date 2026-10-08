"""Iter 255 · Prepaid SR + manual payments sync into finance ledgers."""
import os, datetime, uuid, jwt, httpx, asyncio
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


LOOP = asyncio.new_event_loop()


def _run(coro):
    return LOOP.run_until_complete(coro)


def test_prepaid_sr_synced_to_transactions_and_payments():
    tag = uuid.uuid4().hex[:6]
    cid, sid, pid = f"TEST_iter255_c_{tag}", f"TEST_iter255_s_{tag}", f"pay_T255{tag}"
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    DB.customers.insert_one({"id": cid, "tenant_id": TENANT, "name": f"P255 {tag}", "phone": "7" + tag + "999"})
    DB.service_requests.insert_one({"id": sid, "tenant_id": TENANT, "request_no": sid, "customer_id": cid,
                                    "status": "NEW", "priority": "NORMAL", "created_at": now, "paid_upfront": True,
                                    "payment_status": "paid", "paid_at": now, "payment_source": "pay_and_book_razorpay",
                                    "razorpay_payment_id": pid, "razorpay_order_id": f"order_T255{tag}",
                                    "razorpay_order_amount_paise": 53000})
    try:
        from prepaid_sync import record_sr_prepaid
        assert _run(record_sr_prepaid(sid)) is True
        assert _run(record_sr_prepaid(sid)) is False  # idempotent
        assert DB.transactions.count_documents({"service_request_id": sid}) == 1
        assert DB.payments.count_documents({"service_request_id": sid}) == 1
        rows = httpx.get(f"{BASE}/finance/transactions?q={pid}", headers=_h(), timeout=30).json()
        row = next(r for r in rows if r.get("service_request_id") == sid)
        assert row["amount"] == 530 and row["customer_name"] == f"P255 {tag}" and row["provider"] == "razorpay"
        pays = httpx.get(f"{BASE}/payments", headers=_h(), timeout=30).json()
        items = pays.get("items", pays) if isinstance(pays, dict) else pays
        assert any(p.get("razorpay_payment_id") == pid for p in items)
        assert DB.service_requests.find_one({"id": sid})["prepaid_amount"] == 530
    finally:
        DB.customers.delete_one({"id": cid})
        DB.service_requests.delete_one({"id": sid})
        DB.transactions.delete_many({"service_request_id": sid})
        DB.payments.delete_many({"service_request_id": sid})


def test_manual_txn_without_customer_resolves_via_invoice():
    tag = uuid.uuid4().hex[:6]
    cid, iid, tid_ = f"TEST_iter255_c2_{tag}", f"TEST_iter255_i_{tag}", f"TEST_iter255_t_{tag}"
    DB.customers.insert_one({"id": cid, "tenant_id": TENANT, "name": f"M255 {tag}", "phone": "6" + tag + "111"})
    DB.invoices.insert_one({"id": iid, "tenant_id": TENANT, "invoice_no": iid, "customer_id": cid, "total": 99})
    DB.transactions.insert_one({"id": tid_, "tenant_id": TENANT, "invoice_id": iid, "invoice_no": iid,
                                "txn_no": f"MAN-{tag}", "amount": 99, "status": "paid", "provider": "manual",
                                "method": "cash", "verified_by_name": "Admin", "created_at": "2026-09-18T10:00:00"})
    try:
        rows = httpx.get(f"{BASE}/finance/transactions?q=MAN-{tag}", headers=_h(), timeout=30).json()
        assert rows and rows[0]["customer_name"] == f"M255 {tag}" and rows[0]["type"] == "payment"
        from prepaid_sync import backfill_all
        _run(backfill_all())
        t = DB.transactions.find_one({"id": tid_})
        assert t["customer_id"] == cid and t["type"] == "payment"
    finally:
        DB.customers.delete_one({"id": cid})
        DB.invoices.delete_one({"id": iid})
        DB.transactions.delete_one({"id": tid_})
