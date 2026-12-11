# Iter 329 — helper: create a health_only TEST customer via quick sign-up, print tokens, toggle CMS browse-all
import os, sys, json, requests
from dotenv import load_dotenv
from pymongo import MongoClient
load_dotenv('/app/backend/.env'); load_dotenv('/app/frontend/.env')
sys.path.insert(0, '/app/backend')
import core  # noqa
BASE = os.environ['REACT_APP_BACKEND_URL'].rstrip('/')
TID = "tenant_rescigo_default"
mdb = MongoClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
SUPER = {"Authorization": f"Bearer {core.create_access_token('ae261b3a-cbc7-4e5b-aee9-cb953598d3e2', 'hello.reactdm@gmail.com', 'superadmin', TID)}"}


def cms(val):
    cfg = requests.get(f"{BASE}/api/crm/cms/customer-app", headers=SUPER).json()
    b = {"pages": cfg["pages"], "features": cfg["features"], "unavailable_overlays": cfg.get("unavailable_overlays"), "quick_signup_browse_all": val}
    r = requests.put(f"{BASE}/api/crm/cms/customer-app", headers=SUPER, json=b)
    print("cms", val, r.status_code)


cmd = sys.argv[1]
if cmd == "quick":
    ph = sys.argv[2]
    b = {"name": "TEST_Quick Reg", "phone": ph, "email": "", "pin": "482917"}
    r = requests.post(f"{BASE}/api/public/quick-signup/otp", json=b); print(r.status_code, r.text[:120])
    otp = mdb.otps.find_one({"phone": ph})["otp"]
    r = requests.post(f"{BASE}/api/public/quick-signup/verify", json={**b, "otp": otp})
    d = r.json(); print(json.dumps({"token": d["token"], "customer": d["customer"]}))
elif cmd == "token":
    c = mdb.customers.find_one({"phone": sys.argv[2]}, {"_id": 0})
    print(json.dumps({"token": core.create_customer_token(c["id"], c["phone"], TID), "customer": {k: c.get(k) for k in ("id", "name", "phone", "status", "email")}}))
elif cmd == "cms":
    cms(sys.argv[2] == "on")
elif cmd == "cleanup":
    for ph in sys.argv[2:]:
        r = mdb.customers.delete_many({"phone": ph, "name": {"$regex": "^TEST_"}}); print(ph, "cust", r.deleted_count)
        print(ph, "otps", mdb.otps.delete_many({"phone": ph}).deleted_count)
