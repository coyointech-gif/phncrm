from dotenv import dotenv_values
from pymongo import MongoClient

be = dotenv_values("/app/backend/.env")
db = MongoClient(be["MONGO_URL"])[be["DB_NAME"]]

for pfx in ("FE170_", "TEST_ITER171_"):
    print(pfx, "tasks", db.tasks.delete_many({"source": pfx}).deleted_count,
          "bags", db.qr_bags.delete_many({"qr_code": {"$regex": f"^{pfx}"}}).deleted_count,
          "drops", db.drop_locations.delete_many({"id": {"$regex": f"^{pfx}"}}).deleted_count,
          "inv", db.invoices.delete_many({"task_id": {"$regex": f"^{pfx}"}}).deleted_count,
          "coc", db.qr_chain_of_custody.delete_many({"qr_code": {"$regex": f"^{pfx}"}}).deleted_count,
          "cust", db.customers.delete_many({"id": {"$regex": f"^{pfx}"}}).deleted_count)

print("leftover tasks", db.tasks.count_documents({"source": {"$in": ["FE170_", "TEST_ITER171_"]}}))
print("leftover bags", db.qr_bags.count_documents({"qr_code": {"$regex": "^(FE170_|TEST_ITER171_)"}}))
print("leftover invoices", db.invoices.count_documents({"task_id": {"$regex": "^(FE170_|TEST_ITER171_)"}}))
