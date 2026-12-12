# Iteration 339 retest: ambulance quote/book by vehicle_id (tariff, snapshot, busy 409), scheduled vs emergency
# request types + past scheduled_at, cash payment, drop_hospital_id -> EmDispatch, nearby hospitals without
# ambulance providers, attached hospitals, GET /me fallback fields, LAB_GROUPS word boundaries.
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
sys.path.insert(0, "/app/backend")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"

AMB = "1ab9db49-96a4-45be-a504-13630121b1cb"
LAB = "a634d092-2b96-415b-adc7-f1dfd2618cf8"
PICK = (8.4875, 76.9525)
DROP = (8.5241, 76.9366)
CUST = json.load(open("/root/ctok2.json"))
H = {"Authorization": f"Bearer {CUST['token']}"}
_db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
created_bookings: list = []
created_incidents: list = []


@pytest.fixture(scope="module")
def test_vehicle():
    """A TEST_ ALS vehicle on Lifeline with a distinct tariff; removed afterwards."""
    vid = str(uuid.uuid4())
    tenant = _db.service_partners.find_one({"id": AMB}, {"tenant_id": 1})["tenant_id"]
    _db.ambulance_vehicles.insert_one({"id": vid, "partner_id": AMB, "tenant_id": tenant, "vehicle_class": "ALS",
                                       "registration_no": f"TEST-{vid[:6]}", "is_active": True,
                                       "base_fare": 1111.0, "per_km_rate": 11.0, "equipped": []})
    yield vid
    _db.ambulance_vehicles.delete_one({"id": vid})


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    for bid in created_bookings:
        requests.post(f"{API}/me/health/bookings/{bid}/cancel", headers=H, json={"reason": "TEST cleanup"}, timeout=30)
    if created_incidents:
        _db.emdispatch_incidents.delete_many({"id": {"$in": created_incidents}})


def _book(**kw):
    body = {"partner_id": AMB, "vehicle_class": "ALS", "pickup_address": "TEST_ Pettah", "pickup_lat": PICK[0],
            "pickup_lng": PICK[1], "drop_lat": DROP[0], "drop_lng": DROP[1], "drop_address": "TEST_ drop",
            "patient_name": "TEST_patient", "payment_method": "cash", **kw}
    r = requests.post(f"{API}/me/health/ambulance/book", headers=H, json=body, timeout=60)
    if r.status_code == 200:
        created_bookings.append(r.json()["id"])
        if r.json().get("emdispatch_incident_id"):
            created_incidents.append(r.json()["emdispatch_incident_id"])
    return r


def _future(minutes):
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


# --- Lab groups word boundaries
class TestLabGroups:
    def test_regex(self):
        from health_booking_routes import lab_groups
        assert lab_groups("Breast Cancer Screening") == []
        assert lab_groups("Contrast CT Scan") == []
        assert lab_groups("Paper Test") == []
        assert "Diabetes" in lab_groups("HbA1c")
        assert "Liver" in lab_groups("LFT")
        assert "Thyroid" in lab_groups("Thyroid Profile (T3, T4, TSH)")

    def test_lab_tests_api(self):
        r = requests.get(f"{API}/me/health/labs/{LAB}/tests", headers=H, timeout=30)
        if r.status_code == 404:
            r = requests.get(f"{API}/me/health/lab-partners/{LAB}/tests", headers=H, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert isinstance(d["groups"], list) and all(isinstance(t["groups"], list) for t in d["tests"])


# --- Quote / book by vehicle_id
class TestVehiclePick:
    def test_quote_uses_vehicle_tariff(self, test_vehicle):
        r = requests.post(f"{API}/me/health/ambulance/quote", headers=H, timeout=60, json={
            "partner_id": AMB, "vehicle_class": "ALS", "vehicle_id": test_vehicle,
            "pickup_lat": PICK[0], "pickup_lng": PICK[1], "drop_lat": DROP[0], "drop_lng": DROP[1]})
        assert r.status_code == 200, r.text
        q = r.json()
        assert q["base_fare"] == 1111.0 and q["per_km_rate"] == 11.0
        assert abs(q["total"] - (1111 + q["trip_km"] * 11)) < 1

    def test_book_snapshots_vehicle(self, test_vehicle):
        r = _book(vehicle_id=test_vehicle, request_type="scheduled", scheduled_at=_future(60), category="transfer",
                  purpose="hospital_transfer")
        assert r.status_code == 200, r.text
        b = r.json()
        assert b["details"]["vehicle"]["id"] == test_vehicle
        assert b["details"]["base_fare"] == 1111.0
        assert b["status"] == "requested" and b["details"]["request_type"] == "scheduled"
        assert b["details"]["payment_method"] == "cash"
        g = requests.get(f"{API}/me/health/bookings/{b['id']}", headers=H, timeout=30)
        assert g.status_code == 200 and g.json()["details"]["vehicle"]["id"] == test_vehicle

    def test_busy_vehicle_409(self, test_vehicle):
        r = _book(vehicle_id=test_vehicle, request_type="emergency", category="emergency")
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "confirmed"
        r2 = _book(vehicle_id=test_vehicle, request_type="emergency", category="emergency")
        assert r2.status_code == 409, r2.text
        assert "just got busy" in r2.json().get("detail", "")
        # cancel frees the vehicle
        requests.post(f"{API}/me/health/bookings/{r.json()['id']}/cancel", headers=H, json={"reason": "TEST"}, timeout=30)
        n = requests.get(f"{API}/me/health/ambulance/nearby", headers=H, params={"lat": PICK[0], "lng": PICK[1]}, timeout=30)
        assert not next(v for v in n.json()["vehicles"] if v["vehicle_id"] == test_vehicle)["busy"]

    def test_preexisting_busy_bls_409(self):
        vs = requests.get(f"{API}/me/health/ambulance/nearby", headers=H, params={"lat": PICK[0], "lng": PICK[1]}, timeout=30).json()["vehicles"]
        busy = [v for v in vs if v["busy"] and v["partner_id"] == AMB]
        if not busy:
            pytest.skip("no busy vehicle")
        r = _book(vehicle_id=busy[0]["vehicle_id"], vehicle_class=busy[0]["vehicle_class"], request_type="emergency")
        assert r.status_code == 409, r.text


# --- Request types / scheduled_at / payment method
class TestScheduling:
    def test_past_scheduled_400(self):
        r = _book(request_type="scheduled", scheduled_at=_future(-60))
        assert r.status_code == 400 and "past" in r.text.lower()

    def test_scheduled_requires_time(self):
        r = _book(request_type="scheduled")
        assert r.status_code == 400

    def test_later_rejected_by_api_cash_ok(self):
        r = _book(request_type="scheduled", scheduled_at=_future(20), payment_method="later")
        assert r.status_code == 422  # UI maps 'later' -> 'cash'


# --- Hospitals: nearby excludes ambulance, attached list, drop_hospital_id -> EmDispatch
class TestHospitals:
    def test_nearby_excludes_ambulance(self):
        r = requests.get(f"{API}/me/hospitals/nearby", headers=H, params={"lat": PICK[0], "lng": PICK[1], "radius_km": 50}, timeout=60)
        assert r.status_code == 200
        hs = r.json()["hospitals"]
        assert all(h.get("subcategory") != "ambulance" for h in hs)
        assert AMB not in [h["id"] for h in hs]

    def test_attached_and_emdispatch(self):
        r = requests.get(f"{API}/me/ambulance/{AMB}/hospitals", headers=H, timeout=30)
        assert r.status_code == 200
        hs = [h for h in r.json()["hospitals"] if h.get("lat") is not None]
        assert hs
        h = hs[0]
        b = _book(request_type="scheduled", scheduled_at=_future(30), drop_hospital_id=h["id"],
                  drop_lat=h["lat"], drop_lng=h["lng"], drop_address=h["name"], category="hospital", purpose="opd_visit")
        assert b.status_code == 200, b.text
        g = requests.get(f"{API}/me/health/bookings/{b.json()['id']}", headers=H, timeout=30).json()
        iid = g.get("emdispatch_incident_id")
        assert iid, "no emdispatch incident"
        created_incidents.append(iid)
        inc = _db.emdispatch_incidents.find_one({"id": iid}, {"_id": 0})
        assert inc["hospital_id"] == h["id"] and inc["request_type"] == "scheduled"
        print("triage for scheduled transfer:", inc.get("triage_priority"))


class TestMe:
    def test_me_has_fallback_fields(self):
        r = requests.get(f"{API}/me", headers=H, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert "saved_places" in d or "latitude" in d
