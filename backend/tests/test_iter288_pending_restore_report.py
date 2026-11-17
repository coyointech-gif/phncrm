# Iter 288 — Invoice Pending: Recently deleted (restore drafts / SRs) + monthly Deletion report.
# Deletions are seeded via bulk-delete/confirm using a known OTP doc (no email sent).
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
IST = timezone(timedelta(hours=5, minutes=30))
CREATED = {"srs": [], "invoices": [], "otps": [], "users": [], "inv_nos": []}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _test_user(role):
    uid = str(uuid.uuid4())
    u = {"id": uid, "tenant_id": TID, "role": role, "email": f"TEST_{role}_{uid[:6]}@example.invalid",
         "name": f"TEST_{role}", "created_at": _now()}
    mdb.users.insert_one(dict(u))
    CREATED["users"].append(uid)
    return u


def _active_user(role):
    return mdb.users.find_one({"role": role, "tenant_id": TID, "deleted_at": None,
                               "is_active": {"$ne": False}, "email": {"$nin": [None, ""]}}) or _test_user(role)


def _tok(u):
    return {"Authorization": f"Bearer {create_access_token(u['id'], u['email'], u['role'], u['tenant_id'])}"}


@pytest.fixture(scope="module")
def admin():
    return _active_user("superadmin")


@pytest.fixture(scope="module")
def h(admin):
    return _tok(admin)


def _seed_sr(**extra):
    sid = str(uuid.uuid4())
    mdb.service_requests.insert_one({"id": sid, "tenant_id": TID, "request_no": f"TEST_SR-{sid[:6]}",
                                     "customer_name": "TEST_Cust", "status": "COMPLETED",
                                     "completed_at": _now(), "priority": "NORMAL", "events": [], **extra})
    CREATED["srs"].append(sid)
    return sid


def _seed_draft(sr_id):
    iid = str(uuid.uuid4())
    no = f"TEST_DRAFT-{iid[:6]}"
    mdb.invoices.insert_one({"id": iid, "tenant_id": TID, "invoice_no": no, "status": "draft",
                             "payment_status": "draft", "total": 123.0, "customer_name": "TEST_Cust",
                             "service_request_id": sr_id, "created_at": _now()})
    mdb.service_requests.update_one({"id": sr_id}, {"$set": {"draft_invoice_id": iid, "draft_invoice_no": no}})
    CREATED["invoices"].append(iid)
    CREATED["inv_nos"].append(no)
    return iid, no


def _delete(admin, h, kind, ids):
    oid = str(uuid.uuid4())
    mdb.bulk_delete_otps.insert_one({
        "id": oid, "tenant_id": TID, "user_id": admin["id"], "kind": kind, "ids": ids,
        "reason": "TEST_restore_reason", "code_hash": hashlib.sha256(f"{oid}:123456".encode()).hexdigest(),
        "attempts": 0, "used": False, "created_at": _now(),
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()})
    CREATED["otps"].append(oid)
    r = requests.post(f"{API}/finance/pending/bulk-delete/confirm", headers=h, json={"otp_id": oid, "code": "123456"})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    mdb.service_requests.delete_many({"id": {"$in": CREATED["srs"]}})
    mdb.invoices.delete_many({"id": {"$in": CREATED["invoices"]}})
    mdb.deleted_invoices.delete_many({"id": {"$in": CREATED["invoices"]}})
    mdb.bulk_delete_otps.delete_many({"id": {"$in": CREATED["otps"]}})
    mdb.audit_logs.delete_many({"tenant_id": TID, "target": {"$in": CREATED["srs"] + CREATED["inv_nos"]}})
    mdb.users.delete_many({"id": {"$in": CREATED["users"]}})


# --- RBAC
@pytest.mark.parametrize("role", ["office_staff", "manager", "hr", "service_coordinator", "govt"])
def test_non_admin_forbidden(role):
    hh = _tok(_active_user(role))
    assert requests.get(f"{API}/finance/pending/deleted", headers=hh).status_code == 403
    assert requests.post(f"{API}/finance/pending/deleted/drafts/x/restore", headers=hh).status_code == 403
    assert requests.post(f"{API}/finance/pending/deleted/service-requests/x/restore", headers=hh).status_code == 403
    assert requests.get(f"{API}/finance/pending/deletion-report", params={"month": "2026-01"}, headers=hh).status_code == 403


def test_unauth_401():
    assert requests.get(f"{API}/finance/pending/deleted").status_code == 401
    assert requests.get(f"{API}/finance/pending/deletion-report", params={"month": "2026-01"}).status_code == 401


def test_admin_role_allowed():
    hh = _tok(_test_user("admin"))
    r = requests.get(f"{API}/finance/pending/deleted", headers=hh)
    assert r.status_code == 200 and r.json()["days"] == 30


# --- Draft delete → list → restore
def test_draft_restore_flow(admin, h):
    sr = _seed_sr()
    iid, no = _seed_draft(sr)
    assert _delete(admin, h, "drafts", [iid])["deleted"] == 1
    d = requests.get(f"{API}/finance/pending/deleted", headers=h).json()
    row = next((x for x in d["drafts"] if x["id"] == iid), None)
    assert row and row["invoice_no"] == no and row["delete_reason"] == "TEST_restore_reason"
    assert row["customer_name"] == "TEST_Cust" and row["deleted_by_name"] and row["deleted_at"]
    r = requests.post(f"{API}/finance/pending/deleted/drafts/{iid}/restore", headers=h)
    assert r.status_code == 200 and r.json() == {"restored": True, "invoice_no": no}
    drafts = requests.get(f"{API}/finance/draft-invoices", headers=h).json()
    assert iid in {x["id"] for x in drafts}
    s = mdb.service_requests.find_one({"id": sr})
    assert "billing_closed" not in s and s["draft_invoice_id"] == iid
    assert s["events"][-1]["type"] == "draft_invoice_restored"
    d = requests.get(f"{API}/finance/pending/deleted", headers=h).json()
    assert iid not in {x["id"] for x in d["drafts"]}
    assert requests.post(f"{API}/finance/pending/deleted/drafts/{iid}/restore", headers=h).status_code == 404


def test_draft_restore_409_conflict(admin, h):
    sr = _seed_sr()
    iid, no = _seed_draft(sr)
    _delete(admin, h, "drafts", [iid])
    clash = str(uuid.uuid4())
    CREATED["invoices"].append(clash)
    mdb.invoices.insert_one({"id": clash, "tenant_id": TID, "invoice_no": no, "status": "draft"})
    r = requests.post(f"{API}/finance/pending/deleted/drafts/{iid}/restore", headers=h)
    assert r.status_code == 409, r.text


def test_draft_restore_older_than_30_days_404(h):
    iid = str(uuid.uuid4())
    CREATED["invoices"].append(iid)
    mdb.deleted_invoices.insert_one({"id": iid, "tenant_id": TID, "invoice_no": f"TEST_OLD-{iid[:6]}",
                                     "deleted_at": (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()})
    assert iid not in {x["id"] for x in requests.get(f"{API}/finance/pending/deleted", headers=h).json()["drafts"]}
    assert requests.post(f"{API}/finance/pending/deleted/drafts/{iid}/restore", headers=h).status_code == 404
    assert requests.post(f"{API}/finance/pending/deleted/drafts/nonexistent/restore", headers=h).status_code == 404


def test_draft_delete_restore_twice(admin, h):
    """Same draft deleted → restored → deleted again → restored again."""
    sr = _seed_sr()
    iid, _ = _seed_draft(sr)
    _delete(admin, h, "drafts", [iid])
    assert requests.post(f"{API}/finance/pending/deleted/drafts/{iid}/restore", headers=h).status_code == 200
    _delete(admin, h, "drafts", [iid])
    r = requests.post(f"{API}/finance/pending/deleted/drafts/{iid}/restore", headers=h)
    assert r.status_code == 200, r.text
    d = requests.get(f"{API}/finance/pending/deleted", headers=h).json()
    assert iid not in {x["id"] for x in d["drafts"]}, "restored draft still listed in Recently deleted"


# --- SR delete → list → restore
def test_sr_restore_flow(admin, h):
    sr = _seed_sr()
    _delete(admin, h, "sr_pending", [sr])
    d = requests.get(f"{API}/finance/pending/deleted", headers=h).json()
    row = next((x for x in d["service_requests"] if x["id"] == sr), None)
    assert row and row["delete_reason"] == "TEST_restore_reason" and row["deleted_by_name"]
    r = requests.post(f"{API}/finance/pending/deleted/service-requests/{sr}/restore", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "COMPLETED"
    s = mdb.service_requests.find_one({"id": sr})
    assert s["status"] == "COMPLETED" and "deleted_at" not in s and s["restored_by"] == admin["id"]
    pend = requests.get(f"{API}/finance/pending-invoices", headers=h).json()
    assert sr in {p["id"] for p in pend}
    assert requests.post(f"{API}/finance/pending/deleted/service-requests/{sr}/restore", headers=h).status_code == 404


def test_sr_restore_old_404(h):
    sr = _seed_sr(status="DELETED", status_before_delete="COMPLETED",
                  deleted_at=(datetime.now(timezone.utc) - timedelta(days=40)).isoformat())
    assert sr not in {x["id"] for x in requests.get(f"{API}/finance/pending/deleted", headers=h).json()["service_requests"]}
    assert requests.post(f"{API}/finance/pending/deleted/service-requests/{sr}/restore", headers=h).status_code == 404


# --- Deletion report
def test_deletion_report(admin, h):
    sr = _seed_sr()
    sr2 = _seed_sr()
    iid, no = _seed_draft(sr)
    _delete(admin, h, "drafts", [iid])
    _delete(admin, h, "sr_pending", [sr2])
    requests.post(f"{API}/finance/pending/deleted/service-requests/{sr2}/restore", headers=h)
    month = datetime.now(IST).strftime("%Y-%m")
    r = requests.get(f"{API}/finance/pending/deletion-report", params={"month": month}, headers=h)
    assert r.status_code == 200, r.text
    data = r.json()
    rows = {x["ref"]: x for x in data["rows"]}
    dr = rows[no]
    assert dr["kind"] == "draft" and dr["customer_name"] == "TEST_Cust" and dr["amount"] == 123.0
    assert dr["reason"] == "TEST_restore_reason" and dr["restored_at"] is None
    assert dr["deleted_by"] and dr["deleted_by"] != admin["id"]
    srr = rows[f"TEST_SR-{sr2[:6]}"]
    assert srr["kind"] == "sr" and srr["restored_at"] and srr["restored_by"]
    t = data["totals"]
    assert t["drafts"] == sum(x["kind"] == "draft" for x in data["rows"])
    assert t["restored"] == sum(bool(x["restored_at"]) for x in data["rows"])
    other = requests.get(f"{API}/finance/pending/deletion-report", params={"month": "2020-01"}, headers=h).json()
    assert no not in {x["ref"] for x in other["rows"]}


@pytest.mark.parametrize("m", ["2026-13", "abc", "2026", "2026-00"])
def test_deletion_report_bad_month_400(h, m):
    r = requests.get(f"{API}/finance/pending/deletion-report", params={"month": m}, headers=h)
    assert r.status_code == 400, f"{m}: {r.status_code} {r.text}"
