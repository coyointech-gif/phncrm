# Rescigo Care Phase 2 regression: partner dashboards, vitals/notes, e-Rx PDF, health timeline share, OP desk staff, Google Meet, queue, 15-min reminder
import asyncio
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
sys.path.insert(0, "/app/backend")
BASE = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/") + "/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
DOC_PID = "b7f321c1-3c1d-4c91-a21f-7b8e85292b6a"
TEN = "tenant_rescigo_default"
IST = timezone(timedelta(hours=5, minutes=30))
T = 60
P = f"{BASE}/service-partners/me/care"


def _h(tok):
    return {"Authorization": f"Bearer {tok}"}


CJ = json.load(open("/root/ctok2.json"))
CU = _h(CJ["token"])
CID = CJ["user"]["id"]
DR = _h(open("/root/doc_tok.txt").read().strip())
PH = _h(open("/root/ph_tok.txt").read().strip())
LAB = _h(open("/root/lab_tok.txt").read().strip())
STATE = {"bookings": [], "erx": [], "rx": [], "staff": [], "shares": [], "customers": [], "alerts": []}


def _mint_partner(uid, pid, email):
    import service_partners_routes as spr
    return spr.create_service_partner_token(uid, pid, email, TEN)


def _mint_customer(cid, phone):
    import jwt
    from core import _secret, JWT_ALGORITHM
    return jwt.encode({"sub": cid, "phone": phone, "tenant_id": TEN, "type": "customer",
                       "exp": datetime.now(timezone.utc) + timedelta(hours=2)}, _secret(), algorithm=JWT_ALGORITHM)


OPU = mdb.service_partner_users.find_one({"email": "opdesk.test@rescigo.in"}, {"_id": 0})
OP = _h(_mint_partner(OPU["id"], OPU["partner_id"], OPU["email"]))


def _now():
    return datetime.now(IST)


def _mk_booking(mode="teleconsult", slot_time=None, slot_date=None, status="confirmed"):
    bid = "TEST_c2_" + uuid.uuid4().hex[:10]
    n = _now()
    mdb.health_bookings.insert_one({"id": bid, "no": "TEST-DOC-" + bid[-6:], "tenant_id": TEN, "partner_id": DOC_PID, "partner_name": "Dr. Vikram Iyer",
                                    "customer_id": CID, "type": "doctor", "status": status, "amount": 500, "payment_status": "paid",
                                    "details": {"mode": mode, "slot_date": slot_date or n.strftime("%Y-%m-%d"),
                                                "slot_time": slot_time or (n + timedelta(hours=2)).strftime("%H:%M"), "patient_name": "TEST_Pat2"},
                                    "timeline": [], "created_at": datetime.now(timezone.utc).isoformat()})
    STATE["bookings"].append(bid)
    return bid


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    for b in STATE["bookings"]:
        mdb.health_bookings.delete_one({"id": b})
        mdb.customer_alerts.delete_many({"ref_id": b})
        mdb.customer_notifications.delete_many({"ref_id": b})
    for e in STATE["erx"]:
        mdb.e_prescriptions.delete_one({"id": e})
    for r in STATE["rx"]:
        mdb.prescriptions.delete_one({"id": r})
    for s in STATE["staff"]:
        mdb.service_partner_users.delete_one({"id": s})
    for t in STATE["shares"]:
        mdb.health_shares.delete_one({"token": t})
    for c in STATE["customers"]:
        mdb.customers.delete_one({"id": c})


# Dashboards
class TestDashboards:
    def test_doctor(self):
        bid = _mk_booking()
        r = requests.get(f"{P}/dashboard", headers=DR, timeout=T)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["kind"] == "doctor"
        for k in ("stats", "today", "earnings", "profile"):
            assert k in d
        assert d["stats"]["video"] >= 1 and any(t["id"] == bid for t in d["today"])
        assert {"gross", "net", "commission"} <= set(d["earnings"])

    def test_pharmacy(self):
        r = requests.get(f"{P}/dashboard", headers=PH, timeout=T)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["kind"] == "pharmacy" and "stats" in d and len(d["sales_trend"]) == 7 and "earnings" in d

    def test_lab(self):
        r = requests.get(f"{P}/dashboard", headers=LAB, timeout=T)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["kind"] == "lab"
        for k in ("stats", "collection", "tat_hours", "trend", "recent", "earnings"):
            assert k in d
        assert len(d["trend"]) == 7

    def test_opdesk_dashboard(self):
        r = requests.get(f"{P}/dashboard", headers=OP, timeout=T)
        assert r.status_code == 200 and r.json()["role"] == "op_desk"


# Vitals & clinical notes + e-Rx with vitals + PDF
class TestClinicalAndPdf:
    def test_vitals_roundtrip(self):
        bid = _mk_booking()
        STATE["vbid"] = bid
        body = {"bp": "120/80", "pulse": 72, "temp": 98.6, "spo2": 98, "weight": 70, "sugar": 110, "notes": "TEST_notes"}
        r = requests.put(f"{P}/consults/{bid}/clinical", json=body, headers=DR, timeout=T)
        assert r.status_code == 200, r.text
        g = requests.get(f"{P}/consults/{bid}/clinical", headers=DR, timeout=T).json()
        assert g["vitals"]["bp"] == "120/80" and g["vitals"]["pulse"] == 72 and g["notes"] == "TEST_notes"

    @pytest.mark.parametrize("bad", [{"pulse": 10}, {"temp": 120}, {"spo2": 101}, {"weight": 0}, {"sugar": 900}, {"bp": "x" * 13}])
    def test_vitals_invalid(self, bad):
        r = requests.put(f"{P}/consults/{STATE['vbid']}/clinical", json=bad, headers=DR, timeout=T)
        assert r.status_code == 422

    def test_vitals_404(self):
        assert requests.put(f"{P}/consults/nope/clinical", json={"pulse": 70}, headers=DR, timeout=T).status_code == 404

    def test_erx_contains_vitals_and_pdf(self):
        bid = STATE["vbid"]
        r = requests.post(f"{P}/consults/{bid}/prescription", json={"diagnosis": "TEST_dx2",
                          "medicines": [{"name": "TEST_Para", "strength": "500mg", "dose": "1-0-1", "days": 3, "qty": 6}]}, headers=DR, timeout=T)
        assert r.status_code == 200, r.text
        e = r.json()
        STATE["erx"].append(e["id"])
        STATE["eid"] = e["id"]
        assert e["vitals"]["bp"] == "120/80" and e.get("notes") == "TEST_notes"
        rx = mdb.prescriptions.find_one({"erx_id": e["id"]}, {"_id": 0, "id": 1})
        if rx:
            STATE["rx"].append(rx["id"])
        c = requests.get(f"{BASE}/me/care/rx/{e['id']}/pdf", headers=CU, timeout=T)
        assert c.status_code == 200 and c.headers["content-type"].startswith("application/pdf") and c.content[:4] == b"%PDF"
        d = requests.get(f"{P}/rx/{e['id']}/pdf", headers=DR, timeout=T)
        assert d.status_code == 200 and d.content[:4] == b"%PDF"

    def test_pdf_other_customer_404(self):
        cid = "TEST_cust_" + uuid.uuid4().hex[:8]
        mdb.customers.insert_one({"id": cid, "tenant_id": TEN, "phone": "9000000123", "name": "TEST_Other", "created_at": datetime.now(timezone.utc).isoformat()})
        STATE["customers"].append(cid)
        tok = _h(_mint_customer(cid, "9000000123"))
        assert requests.get(f"{BASE}/me/care/rx/{STATE['eid']}/pdf", headers=tok, timeout=T).status_code == 404
        assert requests.get(f"{BASE}/me/care/rx/{STATE['eid']}/pdf", timeout=T).status_code == 401
        assert requests.get(f"{P}/rx/{STATE['eid']}/pdf", headers=PH, timeout=T).status_code in (403, 404)


# Timeline + share
class TestTimeline:
    def test_timeline_share_revoke(self):
        r = requests.get(f"{BASE}/me/care/timeline", headers=CU, timeout=T)
        assert r.status_code == 200 and isinstance(r.json()["events"], list)
        assert requests.post(f"{BASE}/me/care/timeline/share", json={"days": 31}, headers=CU, timeout=T).status_code == 422
        s = requests.post(f"{BASE}/me/care/timeline/share", json={"days": 3}, headers=CU, timeout=T)
        assert s.status_code == 200
        tok = s.json()["token"]
        STATE["shares"].append(tok)
        assert tok in [x["token"] for x in requests.get(f"{BASE}/me/care/timeline", headers=CU, timeout=T).json()["shares"]]
        pub = requests.get(f"{BASE}/public/health-share/{tok}", timeout=T)
        assert pub.status_code == 200 and "events" in pub.json()
        assert all("erx_id" not in e for e in pub.json()["events"])
        assert requests.delete(f"{BASE}/me/care/timeline/share/{tok}", headers=CU, timeout=T).status_code == 200
        assert requests.get(f"{BASE}/public/health-share/{tok}", timeout=T).status_code == 404


# OP desk staff + guards
class TestStaff:
    def test_staff_crud(self):
        email = f"test_{uuid.uuid4().hex[:8]}@example.com"
        r = requests.post(f"{P}/staff", json={"name": "TEST_Desk", "email": email}, headers=DR, timeout=T)
        assert r.status_code == 200, r.text
        uid = r.json()["id"]
        STATE["staff"].append(uid)
        assert r.json()["role"] == "op_desk"
        assert requests.post(f"{P}/staff", json={"name": "TEST_Desk", "email": email}, headers=DR, timeout=T).status_code == 409
        assert requests.post(f"{P}/staff", json={"name": "T", "email": "bad"}, headers=DR, timeout=T).status_code == 422
        assert any(s["id"] == uid for s in requests.get(f"{P}/staff", headers=DR, timeout=T).json()["staff"])
        assert requests.delete(f"{P}/staff/{uid}", headers=DR, timeout=T).status_code == 200
        assert mdb.service_partner_users.find_one({"id": uid})["is_active"] is False
        assert requests.delete(f"{P}/staff/nope", headers=DR, timeout=T).status_code == 404

    def test_opdesk_queue_allowed(self):
        assert requests.get(f"{P}/queue", headers=OP, timeout=T).status_code == 200
        bid = _mk_booking(mode="clinic")
        r = requests.post(f"{P}/queue", json={"action": "status", "booking_id": bid, "status": "checked_in"}, headers=OP, timeout=T)
        assert r.status_code == 200, r.text
        assert mdb.health_bookings.find_one({"id": bid})["details"].get("checked_in_at")
        r = requests.post(f"{P}/queue", json={"action": "status", "booking_id": bid, "status": "in_consult"}, headers=OP, timeout=T)
        assert r.status_code == 200
        tok = mdb.health_bookings.find_one({"id": bid})["details"]["token_no"]
        assert r.json()["state"]["now_serving"] == tok

    def test_opdesk_forbidden(self):
        bid = _mk_booking()
        assert requests.get(f"{P}/calls/{bid}", headers=OP, timeout=T).status_code == 403
        assert requests.post(f"{P}/consults/{bid}/prescription", json={"advice": "x"}, headers=OP, timeout=T).status_code == 403
        assert requests.get(f"{P}/consults/{bid}/clinical", headers=OP, timeout=T).status_code == 403
        assert requests.put(f"{P}/consults/{bid}/clinical", json={"pulse": 70}, headers=OP, timeout=T).status_code == 403
        assert requests.get(f"{P}/staff", headers=OP, timeout=T).status_code == 403
        assert requests.post(f"{P}/staff", json={"name": "TEST_x", "email": "test_x@example.com"}, headers=OP, timeout=T).status_code == 403


# Google Meet not configured
class TestGoogle:
    def test_status_and_connect(self):
        r = requests.get(f"{P}/google/status", headers=DR, timeout=T)
        assert r.status_code == 200 and r.json()["configured"] is False
        c = requests.post(f"{P}/google/connect", headers=DR, timeout=T)
        assert c.status_code == 503 and "Google" in c.json()["detail"]
        bid = _mk_booking()
        m = requests.post(f"{P}/consults/{bid}/meet", headers=DR, timeout=T)
        assert m.status_code in (400, 503)


# 15-minute reminder
class TestReminder:
    def test_sweep(self):
        n = _now() + timedelta(minutes=10)
        bid = _mk_booking(slot_date=n.strftime("%Y-%m-%d"), slot_time=n.strftime("%H:%M"))
        far = _mk_booking(slot_time=(_now() + timedelta(hours=3)).strftime("%H:%M"))
        import care2_routes
        asyncio.run(care2_routes.reminder_sweep())
        assert mdb.health_bookings.find_one({"id": bid})["details"].get("reminded_15") is True
        assert not mdb.health_bookings.find_one({"id": far})["details"].get("reminded_15")
        found = [c for c in mdb.list_collection_names() if mdb[c].find_one({"ref_id": bid, "customer_id": CID})]
        assert found, "no customer alert created"
