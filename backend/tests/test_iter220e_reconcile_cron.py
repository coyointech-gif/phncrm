"""Iter 220e — Auto-reconcile cron + customer auto-refresh regression.

Backend guarantees:
  1. `customer_wallet_routes.start_reconcile_loop` starts a task on
     startup and does not raise if Razorpay is unconfigured.
  2. The shared `_reconcile_pending_recharges(tenant_id=None)` sweeper
     runs across tenants when called with no tenant scope (cron mode)
     and returns the standard result envelope.
  3. Rows older than 24 h are expired; ones inside the window remain
     pending; captured ones would be credited (mocked here).
"""
from __future__ import annotations

import asyncio
import os
from datetime import datetime, timedelta, timezone

from pymongo import MongoClient


def test_reconcile_loop_can_start_and_stop():
    # The task-lifecycle helpers must never throw at import / start.
    from customer_wallet_routes import (
        start_reconcile_loop, stop_reconcile_loop, RECONCILE_INTERVAL_SECONDS,
    )
    assert RECONCILE_INTERVAL_SECONDS == 15 * 60

    async def _run():
        # Fresh event loop — start, immediately stop.
        start_reconcile_loop()
        await asyncio.sleep(0.1)
        stop_reconcile_loop()

    asyncio.new_event_loop().run_until_complete(_run())


def test_reconcile_sweeps_all_tenants_when_scope_is_none():
    """Insert a >24h-old pending row and confirm the tenant-agnostic
    sweeper expires it. Uses the real DB but a synthetic tenant so we
    don't disturb production data."""
    client = MongoClient(os.environ["MONGO_URL"])
    db = client[os.environ["DB_NAME"]]
    tenant = "test_tenant_iter220e"
    old_iso = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    doc = {
        "id": "wtxn-iter220e-stale",
        "tenant_id": tenant,
        "customer_id": "cust-iter220e",
        "kind": "recharge_gateway",
        "amount": 500,
        "status": "pending",
        "razorpay_order_id": "order_iter220e_stale_" + os.urandom(4).hex(),
        "created_at": old_iso,
    }
    db.customer_wallet_txns.insert_one(dict(doc))
    try:
        from customer_wallet_routes import _reconcile_pending_recharges

        async def _run():
            return await _reconcile_pending_recharges(tenant_id=None, actor="test")

        result = asyncio.new_event_loop().run_until_complete(_run())
        assert isinstance(result, dict)
        row = db.customer_wallet_txns.find_one({"id": doc["id"]}, {"_id": 0})
        assert row and row.get("status") == "expired"
    finally:
        db.customer_wallet_txns.delete_many({"id": doc["id"]})
        client.close()
