# UI fixture for iter 303: `setup` makes TEST_ staff/customer/SRs(HIGH)/tasks + a flagged draft; `cleanup` deletes by recorded ids
import json, os, sys, uuid
import bcrypt, requests
from pymongo import MongoClient

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
TID = "tenant_rescigo_default"
PKG = "30072fe4-af87-4e6b-bd92-802d347bfdeb"
STATE = "/tmp/be_ui_state.json"
mdb = MongoClient("mongodb://localhost:27017")["test_database"]

if sys.argv[1] == "setup":
    run = uuid.uuid4().hex[:6]
    high = mdb.extra_charges.find_one({"tenant_id": TID, "priority": "HIGH"}, {"_id": 0})
    cid, sid, phone = f"TEST_cust_{run}", f"TEST_staff_{run}", "92" + str(uuid.uuid4().int)[:8]
    mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": f"TEST_UI Booked {run}", "phone": "9000000555",
                              "status": "active", "package_id": PKG, "address": "TEST addr", "customer_code": f"TEST{run}"})
    mdb.field_staff.insert_one({"id": sid, "tenant_id": TID, "name": f"TEST_UI Staff {run}", "phone": phone, "status": "active", "role": "field_staff"})
    st = {"cid": cid, "sid": sid, "phone": phone, "high": high["id"], "srs": [], "tasks": [], "invoices": []}
    for tag in ("draft", "open"):
        srid, tk = f"TEST_sr_{run}_{tag}", f"TEST_task_{run}_{tag}"
        mdb.service_requests.insert_one({"id": srid, "tenant_id": TID, "request_no": f"TESTSR{run}{tag}", "customer_id": cid,
                                         "status": "SCHEDULED", "priority": "HIGH", "package_id": PKG, "extra_charge_ids": [high["id"]],
                                         "assigned_staff_id": sid, "created_at": "2026-11-30T00:00:00+00:00"})
        mdb.tasks.insert_one({"id": tk, "tenant_id": TID, "customer_id": cid, "customer_name": f"TEST_UI Booked {run}", "status": "pending",
                              "assigned_staff_id": sid, "service_request_id": srid, "service_request_no": f"TESTSR{run}{tag}",
                              "priority": "HIGH", "date": "2026-11-30", "created_at": "2026-11-30T00:00:00+00:00"})
        st["srs"].append(srid); st["tasks"].append(tk)
    json.dump(st, open(STATE, "w"))
    print("staff in db:", mdb.field_staff.count_documents({"id": sid}))
    o = requests.post(f"{API}/public/staff/login/otp", json={"phone": phone}); print(o.status_code, o.text[:200])
    otp = o.json()["dev_otp"]
    lr = requests.post(f"{API}/public/staff/login/verify", json={"phone": phone, "otp": otp}).json()
    sh = {"Authorization": f"Bearer {lr['token']}"}
    requests.post(f"{API}/staff-app/start-duty", headers=sh, json={"latitude": 8.5, "longitude": 76.9}).raise_for_status()
    r = requests.post(f"{API}/staff-app/tasks/{st['tasks'][0]}/draft-invoice", headers=sh,
                      json={"bag_type": "non_qr", "primary": {"package_id": PKG, "waste_lines": []}, "extra_charge_ids": []})
    r.raise_for_status()
    inv = mdb.invoices.find_one({"task_id": st["tasks"][0]}, {"_id": 0, "id": 1})
    st["invoices"].append(inv["id"])
    mdb.invoices.update_one({"id": inv["id"]}, {"$set": {"extra_charge_ids": []}})  # simulate legacy draft missing booked charge
    st["staff_token"], st["staff_user"] = lr["token"], lr["staff"]
    # admin token
    d = requests.post(f"{API}/auth/login", json={"email": "hello.reactdm@gmail.com", "password": "Devalokam@1"}).json()
    mdb.login_otps.update_one({"id": d["challenge_id"]}, {"$set": {"otp_hash": bcrypt.hashpw(b"12345678", bcrypt.gensalt()).decode(), "attempts": 0, "consumed": False}})
    a = requests.post(f"{API}/auth/login/verify-otp", json={"challenge_id": d["challenge_id"], "otp": "12345678"}).json()
    st["admin_token"], st["admin_user"] = a["access_token"], a["user"]
    json.dump(st, open(STATE, "w"))
    print(json.dumps({k: st[k] for k in ("invoices", "tasks", "high")}))
else:
    st = json.load(open(STATE))
    print("inv", mdb.invoices.delete_many({"id": {"$in": st["invoices"]}}).deleted_count)
    print("tasks", mdb.tasks.delete_many({"id": {"$in": st["tasks"]}}).deleted_count)
    mdb.task_logs.delete_many({"task_id": {"$in": st["tasks"]}})
    print("srs", mdb.service_requests.delete_many({"id": {"$in": st["srs"]}}).deleted_count)
    print("cust", mdb.customers.delete_many({"id": st["cid"]}).deleted_count)
    for c in ("attendance", "staff_duty_sessions", "staff_tracking"):
        mdb[c].delete_many({"staff_id": st["sid"]})
    print("staff", mdb.field_staff.delete_many({"id": st["sid"]}).deleted_count)
