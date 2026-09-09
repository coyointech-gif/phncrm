"""Iter 222 · Ambulance dispatch + Public portal + Hierarchy tiers +
Daily Care analytics regression tests."""
import os, sys, datetime, jwt, httpx, pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

API  = os.environ.get("BACKEND_URL") or "http://localhost:8001"
BASE = f"{API}/api"


def _token(user_id="ae261b3a-cbc7-4e5b-aee9-cb953598d3e2",
             role="superadmin", tenant="tenant_rescigo_default"):
    secret = os.environ.get("JWT_SECRET") or \
      "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"
    return jwt.encode({
        "sub": user_id, "email": "x@x.com", "role": role,
        "tenant_id": tenant, "type": "access",
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, secret, algorithm="HS256")


@pytest.fixture
def hdrs():
    return {"Authorization": f"Bearer {_token()}"}


# ==================================================================
# Ambulance admin
# ==================================================================
def test_fleet_seeded(hdrs):
    r = httpx.get(f"{BASE}/ambulance/admin/ambulances", headers=hdrs, timeout=10)
    assert r.status_code == 200
    d = r.json()
    assert d["stats"]["total"] >= 5
    kinds = {a["kind"] for a in d["ambulances"]}
    assert "own" in kinds and "partner" in kinds


def test_sos_dispatch_advance_flow(hdrs):
    # SOS
    r = httpx.post(f"{BASE}/ambulance/admin/missions/sos", headers=hdrs, timeout=10,
                     json={"caller_name":"Iter222 A", "caller_phone":"9990002222",
                            "pickup_lat":8.5241, "pickup_lng":76.9366,
                            "urgency":"emergency", "amb_type_pref":"bls"})
    assert r.status_code == 200
    mid = r.json()["id"]
    assert r.json()["status"] == "sos"
    # Nearest
    n = httpx.get(f"{BASE}/ambulance/admin/missions/{mid}/nearest", headers=hdrs, timeout=10)
    assert n.status_code == 200
    cand = n.json()["candidates"]
    assert len(cand) >= 1
    amb_id = cand[0]["id"]
    # Dispatch
    d = httpx.post(f"{BASE}/ambulance/admin/missions/{mid}/dispatch", headers=hdrs, timeout=10,
                     json={"ambulance_id": amb_id})
    assert d.status_code == 200
    assert d.json()["status"] == "dispatched"
    assert d.json()["ambulance_id"] == amb_id
    # Advance to at_pickup
    a = httpx.post(f"{BASE}/ambulance/admin/missions/{mid}/advance", headers=hdrs, timeout=10,
                     json={"status":"at_pickup"})
    assert a.status_code == 200
    assert a.json()["status"] == "at_pickup"
    # Complete
    c = httpx.post(f"{BASE}/ambulance/admin/missions/{mid}/advance", headers=hdrs, timeout=10,
                     json={"status":"completed"})
    assert c.status_code == 200
    # Vehicle back to idle
    listr = httpx.get(f"{BASE}/ambulance/admin/ambulances", headers=hdrs, timeout=10)
    amb = next(a for a in listr.json()["ambulances"] if a["id"] == amb_id)
    assert amb["status"] == "idle"


def test_double_dispatch_rejected(hdrs):
    r = httpx.post(f"{BASE}/ambulance/admin/missions/sos", headers=hdrs, timeout=10,
                     json={"caller_name":"Iter222 B","caller_phone":"9990002233",
                            "pickup_lat":8.5241, "pickup_lng":76.9366,
                            "urgency":"emergency"})
    mid = r.json()["id"]
    n = httpx.get(f"{BASE}/ambulance/admin/missions/{mid}/nearest", headers=hdrs, timeout=10)
    amb_id = n.json()["candidates"][0]["id"]
    d1 = httpx.post(f"{BASE}/ambulance/admin/missions/{mid}/dispatch", headers=hdrs, timeout=10,
                      json={"ambulance_id": amb_id})
    assert d1.status_code == 200
    # Try dispatching a second time — should 409
    d2 = httpx.post(f"{BASE}/ambulance/admin/missions/{mid}/dispatch", headers=hdrs, timeout=10,
                      json={"ambulance_id": amb_id})
    assert d2.status_code == 409


def test_live_map_admin(hdrs):
    r = httpx.get(f"{BASE}/ambulance/admin/live-map", headers=hdrs, timeout=10)
    assert r.status_code == 200
    assert "ambulances" in r.json() and "active_missions" in r.json()


# ==================================================================
# Public portal
# ==================================================================
def test_public_register_and_sos():
    phone = "9998887771"
    # Send OTP
    r = httpx.post(f"{BASE}/ambulance/public/register/otp",
                     json={"phone": phone}, timeout=10)
    assert r.status_code == 200
    dev_otp = r.json()["dev_otp"]
    # Register (with the dev OTP as header)
    r = httpx.post(f"{BASE}/ambulance/public/register", timeout=10,
                     headers={"otp": dev_otp, "challenge_phone": phone,
                                "Content-Type": "application/json"},
                     json={"name": "Test Citizen", "phone": phone,
                            "blood_group": "O+"})
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    citizen_id = r.json()["citizen_id"]
    # /me
    r = httpx.get(f"{BASE}/ambulance/public/me",
                    headers={"Authorization": f"Bearer {token}"}, timeout=10)
    assert r.status_code == 200
    assert r.json()["citizen"]["name"] == "Test Citizen"
    # Public SOS
    r = httpx.post(f"{BASE}/ambulance/public/sos", timeout=10,
                     headers={"Authorization": f"Bearer {token}"},
                     json={"caller_name": "ignored", "caller_phone": "ignored",
                            "pickup_lat":8.5241, "pickup_lng":76.9366,
                            "urgency":"emergency"})
    assert r.status_code == 200
    assert r.json()["citizen_id"] == citizen_id
    assert r.json()["source"] == "public_portal"
    # Nearby endpoint returns 300m grid
    r = httpx.get(f"{BASE}/ambulance/public/nearby?lat=8.5241&lng=76.9366",
                    headers={"Authorization": f"Bearer {token}"}, timeout=10)
    assert r.status_code == 200
    assert r.json()["tier"] == "registered"
    assert r.json()["precision_m"] == 300
    # My missions
    r = httpx.get(f"{BASE}/ambulance/public/my-missions",
                    headers={"Authorization": f"Bearer {token}"}, timeout=10)
    assert r.status_code == 200
    assert r.json()["count"] >= 1


# ==================================================================
# Hierarchy tiers
# ==================================================================
def test_tier_provision_login_and_view(hdrs):
    email = "iter222-hospital@rescigo.test"
    # Provision hospital tier
    r = httpx.post(f"{BASE}/ambulance/tier/provision", headers=hdrs, timeout=10,
                     json={"email": email, "password": "pass1234",
                            "tier": "hospital", "scope_id": "hosp1",
                            "scope_name": "Test Hospital"})
    assert r.status_code in (200, 409), r.text
    # Login
    r = httpx.post(f"{BASE}/ambulance/tier/login", timeout=10,
                     json={"email": email, "password": "pass1234",
                            "tier": "hospital"})
    assert r.status_code == 200
    token = r.json()["token"]
    # Tier-scoped live map
    r = httpx.get(f"{BASE}/ambulance/tier/live-map",
                    headers={"Authorization": f"Bearer {token}"}, timeout=10)
    assert r.status_code == 200
    assert r.json()["tier"] == "hospital"
    # Audit endpoint (hospital sees only own rows)
    r = httpx.get(f"{BASE}/ambulance/tier/audit",
                    headers={"Authorization": f"Bearer {token}"}, timeout=10)
    assert r.status_code == 200


def test_tier_login_wrong_password():
    r = httpx.post(f"{BASE}/ambulance/tier/login", timeout=10,
                     json={"email":"nobody@x.com","password":"bad","tier":"hospital"})
    assert r.status_code == 401


# ==================================================================
# Daily Care analytics
# ==================================================================
def test_daily_care_matrix(hdrs):
    r = httpx.get(f"{BASE}/analytics/daily-care/matrix", headers=hdrs, timeout=10)
    assert r.status_code == 200
    d = r.json()
    assert d["totals"]["features_tracked"] >= 5
    assert len(d["features"]) >= 5
    for row in d["features"]:
        for key in ("unique_1d","unique_7d","unique_30d","unique_90d","events_30d","avg_events_per_user"):
            assert key in row


def test_daily_care_signals(hdrs):
    r = httpx.get(f"{BASE}/analytics/daily-care/conversion-signals", headers=hdrs, timeout=10)
    assert r.status_code == 200
    d = r.json()
    assert len(d["signals"]) == 5
    codes = {s["code"] for s in d["signals"]}
    assert "pregnancy_antenatal" in codes
    assert "elder_polypharmacy" in codes


def test_daily_care_time_heatmap(hdrs):
    r = httpx.get(f"{BASE}/analytics/daily-care/time-heatmap", headers=hdrs, timeout=10)
    assert r.status_code == 200
    d = r.json()
    assert len(d["heatmap"]) == 7
    assert all(len(row) == 24 for row in d["heatmap"])


def test_daily_care_cohort(hdrs):
    r = httpx.get(f"{BASE}/analytics/daily-care/cohort-explorer", headers=hdrs, timeout=10)
    assert r.status_code == 200
    assert "segments" in r.json()
