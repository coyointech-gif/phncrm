"""Iter 242 · FindGPS additional coverage.

Covers gaps vs the main iter242 file:
  * role=user/partner/customer/all filters
  * online=online filter
  * free-text q filter
  * history response shape (full key set)
  * CSV header exact match
  * Customer visibility — only surfaces while an active SR exists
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


def _tok(sub, role="superadmin"):
    return jwt.encode({
        "sub": sub, "email": "x@x", "role": role,
        "tenant_id": TENANT, "type": "access",
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, JWT_SECRET, algorithm="HS256")


@pytest.fixture
def hdrs_super():
    return {"Authorization": f"Bearer {_tok(SUPER_SUB)}"}


def _mongo():
    from pymongo import MongoClient
    return MongoClient("mongodb://localhost:27017")["test_database"]


# --------------------------------------------------------------
# role filter — all four kinds
# --------------------------------------------------------------
@pytest.mark.parametrize("kind", ["user", "staff", "partner", "customer"])
def test_overview_role_filter_each_kind(hdrs_super, kind):
    r = httpx.get(f"{BASE}/findgps/overview?role={kind}",
                 headers=hdrs_super, timeout=10)
    assert r.status_code == 200
    for e in r.json()["entities"]:
        assert e["kind"] == kind


def test_overview_role_all_returns_mix(hdrs_super):
    r = httpx.get(f"{BASE}/findgps/overview?role=all",
                 headers=hdrs_super, timeout=10)
    assert r.status_code == 200
    j = r.json()
    # counts breakdown should expose all requested keys
    for k in ("total", "online", "offline",
              "staff", "user", "partner", "customer"):
        assert k in j["counts"]


# --------------------------------------------------------------
# online filter
# --------------------------------------------------------------
def test_overview_online_online_filter(hdrs_super):
    r = httpx.get(f"{BASE}/findgps/overview?online=online",
                 headers=hdrs_super, timeout=10)
    assert r.status_code == 200
    for e in r.json()["entities"]:
        assert e["online"] is True


# --------------------------------------------------------------
# free-text search
# --------------------------------------------------------------
def test_overview_q_filter_case_insensitive(hdrs_super):
    # Seed a ping so we have at least one entity with a known name on the map
    httpx.post(f"{BASE}/findgps/ping/user", headers=hdrs_super,
               timeout=10,
               json={"lat": 9.9312, "lng": 76.2673, "accuracy_m": 10})
    dbm = _mongo()
    u = dbm.users.find_one({"id": SUPER_SUB}, {"name": 1}) or {}
    name = (u.get("name") or "").strip()
    if not name:
        pytest.skip("Superadmin has no name — cannot test free-text filter")
    needle = name[:3].lower()
    r = httpx.get(f"{BASE}/findgps/overview?q={needle}",
                 headers=hdrs_super, timeout=10)
    assert r.status_code == 200
    ents = r.json()["entities"]
    assert ents, "Expected at least one match for superadmin name prefix"
    for e in ents:
        hay = " ".join(str(e.get(k) or "") for k in
                       ("name", "phone", "id", "role", "customer_code")).lower()
        assert needle in hay


# --------------------------------------------------------------
# History shape
# --------------------------------------------------------------
def test_history_full_shape(hdrs_super):
    r = httpx.get(
        f"{BASE}/findgps/entity/user/{SUPER_SUB}/history?date=2026-01-01",
        headers=hdrs_super, timeout=10)
    assert r.status_code == 200
    j = r.json()
    for k in ("point_count", "total_distance_m", "moving_time_s",
              "idle_time_s", "segments", "stops"):
        assert k in j, f"missing {k} in history response"
    assert j["retention_days"] == 30
    assert j["kind"] == "user"


# --------------------------------------------------------------
# CSV header exact match
# --------------------------------------------------------------
def test_export_csv_header_exact(hdrs_super):
    r = httpx.get(f"{BASE}/findgps/export.csv",
                 headers=hdrs_super, timeout=10)
    assert r.status_code == 200
    header = r.text.splitlines()[0].strip()
    assert header == "kind,id,name,role,phone,activity,lat,lng,last_ts,online"


# --------------------------------------------------------------
# Customer visibility: only when active SR present
# --------------------------------------------------------------
def _active_customer_ids(hdrs_super) -> set[str]:
    r = httpx.get(f"{BASE}/findgps/overview?role=customer",
                 headers=hdrs_super, timeout=10)
    assert r.status_code == 200
    return {e["id"] for e in r.json()["entities"]}


def test_customer_visibility_toggle(hdrs_super):
    """Seed a customer with last_location but NO active SR → absent.
    Then insert an SR with status=NEW → present. Clean up at end."""
    dbm = _mongo()
    cid = f"TEST_cust_{uuid.uuid4().hex[:8]}"
    sr_id = f"TEST_sr_{uuid.uuid4().hex[:8]}"
    try:
        dbm.customers.insert_one({
            "id": cid, "tenant_id": TENANT,
            "name": "TEST FindGPS Customer",
            "phone": "+911234567890",
            "customer_code": "TESTFGPS01",
            "last_location": {
                "lat": 9.9500, "lng": 76.2800,
                "accuracy_m": 15,
                "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            },
        })
        # Without an active SR → must NOT appear.
        assert cid not in _active_customer_ids(hdrs_super), \
            "Customer leaked into FindGPS without an active SR"

        # Add active SR → must appear.
        dbm.service_requests.insert_one({
            "id": sr_id, "tenant_id": TENANT,
            "customer_id": cid, "status": "NEW",
            "created_at": datetime.datetime.now(
                datetime.timezone.utc).isoformat(),
        })
        assert cid in _active_customer_ids(hdrs_super), \
            "Customer with active SR failed to appear in FindGPS"

        # Flip SR to a non-active status → disappears again.
        dbm.service_requests.update_one(
            {"id": sr_id}, {"$set": {"status": "COMPLETED"}})
        assert cid not in _active_customer_ids(hdrs_super), \
            "Customer still visible after SR moved out of active statuses"
    finally:
        dbm.customers.delete_one({"id": cid})
        dbm.service_requests.delete_one({"id": sr_id})
