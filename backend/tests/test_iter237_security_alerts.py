"""Iter 237 · Security Alerts — probe middleware + adentry beacon +
admin listing endpoint."""
import os, sys, datetime, uuid, jwt, httpx, pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

API  = os.environ.get("BACKEND_URL") or "http://localhost:8001"
BASE = f"{API}/api"
TENANT = "tenant_rescigo_default"
JWT_SECRET = os.environ.get("JWT_SECRET") or "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"


def _admin_token(role="superadmin"):
    return jwt.encode({
        "sub":"ae261b3a-cbc7-4e5b-aee9-cb953598d3e2","email":"x@x",
        "role":role,"tenant_id":TENANT,"type":"access",
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, JWT_SECRET, algorithm="HS256")


@pytest.fixture
def hdrs(): return {"Authorization": f"Bearer {_admin_token()}"}


@pytest.fixture(autouse=True)
def _clean_alerts():
    """Wipe any probe rows tagged with the test-marker UA before each run."""
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    dbm.security_alerts.delete_many({"user_agent": {"$regex": "iter237-probe"}})
    dbm.security_alerts.delete_many({"fingerprint": {"$regex": "^iter237-fp"}})
    yield
    dbm.security_alerts.delete_many({"user_agent": {"$regex": "iter237-probe"}})
    dbm.security_alerts.delete_many({"fingerprint": {"$regex": "^iter237-fp"}})


# =========================================================
# Probe middleware
# =========================================================
def test_probe_middleware_flags_wp_admin():
    r = httpx.get(f"{API}/wp-admin",
                    headers={"user-agent": "iter237-probe-wpadmin"},
                    timeout=10)
    assert r.status_code == 404
    assert r.json()["detail"] == "Not Found"


def test_probe_middleware_flags_api_prefix_probes():
    """Bots that probe /api/.env, /api/wp-admin should also be caught."""
    for path in ("/api/wp-admin", "/api/.env", "/api/phpmyadmin",
                  "/api/superadmin"):
        r = httpx.get(f"{API}{path}",
                        headers={"user-agent": f"iter237-probe-{path[5:]}"},
                        timeout=10)
        assert r.status_code == 404, f"{path} → {r.status_code}"


def test_probe_middleware_does_not_flag_legit_paths():
    """Real API endpoints must still work."""
    r = httpx.get(f"{BASE}/auth/me",
                    headers={"user-agent": "iter237-probe-legit"},
                    timeout=10)
    # 401 (missing auth) — NOT 404. This proves the middleware passed through.
    assert r.status_code == 401


# =========================================================
# Adentry visit beacon
# =========================================================
def test_adentry_beacon_first_hit_is_new_device():
    r = httpx.post(f"{BASE}/security/adentry-visit",
                     json={"fingerprint": f"iter237-fp-{uuid.uuid4().hex[:8]}",
                            "screen": "1920x1080", "tz": "Asia/Kolkata",
                            "lang": "en-IN", "platform": "MacIntel"},
                     timeout=10)
    assert r.status_code == 200
    j = r.json()
    assert j["new_device"] is True
    assert j["visits"] == 1


def test_adentry_beacon_second_hit_is_revisit():
    fp = f"iter237-fp-{uuid.uuid4().hex[:8]}"
    for i in range(1, 4):
        r = httpx.post(f"{BASE}/security/adentry-visit",
                         json={"fingerprint": fp, "screen": "1920x1080",
                                "tz": "UTC", "platform": "Linux"},
                         timeout=10)
        assert r.status_code == 200
        j = r.json()
        if i == 1:
            assert j["new_device"] is True
            assert j["visits"] == 1
        else:
            assert j["new_device"] is False
            assert j["visits"] == i


# =========================================================
# Probe beacon (React catch-all → backend)
# =========================================================
def test_probe_beacon_logs_suspicious_path():
    r = httpx.post(f"{BASE}/security/probe-beacon",
                     json={"path": "/wp-login.php", "referrer": ""},
                     headers={"user-agent": "iter237-probe-beacon"},
                     timeout=10)
    j = r.json()
    assert j["logged"] is True
    assert j["pattern"] == "/wp-login.php"


def test_probe_beacon_ignores_typos():
    r = httpx.post(f"{BASE}/security/probe-beacon",
                     json={"path": "/dashboards/typo", "referrer": ""},
                     timeout=10)
    j = r.json()
    assert j["logged"] is False


# =========================================================
# Admin listing endpoint
# =========================================================
def test_alerts_listing_returns_totals_and_rows(hdrs):
    # Seed a probe + adentry visit for our test
    httpx.get(f"{API}/wp-admin",
                headers={"user-agent": "iter237-probe-list"}, timeout=10)
    fp = f"iter237-fp-{uuid.uuid4().hex[:8]}"
    httpx.post(f"{BASE}/security/adentry-visit",
                 json={"fingerprint": fp, "screen": "800x600",
                        "tz": "IST", "platform": "iPhone"}, timeout=10)
    r = httpx.get(f"{BASE}/security/alerts?days=1&limit=50",
                    headers=hdrs, timeout=10)
    assert r.status_code == 200
    j = r.json()
    assert "totals" in j
    assert j["totals"]["probes"] >= 1
    assert j["totals"]["adentry_visits"] >= 1
    assert j["totals"]["new_devices"] >= 1
    # top_ips + top_paths present
    assert isinstance(j["top_ips"], list)
    assert isinstance(j["top_paths"], list)
    # rows contain both kinds
    kinds = {r["kind"] for r in j["rows"]}
    assert "probe" in kinds
    assert "adentry_visit" in kinds


def test_alerts_kind_filter(hdrs):
    httpx.get(f"{API}/wp-admin",
                headers={"user-agent": "iter237-probe-kind"}, timeout=10)
    r = httpx.get(f"{BASE}/security/alerts?kind=probe&days=1",
                    headers=hdrs, timeout=10)
    assert r.status_code == 200
    for row in r.json()["rows"]:
        assert row["kind"] == "probe"


def test_alerts_new_devices_only_filter(hdrs):
    fp = f"iter237-fp-{uuid.uuid4().hex[:8]}"
    # First hit → new device
    httpx.post(f"{BASE}/security/adentry-visit",
                 json={"fingerprint": fp, "screen": "1x1",
                        "tz": "UTC", "platform": "Test"}, timeout=10)
    # Second hit → revisit (visits=2, should NOT be in new-devices filter)
    httpx.post(f"{BASE}/security/adentry-visit",
                 json={"fingerprint": fp, "screen": "1x1",
                        "tz": "UTC", "platform": "Test"}, timeout=10)
    r = httpx.get(f"{BASE}/security/alerts?only_new_devices=true&days=1",
                    headers=hdrs, timeout=10)
    for row in r.json()["rows"]:
        assert row["kind"] == "adentry_visit"
        assert row.get("visits", 1) == 1


def test_alerts_requires_admin():
    """Non-admin token must be rejected (401/403 both acceptable)."""
    tok = jwt.encode({
        "sub":"x","email":"x","role":"customer","tenant_id":TENANT,
        "type":"access",
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, JWT_SECRET, algorithm="HS256")
    r = httpx.get(f"{BASE}/security/alerts",
                    headers={"Authorization": f"Bearer {tok}"}, timeout=10)
    assert r.status_code in (401, 403)


def test_alerts_requires_token():
    r = httpx.get(f"{BASE}/security/alerts", timeout=10)
    assert r.status_code == 401
