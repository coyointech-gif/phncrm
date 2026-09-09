"""Iter 220h — SR fixed-responsibility surfacing + supervising office
staff + Operations → My Responsible Customers regression tests."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
TENANT = "tenant_rescigo_default"


def _admin_token() -> str:
    client = MongoClient(os.environ["MONGO_URL"])
    try:
        db = client[os.environ["DB_NAME"]]
        u = db.users.find_one(
            {"tenant_id": TENANT, "role": "superadmin"}, {"_id": 0},
        )
        payload = {
            "sub": u["id"], "email": u["email"], "role": u["role"],
            "tenant_id": u["tenant_id"], "type": "access",
            "exp": datetime.now(timezone.utc) + timedelta(hours=1),
        }
        return jwt.encode(payload, os.environ["JWT_SECRET"], algorithm="HS256")
    finally:
        client.close()


def _office_staff_with_customers() -> str | None:
    client = MongoClient(os.environ["MONGO_URL"])
    try:
        db = client[os.environ["DB_NAME"]]
        ids = db.customers.distinct(
            "responsible_office_staff_id",
            {"tenant_id": TENANT, "responsible_office_staff_id": {"$ne": None}},
        )
        return ids[0] if ids else None
    finally:
        client.close()


def test_sr_list_includes_customer_fixed_responsibility():
    tok = _admin_token()
    r = requests.get(f"{API}/service-requests?limit=20",
                     headers={"Authorization": f"Bearer {tok}"}, timeout=20)
    assert r.status_code == 200, r.text
    rows = r.json()
    assert isinstance(rows, list) and rows
    # Every row must at least carry the responsible_* keys (may be None)
    # so the UI can render `Field: … / Office: …` without a client lookup.
    for row in rows[:5]:
        for k in ("responsible_field_staff_name", "responsible_field_staff_id",
                  "responsible_office_staff_name", "responsible_office_staff_id"):
            assert k in row, f"missing {k} on SR {row.get('id')}"


def test_my_responsible_customers_endpoint():
    tok = _admin_token()
    oid = _office_staff_with_customers()
    assert oid, "no office staff with responsible customers in preview DB"

    # 1) Baseline query — must return >= 1 row with the full roll-up shape
    r = requests.get(
        f"{API}/operations/assignments/my-responsible-customers",
        params={"office_staff_id": oid},
        headers={"Authorization": f"Bearer {tok}"}, timeout=20,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["office_staff_id"] == oid
    assert body["count"] >= 1
    row = body["rows"][0]
    for k in ("customer_id", "name", "phone", "wallet_balance", "wallet_low",
              "sr_total", "sr_by_customer", "sr_by_office", "last_sr_status",
              "last_sr_at", "due_total", "due_count", "bill_pending"):
        assert k in row, f"missing key {k} in roll-up row"

    # 2) Search must narrow the result
    if row.get("name"):
        r2 = requests.get(
            f"{API}/operations/assignments/my-responsible-customers",
            params={"office_staff_id": oid, "q": row["name"][:4]},
            headers={"Authorization": f"Bearer {tok}"}, timeout=15,
        )
        assert r2.status_code == 200
        assert any(row["customer_id"] == x["customer_id"] for x in r2.json()["rows"])

    # 3) Sorting works — descending wallet returns non-increasing balances.
    r3 = requests.get(
        f"{API}/operations/assignments/my-responsible-customers",
        params={"office_staff_id": oid, "sort": "-wallet_balance"},
        headers={"Authorization": f"Bearer {tok}"}, timeout=15,
    )
    assert r3.status_code == 200
    balances = [r.get("wallet_balance", 0) for r in r3.json()["rows"]]
    assert balances == sorted(balances, reverse=True)


def test_schedule_persists_supervising_office_staff():
    tok = _admin_token()
    client = MongoClient(os.environ["MONGO_URL"])
    try:
        db = client[os.environ["DB_NAME"]]
        sr = db.service_requests.find_one(
            {"tenant_id": TENANT, "status": {"$in": ["NEW", "APPROVED", "QUOTED"]}},
            {"_id": 0},
        )
        if not sr:
            # If the preview DB has no schedulable SR (rare), skip cleanly.
            return
        staff = db.field_staff.find_one({"tenant_id": TENANT}, {"_id": 0})
        assert staff
        # Pick any office user
        office = db.users.find_one({"tenant_id": TENANT,
                                     "role": {"$in": ["office_staff", "manager", "coordinator", "office"]}},
                                    {"_id": 0})
        if not office:
            return

        # Snapshot the row so we can revert changes afterwards.
        original = db.service_requests.find_one({"id": sr["id"]}, {"_id": 0})

        r = requests.post(
            f"{API}/service-requests/{sr['id']}/schedule",
            json={
                "scheduled_date": (datetime.now(timezone.utc) + timedelta(days=3)).date().isoformat(),
                "scheduled_slot": "10-12 AM",
                "assigned_staff_id": staff["id"],
                "supervising_office_staff_id": office["id"],
                "auto_create_task": False,
            },
            headers={"Authorization": f"Bearer {tok}"}, timeout=20,
        )
        assert r.status_code == 200, r.text

        updated = db.service_requests.find_one({"id": sr["id"]}, {"_id": 0})
        assert updated["supervising_office_staff_id"] == office["id"]
        assert updated["supervising_office_staff_name"]

        # Revert to keep the seeded SR clean for other tests.
        db.service_requests.update_one({"id": sr["id"]}, {"$set": original})
    finally:
        client.close()
