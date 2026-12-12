# UI fixture for Care Phase 1: instant consult accepted → e-Rx → sent to Apollo → quoted; plus a clinic token booking. `python ui_fixture_care_phase1.py [cleanup]`
import json, os, sys
from datetime import datetime, timedelta, timezone
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env"); load_dotenv("/app/backend/.env")
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
H = lambda t: {"Authorization": f"Bearer {t}"}
CJ = json.load(open("/root/ctok2.json")); CU = H(CJ["token"])
DR = H(open("/root/doc_tok.txt").read().strip()); PH = H(open("/root/ph_tok.txt").read().strip())
DOC, PHID, FX = "b7f321c1-3c1d-4c91-a21f-7b8e85292b6a", "2954eaef-0159-48e9-a3a6-c9c4f4cb81b4", "/tmp/care_fx.json"

if len(sys.argv) > 1 and sys.argv[1] == "cleanup":
    fx = json.load(open(FX))
    for b in fx["bookings"]:
        mdb.health_bookings.delete_one({"id": b}); mdb.care_signals.delete_many({"booking_id": b}); mdb.care_chat.delete_many({"booking_id": b})
    for r in fx["rx"]: mdb.prescriptions.delete_one({"id": r})
    for e in fx["erx"]: mdb.e_prescriptions.delete_one({"id": e})
    for o in fx.get("orders", []): mdb.partner_orders.delete_one({"id": o})
    for o in mdb.partner_orders.find({"prescription.id": {"$in": fx["rx"]}}, {"id": 1}): mdb.partner_orders.delete_one({"id": o["id"]})
    print("cleaned"); sys.exit()

fx = {"bookings": [], "rx": [], "erx": []}
requests.post(f"{BASE}/service-partners/me/care/online", json={"online": True}, headers=DR, timeout=60)
def instant():
    b = requests.post(f"{BASE}/me/care/instant", json={"specialty": "Cardiology", "symptoms": "TEST_ui palpitations"}, headers=CU, timeout=60).json()
    fx["bookings"].append(b["id"])
    mdb.health_bookings.update_one({"id": b["id"]}, {"$set": {"payment_status": "paid", "paid_at": datetime.now(timezone.utc).isoformat()}})
    requests.post(f"{BASE}/service-partners/me/care/instant/{b['id']}/accept", headers=DR, timeout=60)
    return b["id"]
fx["call_bid"] = instant()          # stays confirmed for call-room / consult pages
rx_bid = instant()
e = requests.post(f"{BASE}/service-partners/me/care/consults/{rx_bid}/prescription", json={"diagnosis": "TEST_ui dx",
    "medicines": [{"name": "TEST_Atorva", "strength": "10mg", "dose": "0-0-1", "days": 30, "qty": 10},
                  {"name": "TEST_Aspirin", "strength": "75mg", "dose": "1-0-0", "days": 30, "qty": 30}]}, headers=DR, timeout=60).json()
fx["erx"].append(e["id"]); fx["eid"] = e["id"]
rid = requests.get(f"{BASE}/me/care/rx/{e['id']}", headers=CU, timeout=60).json()["prescription_id"]
fx["rx"].append(rid); fx["rid"] = rid
# second e-Rx left in draft for UI pharmacy-picker → send
b3 = instant()
e2 = requests.post(f"{BASE}/service-partners/me/care/consults/{b3}/prescription", json={"diagnosis": "TEST_ui dx2",
    "medicines": [{"name": "TEST_Metformin", "strength": "500mg", "dose": "1-0-1", "days": 10, "qty": 20}]}, headers=DR, timeout=60).json()
fx["erx"].append(e2["id"]); fx["eid2"] = e2["id"]
fx["rx"].append(requests.get(f"{BASE}/me/care/rx/{e2['id']}", headers=CU, timeout=60).json()["prescription_id"])
requests.post(f"{BASE}/me/care/prescriptions/{rid}/send", json={"partner_id": PHID, "fulfilment": "pickup"}, headers=CU, timeout=60)
requests.post(f"{BASE}/service-partners/me/care/prescriptions/{rid}/quote", json={"items": [
    {"name": "TEST_Atorva 10mg", "qty": 10, "unit_price": 10, "state": "ok"},
    {"name": "TEST_Ecosprin 75", "qty": 30, "unit_price": 2, "state": "substituted", "original": "TEST_Aspirin 75mg"},
    {"name": "TEST_Other", "qty": 5, "unit_price": 100, "state": "unavailable"}], "delivery_fee": 0}, headers=PH, timeout=60)
today = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d")
cb = "TEST_clinic_ui_" + datetime.now().strftime("%H%M%S")
mdb.health_bookings.insert_one({"id": cb, "no": "TEST-DOC-UI", "tenant_id": "tenant_rescigo_default", "partner_id": DOC, "partner_name": "Dr. Vikram Iyer",
    "customer_id": CJ["user"]["id"], "type": "doctor", "status": "confirmed", "amount": 500, "payment_status": "pending",
    "details": {"mode": "clinic", "slot_date": today, "patient_name": "TEST_UIPat", "slot_time": "23:30"}, "timeline": [], "created_at": datetime.now(timezone.utc).isoformat()})
fx["bookings"].append(cb); fx["clinic_bid"] = cb
json.dump(fx, open(FX, "w")); print(json.dumps(fx))
