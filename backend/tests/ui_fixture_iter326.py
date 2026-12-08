# Iter 326 UI fixture: low-rating reviews (direct insert, no emails), live tracking task for manju, tokens
# usage: python ui_fixture_iter326.py setup|teardown
import json
import os
import sys
from datetime import datetime, timezone

from dotenv import load_dotenv
load_dotenv('/app/backend/.env')
sys.path.insert(0, '/app/backend')
from pymongo import MongoClient  # noqa: E402
from core import create_access_token, create_staff_token, create_customer_token  # noqa: E402

db = MongoClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
TID = 'tenant_rescigo_default'
STAFF = 'TEST187-STAFF'
CUST = '8769131f-db26-4a8c-b8e3-564634ef5e17'
OUT = '/tmp/iter326_fixture.json'


def setup():
    now = datetime.now(timezone.utc).isoformat()
    srs = ['TEST326UI-SR-1', 'TEST326UI-SR-2', 'TEST326UI-SR-TRACK']
    base = dict(tenant_id=TID, customer_id=CUST, customer_name='manju nath s  a', assigned_staff_id=STAFF,
                assigned_staff_name='TEST187 Staff', deleted_at=None, created_at=now)
    db.service_requests.insert_many([
        {**base, 'id': srs[0], 'request_no': 'TEST-SR326-UI1', 'status': 'COMPLETED', 'completed_at': now},
        {**base, 'id': srs[1], 'request_no': 'TEST-SR326-UI2', 'status': 'COMPLETED', 'completed_at': now},
        {**base, 'id': srs[2], 'request_no': 'TEST-SR326-UI3', 'status': 'IN_PROGRESS', 'task_id': 'TEST326UI-TASK',
         'completed_at': None},
    ])
    rv = ['TEST326UI-RV-1', 'TEST326UI-RV-2']
    db.staff_reviews.insert_many([
        {'id': rv[0], 'tenant_id': TID, 'customer_id': CUST, 'customer_name': 'manju nath s  a', 'service_request_id': srs[0],
         'request_no': 'TEST-SR326-UI1', 'staff_id': STAFF, 'staff_name': 'TEST187 Staff', 'stars': 1,
         'comment': 'TEST_ very late', 'created_at': now},
        {'id': rv[1], 'tenant_id': TID, 'customer_id': CUST, 'customer_name': 'manju nath s  a', 'service_request_id': srs[1],
         'request_no': 'TEST-SR326-UI2', 'staff_id': STAFF, 'staff_name': 'TEST187 Staff', 'stars': 2,
         'comment': None, 'created_at': now}])
    db.tasks.insert_one({'id': 'TEST326UI-TASK', 'tenant_id': TID, 'customer_id': CUST, 'customer_name': 'manju',
                         'service_request_id': srs[2], 'latitude': 10.02, 'longitude': 76.31, 'status': 'in_progress',
                         'assigned_staff_id': STAFF, 'navigation_started_at': now, 'created_at': now})
    su = db.users.find_one({'role': 'superadmin', 'tenant_id': TID})
    mg = db.users.find_one({'email': 'manager@rescigo.health'})
    s = db.field_staff.find_one({'id': STAFF})
    c = db.customers.find_one({'id': CUST}, {'_id': 0, 'id': 1, 'name': 1, 'phone': 1, 'email': 1, 'tenant_id': 1})
    strip = lambda u: {k: u.get(k) for k in ('id', 'email', 'name', 'role', 'tenant_id')}  # noqa: E731
    json.dump({'srs': srs, 'rv': rv, 'task': 'TEST326UI-TASK',
               'su': create_access_token(su['id'], su['email'], su['role'], TID), 'su_user': strip(su),
               'mg': create_access_token(mg['id'], mg['email'], mg['role'], TID), 'mg_user': strip(mg),
               'staff': create_staff_token(STAFF, s['phone'], TID, s.get('device_id') or ''),
               'staff_user': {'id': STAFF, 'name': s['name'], 'phone': s['phone'], 'role': s.get('role'), 'status': 'active'},
               'cust': create_customer_token(CUST, '9019069059', TID), 'cust_user': c}, open(OUT, 'w'))
    print('setup ok')


def teardown():
    f = json.load(open(OUT))
    db.notifications.delete_many({'review_id': {'$in': f['rv']}})
    db.staff_reviews.delete_many({'id': {'$in': f['rv']}})
    db.service_requests.delete_many({'id': {'$in': f['srs']}})
    db.tasks.delete_one({'id': f['task']})
    db.sms_gateway.delete_many({'tenant_id': TID})
    print('teardown ok')


if __name__ == '__main__':
    setup() if sys.argv[1] == 'setup' else teardown()
