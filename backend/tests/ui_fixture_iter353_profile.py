"""Iter353: null/restore Dr. Vikram legacy profile fields. Usage: null | restore"""
import asyncio, json, os, sys
from dotenv import load_dotenv
load_dotenv('/app/backend/.env')
from motor.motor_asyncio import AsyncIOMotorClient
PID = 'b7f321c1-3c1d-4c91-a21f-7b8e85292b6a'
F = ["qualifications", "languages", "secondary_specialties", "socials", "socials_visible", "licence"]
SNAP = '/root/iter353_profile_snap.json'


async def main():
    db = AsyncIOMotorClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
    if sys.argv[1] == 'null':
        d = await db.doctor_profiles.find_one({"partner_id": PID}, {"_id": 0, **{f: 1 for f in F}})
        if not os.path.exists(SNAP):
            json.dump(d, open(SNAP, 'w'))
        await db.doctor_profiles.update_one({"partner_id": PID}, {"$set": {f: None for f in F}})
        print("nulled", list(d))
    else:
        d = json.load(open(SNAP))
        st = {f: d[f] for f in F if f in d}
        un = {f: "" for f in F if f not in d}
        await db.doctor_profiles.update_one({"partner_id": PID}, {"$set": st, **({"$unset": un} if un else {})})
        os.remove(SNAP)
        print("restored", st)
asyncio.run(main())
