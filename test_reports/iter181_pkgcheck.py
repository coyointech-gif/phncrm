import asyncio, os
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import dotenv_values
env = dotenv_values('/app/backend/.env')

async def main():
    cli = AsyncIOMotorClient(env['MONGO_URL'])
    db = cli[env['DB_NAME']]
    tid = 'tenant_rescigo_default'
    cur = db.customers.find({'tenant_id': tid, 'package_id': {'$nin': [None, '']}},
                            {'_id':0,'id':1,'package_id':1,'package_name':1})
    rows = await cur.to_list(5000)
    pkg_ids = {r['package_id'] for r in rows}
    pkgs = await db.packages.find({'id': {'$in': list(pkg_ids)}}, {'_id':0,'id':1,'name':1,'tenant_id':1}).to_list(1000)
    known = {p['id'] for p in pkgs}
    print('customers with package_id:', len(rows))
    print('distinct package_ids:', len(pkg_ids), 'resolvable in db.packages (any tenant):', len(known))
    unresolved = pkg_ids - known
    print('unresolved package_ids:', len(unresolved), list(unresolved)[:5])
    bad = [r for r in rows if r['package_id'] in unresolved]
    print('affected customers:', len(bad))
    tenants = {p.get('tenant_id') for p in pkgs}
    print('package tenants:', tenants)
    allp = await db.packages.count_documents({})
    print('total packages:', allp, 'tenant pkgs:', await db.packages.count_documents({'tenant_id': tid}))
    # sample: does the unresolved id exist under some other collection?
    for pid in list(unresolved)[:3]:
        print(pid, 'in service_packages?', await db.service_packages.count_documents({'id': pid}) if 'service_packages' in await db.list_collection_names() else 'n/a')
    cli.close()

asyncio.run(main())
