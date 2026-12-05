from dotenv import load_dotenv; load_dotenv('/app/backend/.env')
import asyncio, sys
sys.path.insert(0, '/app/backend')
from core import db, create_access_token
async def go():
    u = await db.users.find_one({'role': 'superadmin', 'deleted_at': None, 'is_active': {'$ne': False}}, {'_id': 0})
    open('/app/memory/.tok', 'w').write(create_access_token(u['id'], u['email'], u['role'], u['tenant_id']))
asyncio.run(go())
