"""Iteration 134 expense, fleet auto-link, dashboard, and daily briefing tests."""
from __future__ import annotations

import calendar
import os
import uuid
from datetime import date, datetime, timedelta, timezone

import jwt
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"


def _token(user: dict) -> str:
    return jwt.encode(
        {
            "sub": user["id"],
            "email": user["email"],
            "role": user["role"],
            "tenant_id": user["tenant_id"],
            "type": "access",
            "exp": datetime.now(timezone.utc) + timedelta(hours=2),
        },
        os.environ["JWT_SECRET"],
        algorithm="HS256",
    )


def _shift_month(day: date, delta: int) -> date:
    absolute = day.year * 12 + day.month - 1 + delta
    year, month_zero = divmod(absolute, 12)
    month = month_zero + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


@pytest.fixture(scope="module")
def mongo_db():
    client = MongoClient(os.environ["MONGO_URL"])
    yield client[os.environ["DB_NAME"]]
    client.close()


@pytest.fixture(scope="module")
def iter134(mongo_db):
    """Seed an isolated tenant and role fixtures for deterministic public API tests."""
    run = uuid.uuid4().hex[:10]
    prefix = f"TEST_iter134_{run}"
    tenant_id = f"{prefix}_tenant"
    users = {
        role: {
            "id": f"{prefix}_{role}",
            "tenant_id": tenant_id,
            "email": f"{prefix}_{role}@example.test",
            "name": f"TEST Iter134 {role.title()}",
            "role": role,
            "status": "active",
            "active": True,
            "permissions": ["*"],
        }
        for role in ("admin", "manager", "office")
    }
    vehicle = {
        "id": f"{prefix}_vehicle",
        "tenant_id": tenant_id,
        "vehicle_no": f"TEST-VEH-{run[:5]}",
        "type": "truck",
        "capacity_kg": 1000,
        "status": "active",
        "assigned_staff_id": None,
        "current_odometer": 100,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    staff = {
        "id": f"{prefix}_staff",
        "tenant_id": tenant_id,
        "name": "TEST Iter134 Staff",
        "phone": f"77{run[:8]}",
        "status": "active",
    }
    mongo_db.users.insert_many(list(users.values()))
    mongo_db.vehicles.insert_one(vehicle)
    mongo_db.field_staff.insert_one(staff)
    state = {
        "run": run,
        "prefix": prefix,
        "tenant_id": tenant_id,
        "users": users,
        "vehicle": vehicle,
        "staff": staff,
        "headers": {
            role: {"Authorization": f"Bearer {_token(user)}"}
            for role, user in users.items()
        },
    }
    yield state

    for collection in (
        "expenses", "fuel_logs", "maintenance", "daily_briefings", "audit_logs",
        "tasks", "customers", "invoices", "tickets", "tenant_settings",
    ):
        mongo_db[collection].delete_many({"tenant_id": tenant_id})
    mongo_db.field_staff.delete_many({"tenant_id": tenant_id})
    mongo_db.vehicles.delete_many({"tenant_id": tenant_id})
    mongo_db.users.delete_many({"tenant_id": tenant_id})


def _expense_payload(state: dict, suffix: str, **overrides) -> dict:
    payload = {
        "expense_date": date.today().isoformat(),
        "expense_type": "Office",
        "department": f"TEST Dept {suffix}",
        "staff_id": state["staff"]["id"],
        "vehicle_id": state["vehicle"]["id"],
        "description": f"TEST Iter134 expense {suffix}",
        "amount": 101.25,
        "payment_method": "Cash",
        "vendor": f"TEST Vendor {suffix}",
        "remarks": f"TEST remarks {suffix}",
    }
    payload.update(overrides)
    return payload


def _post_expense(state: dict, suffix: str, role: str = "admin", **overrides) -> dict:
    response = requests.post(
        f"{API}/expenses",
        headers=state["headers"][role],
        json=_expense_payload(state, suffix, **overrides),
        timeout=30,
    )
    assert response.status_code == 200, response.text
    return response.json()


class TestExpenseCrudValidationAndApproval:
    """Expense CRUD, validation, duplicate guard, persistence, and approval RBAC."""

    def test_create_all_fields_defaults_and_get_persistence(self, iter134):
        payload = _expense_payload(iter134, "all-fields", amount=321.75, payment_method="Card")
        response = requests.post(
            f"{API}/expenses", headers=iter134["headers"]["admin"], json=payload, timeout=30,
        )
        assert response.status_code == 200, response.text
        created = response.json()
        assert isinstance(created["id"], str) and created["id"]
        assert created["approval_status"] == "Pending"
        assert created["linked_source"] is None and created["linked_source_id"] is None
        for key, expected in payload.items():
            assert created[key] == expected
        assert created["staff_name"] == iter134["staff"]["name"]
        assert created["vehicle_no"] == iter134["vehicle"]["vehicle_no"]

        fetched = requests.get(
            f"{API}/expenses/{created['id']}", headers=iter134["headers"]["admin"], timeout=20,
        )
        assert fetched.status_code == 200
        assert fetched.json()["id"] == created["id"]
        assert fetched.json()["amount"] == 321.75
        iter134["crud_expense_id"] = created["id"]

    @pytest.mark.parametrize(
        ("patch", "expected_status", "message"),
        [
            ({"expense_type": "Invalid"}, 400, "Invalid expense_type"),
            ({"payment_method": "Cheque"}, 400, "Invalid payment_method"),
            ({"amount": 0}, 422, "greater than 0"),
            ({"amount": -1}, 422, "greater than 0"),
        ],
    )
    def test_invalid_enum_and_amount_rejected(self, iter134, patch, expected_status, message):
        response = requests.post(
            f"{API}/expenses",
            headers=iter134["headers"]["admin"],
            json=_expense_payload(iter134, f"invalid-{message}", **patch),
            timeout=20,
        )
        assert response.status_code == expected_status, response.text
        assert message.lower() in response.text.lower()

    def test_duplicate_guard_returns_conflict(self, iter134):
        payload = _expense_payload(iter134, "duplicate", amount=444.44)
        first = requests.post(
            f"{API}/expenses", headers=iter134["headers"]["admin"], json=payload, timeout=20,
        )
        second = requests.post(
            f"{API}/expenses", headers=iter134["headers"]["admin"], json=payload, timeout=20,
        )
        assert first.status_code == 200, first.text
        assert second.status_code == 409, second.text
        assert first.json()["id"] in second.text and "Duplicate expense" in second.text

    def test_update_manual_entry_and_verify_saved(self, iter134):
        expense_id = iter134["crud_expense_id"]
        patch = {
            "description": "TEST Iter134 updated description",
            "amount": 777.5,
            "payment_method": "Bank Transfer",
            "expense_type": "Travel",
        }
        updated = requests.put(
            f"{API}/expenses/{expense_id}",
            headers=iter134["headers"]["manager"], json=patch, timeout=20,
        )
        assert updated.status_code == 200 and updated.json()["success"] is True
        fetched = requests.get(
            f"{API}/expenses/{expense_id}", headers=iter134["headers"]["manager"], timeout=20,
        )
        assert fetched.status_code == 200
        row = fetched.json()
        for key, expected in patch.items():
            assert row[key] == expected
        assert row["vendor"] == "TEST Vendor all-fields"

    def test_manager_approve_records_actor_and_prevents_second_decision(self, iter134):
        row = _post_expense(iter134, "manager-approve", amount=611.0)
        approved = requests.post(
            f"{API}/expenses/{row['id']}/approve",
            headers=iter134["headers"]["manager"],
            json={"status": "Approved", "note": "TEST approved"}, timeout=20,
        )
        assert approved.status_code == 200
        assert approved.json() == {"success": True, "status": "Approved"}
        fetched = requests.get(
            f"{API}/expenses/{row['id']}", headers=iter134["headers"]["manager"], timeout=20,
        ).json()
        assert fetched["approval_status"] == "Approved"
        assert fetched["approval_actor_id"] == iter134["users"]["manager"]["id"]
        assert fetched["approval_actor_name"] == iter134["users"]["manager"]["name"]
        assert fetched["approval_note"] == "TEST approved"
        assert datetime.fromisoformat(fetched["approval_at"])

        second = requests.post(
            f"{API}/expenses/{row['id']}/approve",
            headers=iter134["headers"]["manager"],
            json={"status": "Rejected"}, timeout=20,
        )
        assert second.status_code == 400 and "already approved" in second.text.lower()

    def test_manager_reject_and_office_cannot_approve(self, iter134):
        rejected_row = _post_expense(iter134, "manager-reject", amount=612.0)
        rejected = requests.post(
            f"{API}/expenses/{rejected_row['id']}/approve",
            headers=iter134["headers"]["manager"],
            json={"status": "Rejected", "note": "TEST rejected"}, timeout=20,
        )
        assert rejected.status_code == 200 and rejected.json()["status"] == "Rejected"
        second = requests.post(
            f"{API}/expenses/{rejected_row['id']}/approve",
            headers=iter134["headers"]["manager"], json={"status": "Rejected"}, timeout=20,
        )
        assert second.status_code == 400 and "already rejected" in second.text.lower()

        pending = _post_expense(iter134, "office-forbidden", amount=613.0)
        forbidden = requests.post(
            f"{API}/expenses/{pending['id']}/approve",
            headers=iter134["headers"]["office"], json={"status": "Approved"}, timeout=20,
        )
        assert forbidden.status_code == 403
        unchanged = requests.get(
            f"{API}/expenses/{pending['id']}", headers=iter134["headers"]["admin"], timeout=20,
        ).json()
        assert unchanged["approval_status"] == "Pending" and unchanged["approval_actor_id"] is None

    def test_delete_is_admin_only_and_removal_persists(self, iter134):
        row = _post_expense(iter134, "admin-delete", amount=614.0)
        manager = requests.delete(
            f"{API}/expenses/{row['id']}", headers=iter134["headers"]["manager"], timeout=20,
        )
        assert manager.status_code == 403
        admin = requests.delete(
            f"{API}/expenses/{row['id']}", headers=iter134["headers"]["admin"], timeout=20,
        )
        assert admin.status_code == 200 and admin.json()["success"] is True
        missing = requests.get(
            f"{API}/expenses/{row['id']}", headers=iter134["headers"]["admin"], timeout=20,
        )
        assert missing.status_code == 404
    def test_invalid_iso_dates_rejected_and_valid_date_persists(self, iter134):
        """POST/PUT enforce real YYYY-MM-DD values without corrupting stored rows."""
        for bad_date in ("2026-13-45", "not-a-date"):
            response = requests.post(
                f"{API}/expenses",
                headers=iter134["headers"]["admin"],
                json=_expense_payload(
                    iter134,
                    f"invalid-date-{bad_date}",
                    expense_date=bad_date,
                    vendor=f"TEST Invalid Date {bad_date}",
                ),
                timeout=20,
            )
            assert response.status_code == 400, response.text
            assert "expense_date must be YYYY-MM-DD" in response.text

        valid = requests.post(
            f"{API}/expenses",
            headers=iter134["headers"]["admin"],
            json=_expense_payload(
                iter134,
                "fixed-valid-date",
                expense_date="2026-07-28",
                amount=728.26,
                vendor=f"{iter134['prefix']} valid date",
            ),
            timeout=20,
        )
        assert valid.status_code == 200, valid.text
        valid_row = valid.json()
        assert valid_row["expense_date"] == "2026-07-28"
        fetched = requests.get(
            f"{API}/expenses/{valid_row['id']}",
            headers=iter134["headers"]["admin"],
            timeout=20,
        )
        assert fetched.status_code == 200
        assert fetched.json()["expense_date"] == "2026-07-28"

        invalid_update = requests.put(
            f"{API}/expenses/{valid_row['id']}",
            headers=iter134["headers"]["admin"],
            json={"expense_date": "foo"},
            timeout=20,
        )
        assert invalid_update.status_code == 400, invalid_update.text
        assert "expense_date must be YYYY-MM-DD" in invalid_update.text
        unchanged = requests.get(
            f"{API}/expenses/{valid_row['id']}",
            headers=iter134["headers"]["admin"],
            timeout=20,
        ).json()
        assert unchanged["expense_date"] == "2026-07-28"

    def test_catalog_and_default_role_permissions_include_new_surfaces(self, iter134):
        """Role editor catalog and built-in office defaults expose new permissions."""
        catalog_response = requests.get(
            f"{API}/modules-catalog",
            headers=iter134["headers"]["admin"],
            timeout=20,
        )
        assert catalog_response.status_code == 200, catalog_response.text
        modules = {module["key"]: module for module in catalog_response.json()["modules"]}
        finance_submodules = {sub["key"] for sub in modules["finance"]["submodules"]}
        operations_submodules = {sub["key"] for sub in modules["operations"]["submodules"]}
        assert {"finance.expenses", "finance.expenses_approve"}.issubset(finance_submodules)
        assert "operations.daily_briefing" in operations_submodules

        matrix_response = requests.get(
            f"{API}/roles/matrix",
            headers=iter134["headers"]["admin"],
            timeout=20,
        )
        assert matrix_response.status_code == 200, matrix_response.text
        matrix = matrix_response.json()
        for role in ("office_staff", "office", "service_coordinator"):
            assert "finance.expenses" in matrix["defaults"][role]


class TestExpenseFiltersAndDashboard:
    """All list filters and dashboard totals/groupings/trend accuracy."""

    def test_each_filter_narrows_to_expected_expense(self, iter134):
        target = _post_expense(
            iter134,
            "filter-target",
            expense_date=(date.today() - timedelta(days=2)).isoformat(),
            expense_type="Utilities",
            department="TEST Filter Department",
            amount=888.88,
            payment_method="UPI",
            vendor="TEST Filter Vendor",
        )
        _post_expense(
            iter134,
            "filter-other",
            expense_date=(date.today() - timedelta(days=20)).isoformat(),
            expense_type="Marketing",
            department="TEST Other Department",
            staff_id=None,
            vehicle_id=None,
            amount=889.88,
            payment_method="Card",
        )
        filters = {
            "date_from": target["expense_date"],
            "date_to": target["expense_date"],
            "department": target["department"],
            "expense_type": target["expense_type"],
            "staff_id": target["staff_id"],
            "vehicle_id": target["vehicle_id"],
            "payment_method": target["payment_method"],
            "approval_status": "Pending",
        }
        for key, value in filters.items():
            response = requests.get(
                f"{API}/expenses", headers=iter134["headers"]["admin"],
                params={key: value}, timeout=20,
            )
            assert response.status_code == 200, response.text
            rows = response.json()
            assert rows, f"{key} unexpectedly returned no rows"
            assert target["id"] in {row["id"] for row in rows}
            if key == "date_from":
                assert all(row["expense_date"] >= value for row in rows)
            elif key == "date_to":
                assert all(row["expense_date"] <= value for row in rows)
            else:
                assert all(row[key] == value for row in rows), (key, rows)

    def test_dashboard_matches_manual_sums_and_groupings(self, iter134):
        response = requests.get(
            f"{API}/expenses-dashboard", headers=iter134["headers"]["admin"], timeout=30,
        )
        assert response.status_code == 200, response.text
        dashboard = response.json()
        required = {
            "today", "week", "month", "pending_approval", "by_department",
            "by_type", "by_vehicle", "by_staff", "top10", "monthly_trend", "as_of",
        }
        assert required.issubset(dashboard)
        assert datetime.fromisoformat(dashboard["as_of"])
        rows = requests.get(
            f"{API}/expenses", headers=iter134["headers"]["admin"], timeout=30,
        ).json()
        today = date.today()
        today_iso = today.isoformat()
        week_start = (today - timedelta(days=today.weekday())).isoformat()
        month_start = today.replace(day=1).isoformat()
        assert dashboard["today"] == pytest.approx(sum(r["amount"] for r in rows if r["expense_date"] == today_iso))
        assert dashboard["week"] == pytest.approx(sum(r["amount"] for r in rows if week_start <= r["expense_date"] <= today_iso))
        assert dashboard["month"] == pytest.approx(sum(r["amount"] for r in rows if month_start <= r["expense_date"] <= today_iso))
        assert dashboard["pending_approval"] == pytest.approx(sum(r["amount"] for r in rows if r["approval_status"] == "Pending"))
        assert len(dashboard["top10"]) <= 10
        assert [r["amount"] for r in dashboard["top10"]] == sorted(
            [r["amount"] for r in dashboard["top10"]], reverse=True,
        )
        month_rows = [r for r in rows if month_start <= r["expense_date"] <= today_iso]
        expected_department = {}
        for row in month_rows:
            key = row.get("department") or "—"
            expected_department[key] = expected_department.get(key, 0) + row["amount"]
        actual_department = {r["key"]: r["amount"] for r in dashboard["by_department"]}
        for key, amount in expected_department.items():
            assert actual_department[key] == pytest.approx(amount)

    def test_monthly_trend_includes_entire_oldest_of_last_six_calendar_months(self, iter134, mongo_db):
        today = date.today()
        oldest_month = _shift_month(today.replace(day=1), -5)
        historical = {
            "id": f"{iter134['prefix']}_oldest_month",
            "tenant_id": iter134["tenant_id"],
            "expense_date": oldest_month.isoformat(),
            "expense_type": "Miscellaneous",
            "department": "TEST Historical",
            "staff_id": None,
            "vehicle_id": None,
            "description": "TEST oldest included calendar month",
            "amount": 134.0,
            "payment_method": "Cash",
            "vendor": "TEST Historical Vendor",
            "remarks": "",
            "approval_status": "Pending",
            "linked_source": None,
            "linked_source_id": None,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        mongo_db.expenses.insert_one(historical)
        dashboard = requests.get(
            f"{API}/expenses-dashboard", headers=iter134["headers"]["admin"], timeout=30,
        ).json()
        trend = {row["month"]: row["amount"] for row in dashboard["monthly_trend"]}
        assert oldest_month.strftime("%Y-%m") in trend, (
            "Monthly trend excluded the first days of the oldest calendar month"
        )
        assert trend[oldest_month.strftime("%Y-%m")] >= 134.0


class TestFleetExpenseAutoLink:
    """Fuel/maintenance mirrors, linked-row protections, zero-cost behavior, and cascade delete."""

    def test_fuel_create_links_expense_and_fuel_delete_unlinks(self, iter134):
        payload = {
            "vehicle_id": iter134["vehicle"]["id"],
            "date": date.today().isoformat(),
            "amount": 500,
            "liters": 20,
            "trip_id": None,
        }
        created = requests.post(
            f"{API}/fuel", headers=iter134["headers"]["admin"], json=payload, timeout=30,
        )
        assert created.status_code == 200, created.text
        fuel = created.json()
        rows = requests.get(
            f"{API}/expenses", headers=iter134["headers"]["admin"],
            params={"vehicle_id": payload["vehicle_id"]}, timeout=20,
        ).json()
        linked = next(r for r in rows if r.get("linked_source_id") == fuel["id"])
        assert linked["linked_source"] == "fleet_fuel"
        assert linked["amount"] == 500 and linked["expense_type"] == "Fuel"
        assert linked["vehicle_id"] == payload["vehicle_id"]

        edit = requests.put(
            f"{API}/expenses/{linked['id']}", headers=iter134["headers"]["admin"],
            json={"amount": 999}, timeout=20,
        )
        assert edit.status_code == 400 and "Fleet Management" in edit.text
        direct_delete = requests.delete(
            f"{API}/expenses/{linked['id']}", headers=iter134["headers"]["admin"], timeout=20,
        )
        assert direct_delete.status_code == 400 and "linked Fleet record" in direct_delete.text

        deleted = requests.delete(
            f"{API}/fuel/{fuel['id']}", headers=iter134["headers"]["admin"], timeout=20,
        )
        assert deleted.status_code == 200 and deleted.json()["success"] is True
        assert requests.get(
            f"{API}/expenses/{linked['id']}", headers=iter134["headers"]["admin"], timeout=20,
        ).status_code == 404

    def test_maintenance_cost_links_zero_cost_skips_and_delete_unlinks(self, iter134):
        paid_payload = {
            "vehicle_id": iter134["vehicle"]["id"],
            "service_date": date.today().isoformat(),
            "next_due": None,
            "cost": 1200,
            "notes": "TEST paid maintenance",
        }
        paid = requests.post(
            f"{API}/maintenance", headers=iter134["headers"]["admin"],
            json=paid_payload, timeout=30,
        )
        assert paid.status_code == 200, paid.text
        maintenance = paid.json()
        rows = requests.get(
            f"{API}/expenses", headers=iter134["headers"]["admin"], timeout=20,
        ).json()
        linked = next(r for r in rows if r.get("linked_source_id") == maintenance["id"])
        assert linked["linked_source"] == "fleet_maintenance"
        assert linked["expense_type"] == "Maintenance" and linked["amount"] == 1200
        assert linked["description"] == "TEST paid maintenance"

        zero_payload = {**paid_payload, "cost": 0, "notes": "TEST zero maintenance"}
        zero = requests.post(
            f"{API}/maintenance", headers=iter134["headers"]["admin"],
            json=zero_payload, timeout=30,
        )
        assert zero.status_code == 200, zero.text
        zero_id = zero.json()["id"]
        rows_after = requests.get(
            f"{API}/expenses", headers=iter134["headers"]["admin"], timeout=20,
        ).json()
        assert not any(r.get("linked_source_id") == zero_id for r in rows_after)

        deleted = requests.delete(
            f"{API}/maintenance/{maintenance['id']}",
            headers=iter134["headers"]["admin"], timeout=20,
        )
        assert deleted.status_code == 200
        assert requests.get(
            f"{API}/expenses/{linked['id']}", headers=iter134["headers"]["admin"], timeout=20,
        ).status_code == 404
        zero_deleted = requests.delete(
            f"{API}/maintenance/{zero_id}", headers=iter134["headers"]["admin"], timeout=20,
        )
        assert zero_deleted.status_code == 200


class TestDailyBriefing:
    """Daily briefing role gate, cache, forced regeneration, shape, and history ordering."""

    def test_manager_cache_refresh_and_history(self, iter134):
        first = requests.get(
            f"{API}/daily-briefing", headers=iter134["headers"]["manager"], timeout=90,
        )
        assert first.status_code == 200, first.text
        original = first.json()
        assert isinstance(original["id"], str) and original["id"]
        assert original["date"] == date.today().isoformat()
        assert original["narrative_status"] in {"ready", "fallback"}
        assert isinstance(original["metrics"], dict) and isinstance(original["narrative"], dict)
        narrative_keys = {
            "mission_line", "yesterday_summary", "today_summary", "risk_bullets",
            "finance_line", "recognition_line", "improvement_bullets",
        }
        assert narrative_keys.issubset(original["narrative"])
        assert isinstance(original["narrative"]["risk_bullets"], list)
        assert isinstance(original["narrative"]["improvement_bullets"], list)
        for key in narrative_keys - {"risk_bullets", "improvement_bullets"}:
            assert isinstance(original["narrative"][key], str)

        cached = requests.get(
            f"{API}/daily-briefing", headers=iter134["headers"]["manager"], timeout=30,
        )
        assert cached.status_code == 200 and cached.json()["id"] == original["id"]
        assert cached.json()["generated_at"] == original["generated_at"]

        refreshed = requests.get(
            f"{API}/daily-briefing", headers=iter134["headers"]["manager"],
            params={"refresh": "true"}, timeout=90,
        )
        assert refreshed.status_code == 200, refreshed.text
        regenerated = refreshed.json()
        assert regenerated["id"] != original["id"]
        assert regenerated["generated_at"] >= original["generated_at"]

        history = requests.get(
            f"{API}/daily-briefing/history", headers=iter134["headers"]["manager"], timeout=30,
        )
        assert history.status_code == 200
        rows = history.json()
        assert len(rows) <= 14
        assert [r["date"] for r in rows] == sorted(
            [r["date"] for r in rows], reverse=True,
        )
        assert rows[0]["id"] == regenerated["id"]

    def test_office_forbidden_from_briefing_and_history(self, iter134):
        for path in ("/daily-briefing", "/daily-briefing/history"):
            response = requests.get(
                f"{API}{path}", headers=iter134["headers"]["office"], timeout=20,
            )
            assert response.status_code == 403, (path, response.text)



class TestDailyBriefingNarrativeNormalization:
    """Method-level guard for malformed LLM narrative shapes before caching."""

    def test_bogus_llm_shapes_are_normalized_before_cache(self, monkeypatch):
        import asyncio
        import sys
        from types import SimpleNamespace

        sys.path.insert(0, "/app/backend")
        import daily_briefing_routes as briefing_routes

        class FakeBriefings:
            def __init__(self):
                self.saved = None

            async def find_one(self, *_args, **_kwargs):
                return None

            async def replace_one(self, _query, doc, **_kwargs):
                self.saved = doc

        fake_briefings = FakeBriefings()

        async def fake_metrics(tenant_id, today):
            return {"tenant_id": tenant_id, "today": today.isoformat()}

        async def fake_narrative(_metrics):
            return {
                "mission_line": 123,
                "yesterday_summary": None,
                "today_summary": {"bogus": True},
                "risk_bullets": "not-an-array",
                "finance_line": ["wrong"],
                "recognition_line": False,
                "improvement_bullets": [1, None, {"action": "fix"}, ""],
            }

        monkeypatch.setattr(
            briefing_routes,
            "db",
            SimpleNamespace(daily_briefings=fake_briefings),
        )
        monkeypatch.setattr(briefing_routes, "_collect_metrics", fake_metrics)
        monkeypatch.setattr(briefing_routes, "_narrate", fake_narrative)

        result = asyncio.run(
            briefing_routes.get_daily_briefing(
                refresh=True,
                user={"id": "TEST_manager", "tenant_id": "TEST_tenant"},
            )
        )
        narrative = result["narrative"]
        assert narrative["risk_bullets"] == []
        assert narrative["improvement_bullets"] == ["1", "{'action': 'fix'}"]
        for key in (
            "mission_line", "yesterday_summary", "today_summary",
            "finance_line", "recognition_line",
        ):
            assert isinstance(narrative[key], str)
        assert fake_briefings.saved["narrative"] == narrative
