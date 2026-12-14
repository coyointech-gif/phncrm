"""Iter350 UI test data setup / teardown. usage: python _ui350.py setup|teardown"""
import sys, json, os
sys.path.insert(0, '/app/backend/tests')
import test_iter350_reminders_fill_history as t
import requests

F = '/root/ui350.json'
if sys.argv[1] == 'setup':
    b1 = t.new_booking(vitals={"bp": "128/84", "pulse": 80, "weight": 71})
    b2 = t.new_booking()
    e2 = t.finalise(b2, qty=4)
    fu = requests.post(f"{t.BASE}/service-partners/me/care/followups", json={"customer_id": t.CID, "patient_name": "TEST_350 UI Patient", "reason": "TEST_350 resched",
                                                                            "due_date": (t.TODAY + t.timedelta(days=3)).isoformat()}, headers=t.H("doc"), timeout=60).json()
    from core import create_customer_token
    d = {"b1": b1, "b2": b2, "erx2": e2["id"], "rx2_no": e2["rx_no"], "fu": fu["id"], "fu_due": fu["due_date"],
         "cust_tok": create_customer_token(t.CID, '9000000002', 'tenant_rescigo_default')}
    json.dump(d, open(F, 'w'))
    print(d)
else:
    d = json.load(open(F))
    t.CREATED["bookings"] += [d["b1"], d["b2"]] + ([d["b3"]] if d.get("b3") else [])
    t.CREATED["erx"] += [d["erx2"]] + d.get("extra_erx", [])
    t.CREATED["followups"] += [d["fu"]]

    async def f(db):
        ids = [x["id"] for x in await db.prescriptions.find({"erx_id": {"$in": t.CREATED["erx"]}}, {"_id": 0, "id": 1}).to_list(50)]
        t.CREATED["alerts_ref"] += ids
        t.CREATED["orders"] += [x["id"] for x in await db.partner_orders.find({"prescription.id": {"$in": ids}}, {"_id": 0, "id": 1}).to_list(50)]
        e = await db.e_prescriptions.find({"booking_id": {"$in": [d["b1"], d["b2"]]}}, {"_id": 0, "id": 1}).to_list(10)
        t.CREATED["erx"] += [x["id"] for x in e]
    t.run(f)
    print(t.CREATED)
    g = t.cleanup.__wrapped__() if hasattr(t.cleanup, '__wrapped__') else None
    gen = g
    next(gen)
    try:
        next(gen)
    except StopIteration:
        pass
    print('cleaned')
