# Helper (iter 362): mints tokens and creates/cleans TEST_ SRs + tasks for wc-notify tests. Usage: python wc_fixture_helper.py setup|cleanup
import asyncio
import json
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402
load_dotenv("/app/backend/.env")
from core import db, create_access_token, create_customer_token, create_staff_token, new_id, now_iso  # noqa: E402

CTX = "/tmp/wc_ctx.json"
IST = timezone(timedelta(hours=5, minutes=30))
TEMPLATE_SR = "4a2a9335-f837-44c5-bdef-b01306af4d7a"


async def setup():
    u = await db.users.find_one({"role": "superadmin", "deleted_at": None, "is_active": {"$ne": False}}, {"_id": 0})
    cust = await db.customers.find_one({"phone": {"$regex": "9019069059$"}}, {"_id": 0})
    staff = await db.field_staff.find_one({"phone": {"$regex": "9000000004$"}}, {"_id": 0})
    staff2 = await db.field_staff.find_one({"phone": {"$regex": "9000000002$"}}, {"_id": 0})
    tpl = await db.service_requests.find_one({"id": TEMPLATE_SR}, {"_id": 0})
    tid = cust["tenant_id"]
    today = datetime.now(IST).strftime("%Y-%m-%d")
    ctx = {"tenant_id": tid, "customer_id": cust["id"], "staff_id": staff["id"], "staff_name": staff.get("name"),
           "staff2_id": staff2["id"], "staff2_name": staff2.get("name"), "srs": {}, "tasks": {},
           "admin_tok": create_access_token(u["id"], u["email"], u["role"], u["tenant_id"]),
           "cust_tok": create_customer_token(cust["id"], cust.get("phone", ""), tid),
           "staff_tok": create_staff_token(staff["id"], staff.get("phone", ""), tid)}
    lat, lng = 10.0, 76.3
    for name, status, assigned, extra in [
        ("watch", "PENDING", False, {}),
        ("flow", "SCHEDULED", True, {}),
        ("skip", "SCHEDULED", True, {}),
        ("delayed", "SCHEDULED", True, {"delayed": True}),
        ("completed", "COMPLETED", True, {"completed_at": now_iso()}),
        ("plain", "SCHEDULED", True, {}),
        ("delayed2", "SCHEDULED", True, {"delayed": True}),
        ("completed2", "COMPLETED", True, {"completed_at": now_iso()}),
        ("completed3", "COMPLETED", True, {"completed_at": now_iso()}),
    ]:
        sid = new_id()
        sr = {**tpl, "id": sid, "request_no": f"TEST_WC_{name}_{sid[:4]}", "status": status, "created_at": now_iso(),
              "events": [], "task_id": None, "delayed": None, "delay_request": None,
              "wc_notified_staff_id": None, "wc_notified_date": None,
              "scheduled_date": today if assigned else None,
              "assigned_staff_id": staff["id"] if assigned else None,
              "assigned_staff_name": staff.get("name") if assigned else None, **extra}
        sr.pop("invoice_id", None)
        await db.service_requests.insert_one(dict(sr))
        ctx["srs"][name] = sid
        if name in ("flow", "skip", "skipother"):
            pass
        if name in ("flow", "skip"):
            tk = new_id()
            await db.tasks.insert_one({"id": tk, "tenant_id": tid, "title": f"TEST_WC task {name}", "status": "pending",
                                       "date": today, "assigned_staff_id": staff["id"], "assigned_staff_name": staff.get("name"),
                                       "service_request_id": sid, "service_request_no": sr["request_no"], "customer_id": cust["id"],
                                       "customer_name": cust.get("name"), "latitude": lat, "longitude": lng,
                                       "task_type": "collection", "type": "collection", "address": "TEST address",
                                       "created_at": now_iso(), "updated_at": now_iso()})
            ctx["tasks"][name] = tk
    # extra task for 'other' skip validation on skip SR
    json.dump(ctx, open(CTX, "w"))
    print(json.dumps({k: v for k, v in ctx.items() if not k.endswith("tok")}, indent=1))


async def cleanup():
    ctx = json.load(open(CTX))
    sr_ids = list(ctx["srs"].values())
    tk_ids = list(ctx["tasks"].values()) + ctx.get("extra_tasks", [])
    r1 = await db.service_requests.delete_many({"id": {"$in": sr_ids}, "request_no": {"$regex": "^TEST_WC_"}})
    r2 = await db.tasks.delete_many({"id": {"$in": tk_ids}})
    r3 = await db.customer_alerts.delete_many({"ref_id": {"$in": sr_ids}, "customer_id": ctx["customer_id"]})
    r4 = await db.tickets.delete_many({"wc_sr_id": {"$in": sr_ids}})
    r5 = await db.staff_ratings.delete_many({"sr_id": {"$in": sr_ids}})
    r6 = await db.customer_alert_snaps.delete_many({"_id": {"$in": [f"service_requests:{i}" for i in sr_ids] + [f"tasks:{i}" for i in tk_ids]}})
    print("deleted", r1.deleted_count, r2.deleted_count, r3.deleted_count, r4.deleted_count, r5.deleted_count, r6.deleted_count)


asyncio.run(setup() if sys.argv[1] == "setup" else cleanup())
