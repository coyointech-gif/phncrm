"""Iter203 — Customer tracking enrichment (GET /api/me/tasks/{id}/tracking).

Covers:
  * service_request enrichment: package_name/price/features, extra_charges,
    extra_charges_total, payable_total, invoice snapshot
  * vehicle block when task has assigned_vehicle_id
  * pending_scheduling=true path for SR with no task
  * auth / 404 handling
"""
import os

import pytest
import requests
from dotenv import dotenv_values

frontend_env = dotenv_values("/app/frontend/.env")
base_url = os.environ.get("REACT_APP_BACKEND_URL") or frontend_env.get("REACT_APP_BACKEND_URL")
if not base_url:
    raise RuntimeError("REACT_APP_BACKEND_URL missing")
BASE_URL = base_url.rstrip("/")

CUST_PHONE = "9019069059"
GOLDEN_SR = "af900cfd-ed98-42cd-b490-251bda25332a"   # SR2600198, SCHEDULED + task
GOLDEN_TASK = "65d7daca-abb9-45e1-8d35-6772f53deaa1"
NO_PKG_SR = "2fbdf09a-0b4c-4049-89df-8c2873977236"   # SR2600726
INVOICED_SR = "3ad9b4dd-23fc-474b-a765-313e87f23090"  # SR2600190 COMPLETED + invoice
INVOICED_TASK = "3e635303-81e9-477d-af3f-a5637c107dbe"


@pytest.fixture(scope="module")
def cust_session():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    r = s.post(f"{BASE_URL}/api/public/customer/login/otp",
               json={"phone": CUST_PHONE}, timeout=60)
    if r.status_code != 200:
        pytest.fail(f"customer OTP request failed {r.status_code}: {r.text[:300]}")
    otp = r.json().get("dev_otp")
    if not otp:
        pytest.fail(f"no dev_otp in OTP response: {r.text[:300]}")
    v = s.post(f"{BASE_URL}/api/public/customer/login/verify",
               json={"phone": CUST_PHONE, "otp": otp}, timeout=60)
    if v.status_code != 200:
        pytest.fail(f"customer OTP verify failed {v.status_code}: {v.text[:300]}")
    token = v.json().get("token")
    assert isinstance(token, str) and token
    s.headers.update({"Authorization": f"Bearer {token}"})
    return s


class TestTrackingAuth:
    """Auth + not-found behaviour"""

    def test_tracking_requires_auth(self):
        r = requests.get(f"{BASE_URL}/api/me/tasks/{GOLDEN_SR}/tracking", timeout=60)
        assert r.status_code in (401, 403), r.text[:300]

    def test_tracking_unknown_id_404(self, cust_session):
        r = cust_session.get(f"{BASE_URL}/api/me/tasks/does-not-exist-203/tracking", timeout=60)
        assert r.status_code == 404
        assert "not found" in r.json().get("detail", "").lower()


class TestTrackingBySrId:
    """SR id passed directly (no task doc with that id) -> pending_scheduling path"""

    def test_golden_sr_pending_path_enriched(self, cust_session):
        # Iter 203 fix: this SR has a task_id, so calling /me/tasks/{sr_id}
        # now resolves through sr.task_id to the FULL task payload (not
        # pending_scheduling). The enrichment fields must still be present.
        r = cust_session.get(f"{BASE_URL}/api/me/tasks/{GOLDEN_SR}/tracking", timeout=60)
        assert r.status_code == 200, r.text[:400]
        d = r.json()
        sr = d.get("service_request")
        assert sr, "service_request missing from payload"
        assert "_id" not in sr
        assert sr["id"] == GOLDEN_SR
        assert sr.get("request_no")
        # If this SR has a task_id, tracking must resolve to it — no
        # more "Awaiting scheduling" for scheduled SRs on the SR-id
        # detail route.
        if sr.get("task_id"):
            assert d.get("task") is not None, "SR has task_id but tracking returned pending"
            assert d.get("pending_scheduling") is not True
        # enrichment fields must always be present
        assert "extra_charges_total" in sr
        assert "payable_total" in sr
        # golden SR has package RED STAR
        assert sr.get("package_name"), "package_name not enriched"
        assert isinstance(sr.get("package_price"), (int, float))
        assert isinstance(sr.get("package_features"), list)

    def test_extra_charges_shape(self, cust_session):
        r = cust_session.get(f"{BASE_URL}/api/me/tasks/{GOLDEN_SR}/tracking", timeout=60)
        sr = r.json()["service_request"]
        for ec in (sr.get("extra_charges") or []):
            assert set(["id", "label", "amount"]).issubset(ec.keys())
            assert isinstance(ec["amount"], (int, float))
        total = round(sum(ec["amount"] for ec in (sr.get("extra_charges") or [])), 2)
        assert sr["extra_charges_total"] == total
        assert sr["payable_total"] == round(
            float(sr.get("package_price") or 0) + total, 2)

    def test_sr_without_package_still_enriched(self, cust_session):
        r = cust_session.get(f"{BASE_URL}/api/me/tasks/{NO_PKG_SR}/tracking", timeout=60)
        if r.status_code == 404:
            pytest.skip("SR2600726 not owned by this customer")
        assert r.status_code == 200, r.text[:300]
        sr = r.json().get("service_request")
        assert sr and sr["id"] == NO_PKG_SR
        # Iter 203 fix intentional: payable_total is None when the SR has
        # no package, no extras and no quote (prevents misleading ₹0 in
        # the mobile UI). Non-None only when at least one line contributes.
        assert sr.get("payable_total") is None
        assert sr.get("extra_charges_total") == 0


class TestTrackingByTaskId:
    """Task id -> task + staff + vehicle + enriched SR"""

    def test_task_tracking_payload(self, cust_session):
        r = cust_session.get(f"{BASE_URL}/api/me/tasks/{GOLDEN_TASK}/tracking", timeout=60)
        assert r.status_code == 200, r.text[:400]
        d = r.json()
        task = d.get("task")
        assert task, "task missing"
        assert task["id"] == GOLDEN_TASK
        assert "_id" not in task
        assert d.get("pending_scheduling") is None
        sr = d.get("service_request")
        assert sr, "service_request not attached to task tracking"
        assert sr.get("package_name")
        assert "payable_total" in sr
        # staff / vehicle are optional but must be well-formed when present
        if d.get("staff"):
            assert "name" in d["staff"]
            assert "_id" not in d["staff"]
        if d.get("vehicle"):
            assert "_id" not in d["vehicle"]
            assert ("vehicle_no" in d["vehicle"]) or ("registration_no" in d["vehicle"])

    def test_vehicle_block_present(self, cust_session):
        """Task INVOICED_TASK has assigned_vehicle_id -> vehicle block required."""
        r = cust_session.get(f"{BASE_URL}/api/me/tasks/{INVOICED_TASK}/tracking", timeout=60)
        assert r.status_code == 200, r.text[:300]
        veh = r.json().get("vehicle")
        assert veh, "vehicle block missing although task has assigned_vehicle_id"
        assert veh.get("vehicle_no")
        assert "type" in veh and "capacity_kg" in veh
        assert "_id" not in veh

    def test_invoice_snapshot_when_linked(self, cust_session):
        r = cust_session.get(f"{BASE_URL}/api/me/tasks/{INVOICED_TASK}/tracking", timeout=60)
        assert r.status_code == 200, r.text[:300]
        sr = r.json().get("service_request") or {}
        assert sr.get("invoice_id"), "expected linked invoice on SR2600190"
        inv = sr.get("invoice")
        assert inv, "invoice_id set but invoice snapshot missing"
        assert inv.get("invoice_no")
        assert inv.get("id") == sr["invoice_id"]
        assert "_id" not in inv
        assert isinstance(inv.get("total"), (int, float))
        assert inv.get("payment_status") in ("paid", "unpaid", "partial", None)

    def test_staff_eta_and_distance(self, cust_session):
        r = cust_session.get(f"{BASE_URL}/api/me/tasks/{GOLDEN_TASK}/tracking", timeout=60)
        d = r.json()
        assert d.get("staff"), "staff missing though task has assigned_staff_id"
        assert d["staff"].get("name")
        if d.get("staff_location"):
            assert d.get("eta_minutes") is not None
            assert d.get("distance_km") is not None


class TestMeRequestsList:
    """/api/me/requests list enrichment used by SrRow cards"""

    def test_list_rows_have_amount_fields(self, cust_session):
        r = cust_session.get(f"{BASE_URL}/api/me/service-requests", timeout=60)
        assert r.status_code == 200, r.text[:300]
        rows = r.json()
        assert isinstance(rows, list)
        if not rows:
            pytest.skip("no SRs for this customer")
        for row in rows[:10]:
            assert "_id" not in row
            assert row.get("id")
            assert ("payable_total" in row) or ("quote_amount" in row), row.keys()
