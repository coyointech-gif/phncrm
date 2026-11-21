"""Office staff daily briefing popup: work summary on login + 5 PM update with day summary."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, get_current_user, audit, new_id, now_iso

router = APIRouter(tags=["office-briefing"])
IST = timezone(timedelta(hours=5, minutes=30))
SR_OPEN = ["NEW", "QUOTED", "APPROVED", "SCHEDULED", "IN_PROGRESS"]
TKT_OPEN = ["open", "in_progress"]


def _today() -> str:
    return datetime.now(IST).date().isoformat()


async def _last_duty_check(tid: str, uid: str) -> Optional[dict]:
    """Was the previous duty (before today) closed with End duty + logout?"""
    start_today = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat()
    s = await db.user_duty_sessions.find_one({"tenant_id": tid, "user_id": uid, "start_time": {"$lt": start_today}},
                                             {"_id": 0, "start_time": 1, "end_time": 1, "events": 1},
                                             sort=[("start_time", -1)])
    if not s:
        return None
    ends = [e for e in (s.get("events") or []) if e.get("type") == "end_duty"]
    auto = not s.get("end_time") or not ends or ends[-1].get("reason") == "auto-idle"
    logged_out = False
    if s.get("end_time"):
        logged_out = bool(await db.audit_logs.find_one(
            {"tenant_id": tid, "user_id": uid, "action": "auth.logout",
             "timestamp": {"$gte": s["start_time"], "$lte": (datetime.fromisoformat(s["end_time"]) + timedelta(hours=2)).isoformat()}},
            {"_id": 1}))
    ok = not auto and logged_out
    return {"ok": ok, "duty_date": s["start_time"][:10], "ended_properly": not auto, "logged_out": logged_out}


@router.get("/my-duty/briefing")
async def my_briefing(user: dict = Depends(get_current_user)):
    tid, uid, today = user["tenant_id"], user["id"], _today()
    my_custs = [c["id"] async for c in db.customers.find(
        {"tenant_id": tid, "responsible_office_staff_id": uid}, {"_id": 0, "id": 1}).limit(20000)]
    srs = []
    if my_custs:
        srs = await db.service_requests.find(
            {"tenant_id": tid, "customer_id": {"$in": my_custs}, "status": {"$in": SR_OPEN},
             "deleted_at": {"$in": [None, ""]}},
            {"_id": 0, "id": 1, "request_no": 1, "customer_name": 1, "status": 1, "scheduled_date": 1,
             "preferred_date": 1, "created_at": 1}).sort("created_at", -1).to_list(300)
    for s in srs:
        due = s.get("scheduled_date") or s.get("preferred_date")
        s["due_date"] = due[:10] if due else None
        s["overdue"] = bool(s["due_date"] and s["due_date"] < today)
        s["due_today"] = s["due_date"] == today
    tickets = await db.tickets.find(
        {"tenant_id": tid, "assigned_to": uid, "status": {"$in": TKT_OPEN}},
        {"_id": 0, "id": 1, "ticket_no": 1, "customer_name": 1, "issue": 1, "status": 1, "priority": 1,
         "created_at": 1, "updated_at": 1}).sort("created_at", -1).to_list(300)
    now = datetime.now(timezone.utc)
    for t in tickets:
        last = max(x for x in (t.get("updated_at"), t.get("created_at")) if x) if (t.get("updated_at") or t.get("created_at")) else None
        try:
            hrs = (now - datetime.fromisoformat(last.replace("Z", "+00:00"))).total_seconds() / 3600 if last else 0
        except ValueError:
            hrs = 0
        t["overdue"] = hrs >= 24
        t["due_today"] = (t.get("created_at") or "")[:10] == today
    dues = {"count": 0, "amount": 0.0, "top": []}
    if my_custs:
        agg = await db.invoices.aggregate([
            {"$match": {"tenant_id": tid, "customer_id": {"$in": my_custs}, "payment_status": {"$nin": ["paid", "draft"]},
                        "status": {"$ne": "draft"}}},
            {"$group": {"_id": "$customer_id", "name": {"$first": "$customer_name"}, "bills": {"$sum": 1},
                        "due": {"$sum": {"$ifNull": ["$balance_due", "$total"]}}}},
            {"$match": {"due": {"$gt": 0.009}}},
            {"$sort": {"due": -1}},
        ]).to_list(5000)
        dues = {"count": sum(a["bills"] for a in agg), "customers": len(agg),
                "amount": round(sum(a["due"] for a in agg), 2),
                "top": [{"customer_id": a["_id"], "name": a.get("name"), "bills": a["bills"], "due": round(a["due"], 2)}
                        for a in agg[:8]]}
    summary = await db.office_day_summaries.find_one({"tenant_id": tid, "user_id": uid, "date": today},
                                                     {"_id": 0, "summary": 1, "updated_at": 1})
    duty = await db.user_duty_sessions.find_one({"tenant_id": tid, "user_id": uid, "end_time": None},
                                                {"_id": 0, "status": 1, "start_time": 1})
    return {
        "date": today, "name": user.get("name"),
        "tasks": srs[:50], "tickets": tickets[:50],
        "due": {"tasks": [s for s in srs if s["overdue"] or s["due_today"]][:30],
                "tickets": [t for t in tickets if t["overdue"]][:30], "payments": dues},
        "todo": {"tasks": [s for s in srs if s["status"] in ("NEW", "QUOTED", "APPROVED")][:30],
                 "tickets": [t for t in tickets if t["status"] == "open"][:30]},
        "counts": {"tasks": len(srs), "tickets": len(tickets),
                   "overdue": sum(1 for s in srs if s["overdue"]) + sum(1 for t in tickets if t["overdue"])},
        "last_duty": await _last_duty_check(tid, uid),
        "duty": duty, "day_summary": summary,
    }


class TicketUpdate(BaseModel):
    id: str
    status: Literal["open", "in_progress", "resolved"]


class DaySummaryIn(BaseModel):
    summary: str = Field(min_length=5, max_length=3000)
    ticket_updates: List[TicketUpdate] = Field(default_factory=list, max_length=100)


@router.post("/my-duty/day-summary")
async def save_day_summary(body: DaySummaryIn, user: dict = Depends(get_current_user)):
    tid, uid, today, now = user["tenant_id"], user["id"], _today(), now_iso()
    changed = 0
    ids = [u.id for u in body.ticket_updates]
    mine = {t["id"]: t async for t in db.tickets.find(
        {"tenant_id": tid, "id": {"$in": ids}, "assigned_to": uid}, {"_id": 0, "id": 1, "status": 1})}
    missing = [i for i in ids if i not in mine]
    if missing:
        raise HTTPException(404, f"Ticket {missing[0]} not assigned to you")
    for u in body.ticket_updates:
        t = mine[u.id]
        if t["status"] == u.status:
            continue
        await db.tickets.update_one({"tenant_id": tid, "id": u.id}, {
            "$set": {"status": u.status, "updated_at": now},
            "$push": {"activity_log": {"at": now, "by": uid, "by_name": user.get("name"), "kind": "status",
                                       "from": t["status"], "to": u.status, "note": "End-of-day update"}}})
        changed += 1
    await db.office_day_summaries.update_one(
        {"tenant_id": tid, "user_id": uid, "date": today},
        {"$set": {"summary": body.summary.strip(), "user_name": user.get("name"), "updated_at": now,
                  "tickets_updated": changed},
         "$setOnInsert": {"id": new_id(), "created_at": now}}, upsert=True)
    await audit(tid, uid, "my_duty.day_summary", today, meta={"tickets_updated": changed})
    return {"ok": True, "tickets_updated": changed}
