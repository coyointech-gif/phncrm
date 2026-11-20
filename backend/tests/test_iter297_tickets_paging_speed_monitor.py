# Iter 297 — Tickets server-side paging (/api/tickets/page) + Speed Monitor (/api/perf/beacon, /api/admin/speed-monitor)
import json
import os
import subprocess
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
RUN = uuid.uuid4().hex[:6].upper()
TAG = f"TEST_PG{RUN}"


def _tokens():
    out = subprocess.run(["python3", "/tmp/mint.py"], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


TOK = _tokens()


def H(role):
    return {"Authorization": f"Bearer {TOK[role]['token']}"}


def _mongo(script):
    code = (
        "import asyncio,sys,json\nfrom dotenv import load_dotenv\nload_dotenv('/app/backend/.env')\n"
        "sys.path.insert(0,'/app/backend')\nfrom core import db\n"
        f"async def m():\n{script}\nasyncio.run(m())\n"
    )
    r = subprocess.run(["python3", "-c", code], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout


@pytest.fixture(scope="module")
def tickets():
    ids = []
    sa = H("superadmin")
    mgr_id = TOK["manager"]["id"]
    for i in range(23):
        body = {"customer_name": f"TEST_Cust{RUN} {i}", "phone": f"+91000{RUN[:0]}00{i:05d}",
                "issue": f"{TAG} issue number {i}", "source": "call" if i % 2 else "whatsapp",
                "mood": "angry" if i < 3 else "normal", "status": "open" if i < 10 else ("in_progress" if i < 15 else "closed"),
                "assigned_to": [mgr_id] if i < 4 else []}
        r = requests.post(f"{API}/tickets", json=body, headers=sa, timeout=30)
        assert r.status_code == 200, r.text
        ids.append(r.json()["id"])
    # backdate a few created_at values for age filters
    now = datetime.now(timezone.utc)
    old3 = (now - timedelta(days=3, hours=20)).isoformat()
    old10 = (now - timedelta(days=10)).isoformat()
    old40 = (now - timedelta(days=40)).isoformat()
    _mongo(
        f"    await db.tickets.update_many({{'id':{{'$in':{ids[16:18]!r}}}}},{{'$set':{{'created_at':'{old3}','updated_at':'{old3}'}}}})\n"
        f"    await db.tickets.update_many({{'id':{{'$in':{ids[18:20]!r}}}}},{{'$set':{{'created_at':'{old10}','updated_at':'{old10}'}}}})\n"
        f"    await db.tickets.update_many({{'id':{{'$in':{ids[20:21]!r}}}}},{{'$set':{{'created_at':'{old40}','updated_at':'{old40}'}}}})\n"
    )
    yield ids
    _mongo(f"    r=await db.tickets.delete_many({{'id':{{'$in':{ids!r}}}}})\n    print(r.deleted_count)")


def page(role="superadmin", **params):
    params.setdefault("q", TAG)
    r = requests.get(f"{API}/tickets/page", params=params, headers=H(role), timeout=30)
    return r


class TestTicketsPage:
    def test_shape_and_paging(self, tickets):
        r = page(page=1, page_size=10)
        assert r.status_code == 200, r.text
        d = r.json()
        assert set(["items", "total", "page", "page_size", "pages"]) <= set(d)
        assert d["total"] == 23 and d["pages"] == 3 and len(d["items"]) == 10
        it = d["items"][0]
        assert "activity_log" not in it and "_id" not in it
        assert "hours_since_activity" in it
        d3 = page(page=3, page_size=10).json()
        assert len(d3["items"]) == 3
        all_ids = {x["id"] for p in (1, 2, 3) for x in page(page=p, page_size=10).json()["items"]}
        assert all_ids == set(tickets)

    def test_sorted_desc(self, tickets):
        items = page(page=1, page_size=50).json()["items"]
        cs = [x["created_at"] for x in items]
        assert cs == sorted(cs, reverse=True)

    def test_beyond_last_page_and_bounds(self, tickets):
        d = page(page=99, page_size=10).json()
        assert d["items"] == [] and d["total"] == 23
        assert page(page=0).status_code == 422
        assert page(page_size=5).status_code == 422
        assert page(page_size=101).status_code == 422

    def test_status_filters(self, tickets):
        assert page(status="active", page_size=50).json()["total"] == 15
        assert page(status="open", page_size=50).json()["total"] == 10
        assert page(status="in_progress", page_size=50).json()["total"] == 5
        assert page(status="closed", page_size=50).json()["total"] == 8

    def test_source_mood(self, tickets):
        assert page(source="whatsapp", page_size=50).json()["total"] == 12
        assert page(mood="angry", page_size=50).json()["total"] == 3

    def test_age_filters(self, tickets):
        tot = lambda a: page(age=a, page_size=50).json()["total"]
        assert tot("today") == 18
        assert tot("newer_2d") == 18
        assert tot("newer_7d") == 20
        assert tot("older_2d") == 5
        assert tot("older_7d") == 3
        assert tot("older_30d") == 1
        assert tot("bogus") == 23

    def test_search_fields(self, tickets):
        r = requests.get(f"{API}/tickets/page", params={"q": f"test_cust{RUN.lower()} 7"}, headers=H("superadmin"))
        assert r.json()["total"] == 1
        one = page(page_size=50).json()["items"][0]
        r = requests.get(f"{API}/tickets/page", params={"q": one["ticket_no"].lower()}, headers=H("superadmin"))
        assert any(x["id"] == one["id"] for x in r.json()["items"])
        r = requests.get(f"{API}/tickets/page", params={"q": one["phone"]}, headers=H("superadmin"))
        assert any(x["id"] == one["id"] for x in r.json()["items"])
        r = requests.get(f"{API}/tickets/page", params={"q": "(.*"}, headers=H("superadmin"))
        assert r.status_code == 200

    def test_mine(self, tickets):
        d = page(role="manager", mine="true", page_size=50).json()
        assert d["total"] == 4
        assert all(TOK["manager"]["id"] in x.get("assigned_to", []) for x in d["items"])

    def test_tag_filter(self, tickets):
        r = requests.get(f"{API}/tickets/page", params={"tag": TAG}, headers=H("superadmin"))
        assert r.json()["total"] == 23

    def test_unauth(self):
        assert requests.get(f"{API}/tickets/page").status_code in (401, 403)

    def test_legacy_list_still_works(self, tickets):
        r = requests.get(f"{API}/tickets", headers=H("superadmin"), timeout=30)
        assert r.status_code == 200 and isinstance(r.json(), list)
        assert set(tickets) <= {x["id"] for x in r.json()}
        r = requests.get(f"{API}/tickets", params={"chat_conversation_id": "nope"}, headers=H("superadmin"))
        assert r.status_code == 200 and r.json() == []


class TestSpeedMonitor:
    def test_beacon_and_monitor(self):
        page_name = f"/TEST_{RUN}/tickets"
        stats = [{"page": page_name, "endpoint": "GET /tickets/page", "count": 4, "total_ms": 20000,
                  "max_ms": 20000, "slow": 2, "timeouts": 1, "errors": 0}]
        r = requests.post(f"{API}/perf/beacon", json={"stats": stats}, headers=H("manager"))
        assert r.status_code == 200 and r.json()["saved"] == 1
        r = requests.post(f"{API}/perf/beacon", json={"stats": stats}, headers=H("superadmin"))
        assert r.status_code == 200
        try:
            r = requests.get(f"{API}/admin/speed-monitor", params={"days": 7}, headers=H("superadmin"))
            assert r.status_code == 200, r.text
            d = r.json()
            assert len(d["days"]) == 7
            today = d["days"][0]
            assert today["requests"] >= 8 and today["timeouts"] >= 2
            assert any(p["name"] == page_name and p["count"] == 8 and p["avg_ms"] == 5000 and p["timeouts"] == 2
                       for p in today["slowest_pages"])
            assert any(p["name"] == page_name for p in d["pages"])
            assert any(e["name"] == "GET /tickets/page" for e in d["endpoints"])
            for k in ("requests", "avg_ms", "max_ms", "slow", "timeouts", "slowest_pages", "day"):
                assert k in today
        finally:
            _mongo(f"    await db.perf_stats.delete_many({{'page':'{page_name}'}})")

    def test_monitor_forbidden_for_others(self):
        assert requests.get(f"{API}/admin/speed-monitor", headers=H("manager")).status_code == 403
        assert requests.get(f"{API}/admin/speed-monitor", headers=H("admin")).status_code in (401, 403)  # preview admin user inactive -> 401
        assert requests.get(f"{API}/admin/speed-monitor").status_code in (401, 403)

    def test_beacon_validation(self):
        bad = [{"page": "x", "endpoint": "y", "count": 0, "total_ms": 1, "max_ms": 1, "slow": 0, "timeouts": 0, "errors": 0}]
        assert requests.post(f"{API}/perf/beacon", json={"stats": bad}, headers=H("manager")).status_code == 422
        assert requests.post(f"{API}/perf/beacon", json={"stats": []}, headers=H("manager")).json()["saved"] == 0
        assert requests.post(f"{API}/perf/beacon", json={"stats": []}).status_code in (401, 403)
        assert requests.get(f"{API}/admin/speed-monitor", params={"days": 8}, headers=H("superadmin")).status_code == 422
