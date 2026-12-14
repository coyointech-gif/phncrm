from dotenv import load_dotenv; load_dotenv('/app/backend/.env')
import asyncio, sys, json
sys.path.insert(0, '/app/backend')
from core import db
B = json.load(open('/root/vikram_sched_backup.json'))


async def go():
    pid = 'b7f321c1-3c1d-4c91-a21f-7b8e85292b6a'
    await db.doctor_schedules.update_one({"partner_id": pid}, {"$set": {"windows": B["windows"]}, "$unset": {"breaks": "", "leaves": "", "blocks": "", "settings": "", "availability": ""}})
    await db.doctor_profiles.update_one({"partner_id": pid}, {"$set": {"consult_duration_min": 30}})
    s = await db.doctor_schedules.find_one({"partner_id": pid}, {"_id": 0})
    print("restored windows", len(s["windows"]), {k: s.get(k) for k in ("breaks", "leaves", "blocks", "settings")})
asyncio.run(go())
