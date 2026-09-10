"""Iter 232 · AirQ accounts (pad_operator + aeromed_admin) + auth +
locations lookup + auto helipad_id/govt_id on pad-approval submit."""
import os, sys, datetime, uuid, jwt, httpx, pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

API  = os.environ.get("BACKEND_URL") or "http://localhost:8001"
BASE = f"{API}/api"
TENANT = "tenant_rescigo_default"
JWT_SECRET = os.environ.get("JWT_SECRET") or "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"


def _admin_token():
    return jwt.encode({
        "sub":"ae261b3a-cbc7-4e5b-aee9-cb953598d3e2","email":"x@x",
        "role":"superadmin","tenant_id":TENANT,"type":"access",
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, JWT_SECRET, algorithm="HS256")


@pytest.fixture
def hdrs(): return {"Authorization": f"Bearer {_admin_token()}"}


# =========================================================
# Auto helipad_id + govt_id
# =========================================================
def test_pad_approval_auto_ids(hdrs):
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    # Seed a state + district in locations so short-codes resolve
    st_id = f"i232-st-{uuid.uuid4().hex[:6]}"
    dt_id = f"i232-dt-{uuid.uuid4().hex[:6]}"
    dbm.locations.insert_many([
        {"id": st_id, "tenant_id": TENANT, "name": "TestState",
          "type": "state", "parent_id": None,
          "created_at": datetime.datetime.utcnow().isoformat()},
        {"id": dt_id, "tenant_id": TENANT, "name": "TestDist",
          "type": "district", "parent_id": st_id,
          "created_at": datetime.datetime.utcnow().isoformat()},
    ])
    try:
        r = httpx.post(f"{BASE}/wave4/airq/pad-approvals", headers=hdrs, timeout=10,
                         json={"proposed_pad": {
                             "name": "Auto pad", "kind": "helipad",
                             "lat": 10.5, "lng": 76.2,
                             "state_id": st_id, "district_id": dt_id,
                             "ownership": "builder"}})
        assert r.status_code == 200
        pp = r.json()["proposed_pad"]
        # helipad_id begins with HP-TES-TES (from short names) and has 5-char suffix
        assert pp["helipad_id"].startswith("HP-TES-TES-"), pp["helipad_id"]
        assert len(pp["helipad_id"].split("-")[-1]) == 5
        # govt_id present with GID- prefix
        assert pp["govt_id"].startswith("GID-"), pp["govt_id"]
    finally:
        dbm.locations.delete_many({"id": {"$in": [st_id, dt_id]}})
        dbm.helipad_approvals.delete_many({"proposed_pad.name": "Auto pad"})


def test_pad_approval_no_state_fallback(hdrs):
    """When state/district are omitted the codes fall back to IN-GEN."""
    r = httpx.post(f"{BASE}/wave4/airq/pad-approvals", headers=hdrs, timeout=10,
                     json={"proposed_pad": {"name": "Fallback pad",
                                                 "kind": "dronepad",
                                                 "lat": 10, "lng": 76}})
    assert r.status_code == 200
    pp = r.json()["proposed_pad"]
    assert pp["helipad_id"].startswith("HP-IN-GEN-")
    assert pp["govt_id"].startswith("GID-")


def test_pad_approval_respects_explicit_ids(hdrs):
    r = httpx.post(f"{BASE}/wave4/airq/pad-approvals", headers=hdrs, timeout=10,
                     json={"proposed_pad": {"name": "Explicit ids",
                                                 "kind": "helipad",
                                                 "lat": 10, "lng": 76,
                                                 "helipad_id": "HP-MANUAL-01",
                                                 "govt_id": "GOVT-CUSTOM"}})
    pp = r.json()["proposed_pad"]
    assert pp["helipad_id"] == "HP-MANUAL-01"
    assert pp["govt_id"] == "GOVT-CUSTOM"


# =========================================================
# Locations lookup
# =========================================================
def test_locations_lookup(hdrs):
    r = httpx.get(f"{BASE}/wave4/airq/locations?type=state", headers=hdrs, timeout=10)
    assert r.status_code == 200
    assert "locations" in r.json()
    # Dependent lookup — pick a state and fetch districts under it
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    state = dbm.locations.find_one({"tenant_id": TENANT, "type": "state"})
    if state:
        d = httpx.get(f"{BASE}/wave4/airq/locations?type=district&parent_id={state['id']}",
                        headers=hdrs, timeout=10).json()
        assert isinstance(d.get("locations"), list)
    # Bad type rejected via pydantic — 422
    bad = httpx.get(f"{BASE}/wave4/airq/locations?type=planet",
                      headers=hdrs, timeout=10)
    assert bad.status_code == 422


# =========================================================
# AirQ accounts CRUD + auth
# =========================================================
def _mk_pad(hdrs):
    return httpx.post(f"{BASE}/wave4/airq/pads", headers=hdrs, timeout=10,
                        json={"name": f"P-{uuid.uuid4().hex[:5]}",
                               "kind": "helipad", "lat": 10, "lng": 76}).json()


def test_pad_operator_account_login_and_summary(hdrs):
    pad = _mk_pad(hdrs)
    email = f"op-{uuid.uuid4().hex[:6]}@test"
    # Missing pad_id rejected
    bad = httpx.post(f"{BASE}/wave4/airq/accounts", headers=hdrs, timeout=10,
                       json={"email": email, "password": "SecurePw!1",
                              "name": "Pad Op", "subtype": "pad_operator"})
    assert bad.status_code == 400
    # Create with pad
    c = httpx.post(f"{BASE}/wave4/airq/accounts", headers=hdrs, timeout=10,
                     json={"email": email, "password": "SecurePw!1",
                            "name": "Pad Op", "subtype": "pad_operator",
                            "pad_id": pad["id"], "phone": "+919000000000"})
    assert c.status_code == 200
    aid = c.json()["id"]
    # Duplicate email rejected
    dup = httpx.post(f"{BASE}/wave4/airq/accounts", headers=hdrs, timeout=10,
                       json={"email": email, "password": "AnotherPw!1", "name": "y",
                              "subtype": "aeromed_admin"})
    assert dup.status_code == 409
    # Password too short rejected (pydantic min_length)
    short = httpx.post(f"{BASE}/wave4/airq/accounts", headers=hdrs, timeout=10,
                         json={"email": f"x-{uuid.uuid4().hex[:6]}@t",
                                "password": "123", "name": "z",
                                "subtype": "aeromed_admin"})
    assert short.status_code == 422
    # Wrong password login rejected
    bad_lg = httpx.post(f"{BASE}/airq-auth/login", timeout=10,
                          json={"email": email, "password": "wrong"})
    assert bad_lg.status_code == 401
    # Login OK
    lg = httpx.post(f"{BASE}/airq-auth/login", timeout=10,
                      json={"email": email, "password": "SecurePw!1"})
    assert lg.status_code == 200
    tok = lg.json()["access_token"]
    ah = {"Authorization": f"Bearer {tok}"}
    # /me
    me = httpx.get(f"{BASE}/airq-auth/me", headers=ah, timeout=10).json()
    assert me["subtype"] == "pad_operator" and me["pad_id"] == pad["id"]
    # /summary
    s = httpx.get(f"{BASE}/airq-auth/summary", headers=ah, timeout=10).json()
    assert s["subtype"] == "pad_operator"
    assert s["pad"] and s["pad"]["id"] == pad["id"]
    # Update password + re-login
    up = httpx.patch(f"{BASE}/wave4/airq/accounts/{aid}", headers=hdrs, timeout=10,
                       json={"password": "NewSecurePw!2"})
    assert up.status_code == 200
    lg2 = httpx.post(f"{BASE}/airq-auth/login", timeout=10,
                       json={"email": email, "password": "NewSecurePw!2"})
    assert lg2.status_code == 200
    # Deactivate → login blocked
    d = httpx.patch(f"{BASE}/wave4/airq/accounts/{aid}", headers=hdrs, timeout=10,
                      json={"is_active": False})
    assert d.status_code == 200
    lg3 = httpx.post(f"{BASE}/airq-auth/login", timeout=10,
                       json={"email": email, "password": "NewSecurePw!2"})
    assert lg3.status_code == 401
    # Cleanup
    from pymongo import MongoClient
    MongoClient("mongodb://localhost:27017")["test_database"] \
        .airq_accounts.delete_many({"email": email})


def test_aeromed_admin_account_summary(hdrs):
    email = f"admin-{uuid.uuid4().hex[:6]}@test"
    c = httpx.post(f"{BASE}/wave4/airq/accounts", headers=hdrs, timeout=10,
                     json={"email": email, "password": "SecurePw!1",
                            "name": "Aeromed Admin",
                            "subtype": "aeromed_admin"})
    assert c.status_code == 200
    try:
        lg = httpx.post(f"{BASE}/airq-auth/login", timeout=10,
                          json={"email": email, "password": "SecurePw!1"})
        tok = lg.json()["access_token"]
        s = httpx.get(f"{BASE}/airq-auth/summary",
                        headers={"Authorization": f"Bearer {tok}"}, timeout=10)
        assert s.status_code == 200
        j = s.json()
        assert j["subtype"] == "aeromed_admin"
        assert "aircraft" in j and "missions" in j
        # List filter by subtype
        lst = httpx.get(f"{BASE}/wave4/airq/accounts?subtype=aeromed_admin",
                          headers=hdrs, timeout=10).json()
        assert any(a["email"] == email for a in lst["accounts"])
        assert all(a["subtype"] == "aeromed_admin" for a in lst["accounts"])
        # Bad subtype rejected
        bad = httpx.get(f"{BASE}/wave4/airq/accounts?subtype=ninja",
                          headers=hdrs, timeout=10)
        assert bad.status_code == 400
    finally:
        from pymongo import MongoClient
        MongoClient("mongodb://localhost:27017")["test_database"] \
            .airq_accounts.delete_many({"email": email})


def test_airq_auth_protects_endpoints():
    """Missing / bogus token rejected on /me + /summary."""
    r = httpx.get(f"{BASE}/airq-auth/me", timeout=10)
    assert r.status_code == 401
    r2 = httpx.get(f"{BASE}/airq-auth/summary",
                     headers={"Authorization": "Bearer bogus.token.here"},
                     timeout=10)
    assert r2.status_code == 401
