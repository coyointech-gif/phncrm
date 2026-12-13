# Snapshot/restore helper for care3 tests: doctor profile, partner site/flags, care settings
import json, os, sys
from dotenv import load_dotenv
from pymongo import MongoClient
load_dotenv("/app/backend/.env")
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
PID = "b7f321c1-3c1d-4c91-a21f-7b8e85292b6a"
F = "/root/care3_snapshot.json"
if sys.argv[1] == "save":
    snap = {"profile": mdb.doctor_profiles.find_one({"partner_id": PID}, {"_id": 0}),
            "partner": mdb.service_partners.find_one({"id": PID}, {"_id": 0, "site": 1, "feature_flags": 1, "is_verified": 1}),
            "settings": (mdb.health_ops_settings.find_one({"tenant_id": "tenant_rescigo_default"}, {"_id": 0, "care": 1}) or {}).get("care")}
    json.dump(snap, open(F, "w"), default=str)
    print(json.dumps(snap, default=str)[:3000])
else:
    s = json.load(open(F))
    mdb.doctor_profiles.replace_one({"partner_id": PID}, s["profile"], upsert=True)
    pt = s["partner"]
    unset = {k: "" for k in ("site", "feature_flags", "is_verified") if k not in pt}
    upd = {"$set": {k: v for k, v in pt.items()}}
    if unset:
        upd["$unset"] = unset
    mdb.service_partners.update_one({"id": PID}, upd)
    if s["settings"] is not None:
        mdb.health_ops_settings.update_one({"tenant_id": "tenant_rescigo_default"}, {"$set": {"care": s["settings"]}})
    print("restored")
