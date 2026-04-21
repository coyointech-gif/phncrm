"""Backend regression for Modules 4 (CRM), 13 (Analytics), 14 (Certificates),
15 (System Settings), 16 (Franchise). Iteration 4."""
import os
import uuid
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://rescigo-master-panel.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

ADMIN = ("admin@rescigo.health", "Admin@123")
OFFICE = ("office@rescigo.health", "Office@123")


def _login(email, pw):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=15)
    assert r.status_code == 200, r.text
    d = r.json()
    return d.get("access_token") or d.get("token")


@pytest.fixture(scope="module")
def admin_token():
    return _login(*ADMIN)


@pytest.fixture(scope="module")
def office_token():
    return _login(*OFFICE)


@pytest.fixture(scope="module")
def h_admin(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


@pytest.fixture(scope="module")
def h_office(office_token):
    return {"Authorization": f"Bearer {office_token}"}


# ============================= Module 4: CRM Leads =============================
class TestLeads:
    _lead_id = None
    _phone = f"90{uuid.uuid4().int % 100000000:08d}"

    def test_01_create_lead(self, h_admin):
        payload = {"name": "TEST_Lead_M4", "phone": self._phone,
                   "email": "lead@test.com", "source": "website", "notes": "hi"}
        r = requests.post(f"{API}/leads", json=payload, headers=h_admin, timeout=15)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["name"] == "TEST_Lead_M4"
        assert d["status"] == "new"
        assert "id" in d
        TestLeads._lead_id = d["id"]

    def test_02_duplicate_phone_rejected(self, h_admin):
        r = requests.post(f"{API}/leads",
                          json={"name": "dup", "phone": self._phone},
                          headers=h_admin, timeout=15)
        assert r.status_code == 400

    def test_03_list_leads(self, h_admin):
        r = requests.get(f"{API}/leads", headers=h_admin, timeout=15)
        assert r.status_code == 200
        leads = r.json()
        assert any(l["id"] == TestLeads._lead_id for l in leads)

    def test_04_pipeline(self, h_admin):
        r = requests.get(f"{API}/leads/pipeline", headers=h_admin, timeout=15)
        assert r.status_code == 200
        rows = r.json()
        statuses = {r["status"] for r in rows}
        assert {"new", "contacted", "interested", "converted", "lost"}.issubset(statuses)
        new_row = next(r for r in rows if r["status"] == "new")
        assert new_row["count"] >= 1

    def test_05_status_transitions(self, h_admin):
        for s in ["contacted", "interested", "converted"]:
            r = requests.post(f"{API}/leads/{TestLeads._lead_id}/status",
                              json={"status": s, "note": f"moved to {s}"},
                              headers=h_admin, timeout=15)
            assert r.status_code == 200, f"{s}: {r.text}"
        # verify
        leads = requests.get(f"{API}/leads", headers=h_admin, timeout=15).json()
        lead = next(l for l in leads if l["id"] == TestLeads._lead_id)
        assert lead["status"] == "converted"

    def test_06_invalid_status(self, h_admin):
        r = requests.post(f"{API}/leads/{TestLeads._lead_id}/status",
                          json={"status": "bogus"}, headers=h_admin, timeout=15)
        assert r.status_code == 400

    def test_07_delete_lead(self, h_admin):
        r = requests.delete(f"{API}/leads/{TestLeads._lead_id}", headers=h_admin, timeout=15)
        assert r.status_code == 200
        leads = requests.get(f"{API}/leads", headers=h_admin, timeout=15).json()
        assert not any(l["id"] == TestLeads._lead_id for l in leads)


# ============================= Module 4: CRM Tickets =============================
class TestTickets:
    _ticket_id = None

    def test_01_create_walkin_ticket(self, h_admin):
        r = requests.post(f"{API}/tickets",
                          json={"customer_name": "TEST_Walkin_Ticket",
                                "phone": "9999999999",
                                "issue": "Missed pickup on Monday",
                                "priority": "high"},
                          headers=h_admin, timeout=15)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["ticket_no"].startswith("TKT-")
        assert d["status"] == "open"
        TestTickets._ticket_id = d["id"]

    def test_02_missing_customer_rejected(self, h_admin):
        r = requests.post(f"{API}/tickets",
                          json={"issue": "no customer", "priority": "low"},
                          headers=h_admin, timeout=15)
        assert r.status_code == 400

    def test_03_list_tickets(self, h_admin):
        r = requests.get(f"{API}/tickets", headers=h_admin, timeout=15)
        assert r.status_code == 200
        assert any(t["id"] == TestTickets._ticket_id for t in r.json())

    def test_04_transition_open_to_closed(self, h_admin):
        for s in ["in_progress", "resolved", "closed"]:
            r = requests.put(f"{API}/tickets/{TestTickets._ticket_id}",
                             json={"status": s}, headers=h_admin, timeout=15)
            assert r.status_code == 200, f"{s}: {r.text}"
        # verify final
        tickets = requests.get(f"{API}/tickets", headers=h_admin, timeout=15).json()
        t = next(x for x in tickets if x["id"] == TestTickets._ticket_id)
        assert t["status"] == "closed"
        assert "resolved_at" in t and "closed_at" in t


# ============================= Module 13: Analytics =============================
class TestAnalytics:
    def test_01_overview(self, h_admin):
        r = requests.get(f"{API}/analytics/overview", headers=h_admin, timeout=15)
        assert r.status_code == 200
        d = r.json()
        for k in ["customers", "approved_customers", "tasks_total", "completion_rate",
                  "revenue", "waste_kg", "leads_total", "tickets_open"]:
            assert k in d, f"missing {k}"
        assert isinstance(d["completion_rate"], (int, float))

    def test_02_operations(self, h_admin):
        r = requests.get(f"{API}/analytics/operations?days=30", headers=h_admin, timeout=15)
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_03_staff(self, h_admin):
        r = requests.get(f"{API}/analytics/staff", headers=h_admin, timeout=15)
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_04_customer(self, h_admin):
        r = requests.get(f"{API}/analytics/customer", headers=h_admin, timeout=15)
        assert r.status_code == 200
        d = r.json()
        assert "by_status" in d and "by_type" in d and "top_customers" in d

    def test_05_waste(self, h_admin):
        r = requests.get(f"{API}/analytics/waste", headers=h_admin, timeout=15)
        assert r.status_code == 200
        d = r.json()
        assert "total_kg" in d and "total_co2_kg" in d and "breakdown" in d

    def test_06_compliance(self, h_admin):
        r = requests.get(f"{API}/analytics/compliance", headers=h_admin, timeout=15)
        assert r.status_code == 200
        d = r.json()
        for k in ["service_compliance_pct", "missed_task_pct", "manual_scan_pct",
                  "reconciliation_mismatch_pct", "total_fraud_alerts"]:
            assert k in d

    @pytest.mark.parametrize("report", ["customers", "invoices", "tasks"])
    def test_07_export_csv(self, h_admin, report):
        r = requests.get(f"{API}/analytics/export?report={report}", headers=h_admin, timeout=15)
        assert r.status_code == 200
        assert "text/csv" in r.headers.get("content-type", "")
        assert r.text  # non-empty


# ============================= Module 14: Certificates =============================
class TestCertificates:
    _cid = None
    _cert_no = None
    _customer_id = None

    def test_00_seed_approved_customer(self, h_admin):
        # fetch first approved customer; create if none
        r = requests.get(f"{API}/customers?status=approved", headers=h_admin, timeout=15)
        assert r.status_code == 200
        rows = r.json() if isinstance(r.json(), list) else r.json().get("items", [])
        if rows:
            TestCertificates._customer_id = rows[0]["id"]
            return
        # else create
        payload = {"name": "TEST_CertCust", "phone": f"88{uuid.uuid4().int % 100000000:08d}",
                   "customer_type": "residential", "address": "Test",
                   "latitude": 12.97, "longitude": 77.59}
        cr = requests.post(f"{API}/customers", json=payload, headers=h_admin, timeout=15)
        assert cr.status_code in (200, 201), cr.text
        cid = cr.json()["id"]
        # approve
        ar = requests.post(f"{API}/customers/{cid}/approve", headers=h_admin, timeout=15)
        assert ar.status_code == 200
        TestCertificates._customer_id = cid

    def test_01_generate(self, h_admin):
        assert TestCertificates._customer_id
        # use random period to avoid idempotency collision
        yr = 2024
        start = f"{yr}-01-01"
        end = f"{yr}-12-31"
        r = requests.post(f"{API}/certificates/generate",
                          json={"customer_id": TestCertificates._customer_id,
                                "period_start": start, "period_end": end},
                          headers=h_admin, timeout=20)
        if r.status_code == 400 and "already exists" in r.text:
            # find existing
            lr = requests.get(f"{API}/certificates?customer_id={TestCertificates._customer_id}",
                              headers=h_admin, timeout=15)
            certs = lr.json()
            c = next(c for c in certs if c["period_start"] == start and c["period_end"] == end)
            TestCertificates._cid = c["id"]
            TestCertificates._cert_no = c["cert_no"]
            return
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["cert_no"].startswith("RSG-CERT-")
        assert "total_kg" in d and "total_co2_kg" in d
        TestCertificates._cid = d["id"]
        TestCertificates._cert_no = d["cert_no"]

    def test_02_list(self, h_admin):
        r = requests.get(f"{API}/certificates", headers=h_admin, timeout=15)
        assert r.status_code == 200
        assert any(c["cert_no"] == TestCertificates._cert_no for c in r.json())

    def test_03_pdf_download(self, h_admin):
        r = requests.get(f"{API}/certificates/{TestCertificates._cid}/pdf",
                         headers=h_admin, timeout=30)
        assert r.status_code == 200
        assert r.headers.get("content-type") == "application/pdf"
        assert r.content[:4] == b"%PDF"

    def test_04_verify_public_no_auth(self):
        r = requests.get(f"{API}/certificates/verify/{TestCertificates._cert_no}", timeout=15)
        assert r.status_code == 200
        d = r.json()
        assert d["verified"] is True
        assert d["cert_no"] == TestCertificates._cert_no

    def test_05_verify_unknown(self):
        r = requests.get(f"{API}/certificates/verify/BOGUS-CERT-NO", timeout=15)
        assert r.status_code == 404


# ============================= Module 15: System Settings =============================
class TestSettings:
    _key_id = None

    def test_01_tenant_get_put(self, h_admin):
        r = requests.get(f"{API}/settings/tenant", headers=h_admin, timeout=15)
        assert r.status_code == 200
        pu = requests.put(f"{API}/settings/tenant",
                          json={"support_email": "support@test.com",
                                "timezone": "Asia/Kolkata", "currency": "INR"},
                          headers=h_admin, timeout=15)
        assert pu.status_code == 200
        r2 = requests.get(f"{API}/settings/tenant", headers=h_admin, timeout=15)
        assert r2.json().get("support_email") == "support@test.com"

    def test_02_features_get_put(self, h_admin):
        r = requests.get(f"{API}/settings/features", headers=h_admin, timeout=15)
        assert r.status_code == 200
        feats = r.json()
        assert "crm" in feats
        # toggle
        pu = requests.put(f"{API}/settings/features",
                          json={"features": {"government_portal": True}},
                          headers=h_admin, timeout=15)
        assert pu.status_code == 200
        r2 = requests.get(f"{API}/settings/features", headers=h_admin, timeout=15)
        assert r2.json()["government_portal"] is True

    def test_03_security_get_put(self, h_admin):
        r = requests.get(f"{API}/settings/security", headers=h_admin, timeout=15)
        assert r.status_code == 200
        pu = requests.put(f"{API}/settings/security",
                          json={"password_min_length": 10, "session_hours": 8,
                                "max_failed_attempts": 5, "lockout_minutes": 20,
                                "enforce_device_binding": True},
                          headers=h_admin, timeout=15)
        assert pu.status_code == 200
        r2 = requests.get(f"{API}/settings/security", headers=h_admin, timeout=15).json()
        assert r2["password_min_length"] == 10

    def test_04_api_keys_crud_and_masked(self, h_admin):
        # add
        r = requests.post(f"{API}/settings/api-keys",
                          json={"provider": "twilio", "key_name": "test_api_key",
                                "value": "sk_abc123456789XYZSECRET"},
                          headers=h_admin, timeout=15)
        assert r.status_code == 200
        lr = requests.get(f"{API}/settings/api-keys", headers=h_admin, timeout=15)
        assert lr.status_code == 200
        rows = lr.json()
        k = next((r for r in rows if r["provider"] == "twilio" and r["key_name"] == "test_api_key"), None)
        assert k is not None
        assert "masked" in k and "…" in k["masked"]
        # plain value NOT present
        assert "value" not in k
        assert "sk_abc123" not in k["masked"] or k["masked"].startswith("sk_a")
        TestSettings._key_id = k["id"]

    def test_05_api_key_delete(self, h_admin):
        r = requests.delete(f"{API}/settings/api-keys/{TestSettings._key_id}",
                            headers=h_admin, timeout=15)
        assert r.status_code == 200

    def test_06_backup_snapshot(self, h_admin):
        r = requests.post(f"{API}/settings/backup/snapshot", headers=h_admin, timeout=20)
        assert r.status_code == 200
        d = r.json()
        assert "counts" in d and "total_records" in d
        lr = requests.get(f"{API}/settings/backup/snapshots", headers=h_admin, timeout=15)
        assert lr.status_code == 200
        assert any(s["id"] == d["id"] for s in lr.json())

    def test_07_roles_matrix(self, h_admin):
        r = requests.get(f"{API}/settings/roles", headers=h_admin, timeout=15)
        assert r.status_code == 200
        d = r.json()
        assert "roles" in d and "permissions" in d
        keys = {r["key"] for r in d["roles"]}
        assert {"superadmin", "admin", "manager", "office_staff"}.issubset(keys)

    def test_08_office_staff_blocked(self, h_office):
        # GET tenant allowed (read for any authed user)
        # PUT tenant forbidden
        r = requests.put(f"{API}/settings/tenant",
                         json={"support_email": "evil@test.com"},
                         headers=h_office, timeout=15)
        assert r.status_code in (401, 403), f"expected 401/403, got {r.status_code}"
        # api-keys listing requires admin
        r2 = requests.get(f"{API}/settings/api-keys", headers=h_office, timeout=15)
        assert r2.status_code in (401, 403)


# ============================= Module 16: Franchise =============================
class TestFranchise:
    _fid = None
    _ward_id = None
    _cust_id = None

    def test_00_prep_ward(self, h_admin):
        # try to find existing ward
        r = requests.get(f"{API}/master/wards", headers=h_admin, timeout=15)
        if r.status_code == 200 and r.json():
            TestFranchise._ward_id = r.json()[0]["id"]
        else:
            # create ward
            cr = requests.post(f"{API}/master/wards",
                               json={"name": f"TEST_Ward_{uuid.uuid4().hex[:6]}",
                                     "code": f"TW{uuid.uuid4().hex[:4].upper()}"},
                               headers=h_admin, timeout=15)
            if cr.status_code in (200, 201):
                TestFranchise._ward_id = cr.json().get("id")
        # acceptable if no ward endpoint — franchise creation with empty wards still works

    def test_01_create(self, h_admin):
        wards = [TestFranchise._ward_id] if TestFranchise._ward_id else []
        r = requests.post(f"{API}/franchise",
                          json={"name": f"TEST_Franchise_{uuid.uuid4().hex[:6]}",
                                "contact_person": "Alice",
                                "phone": "9000011111",
                                "email": "f@test.com",
                                "territory_ward_ids": wards,
                                "revenue_share_pct": 70.0,
                                "status": "active"},
                          headers=h_admin, timeout=15)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["revenue_share_pct"] == 70.0
        TestFranchise._fid = d["id"]

    def test_02_list_with_counts(self, h_admin):
        r = requests.get(f"{API}/franchise", headers=h_admin, timeout=15)
        assert r.status_code == 200
        rows = r.json()
        f = next((x for x in rows if x["id"] == TestFranchise._fid), None)
        assert f is not None
        assert "ward_count" in f and "customer_count" in f
        assert f["ward_count"] == (1 if TestFranchise._ward_id else 0)

    def test_03_status_toggle(self, h_admin):
        r = requests.post(f"{API}/franchise/{TestFranchise._fid}/status",
                          json={"status": "suspended", "note": "test"},
                          headers=h_admin, timeout=15)
        assert r.status_code == 200
        # reactivate
        r2 = requests.post(f"{API}/franchise/{TestFranchise._fid}/status",
                           json={"status": "active"}, headers=h_admin, timeout=15)
        assert r2.status_code == 200

    def test_04_territory_update(self, h_admin):
        wards = [TestFranchise._ward_id] if TestFranchise._ward_id else []
        r = requests.put(f"{API}/franchise/{TestFranchise._fid}/territory",
                         json={"ward_ids": wards}, headers=h_admin, timeout=15)
        assert r.status_code == 200

    def test_05_payout_compute(self, h_admin):
        r = requests.post(
            f"{API}/franchise/{TestFranchise._fid}/payout/compute"
            f"?start=2024-01-01&end=2030-12-31",
            headers=h_admin, timeout=20)
        assert r.status_code == 200, r.text
        d = r.json()
        assert "gross_revenue" in d and "payout" in d and "platform_fee" in d
        assert d["share_pct"] == 70.0
        # payout + fee ≈ gross
        assert abs((d["payout"] + d["platform_fee"]) - d["gross_revenue"]) < 0.02

    def test_06_list_payouts(self, h_admin):
        r = requests.get(f"{API}/franchise/{TestFranchise._fid}/payouts",
                         headers=h_admin, timeout=15)
        assert r.status_code == 200
        assert len(r.json()) >= 1

    def test_07_office_blocked(self, h_office):
        r = requests.post(f"{API}/franchise",
                          json={"name": "blocked", "contact_person": "x", "phone": "1"},
                          headers=h_office, timeout=15)
        assert r.status_code in (401, 403)

    def test_99_cleanup(self, h_admin):
        if TestFranchise._fid:
            requests.delete(f"{API}/franchise/{TestFranchise._fid}", headers=h_admin, timeout=15)
