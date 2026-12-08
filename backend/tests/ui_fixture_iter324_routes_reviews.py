# Iter 324 UI fixture: TEST customers/tasks/challans for TEST187-STAFF + completed SR for manju (review prompt)
# usage: python ui_fixture_iter324_routes_reviews.py setup|teardown
import json
import os
import sys
from datetime import datetime, timezone, timedelta

from dotenv import load_dotenv
load_dotenv('/app/backend/.env')
sys.path.insert(0, '/app/backend')
from pymongo import MongoClient  # noqa: E402
from core import create_access_token, create_staff_token, create_customer_token  # noqa: E402

db = MongoClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
TID = 'tenant_rescigo_default'
STAFF = 'TEST187-STAFF'
CUST = '8769131f-db26-4a8c-b8e3-564634ef5e17'
OUT = '/tmp/iter324_fixture.json'
# deliberately zig-zag order (far, near, far, near)
PTS = [(10.05, 76.33), (9.975, 76.285), (10.02, 76.31), (9.99, 76.295), (10.035, 76.32)]


def setup():
    now = datetime.now(timezone.utc)
    d_utc = now.strftime('%Y-%m-%d')
    d_ist = (now + timedelta(hours=5, minutes=30)).strftime('%Y-%m-%d')
    cust_ids, task_ids, ch_ids = [], [], []
    for i, (la, ln) in enumerate(PTS):
        cid = f'TEST324-CUST-{i}'
        cust_ids.append(cid)
        db.customers.insert_one({'id': cid, 'tenant_id': TID, 'name': f'TEST_324 Cust {i}', 'phone': f'91003240{i}0',
                                 'status': 'active', 'latitude': la, 'longitude': ln, 'address': f'TEST addr {i}',
                                 'created_at': now.isoformat()})
        tid_ = f'TEST324-TASK-{i}'
        task_ids.append(tid_)
        db.tasks.insert_one({'id': tid_, 'tenant_id': TID, 'customer_id': cid, 'customer_name': f'TEST_324 Cust {i}',
                             'latitude': la, 'longitude': ln, 'date': d_utc, 'status': 'pending',
                             'assigned_staff_id': STAFF, 'sequence': i, 'sr_detached_at': None,
                             'created_at': now.isoformat(), 'updated_at': now.isoformat()})
        chid = f'TEST324-CH-{i}'
        ch_ids.append(chid)
        db.delivery_challans.insert_one({'id': chid, 'tenant_id': TID, 'challan_no': f'TESTCH324{i}', 'customer_id': cid,
                                         'customer_name': f'TEST_324 Cust {i}', 'assigned_staff_id': STAFF,
                                         'status': 'assigned', 'delivery_date': d_ist, 'bag_count': 1, 'count': 1,
                                         'created_at': now.isoformat()})
    sr_id = 'TEST324-SR-REVIEW'
    db.service_requests.insert_one({'id': sr_id, 'tenant_id': TID, 'customer_id': CUST, 'customer_name': 'manju nath s  a',
                                    'request_no': 'TEST-SR324-UI', 'status': 'COMPLETED', 'completed_at': now.isoformat(),
                                    'assigned_staff_id': STAFF, 'assigned_staff_name': 'TEST187 Staff', 'deleted_at': None,
                                    'scheduled_date': d_ist, 'created_at': now.isoformat()})
    u = db.users.find_one({'role': 'superadmin', 'deleted_at': None, 'is_active': {'$ne': False}})
    s = db.field_staff.find_one({'id': STAFF})
    json.dump({'cust_ids': cust_ids, 'task_ids': task_ids, 'ch_ids': ch_ids, 'sr_id': sr_id,
               'admin': create_access_token(u['id'], u['email'], u['role'], u['tenant_id']),
               'staff': create_staff_token(STAFF, s['phone'], TID, s.get('device_id') or ''),
               'cust': create_customer_token(CUST, '9019069059', TID)}, open(OUT, 'w'))
    print('setup ok', d_utc, d_ist)


def teardown():
    f = json.load(open(OUT))
    print(db.staff_reviews.delete_many({'service_request_id': f['sr_id']}).deleted_count, 'reviews')
    db.service_requests.delete_one({'id': f['sr_id']})
    db.tasks.delete_many({'id': {'$in': f['task_ids']}})
    db.delivery_challans.delete_many({'id': {'$in': f['ch_ids']}})
    db.customers.delete_many({'id': {'$in': f['cust_ids']}})
    print('teardown ok')


if __name__ == '__main__':
    setup() if sys.argv[1] == 'setup' else teardown()
