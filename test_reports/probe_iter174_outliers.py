import json, os
import requests
from dotenv import dotenv_values

fe = dotenv_values("/app/frontend/.env")
API = (os.environ.get("REACT_APP_BACKEND_URL") or fe.get("REACT_APP_BACKEND_URL")).rstrip("/") + "/api"
tok = json.load(open("/app/test_reports/token_iter167.json"))["token"]
h = {"Authorization": f"Bearer {tok}"}

rows = requests.get(f"{API}/live/customer-locations", headers=h, timeout=180).json()
good = [r for r in rows if abs(float(r["latitude"])) > 0.001 or abs(float(r["longitude"])) > 0.001]
print("non-zero customers:", len(good))
lats = [float(r["latitude"]) for r in good]
lngs = [float(r["longitude"]) for r in good]
print("lat range", min(lats), max(lats), " lng range", min(lngs), max(lngs))

# Kerala box roughly lat 8-13, lng 74.5-77.5
out = [r for r in good if not (8.0 <= float(r["latitude"]) <= 13.0
                               and 74.5 <= float(r["longitude"]) <= 77.5)]
print("outside-Kerala-box customers:", len(out))
for r in out[:20]:
    print("   ", r["customer_code"], r["name"][:28], r["latitude"], r["longitude"])
