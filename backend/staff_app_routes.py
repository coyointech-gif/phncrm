"""Field Staff Mobile App: OTP login, start-duty → collect (QR scan) → end-duty."""
import os
import random
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import (
    db, audit, new_id, now_iso, create_staff_token, get_current_staff,
)
from workforce_routes import (
    _active_session as _workforce_active_session,
    _recalc as _workforce_recalc,
    _utcnow as _workforce_utcnow,
    IDLE_THRESHOLD_SEC as _WORKFORCE_IDLE_SEC,
)

router = APIRouter(tags=["staff-app"])

LIFECYCLE = ["generated", "assigned", "collected", "received", "processed"]


def _default_tenant(request: Request) -> str:
    return request.headers.get("X-Tenant-Id") or os.environ.get(
        "DEFAULT_TENANT_ID", "tenant_rescigo_default"
    )


# ---------------- Models ----------------
class OTPReqIn(BaseModel):
    phone: str = Field(min_length=6, max_length=20)


class OTPVerifyIn(BaseModel):
    phone: str
    otp: str
    device_id: Optional[str] = None


class StartDutyIn(BaseModel):
    latitude: float
    longitude: float
    odometer_start: Optional[float] = None
    vehicle_id: Optional[str] = None


class PingIn(BaseModel):
    latitude: float
    longitude: float
    activity: str = "active"  # active, idle, break


class CollectIn(BaseModel):
    qr_code: str
    weight_kg: float = Field(ge=0)
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    manual: bool = False  # true when typed instead of scanned


class EndDutyIn(BaseModel):
    latitude: float
    longitude: float
    odometer_end: Optional[float] = None
    notes: str = ""


# ---------------- Auth ----------------
@router.post("/public/staff/login/otp")
async def staff_otp(body: OTPReqIn, request: Request):
    tenant_id = _default_tenant(request)
    staff = await db.field_staff.find_one(
        {"tenant_id": tenant_id, "phone": body.phone}, {"_id": 0}
    )
    if not staff:
        raise HTTPException(404, "Phone not registered as staff")
    if staff.get("status") == "inactive":
        raise HTTPException(403, "Staff account inactive")
    otp = "".join(str(random.randint(0, 9)) for _ in range(6))
    await db.otps.update_one(
        {"tenant_id": tenant_id, "phone": body.phone},
        {"$set": {"tenant_id": tenant_id, "phone": body.phone, "otp": otp,
                  "purpose": "staff_login", "created_at": now_iso()}},
        upsert=True,
    )
    return {"sent": True, "dev_otp": otp}


@router.post("/public/staff/login/verify")
async def staff_verify(body: OTPVerifyIn, request: Request):
    tenant_id = _default_tenant(request)
    doc = await db.otps.find_one({"tenant_id": tenant_id, "phone": body.phone}, {"_id": 0})
    if not doc or doc.get("otp") != body.otp or doc.get("purpose") != "staff_login":
        raise HTTPException(400, "Invalid OTP")
    staff = await db.field_staff.find_one(
        {"tenant_id": tenant_id, "phone": body.phone}, {"_id": 0}
    )
    if not staff:
        raise HTTPException(404, "Staff not found")
    if staff.get("status") == "inactive":
        raise HTTPException(403, "Staff account inactive")
    # Device binding: if staff has device_id set & mismatch → reject
    if staff.get("device_id") and body.device_id and staff["device_id"] != body.device_id:
        raise HTTPException(403, "Device not authorised for this staff. Contact admin.")
    # Auto-bind first device
    if body.device_id and not staff.get("device_id"):
        await db.field_staff.update_one(
            {"id": staff["id"], "tenant_id": tenant_id},
            {"$set": {"device_id": body.device_id}},
        )
        staff["device_id"] = body.device_id

    await db.otps.delete_one({"tenant_id": tenant_id, "phone": body.phone})
    token = create_staff_token(staff["id"], staff["phone"], tenant_id, body.device_id or "")
    await audit(tenant_id, staff["id"], "staff.login", meta={"phone": body.phone})
    return {
        "token": token,
        "staff": {
            "id": staff["id"], "name": staff["name"], "phone": staff["phone"],
            "role": staff.get("role"), "status": staff.get("status"),
            "zone_id": staff.get("zone_id"),
        },
    }


# ---------------- Profile + duty state ----------------
@router.get("/staff-app/me")
async def me(staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    att = await db.attendance.find_one(
        {"tenant_id": tid, "staff_id": staff["id"], "date": today},
        {"_id": 0},
    )
    return {
        "staff": {
            "id": staff["id"], "name": staff["name"], "phone": staff["phone"],
            "role": staff.get("role"), "status": staff.get("status"),
        },
        "duty": att,
        "on_duty": bool(att and att.get("end_at") is None and att.get("start_at")),
    }


@router.get("/staff-app/summary")
async def summary(staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    total = await db.tasks.count_documents(
        {"tenant_id": tid, "assigned_staff_id": staff["id"], "date": today}
    )
    done = await db.tasks.count_documents(
        {"tenant_id": tid, "assigned_staff_id": staff["id"], "date": today, "status": "completed"}
    )
    pending = await db.tasks.count_documents(
        {"tenant_id": tid, "assigned_staff_id": staff["id"], "date": today, "status": "pending"}
    )
    in_prog = await db.tasks.count_documents(
        {"tenant_id": tid, "assigned_staff_id": staff["id"], "date": today, "status": "in_progress"}
    )
    # bags collected today
    start_iso = f"{today}T00:00:00+00:00"
    bags = await db.qr_bags.count_documents(
        {"tenant_id": tid, "collected_by": staff["id"], "collected_at": {"$gte": start_iso}}
    )
    wt_rows = await db.qr_bags.aggregate([
        {"$match": {"tenant_id": tid, "collected_by": staff["id"],
                     "collected_at": {"$gte": start_iso}}},
        {"$group": {"_id": None, "kg": {"$sum": "$collected_weight_kg"}}},
    ]).to_list(1)
    kg = wt_rows[0]["kg"] if wt_rows else 0
    att = await db.attendance.find_one(
        {"tenant_id": tid, "staff_id": staff["id"], "date": today}, {"_id": 0}
    )
    return {
        "date": today,
        "tasks": {"total": total, "done": done, "pending": pending, "in_progress": in_prog},
        "bags_collected": bags,
        "kg_collected": round(kg, 2),
        "duty": att,
    }


# ---------------- Duty ----------------
@router.post("/staff-app/start-duty")
async def start_duty(body: StartDutyIn, staff: dict = Depends(get_current_staff)):
    if not (-90 <= body.latitude <= 90) or not (-180 <= body.longitude <= 180):
        raise HTTPException(400, "Invalid GPS")
    tid = staff["tenant_id"]
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    existing = await db.attendance.find_one(
        {"tenant_id": tid, "staff_id": staff["id"], "date": today}, {"_id": 0}
    )
    if existing and existing.get("start_at") and not existing.get("end_at"):
        raise HTTPException(400, "Duty already started for today")
    doc = {
        "id": existing["id"] if existing else new_id(),
        "tenant_id": tid,
        "staff_id": staff["id"],
        "staff_name": staff["name"],
        "date": today,
        "start_at": now_iso(),
        "start_location": {"latitude": body.latitude, "longitude": body.longitude},
        "odometer_start": body.odometer_start,
        "vehicle_id": body.vehicle_id,
        "end_at": None,
        "bags_collected": 0,
        "total_kg": 0.0,
    }
    await db.attendance.update_one(
        {"tenant_id": tid, "staff_id": staff["id"], "date": today},
        {"$set": doc}, upsert=True,
    )
    # mark staff on_duty + initial ping
    await db.field_staff.update_one(
        {"id": staff["id"], "tenant_id": tid},
        {"$set": {"status": "on_duty"}},
    )
    await db.staff_tracking.update_one(
        {"tenant_id": tid, "staff_id": staff["id"]},
        {"$set": {"tenant_id": tid, "staff_id": staff["id"],
                  "latitude": body.latitude, "longitude": body.longitude,
                  "activity": "active", "updated_at": now_iso()}},
        upsert=True,
    )
    # Also create a workforce duty session (for breaks / idle / payroll tracking)
    if not await _workforce_active_session(tid, staff["id"]):
        now_ws = _workforce_utcnow().isoformat()
        await db.staff_duty_sessions.insert_one({
            "id": new_id(), "tenant_id": tid, "staff_id": staff["id"],
            "start_time": now_ws, "end_time": None,
            "events": [{"ts": now_ws, "type": "start_duty",
                         "gps": {"latitude": body.latitude, "longitude": body.longitude}}],
            "last_activity_ts": now_ws,
            "status": "ON_DUTY_ACTIVE",
            "break_ms": 0, "inactive_ms": 0, "active_ms": 0,
            "inactive_ms_accum": 0,
        })
    await audit(tid, staff["id"], "staff.duty.start")
    return {"success": True, "duty": doc}


@router.post("/staff-app/ping")
async def ping(body: PingIn, staff: dict = Depends(get_current_staff)):
    if not (-90 <= body.latitude <= 90) or not (-180 <= body.longitude <= 180):
        raise HTTPException(400, "Invalid GPS")
    await db.staff_tracking.update_one(
        {"tenant_id": staff["tenant_id"], "staff_id": staff["id"]},
        {"$set": {"tenant_id": staff["tenant_id"], "staff_id": staff["id"],
                  "latitude": body.latitude, "longitude": body.longitude,
                  "activity": body.activity, "updated_at": now_iso()}},
        upsert=True,
    )
    # Heartbeat into workforce session for 5-min auto-idle accounting
    s = await _workforce_active_session(staff["tenant_id"], staff["id"])
    if s:
        from datetime import datetime as _dt, timezone as _tz
        def _p(v):
            try:
                return _dt.fromisoformat((v or "").replace("Z", "+00:00"))
            except Exception:
                return None
        now = _workforce_utcnow()
        last = _p(s.get("last_activity_ts")) or now
        gap = (now - last).total_seconds()
        upd = {"last_activity_ts": now.isoformat()}
        if s["status"] == "ON_DUTY_ACTIVE" and gap > _WORKFORCE_IDLE_SEC:
            upd["inactive_ms_accum"] = (s.get("inactive_ms_accum", 0) or 0) + int(
                (gap - _WORKFORCE_IDLE_SEC) * 1000
            )
        if s["status"] != "ON_BREAK":
            upd["status"] = "ON_DUTY_ACTIVE"
        await db.staff_duty_sessions.update_one({"id": s["id"]}, {"$set": upd})
    return {"success": True}


@router.post("/staff-app/break")
async def take_break(staff: dict = Depends(get_current_staff)):
    s = await _workforce_active_session(staff["tenant_id"], staff["id"])
    if not s:
        raise HTTPException(400, "No active duty session")
    if s["status"] == "ON_BREAK":
        return {"success": True, "status": "ON_BREAK"}
    now = _workforce_utcnow().isoformat()
    events = s.get("events", []) + [{"ts": now, "type": "break_start"}]
    await db.staff_duty_sessions.update_one(
        {"id": s["id"]}, {"$set": {"status": "ON_BREAK", "events": events}}
    )
    await audit(staff["tenant_id"], staff["id"], "staff.duty.break", s["id"])
    return {"success": True, "status": "ON_BREAK"}


@router.post("/staff-app/resume")
async def resume(staff: dict = Depends(get_current_staff)):
    s = await _workforce_active_session(staff["tenant_id"], staff["id"])
    if not s:
        raise HTTPException(400, "No active duty session")
    if s["status"] not in ("ON_BREAK", "INACTIVE"):
        return {"success": True, "status": s["status"]}
    now = _workforce_utcnow().isoformat()
    ev_type = "break_end" if s["status"] == "ON_BREAK" else "activity"
    events = s.get("events", []) + [{"ts": now, "type": ev_type}]
    await db.staff_duty_sessions.update_one(
        {"id": s["id"]},
        {"$set": {"status": "ON_DUTY_ACTIVE", "events": events, "last_activity_ts": now}},
    )
    await audit(staff["tenant_id"], staff["id"], "staff.duty.resume", s["id"])
    return {"success": True, "status": "ON_DUTY_ACTIVE"}


@router.post("/staff-app/end-duty")
async def end_duty(body: EndDutyIn, staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    att = await db.attendance.find_one(
        {"tenant_id": tid, "staff_id": staff["id"], "date": today}, {"_id": 0}
    )
    if not att or not att.get("start_at"):
        raise HTTPException(400, "Duty not started")
    if att.get("end_at"):
        raise HTTPException(400, "Duty already ended")

    # Aggregate today's collections
    start_iso = f"{today}T00:00:00+00:00"
    bags = await db.qr_bags.count_documents(
        {"tenant_id": tid, "collected_by": staff["id"], "collected_at": {"$gte": start_iso}}
    )
    wt_rows = await db.qr_bags.aggregate([
        {"$match": {"tenant_id": tid, "collected_by": staff["id"],
                     "collected_at": {"$gte": start_iso}}},
        {"$group": {"_id": None, "kg": {"$sum": "$collected_weight_kg"}}},
    ]).to_list(1)
    total_kg = wt_rows[0]["kg"] if wt_rows else 0

    await db.attendance.update_one(
        {"id": att["id"], "tenant_id": tid},
        {"$set": {
            "end_at": now_iso(),
            "end_location": {"latitude": body.latitude, "longitude": body.longitude},
            "odometer_end": body.odometer_end,
            "bags_collected": bags,
            "total_kg": round(total_kg, 2),
            "notes": body.notes,
        }},
    )
    await db.field_staff.update_one(
        {"id": staff["id"], "tenant_id": tid},
        {"$set": {"status": "active"}},
    )
    await db.staff_tracking.update_one(
        {"tenant_id": tid, "staff_id": staff["id"]},
        {"$set": {"activity": "offline",
                  "latitude": body.latitude, "longitude": body.longitude,
                  "updated_at": now_iso()}},
    )
    # Close workforce duty session
    ws = await _workforce_active_session(tid, staff["id"])
    if ws:
        now_ws = _workforce_utcnow().isoformat()
        ws["events"] = ws.get("events", []) + [
            {"ts": now_ws, "type": "end_duty",
             "gps": {"latitude": body.latitude, "longitude": body.longitude}},
        ]
        ws["end_time"] = now_ws
        ws = await _workforce_recalc(ws)
        await db.staff_duty_sessions.update_one(
            {"id": ws["id"]},
            {"$set": {"end_time": now_ws, "status": "OFF_DUTY",
                       "events": ws["events"],
                       "break_ms": ws["break_ms"], "inactive_ms": ws["inactive_ms"],
                       "active_ms": ws["active_ms"], "total_ms": ws["total_ms"]}},
        )
    await audit(tid, staff["id"], "staff.duty.end",
                meta={"bags": bags, "kg": round(total_kg, 2)})
    return {"success": True, "bags": bags, "total_kg": round(total_kg, 2)}


# ---------------- Tasks ----------------
@router.get("/staff-app/tasks")
async def my_tasks(date: Optional[str] = None, staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    d = date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    tasks = await db.tasks.find(
        {"tenant_id": tid, "assigned_staff_id": staff["id"], "date": d},
        {"_id": 0},
    ).sort("sequence", 1).to_list(500)
    # enrich with customer + bag count
    for t in tasks:
        c = await db.customers.find_one(
            {"id": t.get("customer_id"), "tenant_id": tid},
            {"_id": 0, "name": 1, "phone": 1, "address": 1, "landmark": 1,
             "latitude": 1, "longitude": 1},
        )
        t["customer"] = c
        t["bags_count"] = await db.qr_bags.count_documents(
            {"tenant_id": tid, "collected_by": staff["id"], "task_id": t["id"],
             "status": {"$in": ["collected", "received", "processed"]}}
        )
    return tasks


@router.get("/staff-app/tasks/{tid_}")
async def task_detail(tid_: str, staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    t = await db.tasks.find_one(
        {"id": tid_, "tenant_id": tid, "assigned_staff_id": staff["id"]},
        {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    c = await db.customers.find_one(
        {"id": t.get("customer_id"), "tenant_id": tid}, {"_id": 0}
    )
    bags = await db.qr_bags.find(
        {"tenant_id": tid, "task_id": tid_,
         "status": {"$in": ["collected", "received", "processed"]}},
        {"_id": 0, "qr_code": 1, "collected_weight_kg": 1, "collected_at": 1,
         "manual_flag": 1, "status": 1},
    ).sort("collected_at", -1).to_list(100)
    return {"task": t, "customer": c, "bags": bags}


@router.post("/staff-app/tasks/{tid_}/start")
async def start_task(tid_: str, staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    # Enforce: no check-in → no task
    ws = await _workforce_active_session(tid, staff["id"])
    if not ws or ws.get("status") in ("OFF_DUTY", None):
        raise HTTPException(403, "You must start duty before working on tasks.")
    if ws.get("status") == "ON_BREAK":
        raise HTTPException(403, "You are on break. Tap Resume to continue.")
    t = await db.tasks.find_one(
        {"id": tid_, "tenant_id": tid, "assigned_staff_id": staff["id"]},
        {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t["status"] != "pending":
        raise HTTPException(400, f"Cannot start task in '{t['status']}'")
    await db.tasks.update_one(
        {"id": tid_, "tenant_id": tid},
        {"$set": {"status": "in_progress", "start_time": now_iso(),
                  "updated_at": now_iso()}},
    )
    await db.task_logs.insert_one({
        "id": new_id(), "tenant_id": tid, "task_id": tid_,
        "status": "in_progress", "note": "staff started",
        "user_id": staff["id"], "timestamp": now_iso(),
    })
    return {"success": True}


@router.post("/staff-app/tasks/{tid_}/collect")
async def collect_bag(tid_: str, body: CollectIn, staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    # Enforce: no check-in → no task collection
    ws = await _workforce_active_session(tid, staff["id"])
    if not ws or ws.get("status") in ("OFF_DUTY", None):
        raise HTTPException(403, "You must start duty before collecting bags.")
    if ws.get("status") == "ON_BREAK":
        raise HTTPException(403, "You are on break. Tap Resume to continue.")
    t = await db.tasks.find_one(
        {"id": tid_, "tenant_id": tid, "assigned_staff_id": staff["id"]},
        {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t["status"] not in ("pending", "in_progress"):
        raise HTTPException(400, f"Task is {t['status']}; cannot collect")
    # auto-start if pending
    if t["status"] == "pending":
        await db.tasks.update_one(
            {"id": tid_, "tenant_id": tid},
            {"$set": {"status": "in_progress", "start_time": now_iso(),
                      "updated_at": now_iso()}},
        )

    qr = await db.qr_bags.find_one(
        {"qr_code": body.qr_code, "tenant_id": tid}, {"_id": 0}
    )
    if not qr:
        raise HTTPException(404, f"QR {body.qr_code} not found")
    order = {s: i for i, s in enumerate(LIFECYCLE)}
    if order[qr["status"]] >= order["collected"]:
        raise HTTPException(400, f"QR already in '{qr['status']}'")

    # If QR is assigned to another customer, reject
    if qr.get("customer_id") and t.get("customer_id") and \
       qr["customer_id"] != t["customer_id"]:
        raise HTTPException(400, "QR assigned to a different customer")

    update = {
        "status": "collected",
        "collected_at": now_iso(),
        "collected_by": staff["id"],
        "collected_weight_kg": body.weight_kg,
        "task_id": tid_,
        "customer_id": qr.get("customer_id") or t.get("customer_id"),
        "updated_at": now_iso(),
    }
    if body.manual:
        update["manual_flag"] = True
        await db.alerts.insert_one({
            "id": new_id(), "tenant_id": tid,
            "type": "qr.manual_entry", "severity": "low",
            "target_id": qr["id"],
            "message": f"Manual entry on QR {body.qr_code} by {staff['name']}",
            "status": "open", "created_at": now_iso(),
        })
    if body.latitude is not None and body.longitude is not None:
        update["collected_latitude"] = body.latitude
        update["collected_longitude"] = body.longitude
        await db.staff_tracking.update_one(
            {"tenant_id": tid, "staff_id": staff["id"]},
            {"$set": {"latitude": body.latitude, "longitude": body.longitude,
                      "activity": "active", "updated_at": now_iso()}},
            upsert=True,
        )

    await db.qr_bags.update_one(
        {"qr_code": body.qr_code, "tenant_id": tid},
        {"$set": update},
    )

    # Compute CO2
    if qr.get("waste_type_id"):
        wt = await db.waste_types.find_one(
            {"id": qr["waste_type_id"], "tenant_id": tid}, {"_id": 0}
        )
        if wt:
            co2 = round(body.weight_kg * float(wt.get("co2_factor", 0)), 3)
            await db.qr_bags.update_one(
                {"qr_code": body.qr_code, "tenant_id": tid},
                {"$set": {"co2_kg": co2, "weight_kg": body.weight_kg}},
            )
    else:
        await db.qr_bags.update_one(
            {"qr_code": body.qr_code, "tenant_id": tid},
            {"$set": {"weight_kg": body.weight_kg}},
        )

    await audit(tid, staff["id"], "staff.qr.collect", body.qr_code,
                meta={"weight_kg": body.weight_kg, "manual": body.manual})
    updated = await db.qr_bags.find_one(
        {"qr_code": body.qr_code, "tenant_id": tid}, {"_id": 0}
    )
    return {"success": True, "bag": updated}


@router.post("/staff-app/tasks/{tid_}/complete")
async def complete_task(tid_: str, staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    t = await db.tasks.find_one(
        {"id": tid_, "tenant_id": tid, "assigned_staff_id": staff["id"]},
        {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t["status"] != "in_progress":
        raise HTTPException(400, f"Cannot complete task in '{t['status']}'")
    await db.tasks.update_one(
        {"id": tid_, "tenant_id": tid},
        {"$set": {"status": "completed", "end_time": now_iso(),
                  "updated_at": now_iso()}},
    )
    await db.task_logs.insert_one({
        "id": new_id(), "tenant_id": tid, "task_id": tid_,
        "status": "completed", "note": "staff completed",
        "user_id": staff["id"], "timestamp": now_iso(),
    })
    await audit(tid, staff["id"], "staff.task.complete", tid_)
    return {"success": True}


@router.post("/staff-app/tasks/{tid_}/miss")
async def miss_task(tid_: str, staff: dict = Depends(get_current_staff)):
    """Mark as missed with reason (e.g., customer not home)."""
    tid = staff["tenant_id"]
    t = await db.tasks.find_one(
        {"id": tid_, "tenant_id": tid, "assigned_staff_id": staff["id"]},
        {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t["status"] not in ("pending", "in_progress"):
        raise HTTPException(400, f"Cannot miss task in '{t['status']}'")
    await db.tasks.update_one(
        {"id": tid_, "tenant_id": tid},
        {"$set": {"status": "missed", "end_time": now_iso(), "updated_at": now_iso()}},
    )
    await audit(tid, staff["id"], "staff.task.miss", tid_)
    return {"success": True}
