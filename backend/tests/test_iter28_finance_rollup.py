"""Iter 28 — Phase 6: Unified Billing & CRM Rollup regression tests.

Covers all endpoints under /api/admin/finance/rollup/* plus CSV exports.
Auth uses superadmin JWT minted via core.create_access_token() (bypasses 2FA).
"""
import os
import csv
import io
import pytest
import requests
from datetime import date as date_cls, timedelta
from dotenv import load_dotenv

# Load backend env so we can mint a token
load_dotenv("/app/backend/.env")

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") if os.environ.get("REACT_APP_BACKEND_URL") else None
if not BASE_URL:
    # fallback to frontend .env
    import re
    fe = open("/app/frontend/.env").read()
    m = re.search(r"REACT_APP_BACKEND_URL=(\S+)", fe)
    BASE_URL = m.group(1).rstrip("/")


@pytest.fixture(scope="session")
def admin_token():
    from core import create_access_token  # type: ignore
    return create_access_token(
        "ae261b3a-cbc7-4e5b-aee9-cb953598d3e2",
        "hello.reactdm@gmail.com",
        "superadmin",
        "tenant_rescigo_default",
    )


@pytest.fixture(scope="session")
def cust_phone_token():
    """A non-finance role token — customer token — to test 403."""
    r = requests.post(f"{BASE_URL}/api/public/customer/login/otp",
                      json={"phone": "9019069059"}, timeout=20)
    assert r.status_code == 200, r.text
    otp = r.json().get("dev_otp")
    r2 = requests.post(f"{BASE_URL}/api/public/customer/login/verify",
                       json={"phone": "9019069059", "otp": otp}, timeout=20)
    return r2.json().get("token")


@pytest.fixture
def admin_h(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


# ====================== AUTH GUARDS ======================
class TestAuthGuards:
    PATHS = [
        "/api/admin/finance/rollup/summary",
        "/api/admin/finance/rollup/customer-clv",
        "/api/admin/finance/rollup/partner-performance",
        "/api/admin/finance/rollup/timeseries",
        "/api/admin/finance/rollup/export/revenue.csv",
        "/api/admin/finance/rollup/export/customer-clv.csv",
        "/api/admin/finance/rollup/export/partner-performance.csv",
    ]

    @pytest.mark.parametrize("path", PATHS)
    def test_no_auth_401(self, path):
        r = requests.get(f"{BASE_URL}{path}", timeout=20)
        assert r.status_code in (401, 403), f"{path} returned {r.status_code}"

    @pytest.mark.parametrize("path", PATHS)
    def test_non_finance_role_403(self, path, cust_phone_token):
        if not cust_phone_token:
            pytest.skip("Could not obtain customer token")
        r = requests.get(f"{BASE_URL}{path}",
                         headers={"Authorization": f"Bearer {cust_phone_token}"},
                         timeout=20)
        # Customer token has 'customer' role → not in finance allowlist
        assert r.status_code in (401, 403), f"{path} returned {r.status_code}"


# ====================== SUMMARY ======================
class TestSummary:
    def test_default_window(self, admin_h):
        r = requests.get(f"{BASE_URL}/api/admin/finance/rollup/summary",
                         headers=admin_h, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        # by_source must contain all 7 sources
        sources = [b["source"] for b in d["by_source"]]
        for s in ["waste_invoice", "commerce_sale", "commerce_rental",
                  "health_doctor", "health_lab", "health_ambulance",
                  "platform_commission"]:
            assert s in sources, f"missing {s}"
        assert len(d["by_source"]) == 7
        # totals
        t = d["totals"]
        for k in ("booked", "collected", "outstanding",
                  "booked_prev", "collected_prev"):
            assert k in t
        assert "booked_pct_change" in t
        # outstanding == booked - collected (within rounding tolerance)
        assert abs(t["outstanding"] - (t["booked"] - t["collected"])) < 0.01
        # customer block
        c = d["customers"]
        assert "unique" in c and "repeat" in c and "repeat_rate_pct" in c

    def test_explicit_window_and_prev(self, admin_h):
        r = requests.get(
            f"{BASE_URL}/api/admin/finance/rollup/summary",
            params={"from": "2026-03-14", "to": "2026-05-13"},
            headers=admin_h, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["window"] == {"from": "2026-03-14", "to": "2026-05-13"}
        # prev_window should be equally-long backward
        assert d["prev_window"] == {"from": "2026-01-12", "to": "2026-03-13"}

    def test_invalid_date_400(self, admin_h):
        r = requests.get(f"{BASE_URL}/api/admin/finance/rollup/summary",
                         params={"from": "not-a-date", "to": "2026-05-13"},
                         headers=admin_h, timeout=20)
        assert r.status_code == 400

    def test_empty_window_no_500(self, admin_h):
        # Very old window — should return zero rows but not 500
        r = requests.get(f"{BASE_URL}/api/admin/finance/rollup/summary",
                         params={"from": "1990-01-01", "to": "1990-01-31"},
                         headers=admin_h, timeout=20)
        assert r.status_code == 200
        d = r.json()
        assert d["totals"]["booked"] == 0
        assert all(b["booked"] == 0 for b in d["by_source"])


# ====================== CLV ======================
class TestCustomerCLV:
    def test_clv_basic(self, admin_h):
        r = requests.get(f"{BASE_URL}/api/admin/finance/rollup/customer-clv",
                         params={"from": "2026-01-01", "to": "2026-12-31"},
                         headers=admin_h, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert "customers" in d
        # No commission rows in CLV
        for c in d["customers"]:
            assert "platform_commission" not in (c.get("sources") or [])
        # Sorted DESC by booked
        bookeds = [c["booked"] for c in d["customers"]]
        assert bookeds == sorted(bookeds, reverse=True)
        # If customer phone 9019069059 has bookings, expect phone hydrated
        for c in d["customers"]:
            if c.get("phone") == "9019069059":
                assert c.get("name")
                break


# ====================== PARTNER PERFORMANCE ======================
class TestPartnerPerformance:
    def test_partner_perf(self, admin_h):
        r = requests.get(f"{BASE_URL}/api/admin/finance/rollup/partner-performance",
                         params={"from": "2026-01-01", "to": "2026-12-31"},
                         headers=admin_h, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        for p in d["partners"]:
            # All expected fields
            for k in ("partner_id", "orders", "completed", "cancelled",
                      "completion_rate_pct", "aov", "unique_customers",
                      "revenue_booked", "revenue_collected",
                      "commission_booked", "commission_collected"):
                assert k in p, f"missing {k} on partner row"
            # No waste partners — partner_id must be present
            assert p["partner_id"]
            # aov sanity
            if p["orders"] > 0:
                assert abs(p["aov"] - round(p["revenue_booked"] / p["orders"], 2)) < 0.01
        # Sorted DESC by revenue_booked
        rb = [p["revenue_booked"] for p in d["partners"]]
        assert rb == sorted(rb, reverse=True)

    def test_commission_pct_correct(self, admin_h):
        """Commission row amount = parent_revenue × pct/100 at partner level."""
        # Compute commission from summary partner-side revenue
        r = requests.get(f"{BASE_URL}/api/admin/finance/rollup/partner-performance",
                         params={"from": "2026-01-01", "to": "2026-12-31"},
                         headers=admin_h, timeout=30)
        d = r.json()
        for p in d["partners"]:
            pct = p.get("commission_pct")
            if pct is None or pct == 0 or p["revenue_booked"] == 0:
                continue
            expected = round(p["revenue_booked"] * pct / 100, 2)
            # Allow ₹1 tolerance for per-row rounding
            assert abs(p["commission_booked"] - expected) < 1.0, \
                f"Partner {p['name']}: expected ~{expected}, got {p['commission_booked']}"


# ====================== TIMESERIES ======================
class TestTimeseries:
    def test_day_granularity(self, admin_h):
        r = requests.get(f"{BASE_URL}/api/admin/finance/rollup/timeseries",
                         params={"from": "2026-01-01", "to": "2026-01-31",
                                 "granularity": "day"},
                         headers=admin_h, timeout=20)
        assert r.status_code == 200
        d = r.json()
        assert d["granularity"] == "day"
        for row in d["series"]:
            assert "date" in row and "total" in row
            # All 7 numeric source fields present
            for s in ["waste_invoice", "commerce_sale", "commerce_rental",
                      "health_doctor", "health_lab", "health_ambulance",
                      "platform_commission"]:
                assert s in row
                assert isinstance(row[s], (int, float))
            # total = sum of sources (within rounding)
            sum_sources = sum(row[s] for s in [
                "waste_invoice", "commerce_sale", "commerce_rental",
                "health_doctor", "health_lab", "health_ambulance",
                "platform_commission"])
            assert abs(row["total"] - round(sum_sources, 2)) < 0.01

    def test_month_granularity(self, admin_h):
        r = requests.get(f"{BASE_URL}/api/admin/finance/rollup/timeseries",
                         params={"from": "2026-01-01", "to": "2026-12-31",
                                 "granularity": "month"},
                         headers=admin_h, timeout=20)
        assert r.status_code == 200
        d = r.json()
        for row in d["series"]:
            # date should be YYYY-MM (7 chars)
            assert len(row["date"]) == 7

    def test_invalid_granularity_400(self, admin_h):
        r = requests.get(f"{BASE_URL}/api/admin/finance/rollup/timeseries",
                         params={"granularity": "year"},
                         headers=admin_h, timeout=20)
        assert r.status_code == 400


# ====================== CSV EXPORTS ======================
class TestCSVExports:
    def _check_csv(self, r, fname_hint):
        assert r.status_code == 200, r.text
        ct = r.headers.get("content-type", "")
        assert "text/csv" in ct, ct
        cd = r.headers.get("content-disposition", "")
        assert "attachment" in cd and fname_hint in cd, cd
        # Parse
        reader = csv.reader(io.StringIO(r.text))
        rows = list(reader)
        assert len(rows) >= 1, "expected header row"
        return rows

    def test_revenue_csv(self, admin_h):
        r = requests.get(
            f"{BASE_URL}/api/admin/finance/rollup/export/revenue.csv",
            params={"from": "2026-01-01", "to": "2026-12-31"},
            headers=admin_h, timeout=30)
        rows = self._check_csv(r, "rescigo-revenue")
        header = rows[0]
        for col in ("date", "source", "ref_no", "amount_booked", "amount_collected"):
            assert col in header

    def test_revenue_csv_with_source_filter(self, admin_h):
        r = requests.get(
            f"{BASE_URL}/api/admin/finance/rollup/export/revenue.csv",
            params={"source": "waste_invoice",
                    "from": "2026-01-01", "to": "2026-12-31"},
            headers=admin_h, timeout=30)
        rows = self._check_csv(r, "rescigo-revenue")
        if len(rows) > 1:
            header = rows[0]
            src_idx = header.index("source")
            for row in rows[1:]:
                assert row[src_idx] == "waste_invoice"

    def test_revenue_csv_bad_source_no_500(self, admin_h):
        r = requests.get(
            f"{BASE_URL}/api/admin/finance/rollup/export/revenue.csv",
            params={"source": "GARBAGE_SOURCE"},
            headers=admin_h, timeout=20)
        assert r.status_code == 200
        rows = list(csv.reader(io.StringIO(r.text)))
        # Only header, no data
        assert len(rows) == 1

    def test_clv_csv(self, admin_h):
        r = requests.get(
            f"{BASE_URL}/api/admin/finance/rollup/export/customer-clv.csv",
            params={"from": "2026-01-01", "to": "2026-12-31"},
            headers=admin_h, timeout=30)
        rows = self._check_csv(r, "rescigo-customer-clv")
        header = rows[0]
        for col in ("customer_id", "name", "phone", "orders", "booked"):
            assert col in header

    def test_partner_csv(self, admin_h):
        r = requests.get(
            f"{BASE_URL}/api/admin/finance/rollup/export/partner-performance.csv",
            params={"from": "2026-01-01", "to": "2026-12-31"},
            headers=admin_h, timeout=30)
        rows = self._check_csv(r, "rescigo-partner-perf")
        header = rows[0]
        for col in ("partner_id", "name", "revenue_booked",
                    "commission_booked", "aov"):
            assert col in header
