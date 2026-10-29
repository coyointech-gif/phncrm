"""Iter 270 · Office staff area scope (state/district/lsgd/zone multi-select) + AI Service Analytics manager scoping."""
import os
import sys
import uuid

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
SCOPE = ("scope_state_ids", "scope_district_ids", "scope_lsgd_ids", "scope_zone_ids")


def _h(u):
    return {"Authorization": f"Bearer {create_access_token(u['id'], u['email'], u['role'], u['tenant_id'])}"}


@pytest.fixture(scope="module")
def ctx():
    sa = mdb.users.find_one({"tenant_id": TID, "role": "superadmin", "deleted_at": None}, {"_id": 0})
    admin = mdb.users.find_one({"tenant_id": TID, "role": "admin"}, {"_id": 0})
    cust = mdb.customers.find_one({"id": CID}, {"_id": 0})
    other_zone = mdb.health_zones.find_one({"tenant_id": TID, "id": {"$ne": cust["zone_id"]}}, {"_id": 0})
    other_lsgd = mdb.locations.find_one({"type": "lsgd", "id": {"$ne": cust["lsgd_id"]}}, {"_id": 0})
    other_district = mdb.locations.find_one({"type": "district", "id": {"$ne": cust["district_id"]}}, {"_id": 0})
    created = []
    yield {"sa": sa, "admin": admin, "cust": cust, "oz": other_zone, "ol": other_lsgd, "od": other_district, "created": created}
    for sid in created:
        mdb.users.delete_one({"id": sid})


# --- Office staff create/update persistence of scope lists
def _create_mgr(ctx, **scope):
    email = f"test_iter270_{uuid.uuid4().hex[:8]}@example.com"
    body = {"name": "TEST_iter270 Mgr", "email": email, "role": "manager", "password": "TestPass@123", **scope}
    r = requests.post(f"{BASE}/office-staff", json=body, headers=_h(ctx["sa"]), timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    ctx["created"].append(d["id"])
    return d


def test_lookups(ctx):
    for t in ("state", "district", "lsgd"):
        r = requests.get(f"{BASE}/locations", params={"type": t}, headers=_h(ctx["sa"]), timeout=30)
        assert r.status_code == 200 and len(r.json()) > 0
        assert all(x["type"] == t for x in r.json())
    r = requests.get(f"{BASE}/zones", headers=_h(ctx["sa"]), timeout=30)
    assert r.status_code == 200 and any(z["id"] == ctx["cust"]["zone_id"] for z in r.json())


def test_create_default_all(ctx):
    d = _create_mgr(ctx)
    for k in SCOPE:
        assert d[k] == []
    g = requests.get(f"{BASE}/office-staff/{d['id']}", headers=_h(ctx["sa"]), timeout=30).json()
    for k in SCOPE:
        assert g[k] == []


def test_create_with_scope_and_update(ctx):
    c = ctx["cust"]
    d = _create_mgr(ctx, scope_state_ids=[c["state_id"]], scope_district_ids=[c["district_id"], c["district_id"]],
                    scope_zone_ids=[c["zone_id"]])
    g = requests.get(f"{BASE}/office-staff/{d['id']}", headers=_h(ctx["sa"]), timeout=30).json()
    assert g["scope_state_ids"] == [c["state_id"]]
    assert g["scope_district_ids"] == [c["district_id"]]  # deduped
    assert g["scope_lsgd_ids"] == [] and g["scope_zone_ids"] == [c["zone_id"]]
    r = requests.put(f"{BASE}/office-staff/{d['id']}", headers=_h(ctx["sa"]), timeout=30,
                     json={"scope_state_ids": [], "scope_district_ids": [], "scope_lsgd_ids": [c["lsgd_id"]], "scope_zone_ids": []})
    assert r.status_code == 200, r.text
    g = requests.get(f"{BASE}/office-staff/{d['id']}", headers=_h(ctx["sa"]), timeout=30).json()
    assert g["scope_lsgd_ids"] == [c["lsgd_id"]] and g["scope_district_ids"] == [] and g["scope_zone_ids"] == []
    assert g.get("zone_id") is None and g.get("district_id") is None


# --- AI analytics scoping
def _ana(user):
    return requests.get(f"{BASE}/customers/{CID}/ai-analytics", params={"period": "90d"}, headers=_h(user), timeout=60)


def _mgr_with(ctx, **scope):
    d = _create_mgr(ctx)
    if scope:
        mdb.users.update_one({"id": d["id"]}, {"$set": scope})
    return mdb.users.find_one({"id": d["id"]}, {"_id": 0})


def test_mgr_all_levels_all(ctx):
    r = _ana(_mgr_with(ctx))
    assert r.status_code == 200, r.text
    assert r.json()["customer"]["id"] == CID


def test_mgr_district_match_zone_mismatch(ctx):
    if not ctx["oz"]:
        pytest.skip("no other zone")
    u = _mgr_with(ctx, scope_district_ids=[ctx["cust"]["district_id"]], scope_zone_ids=[ctx["oz"]["id"]])
    r = _ana(u)
    assert r.status_code == 403
    assert "outside your assigned area" in r.json().get("detail", "")
    for p in ("/ai-analytics/actions", "/ai-analytics/assignees", "/ai-analytics/export.csv"):
        assert requests.get(f"{BASE}/customers/{CID}{p}", headers=_h(u), timeout=60).status_code == 403


def test_mgr_all_levels_match(ctx):
    c = ctx["cust"]
    u = _mgr_with(ctx, scope_state_ids=[c["state_id"]], scope_district_ids=[c["district_id"], ctx["od"]["id"]],
                  scope_lsgd_ids=[c["lsgd_id"]], scope_zone_ids=[c["zone_id"]])
    r = _ana(u)
    assert r.status_code == 200, r.text


def test_mgr_lsgd_mismatch(ctx):
    u = _mgr_with(ctx, scope_lsgd_ids=[ctx["ol"]["id"]])
    assert _ana(u).status_code == 403


def test_mgr_ui_save_flow_via_api(ctx):
    """Scope saved via PUT (as UI does) is honoured by analytics."""
    d = _create_mgr(ctx)
    requests.put(f"{BASE}/office-staff/{d['id']}", headers=_h(ctx["sa"]), timeout=30,
                 json={k: [] for k in SCOPE} | {"scope_district_ids": [ctx["od"]["id"]]})
    u = mdb.users.find_one({"id": d["id"]}, {"_id": 0})
    assert _ana(u).status_code == 403
    requests.put(f"{BASE}/office-staff/{d['id']}", headers=_h(ctx["sa"]), timeout=30, json={k: [] for k in SCOPE})
    assert _ana(u).status_code == 200


def test_legacy_manager_no_scope_keys(ctx):
    d = _create_mgr(ctx)
    mdb.users.update_one({"id": d["id"]}, {"$unset": {k: "" for k in SCOPE}, "$set": {"zone_id": None, "district_id": None}})
    u = mdb.users.find_one({"id": d["id"]}, {"_id": 0})
    assert _ana(u).status_code == 200
    if ctx["oz"]:
        mdb.users.update_one({"id": d["id"]}, {"$set": {"zone_id": ctx["oz"]["id"]}})
        assert _ana(u).status_code == 403


def test_partial_scope_update_preserves_other_levels(ctx):
    """PUT with only one scope key should not silently wipe the other levels."""
    c = ctx["cust"]
    d = _create_mgr(ctx, scope_district_ids=[c["district_id"]])
    requests.put(f"{BASE}/office-staff/{d['id']}", headers=_h(ctx["sa"]), timeout=30, json={"scope_zone_ids": [c["zone_id"]]})
    g = requests.get(f"{BASE}/office-staff/{d['id']}", headers=_h(ctx["sa"]), timeout=30).json()
    assert g["scope_district_ids"] == [c["district_id"]], f"district scope wiped: {g['scope_district_ids']}"


def test_superadmin_admin_regression(ctx):
    assert _ana(ctx["sa"]).status_code == 200
    if ctx["admin"]:
        assert _ana(ctx["admin"]).status_code == 200
    other = mdb.customers.find_one({"tenant_id": TID, "id": {"$ne": CID}, "zone_id": None}, {"_id": 0, "id": 1})
    if other:
        r = requests.get(f"{BASE}/customers/{other['id']}/ai-analytics", headers=_h(ctx["sa"]), timeout=60)
        assert r.status_code == 200
