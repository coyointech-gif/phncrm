"""Iter 103 — Workforce activity report + performance tracking endpoints.

Covers:
  - GET /api/workforce/report/activity?format=json  shape + bucket labels + row math
  - format=csv MIME/filename
  - format=pdf MIME + size >3KB + starts with %PDF-
  - month=YYYY-MM bounds override start/end
  - user_id filter narrows results
  - GET /api/workforce/performance  shape + sort order
  - 401 without auth
"""
import os
from datetime import datetime, timezone, timedelta

import bcrypt
import pytest
import requests
from pymongo import MongoClient

from conftest import TEST_SUPERADMIN_EMAIL, TEST_SUPERADMIN_PASSWORD

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE}/api"
MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ.get("DB_NAME", "test_database")


def _db():
    return MongoClient(MONGO_URL)[DB_NAME]


def _login_admin():
    r = requests.post(f"{API}/auth/login",
                      json={"email": TEST_SUPERADMIN_EMAIL,
                            "password": TEST_SUPERADMIN_PASSWORD}, timeout=20)
    assert r.status_code == 200, r.text
    j = r.json()
    if not j.get("requires_otp"):
        return j["access_token"]
    cid = j["challenge_id"]
    otp = "12345678"
    hashed = bcrypt.hashpw(otp.encode(), bcrypt.gensalt(rounds=10)).decode()
    _db()["login_otps"].update_one({"id": cid},
                                    {"$set": {"otp_hash": hashed, "attempts": 0}})
    r2 = requests.post(f"{API}/auth/login/verify-otp",
                       json={"challenge_id": cid, "otp": otp}, timeout=20)
    assert r2.status_code == 200, r2.text
    return r2.json()["access_token"]


@pytest.fixture(scope="module")
def admin_headers():
    tok = _login_admin()
    return {"Authorization": f"Bearer {tok}"}


EXPECTED_BUCKETS = [
    "Customers added", "Customers edited", "Customers verified",
    "Service requests created", "Service requests assigned",
    "Invoices generated", "Invoices approved", "Payments verified",
    "Bags distributed", "Tickets created", "Leads created",
    "Chats handled", "Waste pickups",
]


# --- 30-day window used by most tests ---
def _range_params():
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=30)
    return {"start_date": start.date().isoformat(),
            "end_date": end.date().isoformat()}


class TestAuthGate:
    def test_activity_requires_auth(self):
        r = requests.get(f"{API}/workforce/report/activity", timeout=15)
        assert r.status_code in (401, 403), r.text

    def test_performance_requires_auth(self):
        r = requests.get(f"{API}/workforce/performance", timeout=15)
        assert r.status_code in (401, 403), r.text


class TestActivityJson:
    def test_shape_and_bucket_labels(self, admin_headers):
        r = requests.get(f"{API}/workforce/report/activity",
                         params={"format": "json", **_range_params()},
                         headers=admin_headers, timeout=60)
        assert r.status_code == 200, r.text
        j = r.json()
        # top-level keys
        for k in ("label", "logs", "time_totals", "activity"):
            assert k in j, f"missing key {k}"
        # bucket labels exact set (order too)
        assert j["activity"]["bucket_labels"] == EXPECTED_BUCKETS
        assert len(EXPECTED_BUCKETS) == 13
        # rows list of dicts
        rows = j["activity"]["rows"]
        assert isinstance(rows, list)
        # Row math: sum(buckets)+other actions == total? total counts ALL rows,
        # buckets may miss un-bucketed actions. So sum(buckets) <= total.
        for row in rows[:20]:
            assert set(row["buckets"].keys()) == set(EXPECTED_BUCKETS)
            assert sum(row["buckets"].values()) <= row["total"]
            for k in ("user_id", "name", "role", "buckets", "total"):
                assert k in row

    def test_month_bounds_overrides_range(self, admin_headers):
        # Pick previous month
        now = datetime.now(timezone.utc)
        y, m = (now.year, now.month - 1) if now.month > 1 else (now.year - 1, 12)
        month = f"{y:04d}-{m:02d}"
        r = requests.get(f"{API}/workforce/report/activity",
                         params={"format": "json", "month": month,
                                 "start_date": "2000-01-01",
                                 "end_date": "2000-01-02"},
                         headers=admin_headers, timeout=60)
        assert r.status_code == 200
        assert r.json()["label"] == month  # month wins

    def test_user_id_filter(self, admin_headers):
        # Grab a user_id that has activity from the unfiltered call
        r = requests.get(f"{API}/workforce/report/activity",
                         params={"format": "json", **_range_params()},
                         headers=admin_headers, timeout=60)
        rows = r.json()["activity"]["rows"]
        if not rows:
            pytest.skip("no activity in window to filter by user")
        uid = next((row["user_id"] for row in rows
                    if row["user_id"] and row["user_id"] != "unknown"), None)
        if not uid:
            pytest.skip("no non-unknown user_id in rows")
        r2 = requests.get(f"{API}/workforce/report/activity",
                          params={"format": "json", "user_id": uid,
                                  **_range_params()},
                          headers=admin_headers, timeout=60)
        assert r2.status_code == 200
        j2 = r2.json()
        # All logs must belong to the filtered user
        for l in j2["logs"][:100]:
            assert l.get("user_id") == uid
        # activity.rows should only contain this user (or be empty)
        for row in j2["activity"]["rows"]:
            assert row["user_id"] == uid


class TestActivityCsv:
    def test_csv_stream(self, admin_headers):
        r = requests.get(f"{API}/workforce/report/activity",
                         params={"format": "csv", **_range_params()},
                         headers=admin_headers, timeout=60)
        assert r.status_code == 200, r.text
        assert "text/csv" in r.headers.get("content-type", "")
        cd = r.headers.get("content-disposition", "")
        assert "attachment" in cd and ".csv" in cd
        # First line should be the header
        first = r.text.splitlines()[0]
        assert first.split(",")[:5] == ["Timestamp", "User", "Action", "Target", "Meta"]


class TestActivityPdf:
    def test_pdf_stream(self, admin_headers):
        r = requests.get(f"{API}/workforce/report/activity",
                         params={"format": "pdf", **_range_params()},
                         headers=admin_headers, timeout=90)
        assert r.status_code == 200, r.text[:400]
        assert r.headers.get("content-type", "").startswith("application/pdf")
        cd = r.headers.get("content-disposition", "")
        assert "attachment" in cd and "activity_" in cd and ".pdf" in cd
        body = r.content
        assert body[:5] == b"%PDF-", f"bad magic: {body[:8]!r}"
        assert len(body) > 3000, f"pdf too small: {len(body)}B"


class TestPerformance:
    def test_shape_and_sort(self, admin_headers):
        r = requests.get(f"{API}/workforce/performance",
                         params=_range_params(),
                         headers=admin_headers, timeout=60)
        assert r.status_code == 200, r.text
        j = r.json()
        for k in ("label", "bucket_labels", "rows"):
            assert k in j
        assert j["bucket_labels"] == EXPECTED_BUCKETS
        rows = j["rows"]
        # sorted DESC by (total + active_hours*5)
        prev = None
        for row in rows:
            for k in ("user_id", "name", "buckets", "total",
                      "active_hours", "break_minutes", "idle_minutes",
                      "days_worked"):
                assert k in row, f"row missing {k}: {row}"
            score = row["total"] + row["active_hours"] * 5
            if prev is not None:
                assert score <= prev + 1e-6
            prev = score
