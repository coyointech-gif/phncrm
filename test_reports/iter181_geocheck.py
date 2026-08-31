import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import dotenv_values
env = dotenv_values('/app/backend/.env')

async def main():
    cli = AsyncIOMotorClient(env['MONGO_URL']); db = cli[env['DB_NAME']]
    tid = 'tenant_rescigo_default'
    rows = await db.customers.find({'tenant_id': tid, 'status': {'$ne': 'deleted'}},
        {'_id':0,'id':1,'latitude':1,'longitude':1,'last_location':1,'location':1,'lat':1,'lng':1}).to_list(5000)
    print('total', len(rows))
    def num(v):
        try:
            f = float(v); return f
        except Exception:
            return None
    has_lat = [r for r in rows if r.get('latitude') is not None]
    print('latitude key present:', len(has_lat))
    types = {}
    for r in has_lat:
        types[type(r['latitude']).__name__] = types.get(type(r['latitude']).__name__, 0) + 1
    print('latitude types:', types)
    plot = 0; zero = 0; nonum = 0; nolng = 0
    for r in rows:
        la = num(r.get('latitude')); lo = num(r.get('longitude'))
        if la is None or lo is None:
            if r.get('latitude') is not None: nonum += 1
            continue
        if abs(la) < 0.1 and abs(lo) < 0.1:
            zero += 1; continue
        plot += 1
    print('plottable via latitude/longitude:', plot, 'zero-sentinel:', zero, 'unparseable/missing-lng:', nonum)
    # sample of non plottable but has latitude
    samples = [r for r in rows if r.get('latitude') is not None and (num(r.get('longitude')) is None or (abs(num(r['latitude']) or 0)<0.1))][:5]
    for s in samples: print('sample', s)
    cli.close()

asyncio.run(main())
