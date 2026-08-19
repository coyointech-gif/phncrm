"""Iteration 167 — Operations · Staff Assignment matrix filters, search, summary, build-route SR creation."""
import os
import re
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"


def _creds(section_name: str):
    content = Path("/app/memory/test_credentials.md").read_text(encoding="utf-8")
    if section_name not in content:
        pytest.fail(f"{section_name} missing from test_credentials.md")
    section = content.split(section_name, 1)[1].split("###", 1)[0]
    email = re.search(r"Email:\s*`([^`]+)`", section)
    password = re.search(r"Password:\s*`([^`]+)`", section)
    if not email or not password:
        pytest.fail(f"Credentials missing for {section_name}")
    return email.group(1), password.group(1)


@pytest.fixture(scope="module")
def mongo_db():
    client = MongoClient(os.environ["MONGO_URL"])
    database = client[os.environ["DB_NAME"]]
    yield database
    client.close()


def _login_2fa(mongo_db, email, password):
    started = datetime.now(timezone.utc).isoformat()
    ip = f"10.167.20.{int(time.time()) % 180 + 20}"
    login = requests.post(f"{API}/auth/login", json={"email": email, "password": password},
                          headers={"X-Forwarded-For": ip}, timeout=30)
    assert login.status_code == 200, login.text
    body = login.json()
    if body.get("access_token"):
        return {"Authorization": f"Bearer {body['access_token']}"}
    assert body.get("requires_otp") is True, body
    row = mongo_db.emails.find_one(
        {"template_kind": "login_otp", "to": email, "created_at": {"$gte": started}},
        sort=[("created_at", -1)],
    )
    assert row, f"OTP email audit row not found for {email}"
    match = re.search(r"(\d{4})\s+(\d{4})", row.get("subject", ""))
    assert match, row.get("subject")
    verified = requests.post(f"{API}/auth/login/verify-otp",
                             json={"challenge_id": body["challenge_id"],
                                   "otp": "".join(match.groups())}, timeout=30)
    assert verified.status_code == 200, verified.text
    token = verified.json().get("access_token")
    assert token
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def admin_headers(mongo_db):
    email, password = _creds("### Admin (2-step verification REQUIRED)")
    return _login_2fa(mongo_db, email, password)


@pytest.fixture(scope="module")
def baseline(admin_headers):
    r = requests.get(f"{API}/operations/assignments/matrix", headers=admin_headers, timeout=60)
    assert r.status_code == 200, r.text
    data = r.json()
    assert isinstance(data.get("customers"), list)
    assert data["count"] == len(data["customers"])
    assert data["count"] > 0, "No customers in DB — cannot verify filters"
    for c in data["customers"]:
        assert "_id" not in c
    return data["customers"]


# ── Matrix filters ────────────────────────────────────────────────
class TestMatrixFilters:
    def test_filter_by_district_and_lsgd(self, admin_headers, baseline):
        dist = next((c["district_id"] for c in baseline if c.get("district_id")), None)
        if not dist:
            pytest.fail("No customer has district_id — district filter cannot return data")
        r = requests.get(f"{API}/operations/assignments/matrix",
                         params={"district_id": dist}, headers=admin_headers, timeout=60)
        assert r.status_code == 200, r.text
        rows = r.json()["customers"]
        assert len(rows) > 0
        assert all(c.get("district_id") == dist for c in rows)

        lsgd = next((c["lsgd_id"] for c in baseline if c.get("lsgd_id")), None)
        if lsgd:
            r2 = requests.get(f"{API}/operations/assignments/matrix",
                              params={"lsgd_id": lsgd}, headers=admin_headers, timeout=60)
            assert r2.status_code == 200, r2.text
            rows2 = r2.json()["customers"]
            assert len(rows2) > 0
            assert all(c.get("lsgd_id") == lsgd for c in rows2)
            assert len(rows2) <= len(baseline)

    def test_filter_by_field_staff(self, admin_headers, baseline):
        fsid = next((c["responsible_field_staff_id"] for c in baseline
                     if c.get("responsible_field_staff_id")), None)
        if not fsid:
            pytest.skip("No customer has a responsible_field_staff_id")
        r = requests.get(f"{API}/operations/assignments/matrix",
                         params={"field_staff_id": fsid}, headers=admin_headers, timeout=60)
        assert r.status_code == 200, r.text
        rows = r.json()["customers"]
        assert len(rows) > 0
        assert all(c.get("responsible_field_staff_id") == fsid for c in rows)

    def test_filter_by_day_and_ward_and_hz(self, admin_headers, baseline):
        day = None
        for c in baseline:
            if c.get("service_days"):
                day = c["service_days"][0]
                break
        if day:
            r = requests.get(f"{API}/operations/assignments/matrix",
                             params={"day": day}, headers=admin_headers, timeout=60)
            assert r.status_code == 200, r.text
            rows = r.json()["customers"]
            assert len(rows) > 0
            assert all(day in (c.get("service_days") or []) for c in rows)
        for key, field in (("ward_id", "ward_id"), ("health_zone_id", "health_zone_id"),
                           ("office_staff_id", "responsible_office_staff_id"),
                           ("vehicle_id", "assigned_vehicle_id")):
            val = next((c[field] for c in baseline if c.get(field)), None)
            if not val:
                continue
            r = requests.get(f"{API}/operations/assignments/matrix",
                             params={key: val}, headers=admin_headers, timeout=60)
            assert r.status_code == 200, f"{key} -> {r.status_code} {r.text[:200]}"
            rows = r.json()["customers"]
            assert len(rows) > 0, f"{key}={val} returned empty"
            assert all(c.get(field) == val for c in rows)

    def test_filter_bogus_id_returns_empty(self, admin_headers):
        r = requests.get(f"{API}/operations/assignments/matrix",
                         params={"district_id": "does-not-exist-xyz"},
                         headers=admin_headers, timeout=60)
        assert r.status_code == 200, r.text
        assert r.json()["count"] == 0

    def test_unauthenticated_matrix_rejected(self):
        r = requests.get(f"{API}/operations/assignments/matrix", timeout=30)
        assert r.status_code in (401, 403), r.status_code


# ── Search (q param) ──────────────────────────────────────────────
class TestMatrixSearch:
    def test_search_by_name_fragment_case_insensitive(self, admin_headers, baseline):
        name = next((c["name"] for c in baseline if c.get("name") and len(c["name"]) >= 4), None)
        assert name, "No named customer"
        frag = name[:4]
        r = requests.get(f"{API}/operations/assignments/matrix",
                         params={"q": frag.upper()}, headers=admin_headers, timeout=60)
        assert r.status_code == 200, r.text
        rows = r.json()["customers"]
        assert len(rows) > 0
        assert len(rows) <= len(baseline)
        low = frag.lower()
        for c in rows:
            hay = " ".join(str(c.get(k) or "") for k in ("name", "phone", "customer_code")).lower()
            assert low in hay, c

    def test_search_by_phone(self, admin_headers, baseline):
        phone = next((c["phone"] for c in baseline if c.get("phone") and len(str(c["phone"])) >= 5), None)
        if not phone:
            pytest.skip("No customer phone")
        r = requests.get(f"{API}/operations/assignments/matrix",
                         params={"q": str(phone)[:6]}, headers=admin_headers, timeout=60)
        assert r.status_code == 200, r.text
        assert r.json()["count"] > 0

    def test_search_garbage_returns_empty(self, admin_headers):
        r = requests.get(f"{API}/operations/assignments/matrix",
                         params={"q": "zzqqxx-no-such-customer"},
                         headers=admin_headers, timeout=60)
        assert r.status_code == 200, r.text
        assert r.json()["count"] == 0
        assert r.json()["customers"] == []

    def test_search_regex_special_chars_safe(self, admin_headers):
        r = requests.get(f"{API}/operations/assignments/matrix",
                         params={"q": "a(b[c"}, headers=admin_headers, timeout=60)
        assert r.status_code == 200, r.text

    def test_search_combined_with_filter(self, admin_headers, baseline):
        cand = next((c for c in baseline if c.get("district_id") and c.get("name")), None)
        if not cand:
            pytest.skip("No customer with district + name")
        r = requests.get(f"{API}/operations/assignments/matrix",
                         params={"district_id": cand["district_id"], "q": cand["name"][:3]},
                         headers=admin_headers, timeout=60)
        assert r.status_code == 200, r.text
        rows = r.json()["customers"]
        assert any(c["id"] == cand["id"] for c in rows), "combined filter+q dropped the match"


# ── Summary (calendar) ────────────────────────────────────────────
class TestSummary:
    def test_summary_shape(self, admin_headers):
        r = requests.get(f"{API}/operations/assignments/summary", headers=admin_headers, timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        for key in ("per_field_staff", "per_office_staff", "per_vehicle", "per_day"):
            assert isinstance(d.get(key), list), key
        assert isinstance(d.get("unassigned"), int)
        assert len(d["per_day"]) == 7
        assert [x["day"] for x in d["per_day"]] == ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
        for x in d["per_day"]:
            assert isinstance(x["count"], int)
        for x in d["per_field_staff"]:
            assert {"id", "name", "count"} <= set(x.keys())
        counts = [x["count"] for x in d["per_field_staff"]]
        assert counts == sorted(counts, reverse=True)

    def test_summary_field_staff_counts_match_matrix(self, admin_headers):
        s = requests.get(f"{API}/operations/assignments/summary", headers=admin_headers, timeout=60).json()
        if not s["per_field_staff"]:
            pytest.skip("no assigned field staff")
        top = s["per_field_staff"][0]
        m = requests.get(f"{API}/operations/assignments/matrix",
                         params={"field_staff_id": top["id"]}, headers=admin_headers, timeout=60)
        assert m.status_code == 200, m.text
        assert m.json()["count"] == top["count"], (m.json()["count"], top)


# ── Build route (SR creation) ─────────────────────────────────────
class TestBuildRoute:
    @pytest.fixture(scope="class")
    def route_target(self, admin_headers):
        s = requests.get(f"{API}/operations/assignments/summary", headers=admin_headers, timeout=60).json()
        if not s["per_field_staff"]:
            pytest.skip("no field staff assignments to build a route from")
        fsid = s["per_field_staff"][0]["id"]
        m = requests.get(f"{API}/operations/assignments/matrix",
                         params={"field_staff_id": fsid}, headers=admin_headers, timeout=60).json()
        cids = [c["id"] for c in m["customers"]][:2]
        assert cids
        return fsid, cids

    def test_build_route_without_sr(self, admin_headers, mongo_db, route_target):
        fsid, cids = route_target
        date = (datetime.now(timezone.utc) + timedelta(days=9)).date().isoformat()
        r = requests.post(f"{API}/operations/assignments/build-route",
                          json={"field_staff_id": fsid, "date": date,
                                "customer_ids": cids, "create_service_requests": False},
                          headers=admin_headers, timeout=120)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["ok"] is True
        assert d.get("srs_created", 0) == 0
        assert d["sequence_count"] == len(cids)
        assert sorted(d["ordered_customer_ids"]) == sorted(cids)
        tasks = mongo_db.field_staff_tasks.count_documents(
            {"staff_id": fsid, "date": date, "customer_id": {"$in": cids}})
        assert tasks == len(cids), f"expected {len(cids)} tasks, got {tasks}"
        srs = mongo_db.service_requests.count_documents(
            {"scheduled_date": date, "source": "assignment_route"})
        assert srs == 0, "SRs created even though create_service_requests=false"

    def test_build_route_with_sr_creates_docs(self, admin_headers, mongo_db, route_target):
        fsid, cids = route_target
        date = (datetime.now(timezone.utc) + timedelta(days=10)).date().isoformat()
        r = requests.post(f"{API}/operations/assignments/build-route",
                          json={"field_staff_id": fsid, "date": date,
                                "customer_ids": cids, "create_service_requests": True},
                          headers=admin_headers, timeout=120)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d.get("srs_created", 0) == len(cids), d
        docs = list(mongo_db.service_requests.find(
            {"scheduled_date": date, "source": "assignment_route"}, {"_id": 0}))
        assert len(docs) == len(cids), f"{len(docs)} SR docs in DB"
        for doc in docs:
            assert doc["assigned_staff_id"] == fsid
            assert doc["status"] == "SCHEDULED"
            assert doc["customer_id"] in cids
            assert doc["request_no"].startswith("SR-RT-")
        # unique request numbers
        assert len({d0["request_no"] for d0 in docs}) == len(docs), \
            "duplicate request_no generated for route SRs"
        # verify SR is visible through the API
        api = requests.get(f"{API}/service-requests", params={"limit": 200},
                           headers=admin_headers, timeout=60)
        if api.status_code == 200:
            payload = api.json()
            items = payload if isinstance(payload, list) else (
                payload.get("items") or payload.get("service_requests") or [])
            ids = {i.get("id") for i in items}
            assert any(doc["id"] in ids for doc in docs) or len(items) >= 200, \
                "route-created SR not returned by /api/service-requests"

    def test_build_route_bad_payload(self, admin_headers):
        date = (datetime.now(timezone.utc) + timedelta(days=11)).date().isoformat()
        r = requests.post(f"{API}/operations/assignments/build-route",
                          json={"date": date, "customer_ids": []},
                          headers=admin_headers, timeout=60)
        assert r.status_code == 422, r.status_code
        r2 = requests.post(f"{API}/operations/assignments/build-route",
                           json={"date": date, "customer_ids": ["nope-xyz"]},
                           headers=admin_headers, timeout=60)
        assert r2.status_code == 404, r2.status_code

    @pytest.fixture(scope="class", autouse=True)
    def cleanup(self, mongo_db):
        yield
        for off in (9, 10, 11):
            date = (datetime.now(timezone.utc) + timedelta(days=off)).date().isoformat()
            mongo_db.field_staff_tasks.delete_many({"date": date, "source": "assignment_route"})
            mongo_db.service_requests.delete_many({"scheduled_date": date, "source": "assignment_route"})


# ── Dropdown data sources used by the filter selects ──────────────
class TestFilterDataSources:
    @pytest.mark.parametrize("path", ["/locations", "/zones", "/staff", "/office-staff", "/vehicles"])
    def test_source_endpoints(self, admin_headers, path):
        r = requests.get(f"{API}{path}", headers=admin_headers, timeout=60)
        assert r.status_code == 200, f"{path} -> {r.status_code} {r.text[:200]}"


# ── Regression: bulk assign ───────────────────────────────────────
class TestBulkAssignRegression:
    def test_bulk_assign_updates_customers(self, admin_headers, mongo_db, baseline):
        staff = requests.get(f"{API}/staff", headers=admin_headers, timeout=60).json()
        items = staff if isinstance(staff, list) else (staff.get("items") or staff.get("staff") or [])
        if not items:
            pytest.skip("no field staff")
        fs = items[0]
        cust = baseline[0]
        before = mongo_db.customers.find_one({"id": cust["id"]}, {"_id": 0})
        r = requests.post(f"{API}/operations/assignments/bulk",
                          json={"customer_ids": [cust["id"]],
                                "responsible_field_staff_id": fs["id"],
                                "service_days": ["mon", "wed"],
                                "reason": "TEST_iter167 regression"},
                          headers=admin_headers, timeout=60)
        assert r.status_code == 200, r.text
        assert r.json()["customer_count"] == 1
        after = mongo_db.customers.find_one({"id": cust["id"]}, {"_id": 0})
        assert after["responsible_field_staff_id"] == fs["id"]
        assert after.get("responsible_field_staff_name") == fs.get("name")
        assert set(after.get("service_days") or []) == {"mon", "wed"}
        assert mongo_db.assignment_history.count_documents(
            {"customer_id": cust["id"], "kind": "bulk_assign"}) > 0
        # restore
        mongo_db.customers.update_one({"id": cust["id"]}, {"$set": {
            "responsible_field_staff_id": before.get("responsible_field_staff_id"),
            "responsible_field_staff_name": before.get("responsible_field_staff_name"),
            "service_days": before.get("service_days") or [],
        }})
