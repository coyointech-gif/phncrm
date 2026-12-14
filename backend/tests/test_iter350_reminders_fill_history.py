"""Iter350: follow-up reminder cron, visit history, pharmacy one-tap fill (app + counter), partner forced change-password."""
import os
import sys
import time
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
PH_PID = '2954eaef-0159-48e9-a3a6-c9c4f4cb81b4'
CID = 'b6e7915f-54f5-4356-bfe8-a112dbfc086b'
SRC_BK = 'bc24bdfa-a8b8-4bf2-b78d-b52476207c10'
DOLO = 'dc209104-893e-4af3-b94c-b581daf244d7'
LAB_EMAIL, LAB_PW, LAB_PID = 'lab.test@rescigo.in', 'LabTest@123', 'a634d092-2b96-415b-adc7-f1dfd2618cf8'
IST = timezone(timedelta(hours=5, minutes=30))
TODAY = datetime.now(IST).date()
T = 60
SECRET = os.environ['WEBHOOK_CRON_SECRET']
CREATED = {"bookings": [], "erx": [], "followups": [], "orders": [], "alerts_ref": []}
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


def new_booking(vitals=None, partner=DOC_PID):
    async def f(db):
        src = await db.health_bookings.find_one({"id": SRC_BK}, {"_id": 0})
        d = {**src["details"], "patient_name": "Emer Test", "erx_id": None, "rx_draft": None, "rx_versions": [], "slot_date": TODAY.isoformat()}
        d.pop("vitals", None)
        if vitals:
            d["vitals"] = vitals
        b = {**src, "id": str(uuid.uuid4()), "no": f"TEST-DOC-350-{uuid.uuid4().hex[:4]}", "partner_id": partner, "customer_id": CID,
             "status": "confirmed", "details": d, "created_at": datetime.now(timezone.utc).isoformat()}
        await db.health_bookings.insert_one(b)
        return b["id"]
    bid = run(f)
    CREATED["bookings"].append(bid)
    return bid


def finalise(bid, qty=4):
    body = {"diagnosis": "TEST_350 Fever", "medicines": [{"name": "Dolo 650", "strength": "650 mg", "dose": "1-0-1", "food": "after", "days": 2, "qty": qty,
                                                          "route": "oral", "medicine_id": DOLO}], "advice": "Rest"}
    r = requests.post(f"{BASE}/service-partners/me/care/consults/{bid}/prescription", json=body, headers=H("doc"), timeout=T)
    assert r.status_code == 200, r.text
    e = r.json()
    CREATED["erx"].append(e["id"])
    return e


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield

    async def f(db):
        for oid in CREATED["orders"]:
            for m in await db.mdb_stock_moves.find({"order_id": oid, "kind": "sale"}, {"_id": 0}).to_list(100):
                await db.mdb_pharmacy_stock.update_one({"id": m["stock_id"]}, {"$inc": {"qty": -m["qty"]}})
            await db.mdb_stock_moves.delete_many({"order_id": oid})
        if CREATED["orders"]:
            tot = sum(b["qty"] for b in await db.mdb_pharmacy_stock.find({"partner_id": PH_PID, "medicine_id": DOLO, "status": "active"}, {"_id": 0, "qty": 1}).to_list(50))
            await db.partner_products.update_one({"partner_id": PH_PID, "mdb_medicine_id": DOLO}, {"$set": {"stock": tot}})
        if CREATED["orders"]:
            await db.partner_orders.delete_many({"id": {"$in": CREATED["orders"]}})
        if CREATED["erx"]:
            await db.prescriptions.delete_many({"erx_id": {"$in": CREATED["erx"]}})
            await db.care_followups.delete_many({"erx_id": {"$in": CREATED["erx"]}})
            await db.e_prescriptions.delete_many({"id": {"$in": CREATED["erx"]}})
        if CREATED["bookings"]:
            await db.health_bookings.delete_many({"id": {"$in": CREATED["bookings"]}})
        if CREATED["followups"]:
            await db.care_followups.delete_many({"id": {"$in": CREATED["followups"]}})
        refs = CREATED["followups"] + CREATED["alerts_ref"]
        if refs:
            await db.customer_alerts.delete_many({"customer_id": CID, "ref_id": {"$in": refs}})
        await db.doctor_schedules.update_one({"partner_id": DOC_PID}, {"$set": {"settings.followup_reminders": True}})
    run(f)


# ---------------- Cron: follow-up reminders ----------------
class TestCron:
    def test_auth(self):
        u = f"{BASE}/cron/followup-reminders"
        assert requests.post(u, timeout=T).status_code == 401
        assert requests.post(u, headers={"Authorization": "Bearer nope"}, timeout=T).status_code == 401

    def test_sweep_toggle_dedupe(self):
        u = f"{BASE}/cron/followup-reminders"
        r = requests.post(f"{BASE}/service-partners/me/care/followups", json={"customer_id": CID, "patient_name": "Emer Test", "reason": "TEST_350 review",
                                                                               "due_date": (TODAY + timedelta(days=1)).isoformat()}, headers=H("doc"), timeout=T)
        assert r.status_code == 200, r.text
        fid = r.json()["id"]
        CREATED["followups"].append(fid)
        far = requests.post(f"{BASE}/service-partners/me/care/followups", json={"customer_id": CID, "patient_name": "Emer Test", "reason": "TEST_350 far",
                                                                                "due_date": (TODAY + timedelta(days=5)).isoformat()}, headers=H("doc"), timeout=T).json()
        CREATED["followups"].append(far["id"])
        cnt = lambda x: run(lambda db: db.customer_alerts.count_documents({"customer_id": CID, "event": "followup_due", "ref_id": x}))
        # reminders OFF -> nothing
        requests.put(f"{BASE}/service-partners/me/care/followups/reminders", json={"enabled": False}, headers=H("doc"), timeout=T)
        hd = {"Authorization": f"Bearer {SECRET}", "X-Webhook-Id": f"TEST_350_{uuid.uuid4().hex}"}
        r = requests.post(u, headers=hd, timeout=T)
        assert r.status_code == 200 and r.json() == {"accepted": True}
        dup = requests.post(u, headers=hd, timeout=T)
        assert dup.json().get("duplicate") is True
        time.sleep(4)
        assert cnt(fid) == 0
        # reminders ON -> one alert, far one skipped
        requests.put(f"{BASE}/service-partners/me/care/followups/reminders", json={"enabled": True}, headers=H("doc"), timeout=T)
        for _ in range(2):
            r = requests.post(u, headers={"Authorization": f"Bearer {SECRET}", "X-Webhook-Id": f"TEST_350_{uuid.uuid4().hex}"}, timeout=T)
            assert r.status_code == 200
            time.sleep(4)
        assert cnt(fid) == 1, "followup_due alert should be created exactly once per day"
        assert cnt(far["id"]) == 0
        a = run(lambda db: db.customer_alerts.find_one({"customer_id": CID, "ref_id": fid}, {"_id": 0}))
        assert "Dr. Vikram" in a["body"] and a["title"] == "Follow-up due"
        cu = requests.get(f"{BASE}/me/alerts", headers=cust_h(), timeout=T)
        S["alerts_api"] = cu.status_code


# ---------------- Visit history ----------------
class TestHistory:
    def test_history(self):
        bid = new_booking(vitals={"bp": "130/85", "pulse": 78, "weight": 70, "at": "x"})
        S["bid1"] = bid
        r = requests.get(f"{BASE}/service-partners/me/care/consults/{bid}/history", headers=H("doc"), timeout=T)
        assert r.status_code == 200, r.text
        j = r.json()
        nos = [x["rx_no"] for x in j["prescriptions"]]
        assert "ERX-00016" in nos
        assert all(x["mine"] is True for x in j["prescriptions"] if x["rx_no"] == "ERX-00016")
        cur = [v for v in j["vitals"] if v["booking_id"] == bid]
        assert cur and cur[0]["current"] is True and cur[0]["bp"] == "130/85" and "at" not in cur[0]

    def test_history_excludes_current_after_finalise(self):
        e = finalise(S["bid1"])
        S["erx1"] = e
        j = requests.get(f"{BASE}/service-partners/me/care/consults/{S['bid1']}/history", headers=H("doc"), timeout=T).json()
        assert e["rx_no"] not in [x["rx_no"] for x in j["prescriptions"]]
        j2 = requests.get(f"{BASE}/service-partners/me/care/consults/{SRC_BK}/history", headers=H("doc"), timeout=T).json()
        assert e["rx_no"] in [x["rx_no"] for x in j2["prescriptions"]]

    def test_history_authz(self):
        other = new_booking(partner="TEST_other_doctor_350")
        assert requests.get(f"{BASE}/service-partners/me/care/consults/{other}/history", headers=H("doc"), timeout=T).status_code == 404
        assert requests.get(f"{BASE}/service-partners/me/care/consults/{S['bid1']}/history", headers=H("ph"), timeout=T).status_code == 403
        assert requests.get(f"{BASE}/service-partners/me/care/consults/{S['bid1']}/history", timeout=T).status_code in (401, 403)


# ---------------- Pharmacy one-tap fill ----------------
class TestFill:
    def test_lookup_prices(self):
        r = requests.post(f"{BASE}/service-partners/me/rx-lookup", json={"query": "9000000002"}, headers=H("ph"), timeout=T)
        assert r.status_code == 200
        rx = {x["rx_no"]: x for x in r.json()["prescriptions"]}
        new = rx[S["erx1"]["rx_no"]]
        assert new["items"][0]["unit_price"] == 28.0 and isinstance(new["items"][0]["in_stock"], int)
        assert new["fill_status"] in ("draft", "submitted", None, "reviewing")
        assert rx["ERX-00016"]["fill_status"] == "ordered" and rx["ERX-00016"]["order_no"]

    def test_fill_errors(self):
        eid = S["erx1"]["id"]
        line = [{"name": "Dolo 650", "medicine_id": DOLO, "qty": 4, "unit_price": 28}]
        assert requests.post(f"{BASE}/service-partners/me/rx-fill/{eid}", json={"mode": "counter", "items": line}, headers=H("lab"), timeout=T).status_code == 403
        assert requests.post(f"{BASE}/service-partners/me/rx-fill/{eid}", json={"mode": "counter", "items": line}, headers=H("doc"), timeout=T).status_code == 403
        d = requests.post(f"{BASE}/service-partners/me/rx-fill/{eid}", json={"mode": "app", "fulfilment": "delivery", "items": line}, headers=H("ph"), timeout=T)
        assert d.status_code == 400
        assert requests.post(f"{BASE}/service-partners/me/rx-fill/{eid}", json={"mode": "counter", "items": []}, headers=H("ph"), timeout=T).status_code == 422
        assert requests.post(f"{BASE}/service-partners/me/rx-fill/nope", json={"mode": "counter", "items": line}, headers=H("ph"), timeout=T).status_code == 404

    def test_app_mode_and_customer_accept(self):
        eid = S["erx1"]["id"]
        items = [{"name": "Dolo 650", "medicine_id": DOLO, "qty": 5, "unit_price": 28}, {"name": "TEST_ORS Sachet", "qty": 2, "unit_price": 20}]
        r = requests.post(f"{BASE}/service-partners/me/rx-fill/{eid}", json={"mode": "app", "fulfilment": "delivery", "delivery_address": "TEST_ addr", "delivery_fee": 30,
                                                                              "items": items}, headers=H("ph"), timeout=T)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["total"] == 5 * 28 + 40 + 30
        rid = j["prescription_id"]
        CREATED["alerts_ref"].append(rid)
        m = run(lambda db: db.prescriptions.find_one({"id": rid}, {"_id": 0}))
        assert m["status"] == "quoted" and m["partner_id"] == PH_PID and m["quote"]["total"] == 210 and m["delivery_address"] == "TEST_ addr"
        al = run(lambda db: db.customer_alerts.find_one({"customer_id": CID, "event": "rx_quoted", "ref_id": rid}, {"_id": 0}))
        assert al, "rx_quoted alert missing"
        g = requests.get(f"{BASE}/me/care/prescriptions/{rid}", headers=cust_h(), timeout=T)
        assert g.status_code == 200, g.text
        acc = requests.post(f"{BASE}/me/care/prescriptions/{rid}/accept", json={"payment_method": "cod"}, headers=cust_h(), timeout=T)
        assert acc.status_code == 200, acc.text
        o = acc.json()
        CREATED["orders"].append(o["id"])
        assert o["total"] == 210 and o["partner_id"] == PH_PID
        again = requests.post(f"{BASE}/service-partners/me/rx-fill/{eid}", json={"mode": "counter", "items": items}, headers=H("ph"), timeout=T)
        assert again.status_code == 409

    def test_counter_mode(self):
        bid = new_booking()
        e = finalise(bid, qty=3)
        before = run(lambda db: db.mdb_pharmacy_stock.find_one({"partner_id": PH_PID, "medicine_id": DOLO}, {"_id": 0, "qty": 1}))["qty"]
        items = [{"name": "Dolo 650", "medicine_id": DOLO, "qty": 3, "unit_price": 25}]
        r = requests.post(f"{BASE}/service-partners/me/rx-fill/{e['id']}", json={"mode": "counter", "payment_method": "upi", "items": items}, headers=H("ph"), timeout=T)
        assert r.status_code == 200, r.text
        o = r.json()["order"]
        CREATED["orders"].append(o["id"])
        assert o["status"] == "delivered" and o["payment_status"] == "paid" and o["counter_payment"] == "upi" and o["total"] == 75
        after = run(lambda db: db.mdb_pharmacy_stock.find_one({"partner_id": PH_PID, "medicine_id": DOLO}, {"_id": 0, "qty": 1}))["qty"]
        assert before - after == 3
        m = run(lambda db: db.prescriptions.find_one({"erx_id": e["id"]}, {"_id": 0}))
        assert m["status"] == "ordered" and m["order_no"] == o["order_no"]
        lk = requests.post(f"{BASE}/service-partners/me/rx-lookup", json={"query": "MR0003486"}, headers=H("ph"), timeout=T).json()
        mine = [x for x in lk["prescriptions"] if x["id"] == e["id"]][0]
        assert mine["fill_status"] == "ordered" and mine["filled_here"] is True and mine["order_no"] == o["order_no"]
        assert requests.post(f"{BASE}/service-partners/me/rx-fill/{e['id']}", json={"mode": "counter", "items": items}, headers=H("ph"), timeout=T).status_code == 409


# ---------------- Partner forced change-password ----------------
def _otp_login(email, pw):
    from core import hash_password
    r = requests.post(f"{BASE}/service-partners/login", json={"email": email, "password": pw}, timeout=T)
    assert r.status_code == 200, r.text
    ch = r.json()["challenge_id"]
    run(lambda db: db.service_partner_login_otps.update_one({"id": ch}, {"$set": {"otp_hash": hash_password("12345678")}}))
    v = requests.post(f"{BASE}/service-partners/login/verify-otp", json={"challenge_id": ch, "otp": "12345678"}, timeout=T)
    assert v.status_code == 200, v.text
    return v.json()


class TestChangePassword:
    def test_flow(self):
        run(lambda db: db.service_partner_users.update_one({"email": LAB_EMAIL}, {"$set": {"must_change_password": True}}))
        try:
            j = _otp_login(LAB_EMAIL, LAB_PW)
            assert j["must_change_password"] is True and "password_hash" not in j["user"]
            h = {"Authorization": f"Bearer {j['access_token']}"}
            assert requests.post(f"{BASE}/service-partners/me/change-password", json={"current_password": "wrong", "new_password": "TEST_Abc12345"}, headers=h, timeout=T).status_code == 401
            assert requests.post(f"{BASE}/service-partners/me/change-password", json={"current_password": LAB_PW, "new_password": "short"}, headers=h, timeout=T).status_code == 422
            ok = requests.post(f"{BASE}/service-partners/me/change-password", json={"current_password": LAB_PW, "new_password": "TEST_Abc12345"}, headers=h, timeout=T)
            assert ok.status_code == 200
            j2 = _otp_login(LAB_EMAIL, "TEST_Abc12345")
            assert j2["must_change_password"] is False
            h2 = {"Authorization": f"Bearer {j2['access_token']}"}
            assert requests.post(f"{BASE}/service-partners/me/change-password", json={"current_password": "TEST_Abc12345", "new_password": LAB_PW}, headers=h2, timeout=T).status_code == 200
        finally:
            from core import hash_password
            run(lambda db: db.service_partner_users.update_one({"email": LAB_EMAIL}, {"$set": {"password_hash": hash_password(LAB_PW), "must_change_password": False}}))

    def test_admin_reset_sets_flag(self):
        try:
            r = requests.post(f"{BASE}/admin/service-partners/{LAB_PID}/reset-password", headers=H("sa"), timeout=T)
            assert r.status_code == 200, r.text
            tmp = r.json()["temporary_password"]
            pu = run(lambda db: db.service_partner_users.find_one({"email": LAB_EMAIL}, {"_id": 0, "must_change_password": 1}))
            assert pu["must_change_password"] is True
            assert _otp_login(LAB_EMAIL, tmp)["must_change_password"] is True
        finally:
            from core import hash_password
            run(lambda db: db.service_partner_users.update_one({"email": LAB_EMAIL}, {"$set": {"password_hash": hash_password(LAB_PW), "must_change_password": False}}))
        assert _otp_login(LAB_EMAIL, LAB_PW)["must_change_password"] is False
