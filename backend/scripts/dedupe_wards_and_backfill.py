"""One-time cleanup: deduplicate ward locations and re-map customers + zone links.

Background:
  • `db.locations` has 234 ward rows but 99 of them are dupes (same name +
    same parent LSGD, different ids — typically uppercase vs titlecase).
  • Customers reference the OLD ward ids; `health_zone_wards` mapping was
    later created against the NEW canonical ward ids.
  • Result: customers can't auto-resolve to a Health Zone even when the ward
    *is* mapped — because their ward_id points to a duplicate row.

Strategy:
  1. Group wards by (parent_id, normalised name) — keep one canonical id.
     The canonical id is preferred to be the one referenced in
     `health_zone_wards` (so we don't have to rewrite mappings) — falls back
     to the row with `ward_no` set, otherwise the oldest.
  2. Rewrite `customers.ward_id` from any dup → canonical.
  3. Rewrite `health_zone_wards.ward_id` from any dup → canonical (rare).
  4. Rewrite `collection_schedules.ward_id` from any dup → canonical.
  5. Delete the now-orphaned duplicate ward rows.
  6. Re-run zone backfill — every customer with a mapped ward gets `zone_id`.
"""
import asyncio
import os
from collections import defaultdict

from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv("/app/backend/.env")


async def main():
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = client[os.environ["DB_NAME"]]
    tid = "tenant_rescigo_default"

    # ----- Step 1: group ward rows -----
    wards = []
    async for w in db.locations.find(
        {"tenant_id": tid, "type": "ward"}, {"_id": 0}
    ):
        wards.append(w)
    groups: dict = defaultdict(list)
    for w in wards:
        key = ((w.get("parent_id") or ""), (w.get("name") or "").strip().upper())
        groups[key].append(w)

    # Mapped ward ids (preferred canonical pick)
    mapped = set()
    async for r in db.health_zone_wards.find(
        {"tenant_id": tid}, {"_id": 0, "ward_id": 1}
    ):
        mapped.add(r["ward_id"])

    canonical_map: dict = {}  # dup_id -> canonical_id
    keep_ids = set()
    for _, rows in groups.items():
        if len(rows) == 1:
            keep_ids.add(rows[0]["id"])
            continue
        # Pick canonical: 1) one in mapped, 2) one with ward_no, 3) oldest
        cand = next((r for r in rows if r["id"] in mapped), None)
        if not cand:
            cand = next((r for r in rows if r.get("ward_no")), None)
        if not cand:
            cand = sorted(rows, key=lambda x: x.get("created_at") or "")[0]
        canonical = cand["id"]
        keep_ids.add(canonical)
        for r in rows:
            if r["id"] != canonical:
                canonical_map[r["id"]] = canonical

    print(f"Total ward rows: {len(wards)}")
    print(f"Distinct ward groups: {len(groups)}")
    print(f"Canonical ids to keep: {len(keep_ids)}")
    print(f"Duplicates to merge: {len(canonical_map)}")
    if not canonical_map:
        print("Nothing to merge.")
        return

    # ----- Step 2: customers -----
    cust_changes = 0
    for dup_id, canonical_id in canonical_map.items():
        res = await db.customers.update_many(
            {"tenant_id": tid, "ward_id": dup_id},
            {"$set": {"ward_id": canonical_id}},
        )
        cust_changes += res.modified_count
    print(f"Customers re-pointed to canonical wards: {cust_changes}")

    # ----- Step 3: health_zone_wards -----
    hzw_changes = 0
    for dup_id, canonical_id in canonical_map.items():
        res = await db.health_zone_wards.update_many(
            {"tenant_id": tid, "ward_id": dup_id},
            {"$set": {"ward_id": canonical_id}},
        )
        hzw_changes += res.modified_count
    print(f"health_zone_wards re-pointed: {hzw_changes}")

    # ----- Step 4: collection_schedules -----
    sched_changes = 0
    for dup_id, canonical_id in canonical_map.items():
        res = await db.collection_schedules.update_many(
            {"tenant_id": tid, "ward_id": dup_id},
            {"$set": {"ward_id": canonical_id}},
        )
        sched_changes += res.modified_count
    print(f"collection_schedules re-pointed: {sched_changes}")

    # ----- Step 5: delete duplicate ward rows -----
    res = await db.locations.delete_many(
        {"tenant_id": tid, "type": "ward",
         "id": {"$in": list(canonical_map.keys())}}
    )
    print(f"Duplicate ward rows deleted: {res.deleted_count}")

    # ----- Step 6: backfill customer zones from health_zone_wards -----
    fixed = cleared = no_ward = 0
    unmapped: dict = {}
    async for c in db.customers.find(
        {"tenant_id": tid}, {"_id": 0, "id": 1, "ward_id": 1, "zone_id": 1}
    ):
        if not c.get("ward_id"):
            no_ward += 1
            continue
        link = await db.health_zone_wards.find_one(
            {"tenant_id": tid, "ward_id": c["ward_id"]},
            {"_id": 0, "zone_id": 1},
        )
        if link:
            tgt = link["zone_id"]
            if c.get("zone_id") != tgt:
                await db.customers.update_one(
                    {"id": c["id"]}, {"$set": {"zone_id": tgt}}
                )
                fixed += 1
        else:
            if c.get("zone_id"):
                await db.customers.update_one(
                    {"id": c["id"]}, {"$set": {"zone_id": None}}
                )
                cleared += 1
            unmapped[c["ward_id"]] = unmapped.get(c["ward_id"], 0) + 1
    print()
    print(f"Backfill: fixed={fixed} cleared={cleared} no_ward={no_ward} "
          f"still_unmapped_wards={len(unmapped)}")

    # Summary
    total = await db.customers.count_documents({"tenant_id": tid})
    with_zone = await db.customers.count_documents(
        {"tenant_id": tid, "zone_id": {"$nin": [None, ""]}}
    )
    no_zone = await db.customers.count_documents(
        {"tenant_id": tid, "ward_id": {"$ne": None},
         "$or": [{"zone_id": None}, {"zone_id": {"$exists": False}}]}
    )
    print(f"\nFinal — total customers: {total}, with_zone: {with_zone}, "
          f"with_ward_no_zone: {no_zone}")


if __name__ == "__main__":
    asyncio.run(main())
