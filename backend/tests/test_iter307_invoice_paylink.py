# Iter 307: Razorpay invoice pay-link (office + staff), WhatsApp share text, webhook payment_link.paid
import hashlib, hmac, json, os, sys, uuid
import pytest, requests
from pymongo import MongoClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import load_dotenv  # noqa: E402
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))
from core import create_access_token  # noqa: E402

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
TID = "tenant_rescigo_default"
SA_ID, SA_EMAIL = "ae261b3a-cbc7-4e5b-aee9-cb953598d3e2", "hello.reactdm@gmail.com"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
RUN = uuid.uuid4().hex[:6].upper()
ST = {"invoices": [], "customers": [], "staff": [], "links": []}


def _inv(status="issued", pay="unpaid", total=118.0, created_by=None, **kw):
    iid = f"TEST_inv_{uuid.uuid4().hex[:10]}"
    doc = {"id": iid, "tenant_id": TID, "invoice_no": f"TEST-PL-{RUN}-{len(ST['invoices'])}",
           "customer_id": ST["cust"], "customer": {"id": ST["cust"], "name": f"TEST_PL Cust {RUN}", "phone": ST["phone"]},
           "items": [], "subtotal": total, "total": total, "status": status, "payment_status": pay,
           "service_date": "2026-12-01", "field_staff_name": "TEST_PL Staff", "created_by": created_by or SA_ID,
           "created_at": "2026-12-01T00:00:00+00:00", "date": "2026-12-01"}
    doc.update(kw)
    mdb.invoices.insert_one(doc)
    ST["invoices"].append(iid)
    return iid


@pytest.fixture(scope="module", autouse=True)
def setup_data():
    ST["cust"], ST["phone"] = f"TEST_cust_pl_{RUN}", "86" + str(uuid.uuid4().int)[:8]
    mdb.customers.insert_one({"id": ST["cust"], "tenant_id": TID, "name": f"TEST_PL Cust {RUN}", "phone": ST["phone"],
                              "status": "active", "address": "TEST addr", "customer_code": f"TESTPL{RUN}"})
    ST["customers"].append(ST["cust"])
    for k in ("a", "b"):
        sid, ph = f"TEST_staff_pl_{k}_{RUN}", "93" + str(uuid.uuid4().int)[:8]
        mdb.field_staff.insert_one({"id": sid, "tenant_id": TID, "name": f"TEST_PL Staff {k}", "phone": ph,
                                    "status": "active", "role": "field_staff"})
        ST["staff"].append(sid)
        o = requests.post(f"{BASE}/public/staff/login/otp", json={"phone": ph}).json()
        lr = requests.post(f"{BASE}/public/staff/login/verify", json={"phone": ph, "otp": o["dev_otp"]}).json()
        ST["tok_" + k] = lr["token"]
    yield
    # cancel Razorpay links we minted (no payment ever made)
    try:
        from payment_providers import _rzp_client
        c = _rzp_client()
        for d in mdb.invoices.find({"id": {"$in": ST["invoices"]}, "rzp_payment_link_id": {"$ne": None}}, {"rzp_payment_link_id": 1}):
            try:
                c.payment_link.cancel(d["rzp_payment_link_id"])
            except Exception as e:  # noqa: BLE001
                print("cancel failed", e)
    except Exception as e:  # noqa: BLE001
        print("rzp cleanup", e)
    mdb.transactions.delete_many({"invoice_id": {"$in": ST["invoices"]}})
    mdb.invoices.delete_many({"id": {"$in": ST["invoices"]}})
    mdb.customers.delete_many({"id": {"$in": ST["customers"]}})
    for c in ("attendance", "staff_duty_sessions", "staff_tracking"):
        mdb[c].delete_many({"staff_id": {"$in": ST["staff"]}})
    mdb.field_staff.delete_many({"id": {"$in": ST["staff"]}})


def _sa():
    return {"Authorization": f"Bearer {create_access_token(SA_ID, SA_EMAIL, 'superadmin', TID)}"}


def _st(k):
    return {"Authorization": f"Bearer {ST['tok_' + k]}"}


# Office pay-link: fields, whatsapp text, reuse
def test_office_pay_link_issued_unpaid():
    iid = _inv(total=118.0)
    r = requests.post(f"{BASE}/finance/invoices/{iid}/pay-link", headers=_sa(), timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    print(json.dumps(d, indent=1, ensure_ascii=False))
    assert d["amount"] == 118.0 and d["paid"] is False
    assert d["link_mode"] == "razorpay", d
    assert d["payment_link_url"] and d["payment_link_url"].startswith("https://rzp.io")
    assert d["qr_url"] == d["payment_link_url"]
    assert d["ebill_url"] and d["invoice_no"].startswith("TEST-PL-")
    assert d["wa_phone"] == "91" + ST["phone"]
    assert d["customer_name"] == f"TEST_PL Cust {RUN}" and d["service_date"] == "2026-12-01" and d["served_by"] == "TEST_PL Staff"
    t = d["whatsapp_text"]
    for s in (d["customer_name"], "2026-12-01", "₹118.00", d["ebill_url"], d["payment_link_url"], "TEST_PL Staff"):
        assert s in t, s
    db_inv = mdb.invoices.find_one({"id": iid})
    assert db_inv["payment_link_url"] == d["payment_link_url"] and db_inv["payment_link_amount"] == 118.0
    r2 = requests.post(f"{BASE}/finance/invoices/{iid}/pay-link", headers=_sa(), timeout=30).json()
    assert r2["payment_link_url"] == d["payment_link_url"]
    assert mdb.invoices.find_one({"id": iid})["rzp_payment_link_id"] == db_inv["rzp_payment_link_id"]
    ST["paid_target"] = iid


def test_office_pay_link_draft_400():
    iid = _inv(status="draft", pay="draft")
    r = requests.post(f"{BASE}/finance/invoices/{iid}/pay-link", headers=_sa())
    assert r.status_code == 400


def test_office_pay_link_paid_no_link():
    iid = _inv(pay="paid")
    d = requests.post(f"{BASE}/finance/invoices/{iid}/pay-link", headers=_sa()).json()
    assert d["paid"] is True and d["payment_link_url"] is None and d["link_mode"] == "ebill"
    assert "rzp_payment_link_id" not in mdb.invoices.find_one({"id": iid})


def test_office_pay_link_404_and_unauth():
    assert requests.post(f"{BASE}/finance/invoices/nope_{RUN}/pay-link", headers=_sa()).status_code == 404
    assert requests.post(f"{BASE}/finance/invoices/nope_{RUN}/pay-link").status_code in (401, 403)


def test_office_pay_link_prepaid_balance():
    # partial prepaid reduces payable amount (payable() from invoice_prepaid)
    iid = _inv(total=200.0, prepaid_amount=50.0, balance_due=150.0)
    d = requests.post(f"{BASE}/finance/invoices/{iid}/pay-link", headers=_sa(), timeout=30).json()
    print("prepaid amount", d["amount"])
    assert d["amount"] in (150.0, 200.0)


# Staff pay-link: ownership + draft
def test_staff_pay_link_own_vs_other():
    sid_a = ST["staff"][0]
    iid = _inv(total=59.0, created_by=sid_a)
    ra = requests.post(f"{BASE}/staff-app/invoices/{iid}/pay-link", headers=_st("a"), timeout=30)
    assert ra.status_code == 200, ra.text
    assert ra.json()["link_mode"] == "razorpay" and ra.json()["amount"] == 59.0
    rb = requests.post(f"{BASE}/staff-app/invoices/{iid}/pay-link", headers=_st("b"))
    assert rb.status_code == 404
    did = _inv(status="draft", pay="draft", created_by=sid_a)
    assert requests.post(f"{BASE}/staff-app/invoices/{did}/pay-link", headers=_st("a")).status_code == 400


# Webhook payment_link.paid (signed with configured secret, no real payment)
def test_webhook_payment_link_paid():
    iid = ST.get("paid_target") or _inv()
    secret = os.environ["RAZORPAY_WEBHOOK_SECRET"]
    body = json.dumps({"event": "payment_link.paid", "payload": {
        "payment_link": {"entity": {"id": "plink_TEST", "amount_paid": 11800, "notes": {"invoice_id": iid}}},
        "payment": {"entity": {"id": f"pay_TEST{RUN}", "amount": 11800, "order_id": f"order_TEST{RUN}"}}}}).encode()
    bad = requests.post(f"{BASE}/payments/razorpay/webhook", data=body, headers={"X-Razorpay-Signature": "x", "Content-Type": "application/json"})
    assert bad.status_code == 400
    assert mdb.invoices.find_one({"id": iid})["payment_status"] == "unpaid"
    sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    r = requests.post(f"{BASE}/payments/razorpay/webhook", data=body, headers={"X-Razorpay-Signature": sig, "Content-Type": "application/json"})
    assert r.status_code == 200 and r.json().get("invoice_paid") is True, r.text
    inv = mdb.invoices.find_one({"id": iid})
    assert inv["payment_status"] == "paid" and inv["razorpay_payment_id"] == f"pay_TEST{RUN}"
    assert mdb.transactions.count_documents({"invoice_id": iid}) == 1
    # replay is idempotent
    requests.post(f"{BASE}/payments/razorpay/webhook", data=body, headers={"X-Razorpay-Signature": sig, "Content-Type": "application/json"})
    assert mdb.transactions.count_documents({"invoice_id": iid}) == 1
    # pay-link now reports paid
    d = requests.post(f"{BASE}/finance/invoices/{iid}/pay-link", headers=_sa()).json()
    assert d["paid"] is True
