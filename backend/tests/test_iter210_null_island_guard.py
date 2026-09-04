"""Iter 210 — EagleEye Null Island guard.

Verifies that (0, 0) GPS readings are rejected on every write path and
filtered on every read path. The bug: staff & customers with an
uninitialised GPS ping were rendering off the coast of Africa on
`/admin/eagleeye`.
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"


def _token(user: dict) -> str:
    payload = {
        "sub": user["id"],
        "email": user.get("email", ""),
        "role": user["role"],
        "tenant_id": user["tenant_id"],
        "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(hours=2),
    }
    return jwt.encode(payload, os.environ["JWT_SECRET"], algorithm="HS256")


@pytest.fixture(scope="module")
def mongo_db():
    client = MongoClient(os.environ["MONGO_URL"])
    yield client[os.environ["DB_NAME"]]
    client.close()


@pytest.fixture(scope="module")
def iter210(mongo_db):
    run = uuid.uuid4().hex[:8]
    tenant_id = f"TEST_iter210_tenant_{run}"
    super_user = {
        "id": f"TEST_iter210_{run}_super", "tenant_id": tenant_id,
        "email": f"iter210_{run}_super@example.test", "name": "TEST Iter210 Super",
        "role": "superadmin", "status": "active", "active": True,
    }
    manager = {
        "id": f"TEST_iter210_{run}_mgr", "tenant_id": tenant_id,
        "email": f"iter210_{run}_mgr@example.test", "name": "TEST Iter210 Manager",
        "role": "manager", "status": "active", "active": True,
    }
    mongo_db.users.insert_many([super_user, manager])

    good_staff = {
        "id": f"TEST_iter210_{run}_good", "tenant_id": tenant_id,
        "name": "Iter210 Good", "phone": f"90000{run[:5]}",
        "role": "field_staff", "status": "on_duty",
    }
    bad_staff = {
        "id": f"TEST_iter210_{run}_bad", "tenant_id": tenant_id,
        "name": "Iter210 Bad", "phone": f"90001{run[:5]}",
        "role": "field_staff", "status": "on_duty",
    }
    mongo_db.field_staff.insert_many([good_staff, bad_staff])
    now = datetime.now(timezone.utc).isoformat()
    # Good tracking → Kerala.
    mongo_db.staff_tracking.insert_one({
        "tenant_id": tenant_id, "staff_id": good_staff["id"],
        "latitude": 8.5031, "longitude": 76.9553,
        "activity": "active", "updated_at": now,
    })
    # Bad tracking → Null Island (legacy row before the guard).
    mongo_db.staff_tracking.insert_one({
        "tenant_id": tenant_id, "staff_id": bad_staff["id"],
        "latitude": 0.0, "longitude": 0.0,
        "activity": "active", "updated_at": now,
    })
    # Historical gps_pings for bad_staff — one real, two Null Island.
    for lat, lng in [(0.0, 0.0), (8.5031, 76.9553), (0.0, 0.0)]:
        mongo_db.gps_pings.insert_one({
            "id": uuid.uuid4().hex, "tenant_id": tenant_id,
            "actor_id": bad_staff["id"], "group": "field",
            "lat": lat, "lng": lng,
            "ts": now, "ts_expiry": datetime.now(timezone.utc),
        })

    state = {
        "run": run, "tenant_id": tenant_id,
        "super_headers": {"Authorization": f"Bearer {_token(super_user)}",
                           "Content-Type": "application/json"},
        "mgr_headers":   {"Authorization": f"Bearer {_token(manager)}",
                           "Content-Type": "application/json"},
        "good_staff": good_staff, "bad_staff": bad_staff,
    }
    yield state
    mongo_db.gps_pings.delete_many({"tenant_id": tenant_id})
    mongo_db.staff_tracking.delete_many({"tenant_id": tenant_id})
    mongo_db.field_staff.delete_many({"tenant_id": tenant_id})
    mongo_db.users.delete_many({"tenant_id": tenant_id})


def test_eagleeye_excludes_null_island_field_staff(iter210):
    """The bad staff row (lat=0, lng=0 in staff_tracking) MUST be filtered
    out of /admin/eagleeye/live so the map doesn't show them off the
    coast of Africa. The good staff must still be present."""
    r = requests.get(f"{API}/admin/eagleeye/live",
                      headers=iter210["super_headers"], timeout=15)
    assert r.status_code == 200, r.text
    people = r.json().get("people") or []
    ids = {p["actor_id"] for p in people if p.get("group") == "field"}
    assert iter210["good_staff"]["id"] in ids
    assert iter210["bad_staff"]["id"] not in ids


def test_eagleeye_track_strips_null_island_breadcrumb(iter210):
    """The breadcrumb polyline for bad_staff must skip the two (0,0)
    historical pings and only return the one real Kerala point."""
    key = f"field:{iter210['bad_staff']['id']}"
    r = requests.get(f"{API}/admin/eagleeye/track/{key}",
                      headers=iter210["super_headers"],
                      timeout=15)
    assert r.status_code == 200, r.text
    points = r.json().get("points") or []
    for pt in points:
        assert not (abs(pt["lat"]) < 0.0005 and abs(pt["lng"]) < 0.0005), (
            f"Null Island point leaked into breadcrumb: {pt}"
        )
    # At least the one real Kerala row should survive.
    assert any(abs(p["lat"] - 8.5031) < 0.001 for p in points), points


def test_live_ping_rejects_null_island(iter210):
    r = requests.post(f"{API}/live/ping",
                       headers=iter210["mgr_headers"],
                       json={"staff_id": iter210["good_staff"]["id"],
                             "latitude": 0.0, "longitude": 0.0,
                             "activity": "active"},
                       timeout=10)
    assert r.status_code == 400, r.text


def test_live_ping_accepts_real_fix(iter210, mongo_db):
    r = requests.post(f"{API}/live/ping",
                       headers=iter210["mgr_headers"],
                       json={"staff_id": iter210["good_staff"]["id"],
                             "latitude": 8.5031, "longitude": 76.9553,
                             "activity": "active"},
                       timeout=10)
    assert r.status_code == 200, r.text
    row = mongo_db.staff_tracking.find_one(
        {"tenant_id": iter210["tenant_id"],
          "staff_id": iter210["good_staff"]["id"]},
    )
    assert abs(row["latitude"] - 8.5031) < 0.001
