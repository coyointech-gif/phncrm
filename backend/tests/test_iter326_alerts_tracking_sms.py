# Iter 326: low-rating alerts, leaderboard, live tracking (road ETA), SMS gateway + private login codes
import os
import sys
import uuid
from datetime import datetime, timezone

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
CUST_ID = '8769131f-db26-4a8c-b8e3-564634ef5e17'  # manju nath (9019069059, has email)
STAFF_ID = 'TEST187-STAFF'  # phone 9100000187, no email
db = MongoClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]


def H(tok):
    return {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def ctx():
    su = db.users.find_one({'role': 'superadmin', 'tenant_id': TID})
    ad = db.users.find_one({'role': {'$in': ['admin', 'manager']}, 'tenant_id': TID, 'deleted_at': None, 'status': {'$ne': 'inactive'}})
    staff = db.field_staff.find_one({'id': STAFF_ID})
    now = datetime.now(timezone.utc).isoformat()
    sfx = uuid.uuid4().hex[:6]
    ids = {k: f"TEST_SR326_{k}_{sfx}" for k in ('one', 'two', 'four', 'open')}
    base = dict(tenant_id=TID, customer_id=CUST_ID, customer_name='manju nath s  a', assigned_staff_id=STAFF_ID,
                assigned_staff_name='TEST187 Staff', deleted_at=None, created_at=now)
    db.service_requests.insert_many([
        {**base, 'id': ids['one'], 'request_no': 'TEST-SR326-1', 'status': 'COMPLETED', 'completed_at': now},
        {**base, 'id': ids['two'], 'request_no': 'TEST-SR326-2', 'status': 'COMPLETED', 'completed_at': now},
        {**base, 'id': ids['four'], 'request_no': 'TEST-SR326-4', 'status': 'COMPLETED', 'completed_at': now},
        {**base, 'id': ids['open'], 'request_no': 'TEST-SR326-O', 'status': 'IN_PROGRESS', 'completed_at': None},
    ])
    task_id = f"TEST326-TASK-{sfx}"
    db.tasks.insert_one({'id': task_id, 'tenant_id': TID, 'customer_id': CUST_ID, 'customer_name': 'manju',
                         'latitude': 10.02, 'longitude': 76.31, 'status': 'in_progress',
                         'assigned_staff_id': STAFF_ID, 'navigation_started_at': now, 'created_at': now})
    out = dict(su=create_access_token(su['id'], su['email'], su['role'], TID),
               admin=create_access_token(ad['id'], ad['email'], ad['role'], TID),
               staff=create_staff_token(STAFF_ID, staff['phone'], TID, staff.get('device_id') or ''),
               staff_phone=staff['phone'],
               cust=create_customer_token(CUST_ID, '9019069059', TID), ids=ids, task_id=task_id, reviews=[])
    yield out
    rv_ids = [r['id'] for r in db.staff_reviews.find({'service_request_id': {'$in': list(ids.values())}}, {'id': 1})]
    db.notifications.delete_many({'review_id': {'$in': rv_ids}})
    db.staff_reviews.delete_many({'service_request_id': {'$in': list(ids.values())}})
    db.service_requests.delete_many({'id': {'$in': list(ids.values())}})
    db.tasks.delete_one({'id': task_id})
    db.sms_gateway.delete_many({'tenant_id': TID})


# --- Rating alerts ---
class TestRatingAlerts:
    def test_low_star_creates_notifications(self, ctx):
        for k, stars in (('one', 1), ('two', 2)):
            r = requests.post(f"{BASE_URL}/api/me/staff-reviews", headers=H(ctx['cust']),
                              json={"service_request_id": ctx['ids'][k], "stars": stars, "comment": "TEST_ late"})
            assert r.status_code == 200, r.text
            rid = r.json()['id']
            ctx['reviews'].append(rid)
            n = list(db.notifications.find({'review_id': rid}, {'_id': 0}))
            assert len(n) >= 1
            assert all(x['kind'] == 'low_staff_rating' and x['recipient_type'] == 'user'
                       and x['service_request_id'] == ctx['ids'][k] and x['read_at'] is None for x in n)

    def test_high_star_no_notification(self, ctx):
        r = requests.post(f"{BASE_URL}/api/me/staff-reviews", headers=H(ctx['cust']),
                          json={"service_request_id": ctx['ids']['four'], "stars": 4})
        assert r.status_code == 200, r.text
        assert db.notifications.count_documents({'review_id': r.json()['id']}) == 0

    def test_low_alerts_list_and_follow_up(self, ctx):
        r = requests.get(f"{BASE_URL}/api/staff-reviews/low-alerts", headers=H(ctx['admin']))
        assert r.status_code == 200, r.text
        ids = [a['id'] for a in r.json()['alerts']]
        assert all(x in ids for x in ctx['reviews'])
        assert all(a['stars'] <= 2 for a in r.json()['alerts'])
        rid = ctx['reviews'][0]
        f = requests.post(f"{BASE_URL}/api/staff-reviews/{rid}/follow-up", headers=H(ctx['admin']),
                          json={"note": "TEST_ called customer"})
        assert f.status_code == 200 and f.json()['ok'] is True
        ids2 = [a['id'] for a in requests.get(f"{BASE_URL}/api/staff-reviews/low-alerts",
                                             headers=H(ctx['admin'])).json()['alerts']]
        assert rid not in ids2 and ctx['reviews'][1] in ids2
        assert db.notifications.count_documents({'review_id': rid, 'read_at': None}) == 0
        doc = db.staff_reviews.find_one({'id': rid})
        assert doc['follow_up_note'] == 'TEST_ called customer' and doc['followed_up_at']
        inc = requests.get(f"{BASE_URL}/api/staff-reviews/low-alerts", params={"include_done": "true"},
                           headers=H(ctx['admin'])).json()['alerts']
        assert rid in [a['id'] for a in inc]

    def test_follow_up_unknown_404(self, ctx):
        r = requests.post(f"{BASE_URL}/api/staff-reviews/nope-xyz/follow-up", headers=H(ctx['admin']), json={})
        assert r.status_code == 404

    def test_low_alerts_role_guard(self, ctx):
        assert requests.get(f"{BASE_URL}/api/staff-reviews/low-alerts", headers=H(ctx['cust'])).status_code in (401, 403)
        assert requests.get(f"{BASE_URL}/api/staff-reviews/low-alerts", headers=H(ctx['staff'])).status_code in (401, 403)
        assert requests.get(f"{BASE_URL}/api/staff-reviews/low-alerts").status_code in (401, 403)

    def test_skip_requires_completed(self, ctx):
        r = requests.post(f"{BASE_URL}/api/me/staff-reviews/{ctx['ids']['open']}/skip", headers=H(ctx['cust']))
        assert r.status_code == 404


# --- Leaderboard ---
class TestLeaderboard:
    def test_current_month(self, ctx):
        r = requests.get(f"{BASE_URL}/api/staff-app/rating-leaderboard", headers=H(ctx['staff']))
        assert r.status_code == 200, r.text
        d = r.json()
        assert d['month'] == datetime.now(timezone.utc).strftime('%Y-%m')
        assert d['total_staff'] >= 1 and d['me'] and d['me']['is_me'] is True
        assert d['me']['count'] >= 3
        assert all(set(x) == {'rank', 'name', 'avg', 'count', 'is_me'} for x in d['top'])
        assert 'staff_id' not in r.text and STAFF_ID not in r.text
        assert [x['rank'] for x in d['top']] == list(range(1, len(d['top']) + 1))

    def test_past_month_empty(self, ctx):
        r = requests.get(f"{BASE_URL}/api/staff-app/rating-leaderboard", params={"month": "2020-01"}, headers=H(ctx['staff']))
        assert r.status_code == 200 and r.json()['top'] == [] and r.json()['me'] is None

    @pytest.mark.parametrize("m", ["2026-13", "abc", "2026"])
    def test_invalid_month(self, ctx, m):
        r = requests.get(f"{BASE_URL}/api/staff-app/rating-leaderboard", params={"month": m}, headers=H(ctx['staff']))
        assert r.status_code == 400, r.text

    def test_guard(self, ctx):
        assert requests.get(f"{BASE_URL}/api/staff-app/rating-leaderboard", headers=H(ctx['cust'])).status_code == 401


# --- Live tracking ---
class TestTracking:
    def test_tracking_road_route(self, ctx):
        r = requests.get(f"{BASE_URL}/api/me/tasks/{ctx['task_id']}/tracking", headers=H(ctx['cust']), timeout=40)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d['staff_location']['latitude'] and d['customer_location'] == {"latitude": 10.02, "longitude": 76.31}
        assert d['eta_source'] in ('osrm', 'google', 'straight_line')
        assert d['eta_minutes'] >= 1 and d['distance_km'] > 0
        if d['eta_source'] != 'straight_line':
            assert isinstance(d['route_path'], list) and len(d['route_path']) > 5
            assert all(len(p) == 2 for p in d['route_path'])
        print("eta_source", d['eta_source'], d['eta_minutes'], d['distance_km'])

    def test_tracking_hidden_without_navigation(self, ctx):
        db.tasks.update_one({'id': ctx['task_id']}, {'$set': {'navigation_started_at': None}})
        try:
            d = requests.get(f"{BASE_URL}/api/me/tasks/{ctx['task_id']}/tracking", headers=H(ctx['cust']), timeout=40).json()
            assert d['staff_location'] is None and 'route_path' not in d
        finally:
            db.tasks.update_one({'id': ctx['task_id']}, {'$set': {'navigation_started_at': datetime.now(timezone.utc).isoformat()}})


# --- SMS gateway + login codes (ordered) ---
class TestSmsGateway:
    def test_default_staff_otp_shows_dev_code(self, ctx):
        db.sms_gateway.delete_many({'tenant_id': TID})
        r = requests.post(f"{BASE_URL}/api/public/staff/login/otp", json={"phone": ctx['staff_phone']})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d['sent'] is True and d['sent_via'] == [] and d['masked_phone'].endswith('0187')
        otp = db.otps.find_one({'tenant_id': TID, 'phone': ctx['staff_phone']})['otp']
        assert d.get('dev_otp') == otp
        v = requests.post(f"{BASE_URL}/api/public/staff/login/verify", json={"phone": ctx['staff_phone'], "otp": otp})
        assert v.status_code == 200 and v.json()['token']

    def test_admin_denied(self, ctx):
        assert requests.get(f"{BASE_URL}/api/admin/sms-gateway", headers=H(ctx['admin'])).status_code == 403
        assert requests.put(f"{BASE_URL}/api/admin/sms-gateway", headers=H(ctx['admin']), json={}).status_code == 403
        assert requests.get(f"{BASE_URL}/api/admin/sms-gateway/logs", headers=H(ctx['admin'])).status_code == 403

    def test_get_empty(self, ctx):
        r = requests.get(f"{BASE_URL}/api/admin/sms-gateway", headers=H(ctx['su']))
        assert r.status_code == 200, r.text
        d = r.json()
        assert d['enabled'] is False and d['show_code_when_undelivered'] is True
        assert set(d['providers']) == {'msg91', 'fast2sms', 'twilio'}

    def test_enable_incomplete_400(self, ctx):
        r = requests.put(f"{BASE_URL}/api/admin/sms-gateway", headers=H(ctx['su']),
                         json={"provider": "fast2sms", "enabled": True, "sender_id": "TESTSN"})
        assert r.status_code == 400 and 'Fill in every field' in r.json()['detail']

    def test_unknown_provider_400(self, ctx):
        r = requests.put(f"{BASE_URL}/api/admin/sms-gateway", headers=H(ctx['su']), json={"provider": "foo"})
        assert r.status_code == 400

    def test_save_secret_not_returned_and_enable(self, ctx):
        secret = "TESTFAKEKEY_abcd9876"
        r = requests.put(f"{BASE_URL}/api/admin/sms-gateway", headers=H(ctx['su']),
                         json={"provider": "fast2sms", "secret": secret, "sender_id": "TESTSN", "message_id": "12345"})
        assert r.status_code == 200, r.text
        assert secret not in r.text
        p = r.json()['providers']['fast2sms']
        assert p['secret_set'] is True and p['secret_hint'] == '••••9876' and p['sender_id'] == 'TESTSN'
        assert secret not in requests.get(f"{BASE_URL}/api/admin/sms-gateway", headers=H(ctx['su'])).text
        r = requests.put(f"{BASE_URL}/api/admin/sms-gateway", headers=H(ctx['su']), json={"enabled": True})
        assert r.status_code == 200, r.text
        assert r.json()['enabled'] is True and r.json()['show_code_when_undelivered'] is False

    def test_send_test_fake_key(self, ctx):
        r = requests.post(f"{BASE_URL}/api/admin/sms-gateway/test", headers=H(ctx['su']),
                          json={"phone": "9100000326"}, timeout=40)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d['ok'] is False and d['message'].startswith('Fast2SMS')
        print("provider msg:", d['message'])
        assert requests.get(f"{BASE_URL}/api/admin/sms-gateway", headers=H(ctx['su'])).json()['last_test']['ok'] is False

    def test_staff_otp_no_dev_code_when_hidden(self, ctx):
        r = requests.post(f"{BASE_URL}/api/public/staff/login/otp", json={"phone": ctx['staff_phone']}, timeout=40)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d['sent_via'] == [] and 'dev_otp' not in d
        otp = db.otps.find_one({'tenant_id': TID, 'phone': ctx['staff_phone']})['otp']
        v = requests.post(f"{BASE_URL}/api/public/staff/login/verify", json={"phone": ctx['staff_phone'], "otp": otp})
        assert v.status_code == 200

    def test_ambulance_and_chat_no_dev_code(self, ctx):
        r = requests.post(f"{BASE_URL}/api/ambulance/public/register/otp", json={"phone": "9100000326"}, timeout=40)
        print("ambulance", r.status_code, r.text[:200])
        assert r.status_code == 200, r.text
        assert 'dev_otp' not in r.json() and r.json()['sent_via'] == []
        c = requests.post(f"{BASE_URL}/api/public/chat/otp/send", json={"phone": "9100000327"}, timeout=40)
        assert c.status_code == 200, c.text
        assert 'dev_otp' not in c.json() and c.json()['masked_phone'].endswith('0327')

    def test_logs(self, ctx):
        r = requests.get(f"{BASE_URL}/api/admin/sms-gateway/logs", headers=H(ctx['su']))
        assert r.status_code == 200
        logs = r.json()['logs']
        assert logs and any(l['provider'] == 'fast2sms' and l['error'] for l in logs)
        assert all('0187' not in l['phone'] or l['phone'].startswith('••') for l in logs)

    def test_customer_otp_via_email(self, ctx):
        r = requests.post(f"{BASE_URL}/api/public/customer/login/otp", json={"phone": "9019069059"}, timeout=40)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d['sent_via'] == ['email'] and 'dev_otp' not in d
        otp = db.otps.find_one({'tenant_id': TID, 'phone': '9019069059'})['otp']
        v = requests.post(f"{BASE_URL}/api/public/customer/login/verify", json={"phone": "9019069059", "otp": otp})
        assert v.status_code == 200, v.text

    def test_disable_and_cleanup(self, ctx):
        r = requests.put(f"{BASE_URL}/api/admin/sms-gateway", headers=H(ctx['su']), json={"enabled": False})
        assert r.status_code == 200 and r.json()['enabled'] is False
        db.sms_gateway.delete_many({'tenant_id': TID})
