# Mints temp admin (2nd approver) + customer tokens for test_mdb_master_database.py; run mdb_cleanup_test_data.py after (deletes TEST_ data by ids/strict names + temp admin)
from dotenv import load_dotenv; load_dotenv('/app/backend/.env')
import asyncio, sys, json
sys.path.insert(0, '/app/backend')
from core import db, create_access_token, create_customer_token, new_id, now_iso
async def go():
    sa = await db.users.find_one({'role': 'superadmin', 'deleted_at': None, 'is_active': {'$ne': False}}, {'_id': 0})
    uid = 'test-mdb-admin2'
    await db.users.update_one({'id': uid}, {'$set': {'id': uid, 'email': 'TEST_mdb_admin2@example.com', 'name': 'TEST Admin2', 'role': 'admin', 'tenant_id': sa['tenant_id'], 'is_active': True, 'deleted_at': None, 'created_at': now_iso()}}, upsert=True)
    open('/root/ad_tok.txt','w').write(create_access_token(uid, 'TEST_mdb_admin2@example.com', 'admin', sa['tenant_id']))
    c = await db.customers.find_one({'tenant_id': sa['tenant_id'], 'name': {'$regex': '^TEST'}}, {'_id': 0}) or await db.customers.find_one({'tenant_id': sa['tenant_id']}, {'_id': 0})
    print('cust', c.get('id'), c.get('name'), c.get('phone'))
    open('/root/cu_tok.txt','w').write(create_customer_token(c['id'], c.get('phone') or '', sa['tenant_id']))
    ph = await db.service_partners.find_one({'subcategory': 'pharmacy', 'is_active': {'$ne': False}}, {'_id': 0, 'id': 1, 'name': 1})
    med = await db.mdb_medicines.find_one({'name': 'Dolo 650'}, {'_id': 0, 'id': 1, 'status': 1, 'schedule': 1})
    print(ph, med, await db.mdb_pharmacy_stock.count_documents({'partner_id': ph['id']}), await db.mdb_change_requests.count_documents({'status': 'pending'}))
    print(await db.mdb_stakeholders.count_documents({}), await db.service_partners.count_documents({}))
asyncio.run(go())
