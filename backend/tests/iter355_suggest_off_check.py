# iter355: with ai_suggest off, an inbound text must NOT produce an auto suggestion (restores ai_suggest=true)
import os, time, uuid, requests
from dotenv import load_dotenv
load_dotenv("/app/frontend/.env")
B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/"); API = B + "/api/crm/whatsapp"
H = {"Authorization": f"Bearer {open('/root/wa_superadmin.tok').read().strip()}"}
CID = "06698828-7941-462c-9c9a-f041b04cb38a"
tok = requests.get(f"{API}/settings", headers=H).json()["verify_token"]
requests.put(f"{API}/settings/ai-suggest", headers=H, json={"on": False})
try:
    body = {"entry": [{"changes": [{"value": {"messages": [{"from": "919999000111", "id": f"wamid.TEST_{uuid.uuid4().hex}", "type": "text", "text": {"body": "Are you open on Sunday?"}}]}}]}]}
    print("hook", requests.post(f"{B}/api/public/whatsapp/webhook/{tok}", json=body).status_code)
    time.sleep(25)
    d = requests.get(f"{API}/conversations/{CID}", headers=H).json()
    last_in = [m for m in d["messages"] if m["direction"] == "in" and m.get("body")][-1]
    s = d["conversation"].get("suggestion") or {}
    print("last_in:", last_in["body"], "| suggestion for latest:", s.get("for_msg_id") == last_in["id"])
finally:
    print("restore", requests.put(f"{API}/settings/ai-suggest", headers=H, json={"on": True}).json())
