import os, sys, json
sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
from pymongo import MongoClient
from core import create_access_token
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
out = {}
for k, email in [("super", "hello.reactdm@gmail.com"), ("admin", "reactdms@gmail.com"), ("manager", "manager@rescigo.health")]:
    u = db.users.find_one({"email": email}, {"_id": 0, "id": 1, "role": 1, "tenant_id": 1, "email": 1})
    if not u:
        print("missing", email); continue
    out[k] = create_access_token(u["id"], u["email"], u["role"], u["tenant_id"])
    print(k, u["role"], u["tenant_id"])
# reactdms@gmail.com is soft-deleted (deleted_at set) -> create a temporary TEST_ admin for role checks
tid = "TEST_iter281_admin"
db.users.update_one({"id": tid}, {"$setOnInsert": {"id": tid, "email": "test_iter281_admin@example.com", "name": "TEST_ admin",
                     "role": "admin", "status": "active", "tenant_id": "tenant_rescigo_default"}}, upsert=True)
out["admin"] = create_access_token(tid, "test_iter281_admin@example.com", "admin", "tenant_rescigo_default")
if "--cleanup" in sys.argv:
    print("deleted", db.users.delete_one({"id": tid}).deleted_count); sys.exit()
json.dump(out, open("/tmp/toks281.json", "w"))
