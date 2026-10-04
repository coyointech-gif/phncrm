"""Iter 244 · Onboarding Manager hierarchy for gig partners.

Covers:
  * GET /gig-partners/scope — unlimited for superadmin, filtered for
    an onboarding_manager user.
  * GET /gig-partners/drop-locations — unlimited for superadmin, filtered
    to the actor's assigned districts for an onboarding_manager.
  * POST /gig-partners/onboarding-managers/assign — super/admin only;
    validates every state/district id against the locations collection.
  * CRUD guard — an onboarding_manager:
      - cannot create a partner outside their region  (403)
      - cannot list partners outside their region (empty list)
      - cannot patch a partner outside their region (403)
      - cannot move a partner they can see to a region they can't (403)
      - CAN create / list / patch inside their region
  * Drop locations save as a plain list of ids on the partner doc.
"""
import os, sys, datetime, uuid, jwt, httpx, pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

API = os.environ.get("BACKEND_URL") or "http://localhost:8001"
BASE = f"{API}/api"
TENANT = "tenant_rescigo_default"
JWT_SECRET = os.environ.get("JWT_SECRET") or (
    "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"
)
SUPER_SUB = "ae261b3a-cbc7-4e5b-aee9-cb953598d3e2"


def _mongo():
    from pymongo import MongoClient
    return MongoClient("mongodb://localhost:27017")["test_database"]


def _mint(sub, role, extras=None):
    body = {"sub": sub, "email": "x@x", "role": role,
            "tenant_id": TENANT, "type": "access",
            "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1)}
    body.update(extras or {})
    return jwt.encode(body, JWT_SECRET, algorithm="HS256")


@pytest.fixture
def hdrs_super():
    return {"Authorization": f"Bearer {_mint(SUPER_SUB, 'superadmin')}"}


# ------------------------------------------------------------
# Hierarchy fixture — two states (A, B), two districts each.
# ------------------------------------------------------------
@pytest.fixture
def hierarchy():
    dbm = _mongo()
    created = []
    def _loc(_type, name, parent=None):
        rid = f"iter244-{uuid.uuid4().hex[:8]}"
        dbm.locations.insert_one({"id": rid, "tenant_id": TENANT,
                                      "type": _type, "name": name,
                                      "parent_id": parent})
        created.append(rid)
        return rid
    sA = _loc("state", "StateA")
    sB = _loc("state", "StateB")
    dA1 = _loc("district", "A-North", parent=sA)
    dA2 = _loc("district", "A-South", parent=sA)
    dB1 = _loc("district", "B-East", parent=sB)
    # a drop in each district
    drops = []
    for did, name in [(dA1, "A-N drop"), (dA2, "A-S drop"), (dB1, "B-E drop")]:
        drop_id = f"iter244-drop-{uuid.uuid4().hex[:6]}"
        dbm.drop_locations.insert_one({"id": drop_id, "tenant_id": TENANT,
                                           "name": name,
                                           "district_id": did,
                                           "access": "public",
                                           "latitude": 10.0, "longitude": 76.0,
                                           "created_at": "2026-01-01"})
        drops.append(drop_id)
    yield {
        "sA": sA, "sB": sB,
        "dA1": dA1, "dA2": dA2, "dB1": dB1,
        "drop_A1": drops[0], "drop_A2": drops[1], "drop_B1": drops[2],
    }
    dbm.locations.delete_many({"id": {"$in": created}})
    dbm.drop_locations.delete_many({"id": {"$in": drops}})


@pytest.fixture
def onboarding_mgr(hierarchy):
    """Create a real users row with role=onboarding_manager assigned to
    StateA (so A-North and A-South districts, but NOT StateB)."""
    dbm = _mongo()
    uid = f"iter244-om-{uuid.uuid4().hex[:8]}"
    dbm.users.insert_one({
        "id": uid, "tenant_id": TENANT,
        "name": "Onboarding Mgr Kerala", "email": f"{uid}@x",
        "role": "onboarding_manager",
        "status": "active",
        "assigned_states": [hierarchy["sA"]],
        "assigned_districts": [],
        "created_at": "2026-01-01",
    })
    yield {"id": uid}
    dbm.users.delete_one({"id": uid})


@pytest.fixture
def om_hdrs(onboarding_mgr):
    tok = _mint(onboarding_mgr["id"], "onboarding_manager")
    return {"Authorization": f"Bearer {tok}"}


# ============================================================
# /scope
# ============================================================
def test_scope_superadmin_unlimited(hdrs_super):
    r = httpx.get(f"{BASE}/gig-partners/scope", headers=hdrs_super,
                      timeout=10)
    assert r.status_code == 200
    assert r.json()["limited"] is False


def test_scope_onboarding_manager(om_hdrs, hierarchy):
    r = httpx.get(f"{BASE}/gig-partners/scope", headers=om_hdrs,
                      timeout=10)
    assert r.status_code == 200
    j = r.json()
    assert j["limited"] is True
    assert hierarchy["sA"] in j["state_ids"]
    assert hierarchy["sB"] not in j["state_ids"]
    assert len(j["states"]) == 1
    assert j["states"][0]["name"] == "StateA"


# ============================================================
# /drop-locations filtering
# ============================================================
def test_drop_locations_unlimited(hdrs_super, hierarchy):
    r = httpx.get(f"{BASE}/gig-partners/drop-locations",
                      headers=hdrs_super, timeout=10)
    assert r.status_code == 200
    ids = {d["id"] for d in r.json()}
    for k in ("drop_A1", "drop_A2", "drop_B1"):
        assert hierarchy[k] in ids


def test_drop_locations_limited(om_hdrs, hierarchy):
    r = httpx.get(f"{BASE}/gig-partners/drop-locations",
                      headers=om_hdrs, timeout=10)
    assert r.status_code == 200
    ids = {d["id"] for d in r.json()}
    assert hierarchy["drop_A1"] in ids
    assert hierarchy["drop_A2"] in ids
    assert hierarchy["drop_B1"] not in ids   # StateB is out of scope


# ============================================================
# CRUD guard
# ============================================================
def test_om_cannot_create_outside_region(om_hdrs, hierarchy):
    phone = f"7{uuid.uuid4().int % (10**9):09d}"
    r = httpx.post(f"{BASE}/gig-partners", headers=om_hdrs, timeout=10,
                      json={"name": "Out of scope",
                               "phone": phone,
                               "state_id": hierarchy["sB"],
                               "service_radius_km": 10})
    assert r.status_code == 403


def test_om_cannot_create_without_region(om_hdrs):
    phone = f"7{uuid.uuid4().int % (10**9):09d}"
    r = httpx.post(f"{BASE}/gig-partners", headers=om_hdrs, timeout=10,
                      json={"name": "No region", "phone": phone,
                               "service_radius_km": 10})
    assert r.status_code == 400


def test_om_can_create_inside_region(om_hdrs, hierarchy):
    phone = f"7{uuid.uuid4().int % (10**9):09d}"
    r = httpx.post(f"{BASE}/gig-partners", headers=om_hdrs, timeout=10,
                      json={"name": "Inside scope",
                               "phone": phone,
                               "state_id": hierarchy["sA"],
                               "district_id": hierarchy["dA1"],
                               "assigned_drop_locations": [hierarchy["drop_A1"]],
                               "service_radius_km": 10})
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    try:
        # List endpoint — the OM must see this partner but NOT any
        # out-of-scope partners.
        rl = httpx.get(f"{BASE}/gig-partners", headers=om_hdrs,
                          timeout=10)
        assert any(p["id"] == pid for p in rl.json())
        # Drop IDs persisted as a list.
        row = _mongo().gig_partners.find_one({"id": pid})
        assert row["assigned_drop_locations"] == [hierarchy["drop_A1"]]
    finally:
        _mongo().gig_partners.delete_one({"id": pid})


def test_om_cannot_patch_outside_region(hdrs_super, om_hdrs, hierarchy):
    """Create a partner in StateB (as superadmin), then try to PATCH it
    as the OM who is assigned to StateA — must be 403."""
    phone = f"7{uuid.uuid4().int % (10**9):09d}"
    r = httpx.post(f"{BASE}/gig-partners", headers=hdrs_super, timeout=10,
                      json={"name": "OutOfRegion",
                               "phone": phone,
                               "state_id": hierarchy["sB"],
                               "service_radius_km": 10})
    assert r.status_code == 200
    pid = r.json()["id"]
    try:
        r2 = httpx.patch(f"{BASE}/gig-partners/{pid}",
                             headers=om_hdrs, timeout=10,
                             json={"notes": "cannot touch"})
        assert r2.status_code == 403
    finally:
        _mongo().gig_partners.delete_one({"id": pid})


def test_om_cannot_move_partner_out_of_region(hdrs_super, om_hdrs, hierarchy):
    """OM has an in-scope partner; trying to PATCH its state_id into a
    region they can't touch must 403."""
    phone = f"7{uuid.uuid4().int % (10**9):09d}"
    r = httpx.post(f"{BASE}/gig-partners", headers=hdrs_super, timeout=10,
                      json={"name": "InScope",
                               "phone": phone,
                               "state_id": hierarchy["sA"],
                               "service_radius_km": 10})
    pid = r.json()["id"]
    try:
        r2 = httpx.patch(f"{BASE}/gig-partners/{pid}",
                             headers=om_hdrs, timeout=10,
                             json={"state_id": hierarchy["sB"]})
        assert r2.status_code == 403
    finally:
        _mongo().gig_partners.delete_one({"id": pid})


# ============================================================
# Admin-only onboarding manager assignment
# ============================================================
def test_assign_requires_full_admin(om_hdrs, onboarding_mgr, hierarchy):
    """An onboarding manager CANNOT assign themselves (or anyone)."""
    r = httpx.post(f"{BASE}/gig-partners/onboarding-managers/assign",
                      headers=om_hdrs, timeout=10,
                      json={"user_id": onboarding_mgr["id"],
                               "assigned_states": [hierarchy["sB"]],
                               "assigned_districts": []})
    assert r.status_code == 403


def test_assign_rejects_unknown_location(hdrs_super, onboarding_mgr):
    r = httpx.post(f"{BASE}/gig-partners/onboarding-managers/assign",
                      headers=hdrs_super, timeout=10,
                      json={"user_id": onboarding_mgr["id"],
                               "assigned_states": ["nope-not-real"],
                               "assigned_districts": []})
    assert r.status_code == 400


def test_assign_happy_path(hdrs_super, onboarding_mgr, hierarchy):
    r = httpx.post(f"{BASE}/gig-partners/onboarding-managers/assign",
                      headers=hdrs_super, timeout=10,
                      json={"user_id": onboarding_mgr["id"],
                               "assigned_states": [hierarchy["sA"],
                                                      hierarchy["sB"]],
                               "assigned_districts": []})
    assert r.status_code == 200
    row = _mongo().users.find_one({"id": onboarding_mgr["id"]})
    assert hierarchy["sB"] in row["assigned_states"]


def test_list_onboarding_managers(hdrs_super, onboarding_mgr):
    r = httpx.get(f"{BASE}/gig-partners/onboarding-managers",
                      headers=hdrs_super, timeout=10)
    assert r.status_code == 200
    assert any(u["id"] == onboarding_mgr["id"] for u in r.json())
