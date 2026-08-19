from dotenv import dotenv_values
from pymongo import MongoClient
import json

be = dotenv_values("/app/backend/.env")
db = MongoClient(be["MONGO_URL"])[be["DB_NAME"]]
SAM_ID = "7a11c9d5-8baa-455b-86d5-d510cfe21ee8"
TENANT = "tenant_rescigo_default"

custs = list(db.customers.find({"tenant_id": TENANT, "responsible_field_staff_id": SAM_ID},
                               {"_id": 0, "id": 1, "name": 1, "package_id": 1,
                                "latitude": 1, "longitude": 1, "last_location": 1}))
print("sam customers:", json.dumps(custs, indent=1, default=str)[:2500])
for c in custs:
    if c.get("package_id"):
        pkg = db.packages.find_one({"id": c["package_id"], "tenant_id": TENANT}, {"_id": 0})
        print("PKG", c["package_id"], "keys", list(pkg or {}))
        print("included_types:", json.dumps((pkg or {}).get("included_types"), indent=1, default=str)[:1200])
        print("categories:", json.dumps((pkg or {}).get("categories") or (pkg or {}).get("category_allowances"), default=str)[:800])
        break
print("tracking:", db.staff_tracking.find_one({"staff_id": SAM_ID}, {"_id": 0, "latitude": 1, "longitude": 1}))
