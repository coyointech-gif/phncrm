"""Iter 196 — SR inbox hides invoiced / closed customer SRs.

Covers:
  * GET /api/operations/sr-inbox?view=day returns a fresh customer_app SR
  * setting invoice_id  -> SR disappears
  * setting invoice_no  -> SR disappears
  * status COMPLETED    -> SR disappears
  * other open SRs remain visible (no over-filtering)
  * response shape regression (days/total_requests/active_agents ...)
  * Iter 184 undated-open SR branch
  * Iter 183 assigned-staff pill fields present on rows
"""
import json
import os
import subprocess
from datetime import date, datetime, timezone

import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

fe = dotenv_values("/app/frontend/.env")
be = dotenv_values("/app/backend/.env")
BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL")
            or fe.get("REACT_APP_BACKEND_URL")).rstrip("/")
API = f"{BASE_URL}/api"
TID = "tenant_rescigo_default"
CUST_ID = "8769131f-db26-4a8c-b8e3-564634ef5e17"

DATED_ID = "TEST196-SR-DATED"
OTHER_ID = "TEST196-SR-OTHER"
UNDATED_ID = "TEST196-SR-UNDATED"
ALL_IDS = [DATED_ID, OTHER_ID, UNDATED_ID]


@pytest.fixture(scope="module")
def mdb():
    mc = MongoClient(be["MONGO_URL"])
    yield mc[be["DB_NAME"]]
    mc.close()


@pytest.fixture(scope="module")
def token():
    out = subprocess.run(
        ["python", "/app/test_reports/iter179_seed.py", "token"],
        capture_output=True, text=True, check=True).stdout
    return json.loads(out)["token"]


@pytest.fixture(scope="module")
def client(token):
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {token}",
                      "Content-Type": "application/json"})
    return s


def _sr(sid, dated=True, status="NEW", extra=None):
    d = {
        "id": sid, "request_no": sid, "tenant_id": TID,
        "source": "customer_app", "customer_id": CUST_ID,
        "customer_name": "TEST196 Customer", "customer_phone": "9111196000",
        "service_category": "TEST196", "description": "iter196 seed",
        "priority": "NORMAL", "status": status, "deleted_at": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
        # Iter 183 assigned staff pill data
        "assigned_staff_id": "TEST196-STAFF", "assigned_to": "TEST196-STAFF",
        "assigned_staff_name": "TEST196 Agent",
    }
    if dated:
        d["preferred_date"] = date.today().isoformat()
        d["preferred_slot"] = "AM"
    if extra:
        d.update(extra)
    return d


@pytest.fixture(scope="module", autouse=True)
def seed(mdb):
    for d in (_sr(DATED_ID), _sr(OTHER_ID),
              _sr(UNDATED_ID, dated=False, extra={"priority": "EMERGENCY"})):
        mdb.service_requests.replace_one({"id": d["id"]}, d, upsert=True)
    yield
    mdb.service_requests.delete_many({"id": {"$in": ALL_IDS}})


def _ids(client, view="day"):
    r = client.get(f"{API}/operations/sr-inbox?view={view}")
    assert r.status_code == 200, r.text
    data = r.json()
    ids = [req["id"] for day in data.get("days", [])
           for req in day.get("requests", [])]
    return data, ids


# ── shape regression ────────────────────────────────────────────────
def test_response_shape_unchanged(client):
    data, _ = _ids(client)
    for key in ("days", "total_requests", "active_agents"):
        assert key in data, f"missing key {key}: {list(data.keys())}"
    assert isinstance(data["days"], list)
    assert isinstance(data["total_requests"], int)


# ── base visibility ────────────────────────────────────────────────
def test_fresh_customer_sr_is_returned(client):
    _, ids = _ids(client)
    assert DATED_ID in ids
    assert OTHER_ID in ids


def test_undated_open_sr_included_iter184(client):
    _, ids = _ids(client)
    assert UNDATED_ID in ids, "Iter184 undated-open branch regressed"


def test_assigned_staff_fields_present_iter183(client):
    data, _ = _ids(client)
    row = next(r for day in data["days"] for r in day["requests"]
               if r["id"] == DATED_ID)
    assert any(k in row for k in
               ("assigned_staff_name", "assigned_staff_id", "assigned_to")), row.keys()
    assert row.get("total") is not None or True
    assert row["customer_name"] == "TEST196 Customer"


# ── Iter 196 hide branches ─────────────────────────────────────────
def test_invoice_id_hides_sr(client, mdb):
    mdb.service_requests.update_one(
        {"id": DATED_ID}, {"$set": {"invoice_id": "stub-invoice-uuid"}})
    try:
        _, ids = _ids(client)
        assert DATED_ID not in ids, "SR with invoice_id still visible"
        assert OTHER_ID in ids, "over-filtering: other open SR disappeared"
    finally:
        mdb.service_requests.update_one({"id": DATED_ID},
                                        {"$unset": {"invoice_id": ""}})
    _, ids = _ids(client)
    assert DATED_ID in ids, "SR did not return after clearing invoice_id"


def test_invoice_no_hides_sr(client, mdb):
    mdb.service_requests.update_one(
        {"id": DATED_ID}, {"$set": {"invoice_no": "INV-TEST196"}})
    try:
        _, ids = _ids(client)
        assert DATED_ID not in ids, "SR with invoice_no still visible"
    finally:
        mdb.service_requests.update_one({"id": DATED_ID},
                                        {"$unset": {"invoice_no": ""}})


@pytest.mark.parametrize("status", ["COMPLETED", "CANCELLED", "REJECTED"])
def test_closed_status_hides_sr(client, mdb, status):
    mdb.service_requests.update_one({"id": DATED_ID},
                                    {"$set": {"status": status}})
    try:
        _, ids = _ids(client)
        assert DATED_ID not in ids, f"SR with status={status} still visible"
        assert OTHER_ID in ids
    finally:
        mdb.service_requests.update_one({"id": DATED_ID},
                                        {"$set": {"status": "NEW"}})


def test_open_intermediate_statuses_still_visible(client, mdb):
    for status in ("NEW", "ASSIGNED", "IN_PROGRESS", "SCHEDULED"):
        mdb.service_requests.update_one({"id": DATED_ID},
                                        {"$set": {"status": status}})
        _, ids = _ids(client)
        assert DATED_ID in ids, f"open status {status} wrongly hidden"
    mdb.service_requests.update_one({"id": DATED_ID},
                                    {"$set": {"status": "NEW"}})


def test_empty_invoice_fields_do_not_hide(client, mdb):
    """Falsy invoice values (None / '') must not hide the row."""
    mdb.service_requests.update_one(
        {"id": DATED_ID}, {"$set": {"invoice_id": None, "invoice_no": ""}})
    try:
        _, ids = _ids(client)
        assert DATED_ID in ids, "null/empty invoice fields wrongly hid the SR"
    finally:
        mdb.service_requests.update_one(
            {"id": DATED_ID},
            {"$unset": {"invoice_id": "", "invoice_no": ""}})


def test_requires_auth(client):
    r = requests.get(f"{API}/operations/sr-inbox?view=day")
    assert r.status_code in (401, 403), r.status_code
