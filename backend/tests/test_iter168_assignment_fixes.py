"""Iter 168 — retest of the 4 Staff-Assignment fixes (see iteration_158.json).

Covers:
  1. customers collection dedupe + unique index (tenant_id, id)
  2. /assignments/summary parity (per_field_staff + unassigned == total customers)
     and matrix?unassigned=true / matrix?field_staff_id= parity used by CalendarView
  3. build-route guardrail: create_service_requests=true + field_staff_id=None -> 422
  4. build-route happy paths (SRs created / not created)
"""
import json
import os
from datetime import date, timedelta
from pathlib import Path

import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

frontend_env = dotenv_values("/app/frontend/.env")
backend_env = dotenv_values("/app/backend/.env")
BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL")
            or frontend_env.get("REACT_APP_BACKEND_URL")).rstrip("/")
API = f"{BASE_URL}/api"

SAM_ID = "7a11c9d5-8baa-455b-86d5-d510cfe21ee8"
VIPIN_ID = "d2fe8ba8-4b1d-4d0c-9bd3-3e05fb8dc4e7"  # resolved dynamically below


# ─── fixtures ────────────────────────────────────────────────────
@pytest.fixture(scope="session")
def token():
    p = Path("/app/test_reports/token_iter167.json")
    if not p.exists():
        pytest.fail("token_iter167.json missing — run gen_token_iter167.py")
    return json.loads(p.read_text())["token"]


@pytest.fixture(scope="session")
def client(token):
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {token}",
                      "Content-Type": "application/json"})
    return s


@pytest.fixture(scope="session")
def mongo():
    c = MongoClient(backend_env["MONGO_URL"])
    return c[backend_env["DB_NAME"]]


@pytest.fixture(scope="session")
def created(client, mongo):
    """Track SR / task docs created by build-route so we can clean up."""
    bucket = {"dates": []}
    yield bucket
    for d in bucket["dates"]:
        mongo.service_requests.delete_many({"scheduled_date": d})
        mongo.tasks.delete_many({"date": d})
        mongo.staff_tasks.delete_many({"date": d})


# ─── Fix 1 · customers dedupe + unique index ─────────────────────
class TestCustomerDedupe:
    def test_unique_index_exists(self, mongo):
        info = mongo.customers.index_information()
        assert "uniq_tenant_customer_id" in info, list(info)
        idx = info["uniq_tenant_customer_id"]
        assert idx["unique"] is True
        assert idx["key"] == [("tenant_id", 1), ("id", 1)]

    def test_no_duplicate_customer_ids(self, mongo):
        dups = list(mongo.customers.aggregate([
            {"$group": {"_id": {"t": "$tenant_id", "i": "$id"}, "n": {"$sum": 1}}},
            {"$match": {"n": {"$gt": 1}}},
        ]))
        assert dups == [], f"duplicate customer ids still present: {dups}"

    @pytest.mark.parametrize("cid", [
        "938f0ab3-19f8-4bd4-ac0f-ccb175aea3b0",
        "e041befc-3d77-4751-a5e1-d77cd2723a45",
        "cfd4f46b-b58f-4f29-a2d5-a98988bd584c",
    ])
    def test_previously_duplicated_ids_now_single(self, mongo, cid):
        assert mongo.customers.count_documents({"id": cid}) == 1

    def test_search_swachh_rank_count_matches_unique_rows(self, client):
        r = client.get(f"{API}/operations/assignments/matrix",
                       params={"q": "Swachh rank"})
        assert r.status_code == 200, r.text
        data = r.json()
        rows = data["customers"]
        assert data["count"] == len(rows)
        ids = [c["id"] for c in rows]
        assert len(ids) == len(set(ids)), f"duplicate ids in matrix response: {ids}"


# ─── Fix 2 · summary drives CalendarView totals ──────────────────
class TestSummaryParity:
    def test_summary_totals_equal_total_customers(self, client, mongo):
        r = client.get(f"{API}/operations/assignments/summary")
        assert r.status_code == 200, r.text
        s = r.json()
        total_docs = mongo.customers.count_documents(
            {"tenant_id": "tenant_rescigo_default"})
        assigned = sum(x["count"] for x in s["per_field_staff"])
        assert assigned + s["unassigned"] == total_docs, (
            assigned, s["unassigned"], total_docs)
        assert s["unassigned"] > 0

    def test_matrix_unassigned_matches_summary_when_under_limit(self, client):
        s = client.get(f"{API}/operations/assignments/summary").json()
        r = client.get(f"{API}/operations/assignments/matrix",
                       params={"unassigned": "true", "limit": 5000})
        assert r.status_code == 200, r.text
        assert r.json()["count"] == s["unassigned"]

    def test_matrix_per_field_staff_matches_summary(self, client):
        s = client.get(f"{API}/operations/assignments/summary").json()
        for fs in s["per_field_staff"][:3]:
            r = client.get(f"{API}/operations/assignments/matrix",
                           params={"field_staff_id": fs["id"], "limit": 5000})
            assert r.status_code == 200, r.text
            assert r.json()["count"] == fs["count"], fs


# ─── Fix 3 · build-route guardrail ───────────────────────────────
class TestBuildRouteGuardrail:
    def _cust_ids(self, client, n=2):
        r = client.get(f"{API}/operations/assignments/matrix",
                       params={"field_staff_id": SAM_ID})
        return [c["id"] for c in r.json()["customers"][:n]]

    def test_422_when_create_sr_true_and_no_field_staff(self, client):
        ids = self._cust_ids(client)
        assert ids, "no customers assigned to sam — cannot run test"
        target = str(date.today() + timedelta(days=31))
        r = client.post(f"{API}/operations/assignments/build-route", json={
            "field_staff_id": None, "date": target,
            "customer_ids": ids, "create_service_requests": True,
        })
        assert r.status_code == 422, f"{r.status_code} {r.text}"
        detail = str(r.json().get("detail", ""))
        assert "field staff" in detail.lower(), detail

    def test_no_field_staff_with_create_sr_false_still_ok(self, client, created):
        ids = self._cust_ids(client)
        target = str(date.today() + timedelta(days=32))
        created["dates"].append(target)
        r = client.post(f"{API}/operations/assignments/build-route", json={
            "field_staff_id": None, "date": target,
            "customer_ids": ids, "create_service_requests": False,
        })
        assert r.status_code == 200, r.text
        assert r.json().get("ok") is True

    def test_happy_path_creates_srs(self, client, created, mongo):
        ids = self._cust_ids(client, 3)
        target = str(date.today() + timedelta(days=33))
        created["dates"].append(target)
        r = client.post(f"{API}/operations/assignments/build-route", json={
            "field_staff_id": SAM_ID, "date": target,
            "customer_ids": ids, "create_service_requests": True,
        })
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["srs_created"] == len(ids), body
        assert body["tasks_created"] == len(ids), body
        srs = list(mongo.service_requests.find(
            {"scheduled_date": target}, {"_id": 0, "request_no": 1, "status": 1,
                                          "assigned_staff_id": 1}))
        assert len(srs) == len(ids), srs
        for sr in srs:
            assert sr["assigned_staff_id"] == SAM_ID
            assert sr["request_no"].startswith("SR-RT-")

    def test_happy_path_no_srs_when_flag_false(self, client, created, mongo):
        ids = self._cust_ids(client, 3)
        target = str(date.today() + timedelta(days=34))
        created["dates"].append(target)
        r = client.post(f"{API}/operations/assignments/build-route", json={
            "field_staff_id": SAM_ID, "date": target,
            "customer_ids": ids, "create_service_requests": False,
        })
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["srs_created"] == 0, body
        assert body["tasks_created"] == len(ids), body
        assert mongo.service_requests.count_documents({"scheduled_date": target}) == 0


# ─── Fix 4 · route-builder empty roster (backend side) ───────────
class TestEmptyRoster:
    def test_field_staff_with_zero_customers_returns_empty_list(self, client):
        s = client.get(f"{API}/operations/assignments/summary").json()
        busy = {x["id"] for x in s["per_field_staff"]}
        staff = client.get(f"{API}/staff").json()
        rows = staff if isinstance(staff, list) else staff.get("staff", [])
        idle = [x for x in rows if x.get("id") not in busy]
        assert idle, "every field staff has customers — cannot test empty roster"
        r = client.get(f"{API}/operations/assignments/matrix",
                       params={"field_staff_id": idle[0]["id"]})
        assert r.status_code == 200, r.text
        assert r.json()["count"] == 0
        assert r.json()["customers"] == []


# ─── Regression · filters + search ───────────────────────────────
class TestFilterRegression:
    @pytest.mark.parametrize("param", [
        "district_id", "lsgd_id", "ward_id", "health_zone_id",
        "office_staff_id", "vehicle_id",
    ])
    def test_filters_accept_param_and_return_subset(self, client, param):
        total = client.get(f"{API}/operations/assignments/matrix",
                           params={"limit": 5000}).json()["count"]
        r = client.get(f"{API}/operations/assignments/matrix",
                       params={param: "__nonexistent__", "limit": 5000})
        assert r.status_code == 200, r.text
        assert r.json()["count"] == 0
        assert total > 0

    @pytest.mark.parametrize("day", ["mon", "thu", "sun"])
    def test_day_filter(self, client, day):
        r = client.get(f"{API}/operations/assignments/matrix",
                       params={"day": day, "limit": 5000})
        assert r.status_code == 200, r.text
        for c in r.json()["customers"]:
            assert day in (c.get("service_days") or [])

    def test_search_q_case_insensitive(self, client):
        a = client.get(f"{API}/operations/assignments/matrix",
                       params={"q": "swachh", "limit": 5000}).json()
        b = client.get(f"{API}/operations/assignments/matrix",
                       params={"q": "SWACHH", "limit": 5000}).json()
        assert a["count"] == b["count"] and a["count"] > 0

    def test_bulk_assign_roundtrip(self, client, mongo):
        r = client.get(f"{API}/operations/assignments/matrix",
                       params={"field_staff_id": SAM_ID})
        cust = r.json()["customers"][0]
        before = mongo.customers.find_one({"id": cust["id"]},
                                          {"_id": 0, "service_days": 1})
        resp = client.post(f"{API}/operations/assignments/bulk", json={
            "customer_ids": [cust["id"]],
            "responsible_field_staff_id": SAM_ID,
            "service_days": before.get("service_days") or ["thu"],
            "reason": "TEST_iter168 regression",
        })
        assert resp.status_code == 200, resp.text
        assert resp.json()["updated"] == 1
        after = client.get(f"{API}/operations/assignments/matrix",
                           params={"field_staff_id": SAM_ID}).json()
        assert any(c["id"] == cust["id"] for c in after["customers"])
