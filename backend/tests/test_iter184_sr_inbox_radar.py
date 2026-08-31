"""Iter 184 — SR inbox undated SRs + live-agents radar endpoint."""
import json
import os
import subprocess
from datetime import date, datetime, timedelta, timezone

import pytest
import requests
from dotenv import dotenv_values

fe = dotenv_values("/app/frontend/.env")
BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL")
            or fe.get("REACT_APP_BACKEND_URL")).rstrip("/")
API = f"{BASE_URL}/api"
SEED = "/app/test_reports/iter184_seed.py"


@pytest.fixture(scope="session")
def token():
    out = subprocess.run(["python", "/app/test_reports/iter179_seed.py", "token"],
                         capture_output=True, text=True, timeout=120)
    line = [ln for ln in out.stdout.strip().splitlines() if ln.startswith("{")][-1]
    tok = json.loads(line).get("token")
    if not tok:
        pytest.fail(f"could not mint token: {out.stdout[:300]} {out.stderr[:300]}")
    return tok


@pytest.fixture(scope="session")
def client(token):
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {token}",
                      "Content-Type": "application/json"})
    return s


@pytest.fixture(scope="module", autouse=True)
def seeded():
    subprocess.run(["python", SEED, "seed"], capture_output=True, text=True, timeout=120)
    yield
    subprocess.run(["python", SEED, "cleanup"], capture_output=True, text=True, timeout=120)


# ── live-agents endpoint ────────────────────────────────────────────
class TestLiveAgents:
    def test_requires_auth(self):
        r = requests.get(f"{API}/operations/live-agents", timeout=60)
        assert r.status_code in (401, 403), r.text[:200]

    def test_shape_and_sorting(self, client):
        r = client.get(f"{API}/operations/live-agents", params={"since_hours": 6}, timeout=90)
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        assert set(["count", "agents"]).issubset(d)
        assert d["count"] == len(d["agents"])
        ids = [a["id"] for a in d["agents"]]
        for sid in ("TEST184-A1", "TEST184-A2", "TEST184-A3"):
            assert sid in ids, f"{sid} missing from live agents"
        for a in d["agents"]:
            for k in ("id", "name", "phone", "role", "duty_status",
                      "lat", "lng", "last_seen_at", "minutes_ago"):
                assert k in a, f"missing key {k}"
            assert isinstance(a["lat"], float) and isinstance(a["lng"], float)
        mins = [a["minutes_ago"] if a["minutes_ago"] is not None else 9999
                for a in d["agents"]]
        assert mins == sorted(mins), f"not sorted ASC: {mins}"
        seeded = {a["id"]: a for a in d["agents"]}
        assert seeded["TEST184-A1"]["minutes_ago"] <= 5
        assert seeded["TEST184-A1"]["duty_status"] == "active"
        assert seeded["TEST184-A1"]["phone"] == "9100000001"

    def test_clamps_since_hours(self, client):
        low = client.get(f"{API}/operations/live-agents",
                         params={"since_hours": 0}, timeout=90)
        assert low.status_code == 200, low.text[:200]
        high = client.get(f"{API}/operations/live-agents",
                          params={"since_hours": 999}, timeout=90)
        assert high.status_code == 200, high.text[:200]
        # 45-min-old ping must be excluded at 1h?  no -> included; but a
        # since_hours=0 clamp to 1 must still return the 3-min ping.
        ids_low = [a["id"] for a in low.json()["agents"]]
        assert "TEST184-A1" in ids_low
        assert high.json()["count"] >= low.json()["count"]

    def test_negative_since_hours_clamped(self, client):
        r = client.get(f"{API}/operations/live-agents",
                       params={"since_hours": -5}, timeout=90)
        assert r.status_code == 200, r.text[:200]
        assert "TEST184-A1" in [a["id"] for a in r.json()["agents"]]


# ── sr-inbox undated SRs ────────────────────────────────────────────
class TestSrInboxUndated:
    def _inbox(self, client, **params):
        r = client.get(f"{API}/operations/sr-inbox", params=params, timeout=180)
        assert r.status_code == 200, r.text[:300]
        return r.json()

    def test_requires_auth(self):
        r = requests.get(f"{API}/operations/sr-inbox", timeout=60)
        assert r.status_code in (401, 403)

    def test_undated_open_srs_bucketed_today(self, client):
        d = self._inbox(client, view="week")
        today = datetime.now(timezone.utc).date().isoformat()
        day = next((x for x in d["days"] if x["date"] == today), None)
        assert day is not None, "today missing from week view"
        rows = {r["id"]: r for r in day["requests"]}
        for sid in ("TEST184-SR-HIGH", "TEST184-SR-EMERG"):
            assert sid in rows, f"{sid} undated SR not bucketed under today"
            assert rows[sid]["is_undated"] is True
            assert rows[sid]["preferred_date"] in (None, "")
            assert rows[sid]["scheduled_date"] in (None, "")
        assert rows["TEST184-SR-HIGH"]["priority"] == "HIGH"
        assert rows["TEST184-SR-EMERG"]["priority"] == "EMERGENCY"

    def test_completed_undated_excluded(self, client):
        d = self._inbox(client, view="week")
        all_ids = [r["id"] for day in d["days"] for r in day["requests"]]
        assert "TEST184-SR-DONE" not in all_ids, "COMPLETED undated SR leaked in"

    def test_dated_sr_regression(self, client):
        d = self._inbox(client, view="week")
        today = datetime.now(timezone.utc).date().isoformat()
        day = next(x for x in d["days"] if x["date"] == today)
        rows = {r["id"]: r for r in day["requests"]}
        assert "TEST184-SR-DATED" in rows
        row = rows["TEST184-SR-DATED"]
        assert row["is_undated"] is False
        assert row["preferred_date"] == today
        # Iter 183 surfaces still present
        assert "responsible_field_staff_name" in row
        assert "responsible_office_staff_name" in row
        # Iter 162/183 surfaces
        for k in ("nearby_agents", "weather", "delay", "is_on_premises",
                  "customer_location", "customer_priority_tier"):
            assert k in row

    def test_day_view_shows_undated(self, client):
        d = self._inbox(client, view="day")
        today = datetime.now(timezone.utc).date().isoformat()
        assert d["from_date"] == today and d["to_date"] == today
        ids = [r["id"] for r in d["days"][0]["requests"]]
        assert "TEST184-SR-HIGH" in ids
        assert d["days"][0]["urgent_count"] >= 1

    def test_totals_match_rendered_rows(self, client):
        """total_requests must equal the rows actually rendered in days;
        otherwise undated SRs silently vanish from the UI."""
        d = self._inbox(client, view="week")
        rendered = sum(day["total_count"] for day in d["days"])
        assert rendered == d["total_requests"], (
            f"total_requests={d['total_requests']} but only {rendered} rows grouped")

    def test_past_range_does_not_drop_undated_silently(self, client):
        """Explicit past range (excludes today): undated SRs are counted in
        total_requests but have no day bucket -> data loss check."""
        y = (date.today() - timedelta(days=8)).isoformat()
        y2 = (date.today() - timedelta(days=6)).isoformat()
        d = self._inbox(client, from_date=y, to_date=y2)
        rendered = sum(day["total_count"] for day in d["days"])
        assert rendered == d["total_requests"], (
            f"past-range: total_requests={d['total_requests']} vs grouped {rendered} "
            "— undated SRs counted but not shown")
