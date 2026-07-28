"""Iteration 131 route creation, SR handling, inline assignment, and AI suggestion tests."""
from __future__ import annotations

import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
TENANT_ID = os.environ["DEFAULT_TENANT_ID"]
SCHEDULED_DATE = "2028-06-15"
OPEN_STATUSES = {"NEW", "QUOTED", "APPROVED", "SCHEDULED", "IN_PROGRESS"}


def _credentials() -> tuple[str, str]:
    content = Path("/app/memory/test_credentials.md").read_text(encoding="utf-8")
    section = content.split("### Admin", 1)[1].split("###", 1)[0]
    email = re.search(r"Email:\s*`([^`]+)`", section)
    password = re.search(r"Password:\s*`([^`]+)`", section)
    if not email or not password:
        pytest.fail("Admin credentials are missing from /app/memory/test_credentials.md")
    return email.group(1), password.group(1)


@pytest.fixture(scope="session")
def mongo_db():
    client = MongoClient(os.environ["MONGO_URL"])
    yield client[os.environ["DB_NAME"]]
    client.close()


@pytest.fixture(scope="session")
def admin_login(mongo_db):
    """Complete the real password plus persisted-email OTP login flow."""
    email, password = _credentials()
    started = datetime.now(timezone.utc).isoformat()
    response = requests.post(
        f"{API}/auth/login",
        json={"email": email, "password": password},
        headers={"X-Forwarded-For": f"10.131.1.{int(time.time()) % 180 + 20}"},
        timeout=30,
    )
    assert response.status_code == 200, response.text
    challenge = response.json()
    assert challenge["requires_otp"] is True
    email_row = mongo_db.emails.find_one(
        {"template_kind": "login_otp", "to": email, "created_at": {"$gte": started}},
        sort=[("created_at", -1)],
    )
    assert email_row, "OTP email audit row was not persisted"
    match = re.search(r"(\d{4})\s+(\d{4})", email_row.get("subject", ""))
    assert match, email_row.get("subject")
    verify = requests.post(
        f"{API}/auth/login/verify-otp",
        json={"challenge_id": challenge["challenge_id"], "otp": "".join(match.groups())},
        timeout=30,
    )
    assert verify.status_code == 200, verify.text
    data = verify.json()
    assert data["user"]["email"] == email
    assert data["user"]["role"] == "admin"
    assert data["access_token"]
    cookies = verify.headers.get("set-cookie", "").lower()
    assert "httponly" in cookies, "OTP login did not set an HttpOnly cookie"
    return data


@pytest.fixture(scope="session")
def admin_headers(admin_login):
    return {"Authorization": f"Bearer {admin_login['access_token']}"}


@pytest.fixture(scope="session")
def route_seed(mongo_db):
    """Create isolated route customers, one open SR, staff, and vehicle."""
    run = uuid.uuid4().hex[:10]
    lsgd_id = f"TEST_iter131_lsgd_{run}"
    priority_lsgd_id = f"TEST_iter131_priority_lsgd_{run}"
    now = datetime.now(timezone.utc).isoformat()
    accesses = [
        "2_wheeler", "2_wheeler", "4_wheeler", "4_wheeler",
        "6_wheeler_truck", "6_wheeler_truck", "any",
    ]
    customers = []
    for index, access in enumerate(accesses):
        cid = f"TEST_iter131_customer_{run}_{index}"
        customer = {
            "id": cid,
            "tenant_id": TENANT_ID,
            "name": f"TEST Iter131 Customer {index}",
            "customer_code": f"TEST131{index}",
            "phone": f"90000131{index:02d}",
            "address": "TEST route address",
            "status": "active",
            "latitude": 9.90 + index * 0.002,
            "longitude": 76.25 + index * 0.002,
            "lsgd_id": lsgd_id,
            "zone_id": f"TEST_zone_{run}",
            "ward_id": f"TEST_ward_{run}",
            "vehicle_access": access,
            "vehicle_type": access,
            "service_frequency": "weekly",
            "created_at": now,
        }
        customers.append(customer)
    priority_customers = []
    for index in range(4):
        cid = f"TEST_iter131_priority_{run}_{index}"
        priority_customers.append({
            "id": cid,
            "tenant_id": TENANT_ID,
            "name": f"TEST Priority Customer {index}",
            "customer_code": f"TESTP131{index}",
            "phone": f"90000132{index:02d}",
            "address": "TEST priority address",
            "status": "active",
            "latitude": 10.00 + index * 0.002,
            "longitude": 76.30 + index * 0.002,
            "lsgd_id": priority_lsgd_id,
            "zone_id": f"TEST_priority_zone_{run}",
            "ward_id": f"TEST_priority_ward_{run}",
            "vehicle_access": "any",
            "vehicle_type": "any",
            "service_frequency": "weekly",
            "created_at": now,
        })
    mongo_db.customers.insert_many(customers + priority_customers)

    open_sr = {
        "id": f"TEST_iter131_sr_{run}",
        "tenant_id": TENANT_ID,
        "request_no": f"TEST-SR-{run}",
        "customer_id": customers[0]["id"],
        "customer_name": customers[0]["name"],
        "status": "NEW",
        "priority": "HIGH",
        "source": "customer",
        "created_at": now,
        "events": [],
    }
    priority_sr = {
        "id": f"TEST_iter131_priority_sr_{run}",
        "tenant_id": TENANT_ID,
        "request_no": f"TEST-PSR-{run}",
        "customer_id": priority_customers[-1]["id"],
        "customer_name": priority_customers[-1]["name"],
        "status": "NEW",
        "priority": "URGENT",
        "source": "customer",
        "created_at": now,
        "events": [],
    }
    mongo_db.service_requests.insert_many([open_sr, priority_sr])

    staff = {
        "id": f"TEST_iter131_staff_{run}",
        "tenant_id": TENANT_ID,
        "name": "TEST Iter131 Staff",
        "phone": f"81131{run[:5]}",
        "status": "active",
        "created_at": now,
    }
    vehicle = {
        "id": f"TEST_iter131_vehicle_{run}",
        "tenant_id": TENANT_ID,
        "vehicle_no": f"TEST-131-{run[:4]}",
        "vehicle_type": "4_wheeler",
        "status": "active",
        "created_at": now,
    }
    mongo_db.field_staff.insert_one(staff)
    mongo_db.vehicles.insert_one(vehicle)
    malformed_customer = {
        "id": f"TEST_iter131_malformed_{run}",
        "tenant_id": TENANT_ID,
        "name": "TEST Iter131 Malformed Access",
        "customer_code": f"TESTM131{run[:4]}",
        "phone": "9000013199",
        "address": "TEST malformed access address",
        "status": "active",
        "latitude": 10.25,
        "longitude": 76.45,
        "lsgd_id": lsgd_id,
        "zone_id": f"TEST_zone_{run}",
        "ward_id": f"TEST_ward_{run}",
        "vehicle_access": True,
        "vehicle_type": "any",
        "service_frequency": "weekly",
        "created_at": now,
    }
    mongo_db.customers.insert_one(malformed_customer)

    seed = {
        "run": run,
        "lsgd_id": lsgd_id,
        "priority_lsgd_id": priority_lsgd_id,
        "customers": customers,
        "priority_customers": priority_customers,
        "open_sr": open_sr,
        "priority_sr": priority_sr,
        "staff": staff,
        "vehicle": vehicle,
        "malformed_customer": malformed_customer,
    }
    yield seed

    customer_ids = [c["id"] for c in customers + priority_customers] + [malformed_customer["id"]]
    job_ids = [j["id"] for j in mongo_db.route_jobs.find(
        {"tenant_id": TENANT_ID, "stops.customer_id": {"$in": customer_ids}}, {"id": 1}
    )]
    mongo_db.tasks.delete_many({"route_id": {"$in": job_ids}})
    mongo_db.audit_logs.delete_many({"target": {"$in": job_ids}})
    mongo_db.route_jobs.delete_many({"id": {"$in": job_ids}})
    mongo_db.service_requests.delete_many({
        "tenant_id": TENANT_ID,
        "$or": [
            {"id": {"$in": [open_sr["id"], priority_sr["id"]]}},
            {"customer_id": {"$in": customer_ids}, "source": "route_auto"},
        ],
    })
    mongo_db.service_requests.delete_many({"id": {"$in": [open_sr["id"], priority_sr["id"]]}})
    mongo_db.customers.delete_many({"id": {"$in": customer_ids}})
    mongo_db.field_staff.delete_one({"id": staff["id"]})
    mongo_db.vehicles.delete_one({"id": vehicle["id"]})


def _job_payload(seed, customer_ids, sr_handling="none", **extra):
    return {
        "name": f"TEST Iter131 {uuid.uuid4().hex[:6]}",
        "scheduled_date": SCHEDULED_DATE,
        "filters": {
            "lsgd_id": seed["lsgd_id"],
            "zone_ids": [],
            "ward_ids": [],
            "service_frequency": None,
            "vehicle_access": "any",
            "limit": 25,
        },
        "start": {"lat": 9.90, "lng": 76.25, "label": "TEST start"},
        "end": None,
        "engine": "haversine",
        "customer_ids": customer_ids,
        "sr_handling": sr_handling,
        **extra,
    }


class TestRouteCustomerProjection:
    """Open-SR metadata on route customer rows."""

    def test_requires_authentication(self):
        response = requests.get(f"{API}/routes/all-customers", timeout=20)
        assert response.status_code == 401
        assert response.json()["detail"] == "Not authenticated"

    def test_returns_open_sr_fields(self, admin_headers, route_seed):
        response = requests.get(f"{API}/routes/all-customers", headers=admin_headers, timeout=30)
        assert response.status_code == 200, response.text
        by_id = {row["id"]: row for row in response.json()}
        linked = by_id[route_seed["customers"][0]["id"]]
        plain = by_id[route_seed["customers"][1]["id"]]
        assert linked["has_open_sr"] is True
        assert linked["open_sr_id"] == route_seed["open_sr"]["id"]
        assert linked["open_sr_no"] == route_seed["open_sr"]["request_no"]
        assert linked["open_sr_priority"] == "HIGH"
        assert linked["open_sr_status"] == "NEW"
        assert plain["has_open_sr"] is False
        assert plain["open_sr_id"] is None
        assert plain["open_sr_no"] is None
        assert plain["open_sr_priority"] is None
        assert plain["open_sr_status"] is None


class TestRouteJobCreate:
    """Draft, SR behavior, inline assignment, persistence, and error atomicity."""

    def test_sr_none_creates_unlocked_draft_without_touching_srs(
        self, admin_headers, mongo_db, route_seed
    ):
        customer_ids = [c["id"] for c in route_seed["customers"][:2]]
        before = mongo_db.service_requests.count_documents({"customer_id": {"$in": customer_ids}})
        response = requests.post(
            f"{API}/routes/jobs", headers=admin_headers,
            json=_job_payload(route_seed, customer_ids, "none"), timeout=30,
        )
        assert response.status_code == 200, response.text
        job = response.json()
        assert job["status"] == "draft"
        assert job["locked"] is False
        assert job["assigned_staff_id"] is None
        assert job["assigned_vehicle_id"] is None
        assert job["task_ids"] == []
        assert job["sr_summary"] == {"linked": 0, "generated": 0}
        assert job["stop_count"] == 2
        fetched = requests.get(f"{API}/routes/jobs/{job['id']}", headers=admin_headers, timeout=20)
        assert fetched.status_code == 200
        assert fetched.json()["job_no"] == job["job_no"]
        assert fetched.json()["status"] == "draft"
        assert mongo_db.service_requests.count_documents({"customer_id": {"$in": customer_ids}}) == before

    def test_link_only_links_existing_and_does_not_generate(
        self, admin_headers, mongo_db, route_seed
    ):
        customer_ids = [c["id"] for c in route_seed["customers"][:2]]
        response = requests.post(
            f"{API}/routes/jobs", headers=admin_headers,
            json=_job_payload(route_seed, customer_ids, "link_only"), timeout=30,
        )
        assert response.status_code == 200, response.text
        job = response.json()
        assert job["sr_summary"] == {"linked": 1, "generated": 0}
        sr = mongo_db.service_requests.find_one({"id": route_seed["open_sr"]["id"]}, {"_id": 0})
        assert sr["route_id"] == job["id"]
        assert sr["route_job_no"] == job["job_no"]
        assert isinstance(sr["route_seq"], int)
        assert sr["scheduled_date"] == SCHEDULED_DATE
        assert mongo_db.service_requests.count_documents({
            "customer_id": customer_ids[1], "source": "route_auto"
        }) == 0
        linked_stop = next(s for s in job["stops"] if s["customer_id"] == customer_ids[0])
        assert linked_stop["sr_request_id"] == sr["id"]
        assert linked_stop["sr_request_no"] == sr["request_no"]

    def test_link_and_generate_creates_stub_for_customer_without_open_sr(
        self, admin_headers, mongo_db, route_seed
    ):
        customer_ids = [c["id"] for c in route_seed["customers"][:3]]
        response = requests.post(
            f"{API}/routes/jobs", headers=admin_headers,
            json=_job_payload(route_seed, customer_ids, "link_and_generate"), timeout=30,
        )
        assert response.status_code == 200, response.text
        job = response.json()
        assert job["sr_summary"] == {"linked": 1, "generated": 2}
        stubs = list(mongo_db.service_requests.find({
            "route_id": job["id"], "source": "route_auto"
        }, {"_id": 0}))
        assert len(stubs) == 2
        assert {s["customer_id"] for s in stubs} == set(customer_ids[1:])
        for stub in stubs:
            assert stub["status"] == "SCHEDULED"
            assert stub["service_category"] == "route_pickup"
            assert stub["package_id"] is None
            assert stub["scheduled_date"] == SCHEDULED_DATE
            assert stub["route_job_no"] == job["job_no"]
            assert isinstance(stub["route_seq"], int)

    def test_inline_assign_locks_job_and_creates_one_task_per_stop(
        self, admin_headers, mongo_db, route_seed
    ):
        customer_ids = [c["id"] for c in route_seed["customers"][3:5]]
        response = requests.post(
            f"{API}/routes/jobs", headers=admin_headers,
            json=_job_payload(
                route_seed, customer_ids, "none",
                assigned_staff_id=route_seed["staff"]["id"],
                assigned_vehicle_id=route_seed["vehicle"]["id"],
            ), timeout=30,
        )
        assert response.status_code == 200, response.text
        job = response.json()
        assert job["status"] == "assigned"
        assert job["locked"] is True
        assert job["assigned_staff_id"] == route_seed["staff"]["id"]
        assert job["assigned_vehicle_id"] == route_seed["vehicle"]["id"]
        assert len(job["task_ids"]) == job["stop_count"] == 2
        assert job["sr_summary"] == {"linked": 0, "generated": 0}
        tasks = list(mongo_db.tasks.find({"id": {"$in": job["task_ids"]}}, {"_id": 0}))
        assert len(tasks) == 2
        assert {t["customer_id"] for t in tasks} == set(customer_ids)
        assert {t["route_id"] for t in tasks} == {job["id"]}
        assert {t["assigned_staff_id"] for t in tasks} == {route_seed["staff"]["id"]}
        assert {t["assigned_vehicle_id"] for t in tasks} == {route_seed["vehicle"]["id"]}
        assert {t["sequence"] for t in tasks} == {1, 2}

    def test_invalid_inline_staff_does_not_leave_any_side_effects(
        self, admin_headers, mongo_db, route_seed
    ):
        customer_id = route_seed["customers"][5]["id"]
        before_job_ids = {j["id"] for j in mongo_db.route_jobs.find(
            {"stops.customer_id": customer_id}, {"_id": 0, "id": 1}
        )}
        before_sr = mongo_db.service_requests.find_one(
            {"id": route_seed["open_sr"]["id"]}, {"_id": 0}
        )
        before_audit = mongo_db.audit_logs.count_documents({
            "tenant_id": TENANT_ID,
            "action": {"$in": ["route_job.create", "route_job.assign"]},
        })
        response = requests.post(
            f"{API}/routes/jobs", headers=admin_headers,
            json=_job_payload(
                route_seed, [customer_id], "none",
                assigned_staff_id=f"TEST_missing_staff_{route_seed['run']}",
                assigned_vehicle_id=route_seed["vehicle"]["id"],
            ), timeout=30,
        )
        assert response.status_code == 404, response.text
        assert response.json()["detail"] == "Staff not found"
        after_job_ids = {j["id"] for j in mongo_db.route_jobs.find(
            {"stops.customer_id": customer_id}, {"_id": 0, "id": 1}
        )}
        assert after_job_ids == before_job_ids
        assert mongo_db.service_requests.find_one(
            {"id": route_seed["open_sr"]["id"]}, {"_id": 0}
        ) == before_sr
        assert mongo_db.audit_logs.count_documents({
            "tenant_id": TENANT_ID,
            "action": {"$in": ["route_job.create", "route_job.assign"]},
        }) == before_audit

    def test_invalid_inline_vehicle_does_not_leave_any_side_effects(
        self, admin_headers, mongo_db, route_seed
    ):
        customer_id = route_seed["customers"][0]["id"]
        before_job_ids = {j["id"] for j in mongo_db.route_jobs.find(
            {"stops.customer_id": customer_id}, {"_id": 0, "id": 1}
        )}
        before_sr = mongo_db.service_requests.find_one(
            {"id": route_seed["open_sr"]["id"]}, {"_id": 0}
        )
        before_auto_srs = mongo_db.service_requests.count_documents({
            "customer_id": customer_id, "source": "route_auto",
        })
        before_tasks = mongo_db.tasks.count_documents({"customer_id": customer_id})
        before_audit = mongo_db.audit_logs.count_documents({
            "tenant_id": TENANT_ID,
            "action": {"$in": ["route_job.create", "route_job.assign"]},
        })
        response = requests.post(
            f"{API}/routes/jobs", headers=admin_headers,
            json=_job_payload(
                route_seed, [customer_id], "link_and_generate",
                assigned_staff_id=route_seed["staff"]["id"],
                assigned_vehicle_id=f"TEST_missing_vehicle_{route_seed['run']}",
            ), timeout=30,
        )
        assert response.status_code == 404, response.text
        assert response.json()["detail"] == "Vehicle not found"
        after_job_ids = {j["id"] for j in mongo_db.route_jobs.find(
            {"stops.customer_id": customer_id}, {"_id": 0, "id": 1}
        )}
        assert after_job_ids == before_job_ids
        assert mongo_db.service_requests.find_one(
            {"id": route_seed["open_sr"]["id"]}, {"_id": 0}
        ) == before_sr
        assert mongo_db.service_requests.count_documents({
            "customer_id": customer_id, "source": "route_auto",
        }) == before_auto_srs
        assert mongo_db.tasks.count_documents({"customer_id": customer_id}) == before_tasks
        assert mongo_db.audit_logs.count_documents({
            "tenant_id": TENANT_ID,
            "action": {"$in": ["route_job.create", "route_job.assign"]},
        }) == before_audit

    @pytest.mark.parametrize("only_field", ["assigned_staff_id", "assigned_vehicle_id"])
    def test_partial_inline_assignment_requires_both_ids(
        self, only_field, admin_headers, mongo_db, route_seed
    ):
        customer_id = route_seed["customers"][6]["id"]
        value = route_seed["staff"]["id"] if only_field == "assigned_staff_id" else route_seed["vehicle"]["id"]
        before = mongo_db.route_jobs.count_documents({"stops.customer_id": customer_id})
        response = requests.post(
            f"{API}/routes/jobs", headers=admin_headers,
            json=_job_payload(route_seed, [customer_id], "none", **{only_field: value}),
            timeout=30,
        )
        assert response.status_code == 400, response.text
        assert response.json()["detail"] == (
            "Save & Assign requires both assigned_staff_id and assigned_vehicle_id"
        )
        assert mongo_db.route_jobs.count_documents({"stops.customer_id": customer_id}) == before


class TestAISuggestRoutes:
    """Vehicle bucketing, open-SR priority, validation, and bulk draft save."""

    def test_requires_manage_authentication(self):
        payload = {
            "total_count": 1,
            "vehicle_caps": {"two_wheeler": 1, "four_wheeler": 1, "six_wheeler": 1},
            "scheduled_date": SCHEDULED_DATE,
            "start": {"lat": 9.9, "lng": 76.25},
            "engine": "haversine",
            "prioritize_open_sr": True,
        }
        response = requests.post(f"{API}/routes/ai-suggest", json=payload, timeout=20)
        assert response.status_code == 401

    def test_buckets_restricted_access_and_flex_fills_any_pool(self, admin_headers, route_seed):
        payload = {
            "lsgd_id": route_seed["lsgd_id"],
            "zone_ids": [],
            "ward_ids": [],
            "total_count": 7,
            "vehicle_caps": {"two_wheeler": 3, "four_wheeler": 3, "six_wheeler": 3},
            "scheduled_date": SCHEDULED_DATE,
            "start": {"lat": 9.9, "lng": 76.25, "label": "TEST start"},
            "engine": "haversine",
            "prioritize_open_sr": False,
        }
        response = requests.post(
            f"{API}/routes/ai-suggest", headers=admin_headers, json=payload, timeout=30
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["engine"] == "haversine"
        assert data["scheduled_date"] == SCHEDULED_DATE
        assert data["start"]["lat"] == 9.9
        assert data["end"]["lat"] == 9.9
        assert data["total_selected"] == 7
        assert isinstance(data["suggestions"], list)
        assert {s["vehicle_class"] for s in data["suggestions"]} == {
            "two_wheeler", "four_wheeler", "six_wheeler"
        }
        by_class = {s["vehicle_class"]: s for s in data["suggestions"]}
        expected_access = {
            "two_wheeler": {"2_wheeler", "any"},
            "four_wheeler": {"4_wheeler"},
            "six_wheeler": {"6_wheeler_truck"},
        }
        returned_ids = []
        for vehicle_class, suggestion in by_class.items():
            assert suggestion["vehicle_class_label"]
            assert suggestion["stop_count"] == len(suggestion["stops"])
            assert suggestion["stop_count"] == len(suggestion["customer_ids"])
            assert suggestion["stop_count"] <= suggestion["cap"]
            assert suggestion["distance_km"] >= 0
            assert suggestion["duration_min"] >= 0
            assert [stop["seq"] for stop in suggestion["stops"]] == list(
                range(1, suggestion["stop_count"] + 1)
            )
            assert {stop["vehicle_access"] for stop in suggestion["stops"]}.issubset(
                expected_access[vehicle_class]
            )
            returned_ids.extend(suggestion["customer_ids"])
        assert len(returned_ids) == len(set(returned_ids)) == 7

    def test_prioritize_open_sr_ranks_customer_before_target_trim(self, admin_headers, route_seed):
        payload = {
            "lsgd_id": route_seed["priority_lsgd_id"],
            "zone_ids": [],
            "ward_ids": [],
            "total_count": 2,
            "vehicle_caps": {"two_wheeler": 3, "four_wheeler": 3, "six_wheeler": 3},
            "scheduled_date": SCHEDULED_DATE,
            "start": {"lat": 10.0, "lng": 76.3},
            "engine": "haversine",
            "prioritize_open_sr": True,
        }
        response = requests.post(
            f"{API}/routes/ai-suggest", headers=admin_headers, json=payload, timeout=30
        )
        assert response.status_code == 200, response.text
        data = response.json()
        selected = {
            cid for suggestion in data["suggestions"] for cid in suggestion["customer_ids"]
        }
        assert data["total_selected"] == 2
        assert route_seed["priority_sr"]["customer_id"] in selected

    def test_malformed_vehicle_access_does_not_crash_unfiltered_suggestion(
        self, admin_headers, route_seed
    ):
        payload = {
            "zone_ids": [],
            "ward_ids": [],
            "total_count": 300,
            "vehicle_caps": {"two_wheeler": 100, "four_wheeler": 100, "six_wheeler": 100},
            "scheduled_date": SCHEDULED_DATE,
            "start": {"lat": 9.9, "lng": 76.25},
            "engine": "haversine",
            "prioritize_open_sr": False,
        }
        response = requests.post(
            f"{API}/routes/ai-suggest", headers=admin_headers, json=payload, timeout=30
        )
        assert response.status_code == 200, (
            "Malformed legacy vehicle_access data crashes default/unfiltered AI suggestion "
            f"instead of being handled as flex input: {response.status_code} {response.text}"
        )
        data = response.json()
        assert 1 <= data["total_selected"] <= 300
        assert data["filters"] == {"lsgd_id": None, "zone_ids": [], "ward_ids": []}
        assert isinstance(data["suggestions"], list) and data["suggestions"]
        for suggestion in data["suggestions"]:
            assert suggestion["stop_count"] == len(suggestion["customer_ids"])
            assert suggestion["stop_count"] == len(suggestion["stops"])

        # The isolated boolean-valued customer must be treated as flex when its
        # LSGD is selected, proving non-string access is not merely skipped.
        scoped_payload = {
            **payload,
            "lsgd_id": route_seed["lsgd_id"],
            "total_count": 8,
            "vehicle_caps": {"two_wheeler": 4, "four_wheeler": 4, "six_wheeler": 4},
        }
        scoped = requests.post(
            f"{API}/routes/ai-suggest", headers=admin_headers, json=scoped_payload, timeout=30
        )
        assert scoped.status_code == 200, scoped.text
        selected = {
            cid for suggestion in scoped.json()["suggestions"]
            for cid in suggestion["customer_ids"]
        }
        assert route_seed["malformed_customer"]["id"] in selected

    def test_bulk_save_creates_draft_jobs(self, admin_headers, mongo_db, route_seed):
        customer_ids = [c["id"] for c in route_seed["customers"][5:7]]
        payload = {
            "scheduled_date": SCHEDULED_DATE,
            "start": {"lat": 9.9, "lng": 76.25, "label": "TEST start"},
            "engine": "haversine",
            "filters": {
                "lsgd_id": route_seed["lsgd_id"],
                "zone_ids": [], "ward_ids": [], "service_frequency": None,
                "vehicle_access": "any", "limit": 25,
            },
            "routes": [
                {"vehicle_class": "six_wheeler", "vehicle_class_label": "6-Wheeler",
                 "customer_ids": [customer_ids[0]]},
                {"vehicle_class": "two_wheeler", "vehicle_class_label": "2-Wheeler",
                 "customer_ids": [customer_ids[1]]},
            ],
            "sr_handling": "none",
        }
        response = requests.post(
            f"{API}/routes/ai-suggest/save", headers=admin_headers, json=payload, timeout=40
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["success"] is True
        assert len(data["saved"]) == 2
        assert {row["vehicle_class"] for row in data["saved"]} == {
            "six_wheeler", "two_wheeler"
        }
        for row in data["saved"]:
            assert isinstance(row["job_id"], str) and row["job_id"]
            assert re.fullmatch(r"RJ\d{7}", row["job_no"])
            assert row["stop_count"] == 1
            assert row["sr_summary"] == {"linked": 0, "generated": 0}
            job = mongo_db.route_jobs.find_one({"id": row["job_id"]}, {"_id": 0})
            assert job["status"] == "draft"
            assert job["locked"] is False
            assert job["task_ids"] == []
