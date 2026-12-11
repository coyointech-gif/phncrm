# iter334: create TEST closed ticket for UI toggle check; usage: python iter334_mk.py [off|on]
import json, os, sys, requests
from dotenv import load_dotenv
load_dotenv("/app/frontend/.env")
B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
c = json.load(open("/tmp/ctok.json")); a = json.load(open("/tmp/iter334_tokens.json"))
CH = {"Authorization": f"Bearer {c['token']}"}; SH = {"Authorization": f"Bearer {a['superadmin']['token']}"}
if sys.argv[1] == "mk":
    t = requests.post(f"{B}/api/me/grievance", headers=CH, json={"issue": "TEST_toggle off ui"}).json()
    t = t.get("ticket") or t
    requests.put(f"{B}/api/tickets/{t['id']}", headers=SH, json={"status": "closed"})
    ids = json.load(open("/tmp/iter334_created.json")); ids.append(t["id"]); json.dump(ids, open("/tmp/iter334_created.json", "w"))
    print(t["id"])
else:
    print(requests.put(f"{B}/api/crm/ticket-ratings/settings", headers=SH, json={"enabled": sys.argv[1] == "on"}).json())
