"""Iter 289 — field-staff GST per-line fix + /finance/gst-fix/* endpoints.

Isolated TEST_ tenant: package 380 (5% incl) + excess 500 (5% incl) + extra 54
(no meta → tenant 18% excl).  Correct total 943.72 / GST 51.63; the old flat
formula gave 1033.72.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402
load_dotenv("/app/backend/.env")

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
OLD_TOTAL, NEW_TOTAL, NEW_GST = 1033.72, 943.72, 51.63


def _tok(payload):
    payload["exp"] = datetime.now(timezone.utc) + timedelta(hours=2)
    return jwt.encode(payload, os.environ["JWT_SECRET"], algorithm="HS256")


def _user_hdr(u):
    return {"Authorization": "Bearer " + _tok({"sub": u["id"], "email": u["email"], "role": u["role"],
                                               "tenant_id": u["tenant_id"], "type": "access"})}


@pytest.fixture(scope="module")
def mdb():
    c = MongoClient(os.environ["MONGO_URL"])
    yield c[os.environ["DB_NAME"]]
    c.close()


@pytest.fixture(scope="module")
def S(mdb):
    run = uuid.uuid4().hex[:8]
    tid = f"TEST_iter289_{run}"
    now = datetime.now(timezone.utc).isoformat()
    today = now[:10]
    staff = {"id": f"TEST_st_{run}", "tenant_id": tid, "name": "TEST 289 Staff", "phone": "9000289000",
             "role": "field_staff", "status": "on_duty", "active": True}
    mdb.field_staff.insert_one(dict(staff))
    mdb.staff_duty_sessions.insert_one({"id": uuid.uuid4().hex, "tenant_id": tid, "staff_id": staff["id"],
                                        "date": today, "status": "ON_DUTY_ACTIVE", "start_time": now,
                                        "end_time": None, "events": [], "created_at": now})
    wt = {"id": f"wt_{run}", "tenant_id": tid, "waste_name": "TEST Bio", "category": "biodegradable",
          "customer_rate": 10.0, "rate_per_kg": 10.0, "transaction_type": "CHARGE"}
    mdb.waste_types.insert_one(dict(wt))
    pkg = {"id": f"pkg_{run}", "tenant_id": tid, "name": "TEST 289 Pkg", "price": 380,
           "gst_percent": 5, "gst_inclusive": True,
           "items": [{"kind": "waste", "category": "biodegradable", "name": "Bio", "allowed_quantity": 10,
                      "excess_rate": 50, "gst_percent": 5, "gst_inclusive": True}]}
    mdb.packages.insert_one(dict(pkg))
    mdb.finance_settings.insert_one({"tenant_id": tid, "invoice_verification_required": True,
                                     "allow_non_qr_categories": ["biodegradable"], "invoice_prefix": "T289",
                                     "gst_rate": 18})
    cust = {"id": f"cust_{run}", "tenant_id": tid, "name": "TEST 289 Customer", "phone": "9289000000",
            "phone_normalized": "9289000000", "package_id": pkg["id"], "status": "active"}
    mdb.customers.insert_one(dict(cust))
    ex = {"id": f"ex_{run}", "tenant_id": tid, "name": "Bag", "type": "Bag", "amount": 54, "status": "active"}
    mdb.extra_charges.insert_one(dict(ex))
    task = {"id": f"task_{run}", "tenant_id": tid, "assigned_staff_id": staff["id"], "status": "in_progress",
            "customer_id": cust["id"], "created_at": now}
    mdb.tasks.insert_one(dict(task))
    users = {}
    for role in ("admin", "superadmin", "manager", "office_staff", "hr"):
        u = {"id": f"TEST_u_{role}_{run}", "tenant_id": tid, "email": f"test_{role}_{run}@x.io",
             "role": role, "name": f"TEST {role}", "active": True}
        mdb.users.insert_one(dict(u))
        users[role] = u
    staff_hdr = {"Authorization": "Bearer " + _tok({"sub": staff["id"], "phone": staff["phone"], "tenant_id": tid,
                                                    "device_id": "t", "type": "staff"})}
    yield {"run": run, "tid": tid, "pkg": pkg, "wt": wt, "cust": cust, "ex": ex, "task": task,
           "staff_hdr": staff_hdr, "users": users, "admin_hdr": _user_hdr(users["admin"])}
    for coll in ("field_staff", "staff_duty_sessions", "customers", "packages", "waste_types", "extra_charges",
                 "finance_settings", "invoices", "tasks", "task_logs", "users", "audit_logs", "alerts",
                 "qr_chain_of_custody", "counters", "invoice_counters", "service_requests"):
        mdb[coll].delete_many({"tenant_id": tid})


def _preview(S, iid):
    r = requests.post(f"{API}/finance/draft-invoices/{iid}/preview", headers=S["admin_hdr"], timeout=20,
                      json={"waste_lines": [{"waste_type_id": S["wt"]["id"], "quantity_kg": 20}],
                            "extra_charge_ids": [S["ex"]["id"]]})
    assert r.status_code == 200, r.text
    return r.json()


# --- field staff creation paths now use per-line GST ---
def test_pos_create_invoice_per_line_gst(S, mdb):
    r = requests.post(f"{API}/staff-app/pos/create-invoice", headers=S["staff_hdr"], timeout=20, json={
        "customer_id": S["cust"]["id"], "package_id": S["pkg"]["id"], "bags": [],
        "non_qr_lines": [{"waste_type_id": S["wt"]["id"], "quantity_kg": 20}],
        "extra_charge_ids": [S["ex"]["id"]]})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["total"] == NEW_TOTAL and d["gst_amount"] == NEW_GST
    inv = mdb.invoices.find_one({"id": d["invoice_id"]}, {"_id": 0})
    assert inv["source"] == "pos_field" and inv["status"] == "draft"
    assert inv["total"] == NEW_TOTAL and inv["gst_amount"] == NEW_GST
    assert len(inv["gst_breakdown"]) == 3
    assert inv["gst_added"] == 9.72
    p = _preview(S, d["invoice_id"])
    assert p["delta_total"] == 0 and p["total"] == NEW_TOTAL
    S["pos_id"] = d["invoice_id"]


def test_task_draft_invoice_per_line_gst(S, mdb):
    r = requests.post(f"{API}/staff-app/tasks/{S['task']['id']}/draft-invoice", headers=S["staff_hdr"],
                      timeout=20, json={"bag_type": "non_qr",
                                        "primary": {"package_id": S["pkg"]["id"], "waste_lines": [
                                            {"waste_type_id": S["wt"]["id"], "quantity_kg": 20, "manual": True}]},
                                        "extra_charge_ids": [S["ex"]["id"]]})
    assert r.status_code == 200, r.text
    inv = mdb.invoices.find_one({"tenant_id": S["tid"], "task_id": S["task"]["id"]}, {"_id": 0})
    assert inv and inv["source"] == "staff_field"
    assert inv["total"] == NEW_TOTAL and inv["gst_amount"] == NEW_GST
    assert inv["gst_embedded"] == 41.91
    p = _preview(S, inv["id"])
    assert p["delta_total"] == 0
    S["task_inv_id"] = inv["id"]


# --- gst-fix endpoints ---
def _seed_old(S, mdb, status, pay, suffix):
    src = mdb.invoices.find_one({"id": S["pos_id"]}, {"_id": 0})
    doc = {**src, "id": f"TEST_old_{suffix}_{S['run']}", "invoice_no": f"TEST_OLD-{suffix}-{S['run']}",
           "status": status, "payment_status": pay, "gst_amount": 99.72, "total": OLD_TOTAL,
           "source": "staff_field", "created_at": datetime.now(timezone.utc).isoformat()}
    for k in ("gst_added", "gst_embedded", "gst_breakdown"):
        doc.pop(k, None)
    mdb.invoices.insert_one(dict(doc))
    return doc


def test_scan_lists_only_wrong_bills(S, mdb):
    S["old_draft"] = _seed_old(S, mdb, "draft", "draft", "D")
    S["old_issued"] = _seed_old(S, mdb, "issued", "unpaid", "I")
    S["old_paid"] = _seed_old(S, mdb, "issued", "paid", "P")
    r = requests.get(f"{API}/finance/gst-fix/drafts", headers=S["admin_hdr"], timeout=20)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["scanned"] == 3  # pos + task drafts (correct) + old draft
    assert [x["id"] for x in d["rows"]] == [S["old_draft"]["id"]]
    row = d["rows"][0]
    assert row["old_total"] == OLD_TOTAL and row["correct_total"] == NEW_TOTAL and row["delta"] == -90.0
    assert row["correct_gst"] == NEW_GST and "_agg" not in row
    assert d["total_delta"] == -90.0
    p = _preview(S, S["old_draft"]["id"])
    assert p["delta_total"] == -90.0

    r = requests.get(f"{API}/finance/gst-fix/issued-check", headers=S["admin_hdr"], timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    assert {x["id"] for x in d["rows"]} == {S["old_issued"]["id"], S["old_paid"]["id"]}
    assert d["paid_count"] == 1 and d["total_delta"] == -180.0


def test_apply_fixes_drafts_only(S, mdb):
    r = requests.post(f"{API}/finance/gst-fix/drafts/apply", headers=S["admin_hdr"], timeout=30)
    assert r.status_code == 200, r.text
    assert r.json()["fixed"] == 1
    inv = mdb.invoices.find_one({"id": S["old_draft"]["id"]}, {"_id": 0})
    assert inv["total"] == NEW_TOTAL and inv["gst_amount"] == NEW_GST
    assert inv["items"] == S["old_draft"]["items"]
    assert inv["status"] == "draft"
    assert len(inv["gst_recalc_history"]) == 1
    h = inv["gst_recalc_history"][0]
    assert h["old_total"] == OLD_TOTAL and h["new_total"] == NEW_TOTAL and h["by"] == S["users"]["admin"]["id"]
    assert mdb.audit_logs.count_documents({"tenant_id": S["tid"], "action": "invoice.gst_recalc",
                                           "target": S["old_draft"]["invoice_no"]}) == 1
    for k in ("old_issued", "old_paid"):
        assert mdb.invoices.find_one({"id": S[k]["id"]})["total"] == OLD_TOTAL
    # drafts list now empty; second apply is a no-op
    assert requests.get(f"{API}/finance/gst-fix/drafts", headers=S["admin_hdr"], timeout=20).json()["rows"] == []
    assert requests.post(f"{API}/finance/gst-fix/drafts/apply", headers=S["admin_hdr"], timeout=20).json()["fixed"] == 0
    # issued-check still read-only list of 2
    assert len(requests.get(f"{API}/finance/gst-fix/issued-check", headers=S["admin_hdr"], timeout=20).json()["rows"]) == 2


def test_superadmin_allowed(S):
    r = requests.get(f"{API}/finance/gst-fix/drafts", headers=_user_hdr(S["users"]["superadmin"]), timeout=20)
    assert r.status_code == 200


@pytest.mark.parametrize("role", ["manager", "office_staff", "hr"])
def test_rbac_non_admin_403(S, role):
    h = _user_hdr(S["users"][role])
    assert requests.get(f"{API}/finance/gst-fix/drafts", headers=h, timeout=20).status_code == 403
    assert requests.post(f"{API}/finance/gst-fix/drafts/apply", headers=h, timeout=20).status_code == 403
    assert requests.get(f"{API}/finance/gst-fix/issued-check", headers=h, timeout=20).status_code == 403


def test_unauth_401():
    assert requests.get(f"{API}/finance/gst-fix/drafts", timeout=20).status_code == 401
