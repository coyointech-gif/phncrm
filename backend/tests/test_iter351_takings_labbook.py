"""Iter351: partner daily takings (counter/app split, commission, GST, gateway fee, settlement), lab one-tap booking, admin settlements & gateway fee setting."""
import os
import sys
import uuid
import asyncio
from datetime import datetime, timedelta, timezone
import pytest
import requests
from dotenv import load_dotenv

load_dotenv('/app/frontend/.env')
load_dotenv('/app/backend/.env')
sys.path.insert(0, '/app/backend')
BASE = os.environ.get('REACT_APP_BACKEND_URL').rstrip('/') + '/api'
DOC_PID = 'b7f321c1-3c1d-4c91-a21f-7b8e85292b6a'
LAB_PID = 'a634d092-2b96-415b-adc7-f1dfd2618cf8'
CID = 'b6e7915f-54f5-4356-bfe8-a112dbfc086b'
SRC_BK = 'bc24bdfa-a8b8-4bf2-b78d-b52476207c10'
IST = timezone(timedelta(hours=5, minutes=30))
TODAY = datetime.now(IST).date()
T = 60
CREATED = {"bookings": [], "erx": [], "wallet_bal": None}
S = {}


def H(n):
    return {"Authorization": f"Bearer {open(f'/root/{n}_tok.txt').read().strip()}"}


def run(fn):
    async def w():
        from motor.motor_asyncio import AsyncIOMotorClient
        c = AsyncIOMotorClient(os.environ['MONGO_URL'])
        try:
            return await fn(c[os.environ['DB_NAME']])
        finally:
            c.close()
    return asyncio.run(w())


def cust_h():
    from core import create_customer_token
    return {"Authorization": f"Bearer {create_customer_token(CID, '9000000002', 'tenant_rescigo_default')}"}


def new_booking(vitals=None):
    async def f(db):
        src = await db.health_bookings.find_one({"id": SRC_BK}, {"_id": 0})
        d = {**src["details"], "patient_name": "Emer Test", "erx_id": None, "rx_draft": None, "rx_versions": [], "slot_date": TODAY.isoformat()}
        d.pop("vitals", None)
        if vitals:
            d["vitals"] = vitals
        b = {**src, "id": str(uuid.uuid4()), "no": f"TEST-DOC-351-{uuid.uuid4().hex[:4]}", "partner_id": DOC_PID, "customer_id": CID,
             "status": "confirmed", "payment_status": "pending", "details": d, "created_at": datetime.now(timezone.utc).isoformat()}
        await db.health_bookings.insert_one(b)
        return b["id"]
    bid = run(f)
    CREATED["bookings"].append(bid)
    return bid


def finalise_tests(bid, tests):
    body = {"diagnosis": "TEST_351", "tests": tests, "advice": "Fasting"}
    r = requests.post(f"{BASE}/service-partners/me/care/consults/{bid}/prescription", json=body, headers=H("doc"), timeout=T)
    assert r.status_code == 200, r.text
    e = r.json()
    CREATED["erx"].append(e["id"])
    return e


def book_body(**kw):
    b = {"mode": "app", "tests": [{"name": "Complete Blood Count (CBC)", "price": 350}, {"name": "Dengue NS1", "price": 500}],
         "visit_type": "walk_in", "slot_date": TODAY.isoformat(), "slot_time": "10:30"}
    b.update(kw)
    return b


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield

    async def f(db):
        lab_bids = [x for x in (S.get("app_bk"), S.get("ctr_bk")) if x]
        if lab_bids:
            await db.customer_wallet_txns.delete_many({"booking_id": {"$in": lab_bids}})
            await db.transactions.delete_many({"health_booking_id": {"$in": lab_bids}})
            await db.customer_alerts.delete_many({"customer_id": CID, "ref_id": {"$in": lab_bids}})
            await db.health_bookings.delete_many({"id": {"$in": lab_bids}})
        if CREATED["wallet_bal"] is not None:
            await db.customers.update_one({"id": CID}, {"$set": {"wallet_balance": CREATED["wallet_bal"]}})
        if CREATED["erx"]:
            await db.customer_alerts.delete_many({"customer_id": CID, "ref_id": {"$in": CREATED["erx"]}})
            await db.prescriptions.delete_many({"erx_id": {"$in": CREATED["erx"]}})
            await db.care_followups.delete_many({"erx_id": {"$in": CREATED["erx"]}})
            await db.e_prescriptions.delete_many({"id": {"$in": CREATED["erx"]}})
        if CREATED["bookings"]:
            await db.health_bookings.delete_many({"id": {"$in": CREATED["bookings"]}})
    run(f)


def check_math(d, comm_pct, gw_pct=2.0, gst=18.0):
    """Recompute totals from rows and compare."""
    tot = {"gross": 0, "commission": 0, "gst": 0, "gateway_fee": 0, "owed_to": 0, "owed_by": 0}
    for r in d["rows"]:
        c = round(r["amount"] * comm_pct / 100, 2)
        g = round(c * gst / 100, 2)
        gw = round(r["amount"] * gw_pct / 100, 2) if r["channel"] == "app" else 0
        assert r["commission"] == c and r["gst"] == g and r["gateway_fee"] == gw, r
        assert r["partner_net"] == round(r["amount"] - c - g - gw, 2)
        tot["gross"] += r["amount"]; tot["commission"] += c; tot["gst"] += g; tot["gateway_fee"] += gw
        if r["channel"] == "app":
            tot["owed_to"] += r["partner_net"]
        else:
            tot["owed_by"] += c + g
    t = d["totals"]
    assert abs(t["gross"] - tot["gross"]) < 0.02 and abs(t["commission"] - tot["commission"]) < 0.02
    assert abs(t["gst"] - tot["gst"]) < 0.02 and abs(t["gateway_fee"] - tot["gateway_fee"]) < 0.02
    assert abs(t["owed_to_partner"] - tot["owed_to"]) < 0.02 and abs(t["owed_by_partner"] - tot["owed_by"]) < 0.02
    assert abs(d["settlement"] - (t["owed_to_partner"] - t["owed_by_partner"])) < 0.02
    assert abs(d["counter"]["total"] + d["app"]["total"] - t["gross"]) < 0.02
    bm = d["by_method"]
    assert bm["cash"] == d["counter"]["cash"]
    assert abs(bm["upi"] - d["counter"]["upi"] - d["app"]["upi"]) < 0.02
    assert abs(bm["card"] - d["counter"]["card"] - d["app"]["card"]) < 0.02
    assert bm["wallet"] == d["app"]["wallet"]
    assert abs(sum(bm.values()) - t["gross"]) < 0.02


# ---------------- Takings ----------------
class TestTakings:
    def test_access(self):
        u = f"{BASE}/service-partners/me/takings"
        assert requests.get(u, headers=H("eq"), timeout=T).status_code == 403
        assert requests.get(u, timeout=T).status_code in (401, 403)
        for n in ("ph", "lab", "doc"):
            r = requests.get(u, headers=H(n), timeout=T)
            assert r.status_code == 200, (n, r.text)
            d = r.json()
            for k in ("counter", "app", "by_method", "totals", "settlement", "rates", "rows", "count"):
                assert k in d
        assert requests.get(u + "?day=bad", headers=H("ph"), timeout=T).status_code == 400

    def test_op_desk_403(self):
        async def f(db):
            return await db.service_partner_users.find_one({"role": "op_desk", "is_active": {"$ne": False}}, {"_id": 0})
        pu = run(f)
        if not pu:
            pytest.skip("no op_desk user")
        from service_partners_routes import create_service_partner_token
        tok = create_service_partner_token(pu['id'], pu['partner_id'], pu['email'], 'tenant_rescigo_default')
        r = requests.get(f"{BASE}/service-partners/me/takings", headers={"Authorization": f"Bearer {tok}"}, timeout=T)
        assert r.status_code == 403, r.text

    def test_pharmacy_day(self):
        r = requests.get(f"{BASE}/service-partners/me/takings?day=2026-12-14&days=1", headers=H("ph"), timeout=T)
        d = r.json()
        row = next((x for x in d["rows"] if x["ref"] == "RSG-ORD-2026-000026"), None)
        assert row and row["channel"] == "counter" and row["method"] == "upi" and row["amount"] == 320
        assert row["commission"] == 16.0 and row["gst"] == 2.88 and row["gateway_fee"] == 0
        assert d["rates"]["commission_pct"] == 5 and d["rates"]["gateway_fee_pct"] == 2
        check_math(d, 5)

    def test_lab_today(self):
        r = requests.get(f"{BASE}/service-partners/me/takings?day={TODAY.isoformat()}&days=1", headers=H("lab"), timeout=T)
        d = r.json()
        row = next((x for x in d["rows"] if x["ref"] == "RSG-LAB-2026-00009"), None)
        assert row and row["channel"] == "counter" and row["method"] == "card" and row["amount"] == 950
        assert row["commission"] == 47.5 and row["gst"] == 8.55
        check_math(d, 5)

    def test_doctor_zero_commission_and_ranges(self):
        for days in (1, 7, 30):
            d = requests.get(f"{BASE}/service-partners/me/takings?day={(TODAY - timedelta(days=days - 1)).isoformat()}&days={days}", headers=H("doc"), timeout=T).json()
            assert d["rates"]["commission_pct"] == 0
            assert d["totals"]["commission"] == 0 and d["totals"]["owed_by_partner"] == 0
            check_math(d, 0)

    def test_range_7_includes_day(self):
        d1 = requests.get(f"{BASE}/service-partners/me/takings?day=2026-12-14&days=1", headers=H("ph"), timeout=T).json()
        d7 = requests.get(f"{BASE}/service-partners/me/takings?day=2026-12-09&days=7", headers=H("ph"), timeout=T).json()
        assert d7["totals"]["gross"] >= d1["totals"]["gross"]
        assert any(x["ref"] == "RSG-ORD-2026-000026" for x in d7["rows"])


# ---------------- Lab one-tap booking ----------------
class TestLabBook:
    def test_setup_and_lookup(self):
        bid = new_booking()
        e = finalise_tests(bid, ["Complete Blood Count (CBC)", "Dengue NS1"])
        S["erx"] = e
        r = requests.post(f"{BASE}/service-partners/me/rx-lookup", json={"query": "9000000002"}, headers=H("lab"), timeout=T)
        assert r.status_code == 200, r.text
        rx = {x["rx_no"]: x for x in r.json()["prescriptions"]}
        new = rx[e["rx_no"]]
        assert new["lab_booking"] in (None, False)
        assert new["items"][0]["price"] == 350 and new["items"][0]["test_id"]
        assert new["items"][1]["price"] == 0 and new["items"][1]["test_id"] is None
        old = rx.get("ERX-00016")
        assert old and old["lab_booking"] and old["lab_booking"]["no"]

    def test_errors(self):
        eid = S["erx"]["id"]
        u = f"{BASE}/service-partners/me/lab-book/{eid}"
        assert requests.post(u, json=book_body(), headers=H("ph"), timeout=T).status_code == 403
        assert requests.post(u, json=book_body(), headers=H("doc"), timeout=T).status_code == 403
        r = requests.post(u, json=book_body(slot_date=(TODAY - timedelta(days=1)).isoformat()), headers=H("lab"), timeout=T)
        assert r.status_code == 400, r.text
        r = requests.post(u, json=book_body(visit_type="home", address="  "), headers=H("lab"), timeout=T)
        assert r.status_code == 400, r.text
        r = requests.post(u, json=book_body(tests=[{"name": "CBC", "price": 0}]), headers=H("lab"), timeout=T)
        assert r.status_code == 400, r.text
        assert requests.post(f"{BASE}/service-partners/me/lab-book/nope", json=book_body(), headers=H("lab"), timeout=T).status_code == 404
        r = requests.post(f"{BASE}/service-partners/me/lab-book/34b4a6c7-1cb4-4779-ab11-c7f00267231e", json=book_body(), headers=H("lab"), timeout=T)
        assert r.status_code == 409, r.text

    def test_app_mode_book(self):
        eid = S["erx"]["id"]
        r = requests.post(f"{BASE}/service-partners/me/lab-book/{eid}", json=book_body(visit_type="home", address="TEST_ 12 MG Road", home_fee=100), headers=H("lab"), timeout=T)
        assert r.status_code == 200, r.text
        b = r.json()
        S["app_bk"] = b["id"]
        assert b["type"] == "lab" and b["status"] == "confirmed" and b["payment_status"] == "pending"
        assert b["amount"] == 950 and b["details"]["home_collection_fee"] == 100 and b["details"]["erx_no"] == S["erx"]["rx_no"]
        assert b["money"]["gateway_fee"] == 19.0
        # second booking blocked (atomic)
        r2 = requests.post(f"{BASE}/service-partners/me/lab-book/{eid}", json=book_body(mode="counter"), headers=H("lab"), timeout=T)
        assert r2.status_code == 409

        async def f(db):
            return await db.customer_alerts.find_one({"customer_id": CID, "ref_id": b["id"]}, {"_id": 0})
        al = run(f)
        assert al and al.get("event") == "lab_booked" and al.get("link") == "/me/health/bookings", al
        # lookup now shows badge
        rx = {x["rx_no"]: x for x in requests.post(f"{BASE}/service-partners/me/rx-lookup", json={"query": "9000000002"}, headers=H("lab"), timeout=T).json()["prescriptions"]}
        lb = rx[S["erx"]["rx_no"]]["lab_booking"]
        assert lb["no"] == b["no"] and lb["paid"] is False and lb["here"] is True
        # not in takings while unpaid
        d = requests.get(f"{BASE}/service-partners/me/takings", headers=H("lab"), timeout=T).json()
        assert not any(x["ref"] == b["no"] for x in d["rows"])

    def test_customer_sees_and_pays_wallet(self):
        bid = S["app_bk"]
        r = requests.get(f"{BASE}/me/health/bookings", headers=cust_h(), timeout=T)
        assert r.status_code == 200
        js = r.json()
        rows = js if isinstance(js, list) else js.get("bookings") or js.get("rows") or js.get("items") or []
        assert any(x.get("id") == bid for x in rows), "customer cannot see lab booking"

        async def f(db):
            c = await db.customers.find_one({"id": CID}, {"_id": 0, "wallet_balance": 1})
            CREATED["wallet_bal"] = (c or {}).get("wallet_balance") or 0
            await db.customers.update_one({"id": CID}, {"$inc": {"wallet_balance": 950}})
        run(f)
        r = requests.post(f"{BASE}/me/health/bookings/{bid}/pay/wallet", headers=cust_h(), timeout=T)
        assert r.status_code == 200, r.text
        d = requests.get(f"{BASE}/service-partners/me/takings", headers=H("lab"), timeout=T).json()
        row = next((x for x in d["rows"] if x["rx_no"] == S["erx"]["rx_no"]), None)
        assert row and row["channel"] == "app" and row["method"] == "wallet", row
        assert row["gateway_fee"] == 19.0 and row["commission"] == 47.5 and row["gst"] == 8.55 and row["partner_net"] == 874.95
        assert d["app"]["wallet"] >= 950 and d["by_method"]["wallet"] >= 950
        check_math(d, 5)

    def test_counter_mode_book(self):
        bid = new_booking()
        e = finalise_tests(bid, ["Lipid Profile"])
        r = requests.post(f"{BASE}/service-partners/me/lab-book/{e['id']}", json=book_body(mode="counter", payment_method="upi", tests=[{"name": "Lipid Profile", "price": 700}]), headers=H("lab"), timeout=T)
        assert r.status_code == 200, r.text
        b = r.json()
        S["ctr_bk"] = b["id"]
        assert b["payment_status"] == "paid" and b["details"]["payment_method"] == "upi" and b["details"]["collected_by"]
        assert b["money"]["gateway_fee"] == 0

        async def f(db):
            return await db.customer_alerts.find_one({"customer_id": CID, "ref_id": b["id"]}, {"_id": 0})
        assert run(f) is None
        d = requests.get(f"{BASE}/service-partners/me/takings", headers=H("lab"), timeout=T).json()
        row = next((x for x in d["rows"] if x["ref"] == b["no"]), None)
        assert row and row["channel"] == "counter" and row["method"] == "upi" and row["gateway_fee"] == 0
        check_math(d, 5)


# ---------------- Admin settings & settlements ----------------
class TestAdmin:
    def test_gateway_fee_setting_validation(self):
        h = H("sa")
        cur = requests.get(f"{BASE}/crm/care/settings", headers=h, timeout=T).json()
        assert cur["gateway_fee_pct"] == 2
        assert requests.put(f"{BASE}/crm/care/settings", json={"gateway_fee_pct": 6}, headers=h, timeout=T).status_code == 400
        assert requests.put(f"{BASE}/crm/care/settings", json={"gateway_fee_pct": -1}, headers=h, timeout=T).status_code == 400
        assert requests.put(f"{BASE}/crm/care/settings", json={"gateway_fee_pct": "x"}, headers=h, timeout=T).status_code == 400
        r = requests.put(f"{BASE}/crm/care/settings", json={"gateway_fee_pct": 2.5}, headers=h, timeout=T)
        try:
            assert r.status_code == 200 and r.json()["gateway_fee_pct"] == 2.5
            d = requests.get(f"{BASE}/service-partners/me/takings", headers=H("lab"), timeout=T).json()
            assert d["rates"]["gateway_fee_pct"] == 2.5
        finally:
            requests.put(f"{BASE}/crm/care/settings", json={"gateway_fee_pct": 2}, headers=h, timeout=T)
        assert requests.get(f"{BASE}/crm/care/settings", headers=h, timeout=T).json()["gateway_fee_pct"] == 2

    def test_settlements(self):
        r = requests.get(f"{BASE}/crm/care/settlements", headers=H("sa"), timeout=T)
        assert r.status_code == 200
        rows = r.json()["rows"]
        assert rows
        for x in rows:
            for k in ("gateway_fee", "owed_to_partner", "owed_by_partner", "settlement"):
                assert k in x
            assert abs(x["settlement"] - (x["owed_to_partner"] - x["owed_by_partner"])) < 0.02
        lab = next((x for x in rows if x["partner_id"] == LAB_PID), None)
        assert lab and lab["owed_by_partner"] > 0
