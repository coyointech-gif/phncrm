"""Iter 209 — QR batch bulk-delete endpoint tests.

Validates:
  * Only superadmin can call the endpoint.
  * Non-active batches (all bags still `generated`) are dropped.
  * Batches with any bag in `assigned` / `delivered` / `collected`
    are protected and returned in the `skipped` list.
  * Unknown batch_ids are reported as `skipped:not_found`.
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
def iter209(mongo_db):
    run = uuid.uuid4().hex[:8]
    tenant_id = f"TEST_iter209_tenant_{run}"
    super_user = {
        "id": f"TEST_iter209_{run}_super", "tenant_id": tenant_id,
        "email": f"iter209_{run}_super@example.test", "name": "TEST Iter209 Super",
        "role": "superadmin", "status": "active", "active": True,
    }
    admin_user = {
        "id": f"TEST_iter209_{run}_admin", "tenant_id": tenant_id,
        "email": f"iter209_{run}_admin@example.test", "name": "TEST Iter209 Admin",
        "role": "admin", "status": "active", "active": True,
    }
    mongo_db.users.insert_many([super_user, admin_user])

    def _batch(idx: int, bag_statuses: list[str]) -> dict:
        bid = f"TEST_iter209_{run}_b{idx}"
        now = datetime.now(timezone.utc).isoformat()
        batch_doc = {
            "id": bid, "tenant_id": tenant_id,
            "label": f"Iter209 Batch {idx}",
            "waste_category": "biodegradable",
            "colour_code": "GRN",
            "first_code": f"RB{idx:06d}",
            "last_code":  f"RB{idx+len(bag_statuses)-1:06d}",
            "prefix": "RB", "start_number": idx,
            "count": len(bag_statuses),
            "price_per_bag": 18,
            "created_at": now,
        }
        mongo_db.qr_batches.insert_one(batch_doc)
        for i, status in enumerate(bag_statuses):
            mongo_db.qr_bags.insert_one({
                "id": f"{bid}_bag_{i}", "tenant_id": tenant_id,
                "batch_id": bid, "seq": idx + i,
                "qr_code": f"RB{idx+i:06d}",
                "status": status,
                "created_at": now,
            })
        return batch_doc

    clean_a = _batch(100, ["generated", "generated", "generated"])
    clean_b = _batch(200, ["generated"])
    active  = _batch(300, ["generated", "assigned", "generated"])
    empty   = _batch(400, [])  # no bags — treat as deletable

    state = {
        "run": run, "tenant_id": tenant_id,
        "super_headers": {"Authorization": f"Bearer {_token(super_user)}",
                           "Content-Type": "application/json"},
        "admin_headers": {"Authorization": f"Bearer {_token(admin_user)}",
                           "Content-Type": "application/json"},
        "clean_a": clean_a, "clean_b": clean_b,
        "active": active, "empty": empty,
    }
    yield state

    mongo_db.qr_bags.delete_many({"tenant_id": tenant_id})
    mongo_db.qr_batches.delete_many({"tenant_id": tenant_id})
    mongo_db.users.delete_many({"tenant_id": tenant_id})
    mongo_db.audit_logs.delete_many({"tenant_id": tenant_id})


def test_bulk_delete_requires_auth():
    r = requests.post(f"{API}/qr-batches/bulk-delete",
                       json={"batch_ids": ["x"]}, timeout=10)
    assert r.status_code in (401, 403)


def test_bulk_delete_admin_forbidden(iter209):
    r = requests.post(f"{API}/qr-batches/bulk-delete",
                       headers=iter209["admin_headers"],
                       json={"batch_ids": [iter209["clean_a"]["id"]]},
                       timeout=10)
    assert r.status_code == 403


def test_bulk_delete_happy_path(iter209, mongo_db):
    ids = [iter209["clean_a"]["id"], iter209["clean_b"]["id"],
            iter209["active"]["id"], iter209["empty"]["id"],
            "TEST_iter209_unknown_batch"]
    r = requests.post(f"{API}/qr-batches/bulk-delete",
                       headers=iter209["super_headers"],
                       json={"batch_ids": ids}, timeout=15)
    assert r.status_code == 200, r.text
    data = r.json()
    deleted_ids = {d["batch_id"] for d in data["deleted"]}
    skipped     = {s["batch_id"]: s for s in data["skipped"]}
    # clean_a, clean_b, empty → deleted
    assert iter209["clean_a"]["id"] in deleted_ids
    assert iter209["clean_b"]["id"] in deleted_ids
    assert iter209["empty"]["id"] in deleted_ids
    # active + unknown → skipped
    assert skipped[iter209["active"]["id"]]["reason"] == "active_bags"
    assert skipped["TEST_iter209_unknown_batch"]["reason"] == "not_found"
    # active_count reflects the non-generated bags in the active batch
    assert skipped[iter209["active"]["id"]]["active_count"] == 1

    # Mongo side-effects
    tid = iter209["tenant_id"]
    assert mongo_db.qr_batches.count_documents(
        {"tenant_id": tid, "id": iter209["clean_a"]["id"]}) == 0
    assert mongo_db.qr_bags.count_documents(
        {"tenant_id": tid, "batch_id": iter209["clean_a"]["id"]}) == 0
    # Active batch untouched.
    assert mongo_db.qr_batches.count_documents(
        {"tenant_id": tid, "id": iter209["active"]["id"]}) == 1
    assert mongo_db.qr_bags.count_documents(
        {"tenant_id": tid, "batch_id": iter209["active"]["id"]}) == 3


def test_bulk_delete_rejects_empty_body(iter209):
    r = requests.post(f"{API}/qr-batches/bulk-delete",
                       headers=iter209["super_headers"],
                       json={"batch_ids": []}, timeout=10)
    assert r.status_code in (400, 422)
