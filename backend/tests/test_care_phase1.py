# Rescigo Care Phase 1 regression: settings, consult-now pool, call signalling/chat/files, e-Rx, Rx quote→order, OP queue, ops board
import io
import json
import os
from datetime import datetime, timedelta, timezone

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/") + "/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
DOC_PID = "b7f321c1-3c1d-4c91-a21f-7b8e85292b6a"
PH_PID = "2954eaef-0159-48e9-a3a6-c9c4f4cb81b4"
T = 60


def _h(tok):
    return {"Authorization": f"Bearer {tok}"}


SA = _h(open("/root/sa_tok.txt").read().strip())
CJ = json.load(open("/root/ctok2.json"))
CU = _h(CJ["token"])
CID = CJ["user"]["id"]
DR = _h(open("/root/doc_tok.txt").read().strip())
PH = _h(open("/root/ph_tok.txt").read().strip())
STATE = {"bookings": [], "orders": [], "rx": [], "erx": []}


def _today():
    return datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d")


def _pay(bid):
    mdb.health_bookings.update_one({"id": bid}, {"$set": {"payment_status": "paid", "paid_at": datetime.now(timezone.utc).isoformat()}})


def _wallet():
    r = requests.get(f"{BASE}/me/wallet", headers=CU, timeout=T)
    return r.json().get("balance") if r.ok else None


def _instant(sym="TEST_chest pain"):
    r = requests.post(f"{BASE}/me/care/instant", json={"specialty": "Cardiology", "symptoms": sym}, headers=CU, timeout=T)
    assert r.status_code == 200, r.text
    b = r.json()
    STATE["bookings"].append(b["id"])
    assert b["status"] == "searching" and b["payment_status"] == "pending"
    return b


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    requests.put(f"{BASE}/crm/care/settings", json={"instant_wait_min": 5}, headers=SA, timeout=T)
    for b in STATE["bookings"]:
        mdb.health_bookings.delete_one({"id": b})
        mdb.care_signals.delete_many({"booking_id": b})
        mdb.care_chat.delete_many({"booking_id": b})
    for o in STATE["orders"]:
        mdb.partner_orders.delete_one({"id": o})
    for r in STATE["rx"]:
        mdb.prescriptions.delete_one({"id": r})
    for e in STATE["erx"]:
        mdb.e_prescriptions.delete_one({"id": e})


# Settings
class TestSettings:
    def test_get(self):
        r = requests.get(f"{BASE}/crm/care/settings", headers=SA, timeout=T)
        assert r.status_code == 200 and "Cardiology" in r.json()["instant_specialties"]

    @pytest.mark.parametrize("body", [{"instant_wait_min": 61}, {"instant_wait_min": -1}, {"gst_rate": 29}, {"video_provider": "zoom"}])
    def test_validation(self, body):
        r = requests.put(f"{BASE}/crm/care/settings", json=body, headers=SA, timeout=T)
        assert r.status_code == 400, r.text

    def test_non_numeric_wait(self):
        r = requests.put(f"{BASE}/crm/care/settings", json={"instant_wait_min": "abc"}, headers=SA, timeout=T)
        assert r.status_code in (400, 422), f"{r.status_code} {r.text[:200]}"

    def test_save_valid(self):
        r = requests.put(f"{BASE}/crm/care/settings", json={"video_provider": "builtin", "gst_rate": 18}, headers=SA, timeout=T)
        assert r.status_code == 200 and r.json()["gst_rate"] == 18

    def test_customer_forbidden(self):
        assert requests.get(f"{BASE}/crm/care/settings", headers=CU, timeout=T).status_code in (401, 403)


# Consult now pool
class TestInstant:
    def test_flow_accept_and_double_accept(self):
        r = requests.post(f"{BASE}/service-partners/me/care/online", json={"online": True}, headers=DR, timeout=T)
        assert r.status_code == 200 and r.json()["online"] is True
        meta = requests.get(f"{BASE}/me/care/instant/meta", headers=CU, timeout=T).json()
        card = next(s for s in meta["specialties"] if s["name"] == "Cardiology")
        assert card["online"] >= 1
        b = _instant()
        inc = requests.get(f"{BASE}/service-partners/me/care/instant/incoming", headers=DR, timeout=T).json()
        assert b["id"] not in [x["id"] for x in inc["incoming"]], "unpaid booking must not ring doctors"
        _pay(b["id"])
        inc = requests.get(f"{BASE}/service-partners/me/care/instant/incoming", headers=DR, timeout=T).json()
        assert b["id"] in [x["id"] for x in inc["incoming"]]
        r = requests.post(f"{BASE}/service-partners/me/care/instant/{b['id']}/accept", headers=DR, timeout=T)
        assert r.status_code == 200
        st = requests.get(f"{BASE}/me/care/instant/{b['id']}", headers=CU, timeout=T).json()
        assert st["status"] == "confirmed" and st["partner_id"] == DOC_PID
        r = requests.post(f"{BASE}/service-partners/me/care/instant/{b['id']}/accept", headers=DR, timeout=T)
        assert r.status_code == 409
        STATE["call_bid"] = b["id"]

    def test_cancel_refunds_wallet(self):
        b = _instant()
        _pay(b["id"])
        w0 = _wallet()
        r = requests.post(f"{BASE}/me/care/instant/{b['id']}/cancel", headers=CU, timeout=T)
        assert r.status_code == 200
        d = mdb.health_bookings.find_one({"id": b["id"]})
        assert d["status"] == "cancelled" and d["payment_status"] == "refunded" and d["refund"]["amount"] == int(b["amount"])
        if w0 is not None:
            assert _wallet() == w0 + int(b["amount"])
        assert requests.post(f"{BASE}/me/care/instant/{b['id']}/cancel", headers=CU, timeout=T).status_code == 400

    def test_timeout_auto_refund(self):
        b = _instant()
        _pay(b["id"])
        assert requests.put(f"{BASE}/crm/care/settings", json={"instant_wait_min": 0}, headers=SA, timeout=T).status_code == 200
        try:
            st = requests.get(f"{BASE}/me/care/instant/{b['id']}", headers=CU, timeout=T).json()
            assert st["status"] == "cancelled" and st["payment_status"] == "refunded"
        finally:
            requests.put(f"{BASE}/crm/care/settings", json={"instant_wait_min": 5}, headers=SA, timeout=T)

    def test_bad_specialty(self):
        r = requests.post(f"{BASE}/me/care/instant", json={"specialty": "Astrology", "symptoms": "TEST_x yz"}, headers=CU, timeout=T)
        assert r.status_code == 400


# Call signalling, chat, file share
class TestCall:
    def test_signal_and_poll(self):
        bid = STATE["call_bid"]
        r = requests.post(f"{BASE}/service-partners/me/care/calls/{bid}/signal", json={"kind": "offer", "data": {"sdp": "x"}}, headers=DR, timeout=T)
        assert r.status_code == 200
        d = requests.get(f"{BASE}/me/care/calls/{bid}?since=0", headers=CU, timeout=T).json()
        assert any(s["kind"] == "offer" and s["from"] == "doctor" for s in d["signals"])
        assert d["booking"]["status"] == "in_progress"
        assert requests.post(f"{BASE}/me/care/calls/{bid}/signal", json={"kind": "bogus"}, headers=CU, timeout=T).status_code == 400

    def test_chat_both_sides(self):
        bid = STATE["call_bid"]
        assert requests.post(f"{BASE}/me/care/calls/{bid}/chat", json={"text": "TEST_hi doc"}, headers=CU, timeout=T).status_code == 200
        assert requests.post(f"{BASE}/service-partners/me/care/calls/{bid}/chat", json={"text": "TEST_hi patient"}, headers=DR, timeout=T).status_code == 200
        d = requests.get(f"{BASE}/service-partners/me/care/calls/{bid}?since=0", headers=DR, timeout=T).json()
        texts = [m["text"] for m in d["chat"]]
        assert "TEST_hi doc" in texts and "TEST_hi patient" in texts
        assert requests.post(f"{BASE}/me/care/calls/{bid}/chat", json={}, headers=CU, timeout=T).status_code == 400

    def test_file_upload_download(self):
        bid = STATE["call_bid"]
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 64
        r = requests.post(f"{BASE}/me/care/calls/{bid}/file", files={"file": ("t.png", io.BytesIO(png), "image/png")}, headers=CU, timeout=T)
        assert r.status_code == 200, r.text
        m = r.json()
        assert m["file_path"].startswith("rescigo") or not m["file_path"].startswith("/")
        assert "key" not in json.dumps(m).lower()
        g = requests.get(f"{BASE}/service-partners/me/care/calls/{bid}/file/{m['id']}", headers=DR, timeout=T)
        assert g.status_code == 200 and g.content == png and g.headers["content-type"].startswith("image/png")
        assert requests.get(f"{BASE}/me/care/calls/{bid}/file/{m['id']}", timeout=T).status_code in (401, 403)
        bad = requests.post(f"{BASE}/me/care/calls/{bid}/file", files={"file": ("t.txt", io.BytesIO(b"x"), "text/plain")}, headers=CU, timeout=T)
        assert bad.status_code == 400
        STATE["file_path"] = m["file_path"]

    def test_other_partner_cannot_read(self):
        bid = STATE["call_bid"]
        assert requests.get(f"{BASE}/service-partners/me/care/calls/{bid}", headers=PH, timeout=T).status_code == 404


# e-Prescription and pharmacy quote → order
class TestERx:
    def test_blocked_category(self):
        bid = STATE["call_bid"]
        r = requests.post(f"{BASE}/service-partners/me/care/consults/{bid}/prescription",
                          json={"medicines": [{"name": "TEST_Morphine", "category": "narcotic", "days": 5}]}, headers=DR, timeout=T)
        assert r.status_code == 400 and "teleconsult" in r.text

    def test_issue(self):
        bid = STATE["call_bid"]
        r = requests.post(f"{BASE}/service-partners/me/care/consults/{bid}/prescription", json={
            "diagnosis": "TEST_dx", "medicines": [{"name": "TEST_Atorva", "strength": "10mg", "dose": "0-0-1", "days": 2, "qty": 10},
                                                  {"name": "TEST_Aspirin", "strength": "75mg", "dose": "1-0-0", "days": 30, "qty": 30}],
            "tests": ["Lipid profile"]}, headers=DR, timeout=T)
        assert r.status_code == 200, r.text
        e = r.json()
        STATE["erx"].append(e["id"])
        assert e["rx_no"].startswith("ERX-")
        assert mdb.health_bookings.find_one({"id": bid})["status"] == "completed"
        g = requests.get(f"{BASE}/me/care/rx/{e['id']}", headers=CU, timeout=T).json()
        assert g["prescription_id"]
        STATE["rx"].append(g["prescription_id"])
        STATE["eid"], STATE["rid"] = e["id"], g["prescription_id"]

    def test_send_quote_accept(self):
        rid = STATE["rid"]
        ph = requests.get(f"{BASE}/me/care/pharmacies?q=Apollo", headers=CU, timeout=T).json()["pharmacies"]
        assert any(p["id"] == PH_PID for p in ph)
        assert requests.post(f"{BASE}/me/care/prescriptions/{rid}/send", json={"partner_id": PH_PID, "fulfilment": "delivery"}, headers=CU, timeout=T).status_code == 400
        r = requests.post(f"{BASE}/me/care/prescriptions/{rid}/send", json={"partner_id": PH_PID, "fulfilment": "pickup"}, headers=CU, timeout=T)
        assert r.status_code == 200, r.text
        lst = requests.get(f"{BASE}/service-partners/me/care/prescriptions", headers=PH, timeout=T).json()["prescriptions"]
        assert rid in [x["id"] for x in lst]
        q = {"items": [{"name": "TEST_Atorva 10mg", "qty": 10, "unit_price": 10, "state": "ok"},
                       {"name": "TEST_Ecosprin 75", "qty": 30, "unit_price": 2, "state": "substituted", "original": "TEST_Aspirin 75mg"},
                       {"name": "TEST_Other", "qty": 5, "unit_price": 100, "state": "unavailable"}], "delivery_fee": 0}
        r = requests.post(f"{BASE}/service-partners/me/care/prescriptions/{rid}/quote", json=q, headers=PH, timeout=T)
        assert r.status_code == 200 and r.json()["total"] == 160.0
        g = requests.get(f"{BASE}/me/care/prescriptions/{rid}", headers=CU, timeout=T).json()
        assert g["status"] == "quoted" and g["quote"]["total"] == 160.0
        r = requests.post(f"{BASE}/me/care/prescriptions/{rid}/accept", json={"payment_method": "cod"}, headers=CU, timeout=T)
        assert r.status_code == 200, r.text
        o = r.json()
        STATE["orders"].append(o["id"])
        assert o["total"] == 160.0 and len(o["items"]) == 2
        assert o["money"]["commission_pct"] == 5.0 and o["money"]["commission"] == 8.0 and o["money"]["gst"] == 1.44
        assert mdb.partner_orders.find_one({"id": o["id"]}) is not None
        assert requests.post(f"{BASE}/me/care/prescriptions/{rid}/accept", json={"payment_method": "cod"}, headers=CU, timeout=T).status_code == 400

    def test_reorder_and_stop(self):
        eid = STATE["eid"]
        r = requests.post(f"{BASE}/me/care/rx/{eid}/reorder", headers=CU, timeout=T)
        assert r.status_code == 200
        STATE["rx"].append(r.json()["id"])
        assert mdb.prescriptions.find_one({"id": r.json()["id"]})["reorder_of"] == eid
        r = requests.post(f"{BASE}/me/care/rx/{eid}/stop-refill", params={"medicine": "TEST_Aspirin"}, headers=CU, timeout=T)
        assert r.status_code == 200
        assert "TEST_Aspirin" in mdb.e_prescriptions.find_one({"id": eid})["refill_stopped"]


# Clinic OP queue + public TV + customer token
class TestQueue:
    def test_queue_flow(self):
        today = _today()
        bid = "TEST_clinic_" + datetime.now().strftime("%H%M%S%f")
        mdb.health_bookings.insert_one({"id": bid, "no": "TEST-DOC-" + bid[-6:], "tenant_id": "tenant_rescigo_default", "partner_id": DOC_PID,
                                        "partner_name": "Dr. Vikram Iyer", "customer_id": CID, "type": "doctor", "status": "confirmed",
                                        "amount": 500, "payment_status": "pending", "details": {"mode": "clinic", "slot_date": today, "patient_name": "TEST_Pat"},
                                        "timeline": [], "created_at": datetime.now(timezone.utc).isoformat()})
        STATE["bookings"].append(bid)
        tk = requests.get(f"{BASE}/me/care/token/{bid}", headers=CU, timeout=T)
        assert tk.status_code == 200 and tk.json()["token_no"] >= 1
        r = requests.post(f"{BASE}/service-partners/me/care/queue", json={"action": "walk_in", "name": "TEST_Walk", "phone": "9000000099"}, headers=DR, timeout=T)
        assert r.status_code == 200
        w = next(t for t in r.json()["tokens"] if t["patient"] == "TEST_Walk")
        STATE["bookings"].append(w["id"])
        assert requests.post(f"{BASE}/service-partners/me/care/queue", json={"action": "walk_in", "name": " "}, headers=DR, timeout=T).status_code == 400
        assert requests.post(f"{BASE}/service-partners/me/care/queue", json={"action": "status", "booking_id": bid, "status": "checked_in"}, headers=DR, timeout=T).status_code == 200
        assert requests.post(f"{BASE}/service-partners/me/care/queue", json={"action": "collect", "booking_id": bid}, headers=DR, timeout=T).status_code == 200
        assert requests.post(f"{BASE}/service-partners/me/care/queue", json={"action": "collect", "booking_id": bid}, headers=DR, timeout=T).status_code == 400
        r = requests.post(f"{BASE}/service-partners/me/care/queue", json={"action": "call_next"}, headers=DR, timeout=T)
        assert r.status_code in (200, 400)
        assert requests.post(f"{BASE}/service-partners/me/care/queue", json={"action": "recall"}, headers=DR, timeout=T).status_code == 200
        assert requests.post(f"{BASE}/service-partners/me/care/queue", json={"action": "state", "status": "break"}, headers=DR, timeout=T).status_code == 200
        assert requests.post(f"{BASE}/service-partners/me/care/queue", json={"action": "state", "status": "x"}, headers=DR, timeout=T).status_code == 400
        assert requests.post(f"{BASE}/service-partners/me/care/queue", json={"action": "state", "status": "in_session"}, headers=DR, timeout=T).status_code == 200
        tv = requests.get(f"{BASE}/public/op/{DOC_PID}", timeout=T)
        assert tv.status_code == 200
        js = tv.json()
        assert "now_serving" in js and isinstance(js["next"], list)
        assert "TEST_Walk" not in tv.text and "TEST_Pat" not in tv.text and "9000000099" not in tv.text
        assert requests.get(f"{BASE}/public/op/nope-123", timeout=T).status_code == 404
        assert requests.post(f"{BASE}/service-partners/me/care/queue", json={"action": "status", "booking_id": w["id"], "status": "no_show"}, headers=DR, timeout=T).status_code == 200

    def test_pharmacy_cannot_queue(self):
        assert requests.get(f"{BASE}/service-partners/me/care/queue", headers=PH, timeout=T).status_code == 403


# Health Ops board/reports/settlements/refund
class TestOps:
    def test_board_reports(self):
        b = requests.get(f"{BASE}/crm/care/board", headers=SA, timeout=T)
        assert b.status_code == 200 and "doctors_online" in b.json()
        r = requests.get(f"{BASE}/crm/care/reports", headers=SA, timeout=T)
        assert r.status_code == 200 and "by_type" in r.json()

    def test_settlements(self):
        r = requests.get(f"{BASE}/crm/care/settlements", headers=SA, timeout=T)
        assert r.status_code == 200 and isinstance(r.json()["rows"], list)
        s = requests.get(f"{BASE}/service-partners/me/care/settlement", headers=PH, timeout=T)
        assert s.status_code == 200 and "totals" in s.json()

    def test_mark_paid(self):
        r = requests.post(f"{BASE}/crm/care/settlements/paid", json={"partner_id": PH_PID, "frm": "1999-01-01", "to": "1999-01-02", "amount": 1, "ref": "TEST_ref"}, headers=SA, timeout=T)
        assert r.status_code == 200 and r.json()["ref"] == "TEST_ref"
        mdb.care_payouts.delete_one({"partner_id": PH_PID, "period": "1999-01-01:1999-01-02"})

    def test_manual_refund(self):
        b = _instant()
        _pay(b["id"])
        assert requests.post(f"{BASE}/crm/care/bookings/{b['id']}/refund", json={"reason": "x"}, headers=SA, timeout=T).status_code == 422
        r = requests.post(f"{BASE}/crm/care/bookings/{b['no']}/refund", json={"reason": "TEST_manual"}, headers=SA, timeout=T)
        assert r.status_code == 200 and r.json()["amount"] == int(b["amount"])
        assert mdb.health_bookings.find_one({"id": b["id"]})["payment_status"] == "refunded"
        assert requests.post(f"{BASE}/crm/care/bookings/{b['id']}/refund", json={"reason": "TEST_again"}, headers=SA, timeout=T).status_code == 400
