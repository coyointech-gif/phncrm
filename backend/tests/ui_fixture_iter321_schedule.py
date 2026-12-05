# Iter 321 UI fixture — TEST_ vvip customer with wallet + responsible TEST_ staff. Usage: seed|clean (state /tmp/iter321_ui.json)
import json, os, sys, uuid
from datetime import datetime, timezone
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
sys.path.insert(0, "/app/backend")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
T = "tenant_rescigo_default"
PKG = "30072fe4-af87-4e6b-bd92-802d347bfdeb"
STATE = "/tmp/iter321_ui.json"


def seed():
    from core import create_access_token
    run = uuid.uuid4().hex[:6]
    zw = db.customers.find_one({"tenant_id": T, "status": "active", "zone_id": {"$nin": [None, ""]}}, {"_id": 0, "zone_id": 1, "ward_id": 1})
    cid, sid = f"TEST_cust_i321ui_{run}", f"TEST_staff_i321ui_{run}"
    now = datetime.now(timezone.utc).isoformat()
    db.field_staff.insert_one({"id": sid, "tenant_id": T, "name": f"AAA TEST_Staff {run}", "phone": "86" + str(uuid.uuid4().int)[:8],
                               "status": "active", "role": "field_staff", "created_at": now})
    db.customers.insert_one({"id": cid, "tenant_id": T, "name": f"TEST_SchedUI {run}", "phone": "85" + str(uuid.uuid4().int)[:8],
                             "status": "active", "customer_code": f"TESTSU{run}", "package_id": PKG, "zone_id": zw["zone_id"],
                             "ward_id": zw["ward_id"], "priority_tier": "vvip", "wallet_balance": 987654.5,
                             "responsible_field_staff_id": sid, "created_at": now, "updated_at": now})
    u = db.users.find_one({"role": "superadmin", "tenant_id": T, "deleted_at": None}, {"_id": 0})
    st = {"cid": cid, "sid": sid, "token": create_access_token(u["id"], u["email"], u["role"], T),
          "user": {k: u.get(k) for k in ("id", "email", "role", "tenant_id", "name")}}
    json.dump(st, open(STATE, "w"))
    print(json.dumps({"cid": cid, "sid": sid}))


def clean():
    s = json.load(open(STATE))
    for sr in db.service_requests.find({"customer_id": s["cid"], "tenant_id": T}, {"_id": 0, "id": 1}):
        db.tasks.delete_many({"service_request_id": sr["id"]})
    print("srs", db.service_requests.delete_many({"customer_id": s["cid"], "tenant_id": T}).deleted_count)
    db.customers.delete_one({"id": s["cid"]})
    db.field_staff.delete_one({"id": s["sid"]})
    print("cleaned")


if __name__ == "__main__":
    {"seed": seed, "clean": clean}[sys.argv[1]]()
