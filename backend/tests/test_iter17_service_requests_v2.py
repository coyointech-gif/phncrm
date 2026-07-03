"""Iter-17 — Service Requests enhancements.

Covers: autofill endpoint, address-removed input, zone-missing rejection,
inactive-customer rejection, preferred_date computed from zone schedule,
admin-only override, daily-list grouped by zone, auto-generate scheduler,
schedule-with-vehicle, reassign-with-reason, mark-missed, whatsapp link.
"""
import os
import asyncio
from datetime import datetime, timezone, timedelta

import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
MONGO_URL = (os.environ.get("MONGO_URL") or "").strip('"')
DB_NAME = (os.environ.get("DB_NAME") or "").strip('"')

from conftest import (
    TEST_ADMIN_EMAIL as ADMIN_EMAIL,
    TEST_ADMIN_PASSWORD as ADMIN_PASSWORD,
    TEST_COORD_EMAIL as COORD_EMAIL,
    TEST_COORD_PASSWORD as COORD_PASSWORD,
    TEST_TENANT_ID as TENANT_ID,
)

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


# ============================================================
# Login fixtures
# ============================================================

def _login(email, password):
    r = requests.post(f"{BASE_URL}/api/auth/login",
                      json={"email": email, "password": password}, timeout=15)
    assert r.status_code == 200, f"login failed: {r.text}"
    return r.json().get("access_token") or r.json().get("token")


@pytest.fixture(scope="module")
def admin_h():
    t = _login(ADMIN_EMAIL, ADMIN_PASSWORD)
    return {"Authorization": f"Bearer {t}", "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def coord_h():
    t = _login(COORD_EMAIL, COORD_PASSWORD)
    return {"Authorization": f"Bearer {t}", "Content-Type": "application/json"}


# ============================================================
# Seed helper — creates a customer with zone + collection schedule
# ============================================================

def _async(coro):
    return asyncio.get_event_loop().run_until_complete(coro) if False else asyncio.run(coro)


@pytest.fixture(scope="module")
def seed_data(admin_h):
    """Ensure we have:
        - a zone
        - a collection_schedule for tomorrow's weekday
        - a customer with zone_id + lat/lng + status active
        - a customer WITHOUT zone (for the rejection test)
        - a package
        - a vehicle
    """
    cli = AsyncIOMotorClient(MONGO_URL)
    d = cli[DB_NAME]

    async def setup():
        out = {}
        # Pick or create a zone
        z = await d.zones.find_one({"tenant_id": TENANT_ID}, {"_id": 0})
        if not z:
            z = {"id": "TEST_iter17_zone",
                 "tenant_id": TENANT_ID,
                 "name": "TEST_Iter17 Zone"}
            await d.zones.insert_one(z)
        out["zone"] = z

        # Tomorrow's weekday + a couple extras to be safe
        tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).date()
        days_set = sorted({WEEKDAYS[(tomorrow + timedelta(days=i)).weekday()]
                            for i in range(0, 3)})

        # Upsert a collection_schedule for that zone matching tomorrow
        await d.collection_schedules.update_one(
            {"id": "TEST_iter17_sched", "tenant_id": TENANT_ID},
            {"$set": {"id": "TEST_iter17_sched", "tenant_id": TENANT_ID,
                       "zone_id": z["id"], "days": days_set,
                       "name": "TEST_iter17 schedule"}},
            upsert=True,
        )
        out["tomorrow"] = tomorrow.isoformat()

        # Pick or create a package
        pkg = await d.packages.find_one({"tenant_id": TENANT_ID}, {"_id": 0})
        out["pkg"] = pkg

        # Customer WITH zone (active)
        c_with = {
            "id": "TEST_iter17_cust_zoned",
            "tenant_id": TENANT_ID,
            "name": "TEST_Iter17 Zoned Customer",
            "customer_code": "TEST17Z",
            "phone": "9999017001",
            "address": "TEST_Iter17 Block 4, Kochi",
            "latitude": 9.9312, "longitude": 76.2673,
            "vehicle_access": "yes",
            "zone_id": z["id"],
            "status": "active",
            "package_id": (pkg or {}).get("id"),
        }
        await d.customers.update_one(
            {"id": c_with["id"]}, {"$set": c_with}, upsert=True
        )
        out["cust_zoned"] = c_with

        # Customer WITHOUT zone (active)
        c_no = {
            "id": "TEST_iter17_cust_nozone",
            "tenant_id": TENANT_ID,
            "name": "TEST_Iter17 NoZone Customer",
            "customer_code": "TEST17N",
            "phone": "9999017002",
            "address": "Nowhere",
            "status": "active",
            "package_id": (pkg or {}).get("id"),
        }
        await d.customers.update_one(
            {"id": c_no["id"]}, {"$set": c_no}, upsert=True
        )
        out["cust_nozone"] = c_no

        # Customer WITH zone but INACTIVE
        c_inact = {
            "id": "TEST_iter17_cust_inactive",
            "tenant_id": TENANT_ID,
            "name": "TEST_Iter17 Inactive",
            "customer_code": "TEST17I",
            "phone": "9999017003",
            "address": "X",
            "zone_id": z["id"],
            "status": "pending",
            "package_id": (pkg or {}).get("id"),
        }
        await d.customers.update_one(
            {"id": c_inact["id"]}, {"$set": c_inact}, upsert=True
        )
        out["cust_inactive"] = c_inact

        # Vehicle
        veh = await d.vehicles.find_one({"tenant_id": TENANT_ID}, {"_id": 0})
        out["vehicle"] = veh

        # Cleanup any leftover SRs from previous runs
        await d.service_requests.delete_many(
            {"tenant_id": TENANT_ID,
             "customer_id": {"$in": [c_with["id"], c_no["id"], c_inact["id"]]}}
        )
        return out

    data = asyncio.run(setup())
    cli.close()
    return data


# ============================================================
# Tests
# ============================================================

class TestAutofill:
    def test_autofill_returns_customer_fields(self, admin_h, seed_data):
        cid = seed_data["cust_zoned"]["id"]
        r = requests.get(f"{BASE_URL}/api/service-requests-autofill/{cid}",
                         headers=admin_h, timeout=15)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["customer_id"] == cid
        assert d["address"] == "TEST_Iter17 Block 4, Kochi"
        assert d["latitude"] == 9.9312
        assert d["longitude"] == 76.2673
        assert d["map_url"] == "https://www.google.com/maps?q=9.9312,76.2673"
        assert d["vehicle_access"] == "yes"
        assert d["zone_id"] == seed_data["zone"]["id"]
        assert d["zone_name"] == seed_data["zone"]["name"]
        assert d["next_collection_date"] is not None  # schedule covers next 3 days
        assert d["package_id"] == (seed_data["pkg"] or {}).get("id")

    def test_autofill_404_unknown(self, admin_h):
        r = requests.get(f"{BASE_URL}/api/service-requests-autofill/__nope__",
                         headers=admin_h, timeout=15)
        assert r.status_code == 404


class TestCreateValidation:
    def test_create_no_address_field_in_input_uses_customer_address(
            self, admin_h, seed_data):
        body = {
            "customer_id": seed_data["cust_zoned"]["id"],
            "service_category": "bulk_pickup",
            "priority": "NORMAL",
            "package_id": seed_data["pkg"]["id"],
            "source": "admin",
        }
        r = requests.post(f"{BASE_URL}/api/service-requests",
                          headers=admin_h, json=body, timeout=15)
        assert r.status_code == 200, r.text
        d = r.json()
        # Auto-filled
        assert d["address"] == "TEST_Iter17 Block 4, Kochi"
        assert d["latitude"] == 9.9312
        assert d["map_url"] == "https://www.google.com/maps?q=9.9312,76.2673"
        assert d["vehicle_access"] == "yes"
        assert d["zone_id"] == seed_data["zone"]["id"]
        # preferred_date computed
        assert d["preferred_date"] is not None
        assert d["computed_collection_date"] == d["preferred_date"]
        assert d["date_override"] is False
        pytest.iter17_sr_id = d["id"]

    def test_create_rejects_no_zone_customer(self, admin_h, seed_data):
        body = {
            "customer_id": seed_data["cust_nozone"]["id"],
            "service_category": "bulk_pickup",
            "package_id": seed_data["pkg"]["id"],
        }
        r = requests.post(f"{BASE_URL}/api/service-requests",
                          headers=admin_h, json=body, timeout=15)
        assert r.status_code == 400
        assert "zone" in r.text.lower() or "health zone" in r.text.lower()

    def test_create_rejects_inactive_customer(self, admin_h, seed_data):
        body = {
            "customer_id": seed_data["cust_inactive"]["id"],
            "service_category": "bulk_pickup",
            "package_id": seed_data["pkg"]["id"],
        }
        r = requests.post(f"{BASE_URL}/api/service-requests",
                          headers=admin_h, json=body, timeout=15)
        assert r.status_code == 400
        assert "active" in r.text.lower()

    def test_non_admin_cannot_override_date(self, coord_h, seed_data):
        # Pick a date 30 days out (not in the schedule)
        far = (datetime.now(timezone.utc) + timedelta(days=30)).date().isoformat()
        body = {
            "customer_id": seed_data["cust_zoned"]["id"],
            "service_category": "bulk_pickup",
            "package_id": seed_data["pkg"]["id"],
            "preferred_date": far,
        }
        r = requests.post(f"{BASE_URL}/api/service-requests",
                          headers=coord_h, json=body, timeout=15)
        assert r.status_code == 400, r.text
        assert "override" in r.text.lower()

    def test_admin_can_override_with_flag(self, admin_h, seed_data):
        far = (datetime.now(timezone.utc) + timedelta(days=30)).date().isoformat()
        body = {
            "customer_id": seed_data["cust_zoned"]["id"],
            "service_category": "bulk_pickup",
            "package_id": seed_data["pkg"]["id"],
            "preferred_date": far,
            "override_date": True,
        }
        r = requests.post(f"{BASE_URL}/api/service-requests",
                          headers=admin_h, json=body, timeout=15)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["preferred_date"] == far
        assert d["date_override"] is True


class TestDailyListAndAutoGenerate:
    def test_auto_generate_creates_for_matching_zone(self, admin_h, seed_data):
        target = seed_data["tomorrow"]
        r = requests.post(
            f"{BASE_URL}/api/service-requests-auto-generate?date={target}",
            headers=admin_h, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["date"] == target
        # At least one of created/skipped should be >=1 (our zoned customer)
        assert (d["created"] + d["skipped"]) >= 1

    def test_daily_list_grouped_by_zone(self, admin_h, seed_data):
        target = seed_data["tomorrow"]
        r = requests.get(f"{BASE_URL}/api/daily-service-requests?date={target}",
                         headers=admin_h, timeout=15)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["date"] == target
        assert "zones" in d and isinstance(d["zones"], list)
        assert "total" in d
        # Our zone should be present (since schedule covers tomorrow)
        zone_ids = {z["zone_id"] for z in d["zones"]}
        assert seed_data["zone"]["id"] in zone_ids


class TestScheduleVehicleReassignMissedWhatsapp:
    @pytest.fixture(autouse=True)
    def _seed_sr(self, admin_h, seed_data):
        # Create a fresh SR + schedule it, used by tests in this class
        if getattr(pytest, "iter17_sched_id", None):
            return
        body = {
            "customer_id": seed_data["cust_zoned"]["id"],
            "service_category": "bulk_pickup",
            "package_id": seed_data["pkg"]["id"],
            "priority": "NORMAL",
        }
        r = requests.post(f"{BASE_URL}/api/service-requests",
                          headers=admin_h, json=body, timeout=15)
        assert r.status_code == 200, r.text
        pytest.iter17_sched_id = r.json()["id"]

    def test_schedule_with_vehicle(self, admin_h, seed_data):
        rid = pytest.iter17_sched_id
        veh = seed_data["vehicle"]
        if not veh:
            pytest.skip("No vehicles seeded")
        body = {
            "scheduled_date": seed_data["tomorrow"],
            "scheduled_slot": "09:00-12:00",
            "assigned_vehicle_id": veh["id"],
            "auto_create_task": False,
        }
        r = requests.post(f"{BASE_URL}/api/service-requests/{rid}/schedule",
                          headers=admin_h, json=body, timeout=15)
        assert r.status_code == 200, r.text
        g = requests.get(f"{BASE_URL}/api/service-requests/{rid}",
                         headers=admin_h, timeout=15).json()
        assert g["status"] == "SCHEDULED"
        assert g["assigned_vehicle_id"] == veh["id"]
        assert g["assigned_vehicle_no"] == veh.get("vehicle_no")

    def test_schedule_invalid_vehicle_404(self, admin_h, seed_data):
        # Create another SR
        body = {
            "customer_id": seed_data["cust_zoned"]["id"],
            "service_category": "bulk_pickup",
            "package_id": seed_data["pkg"]["id"],
        }
        c = requests.post(f"{BASE_URL}/api/service-requests",
                          headers=admin_h, json=body, timeout=15).json()
        sched = {
            "scheduled_date": seed_data["tomorrow"],
            "assigned_vehicle_id": "__not_a_real_vehicle__",
        }
        r = requests.post(f"{BASE_URL}/api/service-requests/{c['id']}/schedule",
                          headers=admin_h, json=sched, timeout=15)
        assert r.status_code == 404

    def test_reassign_requires_reason(self, admin_h, seed_data):
        rid = pytest.iter17_sched_id
        # too short
        r = requests.post(f"{BASE_URL}/api/service-requests/{rid}/reassign",
                          headers=admin_h,
                          json={"reason": "x"}, timeout=15)
        assert r.status_code == 422  # pydantic validation

    def test_reassign_with_vehicle_and_reason(self, admin_h, seed_data):
        rid = pytest.iter17_sched_id
        veh = seed_data["vehicle"]
        if not veh:
            pytest.skip("No vehicle")
        r = requests.post(f"{BASE_URL}/api/service-requests/{rid}/reassign",
                          headers=admin_h,
                          json={"assigned_vehicle_id": veh["id"],
                                 "reason": "Vehicle maintenance reroute"},
                          timeout=15)
        assert r.status_code == 200, r.text
        g = requests.get(f"{BASE_URL}/api/service-requests/{rid}",
                         headers=admin_h, timeout=15).json()
        assert g["last_reassign_reason"] == "Vehicle maintenance reroute"
        assert g["assigned_vehicle_id"] == veh["id"]
        # Event logged
        assert any(e["type"] == "reassigned" for e in g.get("events", []))

    def test_whatsapp_returns_wa_url(self, admin_h, seed_data):
        rid = pytest.iter17_sched_id
        r = requests.post(f"{BASE_URL}/api/service-requests/{rid}/whatsapp",
                          headers=admin_h, json={}, timeout=15)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["url"].startswith("https://wa.me/")
        assert d["phone"] == "9999017001"
        assert "Rescigo Health" in d["message"]
        # Counter incremented
        g = requests.get(f"{BASE_URL}/api/service-requests/{rid}",
                         headers=admin_h, timeout=15).json()
        assert g["whatsapp_count"] >= 1
        assert any(e["type"] == "whatsapp_sent" for e in g.get("events", []))

    def test_whatsapp_no_phone_400(self, admin_h, seed_data):
        # SR with cleared phone
        body = {
            "customer_id": seed_data["cust_zoned"]["id"],
            "service_category": "bulk_pickup",
            "package_id": seed_data["pkg"]["id"],
        }
        c = requests.post(f"{BASE_URL}/api/service-requests",
                          headers=admin_h, json=body, timeout=15).json()
        # Mutate phone to empty in DB
        async def clear():
            cli = AsyncIOMotorClient(MONGO_URL)
            await cli[DB_NAME].service_requests.update_one(
                {"id": c["id"]}, {"$set": {"customer_phone": ""}}
            )
            cli.close()
        asyncio.run(clear())
        r = requests.post(f"{BASE_URL}/api/service-requests/{c['id']}/whatsapp",
                          headers=admin_h, json={}, timeout=15)
        assert r.status_code == 400

    def test_mark_missed(self, admin_h, seed_data):
        rid = pytest.iter17_sched_id
        r = requests.post(f"{BASE_URL}/api/service-requests/{rid}/mark-missed",
                          headers=admin_h,
                          json={"reason": "customer not available"},
                          timeout=15)
        assert r.status_code == 200, r.text
        g = requests.get(f"{BASE_URL}/api/service-requests/{rid}",
                         headers=admin_h, timeout=15).json()
        assert g["status"] == "MISSED"
        assert g["missed_reason"] == "customer not available"
