"""Iter 254 · Finance → Invoice Analytics."""
import os, datetime, uuid, jwt, httpx
from pymongo import MongoClient

API = os.environ.get("BACKEND_URL") or "http://localhost:8001"
B = f"{API}/api/finance/invoice-analytics"
TENANT = "tenant_rescigo_default"
JWT_SECRET = os.environ.get("JWT_SECRET") or (
    "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"
)
SUPER = "ae261b3a-cbc7-4e5b-aee9-cb953598d3e2"
DB = MongoClient("mongodb://localhost:27017")["test_database"]
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))


def _h(role="superadmin"):
    tok = jwt.encode({"sub": SUPER, "email": "x@x", "role": role, "tenant_id": TENANT, "type": "access",
                      "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1)}, JWT_SECRET, algorithm="HS256")
    return {"Authorization": f"Bearer {tok}"}


TODAY = datetime.datetime.now(IST).date()
P = f"from_date={TODAY.isoformat()}&to_date={TODAY.isoformat()}"


def _seed():
    tag = uuid.uuid4().hex[:6]
    cid, sid, iid, iid2 = (f"TEST_iter254_{x}_{tag}" for x in "csiu")
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    DB.customers.insert_one({"id": cid, "tenant_id": TENANT, "name": f"IA254 {tag}", "phone": "8" + tag + "123",
                             "customer_code": f"IA{tag}", "wallet_balance": 50})
    DB.service_requests.insert_one({"id": sid, "tenant_id": TENANT, "request_no": sid, "customer_id": cid,
                                    "status": "COMPLETED", "service_category": "IA254CAT", "created_at": now,
                                    "completed_at": now, "priority": "NORMAL"})
    DB.invoices.insert_many([
        {"id": iid, "tenant_id": TENANT, "invoice_no": iid, "customer_id": cid, "service_request_id": sid,
         "date": TODAY.isoformat(), "total": 1000, "payment_status": "paid", "status": "issued", "paid_at": now,
         "payment_method": "razorpay", "razorpay_payment_id": "pay_IA254"},
        {"id": iid2, "tenant_id": TENANT, "invoice_no": iid2, "customer_id": cid,
         "date": TODAY.isoformat(), "total": 400, "payment_status": "unpaid", "status": "issued"}])
    return cid, sid, iid, iid2, tag


def _clean(cid, sid, iid, iid2):
    DB.customers.delete_one({"id": cid})
    DB.service_requests.delete_one({"id": sid})
    DB.invoices.delete_many({"id": {"$in": [iid, iid2]}})


def test_overview_customers_statement_and_exports():
    cid, sid, iid, iid2, tag = _seed()
    try:
        base = httpx.get(f"{B}/overview?{P}&group=day", headers=_h(), timeout=60).json()
        t = base["totals"]
        assert t["sr_created"] >= 1 and t["sr_completed"] >= 1 and t["inv_generated"] >= 2
        assert t["collected"] >= 1000 and t["outstanding"] >= 400 and "previous" in base
        assert len(base["periods"]) == 1 and "IA254CAT" in base["categories"]
        assert any(s["source"] == "razorpay" for s in base["source_split"])
        # category filter isolates our seeded SR + linked invoice
        cat = httpx.get(f"{B}/overview?{P}&category=IA254CAT", headers=_h(), timeout=60).json()["totals"]
        assert cat["sr_created"] == 1 and cat["inv_generated"] == 1 and cat["collected"] == 1000
        # customer search + pay_state filter
        q = httpx.get(f"{B}/overview?{P}&q=IA{tag}&pay_state=unpaid", headers=_h(), timeout=60).json()["totals"]
        assert q["inv_generated"] == 1 and q["outstanding"] == 400 and q["collected"] == 0
        m = httpx.get(f"{B}/overview?from_date={TODAY.replace(day=1)}&to_date={TODAY}&group=week", headers=_h(), timeout=60).json()
        assert all(p["period"] <= TODAY.isoformat() for p in m["periods"])
        cu = httpx.get(f"{B}/customers?{P}&q=IA{tag}", headers=_h(), timeout=60).json()
        row = next(r for r in cu["customers"] if r["customer_id"] == cid)
        assert row["inv_generated"] == 2 and row["inv_paid"] == 1 and row["due"] == 400 and row["paid"] == 1000
        assert cu["split"]["with_dues"] >= 1 and sum(a["amount"] for a in cu["ageing"]) >= 400
        assert cu["leaderboards"]["due"][0]["customer_id"] == cid
        st = httpx.get(f"{B}/customers/{cid}/statement", headers=_h(), timeout=60).json()
        assert st["lifetime"] == {"billed": 1400.0, "paid": 1000.0, "due": 400.0}
        assert st["customer"]["wallet_balance"] == 50 and len(st["invoices"]) == 2 and len(st["service_requests"]) == 1
        assert st["payments"][0]["payment_id"] == "pay_IA254"
        for k in ("periods", "customers", "srs", "invoices", "payments", "health"):
            r = httpx.get(f"{B}/export/{k}.csv?{P}&q=IA{tag}", headers=_h(), timeout=60)
            assert r.status_code == 200 and "text/csv" in r.headers["content-type"], k
        assert iid in httpx.get(f"{B}/export/invoices.csv?{P}", headers=_h(), timeout=60).text
        assert "pay_IA254" in httpx.get(f"{B}/export/payments.csv?{P}", headers=_h(), timeout=60).text
    finally:
        _clean(cid, sid, iid, iid2)


def test_validation_and_auth():
    assert httpx.get(f"{B}/overview?from_date=2026-02-01&to_date=2026-01-01", headers=_h()).status_code == 400
    assert httpx.get(f"{B}/overview?from_date=bad&to_date=2026-01-01", headers=_h()).status_code == 400
    assert httpx.get(f"{B}/overview?{P}&group=year", headers=_h()).status_code == 422
    assert httpx.get(f"{B}/overview?{P}").status_code in (401, 403)
    assert httpx.get(f"{B}/customers/nope/statement", headers=_h()).status_code == 404
    assert httpx.get(f"{B}/export/bogus.csv?{P}", headers=_h()).status_code == 422
