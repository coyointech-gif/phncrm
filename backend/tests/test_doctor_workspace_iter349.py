"""Iter349: Doctor workspace — schedule & availability, follow-ups, Rx builder drafts/finalise, MR numbers, partner Rx lookup."""
import os
import json
import asyncio
import sys
from datetime import datetime, timedelta, timezone, date
import pytest
import requests
from dotenv import load_dotenv

load_dotenv('/app/frontend/.env')
load_dotenv('/app/backend/.env')
sys.path.insert(0, '/app/backend')
BASE = os.environ.get('REACT_APP_BACKEND_URL').rstrip('/') + '/api'
DOC_PID = 'b7f321c1-3c1d-4c91-a21f-7b8e85292b6a'
IST = timezone(timedelta(hours=5, minutes=30))
TODAY = datetime.now(IST).date()
WD = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
T = 60


def tok(n):
    return open(f'/root/{n}_tok.txt').read().strip()


def H(n):
    return {"Authorization": f"Bearer {tok(n)}"}


def run(coro):
    return asyncio.get_event_loop().run_until_complete(coro) if False else asyncio.run(coro)


async def _db(fn):
    from motor.motor_asyncio import AsyncIOMotorClient
    c = AsyncIOMotorClient(os.environ['MONGO_URL'])
    try:
        return await fn(c[os.environ['DB_NAME']])
    finally:
        c.close()


BACKUP = json.load(open('/root/vikram_sched_backup.json'))
SETTINGS = {"modes_enabled": {"clinic": True, "teleconsult": True, "instant": True}, "duration_min": 30, "max_per_session": 12,
            "prevent_double_booking": True, "followup_reminders": True}
CREATED = {"followups": [], "plans": [], "bookings": [], "customers": [], "erx": [], "rx": []}


@pytest.fixture(scope="module", autouse=True)
def restore():
    yield

    async def f(db):
        await db.doctor_schedules.update_one({"partner_id": DOC_PID}, {"$set": {"windows": BACKUP["windows"]},
                                              "$unset": {"breaks": "", "leaves": "", "blocks": "", "settings": "", "availability": ""}})
        await db.doctor_profiles.update_one({"partner_id": DOC_PID}, {"$set": {"consult_duration_min": 30}})
        if CREATED["followups"]:
            await db.care_followups.delete_many({"id": {"$in": CREATED["followups"]}})
        if CREATED["plans"]:
            await db.care_followup_plans.delete_many({"id": {"$in": CREATED["plans"]}})
        for bid in CREATED["bookings"]:
            await db.care_followups.delete_many({"booking_id": bid})
            await db.health_bookings.delete_one({"id": bid})
        for eid in CREATED["erx"]:
            await db.e_prescriptions.delete_one({"id": eid})
            await db.prescriptions.delete_many({"erx_id": eid})
        for cid in CREATED["customers"]:
            await db.customer_alerts.delete_many({"customer_id": cid})
            await db.customers.delete_one({"id": cid})
    run(_db(f))


def _day_with_window(min_offset=10):
    d = TODAY + timedelta(days=min_offset)
    return d


# ---------------- Schedule ----------------
class TestSchedule:
    def test_get_week(self):
        r = requests.get(f"{BASE}/service-partners/me/care/schedule", headers=H("doc"), timeout=T)
        assert r.status_code == 200, r.text
        d = r.json()
        assert len(d["days"]) == 7 and len(d["windows"]) == 7
        assert all(x["status"] in ("available", "busy", "leave", "unavailable") for x in d["days"])
        assert date.fromisoformat(d["week_start"]).weekday() == 0
        assert "_id" not in d

    def test_week_start_param(self):
        ws = (TODAY - timedelta(days=TODAY.weekday()) + timedelta(days=7)).isoformat()
        r = requests.get(f"{BASE}/service-partners/me/care/schedule", params={"week_start": ws}, headers=H("doc"), timeout=T)
        assert r.status_code == 200 and r.json()["days"][0]["date"] == ws

    @pytest.mark.parametrize("wins", [
        [{"weekday": "mon", "start_time": "09:00", "end_time": "12:00", "modes": ["clinic"]}, {"weekday": "mon", "start_time": "11:00", "end_time": "13:00", "modes": ["clinic"]}],
        [{"weekday": "mon", "start_time": "12:00", "end_time": "09:00", "modes": ["clinic"]}],
        [{"weekday": "mon", "start_time": "09:00", "end_time": "12:00", "modes": []}],
        [{"weekday": "xyz", "start_time": "09:00", "end_time": "12:00", "modes": ["clinic"]}],
    ])
    def test_put_invalid_400(self, wins):
        r = requests.put(f"{BASE}/service-partners/me/care/schedule", json={"windows": wins, "breaks": [], "settings": SETTINGS}, headers=H("doc"), timeout=T)
        assert r.status_code == 400, r.text
        g = requests.get(f"{BASE}/service-partners/me/care/schedule", headers=H("doc"), timeout=T).json()
        assert len(g["windows"]) == 7

    def test_break_and_block_hide_slots_and_leave(self):
        # break 10:00-11:00 on a target weekday
        d = TODAY + timedelta(days=10)
        wd = WD[d.weekday()]
        body = {"windows": BACKUP["windows"], "breaks": [{"weekday": wd, "start_time": "10:00", "end_time": "11:00"}], "settings": SETTINGS}
        r = requests.put(f"{BASE}/service-partners/me/care/schedule", json=body, headers=H("doc"), timeout=T)
        assert r.status_code == 200, r.text
        assert len(r.json()["breaks"]) == 1
        s = requests.get(f"{BASE}/me/health/doctors/{DOC_PID}/slots", params={"from_date": d.isoformat(), "days": 1}, headers=H("cust"), timeout=T).json()
        times = [x["time"] for dd in s["days"] for x in dd["slots"]]
        assert times and not any("10:00" <= t < "11:00" for t in times), times
        # block 11:00-12:00
        b = requests.post(f"{BASE}/service-partners/me/care/schedule/blocks", json={"date": d.isoformat(), "start_time": "11:00", "end_time": "12:00", "reason": "TEST_block"}, headers=H("doc"), timeout=T)
        assert b.status_code == 200, b.text
        s = requests.get(f"{BASE}/me/health/doctors/{DOC_PID}/slots", params={"from_date": d.isoformat(), "days": 1}, headers=H("cust"), timeout=T).json()
        times = [x["time"] for dd in s["days"] for x in dd["slots"]]
        assert not any("11:00" <= t < "12:00" for t in times), times
        bk = requests.post(f"{BASE}/me/health/doctors/book", json={"partner_id": DOC_PID, "mode": "clinic", "slot_date": d.isoformat(), "slot_time": "10:30", "patient_name": "TEST_x"}, headers=H("cust"), timeout=T)
        assert bk.status_code == 409, bk.text
        assert requests.delete(f"{BASE}/service-partners/me/care/schedule/blocks/{b.json()['id']}", headers=H("doc"), timeout=T).status_code == 200
        # leave
        past = requests.post(f"{BASE}/service-partners/me/care/schedule/leaves", json={"from_date": (TODAY - timedelta(days=1)).isoformat(), "to_date": d.isoformat()}, headers=H("doc"), timeout=T)
        assert past.status_code == 400
        inv = requests.post(f"{BASE}/service-partners/me/care/schedule/leaves", json={"from_date": d.isoformat(), "to_date": (d - timedelta(days=1)).isoformat()}, headers=H("doc"), timeout=T)
        assert inv.status_code == 400
        lv = requests.post(f"{BASE}/service-partners/me/care/schedule/leaves", json={"from_date": d.isoformat(), "to_date": d.isoformat(), "reason": "TEST_leave"}, headers=H("doc"), timeout=T)
        assert lv.status_code == 200, lv.text
        lid = lv.json()["leave"]["id"]
        ws = (d - timedelta(days=d.weekday())).isoformat()
        g = requests.get(f"{BASE}/service-partners/me/care/schedule", params={"week_start": ws}, headers=H("doc"), timeout=T).json()
        day = [x for x in g["days"] if x["date"] == d.isoformat()][0]
        assert day["status"] == "leave" and day["leave"] == "TEST_leave" and g["leave_days"] == 1
        s = requests.get(f"{BASE}/me/health/doctors/{DOC_PID}/slots", params={"from_date": d.isoformat(), "days": 1}, headers=H("cust"), timeout=T).json()
        assert s["days"] == []
        bk = requests.post(f"{BASE}/me/health/doctors/book", json={"partner_id": DOC_PID, "mode": "clinic", "slot_date": d.isoformat(), "slot_time": "09:00", "patient_name": "TEST_x"}, headers=H("cust"), timeout=T)
        assert bk.status_code == 409, bk.text
        assert requests.delete(f"{BASE}/service-partners/me/care/schedule/leaves/{lid}", headers=H("doc"), timeout=T).status_code == 200
        g = requests.get(f"{BASE}/service-partners/me/care/schedule", headers=H("doc"), timeout=T).json()
        assert not any(x["id"] == lid for x in g["leaves"])

    def test_copy_and_restore(self):
        body = {"windows": [w for w in BACKUP["windows"] if w["weekday"] != "sun"] + [{"weekday": "sun", "start_time": "15:00", "end_time": "17:00", "modes": ["teleconsult"]}], "breaks": [], "settings": SETTINGS}
        assert requests.put(f"{BASE}/service-partners/me/care/schedule", json=body, headers=H("doc"), timeout=T).status_code == 200
        r = requests.post(f"{BASE}/service-partners/me/care/schedule/copy", json={"from_day": "sun", "to_days": ["sat"]}, headers=H("doc"), timeout=T)
        assert r.status_code == 200
        g = requests.get(f"{BASE}/service-partners/me/care/schedule", headers=H("doc"), timeout=T).json()
        sat = [w for w in g["windows"] if w["weekday"] == "sat"]
        assert len(sat) == 1 and sat[0]["start_time"] == "15:00"
        assert requests.post(f"{BASE}/service-partners/me/care/schedule/copy", json={"from_day": "x", "to_days": ["sat"]}, headers=H("doc"), timeout=T).status_code == 400
        r = requests.put(f"{BASE}/service-partners/me/care/schedule", json={"windows": BACKUP["windows"], "breaks": [], "settings": SETTINGS}, headers=H("doc"), timeout=T)
        assert len(r.json()["windows"]) == 7

    def test_mode_toggle_persist(self):
        st = {**SETTINGS, "modes_enabled": {"clinic": True, "teleconsult": False, "instant": True}}
        r = requests.put(f"{BASE}/service-partners/me/care/schedule", json={"windows": BACKUP["windows"], "breaks": [], "settings": st}, headers=H("doc"), timeout=T)
        assert r.status_code == 200
        g = requests.get(f"{BASE}/service-partners/me/care/schedule", headers=H("doc"), timeout=T).json()
        assert g["settings"]["modes_enabled"]["teleconsult"] is False
        d = TODAY + timedelta(days=10)
        s = requests.get(f"{BASE}/me/health/doctors/{DOC_PID}/slots", params={"from_date": d.isoformat(), "days": 1, "mode": "teleconsult"}, headers=H("cust"), timeout=T).json()
        assert s["days"] == []
        requests.put(f"{BASE}/service-partners/me/care/schedule", json={"windows": BACKUP["windows"], "breaks": [], "settings": SETTINGS}, headers=H("doc"), timeout=T)

    def test_availability(self):
        assert requests.put(f"{BASE}/service-partners/me/care/schedule/availability", json={"availability": "nope"}, headers=H("doc"), timeout=T).status_code == 400
        assert requests.put(f"{BASE}/service-partners/me/care/schedule/availability", json={"availability": "busy"}, headers=H("doc"), timeout=T).status_code == 200
        assert requests.get(f"{BASE}/service-partners/me/care/schedule", headers=H("doc"), timeout=T).json()["availability"] == "busy"
        requests.put(f"{BASE}/service-partners/me/care/schedule/availability", json={"availability": "available"}, headers=H("doc"), timeout=T)


# ---------------- Access control ----------------
class TestAccess:
    @pytest.mark.parametrize("m,url", [("get", "/service-partners/me/care/schedule"), ("get", "/service-partners/me/care/followups"),
                                       ("get", "/service-partners/me/care/consults/bc24bdfa-a8b8-4bf2-b78d-b52476207c10/rx-builder"),
                                       ("put", "/service-partners/me/care/consults/bc24bdfa-a8b8-4bf2-b78d-b52476207c10/rx-draft")])
    def test_op_desk_403(self, m, url):
        r = getattr(requests, m)(f"{BASE}{url}", headers=H("op"), json={} if m == "put" else None, timeout=T)
        assert r.status_code == 403, r.text

    def test_pharmacy_cannot_schedule(self):
        assert requests.get(f"{BASE}/service-partners/me/care/schedule", headers=H("ph"), timeout=T).status_code == 403

    def test_doctor_rx_lookup_403(self):
        assert requests.post(f"{BASE}/service-partners/me/rx-lookup", json={"query": "9000000003"}, headers=H("doc"), timeout=T).status_code == 403
        assert requests.post(f"{BASE}/service-partners/me/rx-lookup", json={"query": "9000000003"}, headers=H("eq"), timeout=T).status_code == 403


# ---------------- Follow-ups ----------------
class TestFollowups:
    def test_list(self):
        r = requests.get(f"{BASE}/service-partners/me/care/followups", headers=H("doc"), timeout=T)
        assert r.status_code == 200
        d = r.json()
        assert set(d["stats"]) >= {"due_today", "upcoming", "overdue", "completed", "missed", "total"}
        assert any(x["patient_name"] == "Cash Test" and x["due_date"] == "2026-12-28" for x in d["items"])

    def test_crud(self):
        past = requests.post(f"{BASE}/service-partners/me/care/followups", json={"patient_name": "TEST_FU", "reason": "BP check", "due_date": (TODAY - timedelta(days=1)).isoformat()}, headers=H("doc"), timeout=T)
        assert past.status_code == 400
        nod = requests.post(f"{BASE}/service-partners/me/care/followups", json={"patient_name": "TEST_FU", "reason": "BP check"}, headers=H("doc"), timeout=T)
        assert nod.status_code == 400
        r = requests.post(f"{BASE}/service-partners/me/care/followups", json={"patient_name": "TEST_FU", "reason": "BP check", "phone": "9000000003", "due_date": (TODAY + timedelta(days=3)).isoformat()}, headers=H("doc"), timeout=T)
        assert r.status_code == 200, r.text
        f = r.json()
        CREATED["followups"].append(f["id"])
        assert f["customer_id"] == "9f103415-cc63-4ebe-8092-111f59456563"
        l = requests.get(f"{BASE}/service-partners/me/care/followups", params={"tab": "upcoming", "q": "TEST_FU"}, headers=H("doc"), timeout=T).json()
        assert [x["id"] for x in l["items"]] == [f["id"]] and l["items"][0]["state"] == "upcoming"
        bad = requests.post(f"{BASE}/service-partners/me/care/followups/{f['id']}/status", json={"status": "reschedule", "reschedule_date": "2020-01-01"}, headers=H("doc"), timeout=T)
        assert bad.status_code == 400
        assert requests.post(f"{BASE}/service-partners/me/care/followups/{f['id']}/status", json={"status": "reschedule", "reschedule_date": TODAY.isoformat()}, headers=H("doc"), timeout=T).status_code == 200
        l = requests.get(f"{BASE}/service-partners/me/care/followups", params={"tab": "due_today", "q": "TEST_FU"}, headers=H("doc"), timeout=T).json()
        assert len(l["items"]) == 1
        assert requests.post(f"{BASE}/service-partners/me/care/followups/{f['id']}/status", json={"status": "missed"}, headers=H("doc"), timeout=T).status_code == 200
        assert requests.post(f"{BASE}/service-partners/me/care/followups/{f['id']}/status", json={"status": "completed"}, headers=H("doc"), timeout=T).status_code == 200
        l = requests.get(f"{BASE}/service-partners/me/care/followups", params={"tab": "completed", "q": "TEST_FU"}, headers=H("doc"), timeout=T).json()
        assert len(l["items"]) == 1
        assert requests.post(f"{BASE}/service-partners/me/care/followups/{f['id']}/status", json={"status": "weird"}, headers=H("doc"), timeout=T).status_code == 400
        assert requests.post(f"{BASE}/service-partners/me/care/followups/nope/status", json={"status": "completed"}, headers=H("doc"), timeout=T).status_code == 404

    def test_plans_and_reminders(self):
        r = requests.post(f"{BASE}/service-partners/me/care/followups/plans", json={"name": "TEST_plan", "every_days": 14}, headers=H("doc"), timeout=T)
        assert r.status_code == 200
        pid = r.json()["id"]
        CREATED["plans"].append(pid)
        f = requests.post(f"{BASE}/service-partners/me/care/followups", json={"patient_name": "TEST_FU2", "reason": "Review", "plan_id": pid}, headers=H("doc"), timeout=T)
        assert f.status_code == 200 and f.json()["due_date"] == (TODAY + timedelta(days=14)).isoformat()
        CREATED["followups"].append(f.json()["id"])
        assert requests.post(f"{BASE}/service-partners/me/care/followups/plans", json={"name": "T", "every_days": 0}, headers=H("doc"), timeout=T).status_code == 422
        assert requests.delete(f"{BASE}/service-partners/me/care/followups/plans/{pid}", headers=H("doc"), timeout=T).status_code == 200
        l = requests.get(f"{BASE}/service-partners/me/care/followups", headers=H("doc"), timeout=T).json()
        assert not any(p["id"] == pid for p in l["plans"])
        assert requests.put(f"{BASE}/service-partners/me/care/followups/reminders", json={"enabled": False}, headers=H("doc"), timeout=T).status_code == 200
        assert requests.get(f"{BASE}/service-partners/me/care/followups", headers=H("doc"), timeout=T).json()["reminders"] is False
        requests.put(f"{BASE}/service-partners/me/care/followups/reminders", json={"enabled": True}, headers=H("doc"), timeout=T)


# ---------------- Rx builder + finalise + lookup ----------------
PHONE = "9000099349"


@pytest.fixture(scope="class")
def walkin():
    async def f(db):
        assert not await db.customers.find_one({"phone": {"$regex": PHONE + "$"}})
        src = await db.health_bookings.find_one({"id": "bc24bdfa-a8b8-4bf2-b78d-b52476207c10"}, {"_id": 0})
        import uuid
        b = {**src, "id": str(uuid.uuid4()), "no": "TEST-DOC-349", "customer_id": None, "customer_phone": PHONE,
             "details": {**src["details"], "patient_name": "TEST_Walkin349", "erx_id": None, "rx_draft": None, "rx_versions": []}}
        await db.health_bookings.insert_one(b)
        return b["id"]
    bid = run(_db(f))
    CREATED["bookings"].append(bid)
    return bid


class TestRx:
    def test_flow(self, walkin):
        bid = walkin
        g = requests.get(f"{BASE}/service-partners/me/care/consults/{bid}/rx-builder", headers=H("doc"), timeout=T)
        assert g.status_code == 200, g.text
        assert g.json()["booking"]["patient_name"] == "TEST_Walkin349" and g.json()["final"] is None
        d1 = requests.put(f"{BASE}/service-partners/me/care/consults/{bid}/rx-draft", json={"diagnosis": "TEST dx"}, headers=H("doc"), timeout=T)
        d2 = requests.put(f"{BASE}/service-partners/me/care/consults/{bid}/rx-draft", json={"diagnosis": "TEST dx2"}, headers=H("doc"), timeout=T)
        assert d1.json()["version"]["version"] == "v1.0" and d2.json()["version"]["version"] == "v1.1"
        g = requests.get(f"{BASE}/service-partners/me/care/consults/{bid}/rx-builder", headers=H("doc"), timeout=T).json()
        assert g["draft"]["diagnosis"] == "TEST dx2" and len(g["versions"]) == 2
        empty = requests.post(f"{BASE}/service-partners/me/care/consults/{bid}/prescription", json={"diagnosis": "x"}, headers=H("doc"), timeout=T)
        assert empty.status_code == 400
        pastfu = requests.post(f"{BASE}/service-partners/me/care/consults/{bid}/prescription", json={"diagnosis": "x", "advice": "rest", "followup_date": "2020-01-01"}, headers=H("doc"), timeout=T)
        assert pastfu.status_code == 400
        fu = (TODAY + timedelta(days=7)).isoformat()
        body = {"diagnosis": "TEST Fever", "medicines": [{"name": "Dolo 650 Tablet", "strength": "650mg", "dose": "1-0-1", "food": "after", "days": 3, "qty": 6, "route": "oral"}],
                "tests": ["Complete Blood Count (CBC)"], "advice": "Rest", "followup_date": fu}
        r = requests.post(f"{BASE}/service-partners/me/care/consults/{bid}/prescription", json=body, headers=H("doc"), timeout=T)
        assert r.status_code == 200, r.text
        e = r.json()
        CREATED["erx"].append(e["id"])
        assert e["rx_no"].startswith("ERX-") and e["customer_id"] and e["medicines"][0]["food"] == "after"
        assert len(e["audit"]) == 3

        async def chk(db):
            c = await db.customers.find_one({"id": e["customer_id"]}, {"_id": 0})
            m = await db.prescriptions.find_one({"erx_id": e["id"]}, {"_id": 0})
            f = await db.care_followups.find_one({"erx_id": e["id"]}, {"_id": 0})
            b = await db.health_bookings.find_one({"id": bid}, {"_id": 0})
            return c, m, f, b
        c, m, f, b = run(_db(chk))
        CREATED["customers"].append(c["id"])
        assert c["status"] == "health_only" and c["mr_no"].startswith("MR") and c["phone"].endswith(PHONE)
        assert m and m["customer_id"] == c["id"] and m["items"][0]["name"].startswith("Dolo")
        assert f and f["due_date"] == fu and f["customer_id"] == c["id"]
        assert b["customer_id"] == c["id"] and b["status"] == "completed"
        g = requests.get(f"{BASE}/service-partners/me/care/consults/{bid}/rx-builder", headers=H("doc"), timeout=T).json()
        assert g["final"]["id"] == e["id"] and g["customer"]["mr_no"] == c["mr_no"]
        assert requests.put(f"{BASE}/service-partners/me/care/consults/{bid}/rx-draft", json={"diagnosis": "late"}, headers=H("doc"), timeout=T).status_code == 409
        pdf = requests.get(f"{BASE}/service-partners/me/care/rx/{e['id']}/pdf", headers=H("doc"), timeout=T)
        assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
        # lookup — pharmacy by phone sees medicines only
        ph = requests.post(f"{BASE}/service-partners/me/rx-lookup", json={"query": PHONE}, headers=H("ph"), timeout=T)
        assert ph.status_code == 200, ph.text
        pj = ph.json()
        assert pj["kind"] == "pharmacy" and pj["patient"]["mr_no"] == c["mr_no"] and pj["patient"]["phone"].endswith("9349") and "•" in pj["patient"]["phone"]
        assert pj["prescriptions"][0]["items"][0]["name"] == "Dolo 650 Tablet"
        lb = requests.post(f"{BASE}/service-partners/me/rx-lookup", json={"query": c["mr_no"].lower()}, headers=H("lab"), timeout=T).json()
        assert lb["kind"] == "lab" and [i["name"] for i in lb["prescriptions"][0]["items"]] == ["Complete Blood Count (CBC)"]
        assert "dose" not in json.dumps(lb)

        async def audit(db):
            return await db.audit_logs.count_documents({"action": "rx.lookup", "target": c["id"]})
        assert run(_db(audit)) >= 2
        # BUG CHECK: second finalise should be rejected (409) instead of issuing a duplicate ERX
        r2 = requests.post(f"{BASE}/service-partners/me/care/consults/{bid}/prescription", json=body, headers=H("doc"), timeout=T)
        if r2.status_code == 200:
            CREATED["erx"].append(r2.json()["id"])
        assert r2.status_code == 409, f"Duplicate finalise allowed: {r2.status_code}"

    def test_already_final_draft_409(self):
        r = requests.put(f"{BASE}/service-partners/me/care/consults/03dc6f75-857d-4f59-bb13-9f04fca6b691/rx-draft", json={"diagnosis": "x"}, headers=H("doc"), timeout=T)
        assert r.status_code == 409

    def test_lookup_existing_and_errors(self):
        ph = requests.post(f"{BASE}/service-partners/me/rx-lookup", json={"query": "9000000003"}, headers=H("ph"), timeout=T)
        assert ph.status_code == 200 and ph.json()["patient"]["mr_no"] == "MR0002115"
        lb = requests.post(f"{BASE}/service-partners/me/rx-lookup", json={"query": "MR0002115"}, headers=H("lab"), timeout=T)
        assert lb.status_code == 200
        for p in lb.json()["prescriptions"]:
            assert all("name" in i and "dose" not in i for i in p["items"])
        assert requests.post(f"{BASE}/service-partners/me/rx-lookup", json={"query": "MR9999999"}, headers=H("ph"), timeout=T).status_code == 404
        assert requests.post(f"{BASE}/service-partners/me/rx-lookup", json={"query": "9999900000"}, headers=H("ph"), timeout=T).status_code == 404
        assert requests.post(f"{BASE}/service-partners/me/rx-lookup", json={"query": "12345"}, headers=H("ph"), timeout=T).status_code == 400

    def test_customer_mr(self):
        r = requests.get(f"{BASE}/me/mr", headers=H("cust"), timeout=T)
        assert r.status_code == 200 and r.json()["mr_no"].startswith("MR")
        assert requests.get(f"{BASE}/me/mr", timeout=T).status_code in (401, 403)
