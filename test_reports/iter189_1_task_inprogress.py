"""Iter189.1: flip TEST187-TASK to in_progress (no GPS/duty needed) so the
assigned-bag rows + per-bag 'Enter kg' buttons render. Also ensures an active
workforce session so /collect etc. don't 403.
Usage: python iter189_1_task_inprogress.py [start|reset]
"""
import asyncio
import sys
from datetime import datetime, timezone

from dotenv import dotenv_values
from motor.motor_asyncio import AsyncIOMotorClient

be = dotenv_values("/app/backend/.env")
TID = "tenant_rescigo_default"
TASK = "TEST187-TASK"
STAFF = "TEST187-STAFF"


async def main(mode):
    mc = AsyncIOMotorClient(be["MONGO_URL"])
    db = mc[be["DB_NAME"]]
    now = datetime.now(timezone.utc).isoformat()
    if mode == "reset":
        await db.tasks.update_one({"id": TASK}, {"$set": {"status": "pending"},
                                                "$unset": {"start_time": "", "started_at": ""}})
        await db.workforce_sessions.delete_many({"id": "TEST1891-WS"})
        print("reset")
        mc.close()
        return
    await db.tasks.update_one({"id": TASK}, {"$set": {
        "status": "in_progress", "start_time": now, "started_at": now,
        "end_time": None,
    }})
    await db.workforce_sessions.replace_one({"id": "TEST1891-WS"}, {
        "id": "TEST1891-WS", "tenant_id": TID, "staff_id": STAFF,
        "status": "ON_DUTY", "date": now[:10], "check_in_at": now,
    }, upsert=True)
    print("task in_progress + ON_DUTY session")
    mc.close()


asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "start"))
