import asyncio, json
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import dotenv_values
env = dotenv_values('/app/backend/.env')

async def main():
    cli = AsyncIOMotorClient(env['MONGO_URL']); db = cli[env['DB_NAME']]
    tid = 'tenant_rescigo_default'
    out = {}
    for st in ['active','inactive','approved','pending_verification','rejected']:
        c = await db.customers.count_documents({'tenant_id': tid, 'status': st})
        d = await db.customers.find_one({'tenant_id': tid, 'status': st}, {'_id':0,'id':1,'name':1,'status':1,'package_id':1,'package_name':1})
        out[st] = {'count': c, 'sample': d}
    # customer with package_id and no package_name, resolvable
    pkgs = await db.packages.find({'tenant_id': tid}, {'_id':0,'id':1,'name':1}).to_list(20)
    known = [p['id'] for p in pkgs]
    d = await db.customers.find_one({'tenant_id': tid, 'package_id': {'$in': known}, 'package_name': {'$in': [None, '']}}, {'_id':0,'id':1,'name':1,'package_id':1,'package_name':1,'status':1})
    out['pkg_id_only'] = d
    out['packages'] = pkgs
    print(json.dumps(out, indent=1, default=str))
    cli.close()

asyncio.run(main())
