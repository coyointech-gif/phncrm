# Iter 333 — customer app redesign regression: /api/me/tickets support_phone, chat multi-turn, requests data
import json
import os
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")


@pytest.fixture(scope="module")
def cust():
    tok = json.load(open("/tmp/ctok.json"))["token"]
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
    return s


# Tickets list keeps tickets + hide_after_days and adds support_phone
def test_me_tickets_shape(cust):
    r = cust.get(f"{BASE_URL}/api/me/tickets", timeout=60)
    assert r.status_code == 200
    d = r.json()
    assert isinstance(d["tickets"], list)
    assert isinstance(d["hide_after_days"], int)
    assert "support_phone" in d
    assert d["support_phone"] is None or isinstance(d["support_phone"], str)
    for t in d["tickets"]:
        assert "_id" not in t and "replies_count" in t


def test_me_tickets_unauth():
    r = requests.get(f"{BASE_URL}/api/me/tickets", timeout=60)
    assert r.status_code in (401, 403)


# Chat multi-turn: 2 messages, each persisted once, bot replies come back
def test_chat_multi_turn(cust):
    before = cust.get(f"{BASE_URL}/api/me/chat/messages", timeout=60).json()
    ids = []
    for txt in ["TEST_ hello rigo", "TEST_ where is my pickup"]:
        r = cust.post(f"{BASE_URL}/api/me/chat/messages", json={"text": txt}, timeout=60)
        assert r.status_code == 200, r.text
        m = r.json().get("message")
        assert m and m["text"] == txt and m["sender"] == "customer"
        ids.append(m["id"])
        time.sleep(1.5)
    after = cust.get(f"{BASE_URL}/api/me/chat/messages", timeout=60).json()
    all_ids = [m["id"] for m in after]
    assert len(all_ids) == len(set(all_ids)), "duplicate ids"
    new = [m for m in after if m["id"] not in {x["id"] for x in before}]
    assert sum(1 for m in new if m["id"] in ids) == 2
    assert any(m["sender"] in ("bot", "staff", "system") for m in new), "no reply"


def test_requests_lists(cust):
    a = cust.get(f"{BASE_URL}/api/me/service-requests", timeout=60)
    b = cust.get(f"{BASE_URL}/api/me/bag-requests", timeout=60)
    assert a.status_code == 200 and b.status_code == 200
    assert isinstance(a.json(), list) and isinstance(b.json(), list)
