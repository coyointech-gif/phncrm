# Iter 307 UI fixture for PayLinkDialog: `setup` TEST_ staff(on duty)/customer/tasks + admin token; `verify on|off`; `cleanup` by recorded ids (restores original verification flag, cancels rzp links)
import json, os, sys, uuid
import bcrypt, requests
from pymongo import MongoClient

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
TID = "tenant_rescigo_default"
PKG = "30072fe4-af87-4e6b-bd92-802d347bfdeb"
STATE = "/tmp/paylink_ui_state.json"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]

cmd = sys.argv[1]
if cmd == "setup":
    run = uuid.uuid4().hex[:6]
    cid, sid, phone = f"TEST_cust_pl_{run}", f"TEST_staff_pl_{run}", "92" + str(uuid.uuid4().int)[:8]
    cphone = "87" + str(uuid.uuid4().int)[:8]
    fs = mdb.finance_settings.find_one({"tenant_id": TID}, {"_id": 0, "invoice_verification_required": 1})
    st = {"run": run, "cid": cid, "cphone": cphone, "sid": sid, "phone": phone, "tasks": [], "srs": [],
          "orig_verify": (fs or {}).get("invoice_verification_required", "__missing__")}
    mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": f"TEST_PL UI {run}", "phone": cphone,
                              "status": "active", "package_id": PKG, "address": "TEST addr", "customer_code": f"TESTPL{run}"})
    mdb.field_staff.insert_one({"id": sid, "tenant_id": TID, "name": f"TEST_PL Staff {run}", "phone": phone, "status": "active", "role": "field_staff"})
    for tag in ("off", "on"):
        tk = f"TEST_task_pl_{run}_{tag}"
        mdb.tasks.insert_one({"id": tk, "tenant_id": TID, "customer_id": cid, "customer_name": f"TEST_PL UI {run}", "status": "pending",
                              "assigned_staff_id": sid, "priority": "MEDIUM", "date": "2026-12-01", "created_at": "2026-12-01T00:00:00+00:00"})
        st["tasks"].append(tk)
    o = requests.post(f"{API}/public/staff/login/otp", json={"phone": phone}).json()
    lr = requests.post(f"{API}/public/staff/login/verify", json={"phone": phone, "otp": o["dev_otp"]}).json()
    sh = {"Authorization": f"Bearer {lr['token']}"}
    requests.post(f"{API}/staff-app/start-duty", headers=sh, json={"latitude": 8.5, "longitude": 76.9}).raise_for_status()
    st["staff_token"], st["staff_user"] = lr["token"], lr["staff"]
    d = requests.post(f"{API}/auth/login", json={"email": "hello.reactdm@gmail.com", "password": "Devalokam@1"}).json()
    mdb.login_otps.update_one({"id": d["challenge_id"]}, {"$set": {"otp_hash": bcrypt.hashpw(b"12345678", bcrypt.gensalt()).decode(), "attempts": 0, "consumed": False}})
    a = requests.post(f"{API}/auth/login/verify-otp", json={"challenge_id": d["challenge_id"], "otp": "12345678"}).json()
    st["admin_token"], st["admin_user"] = a["access_token"], a["user"]
    json.dump(st, open(STATE, "w"))
    print(json.dumps({k: st[k] for k in ("run", "cid", "cphone", "tasks", "orig_verify")}))
elif cmd == "verify":
    mdb.finance_settings.update_one({"tenant_id": TID}, {"$set": {"invoice_verification_required": sys.argv[2] == "on"}})
    print(mdb.finance_settings.find_one({"tenant_id": TID}, {"_id": 0, "invoice_verification_required": 1}))
elif cmd == "show":
    st = json.load(open(STATE))
    for i in mdb.invoices.find({"tenant_id": TID, "customer_id": st["cid"]}, {"_id": 0, "invoice_no": 1, "status": 1, "payment_status": 1, "total": 1, "payment_link_url": 1, "source": 1}):
        print(i)
else:
    st = json.load(open(STATE))
    if st["orig_verify"] == "__missing__":
        mdb.finance_settings.update_one({"tenant_id": TID}, {"$unset": {"invoice_verification_required": ""}})
    else:
        mdb.finance_settings.update_one({"tenant_id": TID}, {"$set": {"invoice_verification_required": st["orig_verify"]}})
    invs = list(mdb.invoices.find({"tenant_id": TID, "customer_id": st["cid"]}, {"_id": 0, "id": 1, "rzp_payment_link_id": 1}))
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))
    from payment_providers import _rzp_client
    c = _rzp_client()
    for i in invs:
        if i.get("rzp_payment_link_id"):
            try:
                c.payment_link.cancel(i["rzp_payment_link_id"]); print("cancelled", i["rzp_payment_link_id"])
            except Exception as e:  # noqa: BLE001
                print("cancel fail", e)
    ids = [i["id"] for i in invs]
    print("inv", mdb.invoices.delete_many({"id": {"$in": ids}}).deleted_count)
    mdb.transactions.delete_many({"invoice_id": {"$in": ids}})
    print("tasks", mdb.tasks.delete_many({"id": {"$in": st["tasks"]}}).deleted_count)
    mdb.task_logs.delete_many({"task_id": {"$in": st["tasks"]}})
    print("cust", mdb.customers.delete_many({"id": st["cid"]}).deleted_count)
    for c2 in ("attendance", "staff_duty_sessions", "staff_tracking"):
        mdb[c2].delete_many({"staff_id": st["sid"]})
    print("staff", mdb.field_staff.delete_many({"id": st["sid"]}).deleted_count)
    print(mdb.finance_settings.find_one({"tenant_id": TID}, {"_id": 0, "invoice_verification_required": 1}))
