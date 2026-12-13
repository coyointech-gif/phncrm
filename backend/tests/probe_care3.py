# Extra probes (read-mostly) for care3 edge cases
import os, requests, json
from dotenv import load_dotenv
from pymongo import MongoClient
load_dotenv("/app/frontend/.env"); load_dotenv("/app/backend/.env")
B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
m = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
H = lambda f: {"Authorization": "Bearer " + open(f).read().strip()}
DR, GEN, LAB = H("/root/doc_tok.txt"), H("/root/gen_tok.txt"), H("/root/lab_tok.txt")
P = B + "/service-partners/me/care"
r = requests.get(P + "/queue/patient", params={"phone": "+91 98957 70409"}, headers=DR, timeout=60); print("lookup real:", r.status_code, r.json())
for t, n in ((GEN, "gen"), (LAB, "lab")):
    r = requests.get(P + "/site", headers=t, timeout=60); print(n, "site", r.status_code, {k: r.json().get(k) for k in ("slug",)})
DATE = "2097-01-05"
before = m.op_queue_events.count_documents({"partner_id": "b7f321c1-3c1d-4c91-a21f-7b8e85292b6a", "date": DATE})
r = requests.post(P + "/queue", json={"date": DATE, "action": "status", "booking_id": "nope", "status": "bogus"}, headers=DR, timeout=60)
after = m.op_queue_events.count_documents({"partner_id": "b7f321c1-3c1d-4c91-a21f-7b8e85292b6a", "date": DATE})
print("failed action logged?", r.status_code, after - before)
r = requests.post(P + "/queue", json={"date": DATE, "action": "walk_in", "name": "TEST_ bad pm", "pay_method": "bitcoin"}, headers=DR, timeout=60)
t = r.json().get("ticket", {}); print("invalid pay_method:", r.status_code, t.get("payment"), t.get("method"))
r2 = requests.post(P + "/queue", json={"date": DATE, "action": "walk_in", "kind": "weird", "name": "TEST_ bad kind"}, headers=DR, timeout=60)
print("invalid kind:", r2.status_code, r2.json().get("ticket", {}).get("emergency"))
ids = [x for x in (t.get("booking_id"), r2.json().get("ticket", {}).get("booking_id")) if x]
m.health_bookings.delete_many({"id": {"$in": ids}})
m.op_queue_events.delete_many({"partner_id": "b7f321c1-3c1d-4c91-a21f-7b8e85292b6a", "date": DATE})
r = requests.get(B + "/public/doctors/dr-vikram-iyer", timeout=60); print("public verified:", r.json().get("verified"), r.json().get("modes"), r.json().get("fees"))
