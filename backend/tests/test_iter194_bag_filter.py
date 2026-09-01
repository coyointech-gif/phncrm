"""Iter 194 — delivered-only bag filters in staff-app bag pickers.

Covers:
  (a) GET /api/staff-app/tasks/{id}/collection-context -> assigned_bags
      contains ONLY status='delivered' customer bags.
  (b) GET /api/staff-app/tasks/{id}/customer-bags -> in_house delivered-only
      + totals.
  (c) Idempotency — a bag with task_id=<task> & status='collected' still
      shows up in assigned_bags via the task_id branch.
  (d) Regression — pending_bag_delivery (challan statuses assigned /
      out_for_delivery) unchanged in my_tasks, task_detail and
      collection-context.

Seed: /app/test_reports/iter194_seed.py  (prefix TEST194)
"""
import json
import os
import subprocess

import pytest
import requests
from dotenv import dotenv_values

fe = dotenv_values("/app/frontend/.env")
BASE = (os.environ.get("REACT_APP_BACKEND_URL")
        or fe.get("REACT_APP_BACKEND_URL"))
if not BASE:
    raise RuntimeError("REACT_APP_BACKEND_URL missing")
BASE = BASE.rstrip("/")
SEED = "/app/test_reports/iter194_seed.py"


@pytest.fixture(scope="module")
def seed():
    out = subprocess.run(["python", SEED, "seed"], capture_output=True,
                         text=True, cwd="/app/test_reports")
    assert out.returncode == 0, out.stderr
    data = json.loads(out.stdout)
    yield data
    subprocess.run(["python", SEED, "cleanup"], capture_output=True,
                   text=True, cwd="/app/test_reports")


@pytest.fixture(scope="module")
def client(seed):
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {seed['staff_token']}",
                      "Content-Type": "application/json"})
    return s


# ---------------------------------------------------------------- (a)
class TestCollectionContextAssignedBags:
    def test_assigned_bags_delivered_only(self, client, seed):
        r = client.get(
            f"{BASE}/api/staff-app/tasks/{seed['task_a']}/collection-context")
        assert r.status_code == 200, r.text
        d = r.json()
        ids = [b["id"] for b in d["assigned_bags"]]
        statuses = {b["id"]: b["status"] for b in d["assigned_bags"]}
        assert seed["bag_delivered"] in ids, (
            f"delivered bag missing from assigned_bags: {ids}")
        assert seed["bag_assigned"] not in ids, (
            f"status='assigned' bag leaked into assigned_bags: {statuses}")
        assert seed["bag_ofd"] not in ids, (
            f"status='out_for_delivery' bag leaked into assigned_bags: {statuses}")

    # (c) idempotency — collected bag on THIS task still present
    def test_collected_task_bag_still_visible(self, client, seed):
        r = client.get(
            f"{BASE}/api/staff-app/tasks/{seed['task_a']}/collection-context")
        assert r.status_code == 200
        d = r.json()
        ids = [b["id"] for b in d["assigned_bags"]]
        assert seed["bag_collected"] in ids, (
            f"collected task bag lost from assigned_bags: {ids}")
        # only delivered + collected => 2 bags for this customer
        assert sorted(ids) == sorted([seed["bag_delivered"],
                                      seed["bag_collected"]]), ids
        # collected_bags block unchanged
        cbs = [b["qr_code"] for b in d["collected_bags"]]
        assert "T194-QR-0004" in cbs, cbs
        assert d["use_qr_bags"] is True

    # (d) pending_bag_delivery in collection-context
    def test_pending_bag_delivery_in_context(self, client, seed):
        r = client.get(
            f"{BASE}/api/staff-app/tasks/{seed['task_a']}/collection-context")
        pbd = r.json().get("pending_bag_delivery")
        assert pbd is not None, "pending_bag_delivery missing"
        assert pbd["id"] == seed["challan_id"]
        assert pbd["status"] == "out_for_delivery"
        assert pbd["bag_count"] == 3
        assert pbd["delivery_date"] == seed["today"]


# ---------------------------------------------------------------- (b)
class TestCustomerBags:
    def test_in_house_delivered_only_and_totals(self, client, seed):
        r = client.get(
            f"{BASE}/api/staff-app/tasks/{seed['task_a']}/customer-bags")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["customer_id"] == seed["customer_id"]
        ids = [b["id"] for b in d["in_house"]]
        assert ids == [seed["bag_delivered"]], (
            f"in_house should be delivered-only, got {[(b['id'], b['status']) for b in d['in_house']]}")
        assert all(b["status"] == "delivered" for b in d["in_house"])
        t = d["totals"]
        assert t["assigned"] == 0, t
        assert t["delivered"] == 1, t
        assert t["total_at_customer"] == 1, t
        # collected bag counted in collected_ever
        assert t["collected_ever"] >= 1, t

    def test_no_mongo_object_id(self, client, seed):
        r = client.get(
            f"{BASE}/api/staff-app/tasks/{seed['task_a']}/customer-bags")
        assert '"_id"' not in r.text


# ---------------------------------------------------------------- (d)
class TestPendingBagDeliveryRegression:
    def test_my_tasks_row_has_pending_bag_delivery(self, client, seed):
        r = client.get(f"{BASE}/api/staff-app/tasks",
                       params={"d": seed["today"]})
        assert r.status_code == 200, r.text
        rows = r.json()
        row = next((x for x in rows if x["id"] == seed["task_a"]), None)
        assert row is not None, f"seeded task missing from list: {[x['id'] for x in rows]}"
        pbd = row.get("pending_bag_delivery")
        assert pbd is not None, "pending_bag_delivery missing on task row"
        assert pbd["id"] == seed["challan_id"]
        assert pbd["status"] == "out_for_delivery"
        assert pbd["bag_count"] == 3

    def test_task_detail_has_pending_bag_delivery(self, client, seed):
        r = client.get(f"{BASE}/api/staff-app/tasks/{seed['task_a']}")
        assert r.status_code == 200, r.text
        pbd = r.json().get("pending_bag_delivery")
        assert pbd is not None
        assert pbd["id"] == seed["challan_id"]
        assert pbd["challan_no"] == "CH-T194-001"

    def test_unauthorized_without_token(self, seed):
        r = requests.get(
            f"{BASE}/api/staff-app/tasks/{seed['task_a']}/customer-bags")
        assert r.status_code in (401, 403), r.status_code
