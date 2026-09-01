"""Iter 187 — Field-staff Task Detail backend support tests.

Covers:
 · /staff-app/tasks/{id}/collection-context — customer hero fields
   (priority_tier, house_no, landmark, vehicle_access/type, primary waste),
   category_allowances (small allowance → excess), extra_charges catalogue.
 · /staff-app/tasks/{id}/customer-bags — in-house bags for the picker.
 · /staff-app/qr/{code}?task_id= — per-bag weight-entry pre-fetch.
 · /staff-app/tasks/{id}/collect-bulk — multi-select shared-weight collect.
 · /staff-app/tasks/{id}/draft-invoice — repeated extra_charge_ids must
   produce one invoice line per repeat (Iter 187 stepper semantics).
Seed: /app/test_reports/iter187_seed.py  (seed | cleanup | tokens)
"""
import json
import os
import subprocess

import pytest
import requests
from dotenv import dotenv_values

fe = dotenv_values("/app/frontend/.env")
BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL")
            or fe.get("REACT_APP_BACKEND_URL")).rstrip("/")
SEED = "/app/test_reports/iter187_seed.py"


@pytest.fixture(scope="module")
def seed():
    out = subprocess.run(["python", SEED, "seed"], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    data = json.loads(out.stdout)
    yield data
    subprocess.run(["python", SEED, "seed"], capture_output=True, text=True)


@pytest.fixture(scope="module")
def client(seed):
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json",
                      "Authorization": f"Bearer {seed['staff_token']}"})
    return s


# ── collection-context ──
class TestCollectionContext:
    def test_context_customer_hero_fields(self, client, seed):
        r = client.get(f"{BASE_URL}/api/staff-app/tasks/{seed['task_id']}/collection-context")
        assert r.status_code == 200, r.text
        d = r.json()
        c = d["customer"]
        assert c["priority_tier"] == "vvip"
        assert c["house_no"] == "42B"
        assert c["landmark"] == "near red mosque"
        assert c["vehicle_access"] is True
        assert c["vehicle_type"] == "pickup"
        # FE renders c.primary_waste_names — must be resolved server-side
        assert c.get("primary_waste_names"), (
            "collection-context does not resolve primary_waste_names; the "
            "task-primary-waste chip can never render")

    def test_context_allowances_and_extras(self, client, seed):
        d = client.get(
            f"{BASE_URL}/api/staff-app/tasks/{seed['task_id']}/collection-context").json()
        cas = d["category_allowances"]
        assert len(cas) == 1
        assert cas[0]["category"] == seed["category"]
        assert cas[0]["allowed_quantity_kg"] == 2.0
        assert cas[0]["excess_rate_per_kg"] == 20.0
        assert d["use_qr_bags"] is True
        assert d["package"]["price"] == 500.0
        ids = [e["id"] for e in d["extra_charges"]]
        assert seed["extra_1"] in ids and seed["extra_2"] in ids
        assert all("_id" not in e for e in d["extra_charges"])

    def test_context_404_for_other_task(self, client):
        r = client.get(f"{BASE_URL}/api/staff-app/tasks/NOPE-187/collection-context")
        assert r.status_code == 404

    def test_context_requires_auth(self, seed):
        r = requests.get(
            f"{BASE_URL}/api/staff-app/tasks/{seed['task_id']}/collection-context")
        assert r.status_code in (401, 403)


# ── customer-bags picker ──
class TestCustomerBags:
    def test_in_house_bags_listed(self, client, seed):
        r = client.get(f"{BASE_URL}/api/staff-app/tasks/{seed['task_id']}/customer-bags")
        assert r.status_code == 200, r.text
        d = r.json()
        codes = [b["qr_code"] for b in d["in_house"]]
        for c in seed["bags"]:
            assert c in codes
        assert d["totals"]["total_at_customer"] >= 4
        assert all("_id" not in b for b in d["in_house"])


# ── per-bag QR pre-fetch (Iter 187 click-to-enter) ──
class TestQrLookup:
    def test_qr_lookup_returns_bag_meta(self, client, seed):
        code = seed["bags"][0]
        r = client.get(
            f"{BASE_URL}/api/staff-app/qr/{code}?task_id={seed['task_id']}")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["qr_code"] == code
        assert d["status"] == "assigned"
        assert d["waste_type_id"] == seed["waste_type_id"]

    def test_qr_lookup_unknown_code(self, client, seed):
        r = client.get(
            f"{BASE_URL}/api/staff-app/qr/TEST187NOPE?task_id={seed['task_id']}")
        assert r.status_code in (400, 404)


# ── multi-select shared-weight collect (regression Iter 170) ──
class TestCollectBulk:
    def test_start_then_bulk_collect(self, client, seed):
        tid = seed["task_id"]
        r = client.post(f"{BASE_URL}/api/staff-app/tasks/{tid}/start")
        assert r.status_code == 200, r.text
        body = {"items": [{"qr_code": seed["bags"][0], "weight_kg": 1.5},
                          {"qr_code": seed["bags"][1], "weight_kg": 1.5}],
                "latitude": 8.5241, "longitude": 76.9366}
        r = client.post(f"{BASE_URL}/api/staff-app/tasks/{tid}/collect-bulk", json=body)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["collected_count"] == 2
        assert float(d["total_weight_kg"]) == 3.0
        # verify persistence: context hydrates collected bags
        ctx = client.get(
            f"{BASE_URL}/api/staff-app/tasks/{tid}/collection-context").json()
        codes = [b["qr_code"] for b in ctx["collected_bags"]]
        assert seed["bags"][0] in codes and seed["bags"][1] in codes
        # bags no longer in-house
        cb = client.get(f"{BASE_URL}/api/staff-app/tasks/{tid}/customer-bags").json()
        assert seed["bags"][0] not in [b["qr_code"] for b in cb["in_house"]]


# ── draft-invoice with repeated extra_charge_ids ──
class TestDraftInvoiceExtras:
    def test_repeated_extra_ids_create_three_lines(self, client, seed):
        tid = seed["task_id_b"]
        client.post(f"{BASE_URL}/api/staff-app/tasks/{tid}/start")
        # collect two bags on this task so waste lines exist
        code = seed["bags"][2]
        r = client.post(f"{BASE_URL}/api/staff-app/tasks/{tid}/collect-bulk",
                        json={"items": [{"qr_code": code, "weight_kg": 5.0}],
                              "latitude": 8.5241, "longitude": 76.9366})
        assert r.status_code == 200, r.text
        payload = {
            "bag_type": "qr",
            "primary": {"package_id": seed["package_id"],
                        "waste_category": seed["category"],
                        "waste_lines": [{"waste_type_id": seed["waste_type_id"],
                                          "quantity_kg": 5.0, "qr_code": code,
                                          "manual": False}]},
            "cross_sells": [],
            "extra_charge_ids": [seed["extra_1"]] * 3 + [seed["extra_2"]],
            "notes": "TEST187 stepper repeats",
            "distance_km": 0,
            "latitude": 8.5241, "longitude": 76.9366,
        }
        r = client.post(f"{BASE_URL}/api/staff-app/tasks/{tid}/draft-invoice",
                        json=payload)
        assert r.status_code == 200, r.text
        inv = r.json()
        assert inv.get("invoice_no")
        items = inv.get("items") or []
        ex1_lines = [i for i in items
                     if "night_visit" in str(i.get("label", ""))]
        ex2_lines = [i for i in items
                     if "heavy_lift" in str(i.get("label", ""))]
        assert len(ex1_lines) == 3, f"expected 3 repeat lines, got {len(ex1_lines)}"
        assert len(ex2_lines) == 1
        assert sum(float(i["amount"]) for i in ex1_lines) == 150.0
        # excess: 5kg collected, 2kg allowed, 20/kg → 60 + pkg 500 + extras 180
        subtotal = float(inv["subtotal"])
        assert subtotal == pytest.approx(500 + 60 + 150 + 30, abs=0.01), items
        assert inv["success"] is True
        # NOTE: response has no "status" key, but the FE reads r.data.status
        # === "draft" to pick the toast copy → always says "issued".
        assert "status" not in inv, "FE toast logic can now use status"
