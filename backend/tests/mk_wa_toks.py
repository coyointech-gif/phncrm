# Regenerates WA test tokens: /root/wa_superadmin.tok and /root/wa_office_staff.tok
from dotenv import load_dotenv; load_dotenv('/app/backend/.env')
import asyncio, sys
sys.path.insert(0, '/app/backend')
from core import db, create_access_token


async def go():
    for role, path in (("superadmin", "/root/wa_superadmin.tok"), ("office_staff", "/root/wa_office_staff.tok")):
        q = {'role': role, 'deleted_at': None, 'is_active': {'$ne': False}}
        if role == "office_staff":
            q.update(role="manager", email="manager@rescigo.health")  # office_staff account is deleted in DB
        u = await db.users.find_one(q, {'_id': 0}) or await db.users.find_one({'role': role}, {'_id': 0})
        open(path, 'w').write(create_access_token(u['id'], u['email'], u['role'], u['tenant_id']))
        print(role, u['email'])
asyncio.run(go())
