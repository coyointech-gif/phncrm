# Iter 304 fixture: TEST_ staff/customers/packages/QR bags (waste_type_id=null) for POS waste-type fallback; `setup` / `cleanup` by recorded ids
import json, os, sys, uuid
import requests
from pymongo import MongoClient

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
TID = "tenant_rescigo_default"
RED_STAR = "30072fe4-af87-4e6b-bd92-802d347bfdeb"
STATE = "/tmp/pos_wt_state.json"
mdb = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))[os.environ.get("DB_NAME", "test_database")]


def setup():
    run = uuid.uuid4().hex[:6].upper()
    sid, phone = f"TEST_staff_{run}", "93" + str(uuid.uuid4().int)[:8]
    st = {"run": run, "sid": sid, "phone": phone, "customers": [], "packages": [], "bags": [], "invoices": [], "tasks": [], "srs": []}
    mdb.field_staff.insert_one({"id": sid, "tenant_id": TID, "name": f"TEST_POS Staff {run}", "phone": phone,
                                "status": "active", "role": "field_staff"})
    mix, haz = f"TEST_pkg_mix_{run}", f"TEST_pkg_haz_{run}"
    mdb.packages.insert_many([
        {"id": mix, "tenant_id": TID, "name": f"TEST_MIX {run}", "price": 100.0, "gst_percent": 5.0, "gst_inclusive": True, "status": "active",
         "items": [{"kind": "waste", "category": "BMW", "name": "Category: BMW", "allowed_quantity": 2.0, "excess_rate": 50.0},
                   {"kind": "waste", "category": "D-BMW", "name": "Category: D-BMW", "allowed_quantity": 2.0, "excess_rate": 50.0}]},
        {"id": haz, "tenant_id": TID, "name": f"TEST_HAZ {run}", "price": 50.0, "gst_percent": 5.0, "gst_inclusive": True, "status": "active",
         "items": [{"kind": "waste", "category": "Hazardous", "name": "Category: Hazardous", "allowed_quantity": 1.0, "excess_rate": 50.0}]},
    ])
    st["packages"] += [mix, haz]
    st["pkg_mix"], st["pkg_haz"] = mix, haz
    for key, pkg in (("cust_red", RED_STAR), ("cust_mix", mix), ("cust_haz", haz), ("cust_ui", RED_STAR), ("cust_ui_haz", haz)):
        cid = f"TEST_cust_{key}_{run}"
        ph = "8" + str(uuid.uuid4().int)[:9]
        mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": f"TEST_POS {key} {run}", "phone": ph, "status": "active",
                                  "package_id": pkg, "address": "TEST addr", "customer_code": f"TEST{key}{run}"})
        st["customers"].append(cid); st[key] = cid; st[key + "_phone"] = ph
    def bag(code, cid, cat, wt=None):
        mdb.qr_bags.insert_one({"id": f"TEST_bag_{code}", "tenant_id": TID, "qr_code": code, "prefix": "TQ", "waste_category": cat,
                                "waste_type_id": wt, "status": "delivered", "customer_id": cid, "created_at": "2026-11-30T00:00:00+00:00"})
        st["bags"].append(code)
        return code
    st["bag_red"] = bag(f"TQ{run}R1", st["cust_red"], "D-BMW")
    st["bag_red_explicit"] = bag(f"TQ{run}R2", st["cust_red"], "D-BMW")
    st["bag_mix_dbmw"] = bag(f"TQ{run}M1", st["cust_mix"], "D-BMW")
    st["bag_mix_other"] = bag(f"TQ{run}M2", st["cust_mix"], "Plastic")
    st["bag_ui1"] = bag(f"TQ{run}U1", st["cust_ui"], "D-BMW")
    st["bag_ui2"] = bag(f"TQ{run}U2", st["cust_ui"], "D-BMW")
    # login + duty
    o = requests.post(f"{API}/public/staff/login/otp", json={"phone": phone}); o.raise_for_status()
    lr = requests.post(f"{API}/public/staff/login/verify", json={"phone": phone, "otp": o.json()["dev_otp"]}).json()
    st["staff_token"], st["staff_user"] = lr["token"], lr["staff"]
    h = {"Authorization": f"Bearer {lr['token']}"}
    requests.post(f"{API}/staff-app/start-duty", headers=h, json={"latitude": 8.5, "longitude": 76.9}).raise_for_status()
    json.dump(st, open(STATE, "w"))
    return st


def cleanup(st=None):
    st = st or json.load(open(STATE))
    inv_ids = list(st["invoices"]) + [i["id"] for i in mdb.invoices.find(
        {"tenant_id": TID, "customer_id": {"$in": st["customers"]}}, {"_id": 0, "id": 1})]
    print("inv", mdb.invoices.delete_many({"id": {"$in": inv_ids}}).deleted_count)
    print("bags", mdb.qr_bags.delete_many({"tenant_id": TID, "qr_code": {"$in": st["bags"]}}).deleted_count)
    mdb.qr_chain_of_custody.delete_many({"tenant_id": TID, "qr_code": {"$in": st["bags"]}})
    mdb.alerts.delete_many({"tenant_id": TID, "type": "qr.manual_entry", "target_id": {"$in": [f"TEST_bag_{c}" for c in st["bags"]]}})
    mdb.tasks.delete_many({"id": {"$in": st["tasks"]}}); mdb.task_logs.delete_many({"task_id": {"$in": st["tasks"]}})
    mdb.service_requests.delete_many({"id": {"$in": st["srs"]}})
    print("cust", mdb.customers.delete_many({"id": {"$in": st["customers"]}}).deleted_count)
    print("pkg", mdb.packages.delete_many({"id": {"$in": st["packages"]}}).deleted_count)
    for c in ("attendance", "staff_duty_sessions", "staff_tracking"):
        mdb[c].delete_many({"staff_id": st["sid"]})
    print("staff", mdb.field_staff.delete_many({"id": st["sid"]}).deleted_count)


if __name__ == "__main__":
    if sys.argv[1] == "setup":
        s = setup(); print(json.dumps({k: v for k, v in s.items() if k not in ("staff_user",)}, indent=1))
    else:
        cleanup()
