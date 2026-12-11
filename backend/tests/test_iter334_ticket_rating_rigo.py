# Iter 334 — Ticket Rating (customer + office) and Rigo live answers regression
import json
import os
import time

import pytest
import requests
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
CTOK = json.load(open("/tmp/ctok.json"))
ATOK = json.load(open("/tmp/iter334_tokens.json"))


def H(tok):
    return {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}


CUST = H(CTOK["token"])
SUPER = H(ATOK["superadmin"]["token"])
MGR = H(ATOK["manager"]["token"])

CREATED = []  # ticket ids for teardown (done by conftest-free DB cleanup script)


def _new_ticket(text):
    r = requests.post(f"{BASE_URL}/api/me/grievance", headers=CUST, json={"issue": f"TEST_{text}", "mood": "normal"}, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    t = d.get("ticket") or d
    CREATED.append(t["id"])
    with open("/tmp/iter334_created.json", "w") as f:
        json.dump(CREATED, f)
    return t["id"]


def _close(tid, status="closed"):
    r = requests.put(f"{BASE_URL}/api/tickets/{tid}", headers=SUPER, json={"status": status}, timeout=30)
    assert r.status_code == 200, r.text


# Ticket rating — customer side
class TestRating:
    def test_flow(self):
        tid = _new_ticket("rating open ticket")
        # open -> 400
        r = requests.post(f"{BASE_URL}/api/me/tickets/{tid}/rating", headers=CUST, json={"stars": 4}, timeout=30)
        assert r.status_code == 400
        # 422 for 0/6
        for s in (0, 6):
            r = requests.post(f"{BASE_URL}/api/me/tickets/{tid}/rating", headers=CUST, json={"stars": s}, timeout=30)
            assert r.status_code == 422
        r = requests.post(f"{BASE_URL}/api/me/tickets/{tid}/rating", headers=CUST, json={"stars": 4, "comment": "x" * 501}, timeout=30)
        assert r.status_code == 422
        # 404 for unknown/other
        r = requests.post(f"{BASE_URL}/api/me/tickets/nonexistent-xyz/rating", headers=CUST, json={"stars": 4}, timeout=30)
        assert r.status_code == 404
        _close(tid)
        r = requests.post(f"{BASE_URL}/api/me/tickets/{tid}/rating", headers=CUST, json={"stars": 2, "comment": "  TEST_slow reply  "}, timeout=30)
        assert r.status_code == 200, r.text
        cr = r.json()["customer_rating"]
        assert cr["stars"] == 2 and cr["comment"] == "TEST_slow reply" and cr["rated_at"]
        # second try -> 409
        r = requests.post(f"{BASE_URL}/api/me/tickets/{tid}/rating", headers=CUST, json={"stars": 5}, timeout=30)
        assert r.status_code == 409
        # detail persisted + rating_enabled
        d = requests.get(f"{BASE_URL}/api/me/tickets/{tid}", headers=CUST, timeout=30).json()
        assert d["rating_enabled"] is True
        assert d["ticket"]["customer_rating"]["stars"] == 2
        lst = requests.get(f"{BASE_URL}/api/me/tickets", headers=CUST, timeout=30).json()
        assert lst["rating_enabled"] is True
        assert any(t["id"] == tid and t.get("customer_rating", {}).get("stars") == 2 for t in lst["tickets"])

    def test_resolved_ok_and_high_rating(self):
        tid = _new_ticket("rating resolved ticket")
        _close(tid, "resolved")
        r = requests.post(f"{BASE_URL}/api/me/tickets/{tid}/rating", headers=CUST, json={"stars": 5}, timeout=30)
        assert r.status_code == 200, r.text
        assert r.json()["customer_rating"]["comment"] is None

    def test_no_auth(self):
        r = requests.post(f"{BASE_URL}/api/me/tickets/abc/rating", json={"stars": 4}, timeout=30)
        assert r.status_code in (401, 403)


# Ticket rating — office summary + settings
class TestOffice:
    def test_summary(self):
        r = requests.get(f"{BASE_URL}/api/crm/ticket-ratings/summary", headers=SUPER, timeout=30)
        assert r.status_code == 200
        d = r.json()
        for k in ("enabled", "count", "avg", "distribution", "by_staff", "recent_low"):
            assert k in d
        assert d["count"] >= 2
        assert sum(d["distribution"].values()) == d["count"]
        avgs = [s["avg"] for s in d["by_staff"]]
        assert avgs == sorted(avgs)
        assert any(x.get("comment") == "TEST_slow reply" for x in d["recent_low"])
        r = requests.get(f"{BASE_URL}/api/crm/ticket-ratings/summary", headers=MGR, timeout=30)
        assert r.status_code == 200

    def test_summary_customer_forbidden(self):
        r = requests.get(f"{BASE_URL}/api/crm/ticket-ratings/summary", headers=CUST, timeout=30)
        assert r.status_code in (401, 403)

    def test_settings_toggle(self):
        r = requests.put(f"{BASE_URL}/api/crm/ticket-ratings/settings", headers=MGR, json={"enabled": False}, timeout=30)
        assert r.status_code == 403
        try:
            r = requests.put(f"{BASE_URL}/api/crm/ticket-ratings/settings", headers=SUPER, json={"enabled": False}, timeout=30)
            assert r.status_code == 200 and r.json()["enabled"] is False
            assert requests.get(f"{BASE_URL}/api/me/tickets", headers=CUST, timeout=30).json()["rating_enabled"] is False
            tid = _new_ticket("rating while off")
            _close(tid)
            r = requests.post(f"{BASE_URL}/api/me/tickets/{tid}/rating", headers=CUST, json={"stars": 3}, timeout=30)
            assert r.status_code == 403
            s = requests.get(f"{BASE_URL}/api/crm/ticket-ratings/summary", headers=SUPER, timeout=30).json()
            assert s["enabled"] is False
        finally:
            r = requests.put(f"{BASE_URL}/api/crm/ticket-ratings/settings", headers=SUPER, json={"enabled": True}, timeout=30)
            assert r.status_code == 200 and r.json()["enabled"] is True


# Rigo live answers
QUESTIONS = [
    ("When is my next pickup?", ["SR2600921", ["06 Apr", "6 Apr", "April 6", "6th April", "06 April", "6 April"]]),
    ("How much is my latest invoice?", ["RSG-INV-2026-000235", ["380"]]),
    ("What is my total due?", [None, ["11,153", "11153"]]),
    ("What is my bag order status?", ["BR-000002", ["pending"]]),
    ("What's my wallet balance?", [None, ["1,551", "1551"]]),
]


def _ask(q):
    r = requests.post(f"{BASE_URL}/api/me/chat/messages", headers=CUST, json={"text": q}, timeout=90)
    assert r.status_code == 200, r.text
    mid = r.json()["message"]["id"]
    for _ in range(15):
        msgs = requests.get(f"{BASE_URL}/api/me/chat/messages", headers=CUST, timeout=30).json()
        items = msgs.get("messages", msgs) if isinstance(msgs, dict) else msgs
        ids = [m["id"] for m in items]
        if mid in ids:
            after = items[ids.index(mid) + 1:]
            ai = [m for m in after if m.get("sender_id") == "ai"]
            if ai:
                return ai[0]
        time.sleep(2)
    return None


@pytest.mark.parametrize("q,exp", QUESTIONS)
def test_rigo_live(q, exp):
    m = _ask(q)
    assert m is not None, "no AI reply"
    txt = m["text"]
    print(f"\nQ: {q}\nA: {txt} [sender={m.get('sender')}]")
    with open("/tmp/iter334_rigo.log", "a") as f:
        f.write(f"Q: {q}\nA: {txt} [sender={m.get('sender')}]\n")
    code, vals = exp
    if code:
        assert code in txt
    assert any(v.lower() in txt.lower() for v in vals)
    assert "can't see" not in txt.lower() and "cannot see" not in txt.lower()
