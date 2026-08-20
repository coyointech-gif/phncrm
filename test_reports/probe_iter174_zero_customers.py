import json, os
import requests
from dotenv import dotenv_values

fe = dotenv_values("/app/frontend/.env")
API = (os.environ.get("REACT_APP_BACKEND_URL") or fe.get("REACT_APP_BACKEND_URL")).rstrip("/") + "/api"
tok = json.load(open("/app/test_reports/token_iter167.json"))["token"]
h = {"Authorization": f"Bearer {tok}"}

rows = requests.get(f"{API}/live/customer-locations", headers=h, timeout=120).json()
zero = [r for r in rows if abs(float(r["latitude"])) < 0.001 and abs(float(r["longitude"])) < 0.001]
print("customer rows:", len(rows), "zero-coord rows:", len(zero))
for r in zero[:5]:
    print("  ", r["name"], r["customer_code"], r["latitude"], r["longitude"])

srows = requests.get(f"{API}/live/staff-locations", headers=h, timeout=120).json()
print("staff rows:", len(srows))
for r in srows:
    print("  ", r.get("staff_name"), r["latitude"], r["longitude"], r.get("updated_at"), "stale=", r.get("stale"))
