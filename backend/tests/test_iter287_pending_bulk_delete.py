# Iter 287 — Invoice Pending bulk delete (drafts / sr_pending) with emailed OTP.
# Correct-code path is exercised by inserting a known OTP doc (no real email sent).
import hashlib
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
from core import create_access_token  # noqa: E402

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
TID = "tenant_rescigo_default"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]

CREATED = {"srs": [], "invoices": [], "otps": []}


CREATED_USERS = []


def _test_user(role):
    uid = str(uuid.uuid4())
    u = {"id": uid, "tenant_id": TID, "role": role, "email": f"TEST_{role}_{uid[:6]}@example.invalid",
         "name": f"TEST_{role}", "created_at": datetime.now(timezone.utc).isoformat()}
    mdb.users.insert_one(dict(u))
    CREATED_USERS.append(uid)
    return u


def _active_user(role):
    return mdb.users.find_one({"role": role, "tenant_id": TID, "deleted_at": None,
                               "is_active": {"$ne": False}, "email": {"$nin": [None, ""]}}) or _test_user(role)


def _tok(u):
    return {"Authorization": f"Bearer {create_access_token(u['id'], u['email'], u['role'], u['tenant_id'])}"}


@pytest.fixture(scope="module")
def admin():
    u = _active_user("superadmin")
    if not u:
        pytest.skip("no active superadmin")
    return u


def _seed_sr(**extra):
    sid = str(uuid.uuid4())
    mdb.service_requests.insert_one({"id": sid, "tenant_id": TID, "request_no": f"TEST_SR-{sid[:6]}",
                                     "customer_name": "TEST_Cust", "status": "COMPLETED",
                                     "completed_at": datetime.now(timezone.utc).isoformat(),
                                     "priority": "NORMAL", "events": [], **extra})
    CREATED["srs"].append(sid)
    return sid


def _seed_draft(sr_id):
    iid = str(uuid.uuid4())
    mdb.invoices.insert_one({"id": iid, "tenant_id": TID, "invoice_no": f"TEST_DRAFT-{iid[:6]}",
                             "status": "draft", "payment_status": "draft", "total": 123.0,
                             "customer_name": "TEST_Cust", "service_request_id": sr_id,
                             "created_at": datetime.now(timezone.utc).isoformat()})
    mdb.service_requests.update_one({"id": sr_id}, {"$set": {"draft_invoice_id": iid, "draft_invoice_no": f"TEST_DRAFT-{iid[:6]}"}})
    CREATED["invoices"].append(iid)
    return iid


def _seed_otp(user, kind, ids, code="123456", **over):
    oid = str(uuid.uuid4())
    doc = {"id": oid, "tenant_id": TID, "user_id": user["id"], "kind": kind, "ids": ids,
           "reason": "TEST_reason", "code_hash": hashlib.sha256(f"{oid}:{code}".encode()).hexdigest(),
           "attempts": 0, "used": False, "created_at": datetime.now(timezone.utc).isoformat(),
           "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()}
    doc.update(over)
    mdb.bulk_delete_otps.insert_one(doc)
    CREATED["otps"].append(oid)
    return oid


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    mdb.service_requests.delete_many({"id": {"$in": CREATED["srs"]}})
    mdb.invoices.delete_many({"id": {"$in": CREATED["invoices"]}})
    mdb.deleted_invoices.delete_many({"id": {"$in": CREATED["invoices"]}})
    mdb.bulk_delete_otps.delete_many({"id": {"$in": CREATED["otps"]}})
    mdb.users.delete_many({"id": {"$in": CREATED_USERS}})


# --- RBAC
@pytest.mark.parametrize("role", ["office_staff", "office", "manager", "hr", "service_coordinator", "govt", "onboarding_manager"])
def test_non_admin_roles_forbidden(role):
    u = _active_user(role)
    if not u:
        pytest.skip(f"no active {role}")
    h = _tok(u)
    r1 = requests.post(f"{API}/finance/pending/bulk-delete/request-code", headers=h,
                       json={"kind": "sr_pending", "ids": ["x"], "reason": "TEST_abc"})
    r2 = requests.post(f"{API}/finance/pending/bulk-delete/confirm", headers=h,
                       json={"otp_id": "x", "code": "123456"})
    assert r1.status_code == 403 and r2.status_code == 403


def test_unauthenticated_401():
    r = requests.post(f"{API}/finance/pending/bulk-delete/request-code",
                      json={"kind": "sr_pending", "ids": ["x"], "reason": "TEST_abc"})
    assert r.status_code == 401


# --- validation
def test_request_code_not_pending_ids_404(admin):
    sr_with_inv = _seed_sr(invoice_id="TEST_inv_x")
    r = requests.post(f"{API}/finance/pending/bulk-delete/request-code", headers=_tok(admin),
                      json={"kind": "sr_pending", "ids": [sr_with_inv, "nonexistent"], "reason": "TEST_abc"})
    assert r.status_code == 404, r.text
    r = requests.post(f"{API}/finance/pending/bulk-delete/request-code", headers=_tok(admin),
                      json={"kind": "drafts", "ids": ["nonexistent"], "reason": "TEST_abc"})
    assert r.status_code == 404


def test_request_code_validation_422(admin):
    h = _tok(admin)
    assert requests.post(f"{API}/finance/pending/bulk-delete/request-code", headers=h,
                         json={"kind": "sr_pending", "ids": ["x"], "reason": "ab"}).status_code == 422
    assert requests.post(f"{API}/finance/pending/bulk-delete/request-code", headers=h,
                         json={"kind": "bogus", "ids": ["x"], "reason": "abcd"}).status_code == 422
    assert requests.post(f"{API}/finance/pending/bulk-delete/request-code", headers=h,
                         json={"kind": "sr_pending", "ids": [], "reason": "abcd"}).status_code == 422


# --- confirm: correct code path SR
def test_confirm_sr_pending_soft_deletes(admin):
    h = _tok(admin)
    s1, s2 = _seed_sr(), _seed_sr()
    pend = requests.get(f"{API}/finance/pending-invoices", headers=h).json()
    assert {s1, s2} <= {p["id"] for p in pend}
    oid = _seed_otp(admin, "sr_pending", [s1, s2])
    # wrong code first
    r = requests.post(f"{API}/finance/pending/bulk-delete/confirm", headers=h, json={"otp_id": oid, "code": "000000"})
    assert r.status_code == 400 and "4 attempt(s) left" in r.json()["detail"]
    assert mdb.service_requests.find_one({"id": s1})["status"] == "COMPLETED"
    r = requests.post(f"{API}/finance/pending/bulk-delete/confirm", headers=h, json={"otp_id": oid, "code": "123456"})
    assert r.status_code == 200, r.text
    assert r.json() == {"deleted": 2, "skipped": 0}
    for s in (s1, s2):
        assert mdb.service_requests.find_one({"id": s})["status"] == "DELETED"
    pend = requests.get(f"{API}/finance/pending-invoices", headers=h).json()
    assert not ({s1, s2} & {p["id"] for p in pend})
    # single use
    r = requests.post(f"{API}/finance/pending/bulk-delete/confirm", headers=h, json={"otp_id": oid, "code": "123456"})
    assert r.status_code == 400


# --- confirm: correct code path drafts
def test_confirm_drafts_archives_and_closes_sr(admin):
    h = _tok(admin)
    sr = _seed_sr()
    iid = _seed_draft(sr)
    drafts = requests.get(f"{API}/finance/draft-invoices", headers=h).json()
    assert iid in {d["id"] for d in drafts}
    oid = _seed_otp(admin, "drafts", [iid])
    r = requests.post(f"{API}/finance/pending/bulk-delete/confirm", headers=h, json={"otp_id": oid, "code": "123456"})
    assert r.status_code == 200 and r.json()["deleted"] == 1
    assert mdb.invoices.find_one({"id": iid}) is None
    arch = mdb.deleted_invoices.find_one({"id": iid})
    assert arch and arch["delete_reason"] == "TEST_reason"
    s = mdb.service_requests.find_one({"id": sr})
    assert s["billing_closed"] is True and s["events"][-1]["type"] == "draft_invoice_deleted"
    pend = requests.get(f"{API}/finance/pending-invoices", headers=h).json()
    assert sr not in {p["id"] for p in pend}
    drafts = requests.get(f"{API}/finance/draft-invoices", headers=h).json()
    assert iid not in {d["id"] for d in drafts}


def test_confirm_attempt_lockout_and_expiry(admin):
    h = _tok(admin)
    sr = _seed_sr()
    oid = _seed_otp(admin, "sr_pending", [sr], attempts=5)
    r = requests.post(f"{API}/finance/pending/bulk-delete/confirm", headers=h, json={"otp_id": oid, "code": "123456"})
    assert r.status_code == 429
    oid2 = _seed_otp(admin, "sr_pending", [sr],
                     expires_at=(datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat())
    r = requests.post(f"{API}/finance/pending/bulk-delete/confirm", headers=h, json={"otp_id": oid2, "code": "123456"})
    assert r.status_code == 400 and "expired" in r.json()["detail"].lower()
    assert mdb.service_requests.find_one({"id": sr})["status"] == "COMPLETED"


def test_confirm_other_users_otp_rejected(admin):
    other = _test_user("admin")
    sr = _seed_sr()
    oid = _seed_otp(admin, "sr_pending", [sr])
    r = requests.post(f"{API}/finance/pending/bulk-delete/confirm", headers=_tok(other), json={"otp_id": oid, "code": "123456"})
    assert r.status_code in (400, 401)
    assert mdb.service_requests.find_one({"id": sr})["status"] == "COMPLETED"


def test_confirm_skips_items_handled_meanwhile(admin):
    h = _tok(admin)
    s1, s2 = _seed_sr(), _seed_sr()
    oid = _seed_otp(admin, "sr_pending", [s1, s2])
    mdb.service_requests.update_one({"id": s2}, {"$set": {"invoice_id": "TEST_inv_late"}})
    r = requests.post(f"{API}/finance/pending/bulk-delete/confirm", headers=h, json={"otp_id": oid, "code": "123456"})
    assert r.status_code == 200 and r.json() == {"deleted": 1, "skipped": 1}
    assert mdb.service_requests.find_one({"id": s2})["status"] == "COMPLETED"
