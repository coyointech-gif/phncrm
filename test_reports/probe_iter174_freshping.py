import json, os, requests
from dotenv import dotenv_values
fe = dotenv_values("/app/frontend/.env")
API = (os.environ.get("REACT_APP_BACKEND_URL") or fe.get("REACT_APP_BACKEND_URL")).rstrip("/") + "/api"
tok = json.load(open("/app/test_reports/token_iter167.json"))["token"]
h = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}
rows = requests.get(f"{API}/live/staff-locations", headers=h, timeout=90).json()
sam = next(r for r in rows if r.get("staff_name") == "sam")
r = requests.post(f"{API}/live/ping", headers=h, timeout=60, json={
    "staff_id": sam["staff_id"], "latitude": 8.4674, "longitude": 77.0027,
    "activity": "collecting"})
print("ping:", r.status_code, r.text[:200])
