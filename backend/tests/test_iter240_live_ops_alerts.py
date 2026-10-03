"""Iter 240 · Live Operations — on-duty filter + alerts bulk-clear + CSV export.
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


# =========================================================
# Live map — only on-duty staff
# =========================================================
def test_live_staff_locations_hides_logged_out(hdrs):
    """A staff with status != on_duty must NOT appear on the live map,
    even if they have a recent tracking ping."""
    dbm = _mongo()
    sid_on  = f"iter240-on-{uuid.uuid4().hex[:6]}"
    sid_off = f"iter240-off-{uuid.uuid4().hex[:6]}"
    now = datetime.datetime.utcnow().isoformat()
    dbm.field_staff.insert_many([
        {"id": sid_on,  "tenant_id": TENANT, "name": "On-duty Staff",
          "phone": "9000000011", "role": "collector",
          "status": "on_duty"},
        {"id": sid_off, "tenant_id": TENANT, "name": "Off-duty Staff",
          "phone": "9000000022", "role": "collector",
          "status": "off_duty"},
    ])
    dbm.staff_tracking.insert_many([
        {"tenant_id": TENANT, "staff_id": sid_on,
          "latitude": 10.0, "longitude": 76.0, "updated_at": now},
        {"tenant_id": TENANT, "staff_id": sid_off,
          "latitude": 10.1, "longitude": 76.1, "updated_at": now},
    ])
    try:
        r = httpx.get(f"{BASE}/live/staff-locations",
                        headers=hdrs, timeout=10)
        assert r.status_code == 200
        rows = r.json()
        ids = {x["staff_id"] for x in rows}
        assert sid_on  in ids,  "On-duty staff missing"
        assert sid_off not in ids, "Off-duty staff must be hidden"
        hit = next(x for x in rows if x["staff_id"] == sid_on)
        assert hit["staff_name"] == "On-duty Staff"
        assert hit.get("status") == "on_duty"
    finally:
        dbm.field_staff.delete_many({"id": {"$in": [sid_on, sid_off]}})
        dbm.staff_tracking.delete_many(
            {"staff_id": {"$in": [sid_on, sid_off]}})


# =========================================================
# Alerts bulk-clear
# =========================================================
def test_alerts_clear_all_requires_confirm(hdrs):
    r = httpx.post(f"{BASE}/alerts/clear-all",
                     headers=hdrs, timeout=10,
                     json={"scope": "open"})
    assert r.status_code == 400


def test_alerts_clear_all_closes_open_alerts(hdrs):
    dbm = _mongo()
    ids = []
    now = datetime.datetime.utcnow().isoformat()
    for i in range(3):
        aid = f"iter240-alrt-{uuid.uuid4().hex[:6]}"
        ids.append(aid)
        dbm.alerts.insert_one({
            "id": aid, "tenant_id": TENANT, "type": "test",
            "severity": "medium", "message": f"iter240 test alert {i}",
            "status": "open", "created_at": now,
        })
    # One already-closed row that must NOT be re-touched
    closed_id = f"iter240-cls-{uuid.uuid4().hex[:6]}"
    dbm.alerts.insert_one({
        "id": closed_id, "tenant_id": TENANT, "type": "test",
        "severity": "medium", "message": "prev-closed",
        "status": "closed", "created_at": now,
    })
    try:
        r = httpx.post(f"{BASE}/alerts/clear-all",
                         headers=hdrs, timeout=10,
                         json={"scope": "open", "confirm": True,
                                "severity": "medium"})
        assert r.status_code == 200
        j = r.json()
        assert j["cleared"] >= 3   # may clear more pre-existing opens
        # Every seeded alert must now be closed with handled_at set
        for aid in ids:
            row = dbm.alerts.find_one({"id": aid})
            assert row["status"] == "closed"
            assert row.get("cleared_by_bulk") is True
            assert row.get("handled_at")
        # The pre-closed row must stay as-is (no re-handling)
        row = dbm.alerts.find_one({"id": closed_id})
        assert row.get("cleared_by_bulk") is not True
    finally:
        dbm.alerts.delete_many({"id": {"$in": ids + [closed_id]}})


def test_alerts_clear_all_requires_role(hdrs):
    """A customer-role token must be rejected (401/403)."""
    tok = jwt.encode({
        "sub":"x","email":"x","role":"customer","tenant_id":TENANT,
        "type":"access",
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, JWT_SECRET, algorithm="HS256")
    r = httpx.post(f"{BASE}/alerts/clear-all",
                     headers={"Authorization": f"Bearer {tok}"},
                     timeout=10, json={"confirm": True})
    assert r.status_code in (401, 403)


def test_live_endpoints_locked_to_superadmin():
    """Iter 242 · admin + manager roles must be rejected from live-ops
    endpoints (not just customers)."""
    for role in ("admin", "manager"):
        tok = jwt.encode({
            "sub":f"x-{role}","email":"x","role":role,
            "tenant_id":TENANT, "type":"access",
            "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
        }, JWT_SECRET, algorithm="HS256")
        h = {"Authorization": f"Bearer {tok}"}
        for path in ("/live/kpis", "/live/staff-locations",
                      "/live/customer-locations", "/alerts",
                      "/live/staff-history?date=2026-10-03"):
            r = httpx.get(f"{BASE}{path}", headers=h, timeout=10)
            assert r.status_code in (401, 403), (
                f"[{role}] {path} returned {r.status_code}, expected 401/403")


# =========================================================
# Alerts CSV export
# =========================================================
def test_alerts_csv_export_returns_csv_with_rows(hdrs):
    dbm = _mongo()
    aid = f"iter240-csv-{uuid.uuid4().hex[:6]}"
    dbm.alerts.insert_one({
        "id": aid, "tenant_id": TENANT, "type": "zone_overload",
        "severity": "high", "message": "CSV test alert · iter240",
        "status": "open",
        "created_at": datetime.datetime.utcnow().isoformat(),
    })
    try:
        r = httpx.get(f"{BASE}/alerts/export.csv?days=30",
                        headers=hdrs, timeout=15)
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/csv")
        assert "attachment" in r.headers.get("content-disposition", "")
        text = r.text
        header = text.split("\n", 1)[0]
        assert "created_at" in header
        assert "severity" in header
        assert "message" in header
        assert "CSV test alert · iter240" in text
        assert "zone_overload" in text
    finally:
        dbm.alerts.delete_many({"id": aid})


def test_alerts_csv_export_requires_role():
    tok = jwt.encode({
        "sub":"x","email":"x","role":"customer","tenant_id":TENANT,
        "type":"access",
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, JWT_SECRET, algorithm="HS256")
    r = httpx.get(f"{BASE}/alerts/export.csv",
                    headers={"Authorization": f"Bearer {tok}"}, timeout=10)
    assert r.status_code in (401, 403)
