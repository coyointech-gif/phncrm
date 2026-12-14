"""Iter351 UI seed/cleanup: `python ui351_seed.py seed|clean` (TEST_ data on customer 9000000002, ids tracked in /tmp/ui351.json)."""
import json
import sys
import uuid
from datetime import datetime, timedelta, timezone
import requests
sys.path.insert(0, '/app/backend/tests')
from test_iter351_takings_labbook import run, BASE, H, SRC_BK, DOC_PID, CID, TODAY, T  # noqa

F = '/tmp/ui351.json'


def mk(vitals, days_ago):
    async def f(db):
        src = await db.health_bookings.find_one({"id": SRC_BK}, {"_id": 0})
        d = {**src["details"], "patient_name": "Emer Test", "erx_id": None, "rx_draft": None, "rx_versions": [], "vitals": vitals,
             "slot_date": (TODAY - timedelta(days=days_ago)).isoformat()}
        b = {**src, "id": str(uuid.uuid4()), "no": f"TEST-DOC-351-{uuid.uuid4().hex[:4]}", "partner_id": DOC_PID, "customer_id": CID, "status": "confirmed",
             "payment_status": "pending", "details": d, "created_at": (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()}
        await db.health_bookings.insert_one(b)
        return b["id"]
    return run(f)


def seed():
    a = mk({"bp": "130/85", "sugar": 140}, 10)
    b = mk({"bp": "124/80", "sugar": 118}, 0)
    r = requests.post(f"{BASE}/service-partners/me/care/consults/{a}/prescription",
                      json={"diagnosis": "TEST_351 UI", "tests": ["Thyroid Profile (T3/T4/TSH)", "HbA1c"], "advice": "Fasting"}, headers=H("doc"), timeout=T)
    r.raise_for_status()
    e = r.json()
    json.dump({"bookings": [a, b], "erx": e["id"], "rx_no": e["rx_no"]}, open(F, "w"))
    print(json.dumps({"current": b, "rx_no": e["rx_no"], "erx": e["id"]}))


def clean():
    s = json.load(open(F))

    async def f(db):
        lbs = [x["id"] for x in await db.health_bookings.find({"details.erx_id": s["erx"], "type": "lab"}, {"_id": 0, "id": 1}).to_list(10)]
        await db.customer_alerts.delete_many({"customer_id": CID, "ref_id": {"$in": lbs + [s["erx"]]}})
        await db.transactions.delete_many({"health_booking_id": {"$in": lbs}})
        await db.customer_wallet_txns.delete_many({"booking_id": {"$in": lbs}})
        await db.health_bookings.delete_many({"id": {"$in": lbs + s["bookings"]}})
        await db.prescriptions.delete_many({"erx_id": s["erx"]})
        await db.care_followups.delete_many({"erx_id": s["erx"]})
        await db.e_prescriptions.delete_many({"id": s["erx"]})
        print("cleaned", lbs)
    run(f)


if __name__ == "__main__":
    seed() if sys.argv[1] == "seed" else clean()
