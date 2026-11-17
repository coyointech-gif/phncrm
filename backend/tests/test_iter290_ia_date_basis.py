# Iter 290 · Invoice Analytics date_basis (invoice vs service) — reconciles with Invoices list summary
import os
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
BASE_URL = open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0].rstrip("/")
API = f"{BASE_URL}/api"
IA = f"{API}/finance/invoice-analytics"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TID = "tenant_rescigo_default"
su = db.users.find_one({"email": "hello.reactdm@gmail.com"}, {"_id": 0, "password_hash": 0})
TOK = jwt.encode({"sub": su["id"], "email": su["email"], "role": su["role"], "tenant_id": su["tenant_id"],
                  "type": "access", "exp": datetime.now(timezone.utc) + timedelta(hours=2)},
                 os.environ["JWT_SECRET"], algorithm="HS256")
H = {"Authorization": f"Bearer {TOK}"}
INV_D, SVC_D = "2026-01-20", "2026-01-12"
TS_SVC = "2026-01-14T20:00:00+00:00"  # = 2026-01-15 01:30 IST (no service_date) -> timezone edge
IDS = ["TEST_ia290_a", "TEST_ia290_b"]


@pytest.fixture(scope="module", autouse=True)
def seed():
    now = datetime.now(timezone.utc).isoformat()
    base = {"tenant_id": TID, "customer_id": "TEST_c290", "customer": {"id": "TEST_c290", "name": "TEST_IA290"},
            "status": "issued", "payment_status": "unpaid", "created_at": now, "items": []}
    db.invoices.insert_many([
        {**base, "id": IDS[0], "invoice_no": "TEST-IA290-A", "total": 1234.5, "balance_due": 1234.5,
         "date": INV_D, "service_date": SVC_D},
        {**base, "id": IDS[1], "invoice_no": "TEST-IA290-B", "total": 777.0, "balance_due": 777.0,
         "date": INV_D, "service_date": "", "service_completed_at": TS_SVC},
    ])
    yield
    db.invoices.delete_many({"id": {"$in": IDS}, "tenant_id": TID})


def ov(d1, d2, basis=None):
    p = {"from_date": d1, "to_date": d2}
    if basis:
        p["date_basis"] = basis
    r = requests.get(f"{IA}/overview", params=p, headers=H, timeout=90)
    assert r.status_code == 200, r.text
    return r.json()["totals"]


def summ(**p):
    r = requests.get(f"{API}/finance/invoices/summary", params=p, headers=H, timeout=60)
    assert r.status_code == 200, r.text
    return r.json()


def test_default_is_invoice():
    assert ov(INV_D, INV_D) == ov(INV_D, INV_D, "invoice")


def test_seed_moves_between_dates():
    inv_on_inv = ov(INV_D, INV_D, "invoice")
    svc_on_inv = ov(INV_D, INV_D, "service")
    inv_on_svc = ov(SVC_D, SVC_D, "invoice")
    svc_on_svc = ov(SVC_D, SVC_D, "service")
    # seeded A counts on INV_D under invoice basis and SVC_D under service basis
    assert svc_on_svc["inv_generated"] >= inv_on_svc["inv_generated"] + 1 or svc_on_svc["inv_generated"] >= 1
    s = summ(service_from=SVC_D, service_to=SVC_D)
    assert s["total"] == svc_on_svc["inv_generated"]
    assert round(s["grand_amount"] if "grand_amount" in s else s.get("total_amount", 0), 2) == round(svc_on_svc["inv_generated_amt"], 2)
    i = summ(date_from=INV_D, date_to=INV_D)
    assert i["total"] == inv_on_inv["inv_generated"]
    assert svc_on_inv["inv_generated"] <= inv_on_inv["inv_generated"] - 1  # A (and B) left INV_D


@pytest.mark.parametrize("day", ["2026-01-14", "2026-01-15"])
def test_service_completed_at_tz_edge(day):
    # B has only service_completed_at 2026-01-14T20:00Z (=15 Jan IST). Both endpoints must agree.
    a = ov(day, day, "service")["inv_generated"]
    s = summ(service_from=day, service_to=day)["total"]
    assert a == s, f"{day}: analytics={a} invoices-list={s}"


@pytest.mark.parametrize("d1,d2", [("2025-11-01", "2025-11-01"), ("2025-11-01", "2025-11-30"),
                                   ("2025-12-01", "2025-12-31"), ("2026-01-01", "2026-01-31")])
@pytest.mark.parametrize("basis", ["invoice", "service"])
def test_reconcile_real_ranges(d1, d2, basis):
    t = ov(d1, d2, basis)
    s = summ(**({"service_from": d1, "service_to": d2} if basis == "service" else {"date_from": d1, "date_to": d2}))
    assert t["inv_generated"] == s["total"], f"{basis} {d1}..{d2}: IA={t['inv_generated']} list={s['total']}"


def test_payments_unchanged_by_basis():
    a, b = ov("2025-11-01", "2026-01-31", "invoice"), ov("2025-11-01", "2026-01-31", "service")
    assert a["collected"] == b["collected"]


def test_invalid_basis_422():
    r = requests.get(f"{IA}/overview", params={"from_date": INV_D, "to_date": INV_D, "date_basis": "bogus"},
                     headers=H, timeout=30)
    assert r.status_code == 422


@pytest.mark.parametrize("path", ["customers", "staff-billing", "export/periods.csv", "export/invoices.csv",
                                  "staff-billing/staff.csv"])
def test_other_endpoints_accept_basis(path):
    for b in ("invoice", "service"):
        r = requests.get(f"{IA}/{path}", params={"from_date": SVC_D, "to_date": SVC_D, "date_basis": b},
                         headers=H, timeout=90)
        assert r.status_code == 200, r.text
    assert requests.get(f"{IA}/{path}", params={"from_date": SVC_D, "to_date": SVC_D, "date_basis": "x"},
                        headers=H, timeout=30).status_code == 422


def test_staff_billing_and_csv_follow_basis():
    p = {"from_date": SVC_D, "to_date": SVC_D}
    sv = requests.get(f"{IA}/staff-billing", params={**p, "date_basis": "service"}, headers=H, timeout=90).json()
    iv = requests.get(f"{IA}/staff-billing", params={**p, "date_basis": "invoice"}, headers=H, timeout=90).json()
    assert sv["totals"]["invoices"] >= iv["totals"]["invoices"] + 1
    csv_s = requests.get(f"{IA}/export/invoices.csv", params={**p, "date_basis": "service"}, headers=H, timeout=90).text
    csv_i = requests.get(f"{IA}/export/invoices.csv", params={**p, "date_basis": "invoice"}, headers=H, timeout=90).text
    assert "TEST-IA290-A" in csv_s and "TEST-IA290-A" not in csv_i
    cu = requests.get(f"{IA}/customers", params={**p, "date_basis": "service"}, headers=H, timeout=90).json()
    assert "TEST_c290" in str(cu)
