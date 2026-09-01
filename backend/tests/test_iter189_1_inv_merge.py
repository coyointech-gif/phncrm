"""Iter 189.1 — verify the inv_agg merge in /api/operations/timing.

Claim under test: a completed task that produced NO qr_bags but DID produce
non-QR waste weights on its invoice must report non-zero bag_count /
total_weight_kg.

Two shapes are exercised:
  A) the REAL shape produced by staff_app_routes submit_task_invoice
     (weights live in invoice["items"][*]["qty_kg"]; there is no top-level
     "waste_lines" key at all)
  B) the shape operations_timing_routes.py actually reads
     (invoice["waste_lines"] = [{quantity_kg: ...}])
"""
import asyncio
import json
import os
import subprocess

import pytest
import requests
from dotenv import dotenv_values
from motor.motor_asyncio import AsyncIOMotorClient

fe = dotenv_values("/app/frontend/.env")
be = dotenv_values("/app/backend/.env")
BASE = (os.environ.get("REACT_APP_BACKEND_URL") or fe.get("REACT_APP_BACKEND_URL"))
if not BASE:
    raise RuntimeError("REACT_APP_BACKEND_URL missing")
BASE = BASE.rstrip("/") + "/api"

TID = "tenant_rescigo_default"
PFX = "TEST189"
TASK_NO_BAGS = f"{PFX}-TASK-3"      # seeded completed task with zero qr_bags
INV_REAL = "TEST1891-INV-REAL"
INV_WL = "TEST1891-INV-WL"


def _db():
    mc = AsyncIOMotorClient(be["MONGO_URL"])
    return mc, mc[be["DB_NAME"]]


@pytest.fixture(scope="module")
def seeded():
    out = subprocess.run(["python", "/app/test_reports/iter189_seed.py", "seed"],
                         capture_output=True, text=True, cwd="/app/test_reports")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.fixture(scope="module")
def client():
    out = subprocess.run(["python", "/app/test_reports/iter179_seed.py", "token"],
                         capture_output=True, text=True, cwd="/app/test_reports")
    assert out.returncode == 0, out.stderr
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {json.loads(out.stdout)['token']}"})
    return s


def _run(coro):
    return asyncio.get_event_loop_policy().new_event_loop().run_until_complete(coro)


@pytest.fixture(scope="module", autouse=True)
def invoices(seeded):
    async def setup():
        mc, db = _db()
        # (A) real staff-app invoice shape: no waste_lines, weights in items
        await db.invoices.replace_one({"id": INV_REAL}, {
            "id": INV_REAL, "tenant_id": TID, "invoice_no": INV_REAL,
            "task_id": TASK_NO_BAGS, "customer_id": f"{PFX}-CUST-A",
            "status": "draft", "source": "staff_field",
            "subtotal": 100.0, "total": 100.0,
            "items": [
                {"label": "  ↳ Bulky waste (non-QR)", "qty": "4.25 kg",
                 "qty_kg": 4.25, "rate": 20, "amount": 85.0,
                 "transaction_type": "CHARGE", "category": "D-BMW"},
            ],
        }, upsert=True)
        mc.close()

    async def teardown():
        mc, db = _db()
        await db.invoices.delete_many({"id": {"$in": [INV_REAL, INV_WL]}})
        mc.close()

    _run(setup())
    yield
    _run(teardown())


def _row(client, seeded, task_id):
    r = client.get(f"{BASE}/operations/timing",
                   params={"date_from": seeded["old"], "date_to": seeded["today"]},
                   timeout=60)
    assert r.status_code == 200, f"{r.status_code} {r.text[:300]}"
    rows = r.json()["rows"]
    return next((x for x in rows if x["task_id"] == task_id), None)


class TestInvAggMerge:
    # (A) real production invoice shape produced by the staff app
    def test_real_staff_invoice_weight_counted(self, client, seeded):
        row = _row(client, seeded, TASK_NO_BAGS)
        assert row is not None, f"{TASK_NO_BAGS} missing from timing rows"
        assert row["total_weight_kg"] == pytest.approx(4.25), (
            "non-QR weight from a real staff_field invoice (items[].qty_kg) is "
            f"not merged: total_weight_kg={row['total_weight_kg']}"
        )
        assert row["bag_count"] >= 1, (
            f"bag_count still 0 for a non-QR collection (got {row['bag_count']})")

    # (B) the shape the endpoint code actually reads
    def test_waste_lines_shape_is_merged(self, client, seeded):
        async def add():
            mc, db = _db()
            await db.invoices.replace_one({"id": INV_WL}, {
                "id": INV_WL, "tenant_id": TID, "invoice_no": INV_WL,
                "task_id": TASK_NO_BAGS, "status": "draft",
                "waste_lines": [{"quantity_kg": 2.0}, {"quantity_kg": 1.5}],
                "items": [],
            }, upsert=True)
            mc.close()

        async def drop():
            mc, db = _db()
            await db.invoices.delete_one({"id": INV_WL})
            mc.close()

        _run(add())
        try:
            row = _row(client, seeded, TASK_NO_BAGS)
            assert row is not None
            # 3.5 kg from waste_lines; +4.25 only if items[] were also read.
            assert row["total_weight_kg"] >= 3.5, (
                "waste_lines weights not merged at all: "
                f"total_weight_kg={row['total_weight_kg']}")
            assert row["bag_count"] >= 1, (
                "waste_lines without qr_code yield bag_count=0 "
                f"(got {row['bag_count']})")
        finally:
            _run(drop())

    # regression: QR-bag task totals unchanged by the merge (no double count)
    def test_qr_task_totals_not_double_counted(self, client, seeded):
        row = _row(client, seeded, f"{PFX}-TASK-1")
        assert row is not None
        assert row["bag_count"] == 2, row
        assert row["total_weight_kg"] == pytest.approx(3.0), row
