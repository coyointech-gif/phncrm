# Iter 316 — Service Delay Days (waste + health) across customers / SR list / SR inbox / HSR
import csv
import io
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
TOKEN = open("/app/memory/.tok").read().strip()
H = {"Authorization": f"Bearer {TOKEN}"}
IST = timezone(timedelta(hours=5, minutes=30))
TODAY = datetime.now(IST).date()
TID = "tenant_rescigo_default"


def _env(k):
    for line in open("/app/backend/.env"):
        if line.startswith(k + "="):
            return line.split("=", 1)[1].strip().strip('"')


mdb = MongoClient(_env("MONGO_URL"))[_env("DB_NAME")]


def d(n):
    return (TODAY - timedelta(days=n)).isoformat()


@pytest.fixture(scope="module")
def seeded():
    """TEST_ customers + invoices inserted directly; deleted by id afterwards."""
    now = datetime.now(timezone.utc).isoformat()
    cust = {k: str(uuid.uuid4()) for k in ("a", "b", "c", "never")}
    for k, cid in cust.items():
        mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": f"TEST_Delay_{k}",
                                  "status": "active", "created_at": now, "updated_at": now})
    inv_ids = []

    def inv(cid, **kw):
        i = str(uuid.uuid4())
        inv_ids.append(i)
        mdb.invoices.insert_one({"id": i, "tenant_id": TID, "customer_id": cid,
                                 "invoice_no": "TEST_" + i[:6], **kw})
    # a: 20 days (service_date wins over date), newer cancelled + draft ignored
    inv(cust["a"], date=d(2), service_date=d(20), status="issued", payment_status="unpaid")
    inv(cust["a"], date=d(1), service_date=d(1), status="cancelled", payment_status="unpaid")
    inv(cust["a"], date=d(0), status="draft", payment_status="draft")
    inv(cust["a"], date=d(0), status="void", payment_status="unpaid")
    # b: service today -> 0, paid
    inv(cust["b"], date=d(0), service_date=d(0), status="issued", payment_status="paid")
    # c: no service_date -> bill date 40 days; also empty service_date string
    inv(cust["c"], date=d(40), service_date="", status="issued", payment_status="unpaid")
    yield cust
    mdb.invoices.delete_many({"id": {"$in": inv_ids}})
    mdb.customers.delete_many({"id": {"$in": list(cust.values())}})


def _get_cust(cid):
    r = requests.get(f"{BASE_URL}/api/customers", headers=H, params={"q": cid}, timeout=60)
    assert r.status_code == 200
    rows = [x for x in r.json() if x["id"] == cid]
    assert rows, "customer not found"
    return rows[0]


# --- Customers: waste delay computation
class TestCustomerWasteDelay:
    def test_service_date_used_and_cancelled_draft_void_ignored(self, seeded):
        c = _get_cust(seeded["a"])
        assert c["waste_delay"] == {"days": 20, "last_date": d(20), "band": "15-24"}
        assert c["health_delay"]["band"] == "never"

    def test_today_is_zero(self, seeded):
        c = _get_cust(seeded["b"])
        assert c["waste_delay"]["days"] == 0 and c["waste_delay"]["band"] == "0-7"

    def test_bill_date_fallback(self, seeded):
        c = _get_cust(seeded["c"])
        assert c["waste_delay"]["days"] == 40 and c["waste_delay"]["band"] == "over_30"

    def test_never(self, seeded):
        c = _get_cust(seeded["never"])
        assert c["waste_delay"] == {"days": None, "last_date": None, "band": "never"}


# --- Customers: filters + sorts
class TestCustomerFilterSort:
    def test_waste_filter_over_30(self, seeded):
        r = requests.get(f"{BASE_URL}/api/customers", headers=H,
                         params={"waste_delay": "over_30", "q": "TEST_Delay_"}, timeout=60)
        names = {x["name"] for x in r.json()}
        assert names == {"TEST_Delay_c"}

    def test_waste_filter_combined_full(self):
        r = requests.get(f"{BASE_URL}/api/customers", headers=H, params={"waste_delay": "over_30"}, timeout=60)
        rows = r.json()
        assert all(x["waste_delay"]["band"] == "over_30" for x in rows)
        assert len(rows) >= 1

    def test_health_filter_never(self, seeded):
        r = requests.get(f"{BASE_URL}/api/customers", headers=H,
                         params={"health_delay": "never", "q": "TEST_Delay_"}, timeout=60)
        assert len(r.json()) == 4
        assert all(x["health_delay"]["band"] == "never" for x in r.json())

    @pytest.mark.parametrize("sort,exp", [
        ("waste_delay_desc", ["never", "c", "a", "b"]),
        ("waste_delay_asc", ["b", "a", "c", "never"]),
    ])
    def test_waste_sorts(self, seeded, sort, exp):
        r = requests.get(f"{BASE_URL}/api/customers", headers=H,
                         params={"sort_by": sort, "q": "TEST_Delay_"}, timeout=60)
        assert [x["name"].split("_")[-1] for x in r.json()] == exp

    def test_health_sort_accepts(self, seeded):
        for s in ("health_delay_desc", "health_delay_asc"):
            r = requests.get(f"{BASE_URL}/api/customers", headers=H,
                             params={"sort_by": s, "q": "TEST_Delay_"}, timeout=60)
            assert r.status_code == 200 and len(r.json()) == 4


# --- SR list + SR inbox carry service_delay
class TestSrDelay:
    def test_service_requests_rows(self):
        r = requests.get(f"{BASE_URL}/api/service-requests", headers=H, timeout=60)
        assert r.status_code == 200
        rows = r.json() if isinstance(r.json(), list) else r.json().get("items", [])
        assert rows
        assert all("service_delay" in x and "band" in x["service_delay"] for x in rows)
        assert any(x["service_delay"]["days"] is not None for x in rows)

    def test_sr_inbox_rows(self):
        r = requests.get(f"{BASE_URL}/api/operations/sr-inbox", headers=H, timeout=90)
        assert r.status_code == 200
        body = r.json()
        rows = [sr for day in body["days"] for sr in day["requests"]]
        if not rows:
            pytest.skip("no SRs in default inbox window")
        assert all("service_delay" in x and "band" in x["service_delay"] for x in rows)


# --- HSR health delay: create TEST_ HSR, pay / complete, verify, export
class TestHsrHealthDelay:
    created = []

    def test_hsr_flow(self, seeded):
        cid = seeded["a"]
        r = requests.post(f"{BASE_URL}/api/health-services/hsr", headers=H, json={
            "customer_id": cid, "customer_name": "TEST_Delay_a", "customer_phone": "9000000001",
            "service_code": "ambulance_bls", "scheduled_at": d(5) + "T10:00:00+05:30"}, timeout=30)
        assert r.status_code == 200, r.text
        hid = r.json()["id"]
        self.created.append(hid)
        # new, unpaid -> still never
        assert _get_cust(cid)["health_delay"]["band"] == "never"
        p = requests.post(f"{BASE_URL}/api/health-services/hsr/{hid}/payment", headers=H,
                          json={"amount": 100, "source": "cash"}, timeout=30)
        assert p.status_code == 200, p.text
        c = _get_cust(cid)
        assert c["health_delay"] == {"days": 5, "last_date": d(5), "band": "0-7"}
        lst = requests.get(f"{BASE_URL}/api/health-services/hsr", headers=H,
                           params={"q": "TEST_Delay_a"}, timeout=30).json()["hsrs"]
        row = [x for x in lst if x["id"] == hid][0]
        assert row["health_delay"]["days"] == 5
        # export
        e = requests.get(f"{BASE_URL}/api/health-services/hsr/export.csv", headers=H, timeout=30)
        assert e.status_code == 200
        rows = list(csv.reader(io.StringIO(e.text.lstrip("\ufeff"))))
        hdr = rows[0]
        assert "Health delay (days)" in hdr and "Last health service" in hdr
        mine = [x for x in rows if x and x[0] == r.json()["hsr_no"]]
        assert mine and mine[0][hdr.index("Health delay (days)")] == "5"
        # cancelled -> drops out
        c2 = requests.patch(f"{BASE_URL}/api/health-services/hsr/{hid}", headers=H,
                            json={"status": "cancelled"}, timeout=30)
        assert c2.status_code == 200, c2.text
        assert _get_cust(cid)["health_delay"]["band"] == "never"

    def test_hsr_completed_without_payment(self, seeded):
        cid = seeded["b"]
        r = requests.post(f"{BASE_URL}/api/health-services/hsr", headers=H, json={
            "customer_id": cid, "customer_name": "TEST_Delay_b", "customer_phone": "9000000002",
            "service_code": "ambulance_bls"}, timeout=30)
        hid = r.json()["id"]
        self.created.append(hid)
        p = requests.patch(f"{BASE_URL}/api/health-services/hsr/{hid}", headers=H,
                           json={"status": "completed", "scheduled_at": d(10) + "T09:00:00"}, timeout=30)
        assert p.status_code == 200, p.text
        c = _get_cust(cid)
        assert c["health_delay"]["days"] == 10 and c["health_delay"]["band"] == "8-14"
        r2 = requests.get(f"{BASE_URL}/api/customers", headers=H,
                          params={"health_delay": "8-14", "q": "TEST_Delay_"}, timeout=60)
        assert [x["name"] for x in r2.json()] == ["TEST_Delay_b"]
        r3 = requests.get(f"{BASE_URL}/api/customers", headers=H,
                          params={"sort_by": "health_delay_asc", "q": "TEST_Delay_"}, timeout=60)
        assert r3.json()[0]["name"] == "TEST_Delay_b"

    @classmethod
    def teardown_class(cls):
        if cls.created:
            mdb.health_service_requests.delete_many({"id": {"$in": cls.created}})
