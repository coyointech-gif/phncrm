"""Iter 47 backend tests:
1. GET/PUT /api/finance/draft-invoices/{iid} — office edit-draft UI backend.
2. PUT /api/finance/settings accepts allow_non_qr_categories.
3. GET /api/staff-app/tasks/{tid}/collection-context returns non_qr_allowed
   + non_qr_categories keys (with tenant seed).
4. POST /api/staff-app/tasks/{tid}/draft-invoice accepts bag_type='mixed'.
"""
import os
import asyncio
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from pymongo import MongoClient

from conftest import TEST_JWT_SECRET as JWT_SECRET, TEST_TENANT_ID as TENANT_ID

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
MONGO_URL = os.environ.get("MONGO_URL")
DB_NAME = os.environ.get("DB_NAME") or "test_database"

STAFF_PHONE = "9447739059"
TASK_ID = "17fa39f8-3636-414b-8249-f44cc59695d8"


# ── admin JWT via direct sign (bypass 2FA) ─────────────────────────
@pytest.fixture(scope="module")
def mongo_db():
    client = MongoClient(MONGO_URL)
    return client[DB_NAME]


@pytest.fixture(scope="module")
def admin_token(mongo_db):
    u = (mongo_db.users.find_one({"email": "hello.reactdm@gmail.com"})
         or mongo_db.users.find_one({"role": "superadmin"})
         or mongo_db.users.find_one({"role": "admin"}))
    if not u:
        pytest.skip("No admin user seeded")
    payload = {
        "sub": u["id"], "email": u["email"], "role": u["role"],
        "tenant_id": u.get("tenant_id", TENANT_ID), "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(hours=2),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


@pytest.fixture(scope="module")
def admin_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}",
            "Content-Type": "application/json"}


# ── field staff token ──────────────────────────────────────────────
@pytest.fixture(scope="module")
def staff_token(mongo_db):
    mongo_db.field_staff.update_one({"phone": STAFF_PHONE},
                                    {"$set": {"device_id": None}})
    r = requests.post(f"{API}/public/staff/login/otp", json={"phone": STAFF_PHONE})
    assert r.status_code == 200, r.text
    otp = r.json()["dev_otp"]
    r = requests.post(f"{API}/public/staff/login/verify",
                      json={"phone": STAFF_PHONE, "otp": otp,
                            "device_id": "iter47-test"})
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def staff_headers(staff_token):
    return {"Authorization": f"Bearer {staff_token}"}


# ── 1) PUT /finance/settings — allow_non_qr_categories persists ───
class TestFinanceSettingsNonQrCats:
    def test_put_settings_stores_allow_non_qr_categories(
            self, admin_headers, mongo_db):
        # Read current settings to preserve required fields
        r = requests.get(f"{API}/finance/settings", headers=admin_headers)
        assert r.status_code == 200, r.text
        cur = r.json()
        payload = {**cur, "allow_non_qr_categories": ["D-BMW"]}
        # Drop keys not in the SettingsIn model
        for k in list(payload.keys()):
            if k in ("_id", "tenant_id", "updated_at", "updated_by"):
                payload.pop(k)
        r = requests.put(f"{API}/finance/settings", json=payload,
                         headers=admin_headers)
        assert r.status_code == 200, r.text
        # Verify persistence in DB
        fs = mongo_db.finance_settings.find_one({"tenant_id": TENANT_ID})
        assert fs is not None
        assert "D-BMW" in (fs.get("allow_non_qr_categories") or [])

    def test_get_settings_returns_allow_non_qr_categories(self, admin_headers):
        r = requests.get(f"{API}/finance/settings", headers=admin_headers)
        assert r.status_code == 200
        assert "allow_non_qr_categories" in r.json()
        assert "D-BMW" in r.json()["allow_non_qr_categories"]


# ── 2) collection-context returns non_qr_allowed / non_qr_categories
class TestCollectionContextNonQr:
    def test_context_returns_non_qr_keys(self, staff_headers, mongo_db):
        # Ensure seed row is present
        mongo_db.finance_settings.update_one(
            {"tenant_id": TENANT_ID},
            {"$set": {"allow_non_qr_categories": ["D-BMW"]}},
            upsert=True,
        )
        r = requests.get(f"{API}/staff-app/tasks/{TASK_ID}/collection-context",
                         headers=staff_headers)
        assert r.status_code == 200, r.text
        ctx = r.json()
        assert "non_qr_allowed" in ctx
        assert "non_qr_categories" in ctx
        assert isinstance(ctx["non_qr_categories"], list)
        # Task is on RED STAR (D-BMW) package → allow-listed → true
        assert ctx["non_qr_allowed"] is True
        assert "D-BMW" in ctx["non_qr_categories"]

    def test_context_false_when_allowlist_empty(self, staff_headers, mongo_db):
        mongo_db.finance_settings.update_one(
            {"tenant_id": TENANT_ID},
            {"$set": {"allow_non_qr_categories": []}},
        )
        r = requests.get(f"{API}/staff-app/tasks/{TASK_ID}/collection-context",
                         headers=staff_headers)
        assert r.status_code == 200
        ctx = r.json()
        assert ctx["non_qr_allowed"] is False
        assert ctx["non_qr_categories"] == []
        # restore for downstream
        mongo_db.finance_settings.update_one(
            {"tenant_id": TENANT_ID},
            {"$set": {"allow_non_qr_categories": ["D-BMW"]}},
        )


# ── 3) GET + PUT /finance/draft-invoices/{iid} ─────────────────────
class TestDraftInvoiceEdit:
    @pytest.fixture(scope="class")
    def draft_id(self, mongo_db):
        inv = mongo_db.invoices.find_one(
            {"tenant_id": TENANT_ID, "status": "draft"},
            sort=[("created_at", -1)],
        )
        if not inv:
            pytest.skip("No draft invoice available for edit tests")
        return inv["id"]

    def test_get_draft_returns_prefill_shape(self, admin_headers, draft_id):
        r = requests.get(f"{API}/finance/draft-invoices/{draft_id}",
                         headers=admin_headers)
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ("invoice", "current_waste_lines", "current_extra_charge_ids",
                  "current_distance_km", "package", "included_types",
                  "extra_charges"):
            assert k in d, f"missing key {k}"
        assert d["invoice"]["id"] == draft_id
        assert isinstance(d["current_waste_lines"], list)

    def test_get_draft_404_unknown(self, admin_headers):
        r = requests.get(f"{API}/finance/draft-invoices/does-not-exist",
                         headers=admin_headers)
        assert r.status_code == 404

    def test_put_edit_draft_recomputes_totals(
            self, admin_headers, draft_id, mongo_db):
        # First fetch prefill
        r = requests.get(f"{API}/finance/draft-invoices/{draft_id}",
                         headers=admin_headers)
        assert r.status_code == 200
        pre = r.json()
        wl = pre["current_waste_lines"]
        if not wl:
            # synthesize one row from included_types if available
            inc = pre.get("included_types") or []
            if not inc:
                pytest.skip("Draft has no editable waste lines")
            wl = [{"waste_type_id": inc[0]["waste_type_id"],
                   "quantity_kg": 0.5}]
        # bump first weight by +0.1
        wl2 = [{"waste_type_id": w["waste_type_id"],
                "quantity_kg": float(w.get("quantity_kg") or 0) + 0.1}
               for w in wl]
        body = {
            "waste_lines": wl2, "product_lines": [],
            "extra_charge_ids": pre.get("current_extra_charge_ids") or [],
            "distance_km": float(pre.get("current_distance_km") or 0),
            "notes": "iter47 edit test",
        }
        r = requests.put(f"{API}/finance/draft-invoices/{draft_id}",
                         json=body, headers=admin_headers)
        assert r.status_code == 200, r.text
        updated = r.json()
        assert updated["id"] == draft_id
        assert "total" in updated
        assert "edited_at" in updated
        assert updated.get("edited_by")
        # Verify audit row
        a = mongo_db.audit_logs.find_one(
            {"target": draft_id, "action": "finance.invoice.edit_draft"},
            sort=[("created_at", -1)],
        )
        assert a is not None, "audit row for edit_draft not written"

    def test_put_rejects_non_draft(self, admin_headers, mongo_db):
        inv = mongo_db.invoices.find_one(
            {"tenant_id": TENANT_ID,
             "status": {"$nin": ["draft", "cancelled"]}},
            sort=[("created_at", -1)],
        )
        if not inv:
            pytest.skip("No non-draft invoice to test rejection")
        body = {"waste_lines": [], "product_lines": [],
                "extra_charge_ids": [], "distance_km": 0}
        r = requests.put(f"{API}/finance/draft-invoices/{inv['id']}",
                         json=body, headers=admin_headers)
        assert r.status_code == 400, f"expected 400 but got {r.status_code} {r.text}"


# ── 4) Staff draft-invoice accepts bag_type='mixed' ────────────────
class TestStaffDraftBagTypeMixed:
    def test_bag_type_mixed_accepted(self, staff_headers, mongo_db):
        # Fetch context to build a valid payload
        r = requests.get(f"{API}/staff-app/tasks/{TASK_ID}/collection-context",
                         headers=staff_headers)
        if r.status_code != 200:
            pytest.skip(f"context unavailable: {r.status_code}")
        ctx = r.json()
        inc = ctx.get("included_types") or []
        if not inc:
            pytest.skip("no included types on this task")
        # Need to know the package_id — read the task
        task = mongo_db.tasks.find_one({"id": TASK_ID}, {"_id": 0})
        sr = None
        if task and task.get("service_request_id"):
            sr = mongo_db.service_requests.find_one(
                {"id": task["service_request_id"]}, {"_id": 0})
        pkg_id = (sr or {}).get("package_id") or (task or {}).get("package_id")
        if not pkg_id:
            pytest.skip("cannot determine package_id for the task")
        payload = {
            "bag_type": "mixed",
            "primary": {
                "package_id": pkg_id,
                "waste_lines": [
                    {"waste_type_id": inc[0]["waste_type_id"],
                     "quantity_kg": 0.2, "manual": True},
                ],
            },
            "extra_charge_ids": [],
            "distance_km": 0,
            "notes": "iter47 mixed test",
        }
        r = requests.post(f"{API}/staff-app/tasks/{TASK_ID}/draft-invoice",
                          json=payload, headers=staff_headers)
        # Accept 200/201 OR the graceful 400 with reason (e.g., task state)
        assert r.status_code in (200, 201, 400), r.text
        if r.status_code in (200, 201):
            d = r.json()
            assert "invoice_id" in d or "id" in d
        else:
            # If it 400s, ensure the error is NOT specifically about bag_type
            assert "bag_type" not in r.text.lower(), \
                f"bag_type=mixed appears rejected: {r.text}"
