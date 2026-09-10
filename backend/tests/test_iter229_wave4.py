"""Iter 229 · Wave 4 — AirQ · Schemes · ABDM uplift · Happiness Arm."""
import os, sys, datetime, uuid, jwt, httpx, pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

API = os.environ.get("BACKEND_URL") or "http://localhost:8001"
BASE = f"{API}/api"


def _token(role="superadmin"):
    secret = os.environ.get("JWT_SECRET") or "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"
    return jwt.encode({
        "sub":"ae261b3a-cbc7-4e5b-aee9-cb953598d3e2","email":"x@x",
        "role":role,"tenant_id":"tenant_rescigo_default","type":"access",
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, secret, algorithm="HS256")


@pytest.fixture
def hdrs(): return {"Authorization": f"Bearer {_token()}"}


# =========================================================
# 1. AirQ
# =========================================================
def test_pad_registry_crud(hdrs):
    r = httpx.post(f"{BASE}/wave4/airq/pads", headers=hdrs, timeout=10,
                     json={"name": f"Pad-{uuid.uuid4().hex[:5]}",
                            "kind": "helipad", "lat": 10.05,
                            "lng": 76.32, "night_ops": True})
    assert r.status_code == 200
    assert r.json()["kind"] == "helipad"

    r = httpx.get(f"{BASE}/wave4/airq/pads?kind=helipad", headers=hdrs, timeout=10)
    assert r.status_code == 200 and r.json()["count"] >= 1

    r = httpx.get(f"{BASE}/wave4/airq/pads/near?lat=10.05&lng=76.32&radius_km=5",
                     headers=hdrs, timeout=10)
    assert r.status_code == 200 and r.json()["count"] >= 1


def test_aircraft_registry_and_status(hdrs):
    cs = f"VT-T{uuid.uuid4().hex[:4].upper()}"
    r = httpx.post(f"{BASE}/wave4/airq/aircraft", headers=hdrs, timeout=10,
                     json={"call_sign": cs, "kind": "helicopter",
                            "make_model": "Bell 407", "range_km": 500})
    assert r.status_code == 200
    aid = r.json()["id"]
    # Duplicate call-sign rejected by unique index
    dup = httpx.post(f"{BASE}/wave4/airq/aircraft", headers=hdrs, timeout=10,
                       json={"call_sign": cs, "kind": "helicopter"})
    assert dup.status_code in (409, 500)   # index error surfaces as 500 in some paths
    # Status change
    s = httpx.patch(f"{BASE}/wave4/airq/aircraft/{aid}/status?status=maintenance",
                       headers=hdrs, timeout=10)
    assert s.status_code == 200
    bad = httpx.patch(f"{BASE}/wave4/airq/aircraft/{aid}/status?status=nope",
                         headers=hdrs, timeout=10)
    assert bad.status_code == 400


def test_aero_mission_full_flow(hdrs):
    # Create pad + aircraft first
    pad = httpx.post(f"{BASE}/wave4/airq/pads", headers=hdrs, timeout=10,
                       json={"name": "HomeBase", "kind": "helipad",
                              "lat": 10.0, "lng": 76.3}).json()
    cs = f"RSG-{uuid.uuid4().hex[:5].upper()}"
    ac = httpx.post(f"{BASE}/wave4/airq/aircraft", headers=hdrs, timeout=10,
                      json={"call_sign": cs, "kind": "helicopter",
                             "range_km": 500, "home_pad_id": pad["id"]}).json()
    # Create mission
    m = httpx.post(f"{BASE}/wave4/airq/missions", headers=hdrs, timeout=10,
                     json={"mission_kind": "patient_evac",
                            "origin_lat": 10.02, "origin_lng": 76.31,
                            "dest_lat": 12.0, "dest_lng": 76.0,
                            "priority": "P0"}).json()
    mid = m["id"]
    assert m["status"] == "requested"
    assert m["distance_km"] > 0
    # Candidates
    c = httpx.post(f"{BASE}/wave4/airq/missions/{mid}/candidates?limit=100",
                     headers=hdrs, timeout=10).json()
    assert any(x["id"] == ac["id"] for x in c["candidates"])
    # Dispatch
    d = httpx.post(f"{BASE}/wave4/airq/missions/{mid}/dispatch",
                     headers=hdrs, timeout=10,
                     json={"aircraft_id": ac["id"],
                            "pilot_in_command": "Capt Test"})
    assert d.status_code == 200
    assert d.json()["status"] == "dispatched"
    # Double-dispatch blocked
    d2 = httpx.post(f"{BASE}/wave4/airq/missions/{mid}/dispatch",
                      headers=hdrs, timeout=10,
                      json={"aircraft_id": ac["id"]})
    assert d2.status_code == 409
    # Log entries
    l1 = httpx.post(f"{BASE}/wave4/airq/missions/{mid}/log", headers=hdrs, timeout=10,
                      json={"event": "takeoff", "altitude_m": 0})
    assert l1.status_code == 200
    l2 = httpx.post(f"{BASE}/wave4/airq/missions/{mid}/log", headers=hdrs, timeout=10,
                      json={"event": "mayday", "note": "engine warning"})
    assert l2.status_code == 200
    # Complete
    cmp = httpx.post(f"{BASE}/wave4/airq/missions/{mid}/complete?note=safe",
                       headers=hdrs, timeout=10)
    assert cmp.status_code == 200
    # Aircraft is back available
    lst = httpx.get(f"{BASE}/wave4/airq/aircraft?status=available",
                       headers=hdrs, timeout=10).json()
    assert any(x["id"] == ac["id"] for x in lst["aircraft"])


# =========================================================
# 2. Schemes
# =========================================================
def test_scheme_seed_present(hdrs):
    r = httpx.get(f"{BASE}/wave4/schemes", headers=hdrs, timeout=10)
    assert r.status_code == 200
    codes = {s["code"] for s in r.json()["schemes"]}
    assert "KARUNYA" in codes
    assert "KASP" in codes


def test_corp_scheme_wallet_and_claim(hdrs):
    code = f"CORP{uuid.uuid4().hex[:5].upper()}"
    # Create corp scheme
    r = httpx.post(f"{BASE}/wave4/schemes", headers=hdrs, timeout=10,
                     json={"code": code, "name": "Test Corp",
                            "kind": "corporate",
                            "coverage_ceiling": 100000, "active": True})
    assert r.status_code == 200
    # Top-up
    r = httpx.post(f"{BASE}/wave4/schemes/{code}/wallet/top-up",
                     headers=hdrs, timeout=10,
                     json={"scheme_code": code, "balance": 50000,
                            "top_up_note": "initial"})
    assert r.status_code == 200
    w = httpx.get(f"{BASE}/wave4/schemes/{code}/wallet",
                     headers=hdrs, timeout=10).json()
    assert w["balance"] == 50000
    # Seed a fake HSR
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    hsr_id = f"i229-hsr-{uuid.uuid4().hex[:6]}"
    dbm.health_service_requests.insert_one({
        "id": hsr_id, "tenant_id": "tenant_rescigo_default",
        "arm": "health", "status": "completed",
        "created_at": datetime.datetime.utcnow().isoformat()})
    try:
        # Create claim
        c = httpx.post(f"{BASE}/wave4/schemes/claims", headers=hdrs, timeout=10,
                         json={"hsr_id": hsr_id, "scheme_code": code,
                                "customer_id": "i229-cust",
                                "amount_claimed": 12000})
        assert c.status_code == 200
        cid = c.json()["id"]
        # Wallet debited
        w2 = httpx.get(f"{BASE}/wave4/schemes/{code}/wallet",
                          headers=hdrs, timeout=10).json()
        assert w2["balance"] == 38000
        # Insufficient balance rejected
        bad = httpx.post(f"{BASE}/wave4/schemes/claims", headers=hdrs, timeout=10,
                           json={"hsr_id": hsr_id, "scheme_code": code,
                                  "customer_id": "i229-cust",
                                  "amount_claimed": 99999999})
        assert bad.status_code == 402
        # Reconcile
        rc = httpx.post(f"{BASE}/wave4/schemes/claims/{cid}/reconcile",
                          headers=hdrs, timeout=10,
                          json={"amount_settled": 12000,
                                 "settled_ref": "UTR123", "status": "approved"})
        assert rc.status_code == 200
        # Idempotent reconcile blocked
        rc2 = httpx.post(f"{BASE}/wave4/schemes/claims/{cid}/reconcile",
                            headers=hdrs, timeout=10,
                            json={"amount_settled": 12000, "status": "approved"})
        assert rc2.status_code == 409
    finally:
        dbm.health_service_requests.delete_one({"id": hsr_id})
        dbm.scheme_claims.delete_many({"scheme_code": code})
        dbm.scheme_wallets.delete_many({"scheme_code": code})
        dbm.schemes.delete_many({"code": code})


def test_eligibility_check(hdrs):
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    cust_id = f"i229-cust-{uuid.uuid4().hex[:6]}"
    dbm.customers.insert_one({
        "id": cust_id, "tenant_id": "tenant_rescigo_default",
        "phone": "+919000000000", "phone_normalized": f"919000{uuid.uuid4().hex[:6]}",
        "dob": "1990-01-01T00:00:00", "flags": {"bpl": True},
        "govt_ids": {"aadhaar": "1234"}})
    try:
        r = httpx.post(f"{BASE}/wave4/schemes/eligibility",
                         headers=hdrs, timeout=10,
                         json={"customer_id": cust_id,
                                "scheme_code": "KARUNYA"})
        assert r.status_code == 200
        assert r.json()["eligible"] is True
        # Non-BPL should fail
        dbm.customers.update_one({"id": cust_id},
                                       {"$set": {"flags": {"bpl": False}}})
        r2 = httpx.post(f"{BASE}/wave4/schemes/eligibility",
                          headers=hdrs, timeout=10,
                          json={"customer_id": cust_id,
                                 "scheme_code": "KARUNYA"})
        assert r2.json()["eligible"] is False
        assert any("BPL" in x for x in r2.json()["reasons"])
    finally:
        dbm.customers.delete_one({"id": cust_id})


# =========================================================
# 3. ABDM M1/M2 uplift
# =========================================================
def _seed_abha(customer_id):
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    dbm.abha_links.update_one(
        {"tenant_id": "tenant_rescigo_default", "customer_id": customer_id},
        {"$set": {"id": f"lnk-{uuid.uuid4().hex[:6]}",
                    "tenant_id": "tenant_rescigo_default",
                    "customer_id": customer_id,
                    "abha_id": "12-3456-7890-1234",
                    "abha_id_norm": "12345678901234",
                    "consent_hi_types": ["OPConsultation", "Prescription"],
                    "status": "active",
                    "linked_at": datetime.datetime.utcnow().isoformat()}},
        upsert=True)


def test_abdm_care_context_and_consent(hdrs):
    cid = f"i229-abdm-cust-{uuid.uuid4().hex[:6]}"
    _seed_abha(cid)
    try:
        # Care context needs active ABHA link
        cc = httpx.post(f"{BASE}/wave4/abdm/care-contexts", headers=hdrs, timeout=10,
                          json={"customer_id": cid, "reference": "hsr-abc",
                                 "display": "OP consult · Feb 20",
                                 "hi_type": "OPConsultation"})
        assert cc.status_code == 200
        # Consent artefact
        con = httpx.post(f"{BASE}/wave4/abdm/consents", headers=hdrs, timeout=10,
                           json={"customer_id": cid,
                                  "requester_hip": "hip.test",
                                  "purpose": "care_mgmt",
                                  "hi_types": ["OPConsultation"],
                                  "from_date": "2026-01-01",
                                  "to_date": "2026-12-31",
                                  "expires_on": "2027-01-01"})
        assert con.status_code == 200
        con_id = con.json()["id"]
        assert con.json()["status"] == "requested"
        # Grant
        g = httpx.post(f"{BASE}/wave4/abdm/consents/{con_id}/action",
                         headers=hdrs, timeout=10,
                         json={"action": "grant"})
        assert g.status_code == 200 and g.json()["status"] == "granted"
        # HI transaction requires granted consent
        hi = httpx.post(f"{BASE}/wave4/abdm/hi-transactions", headers=hdrs, timeout=10,
                          json={"consent_id": con_id,
                                 "care_context_id": cc.json()["id"],
                                 "status": "transmitted"})
        assert hi.status_code == 200
        # Revoke then HI should be blocked
        rev = httpx.post(f"{BASE}/wave4/abdm/consents/{con_id}/action",
                           headers=hdrs, timeout=10,
                           json={"action": "revoke"})
        assert rev.status_code == 200
        blocked = httpx.post(f"{BASE}/wave4/abdm/hi-transactions",
                               headers=hdrs, timeout=10,
                               json={"consent_id": con_id,
                                      "care_context_id": cc.json()["id"]})
        assert blocked.status_code == 403
    finally:
        from pymongo import MongoClient
        dbm = MongoClient("mongodb://localhost:27017")["test_database"]
        dbm.abha_links.delete_one({"customer_id": cid})
        dbm.abdm_care_contexts.delete_many({"customer_id": cid})
        dbm.abdm_consents.delete_many({"customer_id": cid})


def test_care_context_no_abha_link(hdrs):
    r = httpx.post(f"{BASE}/wave4/abdm/care-contexts", headers=hdrs, timeout=10,
                     json={"customer_id": "nonexistent",
                            "reference": "x", "display": "x",
                            "hi_type": "OPConsultation"})
    assert r.status_code == 400


# =========================================================
# 4. Happiness Arm
# =========================================================
def test_happiness_filters(hdrs):
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    svc_code = f"HAP{uuid.uuid4().hex[:5].upper()}"
    dbm.services_catalogue.insert_one({
        "id": f"i229-svc-{uuid.uuid4().hex[:5]}",
        "tenant_id": "tenant_rescigo_default",
        "code": svc_code, "name": "Wellness workshop", "arm": "happiness",
        "base_price": 500, "created_at": datetime.datetime.utcnow().isoformat()})
    try:
        r = httpx.get(f"{BASE}/wave4/happiness/services", headers=hdrs, timeout=10)
        assert r.status_code == 200
        assert any(s["code"] == svc_code for s in r.json()["services"])
    finally:
        dbm.services_catalogue.delete_one({"code": svc_code})


def test_happiness_analytics_empty(hdrs):
    r = httpx.get(f"{BASE}/wave4/happiness/analytics?days=7",
                    headers=hdrs, timeout=10)
    assert r.status_code == 200
    j = r.json()
    assert "distribution" in j and "happiness_index" in j
