# UI fixture for care phase 2: create (setup) / delete (teardown) a teleconsult booking + e-Rx for the test customer
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
sys.path.insert(0, "/app/backend")
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
DOC_PID = "b7f321c1-3c1d-4c91-a21f-7b8e85292b6a"
IST = timezone(timedelta(hours=5, minutes=30))
F = "/tmp/care2_ui.json"
CJ = json.load(open("/root/ctok2.json"))
DR = {"Authorization": "Bearer " + open("/root/doc_tok.txt").read().strip()}


def mk(tag, mode="teleconsult", hrs=2):
    bid = f"TEST_ui_{tag}_" + uuid.uuid4().hex[:6]
    n = datetime.now(IST)
    mdb.health_bookings.insert_one({"id": bid, "no": "TEST-UI-" + bid[-6:], "tenant_id": "tenant_rescigo_default", "partner_id": DOC_PID,
                                    "partner_name": "Dr. Vikram Iyer", "customer_id": CJ["user"]["id"], "customer_name": "TEST_UIPat", "type": "doctor",
                                    "status": "confirmed", "amount": 500, "payment_status": "paid",
                                    "details": {"mode": mode, "slot_date": n.strftime("%Y-%m-%d"), "slot_time": (n + timedelta(hours=hrs)).strftime("%H:%M"),
                                                "patient_name": "TEST_UIPat", "patient_age": 40, "reason": "TEST_chest discomfort"},
                                    "timeline": [], "created_at": datetime.now(timezone.utc).isoformat()})
    return bid


if sys.argv[1] == "setup":
    out = {"tele": mk("tele"), "rxb": mk("rxb"), "clinic": mk("clinic", "clinic")}
    r = requests.post(f"{BASE}/service-partners/me/care/consults/{out['rxb']}/prescription",
                      json={"diagnosis": "TEST_UI dx", "medicines": [{"name": "TEST_Para", "strength": "500mg", "dose": "1-0-1", "days": 3, "qty": 6}]}, headers=DR, timeout=60)
    out["eid"] = r.json()["id"]
    json.dump(out, open(F, "w"))
    print(out)
else:
    out = json.load(open(F))
    for k in ("tele", "rxb", "clinic"):
        mdb.health_bookings.delete_one({"id": out[k]})
        mdb.customer_alerts.delete_many({"ref_id": out[k]})
    mdb.e_prescriptions.delete_one({"id": out["eid"]})
    mdb.prescriptions.delete_many({"erx_id": out["eid"]})
    for t in out.get("shares", []):
        mdb.health_shares.delete_one({"token": t})
    print("cleaned", out)
