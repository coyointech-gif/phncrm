# Seed/cleanup TEST alerts for UI checks (iter335). usage: python iter335_ui_alerts.py seed|clean
import asyncio, os, sys, json
sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
import customer_alerts as ca
from core import db

CID = "8769131f-db26-4a8c-b8e3-564634ef5e17"
TID = "tenant_rescigo_default"


async def seed():
    out = {}
    specs = [
        ("service_completed", "TEST-UI-SR1", "/me/tracking/TEST-UI-SR1", "service_request", {"ref_no": "SRTESTUI1"}),
        ("wallet_credited", "TEST-UI-W1", "/me/wallet", "wallet", {"amount": 100, "balance": 500}),
        ("invoice_generated", "TEST-UI-INV1", "/me/dues", "invoice", {"ref_no": "INVTESTUI1", "amount": 300}),
        ("request_submitted", "TEST-UI-BAG1", "/me/requests?focus=TEST-UI-BAG1", "bag_request", {"ref_no": "BRTESTUI1"}),
        ("payment_failed", "TEST-UI-PAY1", "/me/dues", "payment", {"amount": 99}),
        ("partner_arrived", "TEST-UI-SR2", "/me/tracking/TEST-UI-SR2", "service_request", {"ref_no": "SRTESTUI2", "who": "TEST Ravi"}),
    ]
    for ev, rid, link, rt, ctx in specs:
        d = await ca.notify_customer(tenant_id=TID, customer_id=CID, event=ev, dedupe_key=f"TEST-UI:{rid}:{ev}",
                                     link=link, ref_type=rt, ref_id=rid, **ctx)
        out[ev] = d["id"] if d else None
    await asyncio.sleep(1)
    print(json.dumps(out))


async def clean():
    r = await db.customer_alerts.delete_many({"ref_id": {"$regex": "^TEST-UI-"}, "customer_id": CID})
    print("deleted", r.deleted_count)

asyncio.run(seed() if sys.argv[1] == "seed" else clean())
