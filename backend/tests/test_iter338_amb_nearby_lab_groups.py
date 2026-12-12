# Iteration 338: ambulance nearby map, vehicle GPS ping, quote path, booking purpose/category/NEONATAL,
# lab tests groups / most_booked. Creates only TEST_ data and cancels/deletes it afterwards.
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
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


@pytest.fixture(scope="module")
def partner_tokens():
    """Temporary TEST_ partner users for Lifeline (ambulance) and the lab partner; removed after."""
    from service_partners_routes import create_service_partner_token
    users, toks = [], {}
    for key, pid in (("amb", AMB), ("lab", LAB)):
        uid = str(uuid.uuid4())
        _db.service_partner_users.insert_one({"id": uid, "partner_id": pid, "email": f"TEST_{key}_{uid[:6]}@example.com",
                                              "name": f"TEST_{key}", "is_active": True, "role": "owner"})
        users.append(uid)
        toks[key] = {"Authorization": f"Bearer {create_service_partner_token(uid, pid, 'test@example.com', 'tenant_rescigo_default')}"}
    # remember original last_location of Lifeline vehicles to restore
    orig = {v["id"]: v.get("last_location") for v in _db.ambulance_vehicles.find({"partner_id": AMB}, {"_id": 0, "id": 1, "last_location": 1})}
    yield toks
    _db.service_partner_users.delete_many({"id": {"$in": users}})
    for vid, loc in orig.items():
        if loc is None:
            _db.ambulance_vehicles.update_one({"id": vid}, {"$unset": {"last_location": ""}})
        else:
            _db.ambulance_vehicles.update_one({"id": vid}, {"$set": {"last_location": loc}})


@pytest.fixture(scope="module", autouse=True)
def cancel_bookings():
    yield
    for bid in created_bookings:
        requests.post(f"{API}/me/health/bookings/{bid}/cancel", headers=H, json={"reason": "TEST cleanup"}, timeout=30)


def _nearby(**kw):
    r = requests.get(f"{API}/me/health/ambulance/nearby", headers=H, params={"lat": PICK[0], "lng": PICK[1], **kw}, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()["vehicles"]


# --- Nearby ambulances
class TestNearby:
    def test_requires_customer_auth(self):
        r = requests.get(f"{API}/me/health/ambulance/nearby", params={"lat": PICK[0], "lng": PICK[1]}, timeout=30)
        assert r.status_code in (401, 403)

    def test_shape_sort_and_fanout(self):
        vs = _nearby()
        assert len(vs) >= 3
        keys = {"vehicle_id", "partner_id", "partner_name", "vehicle_class", "lat", "lng", "live", "busy", "distance_km", "eta_min", "base_fare", "per_km_rate"}
        for v in vs:
            assert keys <= set(v), set(v)
        order = [(v["busy"], v["distance_km"]) for v in vs]
        assert order == sorted(order)
        life = [v for v in vs if v["partner_id"] == AMB and not v["live"]]
        coords = {(round(v["lat"], 6), round(v["lng"], 6)) for v in life}
        assert len(coords) == len(life), "parked vehicles not fanned out"

    def test_class_filter(self):
        vs = _nearby(vehicle_class="ICU")
        assert vs and all(v["vehicle_class"] == "ICU" for v in vs)
        assert _nearby(vehicle_class="NEONATAL") == []


# --- Partner vehicle GPS ping
class TestVehicleLocation:
    def test_ping_sets_live(self, partner_tokens):
        vid = "84c5e8ee-1b48-485e-9b3f-e3b1f2f584fa"  # ICU
        r = requests.post(f"{API}/service-partners/me/ambulance/vehicles/{vid}/location", headers=partner_tokens["amb"],
                          json={"lat": 8.49, "lng": 76.95}, timeout=30)
        assert r.status_code == 200, r.text
        assert r.json()["ping"]["lat"] == 8.49
        v = [x for x in _nearby() if x["vehicle_id"] == vid][0]
        assert v["live"] is True and abs(v["lat"] - 8.49) < 1e-6
        assert _nearby()[0]["vehicle_id"] == vid  # now the nearest

    def test_stale_ping_not_live(self, partner_tokens):
        vid = "ccd37c7f-472d-49e7-8913-f6504f9e398a"
        _db.ambulance_vehicles.update_one({"id": vid}, {"$set": {"last_location": {"lat": 8.49, "lng": 76.95, "ts": "2026-01-01T00:00:00+00:00"}}})
        v = [x for x in _nearby() if x["vehicle_id"] == vid][0]
        assert v["live"] is False

    def test_other_partner_vehicle_404(self, partner_tokens):
        r = requests.post(f"{API}/service-partners/me/ambulance/vehicles/84c5e8ee-1b48-485e-9b3f-e3b1f2f584fa/location",
                          headers=partner_tokens["lab"], json={"lat": 8.4, "lng": 76.9}, timeout=30)
        assert r.status_code == 404

    def test_customer_token_rejected(self):
        r = requests.post(f"{API}/service-partners/me/ambulance/vehicles/84c5e8ee-1b48-485e-9b3f-e3b1f2f584fa/location",
                          headers=H, json={"lat": 8.4, "lng": 76.9}, timeout=30)
        assert r.status_code == 401


# --- Quote + booking
class TestQuoteBook:
    def test_quote_path(self):
        r = requests.post(f"{API}/me/health/ambulance/quote", headers=H, timeout=60, json={
            "partner_id": AMB, "vehicle_class": "ALS", "pickup_lat": PICK[0], "pickup_lng": PICK[1], "drop_lat": DROP[0], "drop_lng": DROP[1]})
        assert r.status_code == 200, r.text
        q = r.json()
        assert "path" in q
        assert q["path"] is None or (isinstance(q["path"], list) and len(q["path"]) >= 2 and len(q["path"][0]) == 2)
        assert q["base_fare"] == 1500 and q["per_km_rate"] == 20
        assert abs(q["total"] - round(1500 + q["trip_km"] * 20, 2)) < 0.02
        print("quote source", q["source"], "trip_km", q["trip_km"], "path pts", len(q["path"] or []))

    def test_quote_no_drop(self):
        r = requests.post(f"{API}/me/health/ambulance/quote", headers=H, timeout=60, json={
            "partner_id": AMB, "vehicle_class": "BLS", "pickup_lat": PICK[0], "pickup_lng": PICK[1]})
        assert r.status_code == 200
        assert r.json()["path"] is None and r.json()["total"] == 800

    def test_book_with_purpose_category(self):
        r = requests.post(f"{API}/me/health/ambulance/book", headers=H, timeout=60, json={
            "partner_id": AMB, "request_type": "scheduled", "vehicle_class": "BLS", "pickup_address": "TEST_ Pettah",
            "pickup_lat": PICK[0], "pickup_lng": PICK[1], "drop_address": "TEST_ drop", "drop_lat": DROP[0], "drop_lng": DROP[1],
            "scheduled_at": "2026-12-30T10:00:00Z", "purpose": "patient_discharge", "category": "scheduled",
            "patient_name": "TEST_Patient", "payment_method": "cash"})
        assert r.status_code == 200, r.text
        b = r.json(); created_bookings.append(b["id"])
        assert b["details"]["purpose"] == "patient_discharge" and b["details"]["category"] == "scheduled"
        g = requests.get(f"{API}/me/health/bookings/{b['id']}", headers=H, timeout=30).json()
        gb = g.get("booking", g)
        assert gb["details"]["purpose"] == "patient_discharge"

    def test_book_bad_purpose_nulled(self):
        r = requests.post(f"{API}/me/health/ambulance/book", headers=H, timeout=60, json={
            "partner_id": AMB, "request_type": "scheduled", "vehicle_class": "BLS", "pickup_address": "TEST_ Pettah",
            "scheduled_at": "2026-12-30T10:00:00Z", "purpose": "joyride", "category": "transfer", "payment_method": "cash"})
        assert r.status_code == 200, r.text
        b = r.json(); created_bookings.append(b["id"])
        assert b["details"]["purpose"] is None

    def test_neonatal_class_accepted(self):
        r = requests.post(f"{API}/me/health/ambulance/quote", headers=H, timeout=60, json={
            "partner_id": AMB, "vehicle_class": "NEONATAL", "pickup_lat": PICK[0], "pickup_lng": PICK[1]})
        assert r.status_code == 200 and r.json()["vehicle_available"] is False
        r = requests.post(f"{API}/me/health/ambulance/book", headers=H, timeout=60, json={
            "partner_id": AMB, "request_type": "emergency", "vehicle_class": "NEONATAL", "pickup_address": "TEST_ x"})
        # class is valid; no NEONATAL vehicle at this partner -> 400 "No active"
        assert r.status_code == 400 and "No active" in r.text

    def test_bad_class_rejected(self):
        r = requests.post(f"{API}/me/health/ambulance/quote", headers=H, timeout=60, json={
            "partner_id": AMB, "vehicle_class": "XYZ", "pickup_lat": PICK[0], "pickup_lng": PICK[1]})
        assert r.status_code == 400


# --- Lab tests groups
class TestLabTests:
    def test_groups_and_flags(self):
        r = requests.get(f"{API}/me/health/lab-partners/{LAB}/tests", headers=H, timeout=30)
        assert r.status_code == 200
        d = r.json()
        by = {t["name"]: t for t in d["tests"]}
        assert by["Complete Blood Count (CBC)"]["groups"] == ["Blood"]
        assert "Heart" in by["Lipid Profile"]["groups"]
        assert "Thyroid" in by["Thyroid Profile (T3/T4/TSH)"]["groups"]
        for t in d["tests"]:
            assert isinstance(t["booked_count"], int) and isinstance(t["most_booked"], bool)
        assert sum(t["most_booked"] for t in d["tests"]) <= 3
        assert all(t["booked_count"] > 0 for t in d["tests"] if t["most_booked"])
        assert set(d["groups"]) == {g for t in d["tests"] for g in t["groups"]}
        assert all("_id" not in t for t in d["tests"])

    def test_search_q(self):
        r = requests.get(f"{API}/me/health/lab-partners/{LAB}/tests", headers=H, params={"q": "lipid"}, timeout=30)
        assert [t["name"] for t in r.json()["tests"]] == ["Lipid Profile"]

    def test_unknown_lab_404(self):
        r = requests.get(f"{API}/me/health/lab-partners/nope-123/tests", headers=H, timeout=30)
        assert r.status_code == 404

    def test_lab_group_regex_false_positives(self):
        from health_booking_routes import lab_groups
        assert lab_groups("HbA1c") == ["Diabetes"] and lab_groups("LFT") == ["Liver"]
        # words that merely end in 'ast' should not land in Liver
        assert "Liver" not in lab_groups("Breast Cancer Screening"), lab_groups("Breast Cancer Screening")
