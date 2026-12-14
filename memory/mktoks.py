from dotenv import load_dotenv; load_dotenv('/app/backend/.env')
import asyncio, sys
sys.path.insert(0, '/app/backend')
from core import db, create_access_token
from service_partners_routes import create_service_partner_token

KINDS = {"doc": "doctor", "ph": "pharmacy", "lab": "lab", "eq": "equipment_rental"}


async def go():
    u = await db.users.find_one({'role': 'superadmin', 'deleted_at': None, 'is_active': {'$ne': False}}, {'_id': 0})
    open('/root/sa_tok.txt', 'w').write(create_access_token(u['id'], u['email'], u['role'], u['tenant_id']))
    for short, sub in KINDS.items():
        p = await db.service_partners.find_one({'subcategory': sub, 'is_active': {'$ne': False}}, {'_id': 0})
        if not p:
            print('no partner for', sub)
            continue
        pu = await db.service_partner_users.find_one({'partner_id': p['id'], 'is_active': {'$ne': False}, 'role': {'$ne': 'op_desk'}}, {'_id': 0})
        if not pu:
            print('no user for', sub)
            continue
        open(f'/root/{short}_tok.txt', 'w').write(create_service_partner_token(pu['id'], p['id'], pu['email'], p['tenant_id']))
        print(short, p['name'], pu['email'])
    co = await db.users.find_one({'role': 'compliance_officer'}, {'_id': 0})
    if co:
        open('/root/co_tok.txt', 'w').write(create_access_token(co['id'], co['email'], co['role'], co['tenant_id']))
        print('co', co['email'])
asyncio.run(go())

from core import create_customer_token  # noqa: E402
open("/root/cust_tok.txt", "w").write(create_customer_token("8769131f-db26-4a8c-b8e3-564634ef5e17", "9019069059", "tenant_rescigo_default"))
