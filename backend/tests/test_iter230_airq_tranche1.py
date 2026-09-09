"""Iter 230 · Wave 4 · AirQ Tranche 1 — Cases · Crew · Compliance ·
Escalation · Pad-approvals · Super-Admin KPIs."""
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


def _create_mission(hdrs):
    """Helper — creates pad + aircraft + mission, returns (pad, ac, mission)."""
    pad = httpx.post(f"{BASE}/wave4/airq/pads", headers=hdrs, timeout=10,
                       json={"name": f"P-{uuid.uuid4().hex[:5]}",
                              "kind": "helipad",
                              "lat": 10.0, "lng": 76.3,
                              "district": "Ernakulam", "lsgd": "Kalamassery",
                              "ownership": "public"}).json()
    ac = httpx.post(f"{BASE}/wave4/airq/aircraft", headers=hdrs, timeout=10,
                      json={"call_sign": f"VT-T{uuid.uuid4().hex[:4].upper()}",
                             "kind": "helicopter", "range_km": 500,
                             "home_pad_id": pad["id"],
                             "category": "air_ambulance",
                             "manufacturer": "Bell",
                             "model": "407 GXi"}).json()
    m = httpx.post(f"{BASE}/wave4/airq/missions", headers=hdrs, timeout=10,
                     json={"mission_kind": "patient_evac",
                            "origin_lat": 10.02, "origin_lng": 76.31,
                            "dest_lat": 12.0, "dest_lng": 76.0,
                            "priority": "P0"}).json()
    return pad, ac, m


# =========================================================
# Data-model uplift on pads + aircraft
# =========================================================
def test_pad_uplift_fields(hdrs):
    r = httpx.post(f"{BASE}/wave4/airq/pads", headers=hdrs, timeout=10,
                     json={"name": "Hybrid pad", "kind": "hybrid",
                            "lat": 10.5, "lng": 76.2,
                            "district": "Thrissur", "lsgd": "Chalakudy",
                            "ward": "Ward-12", "helipad_id": "HP-CKY-001",
                            "ownership": "builder",
                            "licence_no": "DGCA/HP/2026/0012",
                            "surface": "asphalt", "csr_public_use": True})
    assert r.status_code == 200
    j = r.json()
    for k in ["district", "lsgd", "ward", "helipad_id", "ownership",
                "licence_no", "csr_public_use"]:
        assert j.get(k) is not None or j.get(k) is False or j.get(k) is True, f"missing {k}"


def test_aircraft_taxonomy_fields(hdrs):
    cs = f"VT-CG{uuid.uuid4().hex[:4].upper()}"
    r = httpx.post(f"{BASE}/wave4/airq/aircraft", headers=hdrs, timeout=10,
                     json={"call_sign": cs, "kind": "helicopter",
                            "category": "air_ambulance",
                            "sub_category": "twin-engine turbine",
                            "ambulance_type": "Level C",
                            "manufacturer": "Airbus",
                            "model": "H145"})
    assert r.status_code == 200
    j = r.json()
    assert j["category"] == "air_ambulance"
    assert j["ambulance_type"] == "Level C"


# =========================================================
# Cases
# =========================================================
def test_case_update_and_list(hdrs):
    _, _, m = _create_mission(hdrs)
    mid = m["id"]
    r = httpx.patch(f"{BASE}/wave4/airq/missions/{mid}/case",
                       headers=hdrs, timeout=10,
                       json={"case_status": "triaged",
                              "patient_name": "Test Patient",
                              "patient_phone": "+919000000000",
                              "diagnosis_summary": "Cardiac arrest",
                              "insurance_ref": "POL-0001"})
    assert r.status_code == 200
    # Empty patch rejected
    bad = httpx.patch(f"{BASE}/wave4/airq/missions/{mid}/case",
                         headers=hdrs, timeout=10, json={})
    assert bad.status_code == 400
    # 404 on unknown
    nf = httpx.patch(f"{BASE}/wave4/airq/missions/nope/case",
                        headers=hdrs, timeout=10,
                        json={"case_status": "triaged"})
    assert nf.status_code == 404
    # Filtered list
    lst = httpx.get(f"{BASE}/wave4/airq/cases?status=triaged",
                      headers=hdrs, timeout=10).json()
    assert any(c["id"] == mid for c in lst["cases"])


# =========================================================
# Crew
# =========================================================
def _seed_crew(role="pilot"):
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    sid = f"i230-crew-{uuid.uuid4().hex[:6]}"
    dbm.office_staff.insert_one({
        "id": sid, "tenant_id": "tenant_rescigo_default",
        "name": f"Test {role.title()}", "role": role,
        "phone": f"+91900{uuid.uuid4().hex[:7]}",
        "created_at": datetime.datetime.utcnow().isoformat()})
    return sid


def test_crew_list_and_assign(hdrs):
    p_id = _seed_crew("pilot")
    m_id = _seed_crew("paramedic")
    try:
        r = httpx.get(f"{BASE}/wave4/airq/crew", headers=hdrs, timeout=10)
        assert r.status_code == 200
        ids = {c["id"] for c in r.json()["crew"]}
        assert p_id in ids and m_id in ids
        # Filter by role
        p_only = httpx.get(f"{BASE}/wave4/airq/crew?role=pilot",
                              headers=hdrs, timeout=10).json()
        assert all(c["role"] == "pilot" for c in p_only["crew"])
        # Bad role rejected
        bad = httpx.get(f"{BASE}/wave4/airq/crew?role=janitor",
                          headers=hdrs, timeout=10)
        assert bad.status_code == 400
        # Assign to mission
        _, _, mis = _create_mission(hdrs)
        a = httpx.post(f"{BASE}/wave4/airq/missions/{mis['id']}/crew",
                         headers=hdrs, timeout=10,
                         json={"crew_ids": [p_id, m_id],
                                "pilot_in_command": p_id})
        assert a.status_code == 200
        assert len(a.json()["crew"]) == 2
        # Non-aviation staff rejected
        bad2 = httpx.post(f"{BASE}/wave4/airq/missions/{mis['id']}/crew",
                            headers=hdrs, timeout=10,
                            json={"crew_ids": ["nonexistent-id"]})
        assert bad2.status_code == 400
    finally:
        from pymongo import MongoClient
        dbm = MongoClient("mongodb://localhost:27017")["test_database"]
        dbm.office_staff.delete_many({"id": {"$in": [p_id, m_id]}})


# =========================================================
# Compliance
# =========================================================
def test_compliance_docs_lifecycle(hdrs):
    # Create doc
    r = httpx.post(f"{BASE}/wave4/airq/compliance/docs", headers=hdrs, timeout=10,
                     json={"doc_kind": "dgca_permit",
                            "subject_kind": "aircraft",
                            "subject_id": "test-ac-id",
                            "doc_ref": "DGCA/PMT/0001",
                            "issued_on": "2026-01-01",
                            "expires_on": "2026-12-31"})
    assert r.status_code == 200
    did = r.json()["id"]
    # List
    lst = httpx.get(f"{BASE}/wave4/airq/compliance/docs?subject_kind=aircraft&subject_id=test-ac-id",
                      headers=hdrs, timeout=10).json()
    assert any(d["id"] == did for d in lst["docs"])
    # Expiring filter — should include 2026-12-31 within 400-day window
    exp = httpx.get(f"{BASE}/wave4/airq/compliance/docs?expiring_within_days=400",
                      headers=hdrs, timeout=10).json()
    assert any(d["id"] == did for d in exp["docs"])
    # Expiring 1-day should exclude it (assuming test runs before Dec 30 2026 UTC)
    # We just check the filter doesn't crash; not asserting content.
    _ = httpx.get(f"{BASE}/wave4/airq/compliance/docs?expiring_within_days=1",
                    headers=hdrs, timeout=10)
    # Archive
    d = httpx.delete(f"{BASE}/wave4/airq/compliance/docs/{did}",
                       headers=hdrs, timeout=10)
    assert d.status_code == 200
    # Archived docs are excluded from active list
    after = httpx.get(f"{BASE}/wave4/airq/compliance/docs?subject_id=test-ac-id",
                        headers=hdrs, timeout=10).json()
    assert not any(x["id"] == did for x in after["docs"])
    # 404 on nonexistent
    nf = httpx.delete(f"{BASE}/wave4/airq/compliance/docs/nope",
                        headers=hdrs, timeout=10)
    assert nf.status_code == 404


# =========================================================
# Escalation engine
# =========================================================
def test_escalation_proposes_alternates(hdrs):
    _, _, m = _create_mission(hdrs)
    # Seed one extra aircraft at same base
    cs = f"VT-ALT{uuid.uuid4().hex[:3].upper()}"
    httpx.post(f"{BASE}/wave4/airq/aircraft", headers=hdrs, timeout=10,
                 json={"call_sign": cs, "kind": "helicopter",
                        "range_km": 500})
    # Escalate for weather
    r = httpx.post(f"{BASE}/wave4/airq/missions/{m['id']}/escalate",
                     headers=hdrs, timeout=10,
                     json={"reason": "weather"})
    assert r.status_code == 200
    esc = r.json()
    assert "alt_aircraft" in esc["proposed"]
    assert "alt_pads" in esc["proposed"]
    assert len(esc["proposed"]["alt_aircraft"]) >= 1
    # Escalate for hospital_full → includes alt_hospitals key
    r2 = httpx.post(f"{BASE}/wave4/airq/missions/{m['id']}/escalate",
                      headers=hdrs, timeout=10,
                      json={"reason": "hospital_full"})
    assert r2.status_code == 200
    assert "alt_hospitals" in r2.json()["proposed"]


# =========================================================
# Pad approvals
# =========================================================
def test_pad_approval_flow(hdrs):
    submit = httpx.post(f"{BASE}/wave4/airq/pad-approvals",
                         headers=hdrs, timeout=10,
                         json={"proposed_pad": {
                             "name": "Sky Towers roof",
                             "kind": "hospital_helipad",
                             "lat": 10.5, "lng": 76.2,
                             "ownership": "builder",
                             "district": "Kochi"}})
    assert submit.status_code == 200
    aid = submit.json()["id"]
    # List
    lst = httpx.get(f"{BASE}/wave4/airq/pad-approvals?status=submitted",
                      headers=hdrs, timeout=10).json()
    assert any(a["id"] == aid for a in lst["approvals"])
    # Approve → materialises into pads
    a = httpx.post(f"{BASE}/wave4/airq/pad-approvals/{aid}/action",
                     headers=hdrs, timeout=10,
                     json={"action": "approve", "note": "Site inspected"})
    assert a.status_code == 200
    assert a.json()["status"] == "approved"
    # Second action blocked
    b = httpx.post(f"{BASE}/wave4/airq/pad-approvals/{aid}/action",
                     headers=hdrs, timeout=10,
                     json={"action": "reject"})
    assert b.status_code == 409
    # Pad now exists
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    row = dbm.helipad_approvals.find_one({"id": aid})
    assert row.get("created_pad_id")
    assert dbm.airq_pads.find_one({"id": row["created_pad_id"]}) is not None


def test_pad_approval_reject(hdrs):
    s = httpx.post(f"{BASE}/wave4/airq/pad-approvals", headers=hdrs, timeout=10,
                     json={"proposed_pad": {"name": "Bad site",
                                                "kind": "helipad",
                                                "lat": 10, "lng": 76}}).json()
    r = httpx.post(f"{BASE}/wave4/airq/pad-approvals/{s['id']}/action",
                     headers=hdrs, timeout=10,
                     json={"action": "reject", "note": "Too close to airport"})
    assert r.status_code == 200 and r.json()["status"] == "rejected"


# =========================================================
# Super-Admin KPIs
# =========================================================
def test_superadmin_kpis(hdrs):
    # Ensure at least one mission in window
    _create_mission(hdrs)
    r = httpx.get(f"{BASE}/wave4/airq/superadmin/kpis?days=30",
                    headers=hdrs, timeout=10)
    assert r.status_code == 200
    j = r.json()
    for k in ["missions_total", "missions_completed",
               "missions_by_status", "missions_by_kind",
               "aircraft_total", "aircraft_in_flight",
               "pending_pad_approvals",
               "compliance_docs_expiring_30d"]:
        assert k in j


def test_superadmin_heatmap(hdrs):
    _create_mission(hdrs)
    r = httpx.get(f"{BASE}/wave4/airq/superadmin/heatmap?days=30",
                    headers=hdrs, timeout=10)
    assert r.status_code == 200
    j = r.json()
    assert "points" in j and j["count"] >= 1
    assert all("lat" in p and "lng" in p and "weight" in p for p in j["points"])


def test_superadmin_reject_manager():
    """Non-superadmin/admin cannot hit KPI endpoint."""
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    uid = f"i230-mgr-{uuid.uuid4().hex[:6]}"
    dbm.users.insert_one({
        "id": uid, "email": f"{uid}@test", "role": "manager",
        "tenant_id": "tenant_rescigo_default",
        "created_at": datetime.datetime.utcnow().isoformat()})
    try:
        secret = os.environ.get("JWT_SECRET") or "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"
        tok = jwt.encode({
            "sub": uid, "email": f"{uid}@test", "role": "manager",
            "tenant_id": "tenant_rescigo_default", "type": "access",
            "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
        }, secret, algorithm="HS256")
        r = httpx.get(f"{BASE}/wave4/airq/superadmin/kpis",
                        headers={"Authorization": f"Bearer {tok}"}, timeout=10)
        assert r.status_code == 403
    finally:
        dbm.users.delete_one({"id": uid})
