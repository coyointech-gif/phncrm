"""Iter 220i — Supervisor push + red/green blink flags."""
from __future__ import annotations

import os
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


def _token_for(user: dict) -> str:
    payload = {
        "sub": user["id"], "email": user["email"], "role": user["role"],
        "tenant_id": user["tenant_id"], "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(hours=1),
    }
    return jwt.encode(payload, os.environ["JWT_SECRET"], algorithm="HS256")


def test_schedule_notifies_supervisor_and_bell_endpoint():
    tok = _admin_token()
    client = MongoClient(os.environ["MONGO_URL"])
    try:
        db = client[os.environ["DB_NAME"]]
        # Grab a schedulable SR + a supervising office user.
        sr = db.service_requests.find_one(
            {"tenant_id": TENANT, "status": {"$in": ["NEW", "APPROVED", "QUOTED"]}},
            {"_id": 0},
        )
        staff = db.field_staff.find_one({"tenant_id": TENANT}, {"_id": 0})
        office = db.users.find_one(
            {"tenant_id": TENANT,
             "role": {"$in": ["office_staff", "manager", "coordinator", "office"]}},
            {"_id": 0},
        )
        if not (sr and staff and office):
            return  # preview data missing → skip cleanly

        original = db.service_requests.find_one({"id": sr["id"]}, {"_id": 0})
        before_count = db.notifications.count_documents({
            "tenant_id": TENANT, "recipient_type": "user",
            "recipient_id": office["id"], "kind": "sr_supervisor_assigned",
        })

        r = requests.post(
            f"{API}/service-requests/{sr['id']}/schedule",
            json={
                "scheduled_date": (datetime.now(timezone.utc) + timedelta(days=4))
                                     .date().isoformat(),
                "scheduled_slot": "10-12 AM",
                "assigned_staff_id": staff["id"],
                "supervising_office_staff_id": office["id"],
                "auto_create_task": False,
            },
            headers={"Authorization": f"Bearer {tok}"}, timeout=20,
        )
        assert r.status_code == 200, r.text
        assert r.json().get("supervisor_notified") is True

        after_count = db.notifications.count_documents({
            "tenant_id": TENANT, "recipient_type": "user",
            "recipient_id": office["id"], "kind": "sr_supervisor_assigned",
        })
        assert after_count == before_count + 1

        # Bell endpoints reflect the new unread.
        otok = _token_for(office)
        uc = requests.get(f"{API}/notifications/me/unread-count",
                           headers={"Authorization": f"Bearer {otok}"}, timeout=15)
        assert uc.status_code == 200
        assert uc.json()["unread"] >= 1

        lst = requests.get(f"{API}/notifications/me?limit=5",
                            headers={"Authorization": f"Bearer {otok}"}, timeout=15)
        assert lst.status_code == 200
        latest = lst.json()["notifications"][0]
        assert latest["kind"] == "sr_supervisor_assigned"
        assert latest["service_request_id"] == sr["id"]

        # PATCH read
        p = requests.patch(f"{API}/notifications/{latest['id']}/read",
                            headers={"Authorization": f"Bearer {otok}"}, timeout=15)
        assert p.status_code == 200

        # Cleanup — undo schedule mutation + delete inserted notif.
        db.service_requests.update_one({"id": sr["id"]}, {"$set": original})
        db.notifications.delete_one({"id": latest["id"]})
    finally:
        client.close()


def test_my_responsible_customers_blink_flags():
    tok = _admin_token()
    client = MongoClient(os.environ["MONGO_URL"])
    try:
        db = client[os.environ["DB_NAME"]]
        oid = db.customers.distinct(
            "responsible_office_staff_id",
            {"tenant_id": TENANT, "responsible_office_staff_id": {"$ne": None}},
        )
        if not oid:
            return
        oid = oid[0]

        r = requests.get(
            f"{API}/operations/assignments/my-responsible-customers",
            params={"office_staff_id": oid},
            headers={"Authorization": f"Bearer {tok}"}, timeout=15,
        )
        assert r.status_code == 200, r.text
        rows = r.json()["rows"]
        assert rows
        for row in rows:
            assert "sr_overdue_red" in row
            assert "no_recent_sr_green" in row
            assert "days_since_last_sr" in row
            assert isinstance(row["sr_overdue_red"], bool)
            assert isinstance(row["no_recent_sr_green"], bool)
    finally:
        client.close()
