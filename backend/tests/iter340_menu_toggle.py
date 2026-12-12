# Iter 340 helper: python iter340_menu_toggle.py soon <key> | restore   (saves original menus to /tmp/iter340_menus.json)
import json, os, sys, requests
from dotenv import load_dotenv
load_dotenv("/app/frontend/.env")
B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
H = {"Authorization": "Bearer " + open("/root/sa_tok.txt").read().strip()}
SAVE = "/tmp/iter340_menus.json"
cfg = requests.get(f"{B}/crm/cms/customer-app", headers=H, timeout=60).json()
menus = cfg.get("menus") or cfg.get("config", {}).get("menus")
def strip(ms):
    return [{k: m.get(k, "") for k in ("key", "label", "to", "icon", "state", "soon_note")} for m in ms]
if sys.argv[1] == "soon":
    if not os.path.exists(SAVE):
        json.dump(menus, open(SAVE, "w"))
    keys = sys.argv[2:]
    for place in ("top", "bottom"):
        for m in menus[place]:
            if m["key"] in keys:
                m["state"] = "soon"
    r = requests.put(f"{B}/crm/cms/customer-app/menus", headers=H, json={"top": strip(menus["top"]), "bottom": strip(menus["bottom"])}, timeout=60)
    print(r.status_code, [(m["key"], m["state"], m["to"]) for m in r.json().get("top", r.json().get("menus", {}).get("top", []))] if r.ok else r.text)
else:
    orig = json.load(open(SAVE))
    r = requests.put(f"{B}/crm/cms/customer-app/menus", headers=H, json={"top": strip(orig["top"]), "bottom": strip(orig["bottom"])}, timeout=60)
    now = requests.get(f"{B}/crm/cms/customer-app", headers=H, timeout=60).json()["menus"]
    print(r.status_code, "restored equal:", strip(now["top"]) == strip(orig["top"]) and strip(now["bottom"]) == strip(orig["bottom"]))
    os.remove(SAVE)
