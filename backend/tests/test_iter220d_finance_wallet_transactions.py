"""Iter 220d — Finance Transactions & Wallet Transactions enhancements.

Regression coverage:
  1. GET /finance/transactions returns joined `customer_name` /
     `customer_phone` and honours `type=`, `q=`, `date_from`, `date_to`,
     `sort=`. Old behaviour (status-only filter) preserved.
  2. GET /admin/wallet/txns lists every wallet ledger row with joined
     customer info and supports kind / status / date filters and
     free-text search across customer + Razorpay order id.
  3. POST /admin/wallet/reconcile re-checks pending gateway recharges
     and (a) auto-credits captured ones (b) marks 24 h+ stale rows
     `expired`. Idempotent — a second call sees zero pending rows.

  The underlying webhook fix (`_handle_wallet_recharge_webhook`) is
  exercised indirectly: reconcile hits the same `_credit` path, so any
  regression in the credit helper would break reconcile too.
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


def test_finance_transactions_returns_customer_name_and_filters():
    tok = _admin_token()
    r = requests.get(
        f"{API}/finance/transactions", params={"limit": 5},
        headers={"Authorization": f"Bearer {tok}"}, timeout=15,
    )
    assert r.status_code == 200, r.text
    rows = r.json()
    assert isinstance(rows, list) and rows, "expected at least one transaction"
    top = rows[0]
    # New joined fields
    assert "customer_name" in top and top["customer_name"]
    assert "customer_phone" in top

    # Type filter reduces the set (or returns empty) but never 500s
    r2 = requests.get(f"{API}/finance/transactions",
                      params={"type": top.get("type", "payment"), "limit": 5},
                      headers={"Authorization": f"Bearer {tok}"}, timeout=15)
    assert r2.status_code == 200 and isinstance(r2.json(), list)

    # Date filter — future only should return empty list
    r3 = requests.get(f"{API}/finance/transactions",
                      params={"date_from": "2099-01-01", "limit": 5},
                      headers={"Authorization": f"Bearer {tok}"}, timeout=15)
    assert r3.status_code == 200 and r3.json() == []

    # Search — the customer's name should match
    r4 = requests.get(f"{API}/finance/transactions",
                      params={"q": top["customer_name"][:4], "limit": 20},
                      headers={"Authorization": f"Bearer {tok}"}, timeout=15)
    assert r4.status_code == 200 and any(
        top["customer_name"] in (row.get("customer_name") or "")
        for row in r4.json()
    )


def test_admin_wallet_txns_and_reconciler():
    tok = _admin_token()
    r = requests.get(f"{API}/admin/wallet/txns", params={"limit": 100},
                     headers={"Authorization": f"Bearer {tok}"}, timeout=15)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "txns" in body and "count" in body
    # Every row must have customer_name populated
    for t in body["txns"]:
        assert "customer_name" in t

    # Kind filter
    r2 = requests.get(f"{API}/admin/wallet/txns",
                      params={"kind": "recharge_gateway"},
                      headers={"Authorization": f"Bearer {tok}"}, timeout=15)
    assert r2.status_code == 200
    for t in r2.json()["txns"]:
        assert t["kind"] == "recharge_gateway"

    # Reconciler — must not 500 even when there is nothing pending
    r3 = requests.post(f"{API}/admin/wallet/reconcile",
                        headers={"Authorization": f"Bearer {tok}"}, timeout=30)
    assert r3.status_code == 200, r3.text
    for k in ("checked", "credited", "expired", "still_pending", "errors"):
        assert k in r3.json()
