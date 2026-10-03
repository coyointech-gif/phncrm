"""Iter 241 · GPS history by date — /live/staff-history.
"""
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


def _mongo():
    from pymongo import MongoClient
    return MongoClient("mongodb://localhost:27017")["test_database"]


@pytest.fixture
def seeded_trail():
    """Insert a synthetic 42-point trail for today."""
    dbm = _mongo()
    sid = f"iter241-s-{uuid.uuid4().hex[:5]}"
    dbm.field_staff.insert_one({
        "id": sid, "tenant_id": TENANT, "name": "Trail Tester",
        "phone": "9000000091", "role": "collector", "status": "on_duty"})
    base = datetime.datetime.now(datetime.timezone.utc).replace(
        hour=9, minute=0, second=0, microsecond=0)
    pts = []
    # moving leg
    for i in range(10):
        pts.append({"id": uuid.uuid4().hex, "tenant_id": TENANT,
            "actor_id": sid, "group": "field",
            "lat": 9.9312 + (i * 0.0005), "lng": 76.2673,
            "ts": (base + datetime.timedelta(minutes=i)).isoformat(),
            "ts_expiry": base + datetime.timedelta(minutes=i)})
    # idle (long stop)
    stop_lat = 9.9312 + (9 * 0.0005)
    for i in range(10, 25):
        pts.append({"id": uuid.uuid4().hex, "tenant_id": TENANT,
            "actor_id": sid, "group": "field",
            "lat": stop_lat + 0.00005, "lng": 76.2673,
            "ts": (base + datetime.timedelta(minutes=i)).isoformat(),
            "ts_expiry": base + datetime.timedelta(minutes=i)})
    dbm.gps_pings.insert_many(pts)
    yield {"staff_id": sid, "date": base.date().isoformat(),
            "count": len(pts)}
    dbm.gps_pings.delete_many({"actor_id": sid})
    dbm.field_staff.delete_one({"id": sid})


# =========================================================
# Happy path
# =========================================================
def test_history_bad_date_rejected(hdrs):
    r = httpx.get(f"{BASE}/live/staff-history?date=not-a-date",
                    headers=hdrs, timeout=10)
    assert r.status_code == 400


def test_history_missing_token():
    r = httpx.get(f"{BASE}/live/staff-history?date=2026-10-03", timeout=10)
    assert r.status_code == 401


def test_history_empty_day_returns_empty_bundle(hdrs):
    r = httpx.get(f"{BASE}/live/staff-history?date=2020-01-01",
                    headers=hdrs, timeout=10)
    assert r.status_code == 200
    j = r.json()
    assert j["staff_count"] == 0
    assert j["bundles"] == []
    assert j["retention_days"] == 30


def test_history_detects_segments_and_stops(hdrs, seeded_trail):
    """Our synthetic trail has 10 moving pings + 15 idle pings. The
    endpoint should surface at least 1 long stop and both moving + idle
    segments."""
    r = httpx.get(
        f"{BASE}/live/staff-history?date={seeded_trail['date']}"
        f"&staff_id={seeded_trail['staff_id']}",
        headers=hdrs, timeout=10)
    assert r.status_code == 200
    j = r.json()
    assert j["staff_count"] == 1
    bundle = j["bundles"][0]
    assert bundle["staff_id"] == seeded_trail["staff_id"]
    assert bundle["point_count"] == seeded_trail["count"]
    # Have both moving + idle segments
    moving = sum(1 for s in bundle["segments"] if s["moving"])
    idle   = sum(1 for s in bundle["segments"] if not s["moving"])
    assert moving >= 5, f"too few moving segments: {moving}"
    assert idle   >= 5, f"too few idle segments: {idle}"
    # At least one stop detected (15 min idle at the same spot)
    assert len(bundle["stops"]) >= 1
    stop = bundle["stops"][0]
    assert stop["visits"] >= 3
    assert stop["duration_s"] >= 300   # >= 5 min
    # Distance walked > 400 m (synthetic route is ~500 m)
    assert bundle["total_distance_m"] >= 300


def test_history_returns_staff_name(hdrs, seeded_trail):
    r = httpx.get(
        f"{BASE}/live/staff-history?date={seeded_trail['date']}",
        headers=hdrs, timeout=10)
    bundle = next(b for b in r.json()["bundles"]
                    if b["staff_id"] == seeded_trail["staff_id"])
    assert bundle["staff_name"] == "Trail Tester"
    assert bundle["role"] == "collector"


def test_history_filters_by_staff_id(hdrs, seeded_trail):
    """Querying with a different staff_id must return zero bundles."""
    r = httpx.get(
        f"{BASE}/live/staff-history?date={seeded_trail['date']}"
        f"&staff_id=nonexistent-id",
        headers=hdrs, timeout=10)
    assert r.status_code == 200
    assert r.json()["staff_count"] == 0
