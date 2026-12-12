# Customer alerts watcher lifecycle check (iter335): writes TEST records directly to Mongo,
# waits for the 15s watcher tick, and asserts the expected customer_alerts rows. Cleans up after.
import asyncio
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402
load_dotenv("/app/backend/.env")
from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402

CID = "8769131f-db26-4a8c-b8e3-564634ef5e17"
TID = "tenant_rescigo_default"
WAIT = 21
db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
results = []
created = []  # (coll, id)


def now():
    return datetime.now(timezone.utc).isoformat()


async def alerts_for(ref_id):
    return await db.customer_alerts.find({"ref_id": ref_id}, {"_id": 0}).to_list(100)


async def expect(ref_id, event, contains=None, label=None):
    rows = [a for a in await alerts_for(ref_id) if a["event"] == event]
    ok = len(rows) >= 1
    if ok and contains:
        ok = any(contains in a["body"] for a in rows)
    body = rows[-1]["body"] if rows else None
    results.append((label or event, ok, body, rows[-1].get("push") if rows else None, len(rows)))
    print(f"[{'PASS' if ok else 'FAIL'}] {label or event}: n={len(rows)} body={body!r} push={rows[-1].get('push') if rows else None}", flush=True)
    return rows


async def step(coll, _id, sets, wait=WAIT):
    await db[coll].update_one({"id": _id}, {"$set": sets})
    await asyncio.sleep(wait)


async def main():
    sfx = uuid.uuid4().hex[:6].upper()
    sr = f"TEST-SR-{sfx}"
    try:
        # ---- service request lifecycle
        await db.service_requests.insert_one({"id": sr, "request_no": f"SRTEST{sfx}", "customer_id": CID, "tenant_id": TID,
                                              "status": "NEW", "created_at": now(), "deleted_at": None})
        created.append(("service_requests", sr))
        # stale record (created 2h ago) -> must not alert
        stale = f"TEST-SR-OLD-{sfx}"
        await db.service_requests.insert_one({"id": stale, "request_no": f"SRTESTOLD{sfx}", "customer_id": CID, "tenant_id": TID,
                                              "status": "NEW", "created_at": (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()})
        created.append(("service_requests", stale))
        # payment / wallet / invoice / bag created in same tick
        pay = f"TEST-PAY-{sfx}"
        await db.payments.insert_one({"id": pay, "customer_id": CID, "tenant_id": TID, "status": "created", "amount": 250,
                                      "invoice_nos": [f"INVTEST{sfx}"], "created_at": now()})
        created.append(("payments", pay))
        pay2 = f"TEST-PAY2-{sfx}"
        await db.payments.insert_one({"id": pay2, "customer_id": CID, "tenant_id": TID, "status": "created", "amount": 99,
                                      "created_at": now()})
        created.append(("payments", pay2))
        w1 = f"TEST-WT-{sfx}"
        await db.customer_wallet_txns.insert_one({"id": w1, "customer_id": CID, "tenant_id": TID, "kind": "recharge_gateway",
                                                  "amount": 100, "balance_after": 1234, "created_at": now()})
        created.append(("customer_wallet_txns", w1))
        w2 = f"TEST-WD-{sfx}"
        await db.customer_wallet_txns.insert_one({"id": w2, "customer_id": CID, "tenant_id": TID, "kind": "debit_service",
                                                  "amount": 40, "balance_after": 1194, "created_at": now()})
        created.append(("customer_wallet_txns", w2))
        inv = f"TEST-INV-{sfx}"
        await db.invoices.insert_one({"id": inv, "invoice_no": f"INVTEST{sfx}", "customer_id": CID, "tenant_id": TID,
                                      "payment_status": "draft", "total": 500, "created_at": now()})
        created.append(("invoices", inv))
        bag = f"TEST-BAG-{sfx}"
        await db.bag_requests.insert_one({"id": bag, "request_no": f"BRTEST{sfx}", "customer_id": CID, "tenant_id": TID,
                                          "status": "pending", "created_at": now()})
        created.append(("bag_requests", bag))
        await asyncio.sleep(WAIT)
        await expect(sr, "request_submitted")
        rows = await alerts_for(stale)
        results.append(("stale record no alert", len(rows) == 0, None, None, len(rows)))
        print(f"[{'PASS' if not rows else 'FAIL'}] stale record no alert: {len(rows)}", flush=True)
        await expect(pay, "payment_initiated")
        await expect(w1, "wallet_credited", "1,234", "wallet_credited w/ balance")
        await expect(w2, "wallet_debited")
        await expect(bag, "request_submitted", label="bag request_submitted")
        bag_rows = await alerts_for(bag)
        print("bag link:", [a["link"] for a in bag_rows], flush=True)
        results.append(("bag link focus", any(a["link"] == f"/me/requests?focus={bag}" for a in bag_rows), None, None, 0))

        # SR steps
        await step("service_requests", sr, {"status": "SCHEDULED", "scheduled_date": "2027-01-10"})
        await expect(sr, "schedule_confirmed", "10 Jan 2027")
        await step("service_requests", sr, {"assigned_staff_id": "TEST-STAFF-1", "assigned_staff_name": "TEST Ravi"})
        await expect(sr, "partner_assigned", "TEST Ravi")
        await step("service_requests", sr, {"scheduled_date": "2027-01-15"})
        await expect(sr, "schedule_postponed", "postponed to 15 Jan 2027")
        await step("service_requests", sr, {"scheduled_date": "2027-01-12"})
        await expect(sr, "service_rescheduled", "12 Jan 2027")
        await step("service_requests", sr, {"gig_dispatch_state": "accepted"})
        await expect(sr, "partner_accepted")
        await step("service_requests", sr, {"gig_dispatch_state": "arrived"})
        await expect(sr, "partner_arrived")
        await step("service_requests", sr, {"status": "IN_PROGRESS"})
        await expect(sr, "service_started")
        await step("service_requests", sr, {"status": "COMPLETED"})
        await expect(sr, "service_completed")
        # duplicate: back to IN_PROGRESS then COMPLETED again must not dup
        await step("service_requests", sr, {"status": "IN_PROGRESS"})
        await step("service_requests", sr, {"status": "COMPLETED"})
        n_comp = len([a for a in await alerts_for(sr) if a["event"] == "service_completed"])
        n_start = len([a for a in await alerts_for(sr) if a["event"] == "service_started"])
        ok = n_comp == 1 and n_start == 1
        results.append(("no duplicate on same change twice", ok, None, None, n_comp))
        print(f"[{'PASS' if ok else 'FAIL'}] dedupe completed={n_comp} started={n_start}", flush=True)

        # second SR for cancel and quoted
        sr2 = f"TEST-SR2-{sfx}"
        await db.service_requests.insert_one({"id": sr2, "request_no": f"SRTEST2{sfx}", "customer_id": CID, "tenant_id": TID,
                                              "status": "NEW", "created_at": now()})
        created.append(("service_requests", sr2))
        await asyncio.sleep(WAIT)
        await step("service_requests", sr2, {"status": "QUOTED"})
        await expect(sr2, "action_required", label="QUOTED -> action_required")
        await step("service_requests", sr2, {"status": "CANCELLED", "cancel_reason": "TEST customer travelling"})
        await expect(sr2, "service_cancelled", "TEST customer travelling")

        # payments
        await step("payments", pay, {"status": "captured", "razorpay_payment_id": "pay_TEST123"}, wait=0)
        await step("payments", pay2, {"status": "failed"}, wait=0)
        # invoice: draft -> unpaid
        await step("invoices", inv, {"payment_status": "unpaid"})
        await expect(pay, "payment_successful", "pay_TEST123")
        await expect(pay2, "payment_failed")
        await expect(inv, "invoice_generated")
        await step("invoices", inv, {"total": 650})
        await expect(inv, "additional_charges")
        await step("invoices", inv, {"due_reminder_count": 1})
        await expect(inv, "payment_due_reminder")
        await step("invoices", inv, {"payment_status": "paid"})
        await expect(inv, "receipt_generated")

        # only this customer receives
        all_rows = await db.customer_alerts.find({"ref_id": {"$in": [c[1] for c in created]}}, {"_id": 0, "customer_id": 1}).to_list(500)
        ok = all(r["customer_id"] == CID for r in all_rows)
        results.append(("alerts only to record customer", ok, None, None, len(all_rows)))
        print(f"[{'PASS' if ok else 'FAIL'}] only owner: {len(all_rows)} rows", flush=True)
        pushes = await db.customer_alerts.find({"ref_id": {"$in": [c[1] for c in created]}}, {"_id": 0, "push": 1, "event": 1}).to_list(500)
        print("push statuses:", sorted({(p.get("push") or {}).get("status") for p in pushes}), flush=True)
    finally:
        ids = [c[1] for c in created]
        r = await db.customer_alerts.delete_many({"ref_id": {"$in": ids}})
        s = await db.customer_alert_snaps.delete_many({"_id": {"$in": [f"{c}:{i}" for c, i in created]}})
        for coll, i in created:
            await db[coll].delete_one({"id": i})
        print(f"cleanup: alerts={r.deleted_count} snaps={s.deleted_count} records={len(created)}", flush=True)
        passed = sum(1 for x in results if x[1])
        print(f"SUMMARY {passed}/{len(results)} passed", flush=True)
        json.dump([list(map(str, x)) for x in results], open("/tmp/iter335_watcher.json", "w"))

asyncio.run(main())
