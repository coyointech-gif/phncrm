"""Iter 236 · Pad-operator self-service portal.
Profile · Settings · On/Off pad · Incoming dispatches · Staff · Revenue.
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


@pytest.fixture
def op(hdrs):
    """Creates a fresh helipad + pad_operator account, yields
    {token, headers, pad_id, account_id, email, password}."""
    pad_r = httpx.post(f"{BASE}/wave4/airq/pads", headers=hdrs, timeout=10,
        json={"name": f"IterPad-{uuid.uuid4().hex[:5]}",
                "kind": "helipad", "lat": 10.0, "lng": 76.0}).json()
    email = f"opr-{uuid.uuid4().hex[:6]}@test"
    pwd   = "OperPw!123"
    acc_r = httpx.post(f"{BASE}/wave4/airq/accounts", headers=hdrs, timeout=10,
        json={"email": email, "password": pwd, "name": "Op User",
                "subtype": "pad_operator", "pad_id": pad_r["id"]})
    assert acc_r.status_code == 200, acc_r.text
    lg = httpx.post(f"{BASE}/airq-auth/login", timeout=10,
                      json={"email": email, "password": pwd}).json()
    tok = lg["access_token"]
    yield {"token": tok, "headers": {"Authorization": f"Bearer {tok}"},
            "pad_id": pad_r["id"], "account_id": acc_r.json()["id"],
            "email": email, "password": pwd}
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    dbm.airq_accounts.delete_many({"email": email})
    dbm.airq_pads.delete_many({"id": pad_r["id"]})
    dbm.airq_pad_staff.delete_many({"pad_id": pad_r["id"]})
    dbm.airq_missions.delete_many({"dest_pad_id": pad_r["id"]})


# =========================================================
# Profile
# =========================================================
def test_pad_profile_get_and_update(op):
    r = httpx.get(f"{BASE}/airq-auth/pad/profile", headers=op["headers"],
                    timeout=10)
    assert r.status_code == 200
    j = r.json()
    assert j["account"]["email"] == op["email"]
    assert j["pad"]["id"] == op["pad_id"]

    u = httpx.patch(f"{BASE}/airq-auth/pad/profile", headers=op["headers"],
                      timeout=10,
        json={"name": "Op New Name", "phone": "+919111100000",
                "contact_phone": "+914712222", "address": "Kochi HQ"})
    assert u.status_code == 200
    j2 = u.json()
    assert "name" in j2["account_fields"]
    assert "contact_phone" in j2["pad_fields"]

    # Verify
    r2 = httpx.get(f"{BASE}/airq-auth/pad/profile", headers=op["headers"],
                     timeout=10).json()
    assert r2["account"]["name"] == "Op New Name"
    assert r2["pad"]["address"] == "Kochi HQ"


def test_pad_profile_empty_update_400(op):
    r = httpx.patch(f"{BASE}/airq-auth/pad/profile", headers=op["headers"],
                      timeout=10, json={})
    assert r.status_code == 400


# =========================================================
# Settings + password change
# =========================================================
def test_pad_settings_prefs_and_password(op):
    # Toggle a pref
    p = httpx.patch(f"{BASE}/airq-auth/pad/settings", headers=op["headers"],
                      timeout=10,
        json={"notify_dispatch_sms": True})
    assert p.status_code == 200
    assert p.json()["prefs"]["notify_dispatch_sms"] is True
    # Wrong current password
    bad = httpx.patch(f"{BASE}/airq-auth/pad/settings", headers=op["headers"],
                        timeout=10,
        json={"current_password": "wrong", "new_password": "NewPw!123"})
    assert bad.status_code == 401
    # Correct current password
    ok = httpx.patch(f"{BASE}/airq-auth/pad/settings", headers=op["headers"],
                       timeout=10,
        json={"current_password": op["password"], "new_password": "NewPw!123"})
    assert ok.status_code == 200 and ok.json()["password_changed"]
    # New password works, old fails
    lg = httpx.post(f"{BASE}/airq-auth/login", timeout=10,
        json={"email": op["email"], "password": "NewPw!123"})
    assert lg.status_code == 200
    old = httpx.post(f"{BASE}/airq-auth/login", timeout=10,
        json={"email": op["email"], "password": op["password"]})
    assert old.status_code == 401


# =========================================================
# Pad on/off
# =========================================================
def test_pad_status_off_requires_reason_then_toggles(op):
    # off without reason rejected
    bad = httpx.patch(f"{BASE}/airq-auth/pad/status", headers=op["headers"],
                        timeout=10, json={"status": "off"})
    assert bad.status_code == 400
    # off with reason + off_until
    ok = httpx.patch(f"{BASE}/airq-auth/pad/status", headers=op["headers"],
                       timeout=10,
        json={"status": "off", "off_reason": "Runway maintenance",
                "off_until": "2026-03-15"})
    assert ok.status_code == 200
    g = httpx.get(f"{BASE}/airq-auth/pad/status", headers=op["headers"],
                    timeout=10).json()
    assert g["status"] == "off"
    assert g["off_reason"] == "Runway maintenance"
    assert g["off_until"] == "2026-03-15"
    assert len(g["history"]) >= 1
    # Back on
    on = httpx.patch(f"{BASE}/airq-auth/pad/status", headers=op["headers"],
                       timeout=10, json={"status": "on"})
    assert on.status_code == 200
    g2 = httpx.get(f"{BASE}/airq-auth/pad/status", headers=op["headers"],
                     timeout=10).json()
    assert g2["status"] == "on"
    assert g2["off_reason"] is None
    assert len(g2["history"]) >= 2


# =========================================================
# Incoming dispatches
# =========================================================
def test_pad_dispatches_shape(op, hdrs):
    # Seed 1 arrival mission dest → pad, and 1 departure origin → pad
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    now = datetime.datetime.utcnow().isoformat()
    m1 = {"id": f"m1-{uuid.uuid4().hex[:6]}",
           "tenant_id": TENANT,
           "mission_no": f"AQ-{uuid.uuid4().hex[:6]}",
           "mission_kind": "patient_evac", "status": "completed",
           "priority": "P0",
           "dest_pad_id": op["pad_id"], "origin_pad_id": None,
           "origin_lat": 8.5, "origin_lng": 76.9,
           "dest_lat": 10.0, "dest_lng": 76.0,
           "aircraft_call_sign": "VT-RSG1",
           "patient_name": "Jane Doe", "patient_phone": "9000000001",
           "diagnosis_summary": "Cardiac emergency",
           "receiving_hospital_name": "KIMS",
           "created_at": now, "completed_at": now}
    m2 = {"id": f"m2-{uuid.uuid4().hex[:6]}",
           "tenant_id": TENANT,
           "mission_no": f"AQ-{uuid.uuid4().hex[:6]}",
           "mission_kind": "blood_delivery", "status": "dispatched",
           "priority": "P1",
           "origin_pad_id": op["pad_id"], "dest_pad_id": None,
           "origin_lat": 10.0, "origin_lng": 76.0,
           "dest_lat": 9.9, "dest_lng": 76.3,
           "notes": "3 units O-negative",
           "created_at": now}
    dbm.airq_missions.insert_many([m1, m2])
    try:
        r = httpx.get(f"{BASE}/airq-auth/pad/dispatches?days=30",
                        headers=op["headers"], timeout=10)
        assert r.status_code == 200
        d = r.json()["dispatches"]
        assert len(d) == 2
        arr = [x for x in d if x["direction"] == "arrival"][0]
        dep = [x for x in d if x["direction"] == "departure"][0]
        assert arr["payload_kind"] == "passenger"
        assert arr["patient"]["name"] == "Jane Doe"
        assert arr["patient"]["receiving_hospital"] == "KIMS"
        assert dep["payload_kind"] == "cargo"
        assert dep["item"]["kind"] == "blood_delivery"
    finally:
        dbm.airq_missions.delete_many({"id": {"$in": [m1["id"], m2["id"]]}})


# =========================================================
# Staff CRUD
# =========================================================
def test_pad_staff_crud(op):
    # Empty list
    lst = httpx.get(f"{BASE}/airq-auth/pad/staff", headers=op["headers"],
                      timeout=10).json()
    assert lst["count"] == 0
    # Create
    email = f"staff-{uuid.uuid4().hex[:6]}@test"
    c = httpx.post(f"{BASE}/airq-auth/pad/staff", headers=op["headers"],
                     timeout=10,
        json={"name": "Rahul", "email": email, "password": "StaffPw!1",
                "phone": "+919000000010", "role": "manager"})
    assert c.status_code == 200
    sid = c.json()["id"]
    # Short password rejected
    bad = httpx.post(f"{BASE}/airq-auth/pad/staff", headers=op["headers"],
                       timeout=10,
        json={"name": "Short", "email": f"s2-{uuid.uuid4().hex[:5]}@x",
                "password": "123"})
    assert bad.status_code == 422
    # Duplicate email rejected
    dup = httpx.post(f"{BASE}/airq-auth/pad/staff", headers=op["headers"],
                       timeout=10,
        json={"name": "Dup", "email": email, "password": "StaffPw!1"})
    assert dup.status_code == 409
    # List
    lst2 = httpx.get(f"{BASE}/airq-auth/pad/staff", headers=op["headers"],
                       timeout=10).json()
    assert lst2["count"] == 1 and lst2["staff"][0]["role"] == "manager"
    # Update
    u = httpx.patch(f"{BASE}/airq-auth/pad/staff/{sid}",
                      headers=op["headers"], timeout=10,
        json={"role": "staff", "is_active": False})
    assert u.status_code == 200
    # Delete
    d = httpx.delete(f"{BASE}/airq-auth/pad/staff/{sid}",
                       headers=op["headers"], timeout=10)
    assert d.status_code == 200
    # 404 on second delete
    d2 = httpx.delete(f"{BASE}/airq-auth/pad/staff/{sid}",
                        headers=op["headers"], timeout=10)
    assert d2.status_code == 404
    from pymongo import MongoClient
    MongoClient("mongodb://localhost:27017")["test_database"] \
        .airq_pad_staff.delete_many({"email": email})


# =========================================================
# Revenue
# =========================================================
def test_pad_revenue_counts_completed_only(op):
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    now = datetime.datetime.utcnow().isoformat()
    ms = [
        {"id": f"rev1-{uuid.uuid4().hex[:6]}", "tenant_id": TENANT,
          "mission_no": f"AQ-rev1", "mission_kind": "patient_evac",
          "status": "completed", "dest_pad_id": op["pad_id"],
          "created_at": now, "completed_at": now},
        {"id": f"rev2-{uuid.uuid4().hex[:6]}", "tenant_id": TENANT,
          "mission_no": f"AQ-rev2", "mission_kind": "organ_transfer",
          "status": "completed", "dest_pad_id": op["pad_id"],
          "created_at": now, "completed_at": now},
        {"id": f"rev3-{uuid.uuid4().hex[:6]}", "tenant_id": TENANT,
          "mission_no": f"AQ-rev3", "mission_kind": "patient_evac",
          "status": "dispatched", "dest_pad_id": op["pad_id"],
          "created_at": now},
    ]
    dbm.airq_missions.insert_many(ms)
    try:
        r = httpx.get(f"{BASE}/airq-auth/pad/revenue?days=30",
                        headers=op["headers"], timeout=10)
        assert r.status_code == 200
        j = r.json()
        assert j["completed_landings"] == 2
        assert j["inflight_landings"]  == 1
        assert j["revenue_inr"]        == 2 * 500
        assert j["projected_inr"]      == 3 * 500
        assert j["by_kind"]["patient_evac"] == 2
        assert j["by_kind"]["organ_transfer"] == 1
    finally:
        dbm.airq_missions.delete_many({"id": {"$in": [m["id"] for m in ms]}})


# =========================================================
# Auth guards
# =========================================================
def test_pad_endpoints_reject_wrong_subtype(hdrs):
    """aeromed_admin should not reach pad_operator endpoints."""
    email = f"aa-{uuid.uuid4().hex[:6]}@test"
    c = httpx.post(f"{BASE}/wave4/airq/accounts", headers=hdrs, timeout=10,
        json={"email": email, "password": "SecurePw!1",
                "name": "Admin", "subtype": "aeromed_admin"})
    assert c.status_code == 200
    try:
        lg = httpx.post(f"{BASE}/airq-auth/login", timeout=10,
            json={"email": email, "password": "SecurePw!1"}).json()
        ah = {"Authorization": f"Bearer {lg['access_token']}"}
        for path in ("profile", "settings", "status", "dispatches",
                      "staff", "revenue"):
            r = httpx.get(f"{BASE}/airq-auth/pad/{path}", headers=ah, timeout=10)
            assert r.status_code == 403, f"{path} → {r.status_code}"
    finally:
        from pymongo import MongoClient
        MongoClient("mongodb://localhost:27017")["test_database"] \
            .airq_accounts.delete_many({"email": email})


def test_pad_endpoints_reject_no_token():
    r = httpx.get(f"{BASE}/airq-auth/pad/profile", timeout=10)
    assert r.status_code == 401
