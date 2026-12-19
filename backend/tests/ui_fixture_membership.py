# UI fixture for Happiness Club UI tests: `python ui_fixture_membership.py setup|cleanup`
import json
import os
import sys
import uuid
import bcrypt
import requests
from pymongo import MongoClient

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
TID = "tenant_rescigo_default"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
F = "/tmp/hc_ui_fixture.json"


def admin():
    r = requests.post(f"{API}/auth/login", json={"email": "hello.reactdm@gmail.com", "password": "Devalokam@1"}, timeout=30).json()
    if r.get("requires_otp"):
        mdb.login_otps.update_one({"id": r["challenge_id"]}, {"$set": {"otp_hash": bcrypt.hashpw(b"12345678", bcrypt.gensalt()).decode(), "attempts": 0, "consumed": False}})
        r = requests.post(f"{API}/auth/login/verify-otp", json={"challenge_id": r["challenge_id"], "otp": "12345678"}, timeout=30).json()
    return r["access_token"]


def setup():
    run = uuid.uuid4().hex[:5]
    tok = admin()
    h = {"Authorization": f"Bearer {tok}"}
    ref = mdb.customers.find_one({"phone": "9019069059"}, {"_id": 0})
    out = {"run": run, "admin_token": tok, "customers": []}
    for tag in ("A", "B"):
        cid, phone = str(uuid.uuid4()), "71" + str(uuid.uuid4().int)[:8]
        mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": f"TEST_HCUI_{tag}_{run}", "phone": phone, "phone_normalized": phone,
                                  "customer_type": "residential", "status": "active", "primary_waste_types": [], "address": "TEST address",
                                  "ward_id": ref.get("ward_id"), "lsgd_id": ref.get("lsgd_id"), "district_id": ref.get("district_id"),
                                  "customer_code": f"TESTHCUI{run}{tag}", "created_at": "2026-01-01T00:00:00+00:00", "deleted_at": None,
                                  "pin_hash": bcrypt.hashpw(b"1234", bcrypt.gensalt()).decode()})
        out["customers"].append(cid)
        out[tag] = {"id": cid, "phone": phone}
    body = {"name": f"TEST_HCUI_Plan_{run}", "fee": 99, "tier": 1, "duration_days": 30, "short_desc": "TEST UI plan", "terms": "TEST terms",
            "targeting": {"mode": "rules", "only_selected": True, "include_customer_ids": out["customers"]},
            "benefits": [{"kind": "percent", "label": "10% off pickups", "value": 10}]}
    p = requests.post(f"{API}/membership/plans", json=body, headers=h, timeout=30).json()
    requests.post(f"{API}/membership/plans/{p['id']}/status", json={"status": "active"}, headers=h, timeout=30)
    out["plan_id"] = p["id"]
    out["plans"] = [p["id"]]
    otp = requests.post(f"{API}/public/customer/login/otp", json={"phone": out["B"]["phone"]}, timeout=30).json().get("dev_otp") \
        or mdb.otps.find_one({"phone": out["B"]["phone"]})["otp"]
    r = requests.post(f"{API}/public/customer/login/verify", json={"phone": out["B"]["phone"], "otp": otp}, timeout=30).json()
    out["B"]["token"] = r["token"]
    out["B"]["customer"] = r["customer"]
    json.dump(out, open(F, "w"))
    print(json.dumps({k: v for k, v in out.items() if k != "admin_token"}, default=str))


def cleanup():
    d = json.load(open(F))
    h = {"Authorization": f"Bearer {admin()}"}
    extra = [p["id"] for p in mdb.membership_plans.find({"name": {"$regex": f"^TEST_HCUI_.*{d['run']}"}}, {"id": 1})]
    for pid in set(d["plans"] + extra):
        requests.post(f"{API}/membership/plans/{pid}/status", json={"status": "archived"}, headers=h, timeout=30)
    ids = d["customers"]
    for coll in ("customer_memberships", "membership_payments", "membership_benefit_usage", "membership_orders",
                 "membership_eligibility_overrides", "membership_popup_views", "payment_mandates", "service_requests"):
        print(coll, mdb[coll].delete_many({"customer_id": {"$in": ids}}).deleted_count)
    print("customers", mdb.customers.delete_many({"id": {"$in": ids}}).deleted_count)


if __name__ == "__main__":
    setup() if sys.argv[1] == "setup" else cleanup()
