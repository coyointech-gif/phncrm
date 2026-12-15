# WhatsApp CRM iter355: Rigo smart reply suggestions + template submission / status filtering.
# SAFE: uses fake number 919999000111/919999000112; never submits a valid template to Meta; never sends real messages.
import os, time, asyncio, uuid
import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api/crm/whatsapp"
SUP = {"Authorization": f"Bearer {open('/root/wa_superadmin.tok').read().strip()}"}
OFF = {"Authorization": f"Bearer {open('/root/wa_office_staff.tok').read().strip()}"}
PHONE, PHONE2 = "919999000111", "919999000112"


def mongo(coro_fn):
    async def run():
        c = AsyncIOMotorClient(os.environ["MONGO_URL"])
        try:
            return await coro_fn(c[os.environ["DB_NAME"]])
        finally:
            c.close()
    return asyncio.run(run())


@pytest.fixture(scope="module")
def token():
    r = requests.get(f"{API}/settings", headers=SUP, timeout=30)
    assert r.status_code == 200
    return r.json()["verify_token"]


def _hook(token, phone, msg):
    body = {"object": "whatsapp_business_account", "entry": [{"id": "x", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "contacts": [{"wa_id": phone, "profile": {"name": "TEST_Suggest"}}],
        "messages": [{"from": phone, "id": f"wamid.TEST_{uuid.uuid4().hex}", "timestamp": str(int(time.time())), **msg}]}}]}]}
    r = requests.post(f"{BASE_URL}/api/public/whatsapp/webhook/{token}", json=body, timeout=30)
    assert r.status_code == 200 and r.json().get("ok") is True


def _find_conv(phone, wait=20):
    for _ in range(wait):
        r = requests.get(f"{API}/conversations", headers=SUP, params={"q": phone[-10:]}, timeout=30)
        assert r.status_code == 200
        rows = r.json() if isinstance(r.json(), list) else r.json().get("items", [])
        hit = [c for c in rows if c.get("phone") == phone]
        if hit:
            return hit[0]
        time.sleep(1)
    return None


# --- Smart reply suggestions ---
class TestSuggestions:
    def test_auto_suggest_after_inbound(self, token):
        _hook(token, PHONE, {"type": "text", "text": {"body": "Hi, when is my next waste pickup scheduled?"}})
        conv = _find_conv(PHONE)
        assert conv, "conversation not created from webhook"
        sug = None
        for _ in range(30):
            d = requests.get(f"{API}/conversations/{conv['id']}", headers=SUP, timeout=30).json()
            last_in = [m for m in d["messages"] if m["direction"] == "in" and m.get("body")][-1]
            s = d["conversation"].get("suggestion")
            if s and s.get("for_msg_id") == last_in["id"]:
                sug = s
                break
            time.sleep(3)
        assert sug and isinstance(sug["text"], str) and len(sug["text"]) > 5, "no auto suggestion within 90s"
        print("AUTO SUGGESTION:", sug["text"][:200])

    def test_suggest_with_hint_office_staff(self):
        conv = _find_conv(PHONE)
        r = requests.post(f"{API}/conversations/{conv['id']}/suggest", headers=OFF, json={"hint": "offer Friday pickup"}, timeout=120)
        assert r.status_code == 200, r.text
        t = r.json()["text"]
        assert isinstance(t, str) and len(t) > 5
        print("HINT SUGGESTION:", t[:200])
        d = requests.get(f"{API}/conversations/{conv['id']}", headers=SUP, timeout=30).json()
        assert d["conversation"]["suggestion"]["text"] == t

    def test_suggest_no_inbound_text_400(self, token):
        _hook(token, PHONE2, {"type": "image", "image": {"id": "TEST_media", "mime_type": "image/jpeg"}})
        conv = _find_conv(PHONE2)
        assert conv
        r = requests.post(f"{API}/conversations/{conv['id']}/suggest", headers=OFF, json={}, timeout=60)
        assert r.status_code == 400, r.text
        assert "Nothing to reply" in r.json()["detail"]

    def test_suggest_unknown_conv_404(self):
        r = requests.post(f"{API}/conversations/nope-{uuid.uuid4().hex}/suggest", headers=OFF, json={}, timeout=30)
        assert r.status_code == 404

    def test_ai_suggest_toggle(self):
        assert requests.put(f"{API}/settings/ai-suggest", headers=OFF, json={"on": False}, timeout=30).status_code == 403
        r = requests.put(f"{API}/settings/ai-suggest", headers=SUP, json={"on": False}, timeout=30)
        assert r.status_code == 200 and r.json()["on"] is False
        assert requests.get(f"{API}/settings", headers=SUP, timeout=30).json()["ai_suggest"] is False
        r = requests.put(f"{API}/settings/ai-suggest", headers=SUP, json={"on": True}, timeout=30)
        assert r.status_code == 200
        assert requests.get(f"{API}/settings", headers=SUP, timeout=30).json()["ai_suggest"] is True


# --- Template submission validations (never valid → never reaches Meta) ---
class TestSubmit:
    def test_out_of_order_blanks(self):
        r = requests.post(f"{API}/templates/submit", headers=SUP, json={"name": "zz_order_test", "body": "Hi {{1}} and {{3}}", "examples": ["a", "b", "c"]}, timeout=30)
        assert r.status_code == 400 and "Number the blanks in order" in r.json()["detail"]

    def test_missing_examples(self):
        r = requests.post(f"{API}/templates/submit", headers=SUP, json={"name": "zz_ex_test", "body": "Hi {{1}} bill {{2}}", "examples": ["a"]}, timeout=30)
        assert r.status_code == 400 and "sample value" in r.json()["detail"]
        r = requests.post(f"{API}/templates/submit", headers=SUP, json={"name": "zz_ex_test", "body": "Hi {{1}}", "examples": [" "]}, timeout=30)
        assert r.status_code == 400

    def test_office_staff_forbidden(self):
        r = requests.post(f"{API}/templates/submit", headers=OFF, json={"name": "zz_off_test", "body": "Hi"}, timeout=30)
        assert r.status_code == 403

    def test_bad_name_422(self):
        r = requests.post(f"{API}/templates/submit", headers=SUP, json={"name": "Bad Name", "body": "Hi"}, timeout=30)
        assert r.status_code == 422

    def test_duplicate_name_400(self):
        r = requests.post(f"{API}/templates", headers=SUP, json={"name": "zz_dup_api", "language": "en", "category": "utility", "header_type": "none", "body": "Hi"}, timeout=30)
        assert r.status_code in (200, 201), r.text
        tid = r.json()["id"]
        try:
            r = requests.post(f"{API}/templates/submit", headers=SUP, json={"name": "zz_dup_api", "language": "en", "body": "Hi"}, timeout=30)
            assert r.status_code == 400 and "already exists" in r.json()["detail"]
        finally:
            assert requests.delete(f"{API}/templates/{tid}", headers=SUP, timeout=30).status_code in (200, 204)


# --- PENDING templates are blocked from sending ---
class TestPendingBlocked:
    def test_pending_template_rejected_on_send(self):
        tpl_id = "TEST_pending_" + uuid.uuid4().hex[:8]

        async def ins(db):
            s = await db.wa_settings.find_one({}, {"_id": 0, "tenant_id": 1})
            await db.wa_templates.insert_one({"id": tpl_id, "tenant_id": s["tenant_id"], "name": "zz_pending_test", "language": "en", "category": "utility",
                                              "header_type": "none", "body": "Hi", "var_count": 0, "status": "PENDING", "created_at": "2026-12-15T00:00:00"})
        mongo(ins)
        try:
            rows = requests.get(f"{API}/templates", headers=SUP, timeout=30).json()
            row = [t for t in rows if t["id"] == tpl_id]
            assert row and row[0]["status"] == "PENDING"
            conv = _find_conv(PHONE)
            r = requests.post(f"{API}/conversations/{conv['id']}/template", headers=SUP, json={"template_id": tpl_id, "values": []}, timeout=30)
            print("send pending:", r.status_code, r.text[:200])
            assert r.status_code >= 400 and "pending" in r.text.lower()
        finally:
            mongo(lambda db: db.wa_templates.delete_one({"id": tpl_id}))
