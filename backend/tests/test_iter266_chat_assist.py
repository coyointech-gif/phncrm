# Iter 266 · Chat assist (translate/complete/customer-context), default templates, staff push hook
import os
import subprocess
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
TOKEN = os.environ.get("ADMIN_TOKEN")
CUST_ID = "8769131f-db26-4a8c-b8e3-564634ef5e17"
H = {"Authorization": f"Bearer {TOKEN}"}
SENT = []


@pytest.fixture(scope="module")
def cust_token():
    r = requests.post(f"{BASE_URL}/api/public/customer/login/otp", json={"phone": "9019069059"})
    otp = r.json().get("dev_otp")
    if not otp:
        pytest.skip("no dev otp")
    v = requests.post(f"{BASE_URL}/api/public/customer/login/verify", json={"phone": "9019069059", "otp": otp})
    return v.json().get("token")


# Customer context for template tokens
def test_customer_context():
    r = requests.get(f"{BASE_URL}/api/chat/assist/customer-context/{CUST_ID}", headers=H)
    assert r.status_code == 200, r.text
    d = r.json()
    print(d)
    assert d["customer_name"]
    assert d["due_amount"].startswith("₹")
    assert d["wallet_balance"].startswith("₹")
    for k in ("customer_code", "zone", "next_pickup_date", "request_no"):
        assert k in d


def test_customer_context_404():
    r = requests.get(f"{BASE_URL}/api/chat/assist/customer-context/nope-xyz", headers=H)
    assert r.status_code == 404


# Auth guards
@pytest.mark.parametrize("method,path,body", [
    ("get", f"/api/chat/assist/customer-context/{CUST_ID}", None),
    ("post", "/api/chat/assist/translate", {"text": "hello", "target": "ml"}),
    ("post", "/api/chat/assist/complete", {"text": "hello there"}),
])
def test_guards(method, path, body, cust_token):
    r = getattr(requests, method)(f"{BASE_URL}{path}", json=body)
    assert r.status_code == 401, r.status_code
    r = getattr(requests, method)(f"{BASE_URL}{path}", json=body, headers={"Authorization": f"Bearer {cust_token}"})
    assert r.status_code in (401, 403), r.status_code


def test_translate_validation():
    r = requests.post(f"{BASE_URL}/api/chat/assist/translate", json={"text": "hi", "target": "fr"}, headers=H)
    assert r.status_code == 422
    r = requests.post(f"{BASE_URL}/api/chat/assist/complete", json={"text": "hi"}, headers=H)
    assert r.status_code == 422


def test_translate_ml():
    r = requests.post(f"{BASE_URL}/api/chat/assist/translate",
                      json={"text": "Your pickup is scheduled tomorrow.", "target": "ml"}, headers=H, timeout=60)
    assert r.status_code == 200, r.text
    t = r.json()["text"]
    print(t)
    assert any("\u0d00" <= ch <= "\u0d7f" for ch in t)
    assert r.json()["cached"] is False


def test_complete():
    r = requests.post(f"{BASE_URL}/api/chat/assist/complete",
                      json={"text": "your bag will deliver tmrw pls keep"}, headers=H, timeout=60)
    assert r.status_code == 200, r.text
    print(r.json())
    assert len(r.json()["suggestion"]) > 5


# Default templates
def test_default_templates():
    r = requests.get(f"{BASE_URL}/api/reply-templates", headers=H)
    assert r.status_code == 200
    data = r.json()
    items = data if isinstance(data, list) else (data.get("items") or data.get("templates") or [])
    titles = [t["title"] for t in items]
    for t in ("Pickup reminder", "Payment due", "Bag delivery", "Welcome"):
        assert titles.count(t) == 1, (t, titles.count(t))


# Staff start + reply (push hook) + translate cache on message
def test_start_reply_and_translate_cache():
    r = requests.post(f"{BASE_URL}/api/chat/conversations/start",
                      json={"customer_id": CUST_ID, "text": "TEST_ iter266 start"}, headers=H, timeout=30)
    assert r.status_code == 200, r.text
    conv = r.json()["conversation"]
    SENT.append(r.json()["message"]["id"])
    r2 = requests.post(f"{BASE_URL}/api/chat/conversations/{conv['id']}/messages",
                       json={"text": "TEST_ iter266 reply"}, headers=H, timeout=30)
    assert r2.status_code == 200, r2.text
    mid = r2.json()["message"]["id"]
    SENT.append(mid)
    t1 = requests.post(f"{BASE_URL}/api/chat/assist/translate",
                       json={"text": "TEST_ iter266 reply", "target": "en", "message_id": mid}, headers=H, timeout=60)
    assert t1.status_code == 200 and t1.json()["cached"] is False
    t2 = requests.post(f"{BASE_URL}/api/chat/assist/translate",
                       json={"text": "TEST_ iter266 reply", "target": "en", "message_id": mid}, headers=H, timeout=60)
    assert t2.status_code == 200 and t2.json()["cached"] is True
    assert t2.json()["text"] == t1.json()["text"]
    time.sleep(3)
    log = subprocess.run("tail -n 300 /var/log/supervisor/backend.err.log", shell=True,
                         capture_output=True, text=True).stdout
    print([l for l in log.splitlines() if "push" in l.lower() or "fcm" in l.lower()][-10:])
    assert "Traceback" not in log.split("TEST_")[-1] if "TEST_" in log else True
    print("SENT", SENT)
