from dotenv import load_dotenv; load_dotenv('/app/backend/.env')
import asyncio, sys, json, requests
sys.path.insert(0, '/app/backend')
from core import db
async def go():
    C = {}
    for f in ('/tmp/mdb_created_run1.json', '/tmp/mdb_created.json'):
        for k, v in json.load(open(f)).items():
            C.setdefault(k, set()).update(v)
    meds = list(C['medicines'])
    imp_med = await db.mdb_medicines.find({'name': {'$regex': '^TEST_(ImpMed|Med|Sug|Pend)[0-9A-F]{6}$'}}, {'_id': 0, 'id': 1, 'name': 1}).to_list(50)
    print('meds found by name', [m['name'] for m in imp_med]); meds = list(set(meds) | {m['id'] for m in imp_med})
    st = await db.mdb_pharmacy_stock.find({'medicine_id': {'$in': meds}}, {'_id': 0, 'id': 1}).to_list(100)
    sids = [s['id'] for s in st]
    print('stock', len(sids), (await db.mdb_stock_moves.delete_many({'medicine_id': {'$in': meds}})).deleted_count, (await db.mdb_pharmacy_stock.delete_many({'id': {'$in': sids}})).deleted_count)
    print('products', (await db.partner_products.delete_many({'mdb_medicine_id': {'$in': meds}})).deleted_count)
    print('orders', (await db.partner_orders.delete_many({'id': {'$in': list(C['orders'])}})).deleted_count)
    print('recalls', (await db.mdb_recalls.delete_many({'medicine_id': {'$in': meds}})).deleted_count)
    print('changes', (await db.mdb_change_requests.delete_many({'record_id': {'$in': meds}})).deleted_count)
    eq = await db.mdb_equipment.find({'name': {'$regex': '^TEST_Chair[0-9A-F]{6}$'}}, {'_id': 0, 'id': 1}).to_list(10)
    eqids = list(C['equipment'] | {e['id'] for e in eq})
    print('units', (await db.mdb_partner_equipment.delete_many({'model_id': {'$in': eqids}})).deleted_count, 'eq', (await db.mdb_equipment.delete_many({'id': {'$in': eqids}})).deleted_count)
    q = await db.mdb_qualifications.find({'name': {'$regex': '^TEST_Qual[0-9A-F]{6}$'}, 'source': 'import'}, {'_id': 0, 'id': 1}).to_list(10)
    tc = await db.mdb_therapeutic_categories.find({'name': 'TEST_UI_Category'}, {'_id': 0, 'id': 1}).to_list(5)
    other = [x['id'] for x in q + tc]
    await db.mdb_qualifications.delete_many({'id': {'$in': [x['id'] for x in q]}}); await db.mdb_therapeutic_categories.delete_many({'id': {'$in': [x['id'] for x in tc]}})
    ui = await db.mdb_imports.find({'filename': 'ui_spec.csv', 'uploaded_by': 'hello.reactdm@gmail.com'}, {'_id': 0, 'id': 1, 'status': 1}).to_list(5)
    print('ui import status', ui)
    imps = list(C['imports'] | {i['id'] for i in ui})
    print('imports', (await db.mdb_import_rows.delete_many({'import_id': {'$in': imps}})).deleted_count, (await db.mdb_imports.delete_many({'id': {'$in': imps}})).deleted_count)
    docs = list(C['docs'])
    print('docs', (await db.mdb_stakeholder_docs.delete_many({'id': {'$in': docs}})).deleted_count)
    allids = meds + eqids + other + sids + docs
    print('alerts', (await db.mdb_partner_alerts.delete_many({'ref_id': {'$in': allids}})).deleted_count)
    print('history', (await db.mdb_history.delete_many({'record_id': {'$in': meds + eqids + other}})).deleted_count)
    await db.mdb_medicines.delete_many({'id': {'$in': meds}})
    print('admin2', (await db.users.delete_one({'id': 'test-mdb-admin2'})).deleted_count)
    print('remaining TEST meds', await db.mdb_medicines.count_documents({'name': {'$regex': '^TEST_'}}), 'pending changes', await db.mdb_change_requests.count_documents({'status': 'pending'}))
asyncio.run(go())
