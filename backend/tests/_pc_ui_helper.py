# Helper for Phone CRM v2 UI tests: login (patched OTP), create/cleanup TEST_ customer, post live events.
import json, os, sys, uuid, bcrypt, requests
from datetime import datetime, timezone
from pymongo import MongoClient

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
TID = "tenant_rescigo_default"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
CTX = "/tmp/pc_ctx.json"


def login():
    r = requests.post(f"{API}/auth/login", json={"email": "hello.reactdm@gmail.com", "password": "Devalokam@1"}, timeout=30).json()
    mdb.login_otps.update_one({"id": r["challenge_id"]}, {"$set": {"otp_hash": bcrypt.hashpw(b"12345678", bcrypt.gensalt()).decode(), "attempts": 0, "consumed": False}})
    return requests.post(f"{API}/auth/login/verify-otp", json={"challenge_id": r["challenge_id"], "otp": "12345678"}, timeout=30).json()


cmd = sys.argv[1]
if cmd == "setup":
    d = login()
    cid = str(uuid.uuid4()); phone = "73" + str(uuid.uuid4().int)[:8]
    mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": "TEST_PCUI_Customer", "phone": phone, "phone_normalized": phone,
                              "customer_type": "residential", "status": "active", "customer_code": "TESTPCUI" + phone[-4:],
                              "created_at": "2026-01-01T00:00:00+00:00", "deleted_at": None})
    json.dump({"token": d["access_token"], "user": d["user"], "cid": cid, "phone": phone}, open(CTX, "w"))
    print(json.dumps({"cid": cid, "phone": phone}))
elif cmd == "event":  # event <key> <state> <number> [controls]
    c = json.load(open(CTX))
    body = {"event_id": uuid.uuid4().hex, "call_key": sys.argv[2], "state": sys.argv[3], "number": sys.argv[4], "direction": "incoming",
            "at": datetime.now(timezone.utc).isoformat(), "controls": ["answer", "end", "mute", "hold"]}
    r = requests.post(f"{API}/crm/phone/events", json=body, headers={"Authorization": f"Bearer {c['token']}"}, timeout=30)
    print(r.status_code, r.json()["call"]["id"])
elif cmd == "cleanup":
    c = json.load(open(CTX))
    nums = sys.argv[2:] + [c["phone"]]
    calls = [x["id"] for x in mdb.phone_calls.find({"tenant_id": TID, "staff_id": c["user"]["id"], "phone_normalized": {"$in": nums}}, {"id": 1})]
    print("calls", mdb.phone_calls.delete_many({"id": {"$in": calls}}).deleted_count,
          "cbs", mdb.phone_callbacks.delete_many({"tenant_id": TID, "call_id": {"$in": calls}}).deleted_count,
          "cmds", mdb.phone_call_commands.delete_many({"tenant_id": TID, "call_id": {"$in": calls}}).deleted_count)
    print("cust", mdb.customers.delete_many({"id": c["cid"]}).deleted_count)
