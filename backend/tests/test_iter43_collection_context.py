"""Iter 43 — Field Staff Collection Context + enriched QR resolve.

Covers:
  * GET /staff-app/tasks/{tid}/collection-context — one-shot fetch schema.
  * GET /staff-app/qr/{code}?task_id=... — customer + package enrichment.
  * /qr/{code} rejects when QR belongs to a different customer than the task.
"""
import os
import uuid
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
assert BASE_URL
API = f"{BASE_URL}/api"
TENANT_ID = os.environ.get("TEST_TENANT_ID", "tenant_rescigo_default")
STAFF_PHONE = "9447739059"
SAMPLE_TASK_ID = "17fa39f8-3636-414b-8249-f44cc59695d8"
SAMPLE_QR = "RB000020"


def _mongo():
    return MongoClient(os.environ["MONGO_URL"].strip().strip('"'))[
        os.environ["DB_NAME"].strip().strip('"')
    ]


def _hdr(t):
    return {"Authorization": f"Bearer {t}", "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def staff_token():
    db = _mongo()
    st = db.field_staff.find_one({"phone": STAFF_PHONE, "tenant_id": TENANT_ID})
    if not st:
        pytest.skip(f"staff {STAFF_PHONE} not in DB")
    device_id = f"iter43-{uuid.uuid4().hex[:8]}"
    db.field_staff.update_one({"id": st["id"]}, {"$unset": {"device_id": ""}})
    r = requests.post(f"{API}/public/staff/login/otp",
                      json={"phone": STAFF_PHONE}, timeout=15)
    if r.status_code != 200:
        pytest.skip(f"otp start: {r.status_code} {r.text}")
    otp = r.json().get("dev_otp")
    if not otp:
        pytest.skip("no dev_otp returned")
    v = requests.post(f"{API}/public/staff/login/verify",
                      json={"phone": STAFF_PHONE, "otp": otp,
                            "device_id": device_id}, timeout=15)
    if v.status_code != 200:
        pytest.skip(f"otp verify: {v.status_code} {v.text}")
    return v.json()["token"]


@pytest.fixture(scope="module")
def staff_headers(staff_token):
    return _hdr(staff_token)


# ================ /collection-context ================
class TestCollectionContext:
    def test_schema_and_task_ownership(self, staff_headers):
        r = requests.get(
            f"{API}/staff-app/tasks/{SAMPLE_TASK_ID}/collection-context",
            headers=staff_headers, timeout=20,
        )
        assert r.status_code == 200, r.text
        j = r.json()
        # Top-level keys
        for k in ("task", "customer", "service_request", "package",
                  "included_types", "assigned_bags", "collected_bags",
                  "extra_charges", "use_qr_bags", "invoice_verification_required"):
            assert k in j, f"missing top-level key {k}"
        # task
        assert j["task"]["id"] == SAMPLE_TASK_ID
        # customer + LSGD/ward hydration
        cu = j["customer"]
        assert cu is not None
        assert cu.get("name")
        # These keys are always injected by the endpoint (may be None)
        assert "lsgd_name" in cu
        assert "ward_name" in cu

    def test_included_types_and_use_qr(self, staff_headers):
        j = requests.get(
            f"{API}/staff-app/tasks/{SAMPLE_TASK_ID}/collection-context",
            headers=staff_headers, timeout=20,
        ).json()
        # Package
        pkg = j.get("package")
        assert pkg and pkg.get("id")
        # Included types populated
        it = j["included_types"]
        assert isinstance(it, list) and len(it) >= 1, f"included_types empty: {it}"
        row = it[0]
        for k in ("waste_type_id", "waste_name", "category",
                  "allowed_quantity_kg", "excess_rate_per_kg"):
            assert k in row, f"included_types row missing {k}"
        # use_qr_bags derived from assigned bags — sample task has 52
        assert j["use_qr_bags"] is True
        assert isinstance(j["assigned_bags"], list)
        assert len(j["assigned_bags"]) >= 1
        # invoice_verification_required present as bool
        assert isinstance(j["invoice_verification_required"], bool)

    def test_returns_404_for_unowned_task(self, staff_headers):
        r = requests.get(
            f"{API}/staff-app/tasks/does-not-exist-xyz/collection-context",
            headers=staff_headers, timeout=15,
        )
        assert r.status_code == 404

    def test_unauth_rejected(self):
        r = requests.get(
            f"{API}/staff-app/tasks/{SAMPLE_TASK_ID}/collection-context", timeout=10,
        )
        assert r.status_code in (401, 403)


# ================ /qr/{code} enrichment ================
class TestQrEnrichment:
    def test_qr_returns_customer_and_package(self, staff_headers):
        r = requests.get(
            f"{API}/staff-app/qr/{SAMPLE_QR}?task_id={SAMPLE_TASK_ID}",
            headers=staff_headers, timeout=15,
        )
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["qr_code"] == SAMPLE_QR
        # Enrichment fields per iter43
        assert "customer" in j and j["customer"] is not None
        assert j["customer"].get("id")
        assert j["customer"].get("name")
        # package snapshot — enrichment field must be present in the schema
        # (may be None if the customer's package_id is stale — flagged as a bug)
        assert "package" in j
        # Warn if package hydration returns None even though the customer
        # has a package_id pointing to an existing package.
        db = _mongo()
        cu = db.customers.find_one({"id": j["customer"]["id"]}, {"_id": 0, "package_id": 1})
        if cu and cu.get("package_id"):
            pk = db.packages.find_one({"id": cu["package_id"]}, {"_id": 0, "id": 1})
            if pk:
                assert j["package"] is not None, (
                    "/qr package enrichment returned None despite customer.package_id being valid"
                )
        # bag descriptors
        assert "color" in j
        assert "bag_type" in j

    def test_qr_rejects_wrong_customer(self, staff_headers):
        """Find any QR bag whose customer_id != sample task's customer_id and
        assert 400 when task_id=SAMPLE_TASK_ID is enforced."""
        db = _mongo()
        t = db.tasks.find_one({"id": SAMPLE_TASK_ID}, {"_id": 0, "customer_id": 1})
        if not t:
            pytest.skip("sample task not in DB")
        other_qr = db.qr_bags.find_one(
            {"tenant_id": TENANT_ID,
             "customer_id": {"$ne": t["customer_id"], "$exists": True},
             "status": {"$in": ["generated", "assigned", "delivered"]}},
            {"_id": 0, "qr_code": 1},
        )
        if not other_qr:
            pytest.skip("no other-customer QR bag available")
        r = requests.get(
            f"{API}/staff-app/qr/{other_qr['qr_code']}?task_id={SAMPLE_TASK_ID}",
            headers=staff_headers, timeout=15,
        )
        assert r.status_code == 400, r.text
        assert "different customer" in r.text.lower()

    def test_qr_404_for_unknown_code(self, staff_headers):
        r = requests.get(
            f"{API}/staff-app/qr/RB999999999?task_id={SAMPLE_TASK_ID}",
            headers=staff_headers, timeout=10,
        )
        assert r.status_code == 404
