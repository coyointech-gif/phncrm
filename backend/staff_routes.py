"""Module 7: Staff (field staff) Management."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from typing import Optional
from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
)
from staff_id_service import generate_staff_code

router = APIRouter(tags=["staff"])


class StaffIn(BaseModel):
    name: str
    phone: str = Field(min_length=6, max_length=20)
    email: Optional[str] = None
    role: str = "field_staff"  # field_staff | supervisor
    zone_id: Optional[str] = None
    device_id: Optional[str] = None
    status: str = "active"  # active, inactive, on_duty
    hourly_rate: float = 0.0
    base_salary: float = 0.0
    daily_hours: Optional[float] = None  # per-staff override; falls back to tenant default
    address: Optional[str] = None
    emergency_contact: Optional[str] = None
    date_of_joining: Optional[str] = None
    staff_code: Optional[str] = None  # auto-generated if empty


@router.post("/staff")
async def create_staff(body: StaffIn,
                       user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if await db.field_staff.find_one({"tenant_id": user["tenant_id"], "phone": body.phone}):
        raise HTTPException(400, "Phone already exists")
    if body.device_id:
        existing = await db.field_staff.find_one(
            {"tenant_id": user["tenant_id"], "device_id": body.device_id}, {"_id": 0}
        )
        if existing:
            raise HTTPException(400, "Device already bound to another staff")
    payload = body.model_dump()
    if not payload.get("staff_code"):
        payload["staff_code"] = await generate_staff_code(user["tenant_id"], body.role)
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
           **payload, "created_at": now_iso()}
    await db.field_staff.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "staff.create", doc["id"])
    doc.pop("_id", None)
    return doc


@router.get("/staff")
async def list_staff(status: Optional[str] = None, zone_id: Optional[str] = None,
                     user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if status:
        q["status"] = status
    if zone_id:
        q["zone_id"] = zone_id
    staff = await db.field_staff.find(q, {"_id": 0}).sort("created_at", -1).to_list(2000)
    # attach performance stats
    for s in staff:
        s["tasks_completed"] = await db.tasks.count_documents(
            {"tenant_id": user["tenant_id"], "assigned_staff_id": s["id"], "status": "completed"}
        )
        s["tasks_pending"] = await db.tasks.count_documents(
            {"tenant_id": user["tenant_id"], "assigned_staff_id": s["id"], "status": "pending"}
        )
    return staff


@router.put("/staff/{sid}")
async def update_staff(sid: str, body: StaffIn,
                       user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    existing = await db.field_staff.find_one({"id": sid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Not found")
    if body.device_id and body.device_id != existing.get("device_id"):
        clash = await db.field_staff.find_one(
            {"tenant_id": user["tenant_id"], "device_id": body.device_id, "id": {"$ne": sid}},
            {"_id": 0},
        )
        if clash:
            raise HTTPException(400, "Device already bound to another staff")
    payload = body.model_dump()
    # Preserve existing staff_code if none provided
    if not payload.get("staff_code"):
        payload["staff_code"] = existing.get("staff_code") or await generate_staff_code(
            user["tenant_id"], body.role
        )
    await db.field_staff.update_one(
        {"id": sid, "tenant_id": user["tenant_id"]},
        {"$set": payload},
    )
    await audit(user["tenant_id"], user["id"], "staff.update", sid)
    return {"success": True}


@router.delete("/staff/{sid}")
async def delete_staff(sid: str,
                       user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    await db.field_staff.delete_one({"id": sid, "tenant_id": user["tenant_id"]})
    await audit(user["tenant_id"], user["id"], "staff.delete", sid)
    return {"success": True}


@router.get("/attendance")
async def list_attendance(date: Optional[str] = None, staff_id: Optional[str] = None,
                          user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if date:
        q["date"] = date
    if staff_id:
        q["staff_id"] = staff_id
    return await db.attendance.find(q, {"_id": 0}).sort("date", -1).to_list(500)
