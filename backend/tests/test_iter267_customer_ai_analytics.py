"""Iter 267 · AI Service Analytics — access scope, periods, actions, exports, privacy."""
import os
import sys

import pytest
import requests
from pymongo import MongoClient
from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env"))
from core import create_access_token  # noqa: E402

BASE = "http://localhost:8001/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TID = "tenant_rescigo_default"


def _tok(u):
    return {"Authorization": f"Bearer {create_access_token(u['id'], u['email'], u['role'], u['tenant_id'])}"}


@pytest.fixture(scope="module")
def ctx():
    act = {"tenant_id": TID, "deleted_at": None, "status": {"$ne": "inactive"}}
    admin = mdb.users.find_one({**act, "role": "admin"}, {"_id": 0}) or mdb.users.find_one({**act, "role": "superadmin"}, {"_id": 0})
    mgr = mdb.users.find_one({"email": "manager@rescigo.health"}, {"_id": 0})
    office = mdb.users.find_one({**act, "role": {"$in": ["office", "office_staff"]}}, {"_id": 0})
    cust = mdb.customers.find_one({"tenant_id": TID, "zone_id": {"$ne": None}, "district_id": {"$ne": None}}, {"_id": 0})
    orig = {k: mgr.get(k) for k in ("zone_id", "district_id", "deleted_at", "status")}
    mdb.users.update_one({"id": mgr["id"]}, {"$set": {"deleted_at": None, "status": "active"}})
    yield {"admin": admin, "mgr": mgr, "office": office, "cust": cust}
    mdb.users.update_one({"id": mgr["id"]}, {"$set": orig})


def _get(ctx, who, path, **params):
    return requests.get(f"{BASE}/customers/{ctx['cust']['id']}{path}", headers=_tok(ctx[who]), params=params, timeout=60)


def test_admin_periods(ctx):
    for p in ("30d", "90d", "1y", "all"):
        r = _get(ctx, "admin", "/ai-analytics", period=p)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["health"]["status"] in ("happy", "watch", "at_risk")
        assert 0 <= d["health"]["score"] <= 100
        for k in ("service", "hygiene", "health_services", "spending", "staff", "tickets", "engagement", "upcoming", "records"):
            assert k in d
    r = _get(ctx, "admin", "/ai-analytics", period="custom", date_from="2025-01-01", date_to="2025-12-31")
    assert r.status_code == 200 and r.json()["period"]["from"] == "2025-01-01"


def test_no_clinical_or_pii(ctx):
    txt = _get(ctx, "admin", "/ai-analytics", period="all").text.lower()
    for bad in ("prescription\":", "clinical_notes", "\"result\":", "\"phone\":", "\"address\":"):
        assert bad not in txt


def test_office_forbidden(ctx):
    if not ctx["office"]:
        pytest.skip("no office user")
    assert _get(ctx, "office", "/ai-analytics").status_code == 403


def test_manager_scope(ctx):
    m, c = ctx["mgr"], ctx["cust"]
    S = ("scope_state_ids", "scope_district_ids", "scope_lsgd_ids", "scope_zone_ids")
    mdb.users.update_one({"id": m["id"]}, {"$set": {"zone_id": None, "district_id": None}, "$unset": {k: "" for k in S}})
    assert _get(ctx, "mgr", "/ai-analytics").status_code == 200  # unassigned = All
    mdb.users.update_one({"id": m["id"]}, {"$set": {"zone_id": c["zone_id"], "district_id": "other-district"}})
    assert _get(ctx, "mgr", "/ai-analytics").status_code == 403  # legacy fields still honoured
    base = {"zone_id": None, "district_id": None, **{k: [] for k in S}}
    for upd, code in (({}, 200),
                      ({"scope_district_ids": [c["district_id"], "x"]}, 200),
                      ({"scope_district_ids": [c["district_id"]], "scope_zone_ids": ["other"]}, 403),
                      ({"scope_state_ids": [c["state_id"]], "scope_lsgd_ids": [c["lsgd_id"]], "scope_zone_ids": [c["zone_id"]]}, 200),
                      ({"scope_lsgd_ids": ["nope"]}, 403)):
        mdb.users.update_one({"id": m["id"]}, {"$set": {**base, **upd}})
        assert _get(ctx, "mgr", "/ai-analytics").status_code == code, upd
    mdb.users.update_one({"id": m["id"]}, {"$unset": {k: "" for k in S}})


def test_csv_export_and_audit(ctx):
    before = mdb.audit_logs.count_documents({"action": "customer.ai_analytics.export", "target": ctx["cust"]["id"]})
    r = _get(ctx, "admin", "/ai-analytics/export.csv", period="all")
    assert r.status_code == 200 and "text/csv" in r.headers["content-type"]
    assert "Excluded:" in r.text and "section,metric,value" in r.text
    after = mdb.audit_logs.count_documents({"action": "customer.ai_analytics.export", "target": ctx["cust"]["id"]})
    assert after == before + 1


def test_actions_flow(ctx):
    cid = ctx["cust"]["id"]
    aid = "test-ai-action-267"
    mdb.customer_ai_actions.update_one({"id": aid}, {"$set": {"id": aid, "tenant_id": TID, "customer_id": cid, "text": "Test action",
                                                             "status": "open", "created_at": "2099-01-01", "history": []}}, upsert=True)
    h = _tok(ctx["admin"])
    url = f"{BASE}/customers/{cid}/ai-analytics/actions/{aid}"
    people = _get(ctx, "admin", "/ai-analytics/assignees").json()
    assert people and all(p["role"] in ("superadmin", "admin", "manager") for p in people)
    r = requests.patch(url, headers=h, json={"assigned_to": people[0]["id"]}, timeout=20)
    assert r.status_code == 200 and r.json()["assigned_to_name"]
    assert requests.patch(url, headers=h, json={"assigned_to": ctx["office"]["id"]}, timeout=20).status_code == 400 if ctx["office"] else True
    r = requests.patch(url, headers=h, json={"status": "done", "note": "called"}, timeout=20)
    assert r.json()["status"] == "done" and len(r.json()["history"]) == 2
    assert requests.patch(url, headers=h, json={"status": "bogus"}, timeout=20).status_code == 422
    rows = _get(ctx, "admin", "/ai-analytics/actions").json()
    assert any(a["id"] == aid for a in rows)
    mdb.customer_ai_actions.delete_one({"id": aid})


def test_summary_graceful(ctx):
    r = requests.post(f"{BASE}/customers/{ctx['cust']['id']}/ai-analytics/summary", headers=_tok(ctx["admin"]),
                      params={"period": "90d"}, timeout=120)
    assert r.status_code == 200
    d = r.json()
    assert d.get("unavailable") or "overview" in d
    if not d.get("unavailable"):
        r2 = requests.post(f"{BASE}/customers/{ctx['cust']['id']}/ai-analytics/summary", headers=_tok(ctx["admin"]),
                           params={"period": "90d"}, timeout=60)
        assert r2.json().get("cached") is True
