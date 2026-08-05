"""Read the newest test login OTP from the email audit collection."""
import re
import sys
import time

from dotenv import dotenv_values
from pymongo import MongoClient

email = sys.argv[1]
started = sys.argv[2]
env = dotenv_values("/app/backend/.env")
client = MongoClient(env["MONGO_URL"])
db = client[env["DB_NAME"]]
try:
    row = None
    for _ in range(30):
        row = db.emails.find_one(
            {"template_kind": "login_otp", "to": email, "created_at": {"$gte": started}},
            sort=[("created_at", -1)],
        )
        if row:
            break
        time.sleep(0.2)
    if not row:
        raise RuntimeError("OTP email audit row not found")
    match = re.search(r"(\d{4})\s+(\d{4})", row.get("subject", ""))
    if not match:
        raise RuntimeError("OTP missing from email subject")
    print("".join(match.groups()))
finally:
    client.close()
