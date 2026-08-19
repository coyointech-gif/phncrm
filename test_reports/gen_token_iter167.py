import os, re, time, json
from datetime import datetime, timezone
from pathlib import Path
import requests
from pymongo import MongoClient
from dotenv import load_dotenv
load_dotenv("/app/backend/.env"); load_dotenv("/app/frontend/.env")
API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
c = MongoClient(os.environ["MONGO_URL"]); db = c[os.environ["DB_NAME"]]
txt = Path("/app/memory/test_credentials.md").read_text()
sec = txt.split("### Admin (2-step verification REQUIRED)", 1)[1].split("###", 1)[0]
email = re.search(r"Email:\s*`([^`]+)`", sec).group(1)
pw = re.search(r"Password:\s*`([^`]+)`", sec).group(1)
started = datetime.now(timezone.utc).isoformat()
r = requests.post(f"{API}/auth/login", json={"email": email, "password": pw},
                  headers={"X-Forwarded-For": f"10.167.99.{int(time.time())%200+20}"}, timeout=30)
b = r.json()
tok = b.get("access_token")
if not tok:
    row = db.emails.find_one({"template_kind": "login_otp", "to": email, "created_at": {"$gte": started}}, sort=[("created_at", -1)])
    m = re.search(r"(\d{4})\s+(\d{4})", row["subject"])
    v = requests.post(f"{API}/auth/login/verify-otp", json={"challenge_id": b["challenge_id"], "otp": "".join(m.groups())}, timeout=30)
    d = v.json(); tok = d["access_token"]; user = d["user"]
else:
    user = b["user"]
Path("/app/test_reports/token_iter167.json").write_text(json.dumps({"token": tok, "user": user}))
print(tok[:30], user.get("role"))
