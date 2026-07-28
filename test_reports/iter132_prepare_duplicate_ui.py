"""Exercise duplicate-SR toast contract via the real frontend form and seeded API state."""
import json
import os
from datetime import datetime, timedelta, timezone

import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv('/app/backend/.env')
load_dotenv('/app/frontend/.env')
state=json.load(open('/app/test_reports/iter132_ui_state.json'))
base=os.environ['REACT_APP_BACKEND_URL'].rstrip('/')
headers={'Authorization':f"Bearer {state['admin_token']}"}
db=MongoClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
customer=state['customer']
package=db.packages.find_one({'id':customer['package_id']},{'_id':0})
future=(datetime.now(timezone.utc).date()+timedelta(days=33)).isoformat()
first={
 'customer_id':customer['id'],'service_category':'bulk_pickup',
 'service_category_type':'drop','waste_category':'D-BMW','preferred_date':future,
 'preferred_slot':'09:00-12:00','priority':'NORMAL','package_id':package['id'],
 'description':'TEST Iter132 UI duplicate baseline','override_date':False,
}
r=requests.post(f'{base}/api/service-requests',headers=headers,json=first,timeout=30)
r.raise_for_status()
data={'first_sr':r.json(),'future':future,'package':package}
open('/app/test_reports/iter132_duplicate_ui_state.json','w').write(json.dumps(data,indent=2,default=str))
print(data['first_sr']['request_no'],future,package['id'])
