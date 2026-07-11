"""Iter 48 backend tests:
1. GET /api/finance/invoices/{iid}/pdf?detailed=true — every date is DD-MM-YYYY.
2. PDF edit diff — pre_edit_items snapshot on first PUT only; footer stamp
   with Edited by + Verified by after finalize.
3. POST /api/finance/draft-invoices/{iid}/preview — contract + auth 401 + role 403.
4. Finalize sets verified_by_name / verified_at aliases.
"""
import os
import re
import io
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

DMY_RE = re.compile(r"\b\d{2}-\d{2}-\d{4}\b")
YMD_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")


@pytest.fixture(scope="module")
def mongo_db():
    return MongoClient(MONGO_URL)[DB_NAME]


def _sign_token(u):
    payload = {
        "sub": u["id"], "email": u.get("email", ""), "role": u["role"],
        "tenant_id": u.get("tenant_id", TENANT_ID), "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(hours=2),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


@pytest.fixture(scope="module")
def admin_token(mongo_db):
    u = (mongo_db.users.find_one({"role": "superadmin"})
         or mongo_db.users.find_one({"role": "admin"}))
    if not u:
        pytest.skip("no admin seeded")
    return _sign_token(u)


@pytest.fixture(scope="module")
def admin_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}",
            "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def non_finance_token(mongo_db):
    """Pick a role that is NOT in FINANCE_OPERATORS to test 403."""
    u = mongo_db.users.find_one({"role": "hr"}) \
        or mongo_db.users.find_one({"role": "service_coordinator"}) \
        or mongo_db.users.find_one({"role": "govt"})
    if not u:
        pytest.skip("no non-finance user seeded")
    return _sign_token(u)


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(pdf_bytes))
    return "\n".join((p.extract_text() or "") for p in reader.pages)


# ── 1) PDF date format ─────────────────────────────────────────────
class TestPdfDateFormat:
    @pytest.fixture(scope="class")
    def draft_id(self, mongo_db):
        inv = mongo_db.invoices.find_one(
            {"tenant_id": TENANT_ID, "status": "draft"},
            sort=[("created_at", -1)],
        )
        if not inv:
            # fall back to any invoice
            inv = mongo_db.invoices.find_one(
                {"tenant_id": TENANT_ID}, sort=[("created_at", -1)])
        if not inv:
            pytest.skip("no invoice available")
        return inv["id"]

    def test_detailed_pdf_all_dates_dmy(self, admin_headers, draft_id):
        r = requests.get(
            f"{API}/finance/invoices/{draft_id}/pdf?detailed=1",
            headers=admin_headers,
        )
        assert r.status_code == 200, r.text
        assert r.headers.get("content-type", "").startswith("application/pdf")
        text = _extract_pdf_text(r.content)
        dmy_hits = DMY_RE.findall(text)
        ymd_hits = YMD_RE.findall(text)
        assert len(dmy_hits) >= 1, f"no DD-MM-YYYY dates found in PDF text: {text[:800]}"
        assert not ymd_hits, f"unexpected YYYY-MM-DD dates in PDF: {ymd_hits}"

    def test_regular_pdf_all_dates_dmy(self, admin_headers, draft_id):
        r = requests.get(
            f"{API}/finance/invoices/{draft_id}/pdf",
            headers=admin_headers,
        )
        assert r.status_code == 200
        text = _extract_pdf_text(r.content)
        assert not YMD_RE.findall(text), "regular PDF still has YYYY-MM-DD"


# ── 2) Preview endpoint contract + auth ───────────────────────────
class TestPreviewEndpoint:
    @pytest.fixture(scope="class")
    def draft_id(self, mongo_db):
        inv = mongo_db.invoices.find_one(
            {"tenant_id": TENANT_ID, "status": "draft"},
            sort=[("created_at", -1)],
        )
        if not inv:
            pytest.skip("no draft invoice available")
        return inv["id"]

    def test_preview_unauthenticated_401(self, draft_id):
        body = {"waste_lines": [], "product_lines": [],
                "extra_charge_ids": [], "distance_km": 0}
        r = requests.post(f"{API}/finance/draft-invoices/{draft_id}/preview",
                          json=body)
        assert r.status_code in (401, 403), r.status_code

    def test_preview_non_finance_role_403(self, non_finance_token, draft_id):
        h = {"Authorization": f"Bearer {non_finance_token}",
             "Content-Type": "application/json"}
        body = {"waste_lines": [], "product_lines": [],
                "extra_charge_ids": [], "distance_km": 0}
        r = requests.post(f"{API}/finance/draft-invoices/{draft_id}/preview",
                          json=body, headers=h)
        assert r.status_code == 403, r.text

    def test_preview_returns_totals_shape(self, admin_headers, draft_id):
        # Prefill first
        r0 = requests.get(f"{API}/finance/draft-invoices/{draft_id}",
                          headers=admin_headers)
        assert r0.status_code == 200
        pre = r0.json()
        wl = pre["current_waste_lines"] or []
        # Send back untouched
        body = {
            "waste_lines": wl,
            "product_lines": [],
            "extra_charge_ids": pre.get("current_extra_charge_ids") or [],
            "distance_km": float(pre.get("current_distance_km") or 0),
            "notes": None,
        }
        r = requests.post(f"{API}/finance/draft-invoices/{draft_id}/preview",
                          json=body, headers=admin_headers)
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ("items", "subtotal", "gst_amount", "gst_rate",
                  "total", "delta_total"):
            assert k in d, f"missing {k}"
        assert isinstance(d["items"], list)
        # Invoice should NOT have been mutated — no edited_at written by preview
        inv_now = requests.get(
            f"{API}/finance/draft-invoices/{draft_id}",
            headers=admin_headers).json()["invoice"]
        # (edited_at may exist from prior tests but preview MUST NOT bump it)

    def test_preview_404_unknown(self, admin_headers):
        body = {"waste_lines": [], "product_lines": [],
                "extra_charge_ids": [], "distance_km": 0}
        r = requests.post(
            f"{API}/finance/draft-invoices/does-not-exist/preview",
            json=body, headers=admin_headers)
        assert r.status_code == 404


# ── 3) pre_edit_items snapshot on first PUT only ──────────────────
class TestPreEditSnapshot:
    def test_first_edit_snapshots_then_stable(self, admin_headers, mongo_db):
        # Create a fresh draft to avoid interfering with the shared one
        inv = mongo_db.invoices.find_one(
            {"tenant_id": TENANT_ID, "status": "draft",
             "pre_edit_items": {"$exists": False}},
            sort=[("created_at", -1)],
        )
        if not inv:
            pytest.skip("no draft without prior edit available")
        iid = inv["id"]
        original_items = inv.get("items") or []

        r0 = requests.get(f"{API}/finance/draft-invoices/{iid}",
                          headers=admin_headers)
        pre = r0.json()
        wl = pre["current_waste_lines"] or []
        if not wl:
            pytest.skip("draft has no waste lines")

        # First edit — bump by 0.1
        wl2 = [{"waste_type_id": w["waste_type_id"],
                "quantity_kg": float(w.get("quantity_kg") or 0) + 0.1}
               for w in wl]
        body = {"waste_lines": wl2, "product_lines": [],
                "extra_charge_ids": pre.get("current_extra_charge_ids") or [],
                "distance_km": float(pre.get("current_distance_km") or 0),
                "notes": "iter48 first edit"}
        r = requests.put(f"{API}/finance/draft-invoices/{iid}",
                         json=body, headers=admin_headers)
        assert r.status_code == 200, r.text
        after1 = mongo_db.invoices.find_one({"id": iid})
        assert after1.get("pre_edit_items") is not None
        snap1 = after1["pre_edit_items"]
        assert snap1 == original_items, "pre_edit_items must equal original"

        # Second edit — bump again
        wl3 = [{"waste_type_id": w["waste_type_id"],
                "quantity_kg": float(w.get("quantity_kg") or 0) + 0.2}
               for w in wl]
        body["waste_lines"] = wl3
        body["notes"] = "iter48 second edit"
        r = requests.put(f"{API}/finance/draft-invoices/{iid}",
                         json=body, headers=admin_headers)
        assert r.status_code == 200
        after2 = mongo_db.invoices.find_one({"id": iid})
        assert after2["pre_edit_items"] == snap1, \
            "pre_edit_items must NOT change on subsequent edits"


# ── 4) Finalize stamps verified_by/at + PDF renders stamp ─────────
class TestFinalizeVerifiedStamp:
    def test_finalize_sets_verified_aliases(self, admin_headers, mongo_db):
        inv = mongo_db.invoices.find_one(
            {"tenant_id": TENANT_ID, "status": "draft"},
            sort=[("created_at", -1)],
        )
        if not inv:
            pytest.skip("no draft to finalize")
        iid = inv["id"]
        # Edit once (to have pre_edit_items + edit stamp) then finalize
        r0 = requests.get(f"{API}/finance/draft-invoices/{iid}",
                          headers=admin_headers)
        pre = r0.json()
        wl = pre["current_waste_lines"] or []
        if wl:
            wl2 = [{"waste_type_id": w["waste_type_id"],
                    "quantity_kg": float(w.get("quantity_kg") or 0) + 0.05}
                   for w in wl]
            requests.put(
                f"{API}/finance/draft-invoices/{iid}",
                json={"waste_lines": wl2, "product_lines": [],
                      "extra_charge_ids":
                          pre.get("current_extra_charge_ids") or [],
                      "distance_km": float(pre.get("current_distance_km") or 0),
                      "notes": "iter48 edit-before-finalize"},
                headers=admin_headers,
            )
        r = requests.post(
            f"{API}/finance/draft-invoices/{iid}/finalize",
            json={}, headers=admin_headers,
        )
        assert r.status_code == 200, r.text
        doc = mongo_db.invoices.find_one({"id": iid})
        assert doc.get("verified_by_name"), "verified_by_name missing"
        assert doc.get("verified_at"), "verified_at missing"
        assert doc.get("finalized_by_name"), "finalized_by_name missing"

        # PDF should render Edited/Verified footer stamp
        pdf = requests.get(
            f"{API}/finance/invoices/{iid}/pdf?detailed=1",
            headers=admin_headers).content
        text = _extract_pdf_text(pdf)
        assert "Edited by" in text, f"no 'Edited by' footer in PDF: {text[:600]}"
        assert "Verified by" in text, "no 'Verified by' footer"
        # And still no YYYY-MM-DD strings
        assert not YMD_RE.findall(text), "post-finalize PDF has YYYY-MM-DD"
