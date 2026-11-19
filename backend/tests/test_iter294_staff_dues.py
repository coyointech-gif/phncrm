# Iter 294: Invoice Analytics staff-wise -> staff dues collection list (read-only tests)
import os, jwt, pytest, requests
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env"); load_dotenv("/app/backend/.env")
BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api/finance/invoice-analytics"
DATES = {"from_date": "2026-01-01", "to_date": "2026-12-31"}
GROUPS = ["bill_field_staff", "bill_creator", "resp_field_staff", "resp_office_staff"]


@pytest.fixture(scope="module")
def s():
    db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    u = db.users.find_one({"email": "hello.reactdm@gmail.com"}, {"_id": 0, "password_hash": 0})
    tok = jwt.encode({"sub": u["id"], "email": u["email"], "role": u["role"], "tenant_id": u.get("tenant_id") or "tenant_rescigo_default",
                      "type": "access", "exp": datetime.now(timezone.utc) + timedelta(hours=2)}, os.environ["JWT_SECRET"], algorithm="HS256")
    ss = requests.Session(); ss.headers["Authorization"] = f"Bearer {tok}"
    return ss


def sb(s, **kw):
    r = s.get(f"{API}/staff-billing", params={**DATES, **kw}, timeout=90)
    assert r.status_code == 200, r.text
    return r.json()


def dues(s, key, **kw):
    r = s.get(f"{API}/staff-billing/dues", params={**DATES, "staff_key": key, **kw}, timeout=90)
    assert r.status_code == 200, r.text
    return r.json()


# staff rows expose staff_key
def test_staff_rows_have_staff_key(s):
    d = sb(s)
    assert d["staff"], "no staff rows in range"
    for r in d["staff"]:
        assert r.get("staff_key"), r


# totals.due == staff row due for every group_by & every staff row with due > 0
@pytest.mark.parametrize("g", GROUPS)
def test_dues_totals_match_staff_rows(s, g):
    d = sb(s, group_by=g)
    bad = []
    for r in [x for x in d["staff"] if x["due"] > 0]:
        x = dues(s, r["staff_key"], group_by=g)
        if abs(x["totals"]["due"] - r["due"]) > 0.05:
            bad.append((r["staff"], r["due"], x["totals"]["due"]))
        assert x["totals"]["customers"] == len(x["customers"])
        assert x["totals"]["bills"] == sum(len(c["bills"]) for c in x["customers"])
        assert abs(x["totals"]["wallet"] - sum(c["wallet_balance"] for c in x["customers"])) < 0.05
        assert x["group_by"] == g
    assert not bad, bad


# customer fields + bills fields, no paid bills, per-customer due == sum(bill due)
def test_dues_structure(s):
    d = sb(s)
    r = max(d["staff"], key=lambda x: x["due"])
    x = dues(s, r["staff_key"])
    assert x["staff"] == r["staff"]
    assert x["customers"]
    for c in x["customers"]:
        for k in ("customer_id", "name", "phone", "lsgd", "ward", "address", "lat", "lng", "wallet_balance", "due", "bills", "oldest"):
            assert k in c, k
        assert abs(c["due"] - sum(b["due"] for b in c["bills"])) < 0.05
        for b in c["bills"]:
            for k in ("invoice_no", "date", "service_date", "total", "due", "ebill_url"):
                assert k in b
            assert b["due"] > 0
    # default sort: lsgd, ward, -due
    keys = [(c["lsgd"].lower(), c["ward"].lower(), -c["due"]) for c in x["customers"]]
    assert keys == sorted(keys)


# unknown staff key returns empty
def test_dues_unknown_staff(s):
    x = dues(s, "TEST_nonexistent_staff")
    assert x["customers"] == [] and x["totals"]["due"] == 0


def test_dues_missing_staff_key(s):
    r = s.get(f"{API}/staff-billing/dues", params=DATES, timeout=60)
    assert r.status_code == 422


def test_dues_unauth():
    r = requests.get(f"{API}/staff-billing/dues", params={**DATES, "staff_key": "x"}, timeout=60)
    assert r.status_code in (401, 403)


# min_due filter consistency (staff row vs dues popup)
def test_dues_min_due_consistency(s):
    d = sb(s, min_due=1000)
    bad = []
    for r in [x for x in d["staff"] if x["due"] > 0][:5]:
        x = dues(s, r["staff_key"], min_due=1000)
        if abs(x["totals"]["due"] - r["due"]) > 0.05:
            bad.append((r["staff"], r["due"], x["totals"]["due"]))
    assert not bad, bad


# existing CSVs still work
@pytest.mark.parametrize("kind", ["staff", "customers"])
def test_staff_billing_csv(s, kind):
    r = s.get(f"{API}/staff-billing/{kind}.csv", params=DATES, timeout=90)
    assert r.status_code == 200
    assert "text/csv" in r.headers.get("content-type", "")
    assert "TOTAL" in r.text
