# UI fixture for care retest: 1 paid searching instant consult (doctor incoming) + 1 patient-cancelled consult. Arg 'cleanup' removes them.
import json
import os
import sys
from datetime import datetime, timezone

import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/") + "/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
CU = {"Authorization": "Bearer " + json.load(open("/root/ctok2.json"))["token"]}
FX = "/tmp/fx342.json"

if len(sys.argv) > 1 and sys.argv[1] == "cleanup":
    d = json.load(open(FX))
    for b in d["bookings"]:
        mdb.health_bookings.delete_one({"id": b})
        mdb.care_signals.delete_many({"booking_id": b})
        mdb.care_chat.delete_many({"booking_id": b})
        for e in mdb.e_prescriptions.find({"booking_id": b}):
            mdb.prescriptions.delete_many({"erx_id": e["id"]})
            mdb.e_prescriptions.delete_one({"id": e["id"]})
    print("cleaned", d)
    sys.exit(0)

ids = []
for _ in range(2):
    r = requests.post(f"{BASE}/me/care/instant", json={"specialty": "Cardiology", "symptoms": "TEST_ui chest tightness"}, headers=CU, timeout=60)
    r.raise_for_status()
    ids.append(r.json()["id"])
    mdb.health_bookings.update_one({"id": ids[-1]}, {"$set": {"payment_status": "paid", "paid_at": datetime.now(timezone.utc).isoformat()}})
requests.post(f"{BASE}/me/care/instant/{ids[1]}/cancel", headers=CU, timeout=60).raise_for_status()
json.dump({"bookings": ids, "live": ids[0], "cancelled": ids[1]}, open(FX, "w"))
print(json.dumps({"live": ids[0], "cancelled": ids[1]}))
