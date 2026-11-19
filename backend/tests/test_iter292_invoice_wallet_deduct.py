# Iter 292 — Invoice Manual Verify: pay from customer wallet (partial/full), reverse, e-bill/PDF/customer app reflection
import io
import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
BASE_URL = open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0].rstrip("/")
API = f"{BASE_URL}/api"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TID = "tenant_rescigo_default"
SECRET = os.environ["JWT_SECRET"]


def _tok(email):
    u = db.users.find_one({"email": email}, {"_id": 0, "password_hash": 0})
    return jwt.encode({"sub": u["id"], "email": u["email"], "role": u["role"], "tenant_id": u["tenant_id"],
                       "type": "access", "exp": datetime.now(timezone.utc) + timedelta(hours=2)}, SECRET, algorithm="HS256")


SU = {"Authorization": f"Bearer {_tok('hello.reactdm@gmail.com')}"}
MGR = {"Authorization": f"Bearer {_tok('manager@rescigo.health')}"}
SFX = uuid.uuid4().hex[:6].upper()
CID = f"TEST_wal_{SFX}"
PHONE = "98" + str(uuid.uuid4().int)[:8]
CUST_TOK = jwt.encode({"sub": CID, "phone": PHONE, "tenant_id": TID, "type": "customer",
                       "exp": datetime.now(timezone.utc) + timedelta(days=1)}, SECRET, algorithm="HS256")
CH = {"Authorization": f"Bearer {CUST_TOK}"}
INV = {}


def _mk_inv(key, total, **kw):
    iid = f"TEST_inv_{key}_{SFX}"
    doc = {"id": iid, "tenant_id": TID, "invoice_no": f"TEST-WAL-{key}-{SFX}", "customer_id": CID,
           "customer": {"id": CID, "name": f"TEST_Wallet {SFX}", "phone": PHONE},
           "items": [{"description": "TEST service", "quantity": 1, "unit": "nos", "rate": total, "amount": total}],
           "subtotal": total, "gst_rate": 0, "gst_amount": 0, "total": total, "date": "2026-01-10",
           "status": "issued", "payment_status": "unpaid", "created_at": datetime.now(timezone.utc).isoformat()}
    doc.update(kw)
    db.invoices.insert_one(doc)
    INV[key] = doc
    return doc


@pytest.fixture(scope="module", autouse=True)
def seed():
    db.customers.insert_one({"id": CID, "tenant_id": TID, "name": f"TEST_Wallet {SFX}", "phone": PHONE,
                             "status": "approved", "wallet_balance": 100.5,
                             "created_at": datetime.now(timezone.utc).isoformat()})
    _mk_inv("A", 150.75)
    _mk_inv("B", 30.0)
    _mk_inv("D", 50.0, status="draft", payment_status="draft")
    _mk_inv("W", 50.0, customer_id=None)
    yield
    ids = [d["id"] for d in INV.values()]
    db.invoices.delete_many({"id": {"$in": ids}, "tenant_id": TID})
    db.transactions.delete_many({"invoice_id": {"$in": ids}, "tenant_id": TID})
    db.customer_wallet_txns.delete_many({"customer_id": CID, "tenant_id": TID})
    db.customer_popups.delete_many({"customer_id": CID, "tenant_id": TID})
    db.customers.delete_one({"id": CID, "tenant_id": TID})


def bal():
    return requests.get(f"{API}/crm/customers/{CID}/wallet", headers=SU, timeout=30).json()["balance"]


def deduct(key, amount, h=SU):
    return requests.post(f"{API}/finance/invoices/{INV[key]['id']}/wallet-deduct", json={"amount": amount, "notes": "TEST"},
                         headers=h, timeout=30)


def info(key):
    r = requests.get(f"{API}/finance/invoices/{INV[key]['id']}/wallet-info", headers=SU, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


def test_01_wallet_info():
    d = info("A")
    assert d["has_customer"] is True and d["balance"] == 100.5 and d["due"] == 150.75 and d["deductions"] == []


def test_02_validation_errors():
    assert deduct("A", 200).status_code == 400            # > due
    r = deduct("A", 120)                                   # <= due but > balance
    assert r.status_code == 400 and "insufficient" in r.json()["detail"].lower()
    assert deduct("D", 10).status_code == 400              # draft
    assert deduct("W", 10).status_code == 400              # walk-in
    assert deduct("A", 0).status_code == 422
    assert bal() == 100.5


def test_03_partial_deduct_and_reflection():
    r = deduct("A", 60.25, h=MGR)  # manager may deduct
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["paid"] is False and d["balance_due"] == 90.5 and d["wallet_balance"] == 40.25
    assert d["email"] == "no email"
    assert bal() == 40.25
    me = requests.get(f"{API}/me/wallet", headers=CH, timeout=30)
    assert me.status_code == 200 and me.json()["balance"] == 40.25, me.text
    t = db.customer_wallet_txns.find_one({"customer_id": CID, "source": "invoice_staff_deduct"}, {"_id": 0})
    assert t["kind"] == "debit_service" and t["amount"] == -60.25
    inv = db.invoices.find_one({"id": INV["A"]["id"]}, {"_id": 0})
    assert inv["payment_status"] == "unpaid" and inv["balance_due"] == 90.5 and inv["wallet_paid_amount"] == 60.25
    i = info("A")
    assert i["due"] == 90.5 and len(i["deductions"]) == 1
    INV["A"]["wtid"] = i["deductions"][0]["wallet_txn_id"]


def test_04_customer_popup_and_invoices():
    p = requests.get(f"{API}/me/popups", headers=CH, timeout=30).json()["popups"]
    w = [x for x in p if x["kind"] == "wallet_debit"]
    assert w and w[0]["title"] == "Paid from wallet" and w[0]["balance_due"] == 90.5 and w[0]["amount"] == 60.25
    invs = requests.get(f"{API}/me/invoices", headers=CH, timeout=30).json()
    a = next(x for x in invs if x["id"] == INV["A"]["id"])
    assert a["wallet_paid_amount"] == 60.25 and a["balance_due"] == 90.5


def test_05_ebill_and_pdf():
    no = INV["A"]["invoice_no"]
    e = requests.get(f"{API}/ebill/{no}", timeout=30)
    assert e.status_code == 200 and e.json()["wallet_paid_amount"] == 60.25 and e.json()["balance_due"] == 90.5
    import pypdf
    for url, h in [(f"{API}/finance/invoices/{INV['A']['id']}/pdf", SU), (f"{API}/ebill/{no}/pdf", {})]:
        r = requests.get(url, headers=h, timeout=60)
        assert r.status_code == 200, (url, r.status_code)
        txt = "".join(pg.extract_text() or "" for pg in pypdf.PdfReader(io.BytesIO(r.content)).pages)
        assert "Paid from wallet" in txt and "BALANCE DUE" in txt, (url, txt[-600:])


def test_06_reverse_manager_forbidden():
    r = requests.post(f"{API}/finance/invoices/{INV['A']['id']}/wallet-deductions/{INV['A']['wtid']}/reverse",
                      headers=MGR, timeout=30)
    assert r.status_code == 403


def test_07_reverse_superadmin():
    url = f"{API}/finance/invoices/{INV['A']['id']}/wallet-deductions/{INV['A']['wtid']}/reverse"
    r = requests.post(url, headers=SU, timeout=30)
    assert r.status_code == 200, r.text
    assert r.json()["balance_due"] == 150.75 and r.json()["wallet_balance"] == 100.5
    assert bal() == 100.5
    inv = db.invoices.find_one({"id": INV["A"]["id"]}, {"_id": 0})
    assert inv["wallet_paid_amount"] == 0 and inv["balance_due"] == 150.75 and inv["payment_status"] == "unpaid"
    assert db.transactions.find_one({"invoice_id": INV["A"]["id"], "method": "wallet"})["status"] == "reversed"
    assert requests.post(url, headers=SU, timeout=30).status_code == 404


def test_08_full_pay_then_reverse():
    r = deduct("B", 30)
    assert r.status_code == 200 and r.json()["paid"] is True and r.json()["balance_due"] == 0
    assert bal() == 70.5
    inv = db.invoices.find_one({"id": INV["B"]["id"]}, {"_id": 0})
    assert inv["payment_status"] == "paid" and inv["payment_method"] == "wallet"
    assert deduct("B", 1).status_code == 400     # already paid
    e = requests.get(f"{API}/ebill/{INV['B']['invoice_no']}", timeout=30).json()
    assert e["payment_status"] == "paid" and e["balance_due"] == 0
    wtid = info("B")["deductions"][0]["wallet_txn_id"]
    r = requests.post(f"{API}/finance/invoices/{INV['B']['id']}/wallet-deductions/{wtid}/reverse", headers=SU, timeout=30)
    assert r.status_code == 200 and r.json()["balance_due"] == 30
    inv = db.invoices.find_one({"id": INV["B"]["id"]}, {"_id": 0})
    assert inv["payment_status"] == "unpaid" and "paid_at" not in inv and "payment_method" not in inv
    assert bal() == 100.5


def test_09_partial_then_cash_remainder():
    assert deduct("A", 50).status_code == 200
    r = requests.post(f"{API}/finance/invoices/{INV['A']['id']}/manual-payment",
                      json={"method": "cash", "txn_date": "2026-01-10", "notes": "TEST"}, headers=SU, timeout=30)
    assert r.status_code == 200, r.text
    t = db.transactions.find_one({"id": r.json()["txn_id"]}, {"_id": 0})
    assert t["amount"] == 100.75
    inv = db.invoices.find_one({"id": INV["A"]["id"]}, {"_id": 0})
    assert inv["payment_status"] == "paid"
    e = requests.get(f"{API}/ebill/{INV['A']['invoice_no']}", timeout=30).json()
    print("ebill after cash remainder balance_due =", e["balance_due"])
    wtid = info("A")["deductions"][-1]["wallet_txn_id"]
    r = requests.post(f"{API}/finance/invoices/{INV['A']['id']}/wallet-deductions/{wtid}/reverse", headers=SU, timeout=30)
    assert r.status_code == 400  # settled by another payment


def test_10_paid_invoice_stale_balance_due():
    """After cash settles the remainder, invoice.balance_due should be 0 (consumers reading raw balance_due)."""
    inv = db.invoices.find_one({"id": INV["A"]["id"]}, {"_id": 0})
    assert inv["balance_due"] == 0, f"balance_due left at {inv['balance_due']} on a paid invoice"
