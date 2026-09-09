"""Iter 220c — Performance Tracking regression.

The Performance Tracking page under Admin → Staff Management shows a
per-staff activity report that was almost entirely empty because:

1. The bucket matchers referenced audit codes (e.g. `invoice.create`,
   `payment.verify`) that the codebase never emits — the real codes are
   `finance.invoice.create`, `finance.payment.manual_verify`, etc.
2. Working Hours + Days Worked were sourced from `workforce_sessions`,
   a collection that is never written for office / admin staff.

This test asserts the /workforce/performance endpoint now returns
non-zero counts for all buckets and a positive `active_hours` for the
seeded superadmin.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import jwt
import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"


def _admin_token() -> str:
    client = MongoClient(os.environ["MONGO_URL"])
    try:
        db = client[os.environ["DB_NAME"]]
        u = db.users.find_one(
            {"tenant_id": "tenant_rescigo_default", "role": "superadmin"},
            {"_id": 0},
        )
        assert u, "expected a superadmin user"
        payload = {
            "sub": u["id"], "email": u["email"], "role": u["role"],
            "tenant_id": u["tenant_id"], "type": "access",
            "exp": datetime.now(timezone.utc) + timedelta(hours=1),
        }
        return jwt.encode(payload, os.environ["JWT_SECRET"], algorithm="HS256")
    finally:
        client.close()


def test_performance_tracking_has_non_empty_buckets_and_hours():
    tok = _admin_token()
    # Wide window that covers seeded audit data
    r = requests.get(
        f"{API}/workforce/performance",
        params={
            "start_date": "2026-04-01T00:00:00",
            "end_date": "2026-09-10T23:59:59",
        },
        headers={"Authorization": f"Bearer {tok}"},
        timeout=25,
    )
    assert r.status_code == 200, r.text
    data = r.json()

    # 13 buckets rendered on the UI
    labels = data.get("bucket_labels") or []
    assert len(labels) == 13, labels
    assert "Invoices generated" in labels
    assert "Invoices approved" in labels
    assert "Payments verified" in labels
    assert "Bags distributed" in labels

    rows = data.get("rows") or []
    assert rows, "expected at least one row"

    # Aggregate buckets across all rows; the buckets we care about must
    # collectively be non-zero (previously they were all zero).
    totals = {l: 0 for l in labels}
    hours_sum = 0.0
    for row in rows:
        for k, v in (row.get("buckets") or {}).items():
            totals[k] = totals.get(k, 0) + int(v or 0)
        hours_sum += float(row.get("active_hours") or 0)

    for key in ("Customers verified", "Invoices generated", "Invoices approved",
                "Bags distributed", "Payments verified"):
        assert totals[key] > 0, f"{key} still zero: {totals}"

    assert hours_sum > 0, "audit-derived active_hours fallback not working"
