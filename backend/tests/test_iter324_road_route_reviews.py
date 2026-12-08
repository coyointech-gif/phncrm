# Iter 324: road-route API (maps) + customer→staff star reviews
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from dotenv import load_dotenv

load_dotenv('/app/backend/.env')
load_dotenv('/app/frontend/.env')
sys.path.insert(0, '/app/backend')
from pymongo import MongoClient  # noqa: E402
from core import create_access_token, create_staff_token, create_customer_token  # noqa: E402

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL').rstrip('/')
TID = 'tenant_rescigo_default'
CUST_ID = '8769131f-db26-4a8c-b8e3-564634ef5e17'  # manju nath (9019069059)
STAFF_ID = 'TEST187-STAFF'
db = MongoClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]


def H(tok):
    return {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def ctx():
    u = db.users.find_one({'role': 'superadmin', 'deleted_at': None, 'is_active': {'$ne': False}})
    admin = create_access_token(u['id'], u['email'], u['role'], u['tenant_id'])
    staff = db.field_staff.find_one({'id': STAFF_ID})
    stok = create_staff_token(STAFF_ID, staff['phone'], TID, staff.get('device_id') or '')
    ctok = create_customer_token(CUST_ID, '9019069059', TID)
    now = datetime.now(timezone.utc).isoformat()
    ids = {k: f"TEST_SR324_{k}_{uuid.uuid4().hex[:6]}" for k in ('done', 'done2', 'open', 'other', 'seeded')}
    base = dict(tenant_id=TID, customer_id=CUST_ID, customer_name='manju nath s  a', assigned_staff_id=STAFF_ID,
                assigned_staff_name='TEST187 Staff', deleted_at=None, created_at=now)
    db.service_requests.insert_many([
        {**base, 'id': ids['done'], 'request_no': 'TEST-SR324-1', 'status': 'COMPLETED', 'completed_at': now},
        {**base, 'id': ids['done2'], 'request_no': 'TEST-SR324-2', 'status': 'COMPLETED', 'completed_at': now},
        {**base, 'id': ids['open'], 'request_no': 'TEST-SR324-3', 'status': 'SCHEDULED', 'completed_at': None},
        {**base, 'id': ids['other'], 'request_no': 'TEST-SR324-4', 'status': 'COMPLETED', 'completed_at': now,
         'customer_id': 'TEST_OTHER_CUSTOMER'},
        {**base, 'id': ids['seeded'], 'request_no': 'TEST-SR324-5', 'status': 'COMPLETED', 'completed_at': now},
    ])
    # direct-seeded review so staff/admin read endpoints can be verified independently of POST /me/reviews
    db.staff_reviews.insert_one({'id': 'TEST_RV324_' + uuid.uuid4().hex[:6], 'tenant_id': TID, 'customer_id': CUST_ID,
                                 'customer_name': 'manju nath s  a', 'service_request_id': ids['seeded'],
                                 'request_no': 'TEST-SR324-5', 'staff_id': STAFF_ID, 'staff_name': 'TEST187 Staff',
                                 'stars': 4, 'comment': 'TEST_ seeded', 'created_at': now})
    yield dict(admin=admin, staff=stok, cust=ctok, ids=ids)
    db.staff_reviews.delete_many({'service_request_id': {'$in': list(ids.values())}})
    db.service_requests.delete_many({'id': {'$in': list(ids.values())}})


KOCHI = [{"lat": 9.97, "lng": 76.28}, {"lat": 9.99, "lng": 76.30}, {"lat": 10.01, "lng": 76.32}]


# --- Road route ---
class TestRoadRoute:
    @pytest.mark.parametrize("who", ["admin", "staff", "cust"])
    def test_route_all_roles(self, ctx, who):
        r = requests.post(f"{BASE_URL}/api/maps/road-route", json={"points": KOCHI}, headers=H(ctx[who]), timeout=40)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["provider"] in ("google", "osrm")
        assert len(d["path"]) > 10
        assert d["distance_km"] > 0 and d["duration_min"] > 0
        assert "traffic_min" in d and isinstance(d["has_traffic"], bool)

    def test_route_optimize_returns_order(self, ctx):
        pts = [KOCHI[0], KOCHI[2], KOCHI[1], {"lat": 10.03, "lng": 76.33}]
        r = requests.post(f"{BASE_URL}/api/maps/road-route", json={"points": pts, "optimize": True},
                          headers=H(ctx['staff']), timeout=40)
        assert r.status_code == 200, r.text
        d = r.json()
        assert sorted(d["order"]) == [0, 1]

    def test_route_no_token(self):
        r = requests.post(f"{BASE_URL}/api/maps/road-route", json={"points": KOCHI}, timeout=20)
        assert r.status_code == 401

    def test_route_one_point(self, ctx):
        r = requests.post(f"{BASE_URL}/api/maps/road-route", json={"points": KOCHI[:1]}, headers=H(ctx['admin']))
        assert r.status_code == 422


# --- Reviews ---
class TestReviews:
    def test_pending_lists_completed(self, ctx):
        r = requests.get(f"{BASE_URL}/api/me/staff-reviews/pending", headers=H(ctx['cust']))
        assert r.status_code == 200, r.text
        ids = [p["id"] for p in r.json()["pending"]]
        assert ctx['ids']['done'] in ids and ctx['ids']['done2'] in ids
        assert ctx['ids']['open'] not in ids and ctx['ids']['other'] not in ids

    def test_invalid_stars(self, ctx):
        r = requests.post(f"{BASE_URL}/api/me/staff-reviews", headers=H(ctx['cust']),
                          json={"service_request_id": ctx['ids']['done'], "stars": 6})
        assert r.status_code == 422

    def test_submit_and_duplicate(self, ctx):
        r = requests.post(f"{BASE_URL}/api/me/staff-reviews", headers=H(ctx['cust']),
                          json={"service_request_id": ctx['ids']['done'], "stars": 4, "comment": "TEST_ good job"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["stars"] == 4 and d["staff_id"] == STAFF_ID and d["comment"] == "TEST_ good job"
        r2 = requests.post(f"{BASE_URL}/api/me/staff-reviews", headers=H(ctx['cust']),
                           json={"service_request_id": ctx['ids']['done'], "stars": 5})
        assert r2.status_code == 409
        pend = [p["id"] for p in requests.get(f"{BASE_URL}/api/me/staff-reviews/pending", headers=H(ctx['cust'])).json()["pending"]]
        assert ctx['ids']['done'] not in pend

    def test_not_completed_400(self, ctx):
        r = requests.post(f"{BASE_URL}/api/me/staff-reviews", headers=H(ctx['cust']),
                          json={"service_request_id": ctx['ids']['open'], "stars": 3})
        assert r.status_code == 400

    def test_other_customer_404(self, ctx):
        r = requests.post(f"{BASE_URL}/api/me/staff-reviews", headers=H(ctx['cust']),
                          json={"service_request_id": ctx['ids']['other'], "stars": 3})
        assert r.status_code == 404

    def test_skip(self, ctx):
        r = requests.post(f"{BASE_URL}/api/me/staff-reviews/{ctx['ids']['done2']}/skip", headers=H(ctx['cust']))
        assert r.status_code == 200 and r.json()["ok"] is True
        pend = [p["id"] for p in requests.get(f"{BASE_URL}/api/me/staff-reviews/pending", headers=H(ctx['cust'])).json()["pending"]]
        assert ctx['ids']['done2'] not in pend

    def test_staff_my_rating_no_names(self, ctx):
        r = requests.get(f"{BASE_URL}/api/staff-app/my-rating", headers=H(ctx['staff']))
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["count"] >= 1 and d["avg"] is not None
        assert d["breakdown"]["4"] >= 1
        assert "manju" not in r.text.lower()
        assert all("customer_name" not in x and "customer_id" not in x for x in d["recent"])

    def test_admin_summary_and_list(self, ctx):
        r = requests.get(f"{BASE_URL}/api/staff-reviews/summary", headers=H(ctx['admin']))
        assert r.status_code == 200
        assert any(s["staff_id"] == STAFF_ID for s in r.json()["staff"])
        r = requests.get(f"{BASE_URL}/api/staff-reviews", params={"staff_id": STAFF_ID}, headers=H(ctx['admin']))
        assert r.status_code == 200
        d = r.json()
        assert any(x.get("customer_name") for x in d["reviews"])
        assert d["summary"][0]["staff_id"] == STAFF_ID

    def test_role_guards(self, ctx):
        assert requests.get(f"{BASE_URL}/api/staff-app/my-rating", headers=H(ctx['cust'])).status_code == 401
        assert requests.get(f"{BASE_URL}/api/me/staff-reviews/pending", headers=H(ctx['staff'])).status_code == 401
        assert requests.get(f"{BASE_URL}/api/staff-reviews/summary", headers=H(ctx['cust'])).status_code in (401, 403)
