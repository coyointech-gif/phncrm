"""One-shot demo data reset.

Preserves: users, tenants.
Wipes every other collection, then re-runs the baseline seed so the app
starts from a clean sample state.

Usage:
    cd /app/backend && python3 reset_demo.py
"""
import asyncio
import os
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")

# Ensure seed admin env defaults exist before importing core/seed
os.environ.setdefault("ADMIN_EMAIL", "admin@rescigo.health")
os.environ.setdefault("ADMIN_PASSWORD", "Admin@123")

from core import db  # noqa: E402
from seed import seed, create_indexes  # noqa: E402

PRESERVE = {"users", "tenants"}


async def main():
    cols = await db.list_collection_names()
    wiped = []
    for name in cols:
        if name in PRESERVE or name.startswith("system."):
            continue
        res = await db[name].delete_many({})
        wiped.append((name, res.deleted_count))

    print("Wiped collections:")
    for name, n in sorted(wiped):
        print(f"  {name}: {n}")

    print("\nRe-seeding baseline master data...")
    await seed()
    await create_indexes()

    print("\nFinal state:")
    cols = sorted(await db.list_collection_names())
    for c in cols:
        cnt = await db[c].count_documents({})
        print(f"  {c}: {cnt}")


if __name__ == "__main__":
    asyncio.run(main())
