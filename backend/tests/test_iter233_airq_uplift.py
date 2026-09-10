"""Iter 233 · AirQ Accounts uplift — bcrypt migration · welcome email
hook · superadmin impersonation · bulk CSV import for helipads."""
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


def _mk_pad(hdrs, name=None):
    return httpx.post(f"{BASE}/wave4/airq/pads", headers=hdrs, timeout=10,
                        json={"name": name or f"P-{uuid.uuid4().hex[:5]}",
                               "kind": "helipad", "lat": 10, "lng": 76}).json()


# =========================================================
# 1. Bcrypt: new accounts get bcrypt hashes; legacy salt$sha256
#    hashes still verify AND get auto-migrated on login.
# =========================================================
def test_new_accounts_use_bcrypt(hdrs):
    pad = _mk_pad(hdrs)
    email = f"bc-{uuid.uuid4().hex[:6]}@t"
    c = httpx.post(f"{BASE}/wave4/airq/accounts", headers=hdrs, timeout=10,
                     json={"email": email, "password": "SecurePw!1",
                            "name": "New Op", "subtype": "pad_operator",
                            "pad_id": pad["id"]})
    assert c.status_code == 200
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    try:
        row = dbm.airq_accounts.find_one({"email": email})
        assert row["password_hash"].startswith("$2"), \
            f"expected bcrypt hash, got {row['password_hash'][:6]}"
    finally:
        dbm.airq_accounts.delete_many({"email": email})


def test_legacy_hash_verifies_and_migrates(hdrs):
    """Simulate an account created before Iter 233 (salt$sha256) —
    it should log in AND be transparently upgraded to bcrypt."""
    import hashlib, secrets as _sec
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    pad = _mk_pad(hdrs)
    email = f"legacy-{uuid.uuid4().hex[:6]}@t"
    pw    = "LegacyPw!1"
    salt  = _sec.token_hex(8)
    legacy_hash = f"{salt}${hashlib.sha256((salt+pw).encode()).hexdigest()}"
    dbm.airq_accounts.insert_one({
        "id": f"i233-leg-{uuid.uuid4().hex[:6]}",
        "tenant_id": TENANT, "email": email, "name": "Legacy Op",
        "subtype": "pad_operator", "pad_id": pad["id"],
        "aircraft_ids": [],
        "password_hash": legacy_hash,
        "is_active": True,
        "created_at": datetime.datetime.utcnow().isoformat()})
    try:
        # Login must succeed
        r = httpx.post(f"{BASE}/airq-auth/login", timeout=10,
                         json={"email": email, "password": pw})
        assert r.status_code == 200, r.text
        # Hash should now be bcrypt
        row = dbm.airq_accounts.find_one({"email": email})
        assert row["password_hash"].startswith("$2")
        assert row.get("password_migrated_at")
        # Second login still works with the same pw
        r2 = httpx.post(f"{BASE}/airq-auth/login", timeout=10,
                          json={"email": email, "password": pw})
        assert r2.status_code == 200
        # Wrong pw still rejected
        bad = httpx.post(f"{BASE}/airq-auth/login", timeout=10,
                           json={"email": email, "password": "wrong"})
        assert bad.status_code == 401
    finally:
        dbm.airq_accounts.delete_many({"email": email})


# =========================================================
# 2. Welcome email — status is echoed back to the create call.
# =========================================================
def test_create_returns_welcome_email_status(hdrs):
    pad = _mk_pad(hdrs)
    email = f"we-{uuid.uuid4().hex[:6]}@t"
    r = httpx.post(f"{BASE}/wave4/airq/accounts", headers=hdrs, timeout=10,
                     json={"email": email, "password": "SecurePw!1",
                            "name": "Welcome Op", "subtype": "pad_operator",
                            "pad_id": pad["id"]})
    assert r.status_code == 200
    j = r.json()
    # Either sent, or failed:<Exc> in envs without Resend key. Never crashes.
    assert "welcome_email" in j
    assert j["welcome_email"] in {"sent"} or j["welcome_email"].startswith("failed:") \
        or j["welcome_email"] == "skipped"
    aid = j["id"]
    # Resend-welcome mints a fresh password + re-emails
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    old_hash = dbm.airq_accounts.find_one({"id": aid})["password_hash"]
    try:
        rs = httpx.post(f"{BASE}/wave4/airq/accounts/{aid}/resend-welcome",
                          headers=hdrs, timeout=10)
        assert rs.status_code == 200
        new_hash = dbm.airq_accounts.find_one({"id": aid})["password_hash"]
        assert new_hash != old_hash
    finally:
        dbm.airq_accounts.delete_many({"email": email})


def test_resend_welcome_404():
    hdrs = {"Authorization": f"Bearer {_admin_token()}"}
    r = httpx.post(f"{BASE}/wave4/airq/accounts/nonexistent-id/resend-welcome",
                     headers=hdrs, timeout=10)
    assert r.status_code == 404


# =========================================================
# 3. Impersonation — superadmin only.
# =========================================================
def test_impersonate_flow(hdrs):
    email = f"imp-{uuid.uuid4().hex[:6]}@t"
    c = httpx.post(f"{BASE}/wave4/airq/accounts", headers=hdrs, timeout=10,
                     json={"email": email, "password": "SecurePw!1",
                            "name": "Aeromed", "subtype": "aeromed_admin"})
    aid = c.json()["id"]
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    try:
        r = httpx.post(f"{BASE}/wave4/airq/accounts/{aid}/impersonate",
                         headers=hdrs, timeout=10)
        assert r.status_code == 200
        j = r.json()
        assert j["subtype"] == "aeromed_admin"
        assert j["expires_in_seconds"] == 1800
        # Token is usable
        me = httpx.get(f"{BASE}/airq-auth/me",
                         headers={"Authorization": f"Bearer {j['access_token']}"},
                         timeout=10).json()
        assert me["id"] == aid
        assert me["email"] == email
        # 404 on unknown
        nf = httpx.post(f"{BASE}/wave4/airq/accounts/nope/impersonate",
                          headers=hdrs, timeout=10)
        assert nf.status_code == 404
        # Deactivate → impersonation blocked
        httpx.patch(f"{BASE}/wave4/airq/accounts/{aid}", headers=hdrs, timeout=10,
                      json={"is_active": False})
        blocked = httpx.post(f"{BASE}/wave4/airq/accounts/{aid}/impersonate",
                                headers=hdrs, timeout=10)
        assert blocked.status_code == 409
    finally:
        dbm.airq_accounts.delete_many({"email": email})


def test_impersonate_manager_rejected(hdrs):
    """Non-superadmin cannot impersonate — needs a manager JWT."""
    email = f"impb-{uuid.uuid4().hex[:6]}@t"
    c = httpx.post(f"{BASE}/wave4/airq/accounts", headers=hdrs, timeout=10,
                     json={"email": email, "password": "SecurePw!1",
                            "name": "X", "subtype": "aeromed_admin"})
    aid = c.json()["id"]
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    uid = f"i233-mgr-{uuid.uuid4().hex[:6]}"
    dbm.users.insert_one({
        "id": uid, "email": f"{uid}@x", "role": "manager",
        "tenant_id": TENANT,
        "created_at": datetime.datetime.utcnow().isoformat()})
    try:
        tok = jwt.encode({
            "sub": uid, "email": f"{uid}@x", "role": "manager",
            "tenant_id": TENANT, "type": "access",
            "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
        }, JWT_SECRET, algorithm="HS256")
        r = httpx.post(f"{BASE}/wave4/airq/accounts/{aid}/impersonate",
                         headers={"Authorization": f"Bearer {tok}"},
                         timeout=10)
        assert r.status_code == 403
    finally:
        dbm.users.delete_one({"id": uid})
        dbm.airq_accounts.delete_many({"email": email})


# =========================================================
# 4. Bulk CSV import — happy path, dry-run, missing columns,
#    jurisdiction resolution + warnings.
# =========================================================
def test_bulk_import_missing_columns(hdrs):
    r = httpx.post(f"{BASE}/wave4/airq/pads/bulk-import", headers=hdrs, timeout=10,
                     json={"csv_text": "name,kind\nX,helipad"})
    assert r.status_code == 400
    assert "lat" in r.text and "lng" in r.text


def test_bulk_import_dry_run(hdrs):
    csv = ("name,kind,lat,lng,ownership,night_ops\n"
             f"BulkDry-{uuid.uuid4().hex[:5]},helipad,10.1,76.1,public,true\n"
             f"BulkDry-{uuid.uuid4().hex[:5]},dronepad,10.2,76.2,govt,false\n")
    r = httpx.post(f"{BASE}/wave4/airq/pads/bulk-import", headers=hdrs, timeout=10,
                     json={"csv_text": csv, "dry_run": True})
    assert r.status_code == 200
    j = r.json()
    assert j["dry_run"] is True
    assert j["would_insert"] == 2
    assert j["inserted"] == 0


def test_bulk_import_with_jurisdiction(hdrs):
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    # Seed a state + district
    st_id = f"i233-st-{uuid.uuid4().hex[:6]}"
    dt_id = f"i233-dt-{uuid.uuid4().hex[:6]}"
    dbm.locations.insert_many([
        {"id": st_id, "tenant_id": TENANT, "type": "state",
          "name": "BulkState", "parent_id": None,
          "created_at": datetime.datetime.utcnow().isoformat()},
        {"id": dt_id, "tenant_id": TENANT, "type": "district",
          "name": "BulkDist", "parent_id": st_id,
          "created_at": datetime.datetime.utcnow().isoformat()},
    ])
    tag = uuid.uuid4().hex[:6]
    csv = ("name,kind,lat,lng,state,district,lsgd,helipad_id\n"
             f"Bulk-{tag}-A,helipad,10.5,76.5,BulkState,BulkDist,,\n"
             f"Bulk-{tag}-B,dronepad,10.6,76.6,BulkState,UnknownDist,,HP-EXPLICIT-01\n"
             f"Bulk-{tag}-C,not_a_kind,10.7,76.7,,,,\n"       # invalid kind
             f"Bulk-{tag}-D,helipad,notanumber,76.8,,,,\n")   # bad lat
    r = httpx.post(f"{BASE}/wave4/airq/pads/bulk-import", headers=hdrs, timeout=10,
                     json={"csv_text": csv})
    assert r.status_code == 200
    j = r.json()
    assert j["inserted"] == 2, j
    assert j["skipped"] == 2
    # Errors on rows 4 and 5 (bad kind + bad lat)
    err_rows = {e["row"] for e in j["errors"]}
    assert err_rows == {4, 5}, j["errors"]
    # Warning on row 3 (UnknownDist unresolved)
    warn_rows = {w["row"] for w in j["warnings"]}
    assert 3 in warn_rows
    # Row A resolved state_id + district_id; row B kept explicit helipad_id
    try:
        a = dbm.airq_pads.find_one({"name": f"Bulk-{tag}-A"})
        b = dbm.airq_pads.find_one({"name": f"Bulk-{tag}-B"})
        assert a["state_id"] == st_id
        assert a["district_id"] == dt_id
        assert b["helipad_id"] == "HP-EXPLICIT-01"
        # Row B's district was unresolved so district_id is None
        assert b["district_id"] is None
    finally:
        dbm.locations.delete_many({"id": {"$in": [st_id, dt_id]}})
        dbm.airq_pads.delete_many({"name": {"$regex": f"^Bulk-{tag}-"}})
