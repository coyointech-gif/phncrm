# Setup/teardown helper for office briefing tests: python briefing_fixture.py setup|cleanup
import asyncio, json, sys, os
from datetime import datetime, timedelta, timezone
sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
from core import db, create_access_token, new_id

TID = "tenant_rescigo_default"
STATE = "/tmp/briefing_fixture.json"


async def setup():
    now = datetime.now(timezone.utc)
    today_ist = (now + timedelta(hours=5, minutes=30)).date().isoformat()
    uid, oid = new_id(), new_id()
    users = [
        {"id": uid, "tenant_id": TID, "email": "test_brief_office@example.com", "name": "TEST_Brief Officer",
         "role": "office", "status": "active", "created_at": now.isoformat()},
        {"id": oid, "tenant_id": TID, "email": "test_brief_other@example.com", "name": "TEST_Other Officer",
         "role": "office", "status": "active", "created_at": now.isoformat()},
    ]
    await db.users.insert_many([dict(u) for u in users])
    c1, c2 = new_id(), new_id()
    await db.customers.insert_many([
        {"id": c1, "tenant_id": TID, "name": "TEST_Brief Cust A", "phone": "9000000001", "responsible_office_staff_id": uid},
        {"id": c2, "tenant_id": TID, "name": "TEST_Brief Cust B", "phone": "9000000002", "responsible_office_staff_id": uid},
    ])
    sr1, sr2, sr3 = new_id(), new_id(), new_id()
    await db.service_requests.insert_many([
        {"id": sr1, "tenant_id": TID, "request_no": "TEST_SR1", "customer_id": c1, "customer_name": "TEST_Brief Cust A",
         "status": "NEW", "scheduled_date": "2025-01-01", "created_at": now.isoformat(), "deleted_at": None},
        {"id": sr2, "tenant_id": TID, "request_no": "TEST_SR2", "customer_id": c2, "customer_name": "TEST_Brief Cust B",
         "status": "SCHEDULED", "scheduled_date": today_ist, "created_at": now.isoformat(), "deleted_at": None},
        {"id": sr3, "tenant_id": TID, "request_no": "TEST_SR3", "customer_id": c2, "customer_name": "TEST_Brief Cust B",
         "status": "COMPLETED", "scheduled_date": today_ist, "created_at": now.isoformat(), "deleted_at": None},
    ])
    t1, t2, t3 = new_id(), new_id(), new_id()
    old = (now - timedelta(days=3)).isoformat()
    await db.tickets.insert_many([
        {"id": t1, "tenant_id": TID, "ticket_no": "TEST_TKT1", "customer_name": "TEST_Brief Cust A", "issue": "TEST_issue one",
         "status": "open", "priority": "low", "assigned_to": [uid], "created_at": old, "updated_at": old, "activity_log": []},
        {"id": t2, "tenant_id": TID, "ticket_no": "TEST_TKT2", "customer_name": "TEST_Brief Cust B", "issue": "TEST_issue two",
         "status": "in_progress", "priority": "low", "assigned_to": [uid], "created_at": now.isoformat(), "updated_at": now.isoformat(), "activity_log": []},
        {"id": t3, "tenant_id": TID, "ticket_no": "TEST_TKT3", "customer_name": "TEST_Other", "issue": "TEST_other's",
         "status": "open", "priority": "low", "assigned_to": [oid], "created_at": now.isoformat(), "updated_at": now.isoformat(), "activity_log": []},
    ])
    inv = new_id()
    await db.invoices.insert_one({"id": inv, "tenant_id": TID, "invoice_no": "TEST_INV1", "customer_id": c1,
                                  "customer_name": "TEST_Brief Cust A", "status": "issued", "payment_status": "unpaid",
                                  "total": 1500.0, "balance_due": 1200.0, "created_at": now.isoformat()})
    ds = new_id()
    st = (now - timedelta(days=1, hours=4)).isoformat()
    en = (now - timedelta(days=1)).isoformat()
    await db.user_duty_sessions.insert_one({"id": ds, "tenant_id": TID, "user_id": uid, "start_time": st, "end_time": en,
                                            "status": "OFF_DUTY", "events": [{"ts": st, "type": "start_duty"},
                                                                             {"ts": en, "type": "end_duty", "reason": "auto-idle"}]})
    state = {"uid": uid, "oid": oid, "customers": [c1, c2], "srs": [sr1, sr2, sr3], "tickets": [t1, t2, t3],
             "invoice": inv, "duty_session": ds,
             "token": create_access_token(uid, users[0]["email"], "office", TID),
             "other_token": create_access_token(oid, users[1]["email"], "office", TID),
             "user": {"id": uid, "email": users[0]["email"], "name": users[0]["name"], "role": "office", "tenant_id": TID}}
    json.dump(state, open(STATE, "w"))
    print(json.dumps(state))


async def cleanup():
    s = json.load(open(STATE))
    await db.users.delete_many({"id": {"$in": [s["uid"], s["oid"]]}})
    await db.customers.delete_many({"id": {"$in": s["customers"]}})
    await db.service_requests.delete_many({"id": {"$in": s["srs"]}})
    await db.tickets.delete_many({"id": {"$in": s["tickets"]}})
    await db.invoices.delete_many({"id": s["invoice"]})
    r = await db.user_duty_sessions.delete_many({"user_id": {"$in": [s["uid"], s["oid"]]}, "tenant_id": TID})
    await db.office_day_summaries.delete_many({"user_id": {"$in": [s["uid"], s["oid"]]}, "tenant_id": TID})
    await db.audit_logs.delete_many({"user_id": {"$in": [s["uid"], s["oid"]]}, "tenant_id": TID})
    print("cleaned", r.deleted_count)


asyncio.run(setup() if sys.argv[1] == "setup" else cleanup())
