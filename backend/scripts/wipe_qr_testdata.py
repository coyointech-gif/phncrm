"""One-shot script to wipe all QR-lifecycle test data from the current
tenant's DB. Idempotent — safe to run multiple times.

Collections cleared:
  qr_bags, qr_bag_batches, delivery_challans, bag_requests,
  qr_scans, qr_batch_audit, delivery_scans

Explicitly PRESERVED:
  customers, field_staff, users, packages, waste_types, zones, wards,
  tenants, service_requests, tasks, invoices, payments, workforce
  attendance / duty sessions, audit_logs (unless meta.entity says qr)

Usage (from /app/backend):
    python3 /app/backend/scripts/wipe_qr_testdata.py --tenant tenant_rescigo_default --yes
"""
import argparse
import asyncio
import os
import sys
from dotenv import load_dotenv


COLLECTIONS = [
    "qr_bags",
    "qr_bag_batches",
    "delivery_challans",
    "bag_requests",
    "qr_scans",
    "qr_batch_audit",
    "delivery_scans",
]


async def wipe(tid: str):
    from motor.motor_asyncio import AsyncIOMotorClient
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = client[os.environ["DB_NAME"]]
    print(f"\nTenant: {tid}\nBefore:")
    for col in COLLECTIONS:
        n = await db[col].count_documents({"tenant_id": tid})
        print(f"  {col:22} {n:>8}")

    print("\nDeleting …")
    totals = {}
    for col in COLLECTIONS:
        res = await db[col].delete_many({"tenant_id": tid})
        totals[col] = res.deleted_count

    print("\nAfter:")
    for col in COLLECTIONS:
        n = await db[col].count_documents({"tenant_id": tid})
        print(f"  {col:22} {n:>8}   (deleted {totals[col]})")

    print("\nDone.")


def main():
    load_dotenv("/app/backend/.env")
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", required=True)
    ap.add_argument("--yes", action="store_true", help="Skip confirmation")
    args = ap.parse_args()
    if not args.yes:
        print(f"About to WIPE {', '.join(COLLECTIONS)} for tenant {args.tenant}")
        if input("Type YES to proceed: ").strip() != "YES":
            print("Aborted."); sys.exit(1)
    asyncio.run(wipe(args.tenant))


if __name__ == "__main__":
    main()
