"""Iter 231 · Wave 4 · Tranche 2 — Gov AirQ + Gov CSR + Partner + Staff-app."""
import os, sys, datetime, uuid, jwt, httpx, pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

API = os.environ.get("BACKEND_URL") or "http://localhost:8001"
BASE = f"{API}/api"
TENANT = "tenant_rescigo_default"
JWT_SECRET = os.environ.get("JWT_SECRET") or "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"


def _admin_token():
    return jwt.encode({
        "sub":"ae261b3a-cbc7-4e5b-aee9-cb953598d3e2","email":"x@x",
        "role":"superadmin","tenant_id":TENANT,"type":"access",
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, JWT_SECRET, algorithm="HS256")


def _seed_gov_user():
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    uid = f"i231-gov-{uuid.uuid4().hex[:6]}"
    dbm.users.insert_one({
        "id": uid, "email": f"{uid}@gov", "role": "govt",
        "tenant_id": TENANT,
        "created_at": datetime.datetime.utcnow().isoformat()})
    tok = jwt.encode({
        "sub": uid, "email": f"{uid}@gov", "role": "govt",
        "tenant_id": TENANT, "type": "access",
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, JWT_SECRET, algorithm="HS256")
    return uid, tok


def _seed_partner(kind, name=None):
    """Create a service_partner + service_partner_user and return token."""
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    pid = f"i231-p-{uuid.uuid4().hex[:6]}"
    uid = f"i231-pu-{uuid.uuid4().hex[:6]}"
    dbm.service_partners.insert_one({
        "id": pid, "tenant_id": TENANT,
        "name": name or f"Test {kind.title()} {uuid.uuid4().hex[:4]}",
        "kind": kind, "category": kind, "is_active": True,
        "created_at": datetime.datetime.utcnow().isoformat()})
    dbm.service_partner_users.insert_one({
        "id": uid, "tenant_id": TENANT, "partner_id": pid,
        "email": f"{uid}@test", "is_active": True, "role": "admin",
        "created_at": datetime.datetime.utcnow().isoformat()})
    tok = jwt.encode({
        "sub": uid, "partner_id": pid, "email": f"{uid}@test",
        "tenant_id": TENANT, "type": "service_partner",
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, JWT_SECRET, algorithm="HS256")
    return pid, uid, tok, dbm


def _seed_staff(role="pilot"):
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    sid = f"i231-st-{uuid.uuid4().hex[:6]}"
    dbm.field_staff.insert_one({
        "id": sid, "tenant_id": TENANT,
        "name": f"Test {role.title()}", "role": role,
        "phone": f"+91700{uuid.uuid4().hex[:7]}",
        "created_at": datetime.datetime.utcnow().isoformat()})
    tok = jwt.encode({
        "sub": sid, "tenant_id": TENANT, "type": "staff",
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, JWT_SECRET, algorithm="HS256")
    return sid, tok, dbm


def _make_mission(admin_hdrs):
    pad = httpx.post(f"{BASE}/wave4/airq/pads", headers=admin_hdrs, timeout=10,
                       json={"name": f"P-{uuid.uuid4().hex[:5]}",
                              "kind": "helipad",
                              "lat": 10.0, "lng": 76.3}).json()
    ac = httpx.post(f"{BASE}/wave4/airq/aircraft", headers=admin_hdrs, timeout=10,
                      json={"call_sign": f"VT-T{uuid.uuid4().hex[:4].upper()}",
                             "kind": "helicopter", "range_km": 500,
                             "home_pad_id": pad["id"]}).json()
    m = httpx.post(f"{BASE}/wave4/airq/missions", headers=admin_hdrs, timeout=10,
                     json={"mission_kind": "patient_evac",
                            "origin_lat": 10.02, "origin_lng": 76.31,
                            "dest_lat": 12.0, "dest_lng": 76.0,
                            "priority": "P0"}).json()
    return pad, ac, m


@pytest.fixture
def admin_hdrs(): return {"Authorization": f"Bearer {_admin_token()}"}


# =========================================================
# 1. /gov/airq/*
# =========================================================
def test_gov_airq_clearances(admin_hdrs):
    _, _, m = _make_mission(admin_hdrs)
    uid, tok = _seed_gov_user()
    gov = {"Authorization": f"Bearer {tok}"}
    try:
        r = httpx.get(f"{BASE}/gov/airq/clearances?days=30", headers=gov, timeout=10)
        assert r.status_code == 200
        # Approve
        a = httpx.post(f"{BASE}/gov/airq/clearances/{m['id']}/action",
                         headers=gov, timeout=10,
                         json={"action": "approve", "reference": "ATC-123"})
        assert a.status_code == 200 and a.json()["status"] == "cleared"
        # 404 unknown mission
        nf = httpx.post(f"{BASE}/gov/airq/clearances/nope/action",
                          headers=gov, timeout=10, json={"action": "reject"})
        assert nf.status_code == 404
    finally:
        from pymongo import MongoClient
        MongoClient("mongodb://localhost:27017")["test_database"].users.delete_one({"id": uid})


def test_gov_airq_registry(admin_hdrs):
    _make_mission(admin_hdrs)
    uid, tok = _seed_gov_user()
    gov = {"Authorization": f"Bearer {tok}"}
    try:
        r = httpx.get(f"{BASE}/gov/airq/registry/aircraft", headers=gov, timeout=10)
        assert r.status_code == 200 and r.json()["count"] >= 1
        r2 = httpx.get(f"{BASE}/gov/airq/registry/crew", headers=gov, timeout=10)
        assert r2.status_code == 200
        r3 = httpx.get(f"{BASE}/gov/airq/pad-compliance", headers=gov, timeout=10)
        assert r3.status_code == 200
        assert "pads" in r3.json() and "pending_approvals" in r3.json()
    finally:
        from pymongo import MongoClient
        MongoClient("mongodb://localhost:27017")["test_database"].users.delete_one({"id": uid})


def test_gov_airq_incidents_lifecycle():
    uid, tok = _seed_gov_user()
    gov = {"Authorization": f"Bearer {tok}"}
    try:
        c = httpx.post(f"{BASE}/gov/airq/incidents", headers=gov, timeout=10,
                         json={"severity": "medium",
                                "summary": "Low battery on drone",
                                "reported_by": "ATC-Kochi"})
        assert c.status_code == 200
        iid = c.json()["id"]
        lst = httpx.get(f"{BASE}/gov/airq/incidents?severity=medium",
                          headers=gov, timeout=10).json()
        assert any(x["id"] == iid for x in lst["incidents"])
        cl = httpx.post(f"{BASE}/gov/airq/incidents/{iid}/close?note=investigated",
                          headers=gov, timeout=10)
        assert cl.status_code == 200
        # Second close blocked
        cl2 = httpx.post(f"{BASE}/gov/airq/incidents/{iid}/close",
                            headers=gov, timeout=10)
        assert cl2.status_code == 404
    finally:
        from pymongo import MongoClient
        MongoClient("mongodb://localhost:27017")["test_database"].users.delete_one({"id": uid})


# =========================================================
# 2. /gov/csr/*
# =========================================================
def test_gov_csr_fund_allocate_impact(admin_hdrs):
    _, _, m = _make_mission(admin_hdrs)
    uid, tok = _seed_gov_user()
    gov = {"Authorization": f"Bearer {tok}"}
    code = f"CSR{uuid.uuid4().hex[:5].upper()}"
    try:
        # Create fund + initial balance
        c = httpx.post(f"{BASE}/gov/csr/funds", headers=gov, timeout=10,
                         json={"fund_code": code, "sponsor": "Test Corp",
                                "initial_balance": 100000})
        assert c.status_code == 200
        # Top up
        t = httpx.post(f"{BASE}/gov/csr/funds/{code}/top-up",
                         headers=gov, timeout=10,
                         json={"amount": 50000, "ref": "UTR-1"})
        assert t.status_code == 200
        # Allocate to mission
        a = httpx.post(f"{BASE}/gov/csr/funds/{code}/allocate",
                         headers=gov, timeout=10,
                         json={"mission_id": m["id"], "amount": 25000})
        assert a.status_code == 200 and a.json()["new_balance"] == 125000
        # Insufficient blocked
        bad = httpx.post(f"{BASE}/gov/csr/funds/{code}/allocate",
                           headers=gov, timeout=10,
                           json={"mission_id": m["id"], "amount": 99999999})
        assert bad.status_code == 402
        # Impact aggregates
        imp = httpx.get(f"{BASE}/gov/csr/impact?fund_code={code}",
                          headers=gov, timeout=10).json()
        assert imp["missions"] >= 1
        assert imp["total_allocated"] == 25000
        # Beneficiaries
        b = httpx.get(f"{BASE}/gov/csr/beneficiaries?fund_code={code}",
                        headers=gov, timeout=10).json()
        assert b["count"] >= 1
        # Duplicate code blocked
        dup = httpx.post(f"{BASE}/gov/csr/funds", headers=gov, timeout=10,
                           json={"fund_code": code, "sponsor": "X"})
        assert dup.status_code == 409
    finally:
        from pymongo import MongoClient
        dbm = MongoClient("mongodb://localhost:27017")["test_database"]
        dbm.users.delete_one({"id": uid})
        dbm.csr_funds.delete_many({"fund_code": code})
        dbm.csr_ledger.delete_many({"fund_code": code})


def test_gov_csr_stories_and_report():
    uid, tok = _seed_gov_user()
    gov = {"Authorization": f"Bearer {tok}"}
    try:
        s = httpx.post(f"{BASE}/gov/csr/stories", headers=gov, timeout=10,
                         json={"title": "Life saved via AirQ",
                                "body_md": "# Story\nFoo bar."})
        assert s.status_code == 200
        lst = httpx.get(f"{BASE}/gov/csr/stories", headers=gov, timeout=10).json()
        assert any(x["id"] == s.json()["id"] for x in lst["stories"])
        r = httpx.get(f"{BASE}/gov/csr/reports/compliance-stub?kind=CSR-2",
                        headers=gov, timeout=10)
        assert r.status_code == 200 and "template" in r.json()
    finally:
        from pymongo import MongoClient
        MongoClient("mongodb://localhost:27017")["test_database"].users.delete_one({"id": uid})


# =========================================================
# 3. Partner surfaces
# =========================================================
def test_hospital_partner_flow(admin_hdrs):
    pad, ac, m = _make_mission(admin_hdrs)
    pid, uid, tok, dbm = _seed_partner("hospital")
    p_hdrs = {"Authorization": f"Bearer {tok}"}
    # Bind this mission's receiving hospital
    dbm.airq_missions.update_one({"id": m["id"]},
        {"$set": {"receiving_hospital_id": pid}})
    try:
        # Admissions list
        r = httpx.get(f"{BASE}/partner/wave4/hospital/admissions",
                        headers=p_hdrs, timeout=10)
        assert r.status_code == 200 and r.json()["count"] >= 1
        # Accept admission
        a = httpx.post(f"{BASE}/partner/wave4/hospital/admissions/{m['id']}/action",
                         headers=p_hdrs, timeout=10,
                         json={"action": "accept"})
        assert a.status_code == 200 and a.json()["status"] == "accepted"
        # Bed board
        bb = httpx.post(f"{BASE}/partner/wave4/hospital/bed-board",
                          headers=p_hdrs, timeout=10,
                          json={"icu_total": 20, "icu_free": 3,
                                 "er_total": 10, "er_free": 4})
        assert bb.status_code == 200
        got = httpx.get(f"{BASE}/partner/wave4/hospital/bed-board",
                          headers=p_hdrs, timeout=10).json()
        assert got["icu_free"] == 3
        # Helipad status
        hps = httpx.get(f"{BASE}/partner/wave4/hospital/helipad-status",
                          headers=p_hdrs, timeout=10)
        assert hps.status_code == 200
        # Wrong-kind partner rejected
        _, _, wrong_tok, _ = _seed_partner("builder")
        wrong = httpx.get(f"{BASE}/partner/wave4/hospital/admissions",
                            headers={"Authorization": f"Bearer {wrong_tok}"},
                            timeout=10)
        assert wrong.status_code == 403
    finally:
        dbm.service_partner_users.delete_many({"partner_id": pid})
        dbm.service_partners.delete_many({"id": pid})
        dbm.hospital_bed_board.delete_many({"partner_id": pid})


def test_builder_partner_flow(admin_hdrs):
    pid, uid, tok, dbm = _seed_partner("builder")
    p_hdrs = {"Authorization": f"Bearer {tok}"}
    try:
        # Submit pad
        s = httpx.post(f"{BASE}/partner/wave4/builder/pads/submit",
                         headers=p_hdrs, timeout=10,
                         json={"name": "Tower rooftop", "kind": "hospital_helipad",
                                "lat": 10.0, "lng": 76.3,
                                "district": "Ernakulam"})
        assert s.status_code == 200
        # List pads + approvals
        lst = httpx.get(f"{BASE}/partner/wave4/builder/pads",
                          headers=p_hdrs, timeout=10).json()
        assert lst["approvals_count"] >= 1
        # MoU
        mou = httpx.post(f"{BASE}/partner/wave4/builder/mou",
                           headers=p_hdrs, timeout=10,
                           json={"title": "Exclusivity", "doc_url": "https://x/mou.pdf",
                                  "exclusivity": True})
        assert mou.status_code == 200
        lst_mou = httpx.get(f"{BASE}/partner/wave4/builder/mou",
                              headers=p_hdrs, timeout=10).json()
        assert lst_mou["count"] >= 1
        # Revenue (no pads yet materialised → 0 landings)
        rev = httpx.get(f"{BASE}/partner/wave4/builder/revenue",
                          headers=p_hdrs, timeout=10).json()
        assert "revenue" in rev
        # Maintenance
        # First seed an actual pad linked to this builder
        pad_id = f"pad-{uuid.uuid4().hex[:6]}"
        dbm.airq_pads.insert_one({
            "id": pad_id, "tenant_id": TENANT, "name": "Live pad",
            "kind": "helipad", "lat": 10, "lng": 76,
            "builder_partner_id": pid,
            "created_at": datetime.datetime.utcnow().isoformat()})
        try:
            mnt = httpx.post(f"{BASE}/partner/wave4/builder/maintenance",
                               headers=p_hdrs, timeout=10,
                               json={"pad_id": pad_id,
                                      "checklist": {"night_lighting": True},
                                      "all_clear": True})
            assert mnt.status_code == 200
            # Unknown pad rejected
            bad = httpx.post(f"{BASE}/partner/wave4/builder/maintenance",
                               headers=p_hdrs, timeout=10,
                               json={"pad_id": "nope", "checklist": {}})
            assert bad.status_code == 404
        finally:
            dbm.airq_pads.delete_one({"id": pad_id})
    finally:
        dbm.service_partner_users.delete_many({"partner_id": pid})
        dbm.service_partners.delete_many({"id": pid})
        dbm.builder_mou.delete_many({"partner_id": pid})
        dbm.builder_maintenance.delete_many({"partner_id": pid})
        dbm.helipad_approvals.delete_many({"proposed_pad.builder_partner_id": pid})


def test_insurance_partner_flow(admin_hdrs):
    sponsor_name = f"InsCo-{uuid.uuid4().hex[:5]}"
    pid, uid, tok, dbm = _seed_partner("insurance", name=sponsor_name)
    p_hdrs = {"Authorization": f"Bearer {tok}"}
    try:
        # Create policy
        pol = httpx.post(f"{BASE}/partner/wave4/insurance/policies",
                           headers=p_hdrs, timeout=10,
                           json={"policy_no": "POL-1", "holder_name": "Ram",
                                  "coverage_ceiling": 500000})
        assert pol.status_code == 200
        # Duplicate blocked
        dup = httpx.post(f"{BASE}/partner/wave4/insurance/policies",
                           headers=p_hdrs, timeout=10,
                           json={"policy_no": "POL-1", "holder_name": "X",
                                  "coverage_ceiling": 1})
        assert dup.status_code == 409
        # List
        lst = httpx.get(f"{BASE}/partner/wave4/insurance/policies",
                          headers=p_hdrs, timeout=10).json()
        assert lst["count"] == 1
        # No schemes yet → empty claim queue
        cq = httpx.get(f"{BASE}/partner/wave4/insurance/claims",
                         headers=p_hdrs, timeout=10).json()
        assert cq["count"] == 0
        # Fraud flags empty when no schemes
        ff = httpx.get(f"{BASE}/partner/wave4/insurance/fraud-flags",
                         headers=p_hdrs, timeout=10).json()
        assert ff["count"] == 0
    finally:
        dbm.service_partner_users.delete_many({"partner_id": pid})
        dbm.service_partners.delete_many({"id": pid})
        dbm.insurance_policies.delete_many({"partner_id": pid})


# =========================================================
# 4. /staff-app/airq/*
# =========================================================
def test_staff_airq_full_flow(admin_hdrs):
    _, _, m = _make_mission(admin_hdrs)
    sid, tok, dbm = _seed_staff("pilot")
    st = {"Authorization": f"Bearer {tok}"}
    # Non-aviation staff rejected
    other_sid, other_tok, _ = _seed_staff("delivery_boy")
    try:
        r = httpx.get(f"{BASE}/staff-app/airq/me", headers=st, timeout=10)
        assert r.status_code == 200 and r.json()["role"] == "pilot"
        # No tasks yet
        t = httpx.get(f"{BASE}/staff-app/airq/tasks", headers=st, timeout=10).json()
        assert t["count"] == 0
        # Assign this pilot to the mission via office_staff crew endpoint (Tranche 1)
        # We need to mock office_staff since crew uses office_staff, not field_staff
        # Simpler: directly patch the mission to include this crew member.
        dbm.airq_missions.update_one({"id": m["id"]},
            {"$set": {"crew_assigned": [{"id": sid, "name": "Test Pilot",
                                                 "role": "pilot"}]}})
        # Tasks now visible
        t2 = httpx.get(f"{BASE}/staff-app/airq/tasks", headers=st, timeout=10).json()
        assert t2["count"] == 1
        # Preflight
        pf = httpx.post(f"{BASE}/staff-app/airq/missions/{m['id']}/preflight",
                          headers=st, timeout=10,
                          json={"fuel_ok": True, "engine_check_ok": True,
                                 "weather_ok": True, "weight_balance_ok": True,
                                 "medical_kit_ok": True, "comms_ok": True,
                                 "dgca_permit_verified": True})
        assert pf.status_code == 200 and pf.json()["all_pass"] is True
        # ePCR append
        e = httpx.post(f"{BASE}/staff-app/airq/missions/{m['id']}/epcr",
                         headers=st, timeout=10,
                         json={"vitals": {"hr": 88, "spo2": 92},
                                "interventions": ["O2 4L/min"]})
        assert e.status_code == 200
        # ePCR view
        ev = httpx.get(f"{BASE}/staff-app/airq/missions/{m['id']}/epcr",
                         headers=st, timeout=10).json()
        assert len(ev["epcr"]) == 1
        # Mission not assigned → 404
        bad = httpx.post(f"{BASE}/staff-app/airq/missions/nope/preflight",
                           headers=st, timeout=10,
                           json={"fuel_ok": True, "engine_check_ok": True,
                                  "weather_ok": True, "weight_balance_ok": True,
                                  "medical_kit_ok": True, "comms_ok": True,
                                  "dgca_permit_verified": True})
        assert bad.status_code == 404
        # Duty
        dt = httpx.get(f"{BASE}/staff-app/airq/duty", headers=st, timeout=10)
        assert dt.status_code == 200 and "weekly_flight_hours" in dt.json()
        # Non-aviation blocked
        oth = httpx.get(f"{BASE}/staff-app/airq/tasks",
                          headers={"Authorization": f"Bearer {other_tok}"},
                          timeout=10)
        assert oth.status_code == 403
    finally:
        dbm.field_staff.delete_many({"id": {"$in": [sid, other_sid]}})
