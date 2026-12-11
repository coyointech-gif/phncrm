# Iter 328 — Saved places (list/add/default/delete) + profile reminder for quick sign-up customers
import os
import sys
import uuid
from datetime import datetime, timezone, timedelta
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv('/app/backend/.env')
load_dotenv('/app/frontend/.env')
sys.path.insert(0, '/app/backend')
import core  # noqa: E402

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL').rstrip('/')
TID = "tenant_rescigo_default"
mdb = MongoClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
PH_HO, PH_ACT, PH_NAIVE = "9876599101", "9876599102", "9876599103"
CREATED = []


def _mk(phone, status, days_old=4, lat=None, lng=None, created_at=None):
    cid = str(uuid.uuid4())
    ca = created_at or (datetime.now(timezone.utc) - timedelta(days=days_old)).isoformat()
    mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": f"TEST_{status}", "phone": phone,
                              "status": status, "source": "quick_signup", "created_at": ca,
                              "latitude": lat, "longitude": lng, "address": "TEST_orig" if lat else "",
                              "saved_places": []})
    CREATED.append(cid)
    return cid, {"Authorization": f"Bearer {core.create_customer_token(cid, phone, TID)}"}


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    for cid in CREATED:
        mdb.customers.delete_one({"id": cid, "source": "quick_signup"})


@pytest.fixture(scope="module")
def ho():
    return _mk(PH_HO, "health_only")


@pytest.fixture(scope="module")
def act():
    return _mk(PH_ACT, "active", lat=9.5, lng=76.5)


def post(path, h, json=None):
    return requests.post(f"{BASE_URL}/api{path}", headers=h, json=json, timeout=20)


def place(label="home", lat=10.1, lng=76.2, **kw):
    return {"latitude": lat, "longitude": lng, "address": f"TEST_{label}", "label": label, **kw}


# --- Saved places: health_only
class TestSavedPlacesHealthOnly:
    def test_unauth(self):
        assert requests.get(f"{BASE_URL}/api/me/saved-places", timeout=20).status_code == 401

    def test_empty(self, ho):
        r = requests.get(f"{BASE_URL}/api/me/saved-places", headers=ho[1], timeout=20)
        assert r.status_code == 200 and r.json() == {"places": [], "default_place_id": None}

    def test_first_becomes_default_and_moves_location(self, ho):
        r = post("/me/saved-places", ho[1], place("home", 10.1, 76.2))
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["default_place_id"] == d["place"]["id"] and d["place"]["name"] == "Home"
        c = mdb.customers.find_one({"id": ho[0]})
        assert c["latitude"] == 10.1 and c["longitude"] == 76.2 and c["address"] == "TEST_home"

    def test_second_not_default_unless_requested(self, ho):
        d = post("/me/saved-places", ho[1], place("office", 10.2, 76.3)).json()
        assert d["default_place_id"] != d["place"]["id"] and len(d["places"]) == 2

    def test_make_default_switches(self, ho):
        d = post("/me/saved-places", ho[1], place("custom", 10.3, 76.4, custom_label="TEST_Mom", make_default=True)).json()
        assert d["place"]["name"] == "TEST_Mom" and d["default_place_id"] == d["place"]["id"]
        assert mdb.customers.find_one({"id": ho[0]})["latitude"] == 10.3

    def test_same_name_replaces(self, ho):
        d = post("/me/saved-places", ho[1], place("home", 10.11, 76.21)).json()
        homes = [p for p in d["places"] if p["name"] == "Home"]
        assert len(homes) == 1 and homes[0]["latitude"] == 10.11 and len(d["places"]) == 3

    def test_validation(self, ho):
        assert post("/me/saved-places", ho[1], place("garage")).status_code == 400
        assert post("/me/saved-places", ho[1], place("custom", custom_label="  ")).status_code == 400
        assert post("/me/saved-places", ho[1], place("home", lat=200)).status_code == 422

    def test_set_default_moves_location(self, ho):
        places = requests.get(f"{BASE_URL}/api/me/saved-places", headers=ho[1], timeout=20).json()["places"]
        office = next(p for p in places if p["name"] == "Office")
        d = post(f"/me/saved-places/{office['id']}/default", ho[1]).json()
        assert d["default_place_id"] == office["id"]
        c = mdb.customers.find_one({"id": ho[0]})
        assert c["latitude"] == 10.2 and c["default_place_id"] == office["id"]

    def test_unknown_404(self, ho):
        assert post("/me/saved-places/nope/default", ho[1]).status_code == 404
        assert requests.delete(f"{BASE_URL}/api/me/saved-places/nope", headers=ho[1], timeout=20).status_code == 404

    def test_delete_default_promotes_first(self, ho):
        g = requests.get(f"{BASE_URL}/api/me/saved-places", headers=ho[1], timeout=20).json()
        did = g["default_place_id"]
        r = requests.delete(f"{BASE_URL}/api/me/saved-places/{did}", headers=ho[1], timeout=20)
        assert r.status_code == 200
        d = r.json()
        assert all(p["id"] != did for p in d["places"]) and d["default_place_id"] == d["places"][0]["id"]
        c = mdb.customers.find_one({"id": ho[0]})
        assert c["default_place_id"] == d["places"][0]["id"] and c["latitude"] == d["places"][0]["latitude"]


# --- Saved places: active customer keeps verified lat/lng
class TestSavedPlacesActive:
    def test_active_location_unchanged(self, act):
        d = post("/me/saved-places", act[1], place("home", 11.1, 75.1)).json()
        assert d["default_place_id"] == d["place"]["id"]
        d2 = post("/me/saved-places", act[1], place("office", 11.2, 75.2)).json()
        post(f"/me/saved-places/{d2['place']['id']}/default", act[1])
        c = mdb.customers.find_one({"id": act[0]})
        assert c["default_place_id"] == d2["place"]["id"]
        assert c["latitude"] == 9.5 and c["longitude"] == 76.5 and c["address"] == "TEST_orig"


# --- Profile reminder
class TestProfileReminder:
    def test_active_false(self, act):
        assert requests.get(f"{BASE_URL}/api/me/profile-reminder", headers=act[1], timeout=20).json() == {"show": False}

    def test_new_signup_not_due(self):
        _, h = _mk("9876599104", "health_only", days_old=1)
        d = requests.get(f"{BASE_URL}/api/me/profile-reminder", headers=h, timeout=20).json()
        assert d["show"] is False and d["number"] == 1

    def test_due_then_seen_then_not_due(self, ho):
        d = requests.get(f"{BASE_URL}/api/me/profile-reminder", headers=ho[1], timeout=20).json()
        assert d == {"show": True, "number": 1, "max": 5}
        assert post("/me/profile-reminder/seen", ho[1]).json() == {"ok": True}
        d = requests.get(f"{BASE_URL}/api/me/profile-reminder", headers=ho[1], timeout=20).json()
        assert d["show"] is False and d["number"] == 2
        assert len(mdb.customers.find_one({"id": ho[0]})["profile_reminders"]) == 1

    def test_due_again_after_3_days(self, ho):
        old = (datetime.now(timezone.utc) - timedelta(days=3, minutes=1)).isoformat()
        mdb.customers.update_one({"id": ho[0]}, {"$set": {"profile_reminders": [old]}})
        d = requests.get(f"{BASE_URL}/api/me/profile-reminder", headers=ho[1], timeout=20).json()
        assert d["show"] is True and d["number"] == 2

    def test_max_5(self, ho):
        old = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
        mdb.customers.update_one({"id": ho[0]}, {"$set": {"profile_reminders": [old] * 5}})
        assert requests.get(f"{BASE_URL}/api/me/profile-reminder", headers=ho[1], timeout=20).json() == {"show": False}

    def test_seen_noop_for_active(self, act):
        assert post("/me/profile-reminder/seen", act[1]).status_code == 200
        assert not mdb.customers.find_one({"id": act[0]}).get("profile_reminders")

    def test_naive_created_at_no_500(self):
        _, h = _mk(PH_NAIVE, "health_only", created_at="2026-11-01T00:00:00")
        r = requests.get(f"{BASE_URL}/api/me/profile-reminder", headers=h, timeout=20)
        assert r.status_code == 200, f"naive created_at -> {r.status_code}"
