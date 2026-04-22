"""Module 5: Operations Engine — task generation, assignment, routes, monitoring."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime, timezone
from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR,
)

router = APIRouter(tags=["operations"])

DAYS_MAP = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


class GeneratePlanIn(BaseModel):
    date: str  # YYYY-MM-DD
    zone_id: Optional[str] = None


class AssignIn(BaseModel):
    task_ids: List[str]
    staff_id: str
    route_id: Optional[str] = None


class TaskStatusIn(BaseModel):
    status: str  # pending, in_progress, completed, missed
    note: Optional[str] = None


class RouteIn(BaseModel):
    date: str
    staff_id: str
    zone_id: Optional[str] = None
    task_sequence: List[str] = []


def _weekday_code(date_str: str) -> str:
    d = datetime.strptime(date_str, "%Y-%m-%d")
    return DAYS_MAP[d.weekday()]


@router.post("/ops/plan")
async def generate_plan(body: GeneratePlanIn,
                        user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR))):
    """Generate pending tasks for a given date, based on collection schedules + approved customers."""
    tid = user["tenant_id"]
    weekday = _weekday_code(body.date)

    # Schedules matching this weekday
    sched_q = {"tenant_id": tid, "days": weekday}
    schedules = await db.collection_schedules.find(sched_q, {"_id": 0}).to_list(2000)

    created = 0
    skipped = 0
    for sched in schedules:
        cust_q = {"tenant_id": tid, "status": "approved"}
        if sched.get("zone_id"):
            if body.zone_id and body.zone_id != sched["zone_id"]:
                continue
            cust_q["zone_id"] = sched["zone_id"]
        elif sched.get("ward_id"):
            cust_q["ward_id"] = sched["ward_id"]
        else:
            continue
        customers = await db.customers.find(cust_q, {"_id": 0}).to_list(5000)
        for c in customers:
            # avoid duplicates
            existing = await db.tasks.find_one(
                {"tenant_id": tid, "customer_id": c["id"], "date": body.date},
                {"_id": 0},
            )
            if existing:
                skipped += 1
                continue
            task = {
                "id": new_id(), "tenant_id": tid,
                "customer_id": c["id"],
                "customer_name": c["name"],
                "latitude": c.get("latitude"), "longitude": c.get("longitude"),
                "ward_id": c.get("ward_id"),
                "zone_id": c.get("zone_id"),
                "date": body.date,
                "schedule_id": sched["id"],
                "status": "pending",
                "assigned_staff_id": None,
                "route_id": None,
                "sequence": None,
                "start_time": sched["start_time"],
                "end_time": sched["end_time"],
                "created_at": now_iso(),
                "updated_at": now_iso(),
            }
            await db.tasks.insert_one(task)
            created += 1
    await audit(tid, user["id"], "ops.plan.generate", body.date,
                meta={"created": created, "skipped": skipped})
    return {"created": created, "skipped": skipped, "date": body.date, "weekday": weekday}


@router.get("/tasks")
async def list_tasks(date: Optional[str] = None, status: Optional[str] = None,
                     staff_id: Optional[str] = None, unassigned: bool = False,
                     zone_id: Optional[str] = None,
                     user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if date:
        q["date"] = date
    if status:
        q["status"] = status
    if staff_id:
        q["assigned_staff_id"] = staff_id
    if unassigned:
        q["assigned_staff_id"] = None
    if zone_id:
        q["zone_id"] = zone_id
    return await db.tasks.find(q, {"_id": 0}).sort([("date", -1), ("sequence", 1)]).to_list(3000)


@router.post("/tasks/assign")
async def assign_tasks(body: AssignIn,
                       user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR))):
    staff = await db.field_staff.find_one({"id": body.staff_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not staff:
        raise HTTPException(400, "Invalid staff_id")
    if not body.task_ids:
        raise HTTPException(400, "No tasks supplied")
    # Prevent skipping: cannot assign completed tasks
    for i, tid in enumerate(body.task_ids):
        res = await db.tasks.update_one(
            {"id": tid, "tenant_id": user["tenant_id"], "status": {"$in": ["pending", "in_progress"]}},
            {"$set": {"assigned_staff_id": body.staff_id,
                      "route_id": body.route_id,
                      "sequence": i + 1,
                      "updated_at": now_iso()}},
        )
        if res.matched_count == 0:
            raise HTTPException(400, f"Task {tid} cannot be reassigned (completed/missing)")
    await audit(user["tenant_id"], user["id"], "ops.task.assign", body.staff_id,
                meta={"count": len(body.task_ids)})
    return {"assigned": len(body.task_ids), "staff_id": body.staff_id}


@router.post("/tasks/{task_id}/status")
async def update_task_status(task_id: str, body: TaskStatusIn,
                             user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR))):
    if body.status not in ("pending", "in_progress", "completed", "missed"):
        raise HTTPException(400, "Invalid status")
    t = await db.tasks.find_one({"id": task_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Not found")
    # No skipping: cannot jump from pending -> completed without in_progress (except if marking missed)
    allowed = {
        "pending": ["in_progress", "missed"],
        "in_progress": ["completed", "missed"],
        "completed": [],
        "missed": ["pending"],  # allow reopen
    }
    if body.status not in allowed.get(t["status"], []):
        raise HTTPException(400, f"Cannot transition {t['status']} -> {body.status}")
    await db.tasks.update_one(
        {"id": task_id, "tenant_id": user["tenant_id"]},
        {"$set": {"status": body.status, "updated_at": now_iso(), "status_note": body.note}},
    )
    await db.task_logs.insert_one({
        "id": new_id(), "tenant_id": user["tenant_id"],
        "task_id": task_id, "status": body.status, "note": body.note,
        "user_id": user["id"], "timestamp": now_iso(),
    })
    await audit(user["tenant_id"], user["id"], f"ops.task.{body.status}", task_id)
    return {"success": True}


@router.post("/routes")
async def create_route(body: RouteIn,
                       user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR))):
    route = {
        "id": new_id(), "tenant_id": user["tenant_id"],
        **body.model_dump(), "locked": False, "created_at": now_iso(),
    }
    await db.routes.insert_one(route)
    # Assign tasks sequence
    for i, tid in enumerate(body.task_sequence):
        await db.tasks.update_one(
            {"id": tid, "tenant_id": user["tenant_id"]},
            {"$set": {"route_id": route["id"], "sequence": i + 1,
                      "assigned_staff_id": body.staff_id, "updated_at": now_iso()}},
        )
    await audit(user["tenant_id"], user["id"], "ops.route.create", route["id"])
    route.pop("_id", None)
    return route


@router.get("/routes")
async def list_routes(date: Optional[str] = None, staff_id: Optional[str] = None,
                      user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if date:
        q["date"] = date
    if staff_id:
        q["staff_id"] = staff_id
    return await db.routes.find(q, {"_id": 0}).sort("date", -1).to_list(500)


@router.post("/routes/{rid}/lock")
async def lock_route(rid: str,
                     user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR))):
    r = await db.routes.update_one(
        {"id": rid, "tenant_id": user["tenant_id"]},
        {"$set": {"locked": True, "locked_at": now_iso()}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "ops.route.lock", rid)
    return {"success": True}
