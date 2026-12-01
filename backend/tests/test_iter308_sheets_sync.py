"""Iter 308 — Google Sheets nightly sync: admin status/run/toggle, cron auth+dedupe, _clean/_fmt units."""
import asyncio
import os
import sys
import time
import uuid

import pytest
import requests

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
SUPER_ID = "ae261b3a-cbc7-4e5b-aee9-cb953598d3e2"
MANAGER_ID = "a0c632c2-14df-4c83-8eec-261c2bd0019d"
TID = "tenant_rescigo_default"


def _tok(uid, email, role):
    from core import create_access_token
    return create_access_token(uid, email, role, TID)


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_tok(SUPER_ID, 'hello.reactdm@gmail.com', 'superadmin')}"
    return s


@pytest.fixture(scope="module")
def mgr():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_tok(MANAGER_ID, 'manager@rescigo.health', 'manager')}"
    return s


# ---- Unit: secret stripping and formatting ----
class TestUnits:
    def test_clean_drops_secrets(self):
        from sheets_sync_routes import _clean
        d = {"name": "A", "password_hash": "x", "delivery_pin": "1", "razorpay_signature": "s", "otp": "1",
             "otp_code": "2", "pin": "9", "access_token": "t", "totp_secret": "q", "_id": "o", "phone": "9",
             "pincode": "682001", "webauthn_credentials": [], "api_key": "k"}
        out = _clean(d)
        assert set(out) == {"name", "phone", "pincode"}

    def test_fmt(self):
        from sheets_sync_routes import _fmt
        assert _fmt("2026-12-01T18:30:00+00:00") == "02/12/2026 00:00"
        assert _fmt("2026-12-01T10:00:00Z") == "01/12/2026 15:30"
        assert _fmt("2026-12-01T10:00:00") == "01/12/2026 15:30"
        assert _fmt("2026-12-01") == "01/12/2026"
        assert _fmt(True) == "Yes" and _fmt(None) == "" and _fmt(5) == 5
        assert _fmt(["a", "b"]) == "a, b"


# ---- Role gating ----
class TestAuth:
    def test_status_superadmin(self, sa):
        r = sa.get(f"{API}/admin/sheets-sync")
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ("connected", "enabled", "running", "spreadsheet_url", "last_result", "last_tabs"):
            assert k in d
        assert d["connected"] is True

    def test_manager_403(self, mgr):
        assert mgr.get(f"{API}/admin/sheets-sync").status_code == 403
        assert mgr.post(f"{API}/admin/sheets-sync/run").status_code == 403
        assert mgr.put(f"{API}/admin/sheets-sync/enabled", json={"enabled": False}).status_code == 403

    def test_no_token_401(self):
        assert requests.get(f"{API}/admin/sheets-sync").status_code in (401, 403)


# ---- Toggle ----
class TestToggle:
    def test_toggle_off_on(self, sa):
        r = sa.put(f"{API}/admin/sheets-sync/enabled", json={"enabled": False})
        assert r.status_code == 200 and r.json()["enabled"] is False
        assert sa.get(f"{API}/admin/sheets-sync").json()["enabled"] is False
        r = sa.put(f"{API}/admin/sheets-sync/enabled", json={"enabled": True})
        assert r.status_code == 200 and r.json()["enabled"] is True
        assert sa.get(f"{API}/admin/sheets-sync").json()["enabled"] is True


# ---- Cron auth (no run) ----
class TestCronAuth:
    def test_cron_no_bearer(self):
        assert requests.post(f"{API}/cron/sheets-sync", json={}).status_code == 401

    def test_cron_bad_bearer(self):
        r = requests.post(f"{API}/cron/sheets-sync", headers={"Authorization": "Bearer wrong"}, json={})
        assert r.status_code == 401


# ---- Run + cron while running + completion ----
class TestRun:
    def test_run_flow(self, sa):
        r = sa.post(f"{API}/admin/sheets-sync/run")
        assert r.status_code == 200 and r.json()["started"] is True
        r2 = sa.post(f"{API}/admin/sheets-sync/run")
        assert r2.status_code == 200 and r2.json()["started"] is False, r2.text
        assert sa.get(f"{API}/admin/sheets-sync").json()["running"] is True

        # cron while running -> accepted, no second run (run_sync returns early)
        wid = f"TEST_{uuid.uuid4().hex}"
        h = {"Authorization": f"Bearer {os.environ['WEBHOOK_CRON_SECRET']}", "X-Webhook-Id": wid}
        c1 = requests.post(f"{API}/cron/sheets-sync", headers=h, json={})
        assert c1.status_code == 200 and c1.json()["accepted"] is True and not c1.json().get("duplicate")
        c2 = requests.post(f"{API}/cron/sheets-sync", headers=h, json={})
        assert c2.status_code == 200 and c2.json().get("duplicate") is True

        d = None
        for _ in range(40):
            time.sleep(5)
            d = sa.get(f"{API}/admin/sheets-sync").json()
            if not d["running"]:
                break
        assert d and not d["running"], "sync did not finish in 200s"
        print("RESULT", d["last_result"], d["last_error"], d["last_trigger"])
        for t in d["last_tabs"]:
            print("TAB", t)
        assert d["last_result"] == "ok", d
        assert len(d["last_tabs"]) == 17
        assert all(t["ok"] for t in d["last_tabs"])
        assert d["spreadsheet_url"].startswith("https://docs.google.com/spreadsheets/")

    def test_daily_summary_not_duplicated(self):
        from sheets_connector import a1, sheets_call
        from core import db

        async def go():
            cfg = await db.sheets_sync.find_one({"tenant_id": TID}, {"_id": 0, "spreadsheet_id": 1})
            col = await sheets_call("GET", f"/{cfg['spreadsheet_id']}/values/{a1('Daily Summary', 'A:A')}")
            return [r[0] if r else "" for r in col.get("values", [])]
        dates = asyncio.get_event_loop().run_until_complete(go()) if False else asyncio.run(go())
        print("SUMMARY DATES", dates)
        assert dates[0] == "Date"
        assert len(dates) == len(set(dates)), f"duplicate day rows: {dates}"
