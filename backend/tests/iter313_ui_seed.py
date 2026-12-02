# Iter 313 UI seed: TEST_ZRUI stock-only batch (30 bags) allocated as 3x10 packets to field staff Suresh T.
# Writes /tmp/iter313_ui.json. `--cleanup` removes the batch, its bags and packets.
import asyncio, json, sys, random
import requests, os
from core import db, create_access_token

TID = "tenant_rescigo_default"
STAFF_ID = "de81496b-5017-4992-8ec7-063397f9a674"
STATE = "/tmp/iter313_ui.json"
API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"


async def seed():
    u = await db.users.find_one({"role": "superadmin", "tenant_id": TID}, {"_id": 0, "password_hash": 0})
    tok = create_access_token(u["id"], u["email"], u["role"], u["tenant_id"])
    h = {"Authorization": f"Bearer {tok}"}
    r = requests.post(f"{API}/qr-batches", headers=h, json={
        "waste_category": "BMW", "colour_code": "yellow", "prefix": "ZRU", "start_number": random.randint(100000, 900000),
        "count": 30, "price_per_bag": 10, "batch_label": "TEST_ZRUI batch", "stock_only": True}).json()
    a = requests.post(f"{API}/qr-stock/allocate", headers=h, json={"holder_kind": "field_staff", "holder_id": STAFF_ID,
                                                                    "batch_id": r["id"], "count": 30, "pack_size": 10}).json()
    json.dump({"token": tok, "user": u, "bid": r["id"], "packets": [p["packet_no"] for p in a["packets"]],
               "packet_ids": [p["id"] for p in a["packets"]]}, open(STATE, "w"), default=str)
    print("seeded", r["id"], [p["packet_no"] for p in a["packets"]])


async def cleanup():
    s = json.load(open(STATE))
    await db.qr_packets.delete_many({"batch_id": s["bid"]})
    await db.qr_bags.delete_many({"batch_id": s["bid"]})
    await db.qr_batches.delete_one({"id": s["bid"]})
    print("cleaned", s["bid"])


asyncio.run(cleanup() if "--cleanup" in sys.argv else seed())
