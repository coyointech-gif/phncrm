import os, json, random, requests
from pymongo import MongoClient
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
U = "https://rescigo-master-panel.preview.emergentagent.com/api"
phone = "98765" + f"{random.randint(0, 99999):05d}"
body = {"name": "TEST_ravi kumar", "phone": phone, "pin": "482613"}
r = requests.post(f"{U}/public/quick-signup/otp", json=body); print(r.status_code, r.text[:200])
otp = db.otps.find_one({"phone": phone, "purpose": "quick_signup"})["otp"]
r = requests.post(f"{U}/public/quick-signup/verify", json={**body, "otp": otp}); print(r.status_code)
d = r.json(); tok = d["token"]; h = {"Authorization": f"Bearer {tok}"}
for lab, lat in (("home", 12.97), ("office", 12.93)):
    x = requests.post(f"{U}/me/saved-places", headers=h, json={"latitude": lat, "longitude": 77.59, "address": f"TEST {lab} street, Bengaluru, Karnataka", "label": lab})
    print(lab, x.status_code)
pl = requests.get(f"{U}/me/saved-places", headers=h).json(); print(pl)
json.dump({"token": tok, "user": d["customer"], "places": pl}, open("/tmp/ho_tok.json", "w"))
