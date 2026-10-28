"""Iter 268 · AI Service Analytics retest — staff names, package, action dedupe, assignee filtering,
custom period, office-staff zone/district clearing, manager scope matrix (public URL)."""
import os
import re
import sys

import pytest
import requests
from pymongo import MongoClient
from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env"))
load_dotenv("/app/frontend/.env")
from core import create_access_token  # noqa: E402

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TID = "tenant_rescigo_default"
CID = "8769131f-db26-4a8c-b8e3-564634ef5e17"
OUT_CID = "b7561cf4-ea57-4385-8b5c-e597ac7a6d04"
MGR_ID = "a0c632c2-14df-4c83-8eec-261c2bd0019d"
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def _h(u):
    return {"Authorization": f"Bearer {create_access_token(u['id'], u['email'], u['role'], u['tenant_id'])}"}


@pytest.fixture(scope="module")
def ctx():
    admin = mdb.users.find_one({"email": "reactdms@gmail.com"}, {"_id": 0})
    mgr = mdb.users.find_one({"id": MGR_ID}, {"_id": 0})
    cust = mdb.customers.find_one({"id": CID}, {"_id": 0})
    yield {"admin": admin, "mgr": mgr, "cust": cust}
    mdb.users.update_one({"id": MGR_ID}, {"$set": {k: mgr.get(k) for k in ("zone_id", "district_id", "role", "updated_at")}})


def _a(ctx, period="all", **kw):
    r = requests.get(f"{BASE}/customers/{CID}/ai-analytics", headers=_h(ctx["admin"]), params={"period": period, **kw}, timeout=90)
    assert r.status_code == 200, r.text
    return r.json()


# Staff names + package name
def test_no_raw_uuid_staff(ctx):
    d = _a(ctx)
    for name in d["staff"]["visits_by_staff"]:
        assert not UUID.match(name), name
    for r in d["records"]:
        assert not (r.get("staff_assigned") and UUID.match(str(r["staff_assigned"]))), r
    print("staff:", d["staff"]["visits_by_staff"])


def test_package_name(ctx):
    d = _a(ctx)
    assert d["hygiene"]["package"] == "RED STAR", d["hygiene"]["package"]


def test_custom_period_and_empty_from(ctx):
    d = _a(ctx, "custom", date_from="2025-01-01", date_to="2025-12-31")
    assert d["period"]["from"] == "2025-01-01" and d["period"]["to"] == "2025-12-31"


# Assignees exclude inactive/deleted users; PATCH inactive → 400
def test_assignees_and_inactive_patch(ctx):
    people = requests.get(f"{BASE}/customers/{CID}/ai-analytics/assignees", headers=_h(ctx["admin"]), timeout=30).json()
    ids = {p["id"] for p in people}
    bad = {u["id"] for u in mdb.users.find({"tenant_id": TID, "$or": [{"status": "inactive"}, {"deleted_at": {"$ne": None}}]}, {"id": 1})}
    assert not (ids & bad), ids & bad
    assert people, "no active assignees"
    aid = "TEST_iter268_action"
    mdb.customer_ai_actions.update_one({"id": aid}, {"$set": {"id": aid, "tenant_id": TID, "customer_id": CID, "text": "TEST_ action 268",
                                                             "status": "open", "created_at": "2000-01-01", "history": []}}, upsert=True)
    try:
        url = f"{BASE}/customers/{CID}/ai-analytics/actions/{aid}"
        r = requests.patch(url, headers=_h(ctx["admin"]), json={"assigned_to": "8baab269-566a-4f6f-a157-06ba2a8fdb41"}, timeout=20)
        assert r.status_code == 400, r.text
        r = requests.patch(url, headers=_h(ctx["admin"]), json={"assigned_to": people[0]["id"]}, timeout=20)
        assert r.status_code == 200 and r.json()["assigned_to_name"] == (people[0].get("name") or people[0]["email"])
        assert r.json()["history"][-1]["assigned_to_name"] == r.json()["assigned_to_name"]
    finally:
        mdb.customer_ai_actions.delete_one({"id": aid})


# Refresh summary twice → no growing duplicate list; touched actions keep history
def test_refresh_dedupe(ctx):
    q = {"tenant_id": TID, "customer_id": CID}
    touched_before = {a["id"]: len(a["history"]) for a in mdb.customer_ai_actions.find({**q, "history.0": {"$exists": True}})}
    counts = []
    for _ in range(2):
        r = requests.post(f"{BASE}/customers/{CID}/ai-analytics/summary", headers=_h(ctx["admin"]),
                          params={"period": "90d", "refresh": "true"}, timeout=150)
        assert r.status_code == 200, r.text
        d = r.json()
        if d.get("unavailable"):
            pytest.skip("LLM unavailable: " + str(d.get("message")))
        untouched = mdb.customer_ai_actions.count_documents({**q, "status": "open", "history": {"$size": 0}})
        assert untouched <= len(d.get("actions") or []), (untouched, len(d.get("actions") or []))
        counts.append(mdb.customer_ai_actions.count_documents(q))
    touched_after = {a["id"]: len(a["history"]) for a in mdb.customer_ai_actions.find({**q, "history.0": {"$exists": True}})}
    for k, n in touched_before.items():
        assert touched_after.get(k) == n, f"touched action {k} lost"
    print("counts after refreshes:", counts, "touched kept:", len(touched_before))
    assert counts[1] <= len(touched_before) + 5


def test_summary_empty_from_custom(ctx):
    # backend fallback: custom with empty date_from still answers (frontend must not send it)
    r = requests.get(f"{BASE}/customers/{CID}/ai-analytics", headers=_h(ctx["admin"]),
                     params={"period": "custom", "date_from": "", "date_to": "2026-01-01"}, timeout=60)
    print("custom empty from:", r.status_code, r.json().get("period") if r.ok else r.text[:200])


# Office staff edit: role away from manager clears zone/district; "" stores null
def test_office_staff_zone_clear(ctx):
    h = _h(ctx["admin"])
    c = ctx["cust"]
    url = f"{BASE}/office-staff/{MGR_ID}"
    r = requests.put(url, headers=h, json={"role": "manager", "zone_id": c["zone_id"], "district_id": c["district_id"]}, timeout=20)
    assert r.status_code == 200, r.text
    u = mdb.users.find_one({"id": MGR_ID})
    assert u["zone_id"] == c["zone_id"] and u["district_id"] == c["district_id"]
    r = requests.put(url, headers=h, json={"zone_id": "", "district_id": c["district_id"]}, timeout=20)
    assert r.status_code == 200
    u = mdb.users.find_one({"id": MGR_ID})
    assert u["zone_id"] is None and u["district_id"] == c["district_id"]
    r = requests.put(url, headers=h, json={"role": "office", "zone_id": c["zone_id"], "district_id": c["district_id"]}, timeout=20)
    assert r.status_code == 200, r.text
    u = mdb.users.find_one({"id": MGR_ID})
    assert u["zone_id"] is None and u["district_id"] is None and u["role"] == "office"
    mdb.users.update_one({"id": MGR_ID}, {"$set": {"role": "manager", "zone_id": None, "district_id": None}})


# Manager scope matrix
def test_manager_scope_matrix(ctx):
    c = ctx["cust"]

    def st(cid=CID):
        u = mdb.users.find_one({"id": MGR_ID}, {"_id": 0})
        return requests.get(f"{BASE}/customers/{cid}/ai-analytics", headers=_h(u), params={"period": "30d"}, timeout=60).status_code
    cases = [((None, None), 403), ((c["zone_id"], c["district_id"]), 200), ((c["zone_id"], "other"), 403),
             (("other", c["district_id"]), 403), ((None, c["district_id"]), 200), ((c["zone_id"], None), 200)]
    try:
        for (z, d), exp in cases:
            mdb.users.update_one({"id": MGR_ID}, {"$set": {"zone_id": z, "district_id": d}})
            assert st() == exp, (z, d)
        mdb.users.update_one({"id": MGR_ID}, {"$set": {"zone_id": c["zone_id"], "district_id": c["district_id"]}})
        assert st(OUT_CID) == 403
    finally:
        mdb.users.update_one({"id": MGR_ID}, {"$set": {"zone_id": None, "district_id": None}})


def test_csv_export(ctx):
    r = requests.get(f"{BASE}/customers/{CID}/ai-analytics/export.csv", headers=_h(ctx["admin"]), params={"period": "all"}, timeout=90)
    assert r.status_code == 200 and "text/csv" in r.headers["content-type"]
    assert "section,metric,value" in r.text
    assert not re.search(r",[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12},[0-9.]*\r?$", r.text, re.M)
