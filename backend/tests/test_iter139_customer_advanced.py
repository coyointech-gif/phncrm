"""Iteration 139 customer advanced filters, summary, enrichment and quick-patch tests."""
from __future__ import annotations

import os
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"


def _admin_credentials() -> tuple[str, str]:
    content = Path("/app/memory/test_credentials.md").read_text(encoding="utf-8")
    section = content.split("### Admin", 1)[1].split("###", 1)[0]
    email = re.search(r"Email:\s*`([^`]+)`", section)
    password = re.search(r"Password:\s*`([^`]+)`", section)
    if not email or not password:
        pytest.fail("Admin credentials missing from /app/memory/test_credentials.md")
    return email.group(1), password.group(1)


@pytest.fixture(scope="module")
def mongo_db():
    client = MongoClient(os.environ["MONGO_URL"])
    yield client[os.environ["DB_NAME"]]
    client.close()


@pytest.fixture(scope="module")
def admin_login(mongo_db):
    """Complete password plus real email-OTP login."""
    email, password = _admin_credentials()
    started = datetime.now(timezone.utc).isoformat()
    response = requests.post(
        f"{API}/auth/login",
        json={"email": email, "password": password},
        headers={"X-Forwarded-For": f"10.139.3.{uuid.uuid4().int % 180 + 20}"},
        timeout=30,
    )
    assert response.status_code == 200, response.text
    challenge = response.json()
    assert challenge.get("requires_otp") is True
    email_row = mongo_db.emails.find_one(
        {"template_kind": "login_otp", "to": email, "created_at": {"$gte": started}},
        sort=[("created_at", -1)],
    )
    assert email_row, "OTP email audit row was not persisted"
    otp_match = re.search(r"(\d{4})\s+(\d{4})", email_row.get("subject", ""))
    assert otp_match, email_row.get("subject")
    verified = requests.post(
        f"{API}/auth/login/verify-otp",
        json={"challenge_id": challenge["challenge_id"], "otp": "".join(otp_match.groups())},
        timeout=30,
    )
    assert verified.status_code == 200, verified.text
    data = verified.json()
    assert data["user"]["email"] == email
    assert "httponly" in verified.headers.get("set-cookie", "").lower()
    return data


@pytest.fixture(scope="module")
def session(admin_login):
    client = requests.Session()
    client.headers.update({
        "Authorization": f"Bearer {admin_login['access_token']}",
        "Content-Type": "application/json",
    })
    yield client
    client.close()


@pytest.fixture(scope="module")
def seeded_customers(mongo_db, admin_login):
    """Seed an isolated location scope with all requested filter variants."""
    prefix = f"TEST_ITER139_CUSTOMERS_{uuid.uuid4().hex[:10]}"
    tid = admin_login["user"]["tenant_id"]
    today = date.today()
    ids = {name: f"{prefix}_{name}" for name in (
        "district_a", "district_b", "lsgd_a", "lsgd_b", "lsgd_c",
        "ward_a", "ward_b", "ward_c", "ward_d", "ward_e", "zone_a",
        "package", "partner", "c1", "c2", "c3", "c4", "c5",
        "sr1", "sr3", "sr4",
    )}
    mongo_db.locations.insert_many([
        {"id": ids["district_a"], "tenant_id": tid, "type": "district", "name": f"{prefix} District A"},
        {"id": ids["district_b"], "tenant_id": tid, "type": "district", "name": f"{prefix} District B"},
        {"id": ids["lsgd_a"], "tenant_id": tid, "type": "lsgd", "parent_id": ids["district_a"], "name": f"{prefix} LSGD A"},
        {"id": ids["lsgd_b"], "tenant_id": tid, "type": "lsgd", "parent_id": ids["district_a"], "name": f"{prefix} LSGD B"},
        {"id": ids["lsgd_c"], "tenant_id": tid, "type": "lsgd", "parent_id": ids["district_b"], "name": f"{prefix} LSGD C"},
        *[
            {"id": ids[f"ward_{letter}"], "tenant_id": tid, "type": "ward",
             "parent_id": ids["lsgd_a"] if letter in ("a", "b") else ids["lsgd_b"] if letter in ("c", "d") else ids["lsgd_c"],
             "name": f"{prefix} Ward {letter.upper()}"}
            for letter in ("a", "b", "c", "d", "e")
        ],
    ])
    mongo_db.packages.insert_one({
        "id": ids["package"], "tenant_id": tid, "name": f"{prefix} Package", "price": 99,
    })

    created_dates = [today, today - timedelta(days=10), today - timedelta(days=40),
                     today - timedelta(days=70), today]
    specs = [
        ("c1", "lsgd_a", "ward_a", "2_wheeler", "direct", None, None,
         "weekly", "active", 10.1, 76.1, ids["package"]),
        ("c2", "lsgd_a", "ward_b", "3_wheeler", "affiliate", None, ids["c1"],
         "bi-weekly", "inactive", 0.0, 0.0, None),
        ("c3", "lsgd_b", "ward_c", "4_wheeler", "partner", ids["partner"], None,
         "monthly", "temporarily_unavailable", 11.1, 77.1, ids["package"]),
        ("c4", "lsgd_b", "ward_d", "6_wheeler_truck", "direct", None, None,
         "on_demand", "stopped", 12.1, 78.1, ids["package"]),
        ("c5", "lsgd_c", "ward_e", "2_wheeler", "direct", None, None,
         "weekly", "active", 13.1, 79.1, ids["package"]),
    ]
    docs = []
    for index, spec in enumerate(specs):
        (ckey, lsgd_key, ward_key, vehicle, source, partner_id, referred_by,
         frequency, service_status, latitude, longitude, package_id) = spec
        district_id = ids["district_b"] if ckey == "c5" else ids["district_a"]
        docs.append({
            "id": ids[ckey], "tenant_id": tid, "name": f"{prefix} {ckey.upper()}",
            "phone": f"91{uuid.uuid4().int % 100000000:08d}", "status": "active",
            "customer_type": "residential", "district_id": district_id,
            "lsgd_id": ids[lsgd_key], "ward_id": ids[ward_key], "zone_id": ids["zone_a"],
            "vehicle_type": vehicle, "registration_source": source,
            "partner_id": partner_id, "referred_by_customer_id": referred_by,
            "service_frequency": frequency, "service_status": service_status,
            "latitude": latitude, "longitude": longitude, "package_id": package_id,
            "created_at": datetime.combine(created_dates[index], datetime.min.time(), tzinfo=timezone.utc).isoformat(),
            "updated_at": datetime.combine(created_dates[index], datetime.min.time(), tzinfo=timezone.utc).isoformat(),
        })
    mongo_db.customers.insert_many(docs)

    service_specs = [
        ("sr1", "c1", today),
        ("sr3", "c3", today - timedelta(days=100)),
        ("sr4", "c4", today - timedelta(days=1)),
    ]
    mongo_db.service_requests.insert_many([
        {"id": ids[sr], "tenant_id": tid, "customer_id": ids[cid], "status": "COMPLETED",
         "completed_at": served.isoformat(), "scheduled_date": served.isoformat()}
        for sr, cid, served in service_specs
    ])

    yield {"prefix": prefix, "tenant_id": tid, "today": today.isoformat(), **ids}

    customer_ids = [ids[f"c{i}"] for i in range(1, 6)]
    mongo_db.audit_logs.delete_many({"tenant_id": tid, "target": {"$in": customer_ids}})
    mongo_db.service_requests.delete_many({"id": {"$in": [ids["sr1"], ids["sr3"], ids["sr4"]]}})
    mongo_db.customers.delete_many({"id": {"$in": customer_ids}, "tenant_id": tid})
    mongo_db.packages.delete_one({"id": ids["package"], "tenant_id": tid})
    mongo_db.locations.delete_many({"id": {"$regex": f"^{re.escape(prefix)}_"}, "tenant_id": tid})


def _get_rows(session, seeded, **params):
    response = session.get(
        f"{API}/customers", params={"district_id": seeded["district_a"], **params}, timeout=60,
    )
    assert response.status_code == 200, response.text
    rows = response.json()
    assert isinstance(rows, list)
    return rows


class TestCustomerSummaryAndFilters:
    """Summary arithmetic, filter narrowing, enrichment and delayed semantics."""

    def test_summary_counts_are_exact_and_consistent(self, session, seeded_customers):
        response = session.get(
            f"{API}/customers/summary",
            params={"district_id": seeded_customers["district_a"]}, timeout=60,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert set(data) == {"total", "with_gps", "without_gps", "without_package", "delayed_30d"}
        assert all(isinstance(value, int) and value >= 0 for value in data.values())
        assert data["total"] == data["with_gps"] + data["without_gps"]
        assert data == {"total": 4, "with_gps": 3, "without_gps": 1,
                        "without_package": 1, "delayed_30d": 2}

    def test_all_rows_have_enrichment_contract(self, session, seeded_customers):
        rows = _get_rows(session, seeded_customers)
        assert len(rows) == 4
        required = {"package_name", "last_serviced_at", "days_since_service",
                    "vehicle_type", "registration_source"}
        for row in rows:
            assert required.issubset(row), (row["id"], required - set(row))
        package_rows = [row for row in rows if row.get("package_id")]
        assert all(row["package_name"] == f"{seeded_customers['prefix']} Package" for row in package_rows)

    @pytest.mark.parametrize("params,expected", [
        ({"lsgd_id": "lsgd_a"}, {"c1", "c2"}),
        ({"lsgd_id": "lsgd_b"}, {"c3", "c4"}),
        ({"registered_from": "today"}, {"c1"}),
        ({"registered_to": "old"}, {"c4"}),
        ({"registration_source": "direct"}, {"c1", "c4"}),
        ({"registration_source": "affiliate"}, {"c2"}),
        ({"registration_source": "partner"}, {"c3"}),
        ({"partner_id": "partner"}, {"c3"}),
        ({"referred_only": "true"}, {"c2"}),
        ({"vehicle_type": "2_wheeler"}, {"c1"}),
        ({"vehicle_type": "3_wheeler"}, {"c2"}),
        ({"vehicle_type": "4_wheeler"}, {"c3"}),
        ({"vehicle_type": "6_wheeler_truck"}, {"c4"}),
        ({"missing_gps": "true"}, {"c2"}),
        ({"missing_package": "true"}, {"c2"}),
        ({"service_frequency": "weekly"}, {"c1"}),
        ({"service_frequency": "bi-weekly"}, {"c2"}),
        ({"service_frequency": "monthly"}, {"c3"}),
        ({"service_frequency": "on_demand"}, {"c4"}),
        ({"service_status": "active"}, {"c1"}),
        ({"service_status": "inactive"}, {"c2"}),
        ({"service_status": "temporarily_unavailable"}, {"c3"}),
        ({"service_status": "stopped"}, {"c4"}),
    ])
    def test_each_filter_narrows_scoped_response(self, session, seeded_customers, params, expected):
        translated = {}
        for key, value in params.items():
            if key in {"lsgd_id", "partner_id"} and value in seeded_customers:
                translated[key] = seeded_customers[value]
            elif value == "today":
                translated[key] = seeded_customers["today"]
            elif value == "old":
                translated[key] = (date.fromisoformat(seeded_customers["today"]) - timedelta(days=50)).isoformat()
            else:
                translated[key] = value
        rows = _get_rows(session, seeded_customers, **translated)
        assert {row["id"] for row in rows} == {seeded_customers[key] for key in expected}
        assert len(rows) < 4


    def test_combined_frequency_and_missing_gps_are_intersection(self, session, seeded_customers):
        """Advanced filters are cumulative: unrelated matching rows must not leak through OR merging."""
        rows = _get_rows(
            session, seeded_customers, service_frequency="weekly", missing_gps="true",
        )
        assert rows == [], [row["id"] for row in rows]

    @pytest.mark.parametrize("days", [7, 10, 15, 30, 60])
    def test_delayed_thresholds_include_never_serviced(self, session, seeded_customers, days):
        rows = _get_rows(session, seeded_customers, delayed_days=days)
        ids = {row["id"] for row in rows}
        assert seeded_customers["c2"] in ids
        never = next(row for row in rows if row["id"] == seeded_customers["c2"])
        assert never["last_serviced_at"] is None
        assert never["days_since_service"] is None
        assert seeded_customers["c1"] not in ids and seeded_customers["c4"] not in ids

    def test_last_serviced_sort_desc_with_never_serviced_last(self, session, seeded_customers):
        rows = _get_rows(session, seeded_customers, sort_by="last_serviced")
        assert [row["id"] for row in rows] == [
            seeded_customers["c1"], seeded_customers["c4"],
            seeded_customers["c3"], seeded_customers["c2"],
        ]


class TestCustomerQuickPatch:
    """PATCH field whitelist, package validation, persistence and audit."""

    def test_patch_requires_auth(self, seeded_customers):
        response = requests.patch(
            f"{API}/customers/{seeded_customers['c1']}", json={"latitude": 1}, timeout=20,
        )
        assert response.status_code in (401, 403), response.text

    def test_unrelated_field_is_rejected(self, session, seeded_customers):
        response = session.patch(
            f"{API}/customers/{seeded_customers['c1']}", json={"name": "unauthorized"}, timeout=30,
        )
        assert response.status_code == 400, response.text
        mixed = session.patch(
            f"{API}/customers/{seeded_customers['c1']}",
            json={"latitude": 10.25, "name": "unauthorized"}, timeout=30,
        )
        assert mixed.status_code == 400, mixed.text

    def test_invalid_package_is_rejected(self, session, seeded_customers):
        response = session.patch(
            f"{API}/customers/{seeded_customers['c1']}",
            json={"package_id": f"{seeded_customers['prefix']}_missing"}, timeout=30,
        )
        assert response.status_code == 400, response.text
        assert "Invalid package_id" in response.json()["detail"]

    def test_patch_whitelisted_fields_persists_and_audits(self, session, mongo_db, seeded_customers):
        cid = seeded_customers["c1"]
        payload = {
            "latitude": 9.123456, "longitude": 76.654321,
            "package_id": None, "service_status": "inactive",
            "service_frequency": "monthly", "auto_schedule_frequency": "weekly",
        }
        response = session.patch(f"{API}/customers/{cid}", json=payload, timeout=30)
        assert response.status_code == 200, response.text
        assert set(payload).issubset(response.json()["patched"])
        fetched = session.get(f"{API}/customers/{cid}", timeout=30)
        assert fetched.status_code == 200, fetched.text
        row = fetched.json()
        for key, value in payload.items():
            assert row[key] == value
        audit = mongo_db.audit_logs.find_one({
            "tenant_id": seeded_customers["tenant_id"], "target": cid,
            "action": "customer.patch",
        }, sort=[("at", -1)])
        assert audit
        assert set(payload).issubset(set(audit["meta"]["fields"]))

    def test_valid_package_can_be_assigned(self, session, seeded_customers):
        cid = seeded_customers["c2"]
        response = session.patch(
            f"{API}/customers/{cid}", json={"package_id": seeded_customers["package"]}, timeout=30,
        )
        assert response.status_code == 200, response.text
        listed = _get_rows(session, seeded_customers, missing_gps="true")
        row = next(item for item in listed if item["id"] == cid)
        assert row["package_id"] == seeded_customers["package"]
        assert row["package_name"] == f"{seeded_customers['prefix']} Package"
