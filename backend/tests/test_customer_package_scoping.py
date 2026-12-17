# Iter 360 · Customer package scoping: /me/waste-categories + /me/service-requests guards
import os, sys
import pytest
import requests
from dotenv import load_dotenv

load_dotenv('/app/backend/.env')
load_dotenv('/app/frontend/.env')
sys.path.insert(0, '/app/backend')
from pymongo import MongoClient  # noqa: E402
from core import create_customer_token  # noqa: E402

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL').rstrip('/')
TID = 'tenant_rescigo_default'
mdb = MongoClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]

ASSIGNED_ID = '8769131f-db26-4a8c-b8e3-564634ef5e17'   # manju, RED STAR (D-BMW)
SPARE_ID = '59a94cea-2ccd-407f-836d-0c2adac64db0'      # Swachh rank, wallet 4000


def _hdr(cid):
    c = mdb.customers.find_one({'id': cid}, {'_id': 0, 'phone': 1})
    return {'Authorization': f"Bearer {create_customer_token(cid, c['phone'], TID)}"}


def _pkg_cats(pid):
    p = mdb.packages.find_one({'id': pid}, {'_id': 0, 'items': 1})
    return {(i.get('category') or '').strip().lower() for i in (p or {}).get('items') or [] if i.get('kind') == 'waste'}


@pytest.fixture
def unassigned_spare():
    """Temporarily unset package_id on SPARE customer; always restore."""
    orig = mdb.customers.find_one({'id': SPARE_ID}, {'_id': 0, 'package_id': 1})
    mdb.customers.update_one({'id': SPARE_ID}, {'$set': {'package_id': None}})
    yield orig.get('package_id')
    mdb.customers.update_one({'id': SPARE_ID}, {'$set': {'package_id': orig.get('package_id')}})


class TestWasteCategories:
    def test_assigned_customer_sees_only_package_categories(self):
        r = requests.get(f"{BASE_URL}/api/me/waste-categories", headers=_hdr(ASSIGNED_ID), timeout=60)
        assert r.status_code == 200
        cats = {x['category'].strip().lower() for x in r.json()}
        pid = mdb.customers.find_one({'id': ASSIGNED_ID})['package_id']
        assert cats and cats <= _pkg_cats(pid), cats

    def test_unassigned_customer_sees_all(self, unassigned_spare):
        r = requests.get(f"{BASE_URL}/api/me/waste-categories", headers=_hdr(SPARE_ID), timeout=60)
        assert r.status_code == 200
        assert len(r.json()) >= 5


class TestCreateGuards:
    def test_no_package_returns_400(self, unassigned_spare):
        r = requests.post(f"{BASE_URL}/api/me/service-requests", headers=_hdr(SPARE_ID), timeout=60,
                          json={'address': 'TEST_addr', 'priority': 'HIGH', 'package_id': unassigned_spare})
        assert r.status_code == 400
        assert 'Package assignment pending' in r.json().get('detail', '')

    def test_different_package_returns_400(self):
        mine = mdb.customers.find_one({'id': ASSIGNED_ID})['package_id']
        other = mdb.packages.find_one({'tenant_id': TID, 'id': {'$ne': mine}}, {'_id': 0, 'id': 1})['id']
        r = requests.post(f"{BASE_URL}/api/me/service-requests", headers=_hdr(ASSIGNED_ID), timeout=60,
                          json={'address': 'TEST_addr', 'priority': 'HIGH', 'package_id': other})
        assert r.status_code == 400
        assert 'assigned to your account' in r.json().get('detail', '')

    def test_assigned_package_creates_then_cancel(self):
        h = _hdr(SPARE_ID)
        pid = mdb.customers.find_one({'id': SPARE_ID})['package_id']
        r = requests.post(f"{BASE_URL}/api/me/service-requests", headers=h, timeout=60,
                          json={'address': 'TEST_addr iter360', 'priority': 'HIGH', 'package_id': pid,
                                'description': 'TEST_iter360'})
        assert r.status_code == 200, r.text
        sr = r.json()
        rid = sr.get('id') or (sr.get('request') or {}).get('id')
        assert rid
        try:
            doc = mdb.service_requests.find_one({'id': rid}, {'_id': 0})
            assert doc['package_id'] == pid and doc['customer_id'] == SPARE_ID
        finally:
            c = requests.post(f"{BASE_URL}/api/me/service-requests/{rid}/cancel", headers=h,
                              json={'reason': 'TEST cleanup'}, timeout=60)
            assert c.status_code == 200
