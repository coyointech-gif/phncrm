"""Iter 242 · FindGPS universal live tracker.

Covers:
  * /findgps/overview — superadmin-only; shape, counts, role/online/q filters.
  * /findgps/ping/user — user-token ping writes to gps_pings + users.last_location.
  * /findgps/ping/partner — partner-token ping (lazy import of partner auth).
  * /findgps/entity/.../history — reuses segment maths from live_routes.
  * /findgps/export.csv — superadmin-only CSV export with filter parity.
"""
import os, sys, datetime, uuid, jwt, httpx, pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

API = os.environ.get("BACKEND_URL") or "http://localhost:8001"
BASE = f"{API}/api"
TENANT = "tenant_rescigo_default"
JWT_SECRET = os.environ.get("JWT_SECRET") or (
    "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"
)


def _tok(sub, role="superadmin"):
    return jwt.encode({
        "sub": sub, "email": "x@x", "role": role,
        "tenant_id": TENANT, "type": "access",
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, JWT_SECRET, algorithm="HS256")


SUPER_SUB = "ae261b3a-cbc7-4e5b-aee9-cb953598d3e2"
ADMIN_SUB = "f9f3c3e7-4f78-42de-9ee8-9a999732278c"


@pytest.fixture
def hdrs_super():
    return {"Authorization": f"Bearer {_tok(SUPER_SUB)}"}


@pytest.fixture
def hdrs_admin():
    # a real admin user — must be rejected on overview (not 401)
    return {"Authorization": f"Bearer {_tok(ADMIN_SUB, role='admin')}"}


def _mongo():
    from pymongo import MongoClient
    return MongoClient("mongodb://localhost:27017")["test_database"]


# =========================================================
# Overview
# =========================================================
def test_overview_requires_token():
    r = httpx.get(f"{BASE}/findgps/overview", timeout=10)
    assert r.status_code == 401


def test_overview_rejects_non_superadmin(hdrs_admin):
    r = httpx.get(f"{BASE}/findgps/overview", headers=hdrs_admin, timeout=10)
    assert r.status_code == 403


def test_overview_shape(hdrs_super):
    r = httpx.get(f"{BASE}/findgps/overview", headers=hdrs_super, timeout=10)
    assert r.status_code == 200
    j = r.json()
    assert "entities" in j and "counts" in j
    for key in ("total", "online", "offline",
                "staff", "user", "partner", "customer"):
        assert key in j["counts"]
    assert j["online_window_s"] == 120


def test_overview_role_filter(hdrs_super):
    r = httpx.get(f"{BASE}/findgps/overview?role=staff",
                     headers=hdrs_super, timeout=10)
    assert r.status_code == 200
    for e in r.json()["entities"]:
        assert e["kind"] == "staff"


def test_overview_online_filter(hdrs_super):
    r = httpx.get(f"{BASE}/findgps/overview?online=offline",
                     headers=hdrs_super, timeout=10)
    assert r.status_code == 200
    for e in r.json()["entities"]:
        assert e["online"] is False


# =========================================================
# Ping · user
# =========================================================
def test_ping_user_null_island_rejected(hdrs_super):
    r = httpx.post(f"{BASE}/findgps/ping/user",
                     headers=hdrs_super, timeout=10,
                     json={"lat": 0.0, "lng": 0.0})
    assert r.status_code == 422


def test_ping_user_accuracy_cap(hdrs_super):
    r = httpx.post(f"{BASE}/findgps/ping/user",
                     headers=hdrs_super, timeout=10,
                     json={"lat": 10.0, "lng": 76.0, "accuracy_m": 999})
    assert r.status_code == 422


def test_ping_user_writes_last_location(hdrs_super):
    dbm = _mongo()
    before = dbm.users.find_one({"id": SUPER_SUB}, {"last_location": 1})
    r = httpx.post(f"{BASE}/findgps/ping/user",
                     headers=hdrs_super, timeout=10,
                     json={"lat": 9.9312, "lng": 76.2673,
                              "accuracy_m": 12.5})
    assert r.status_code == 200, r.text
    after = dbm.users.find_one({"id": SUPER_SUB},
                                 {"last_location": 1})
    assert after.get("last_location")
    assert abs(after["last_location"]["lat"] - 9.9312) < 1e-6
    # Also lands in gps_pings with group=user
    assert dbm.gps_pings.count_documents(
        {"actor_id": SUPER_SUB, "group": "user"}) >= 1


# =========================================================
# Ping · partner
# =========================================================
def test_ping_partner_requires_partner_token():
    r = httpx.post(f"{BASE}/findgps/ping/partner",
                     headers={"Authorization": "Bearer not-a-partner-tok"},
                     timeout=10,
                     json={"lat": 9.9, "lng": 76.2})
    assert r.status_code == 401


def test_ping_partner_null_island():
    """Null-island ping must be rejected before any auth check runs."""
    r = httpx.post(f"{BASE}/findgps/ping/partner",
                     timeout=10,
                     json={"lat": 0.0, "lng": 0.0})
    assert r.status_code == 422


# =========================================================
# Entity history
# =========================================================
def test_history_bad_kind(hdrs_super):
    r = httpx.get(f"{BASE}/findgps/entity/alien/x/history?date=2026-01-01",
                     headers=hdrs_super, timeout=10)
    assert r.status_code == 400


def test_history_bad_date(hdrs_super):
    r = httpx.get(f"{BASE}/findgps/entity/user/x/history?date=foo",
                     headers=hdrs_super, timeout=10)
    assert r.status_code == 400


def test_history_empty(hdrs_super):
    r = httpx.get(f"{BASE}/findgps/entity/user/nonexistent/history?date=2020-01-01",
                     headers=hdrs_super, timeout=10)
    assert r.status_code == 200
    j = r.json()
    assert j["point_count"] == 0
    assert j["kind"] == "user"


# =========================================================
# CSV export
# =========================================================
def test_export_csv_superadmin_only(hdrs_admin):
    r = httpx.get(f"{BASE}/findgps/export.csv",
                     headers=hdrs_admin, timeout=10)
    assert r.status_code == 403


def test_export_csv_returns_csv(hdrs_super):
    r = httpx.get(f"{BASE}/findgps/export.csv",
                     headers=hdrs_super, timeout=10)
    assert r.status_code == 200
    assert "text/csv" in r.headers.get("content-type", "")
    assert "kind,id,name,role,phone" in r.text.splitlines()[0]
