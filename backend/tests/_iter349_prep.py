from dotenv import load_dotenv; load_dotenv('/app/backend/.env')
import asyncio, sys, json
sys.path.insert(0, '/app/backend')
from core import db
from service_partners_routes import create_service_partner_token


async def go():
    doc = await db.service_partners.find_one({'name': 'Dr. Vikram Iyer'}, {'_id': 0, 'id': 1, 'tenant_id': 1})
    print('doc', doc)
    s = await db.doctor_schedules.find_one({'partner_id': doc['id']}, {'_id': 0})
    json.dump(s, open('/root/vikram_sched_backup.json', 'w'), default=str)
    print('windows', len(s.get('windows', [])), 'breaks', s.get('breaks'), 'leaves', s.get('leaves'), 'blocks', s.get('blocks'), 'settings', s.get('settings'), 'avail', s.get('availability'))
    op = await db.service_partner_users.find_one({'role': 'op_desk', 'is_active': {'$ne': False}}, {'_id': 0})
    if op:
        p = await db.service_partners.find_one({'id': op['partner_id']}, {'_id': 0, 'tenant_id': 1, 'name': 1})
        open('/root/op_tok.txt', 'w').write(create_service_partner_token(op['id'], op['partner_id'], op['email'], p['tenant_id']))
        print('op', op['email'], p['name'], op['partner_id'] == doc['id'])
    b = await db.health_bookings.find_one({'id': 'bc24bdfa-a8b8-4bf2-b78d-b52476207c10'}, {'_id': 0})
    print('booking', b and {k: b.get(k) for k in ('status', 'customer_id', 'customer_phone', 'no')}, b and {k: (b['details'] or {}).get(k) for k in ('erx_id', 'patient_name', 'mode', 'slot_date')})
    c = await db.customers.find_one({'id': '8769131f-db26-4a8c-b8e3-564634ef5e17'}, {'_id': 0, 'phone': 1, 'mr_no': 1, 'name': 1})
    print('cust', c)
    c2 = await db.customers.find_one({'phone': {'$regex': '9000000003$'}}, {'_id': 0, 'id': 1, 'phone': 1, 'mr_no': 1, 'name': 1})
    print('9000000003', c2)
    n = await db.e_prescriptions.count_documents({'customer_id': (c2 or {}).get('id')})
    print('erx for it', n)
    # unfinalised bookings of vikram
    rows = await db.health_bookings.find({'partner_id': doc['id'], 'type': 'doctor', 'details.erx_id': None}, {'_id': 0, 'id': 1, 'customer_id': 1, 'customer_phone': 1, 'status': 1, 'details.slot_date': 1}).to_list(10)
    for r in rows:
        print('unfin', r)
    print('fu cash', await db.care_followups.find_one({'patient_name': 'Cash Test'}, {'_id': 0, 'due_date': 1, 'status': 1}))
asyncio.run(go())
