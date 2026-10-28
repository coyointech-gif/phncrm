"""Iter 268 · AI Service Analytics via public URL — manager scope matrix, actions, assignees, CSV, office-staff zone persistence."""
import os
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


def _h(u):
    return {"Authorization": f"Bearer {create_access_token(u['id'], u['email'], u['role'], u['tenant_id'])}"}


@pytest.fixture(scope="module")
def ctx():
    admin = mdb.users.find_one({"email": "reactdms@gmail.com"}, {"_id": 0})
    mgr = mdb.users.find_one({"email": "manager@rescigo.health"}, {"_id": 0})
    office = mdb.users.find_one({"tenant_id": TID, "role": {"$in": ["office", "office_staff"]}}, {"_id": 0})
    cust = mdb.customers.find_one({"id": CID}, {"_id": 0})
    orig = {k: mgr.get(k) for k in ("zone_id", "district_id")}
    yield {"admin": admin, "mgr": mgr, "office": office, "cust": cust}
    mdb.users.update_one({"id": mgr["id"]}, {"$set": {"zone_id": None, "district_id": None}})


def _set_mgr(ctx, zone, dist):
    mdb.users.update_one({"id": ctx["mgr"]["id"]}, {"$set": {"zone_id": zone, "district_id": dist}})


def _get(ctx, who, path="", **params):
    return requests.get(f"{BASE}/customers/{CID}/ai-analytics{path}", headers=_h(ctx[who]), params=params, timeout=90)


# Access scope matrix
def test_office_403(ctx):
    if not ctx["office"]:
        pytest.skip("no office user")
    assert _get(ctx, "office").status_code == 403


def test_manager_scope_matrix(ctx):
    c = ctx["cust"]
    _set_mgr(ctx, None, None)
    assert _get(ctx, "mgr").status_code == 403
    _set_mgr(ctx, c["zone_id"], "other-district")
    assert _get(ctx, "mgr").status_code == 403
    _set_mgr(ctx, "other-zone", c["district_id"])
    assert _get(ctx, "mgr").status_code == 403
    _set_mgr(ctx, c["zone_id"], None)
    assert _get(ctx, "mgr").status_code == 200
    _set_mgr(ctx, None, c["district_id"])
    assert _get(ctx, "mgr").status_code == 200
    _set_mgr(ctx, c["zone_id"], c["district_id"])
    r = _get(ctx, "mgr")
    assert r.status_code == 200 and r.json()["customer"]["id"] == CID
    # manager scope applies to subroutes too
    _set_mgr(ctx, "other-zone", None)
    assert _get(ctx, "mgr", "/actions").status_code == 403
    assert _get(ctx, "mgr", "/export.csv").status_code == 403
    _set_mgr(ctx, None, None)


# Staff names resolved
def test_staff_names_not_uuids(ctx):
    d = _get(ctx, "admin", period="all").json()
    import re
    uu = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-")
    existing = {s["id"] for s in mdb.field_staff.find({"tenant_id": TID}, {"_id": 0, "id": 1})}
    # only staff that still exist in field_staff must be resolved to names (deleted staff fall back to id)
    raw = [k for k in d["staff"]["visits_by_staff"] if uu.match(k) and k in existing]
    print("staff keys:", list(d["staff"]["visits_by_staff"]))
    assert not raw, f"raw UUIDs in staff: {raw}"


# Actions: assignees + patch + history
def test_actions_flow(ctx):
    acts = _get(ctx, "admin", "/actions").json()
    if not acts:
        pytest.skip("no actions seeded")
    a = acts[0]
    people = _get(ctx, "admin", "/assignees").json()
    assert all(p["role"] in ("superadmin", "admin", "manager") for p in people)
    url = f"{BASE}/customers/{CID}/ai-analytics/actions/{a['id']}"
    bad = requests.patch(url, json={"assigned_to": ctx["office"]["id"]} if ctx["office"] else {"assigned_to": "nope"}, headers=_h(ctx["admin"]))
    assert bad.status_code == 400
    r = requests.patch(url, json={"status": "done", "note": "TEST_note"}, headers=_h(ctx["admin"]))
    assert r.status_code == 200 and r.json()["status"] == "done" and r.json()["history"][-1]["note"] == "TEST_note"
    r = requests.patch(url, json={"status": "open", "note": "TEST_reopen"}, headers=_h(ctx["admin"]))
    assert r.json()["status"] == "open"
    assert requests.patch(url, json={"status": "bogus"}, headers=_h(ctx["admin"])).status_code == 422


def test_csv_export(ctx):
    r = _get(ctx, "admin", "/export.csv", period="1y")
    assert r.status_code == 200 and "text/csv" in r.headers["content-type"]
    assert "Rescigo AI Service Analytics" in r.text and "staff_assigned" in r.text
