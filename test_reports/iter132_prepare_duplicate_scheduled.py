"""Prepare scheduled-date, different-package duplicate state for the real SR form."""
import json, os
from datetime import datetime, timedelta, timezone
import requests
from dotenv import load_dotenv
from pymongo import MongoClient
load_dotenv('/app/backend/.env'); load_dotenv('/app/frontend/.env')
state=json.load(open('/app/test_reports/iter132_ui_state.json'))
db=MongoClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
pkg_a=db.packages.find_one({'id':f"{state['prefix']}_home_package"},{'_id':0})
pkg_b={**pkg_a,'id':f"{state['prefix']}_home_package_b",'name':'TEST Iter132 Home Package B','price':222.0}
db.packages.insert_one(pkg_b.copy())
tomorrow=datetime.now(timezone.utc).date()+timedelta(days=1)
day=tomorrow.strftime('%A').lower()
schedule={'id':f"{state['prefix']}_schedule",'tenant_id':os.environ['DEFAULT_TENANT_ID'],'name':'TEST Iter132 UI Schedule','zone_id':state['customer']['zone_id'],'days':[day],'status':'active','created_at':datetime.now(timezone.utc).isoformat()}
db.collection_schedules.insert_one(schedule)
payload={'customer_id':state['customer']['id'],'service_category':'bulk_pickup','service_category_type':'home_service','waste_category':'D-BMW','preferred_date':tomorrow.isoformat(),'preferred_slot':'09:00-12:00','priority':'NORMAL','package_id':pkg_a['id'],'description':'TEST Iter132 scheduled duplicate baseline','override_date':False}
h={'Authorization':f"Bearer {state['admin_token']}"}
r=requests.post(f"{os.environ['REACT_APP_BACKEND_URL'].rstrip('/')}/api/service-requests",headers=h,json=payload,timeout=30);r.raise_for_status()
out={'package':pkg_b,'future':tomorrow.isoformat(),'first_sr':r.json(),'schedule':schedule}
open('/app/test_reports/iter132_duplicate_ui_state.json','w').write(json.dumps(out,indent=2,default=str))
print(r.json()['request_no'],pkg_b['id'],tomorrow.isoformat())
