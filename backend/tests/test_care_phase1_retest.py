# Rescigo Care Phase 1 retest (iteration 342): fixes from iteration 341 + full instant→eRx→pickup quote→COD regression
import json
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/") + "/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TID = "tenant_rescigo_default"
DOC_PID = "b7f321c1-3c1d-4c91-a21f-7b8e85292b6a"
PH_PID = "2954eaef-0159-48e9-a3a6-c9c4f4cb81b4"
RENT_PID = "d3239bdf-b23e-44ce-b6ca-13fb47fadb31"
FULL_COMM = {"pharmacy": 5, "lab": 5, "doctor": 0}
T = 60


def _h(tok):
    return {"Authorization": f"Bearer {tok}"}


SA = _h(open("/root/sa_tok.txt").read().strip())
CJ = json.load(open("/root/ctok2.json"))
CU = _h(CJ["token"])
CID = CJ["user"]["id"]
DR = _h(open("/root/doc_tok.txt").read().strip())
PH = _h(open("/root/ph_tok.txt").read().strip())
S = {"bookings": [], "orders": [], "rx": [], "erx": [], "products": [], "profiles": []}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _put(body):
    return requests.put(f"{BASE}/crm/care/settings", json=body, headers=SA, timeout=T)


def _settings():
    return requests.get(f"{BASE}/crm/care/settings", headers=SA, timeout=T).json()


def _instant(sp="Cardiology"):
    r = requests.post(f"{BASE}/me/care/instant", json={"specialty": sp, "symptoms": "TEST_retest symptoms"}, headers=CU, timeout=T)
    assert r.status_code == 200, r.text
    b = r.json()
    S["bookings"].append(b["id"])
    mdb.health_bookings.update_one({"id": b["id"]}, {"$set": {"payment_status": "paid", "paid_at": _now()}})
    return b


def _online(flag):
    r = requests.post(f"{BASE}/service-partners/me/care/online", json={"online": flag}, headers=DR, timeout=T)
    assert r.status_code == 200, r.text


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    _put({"instant_wait_min": 5, "commission": FULL_COMM, "gst_rate": 18})
    _online(True)
    for b in S["bookings"]:
        mdb.health_bookings.delete_one({"id": b})
        mdb.care_signals.delete_many({"booking_id": b})
        mdb.care_chat.delete_many({"booking_id": b})
    for o in S["orders"]:
        mdb.partner_orders.delete_one({"id": o})
    for r in S["rx"]:
        mdb.prescriptions.delete_one({"id": r})
    for e in S["erx"]:
        mdb.e_prescriptions.delete_one({"id": e})
    for p in S["products"]:
        mdb.partner_products.delete_one({"id": p})
    for p in S["profiles"]:
        mdb.doctor_profiles.delete_one({"partner_id": p})
    mdb.care_payouts.delete_many({"tenant_id": TID, "ref": "TEST_allref"})


# Settings: non-numeric → 400, valid still saves
class TestSettings:
    @pytest.mark.parametrize("body", [{"instant_wait_min": "abc"}, {"gst_rate": "x"}, {"commission": {"doctor": "ten"}},
                                      {"commission": "abc"}, {"followup_days": None}])
    def test_non_numeric_400(self, body):
        r = _put(body)
        assert r.status_code == 400, f"{r.status_code} {r.text[:200]}"

    def test_valid_saves(self):
        r = _put({"instant_wait_min": "7", "gst_rate": 18})
        assert r.status_code == 200 and r.json()["instant_wait_min"] == 7
        assert _settings()["instant_wait_min"] == 7
        assert _put({"instant_wait_min": 5}).json()["instant_wait_min"] == 5

    def test_partial_commission_keeps_other_kinds(self):
        """Saving only commission.doctor should not wipe pharmacy/lab rates."""
        try:
            r = _put({"commission": {"doctor": 10}})
            assert r.status_code == 200
            c = _settings()["commission"]
            assert c.get("doctor") == 10
            assert c.get("pharmacy") == 5 and c.get("lab") == 5, f"partial commission save wiped other kinds: {c}"
        finally:
            _put({"commission": FULL_COMM})


# Settlements: clinic cash owed_by_partner + partner method label + mark paid all:all
class TestSettlements:
    def test_clinic_owed_and_label(self):
        bid = "TEST_clinicpaid_" + uuid.uuid4().hex[:8]
        mdb.health_bookings.insert_one({"id": bid, "no": "TEST-CL-" + bid[-6:], "tenant_id": TID, "partner_id": DOC_PID, "partner_name": "Dr. Vikram Iyer",
                                        "customer_id": CID, "type": "doctor", "status": "completed", "amount": 500, "payment_status": "paid",
                                        "paid_at": _now(), "details": {"mode": "clinic", "slot_date": "2026-12-01", "payment_method": "clinic", "patient_name": "TEST_P"},
                                        "timeline": [], "created_at": _now()})
        S["bookings"].append(bid)
        assert _put({"commission": {**FULL_COMM, "doctor": 10}}).status_code == 200
        try:
            rows = requests.get(f"{BASE}/crm/care/settlements", headers=SA, timeout=T).json()["rows"]
            d = next(r for r in rows if r["partner_id"] == DOC_PID)
            assert d["owed_by_partner"] >= 59.0, d  # 10% of 500 = 50 + 18% GST 9
            mine = requests.get(f"{BASE}/service-partners/me/care/settlement", headers=DR, timeout=T).json()
            row = next(r for r in mine["rows"] if r["ref"] == "TEST-CL-" + bid[-6:])
            assert row["method"] == "clinic" and row["commission"] == 50.0 and row["gst"] == 9.0
        finally:
            _put({"commission": FULL_COMM})
        rows = requests.get(f"{BASE}/crm/care/settlements", headers=SA, timeout=T).json()["rows"]
        d = next(r for r in rows if r["partner_id"] == DOC_PID)
        assert d["commission"] == 0

    def test_mark_paid_all(self):
        r = requests.post(f"{BASE}/crm/care/settlements/paid", json={"partner_id": DOC_PID, "amount": 1, "ref": "TEST_allref"}, headers=SA, timeout=T)
        assert r.status_code == 200 and r.json()["period"] == "all:all"
        rows = requests.get(f"{BASE}/crm/care/settlements", headers=SA, timeout=T).json()["rows"]
        d = next((x for x in rows if x["partner_id"] == DOC_PID), None)
        assert d and d["payout"] and d["payout"]["ref"] == "TEST_allref"


# money_split: rental/store partner gets 0%
class TestMoneySplit:
    def test_rental_order_zero_commission(self):
        pid = "TEST_prod_" + uuid.uuid4().hex[:8]
        mdb.partner_products.insert_one({"id": pid, "partner_id": RENT_PID, "tenant_id": TID, "category": "retail", "subcategory": "equipment_rental",
                                         "name": "TEST_Walker", "type": "sale", "unit": "pc", "price": 200.0, "stock": 5, "is_active": True,
                                         "created_at": _now(), "updated_at": _now()})
        S["products"].append(pid)
        r = requests.post(f"{BASE}/me/orders", json={"partner_id": RENT_PID, "items": [{"product_id": pid, "qty": 1}],
                                                    "delivery_address": "TEST_addr 12 street", "payment_method": "cod"}, headers=CU, timeout=T)
        assert r.status_code == 200, r.text
        o = r.json()
        o = o.get("order", o)
        S["orders"].append(o["id"])
        m = mdb.partner_orders.find_one({"id": o["id"]})["money"]
        assert m["commission_pct"] == 0 and m["commission"] == 0 and m["gst"] == 0 and m["partner_net"] == 200.0


# Instant accept guards + tenant-scoped online counts
class TestInstantGuards:
    def test_offline_400(self):
        b = _instant()
        _online(False)
        try:
            r = requests.post(f"{BASE}/service-partners/me/care/instant/{b['id']}/accept", headers=DR, timeout=T)
            assert r.status_code == 400, r.text
        finally:
            _online(True)
        mdb.health_bookings.update_one({"id": b["id"]}, {"$set": {"status": "cancelled"}})

    def test_wrong_specialty_409(self):
        b = _instant("General Physician")
        r = requests.post(f"{BASE}/service-partners/me/care/instant/{b['id']}/accept", headers=DR, timeout=T)
        assert r.status_code == 409, r.text
        assert mdb.health_bookings.find_one({"id": b["id"]})["status"] == "searching"
        mdb.health_bookings.update_one({"id": b["id"]}, {"$set": {"status": "cancelled"}})

    def test_online_counts_tenant_scoped(self):
        _online(True)
        m0 = requests.get(f"{BASE}/me/care/instant/meta", headers=CU, timeout=T).json()
        b0 = requests.get(f"{BASE}/crm/care/board", headers=SA, timeout=T).json()
        fake = "TEST_othertenant_doc_" + uuid.uuid4().hex[:6]
        mdb.doctor_profiles.insert_one({"partner_id": fake, "specialty": "Cardiology", "instant_online": True, "instant_seen_at": _now(), "registration_no": "X"})
        S["profiles"].append(fake)
        m1 = requests.get(f"{BASE}/me/care/instant/meta", headers=CU, timeout=T).json()
        b1 = requests.get(f"{BASE}/crm/care/board", headers=SA, timeout=T).json()
        assert m1["online_total"] == m0["online_total"] and b1["doctors_online"] == b0["doctors_online"]
        assert m0["online_total"] >= 1


# Full regression: instant → accept → e-Rx → send pickup → quote (delivery fee ignored) → accept COD; then cancelled consult copy
class TestFullFlow:
    def test_flow(self):
        _online(True)
        b = _instant()
        inc = requests.get(f"{BASE}/service-partners/me/care/instant/incoming", headers=DR, timeout=T).json()["incoming"]
        card = next(x for x in inc if x["id"] == b["id"])
        assert card.get("patient"), f"incoming card missing patient name: {card}"
        assert requests.post(f"{BASE}/service-partners/me/care/instant/{b['id']}/accept", headers=DR, timeout=T).status_code == 200
        fu = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d")
        r = requests.post(f"{BASE}/service-partners/me/care/consults/{b['id']}/prescription", json={
            "diagnosis": "TEST_dx", "follow_up": fu, "medicines": [{"name": "TEST_Atorva", "strength": "10mg", "dose": "0-0-1", "days": 10, "qty": 10, "food": "after"}]},
            headers=DR, timeout=T)
        assert r.status_code == 200, r.text
        e = r.json()
        S["erx"].append(e["id"])
        rid = requests.get(f"{BASE}/me/care/rx/{e['id']}", headers=CU, timeout=T).json()["prescription_id"]
        S["rx"].append(rid)
        assert requests.post(f"{BASE}/me/care/prescriptions/{rid}/send", json={"partner_id": PH_PID, "fulfilment": "pickup"}, headers=CU, timeout=T).status_code == 200
        q = {"items": [{"name": "TEST_Atorva 10mg", "qty": 10, "unit_price": 10, "state": "ok"}], "delivery_fee": 20}
        r = requests.post(f"{BASE}/service-partners/me/care/prescriptions/{rid}/quote", json=q, headers=PH, timeout=T)
        assert r.status_code == 200 and r.json()["total"] == 100.0, r.text
        g = requests.get(f"{BASE}/me/care/prescriptions/{rid}", headers=CU, timeout=T).json()
        assert g["quote"]["total"] == 100.0 and float(g["quote"].get("delivery_fee") or 0) == 0
        r = requests.post(f"{BASE}/me/care/prescriptions/{rid}/accept", json={"payment_method": "cod"}, headers=CU, timeout=T)
        assert r.status_code == 200, r.text
        o = r.json()
        S["orders"].append(o["id"])
        assert o["total"] == 100.0 and o["money"]["commission"] == 5.0 and o["money"]["gst"] == 0.9

    def test_patient_cancel_reason(self):
        b = _instant()
        assert requests.post(f"{BASE}/me/care/instant/{b['id']}/cancel", headers=CU, timeout=T).status_code == 200
        st = requests.get(f"{BASE}/me/care/instant/{b['id']}", headers=CU, timeout=T).json()
        assert st["status"] == "cancelled" and st["details"].get("cancel_reason")
        assert st.get("partner_name") in (None, "")
