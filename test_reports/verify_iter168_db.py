import os
from collections import Counter
from pymongo import MongoClient
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
c = MongoClient(os.environ["MONGO_URL"]); db = c[os.environ["DB_NAME"]]
print("indexes on customers:")
for name, spec in db.customers.index_information().items():
    print("  ", name, spec.get("key"), "unique=", spec.get("unique"))
ids = [d["id"] for d in db.customers.find({}, {"id": 1})]
dups = [k for k, v in Counter(ids).items() if v > 1]
print("total customer docs:", len(ids), "distinct ids:", len(set(ids)), "dup ids:", dups)
for x in ["938f0ab3-19f8-4bd4-ac0f-ccb175aea3b0", "e041befc-3d77-4751-a5e1-d77cd2723a45", "cfd4f46b-b58f-4f29-a2d5-a98988bd584c"]:
    print(x, "count=", db.customers.count_documents({"id": x}))
