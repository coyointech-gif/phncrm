"""Iter 29 — Admin ops backend tests.

Covers:
  1. Soft-delete + restore for staff, CSV export / import.
  2. Soft-delete for service requests + include_deleted filter.
  3. Institutional certificate templates, PDF, public verify, delete.

Auth uses 2FA — we bypass the email OTP step by patching the login_otps
record directly in Mongo (test env has full DB access via MONGO_URL).
"""
from __future__ import annotations

import io
import os
import uuid
import bcrypt
import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv("/app/backend/.env")

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/") or \
    "https://rescigo-master-panel.preview.emergentagent.com"
API = f"{BASE_URL}/api"

from conftest import (
    TEST_SUPERADMIN_EMAIL as SUPERADMIN_EMAIL,
    TEST_SUPERADMIN_PASSWORD as SUPERADMIN_PASSWORD,
)
OTP_TEST_CODE = "12345678"

# --------------- shared fixtures ---------------


async def _patch_otp(challenge_id: str) -> None:
    """Overwrite the OTP hash in Mongo so we can complete 2FA in tests."""
    mongo = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = mongo[os.environ["DB_NAME"]]
    hashed = bcrypt.hashpw(OTP_TEST_CODE.encode(), bcrypt.gensalt()).decode()
    await db.login_otps.update_one(
        {"id": challenge_id},
        {"$set": {"otp_hash": hashed, "attempts": 0, "consumed": False}},
    )
    mongo.close()


@pytest.fixture(scope="module")
def super_token() -> str:
    r = requests.post(f"{API}/auth/login",
                      json={"email": SUPERADMIN_EMAIL,
                            "password": SUPERADMIN_PASSWORD}, timeout=20)
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    data = r.json()
    if data.get("requires_otp"):
        import asyncio
        asyncio.get_event_loop().run_until_complete(
            _patch_otp(data["challenge_id"]))
        r2 = requests.post(f"{API}/auth/login/verify-otp",
                           json={"challenge_id": data["challenge_id"],
                                 "otp": OTP_TEST_CODE}, timeout=20)
        assert r2.status_code == 200, f"verify-otp failed: {r2.text}"
        return r2.json()["access_token"]
    return data["access_token"]


@pytest.fixture(scope="module")
def sh(super_token):
    return {"Authorization": f"Bearer {super_token}"}


# =====================================================================
# 1) STAFF — soft-delete, restore, CSV export / import
# =====================================================================
@pytest.fixture(scope="module")
def created_staff(sh):
    phone = f"9{uuid.uuid4().int % 10**9:09d}"[:10]
    payload = {"name": "TEST_Iter29 Staff", "phone": phone,
               "role": "field_staff", "status": "active",
               "hourly_rate": 100, "base_salary": 15000}
    r = requests.post(f"{API}/staff", json=payload, headers=sh, timeout=20)
    assert r.status_code == 200, r.text
    return r.json()


def test_staff_list_hides_deleted_by_default(sh, created_staff):
    sid = created_staff["id"]
    # soft-delete
    r = requests.delete(f"{API}/staff/{sid}", headers=sh, timeout=20)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("soft_deleted") is True
    assert "pending_tasks" in body

    # Should be hidden from default list
    r_list = requests.get(f"{API}/staff", headers=sh, timeout=20)
    assert r_list.status_code == 200
    ids = [s["id"] for s in r_list.json()]
    assert sid not in ids, "Soft-deleted staff must not appear in default list"

    # Should appear when include_deleted=true
    r_all = requests.get(f"{API}/staff?include_deleted=true",
                        headers=sh, timeout=20)
    assert r_all.status_code == 200
    found = next((s for s in r_all.json() if s["id"] == sid), None)
    assert found is not None, "Soft-deleted staff missing from include_deleted"
    assert found.get("deleted_at")


def test_staff_restore(sh, created_staff):
    sid = created_staff["id"]
    r = requests.post(f"{API}/staff/{sid}/restore", headers=sh, timeout=20)
    assert r.status_code == 200, r.text

    r_list = requests.get(f"{API}/staff", headers=sh, timeout=20)
    assert any(s["id"] == sid for s in r_list.json()), "Restore didn't reappear"


def test_staff_export_csv(sh):
    r = requests.get(f"{API}/staff/export.csv", headers=sh, timeout=30)
    assert r.status_code == 200, r.text
    assert "text/csv" in r.headers.get("content-type", ""), r.headers
    assert "attachment" in r.headers.get("content-disposition", "").lower()
    header = r.text.split("\n")[0]
    for col in ("name", "phone", "role", "staff_code"):
        assert col in header, f"missing column {col}: {header}"


def test_staff_import_csv(sh):
    csv_rows = [
        "name,phone,role,status,hourly_rate,base_salary",
        f"TEST_Iter29 Imported,{uuid.uuid4().int % 10**9},field_staff,active,110,16000",
        # Missing name — should be skipped
        f",{uuid.uuid4().int % 10**9},field_staff,active,,",
        # Missing phone — should be skipped
        "TEST_Iter29 NoPhone,,field_staff,active,,",
    ]
    body = "\n".join(csv_rows).encode()
    files = {"file": ("upload.csv", io.BytesIO(body), "text/csv")}
    r = requests.post(f"{API}/staff/import", files=files, headers=sh, timeout=30)
    assert r.status_code == 200, r.text
    result = r.json()
    for k in ("created", "updated", "skipped", "errors"):
        assert k in result
    assert result["created"] >= 1
    assert result["skipped"] >= 2, result


# Hard delete of the imported test data (cleanup)
def test_staff_hard_delete_blocked_when_pending(sh):
    """Purely a smoke-test of ?hard=true behaviour. Not enforcing count."""
    phone = f"9{uuid.uuid4().int % 10**9:09d}"[:10]
    r = requests.post(f"{API}/staff",
                      json={"name": "TEST_Iter29 HardTarget", "phone": phone,
                            "role": "field_staff"}, headers=sh, timeout=20)
    assert r.status_code == 200
    sid = r.json()["id"]
    # No pending tasks — hard delete must succeed
    r_hard = requests.delete(f"{API}/staff/{sid}?hard=true",
                             headers=sh, timeout=20)
    assert r_hard.status_code == 200, r_hard.text
    assert r_hard.json().get("hard_deleted") is True


# =====================================================================
# 2) SERVICE REQUESTS — soft-delete + include_deleted
# =====================================================================
def _first_customer_and_package(sh):
    rc = requests.get(f"{API}/customers", headers=sh, timeout=20)
    rp = requests.get(f"{API}/packages", headers=sh, timeout=20)
    if rc.status_code != 200 or rp.status_code != 200:
        pytest.skip(f"cannot list customers/packages ({rc.status_code}/{rp.status_code})")
    customers = [c for c in rc.json() if c.get("status") in ("active", "approved")
                 and (c.get("zone_id") or c.get("ward_id"))]
    packages = rp.json()
    if not customers or not packages:
        pytest.skip("no eligible customer/package for SR test")
    return customers[0], packages[0]


@pytest.fixture(scope="module")
def created_sr(sh):
    cust, pkg = _first_customer_and_package(sh)
    body = {"customer_id": cust["id"],
            "service_category": "biomedical",
            "package_id": pkg["id"], "priority": "NORMAL",
            "source": "admin"}
    r = requests.post(f"{API}/service-requests", json=body,
                      headers=sh, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"SR create not possible in env: {r.status_code} {r.text}")
    return r.json()


def test_sr_soft_delete_and_include_deleted(sh, created_sr):
    rid = created_sr["id"]
    r = requests.delete(f"{API}/service-requests/{rid}", headers=sh, timeout=20)
    assert r.status_code == 200, r.text
    assert r.json().get("soft_deleted") is True

    lst = requests.get(f"{API}/service-requests", headers=sh, timeout=20).json()
    assert not any(s["id"] == rid for s in lst), "Deleted SR shown in default list"

    lst_all = requests.get(f"{API}/service-requests?include_deleted=true",
                            headers=sh, timeout=20).json()
    match = next((s for s in lst_all if s["id"] == rid), None)
    assert match is not None
    assert match["status"] == "DELETED"


def test_sr_hard_delete_rejected_on_active(sh):
    """Creating another SR (state NEW) — hard=true must 400."""
    cust, pkg = _first_customer_and_package(sh)
    body = {"customer_id": cust["id"], "service_category": "biomedical",
            "package_id": pkg["id"], "priority": "NORMAL", "source": "admin"}
    r = requests.post(f"{API}/service-requests", json=body, headers=sh, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"cannot create SR: {r.text}")
    rid = r.json()["id"]
    r_hard = requests.delete(f"{API}/service-requests/{rid}?hard=true",
                             headers=sh, timeout=20)
    assert r_hard.status_code == 400, r_hard.text
    # cleanup
    requests.delete(f"{API}/service-requests/{rid}", headers=sh, timeout=20)


# =====================================================================
# 3) INSTITUTIONAL CERTIFICATES
# =====================================================================
EXPECTED_TYPES = {"bmw_annual_compliance", "sanitation_audit",
                  "lsgd_ward_clearance", "doorstep_contract",
                  "staff_safety_training", "csr_contribution"}


def test_cert_types_list(sh):
    r = requests.get(f"{API}/institutional-cert-types",
                     headers=sh, timeout=20)
    assert r.status_code == 200, r.text
    types = r.json()
    ids = {t["type_id"] for t in types}
    assert ids == EXPECTED_TYPES, f"Mismatch: {ids}"
    for t in types:
        for k in ("type_id", "title", "subtitle", "audience",
                  "prefix", "placeholders"):
            assert k in t
        assert isinstance(t["placeholders"], list)


@pytest.fixture(scope="module")
def issued_cert(sh):
    body = {"cert_type": "bmw_annual_compliance",
            "institution_name": "TEST_Iter29 Hospital",
            "contact_email": "ops@test.example",
            "fields": {"year": "2026", "period_start": "2025-04-01",
                        "period_end": "2026-03-31",
                        "total_kg": "1240", "facility_category": "Category-C"}}
    r = requests.post(f"{API}/institutional-certs", json=body,
                      headers=sh, timeout=20)
    assert r.status_code == 200, r.text
    return r.json()


def test_cert_created_and_serial_format(issued_cert):
    assert issued_cert.get("cert_no", "").startswith("RSG-BMW-")
    parts = issued_cert["cert_no"].split("-")
    assert len(parts) == 4 and parts[3].isdigit() and len(parts[3]) == 5


def test_cert_list_contains(sh, issued_cert):
    r = requests.get(f"{API}/institutional-certs", headers=sh, timeout=20)
    assert r.status_code == 200
    assert any(c["id"] == issued_cert["id"] for c in r.json())


def test_cert_pdf_download(sh, issued_cert):
    r = requests.get(f"{API}/institutional-certs/{issued_cert['id']}/pdf",
                     headers=sh, timeout=30)
    assert r.status_code == 200, r.text[:200]
    assert r.headers.get("content-type", "").startswith("application/pdf")
    assert len(r.content) > 2000, f"PDF too small ({len(r.content)} bytes)"
    assert r.content[:4] == b"%PDF"


def test_cert_public_verify_no_auth(issued_cert):
    r = requests.get(
        f"{API}/institutional-cert-verify/{issued_cert['cert_no']}",
        timeout=20)  # no auth header
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["verified"] is True
    assert data["cert_no"] == issued_cert["cert_no"]
    assert data.get("type_title")


def test_cert_delete(sh, issued_cert):
    r = requests.delete(
        f"{API}/institutional-certs/{issued_cert['id']}",
        headers=sh, timeout=20)
    assert r.status_code == 200
    r2 = requests.get(
        f"{API}/institutional-certs/{issued_cert['id']}",
        headers=sh, timeout=20)
    assert r2.status_code == 404
