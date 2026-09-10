"""Iter 235 · Activity feed + audit PDF export for AirQ regulators."""
import os, sys, datetime, uuid, jwt, httpx, pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

API  = os.environ.get("BACKEND_URL") or "http://localhost:8001"
BASE = f"{API}/api"
TENANT = "tenant_rescigo_default"
JWT_SECRET = os.environ.get("JWT_SECRET") or "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"


def _admin_hdrs():
    tok = jwt.encode({
        "sub":"ae261b3a-cbc7-4e5b-aee9-cb953598d3e2","email":"x@x",
        "role":"superadmin","tenant_id":TENANT,"type":"access",
        "exp": datetime.datetime.utcnow()+datetime.timedelta(hours=1),
    }, JWT_SECRET, algorithm="HS256")
    return {"Authorization": f"Bearer {tok}"}


def _mk_regulator(all_states=True, subtype="dgca"):
    hdrs = _admin_hdrs()
    email = f"reg-{uuid.uuid4().hex[:6]}@t"
    c = httpx.post(f"{BASE}/wave4/airq/accounts", headers=hdrs, timeout=10,
                     json={"email": email, "password": "SecurePw!1",
                            "name": "Regulator Test", "subtype": subtype,
                            "all_states": all_states,
                            "require_otp": False})
    aid = c.json()["id"]
    lg = httpx.post(f"{BASE}/airq-auth/login", timeout=10,
                     json={"email": email, "password": "SecurePw!1"})
    return aid, email, lg.json()["access_token"]


def test_activity_feed_regulator_only():
    aid, email, tok = _mk_regulator()
    try:
        # Seed one audit log
        from pymongo import MongoClient
        dbm = MongoClient("mongodb://localhost:27017")["test_database"]
        dbm.audit_logs.insert_one({
            "id": f"al-{uuid.uuid4().hex[:6]}",
            "tenant_id": TENANT,
            "actor": "ae261b3a-cbc7-4e5b-aee9-cb953598d3e2",
            "action": "gov.airq.clearance",
            "subject_id": "mission-abc",
            "at": datetime.datetime.utcnow().isoformat(),
            "meta": {"status": "cleared"}})
        r = httpx.get(f"{BASE}/airq-auth/activity?limit=10",
                        headers={"Authorization": f"Bearer {tok}"},
                        timeout=10)
        assert r.status_code == 200
        j = r.json()
        assert "feed" in j and j["count"] >= 1
        entry = next(e for e in j["feed"]
                       if e["action"] == "gov.airq.clearance")
        assert entry["actor_initials"] and len(entry["actor_initials"]) <= 2
    finally:
        from pymongo import MongoClient
        MongoClient("mongodb://localhost:27017")["test_database"] \
            .airq_accounts.delete_one({"id": aid})


def test_activity_feed_blocks_non_regulator():
    hdrs = _admin_hdrs()
    pad = httpx.post(f"{BASE}/wave4/airq/pads", headers=hdrs, timeout=10,
                       json={"name": f"P-{uuid.uuid4().hex[:5]}",
                              "kind":"helipad","lat":10,"lng":76}).json()
    email = f"op-{uuid.uuid4().hex[:6]}@t"
    httpx.post(f"{BASE}/wave4/airq/accounts", headers=hdrs, timeout=10,
                 json={"email": email, "password":"SecurePw!1",
                        "name":"Op", "subtype":"pad_operator",
                        "pad_id": pad["id"]})
    lg = httpx.post(f"{BASE}/airq-auth/login", timeout=10,
                      json={"email": email, "password":"SecurePw!1"})
    tok = lg.json()["access_token"]
    try:
        r = httpx.get(f"{BASE}/airq-auth/activity",
                        headers={"Authorization": f"Bearer {tok}"},
                        timeout=10)
        assert r.status_code == 403
    finally:
        from pymongo import MongoClient
        MongoClient("mongodb://localhost:27017")["test_database"] \
            .airq_accounts.delete_many({"email": email})


def test_audit_pdf_export():
    aid, email, tok = _mk_regulator()
    try:
        r = httpx.get(f"{BASE}/airq-auth/audit-export.pdf?days=30",
                        headers={"Authorization": f"Bearer {tok}"},
                        timeout=15)
        assert r.status_code == 200
        assert r.headers["content-type"] == "application/pdf"
        assert r.headers["content-disposition"].startswith("attachment;")
        assert r.content[:4] == b"%PDF"
        assert len(r.content) > 1000    # non-trivial file
    finally:
        from pymongo import MongoClient
        MongoClient("mongodb://localhost:27017")["test_database"] \
            .airq_accounts.delete_one({"id": aid})


def test_audit_pdf_blocks_non_regulator():
    hdrs = _admin_hdrs()
    pad = httpx.post(f"{BASE}/wave4/airq/pads", headers=hdrs, timeout=10,
                       json={"name": f"P-{uuid.uuid4().hex[:5]}",
                              "kind":"helipad","lat":10,"lng":76}).json()
    email = f"op-{uuid.uuid4().hex[:6]}@t"
    httpx.post(f"{BASE}/wave4/airq/accounts", headers=hdrs, timeout=10,
                 json={"email": email, "password":"SecurePw!1",
                        "name":"Op","subtype":"pad_operator",
                        "pad_id": pad["id"]})
    lg = httpx.post(f"{BASE}/airq-auth/login", timeout=10,
                      json={"email": email, "password":"SecurePw!1"})
    tok = lg.json()["access_token"]
    try:
        r = httpx.get(f"{BASE}/airq-auth/audit-export.pdf",
                        headers={"Authorization": f"Bearer {tok}"},
                        timeout=10)
        assert r.status_code == 403
    finally:
        from pymongo import MongoClient
        MongoClient("mongodb://localhost:27017")["test_database"] \
            .airq_accounts.delete_many({"email": email})
