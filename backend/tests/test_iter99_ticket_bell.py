"""Iter 99 — TicketBell backend polls.

Covers:
  - GET /api/tickets/assigned/poll (auth required, returns {open_assigned, latest}).
  - POST /api/tickets with assigned_to=[user_id] sets `assigned_at` on doc.
  - After POST → /tickets/assigned/poll shows the fresh ticket in `latest` and
    `open_assigned` incremented for the assignee.
"""
import os
import uuid

import bcrypt
import pytest
import requests
from pymongo import MongoClient

from conftest import TEST_SUPERADMIN_EMAIL, TEST_SUPERADMIN_PASSWORD

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE}/api"
MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ.get("DB_NAME", "test_database")
TAG = "TEST_iter99"


def _db():
    return MongoClient(MONGO_URL)[DB_NAME]


def _login_admin():
    r = requests.post(f"{API}/auth/login",
                      json={"email": TEST_SUPERADMIN_EMAIL,
                            "password": TEST_SUPERADMIN_PASSWORD}, timeout=15)
    assert r.status_code == 200, r.text
    j = r.json()
    if not j.get("requires_otp"):
        return j["access_token"], j.get("user", {})
    cid = j["challenge_id"]
    otp = "12345678"
    hashed = bcrypt.hashpw(otp.encode(), bcrypt.gensalt(rounds=10)).decode()
    _db()["login_otps"].update_one({"id": cid},
                                    {"$set": {"otp_hash": hashed, "attempts": 0}})
    r2 = requests.post(f"{API}/auth/login/verify-otp",
                       json={"challenge_id": cid, "otp": otp}, timeout=15)
    assert r2.status_code == 200, r2.text
    return r2.json()["access_token"], r2.json()["user"]


@pytest.fixture(scope="module")
def admin():
    tok, u = _login_admin()
    return {"tok": tok, "user": u, "h": {"Authorization": f"Bearer {tok}"}}


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    db = _db()
    db["tickets"].delete_many({"issue": {"$regex": TAG}})


class TestAuth:
    def test_poll_requires_auth(self):
        r = requests.get(f"{API}/tickets/assigned/poll", timeout=10)
        assert r.status_code in (401, 403), r.text


class TestPollShape:
    def test_poll_returns_expected_shape(self, admin):
        r = requests.get(f"{API}/tickets/assigned/poll",
                         headers=admin["h"], timeout=15)
        assert r.status_code == 200, r.text
        data = r.json()
        assert "open_assigned" in data
        assert "latest" in data
        assert isinstance(data["open_assigned"], int)
        # latest is either None or a dict with expected keys
        if data["latest"] is not None:
            for k in ("ticket_no", "issue"):
                assert k in data["latest"]


class TestAssignmentIncrementsPoll:
    def test_new_assignment_increments_and_shows_in_latest(self, admin):
        me = admin["user"]["id"]
        # baseline
        r0 = requests.get(f"{API}/tickets/assigned/poll",
                          headers=admin["h"], timeout=15)
        assert r0.status_code == 200
        before = r0.json()["open_assigned"]

        # create a ticket assigned to me
        issue = f"{TAG} bell-poll {uuid.uuid4().hex[:6]}"
        payload = {
            "customer_name": f"{TAG} poll-cust",
            "phone": "9999900099",
            "issue": issue,
            "priority": "high", "status": "open",
            "source": "call", "mood": "normal",
            "assigned_to": [me],
        }
        rp = requests.post(f"{API}/tickets", json=payload,
                           headers=admin["h"], timeout=15)
        assert rp.status_code == 200, rp.text
        created = rp.json()
        # `assigned_at` must be set
        assert created.get("assigned_at"), \
            f"Expected assigned_at set on created ticket, got: {created.get('assigned_at')!r}"
        ticket_no = created["ticket_no"]

        # poll again
        r1 = requests.get(f"{API}/tickets/assigned/poll",
                          headers=admin["h"], timeout=15)
        assert r1.status_code == 200
        after = r1.json()
        assert after["open_assigned"] == before + 1, \
            f"open_assigned did not increment: before={before} after={after['open_assigned']}"
        assert after["latest"] is not None
        assert after["latest"]["ticket_no"] == ticket_no
        assert issue in after["latest"]["issue"]
        # required fields per playbook
        for k in ("assigned_at", "created_at", "priority", "customer_name"):
            assert k in after["latest"], f"missing {k} in latest: {after['latest']}"
        assert after["latest"]["assigned_at"] is not None
        assert after["latest"]["priority"] == "high"

    def test_ticket_without_assignment_has_no_assigned_at(self, admin):
        payload = {
            "customer_name": f"{TAG} noassign",
            "phone": "9999900098",
            "issue": f"{TAG} no-assign {uuid.uuid4().hex[:6]}",
            "priority": "low", "status": "open",
            "source": "call", "mood": "normal",
            "assigned_to": [],
        }
        rp = requests.post(f"{API}/tickets", json=payload,
                           headers=admin["h"], timeout=15)
        assert rp.status_code == 200, rp.text
        doc = rp.json()
        assert doc.get("assigned_at") in (None, ""), \
            f"assigned_at should be None when no assignees, got: {doc.get('assigned_at')!r}"
