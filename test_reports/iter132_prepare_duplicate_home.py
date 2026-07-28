"""Add a home-service package and baseline SR for frontend duplicate-toast testing."""
import json, os, uuid
from datetime import datetime, timedelta, timezone
import requests
from dotenv import load_dotenv
from pymongo import MongoClient
load_dotenv('/app/backend/.env'); load_dotenv('/app/frontend/.env')
state=json.load(open('/app/test_reports/iter132_ui_state.json'))
db=MongoClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
source=db.packages.find_one({'id':state['customer']['package_id']},{'_id':0})
pkg={**source,'id':f"{state['prefix']}_home_package",'name':'TEST Iter132 Home Package','service_category_type':'home_service'}
db.packages.insert_one(pkg.copy())
future=(datetime.now(timezone.utc).date()+timedelta(days=34)).isoformat()
payload={'customer_id':state['customer']['id'],'service_category':'bulk_pickup','service_category_type':'home_service','waste_category':'D-BMW','preferred_date':future,'preferred_slot':'09:00-12:00','priority':'NORMAL','package_id':pkg['id'],'description':'TEST Iter132 duplicate UI baseline','override_date':False}
h={'Authorization':f"Bearer {state['admin_token']}"}
r=requests.post(f"{os.environ['REACT_APP_BACKEND_URL'].rstrip('/')}/api/service-requests",headers=h,json=payload,timeout=30);r.raise_for_status()
out={'package':pkg,'future':future,'first_sr':r.json()}
open('/app/test_reports/iter132_duplicate_ui_state.json','w').write(json.dumps(out,indent=2,default=str))
print(r.json()['request_no'],pkg['id'],future)
