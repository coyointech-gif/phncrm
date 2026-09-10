"""Iter 234 · AirQ regulator accounts — DGCA + State Aviation with
state-scoped auth and email-OTP 2FA."""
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


def _seed_state(name):
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    sid = f"i234-st-{uuid.uuid4().hex[:6]}"
    dbm.locations.insert_one({
        "id": sid, "tenant_id": TENANT, "type": "state",
        "name": name, "parent_id": None,
        "created_at": datetime.datetime.utcnow().isoformat()})
    return sid, dbm


# =========================================================
# Create validation
# =========================================================
def test_dgca_requires_state_scope(hdrs):
    email = f"dgca-nostate-{uuid.uuid4().hex[:6]}@t"
    r = httpx.post(f"{BASE}/wave4/airq/accounts", headers=hdrs, timeout=10,
                     json={"email": email, "password": "SecurePw!1",
                            "name": "DGCA Officer", "subtype": "dgca"})
    assert r.status_code == 400
    assert "state_ids" in r.text or "all_states" in r.text


def test_create_dgca_all_states_and_flags(hdrs):
    email = f"dgca-all-{uuid.uuid4().hex[:6]}@t"
    r = httpx.post(f"{BASE}/wave4/airq/accounts", headers=hdrs, timeout=10,
                     json={"email": email, "password": "SecurePw!1",
                            "name": "DGCA Officer", "subtype": "dgca",
                            "all_states": True})
    assert r.status_code == 200
    j = r.json()
    assert j["subtype"] == "dgca"
    assert j["all_states"] is True
    assert j["require_otp"] is True   # auto-enabled for regulator subtypes
    from pymongo import MongoClient
    MongoClient("mongodb://localhost:27017")["test_database"] \
        .airq_accounts.delete_many({"email": email})


# =========================================================
# OTP login end-to-end
# =========================================================
def test_dgca_login_requires_otp_then_verify(hdrs):
    sid, dbm = _seed_state("OtpState")
    email = f"dgca-otp-{uuid.uuid4().hex[:6]}@t"
    pw    = "SecurePw!1"
    c = httpx.post(f"{BASE}/wave4/airq/accounts", headers=hdrs, timeout=10,
                     json={"email": email, "password": pw,
                            "name": "DGCA", "subtype": "dgca",
                            "state_ids": [sid]})
    assert c.status_code == 200
    try:
        # Step 1: password → OTP challenge
        r = httpx.post(f"{BASE}/airq-auth/login", timeout=10,
                         json={"email": email, "password": pw})
        assert r.status_code == 200
        j1 = r.json()
        assert j1["requires_otp"] is True
        assert j1["challenge_id"]
        assert j1["ttl_seconds"] == 600
        assert "email_masked" in j1
        assert "*" in j1["email_masked"]
        # Fetch the OTP from DB (test-only shortcut)
        ch = dbm.airq_login_otps.find_one({"id": j1["challenge_id"]})
        assert ch and not ch["consumed"]
        # Wrong OTP rejected
        bad = httpx.post(f"{BASE}/airq-auth/login/verify-otp", timeout=10,
                           json={"challenge_id": j1["challenge_id"],
                                  "otp": "000000"})
        assert bad.status_code == 401
        # Brute-force guard: hammer 5 more times → 429
        for _ in range(4):
            httpx.post(f"{BASE}/airq-auth/login/verify-otp", timeout=10,
                          json={"challenge_id": j1["challenge_id"],
                                 "otp": "111111"})
        blocked = httpx.post(f"{BASE}/airq-auth/login/verify-otp", timeout=10,
                               json={"challenge_id": j1["challenge_id"],
                                      "otp": "222222"})
        assert blocked.status_code == 429
        # Resend mints a fresh challenge
        rs = httpx.post(f"{BASE}/airq-auth/login/resend-otp", timeout=10,
                          json={"challenge_id": j1["challenge_id"]})
        assert rs.status_code == 200
        new_ch_id = rs.json()["challenge_id"]
        new_ch = dbm.airq_login_otps.find_one({"id": new_ch_id})
        # The OTP is stored as bcrypt hash — we can't easily recover the
        # plaintext without decoding, so use the send-email path stub:
        # For tests, seed a known OTP directly.
        from core import hash_password
        known_otp = "654321"
        dbm.airq_login_otps.update_one({"id": new_ch_id},
            {"$set": {"otp_hash": hash_password(known_otp),
                       "attempts": 0, "consumed": False}})
        # Verify with the known OTP
        ok = httpx.post(f"{BASE}/airq-auth/login/verify-otp", timeout=10,
                          json={"challenge_id": new_ch_id, "otp": known_otp})
        assert ok.status_code == 200
        j2 = ok.json()
        assert "access_token" in j2 and j2["subtype"] == "dgca"
        # Second verify with the same challenge fails (consumed)
        again = httpx.post(f"{BASE}/airq-auth/login/verify-otp", timeout=10,
                             json={"challenge_id": new_ch_id, "otp": known_otp})
        assert again.status_code == 400
        # Token grants /me
        me = httpx.get(f"{BASE}/airq-auth/me",
                         headers={"Authorization": f"Bearer {j2['access_token']}"},
                         timeout=10).json()
        assert me["email"] == email
        assert me["state_ids"] == [sid]
    finally:
        dbm.airq_accounts.delete_many({"email": email})
        dbm.airq_login_otps.delete_many({"account_id": {"$exists": True}})
        dbm.locations.delete_one({"id": sid})


def test_state_aviation_summary_scoped(hdrs):
    sid, dbm = _seed_state("ScopeState")
    email = f"sav-{uuid.uuid4().hex[:6]}@t"
    pw    = "SecurePw!1"
    # Two pads — one in our state, one outside
    in_pad_id = f"pad-in-{uuid.uuid4().hex[:6]}"
    out_pad_id = f"pad-out-{uuid.uuid4().hex[:6]}"
    dbm.airq_pads.insert_many([
        {"id": in_pad_id, "tenant_id": TENANT, "name": "InPad",
          "kind": "helipad", "lat": 10, "lng": 76, "state_id": sid,
          "created_at": datetime.datetime.utcnow().isoformat()},
        {"id": out_pad_id, "tenant_id": TENANT, "name": "OutPad",
          "kind": "helipad", "lat": 12, "lng": 78, "state_id": "OTHER",
          "created_at": datetime.datetime.utcnow().isoformat()},
    ])
    c = httpx.post(f"{BASE}/wave4/airq/accounts", headers=hdrs, timeout=10,
                     json={"email": email, "password": pw,
                            "name": "State Aviation", "subtype": "state_aviation",
                            "state_ids": [sid], "require_otp": False})
    aid = c.json()["id"]
    try:
        lg = httpx.post(f"{BASE}/airq-auth/login", timeout=10,
                          json={"email": email, "password": pw})
        assert lg.status_code == 200
        assert "access_token" in lg.json()   # no OTP because require_otp=False
        tok = lg.json()["access_token"]
        s = httpx.get(f"{BASE}/airq-auth/summary",
                        headers={"Authorization": f"Bearer {tok}"}, timeout=10)
        assert s.status_code == 200
        j = s.json()
        assert j["subtype"] == "state_aviation"
        assert j["pads_count"] == 1
        assert j["state_names"] == ["ScopeState"]
        assert isinstance(j["clearances"], list)
    finally:
        dbm.airq_accounts.delete_one({"id": aid})
        dbm.airq_pads.delete_many({"id": {"$in": [in_pad_id, out_pad_id]}})
        dbm.locations.delete_one({"id": sid})


def test_all_states_regulator_sees_everything(hdrs):
    email = f"all-{uuid.uuid4().hex[:6]}@t"
    c = httpx.post(f"{BASE}/wave4/airq/accounts", headers=hdrs, timeout=10,
                     json={"email": email, "password": "SecurePw!1",
                            "name": "AllStates DGCA", "subtype": "dgca",
                            "all_states": True, "require_otp": False})
    aid = c.json()["id"]
    try:
        lg = httpx.post(f"{BASE}/airq-auth/login", timeout=10,
                          json={"email": email, "password": "SecurePw!1"})
        tok = lg.json()["access_token"]
        j = httpx.get(f"{BASE}/airq-auth/summary",
                        headers={"Authorization": f"Bearer {tok}"},
                        timeout=10).json()
        assert j["all_states"] is True
        assert "clearances" in j and "incidents" in j
    finally:
        from pymongo import MongoClient
        MongoClient("mongodb://localhost:27017")["test_database"] \
            .airq_accounts.delete_one({"id": aid})


# =========================================================
# OTP endpoint edge cases
# =========================================================
def test_verify_bad_challenge_id():
    r = httpx.post(f"{BASE}/airq-auth/login/verify-otp", timeout=10,
                     json={"challenge_id": "nonexistent", "otp": "123456"})
    assert r.status_code == 400


def test_resend_over_limit(hdrs):
    sid, dbm = _seed_state("ResendLim")
    email = f"rs-{uuid.uuid4().hex[:6]}@t"
    c = httpx.post(f"{BASE}/wave4/airq/accounts", headers=hdrs, timeout=10,
                     json={"email": email, "password": "SecurePw!1",
                            "name": "R", "subtype": "dgca",
                            "state_ids": [sid]})
    try:
        lg = httpx.post(f"{BASE}/airq-auth/login", timeout=10,
                         json={"email": email, "password": "SecurePw!1"})
        cid = lg.json()["challenge_id"]
        # Fake resend_count in DB
        dbm.airq_login_otps.update_one({"id": cid},
            {"$set": {"resend_count": 3}})
        blocked = httpx.post(f"{BASE}/airq-auth/login/resend-otp", timeout=10,
                               json={"challenge_id": cid})
        assert blocked.status_code == 429
    finally:
        dbm.airq_accounts.delete_many({"email": email})
        dbm.airq_login_otps.delete_many({"email": email})
        dbm.locations.delete_one({"id": sid})
