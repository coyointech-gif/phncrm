"""Workforce Management — Duty tracking, shifts, payroll, leaderboard, 360-profile.

Duty statuses:
  ON_DUTY_ACTIVE  – clocked in and actively moving/pinging
  ON_BREAK        – manually on break
  INACTIVE        – >5 min with no activity ping (auto)
  OFF_DUTY        – default / clocked out

Core rule: "no check-in → no task". Task assignment & completion endpoints
should call `ensure_on_duty(staff_id)` defensively.

Collection `staff_duty_sessions`:
  { id, tenant_id, staff_id, start_time, end_time,
    events: [{ts, type, gps?}], break_ms, inactive_ms, active_ms,
    last_activity_ts, status }
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone, timedelta
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from core import (
    db, get_current_user, get_current_staff, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
)
from staff_id_service import generate_staff_code

router = APIRouter(tags=["workforce"])

IDLE_THRESHOLD_SEC = 5 * 60


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso(v: Optional[str]) -> Optional[datetime]:
    if not v:
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00"))
    except Exception:
        return None


async def _get_staff_from_user(user: dict) -> Optional[dict]:
    """Find a matching field_staff for the current user. Staff token has role=staff."""
    if user.get("role") == "staff":
        return await db.field_staff.find_one({"id": user["id"]}, {"_id": 0})
    return None


async def _auto_end_field_staff_duty(tenant_id: str, staff_id: str, session: dict,
                                       reason: str) -> None:
    """Close a field-staff workforce session AND its attendance row + reset
    the live-tracking indicator. Called from _active_session when a session
    has been idle for more than IDLE_THRESHOLD_SEC, and from the logout /
    manual end-duty flows."""
    now_dt = _parse_iso(session.get("last_activity_ts")) or _utcnow()
    now = now_dt.isoformat()
    session.setdefault("events", []).append(
        {"ts": now, "type": "end_duty", "reason": reason},
    )
    session["end_time"] = now
    session = await _recalc(session)
    await db.staff_duty_sessions.update_one(
        {"id": session["id"]},
        {"$set": {"end_time": now, "status": "OFF_DUTY",
                   "events": session["events"], "break_ms": session["break_ms"],
                   "inactive_ms": session["inactive_ms"],
                   "active_ms": session["active_ms"],
                   "total_ms": session["total_ms"]}},
    )
    # Close today's attendance row (main visible state on /staff-app/me)
    today = now_dt.strftime("%Y-%m-%d")
    await db.attendance.update_one(
        {"tenant_id": tenant_id, "staff_id": staff_id, "date": today,
         "end_at": None},
        {"$set": {"end_at": now,
                    "auto_ended": True, "auto_reason": reason}},
    )
    # Reset live-tracking + field_staff.status flags
    await db.field_staff.update_one(
        {"id": staff_id, "tenant_id": tenant_id},
        {"$set": {"status": "active"}},
    )
    await db.staff_tracking.update_one(
        {"tenant_id": tenant_id, "staff_id": staff_id},
        {"$set": {"activity": "offline", "updated_at": now}},
    )


async def _active_session(tenant_id: str, staff_id: str) -> Optional[dict]:
    s = await db.staff_duty_sessions.find_one(
        {"tenant_id": tenant_id, "staff_id": staff_id, "end_time": None},
        {"_id": 0},
    )
    if not s:
        return None
    # Auto-end when idle for more than IDLE_THRESHOLD_SEC (5 min).
    last_act = _parse_iso(s.get("last_activity_ts")) or _parse_iso(s.get("start_time"))
    if last_act and s.get("status") != "ON_BREAK":
        gap = (_utcnow() - last_act).total_seconds()
        if gap > IDLE_THRESHOLD_SEC:
            await _auto_end_field_staff_duty(tenant_id, staff_id, s,
                                              reason="auto-idle")
            return None
    return s


async def _recalc(session: dict) -> dict:
    """Recompute break_ms / inactive_ms / active_ms from the event log + last_activity."""
    start = _parse_iso(session.get("start_time"))
    end = _parse_iso(session.get("end_time")) or _utcnow()
    total_ms = max(0, int((end - start).total_seconds() * 1000)) if start else 0

    break_ms = 0
    cur_break_start: Optional[datetime] = None
    for ev in session.get("events", []):
        ts = _parse_iso(ev.get("ts"))
        if not ts:
            continue
        if ev["type"] == "break_start":
            cur_break_start = ts
        elif ev["type"] == "break_end" and cur_break_start:
            break_ms += int((ts - cur_break_start).total_seconds() * 1000)
            cur_break_start = None
    if cur_break_start:  # still on break
        break_ms += int((end - cur_break_start).total_seconds() * 1000)

    # Inactive time: any gap after last_activity_ts > IDLE_THRESHOLD_SEC counts
    last_act = _parse_iso(session.get("last_activity_ts")) or start
    inactive_ms = 0
    if last_act:
        gap = (end - last_act).total_seconds()
        if gap > IDLE_THRESHOLD_SEC:
            inactive_ms += int((gap - IDLE_THRESHOLD_SEC) * 1000)
    # Inactive periods already accumulated via markers
    inactive_ms += int(session.get("inactive_ms_accum", 0) or 0)

    active_ms = max(0, total_ms - break_ms - inactive_ms)
    session["break_ms"] = break_ms
    session["inactive_ms"] = inactive_ms
    session["active_ms"] = active_ms
    session["total_ms"] = total_ms
    return session


async def ensure_on_duty(tenant_id: str, staff_id: str) -> dict:
    """Raises 403 if the staff isn't currently ON_DUTY_ACTIVE. Call this from any
    task-assignment or task-completion endpoint to enforce the no-duty-no-task rule.
    """
    s = await _active_session(tenant_id, staff_id)
    if not s:
        raise HTTPException(403, "Staff not on duty. Please start duty first.")
    if s.get("status") != "ON_DUTY_ACTIVE":
        raise HTTPException(
            403,
            f"Staff is {s.get('status', 'OFF_DUTY')} — resume duty to continue.",
        )
    return s


# ============================================================
# Duty endpoints (called from staff mobile app)
# ============================================================

class GpsIn(BaseModel):
    latitude: Optional[float] = None
    longitude: Optional[float] = None


@router.post("/workforce/duty/start")
async def start_duty(body: GpsIn, staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    sid = staff["id"]
    if await _active_session(tid, sid):
        raise HTTPException(400, "Already on duty")
    now = _utcnow().isoformat()
    doc = {
        "id": new_id(), "tenant_id": tid, "staff_id": sid,
        "start_time": now, "end_time": None,
        "events": [{"ts": now, "type": "start_duty",
                     "gps": body.model_dump(exclude_none=True) or None}],
        "last_activity_ts": now,
        "status": "ON_DUTY_ACTIVE",
        "break_ms": 0, "inactive_ms": 0, "active_ms": 0,
        "inactive_ms_accum": 0,
    }
    await db.staff_duty_sessions.insert_one(doc)
    await db.field_staff.update_one({"id": sid, "tenant_id": tid}, {"$set": {"status": "on_duty"}})
    await audit(tid, sid, "workforce.duty.start", doc["id"])
    doc.pop("_id", None)
    return doc


@router.post("/workforce/duty/break")
async def start_break(staff: dict = Depends(get_current_staff)):
    s = await _active_session(staff["tenant_id"], staff["id"])
    if not s:
        raise HTTPException(400, "No active duty session")
    if s["status"] == "ON_BREAK":
        raise HTTPException(400, "Already on break")
    now = _utcnow().isoformat()
    s["events"].append({"ts": now, "type": "break_start"})
    await db.staff_duty_sessions.update_one(
        {"id": s["id"]},
        {"$set": {"status": "ON_BREAK", "events": s["events"]}},
    )
    await audit(staff["tenant_id"], staff["id"], "workforce.duty.break", s["id"])
    return {"success": True, "status": "ON_BREAK"}


@router.post("/workforce/duty/resume")
async def resume_duty(staff: dict = Depends(get_current_staff)):
    s = await _active_session(staff["tenant_id"], staff["id"])
    if not s:
        raise HTTPException(400, "No active duty session")
    if s["status"] not in ("ON_BREAK", "INACTIVE"):
        return {"success": True, "status": s["status"]}
    now = _utcnow().isoformat()
    ev_type = "break_end" if s["status"] == "ON_BREAK" else "activity"
    s["events"].append({"ts": now, "type": ev_type})
    await db.staff_duty_sessions.update_one(
        {"id": s["id"]},
        {"$set": {"status": "ON_DUTY_ACTIVE",
                   "events": s["events"], "last_activity_ts": now}},
    )
    await audit(staff["tenant_id"], staff["id"], "workforce.duty.resume", s["id"])
    return {"success": True, "status": "ON_DUTY_ACTIVE"}


@router.post("/workforce/duty/activity")
async def heartbeat(body: GpsIn, staff: dict = Depends(get_current_staff)):
    """Staff app should call this every ~30s while active."""
    s = await _active_session(staff["tenant_id"], staff["id"])
    if not s:
        raise HTTPException(400, "No active duty session")
    now = _utcnow()
    last = _parse_iso(s.get("last_activity_ts")) or now
    gap = (now - last).total_seconds()
    upd: dict = {"last_activity_ts": now.isoformat()}
    # If gap exceeds idle threshold, accumulate and mark INACTIVE until next activity
    if s["status"] == "ON_DUTY_ACTIVE" and gap > IDLE_THRESHOLD_SEC:
        inactive_gap_ms = int((gap - IDLE_THRESHOLD_SEC) * 1000)
        upd["inactive_ms_accum"] = (s.get("inactive_ms_accum", 0) or 0) + inactive_gap_ms
    # Status flips back to active on ping (unless on break)
    if s["status"] != "ON_BREAK":
        upd["status"] = "ON_DUTY_ACTIVE"
    await db.staff_duty_sessions.update_one({"id": s["id"]}, {"$set": upd})
    return {"success": True, "status": upd.get("status", s["status"])}


@router.post("/workforce/duty/end")
async def end_duty(body: GpsIn, staff: dict = Depends(get_current_staff)):
    s = await _active_session(staff["tenant_id"], staff["id"])
    if not s:
        raise HTTPException(400, "No active duty session")
    now = _utcnow().isoformat()
    s["events"].append({"ts": now, "type": "end_duty",
                         "gps": body.model_dump(exclude_none=True) or None})
    s["end_time"] = now
    s = await _recalc(s)
    await db.staff_duty_sessions.update_one(
        {"id": s["id"]},
        {"$set": {"end_time": now, "status": "OFF_DUTY",
                   "events": s["events"],
                   "break_ms": s["break_ms"], "inactive_ms": s["inactive_ms"],
                   "active_ms": s["active_ms"], "total_ms": s["total_ms"]}},
    )
    await db.field_staff.update_one(
        {"id": staff["id"], "tenant_id": staff["tenant_id"]},
        {"$set": {"status": "active"}},
    )
    await audit(staff["tenant_id"], staff["id"], "workforce.duty.end", s["id"],
                meta={"active_ms": s["active_ms"], "total_ms": s["total_ms"]})
    s.pop("_id", None)
    return s


@router.get("/workforce/duty/current")
async def current_session(staff: dict = Depends(get_current_staff)):
    """Return the current/active session for the logged-in staff (or None)."""
    s = await _active_session(staff["tenant_id"], staff["id"])
    if not s:
        return None
    return await _recalc(s)


# ============================================================
# Shift scheduler
# ============================================================

class ShiftIn(BaseModel):
    staff_id: str
    day_of_week: int = Field(ge=0, le=6)  # 0=Monday..6=Sunday
    start_time: str = "09:00"
    end_time: str = "17:00"


@router.get("/workforce/shifts")
async def list_shifts(staff_id: Optional[str] = None,
                       user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if staff_id:
        q["staff_id"] = staff_id
    return await db.staff_shifts.find(q, {"_id": 0}).to_list(2000)


@router.post("/workforce/shifts")
async def upsert_shift(body: ShiftIn,
                        user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    q = {"tenant_id": user["tenant_id"], "staff_id": body.staff_id, "day_of_week": body.day_of_week}
    doc = {**q, "start_time": body.start_time, "end_time": body.end_time,
           "updated_at": now_iso()}
    await db.staff_shifts.update_one(q, {"$set": doc, "$setOnInsert": {"id": new_id()}}, upsert=True)
    await audit(user["tenant_id"], user["id"], "workforce.shift.upsert", body.staff_id,
                meta={"day": body.day_of_week})
    return {"success": True}


@router.delete("/workforce/shifts/{sid}")
async def delete_shift(sid: str,
                        user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    await db.staff_shifts.delete_one({"id": sid, "tenant_id": user["tenant_id"]})
    return {"success": True}


# ============================================================
# Performance / Leaderboard / Payroll
# ============================================================

@router.get("/workforce/leaderboard")
async def leaderboard(period: str = "monthly",
                       user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    now = _utcnow()
    if period == "daily":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "weekly":
        start = (now - timedelta(days=7)).replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "yearly":
        start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    else:
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    from_iso = start.isoformat()
    to_iso = now.isoformat()

    # Aggregate invoices billed per staff
    inv_pipeline = [
        {"$match": {"tenant_id": tid, "created_at": {"$gte": from_iso, "$lte": to_iso},
                     "created_by": {"$ne": None}}},
        {"$group": {"_id": "$created_by",
                     "invoice_count": {"$sum": 1},
                     "billed_total": {"$sum": "$total"}}},
    ]
    inv_by = {}
    async for r in db.invoices.aggregate(inv_pipeline):
        inv_by[r["_id"]] = r

    tasks_pipeline = [
        {"$match": {"tenant_id": tid, "status": "completed",
                     "end_time": {"$gte": from_iso, "$lte": to_iso}}},
        {"$group": {"_id": "$assigned_staff_id", "tasks_done": {"$sum": 1}}},
    ]
    tasks_by = {}
    async for r in db.tasks.aggregate(tasks_pipeline):
        tasks_by[r["_id"]] = r

    staff = await db.field_staff.find({"tenant_id": tid}, {"_id": 0}).to_list(2000)
    rows = []
    for s in staff:
        sid = s["id"]
        inv = inv_by.get(sid, {})
        tk = tasks_by.get(sid, {})
        rows.append({
            "staff_id": sid,
            "name": s.get("name"),
            "staff_code": s.get("staff_code"),
            "role": s.get("role"),
            "invoices": int(inv.get("invoice_count", 0) or 0),
            "billed_total": round(float(inv.get("billed_total", 0) or 0), 2),
            "tasks_done": int(tk.get("tasks_done", 0) or 0),
            "score": (int(tk.get("tasks_done", 0) or 0) * 10)
                      + float(inv.get("billed_total", 0) or 0) / 100,
        })
    rows.sort(key=lambda r: (-r["score"], r["name"] or ""))
    return {"period": period, "from": from_iso, "to": to_iso, "rows": rows}


class PayrollQuery(BaseModel):
    month: Optional[str] = None  # "YYYY-MM"; defaults to current month


@router.get("/workforce/staff/{sid}/payroll")
async def payroll(sid: str, month: Optional[str] = None,
                   user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    tid = user["tenant_id"]
    staff = await db.field_staff.find_one({"id": sid, "tenant_id": tid}, {"_id": 0})
    if not staff:
        raise HTTPException(404, "Staff not found")
    now = _utcnow()
    if month:
        y, m = map(int, month.split("-"))
    else:
        y, m = now.year, now.month
    start = datetime(y, m, 1, tzinfo=timezone.utc)
    end = (datetime(y + (m == 12), (m % 12) + 1, 1, tzinfo=timezone.utc)
            if m <= 12 else datetime(y + 1, 1, 1, tzinfo=timezone.utc))
    from_iso, to_iso = start.isoformat(), end.isoformat()
    sessions = await db.staff_duty_sessions.find(
        {"tenant_id": tid, "staff_id": sid,
         "start_time": {"$gte": from_iso, "$lt": to_iso},
         "end_time": {"$ne": None}},
        {"_id": 0},
    ).to_list(1000)
    active_ms = sum(int(s.get("active_ms") or 0) for s in sessions)
    active_hours = round(active_ms / 3_600_000, 2)
    hourly_rate = float(staff.get("hourly_rate") or 0)
    base_salary = float(staff.get("base_salary") or 0)

    # OT / UT calculation using daily_hours (per-staff override → tenant default → 8)
    tenant = await db.tenants.find_one({"id": tid}, {"_id": 0}) or {}
    tenant_default = float(tenant.get("default_daily_hours") or 8.0)
    daily_hours = float(staff.get("daily_hours") or tenant_default)

    # Bucket active hours per calendar day → sum over/under deviation
    by_day: dict = {}
    for s in sessions:
        day = (s.get("start_time") or "")[:10]
        by_day[day] = by_day.get(day, 0.0) + (int(s.get("active_ms") or 0) / 3_600_000.0)
    ot_hours = round(sum(max(0.0, h - daily_hours) for h in by_day.values()), 2)
    ut_hours = round(sum(max(0.0, daily_hours - h) for h in by_day.values() if h > 0), 2)
    days_worked = len([h for h in by_day.values() if h > 0])
    expected_hours = round(days_worked * daily_hours, 2)

    hours_pay = round(active_hours * hourly_rate, 2)
    # Incentive = ₹10/task completed
    tasks_done = await db.tasks.count_documents({
        "tenant_id": tid, "assigned_staff_id": sid, "status": "completed",
        "end_time": {"$gte": from_iso, "$lt": to_iso},
    })
    incentive = tasks_done * 10.0
    # OT bonus: 1.5× hourly for OT hours on top of regular hours_pay
    ot_bonus = round(ot_hours * hourly_rate * 0.5, 2)  # 0.5× extra = total 1.5× for OT
    gross = round(base_salary + hours_pay + incentive + ot_bonus, 2)
    return {
        "staff_id": sid, "name": staff.get("name"), "staff_code": staff.get("staff_code"),
        "month": f"{y:04d}-{m:02d}",
        "sessions": len(sessions),
        "days_worked": days_worked,
        "daily_hours_expected": daily_hours,
        "expected_hours": expected_hours,
        "active_hours": active_hours,
        "ot_hours": ot_hours,
        "ut_hours": ut_hours,
        "hourly_rate": hourly_rate,
        "base_salary": base_salary,
        "hours_pay": hours_pay,
        "ot_bonus": ot_bonus,
        "tasks_done": tasks_done,
        "incentive": incentive,
        "gross": gross,
    }


# ============================================================
# 360 Profile
# ============================================================

@router.get("/workforce/staff/{sid}/profile")
async def staff_profile(sid: str, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    staff = await db.field_staff.find_one({"id": sid, "tenant_id": tid}, {"_id": 0})
    if not staff:
        raise HTTPException(404, "Staff not found")
    # Current session
    current = await _active_session(tid, sid)
    if current:
        current = await _recalc(current)
        current.pop("events", None)
    # Task stats
    done = await db.tasks.count_documents({"tenant_id": tid, "assigned_staff_id": sid, "status": "completed"})
    pending = await db.tasks.count_documents({"tenant_id": tid, "assigned_staff_id": sid, "status": "pending"})
    missed = await db.tasks.count_documents({"tenant_id": tid, "assigned_staff_id": sid, "status": "missed"})
    # Attendance (last 30 days)
    since = (_utcnow() - timedelta(days=30)).isoformat()
    attendance = await db.attendance.find(
        {"tenant_id": tid, "staff_id": sid, "date": {"$gte": since[:10]}},
        {"_id": 0},
    ).sort("date", -1).to_list(60)
    # Last 5 sessions
    last_sessions = await db.staff_duty_sessions.find(
        {"tenant_id": tid, "staff_id": sid},
        {"_id": 0, "events": 0},
    ).sort("start_time", -1).to_list(5)
    # Shifts
    shifts = await db.staff_shifts.find({"tenant_id": tid, "staff_id": sid}, {"_id": 0}).to_list(10)
    # Recent audit
    audits = await db.audit_logs.find(
        {"tenant_id": tid, "actor_id": sid},
        {"_id": 0},
    ).sort("timestamp", -1).to_list(25)
    return {
        "staff": staff,
        "current_session": current,
        "tasks": {"completed": done, "pending": pending, "missed": missed},
        "attendance": attendance,
        "sessions": last_sessions,
        "shifts": shifts,
        "audit": audits,
    }


# ============================================================
# Device control
# ============================================================

class DeviceIn(BaseModel):
    device_id: Optional[str] = None


@router.post("/workforce/staff/{sid}/device/reset")
async def reset_device(sid: str,
                        user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    await db.field_staff.update_one(
        {"id": sid, "tenant_id": user["tenant_id"]},
        {"$set": {"device_id": None}},
    )
    await audit(user["tenant_id"], user["id"], "workforce.device.reset", sid)
    return {"success": True}


# ============================================================
# Attendance enhancement (check-in with selfie + GPS)
# ============================================================

class CheckinIn(BaseModel):
    selfie_base64: Optional[str] = None  # small dataURL; stored as-is for now
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    note: Optional[str] = None


@router.post("/workforce/attendance/checkin")
async def checkin(body: CheckinIn, staff: dict = Depends(get_current_staff)):
    today = _utcnow().strftime("%Y-%m-%d")
    existing = await db.attendance.find_one(
        {"tenant_id": staff["tenant_id"], "staff_id": staff["id"], "date": today},
        {"_id": 0},
    )
    if existing and existing.get("checkin_ts"):
        return existing
    now = _utcnow().isoformat()
    doc = existing or {
        "id": new_id(), "tenant_id": staff["tenant_id"],
        "staff_id": staff["id"], "date": today,
    }
    doc.update({"checkin_ts": now, "checkin_gps": {"latitude": body.latitude,
                                                      "longitude": body.longitude},
                 "checkin_selfie": body.selfie_base64, "checkin_note": body.note,
                 "status": "present"})
    await db.attendance.update_one(
        {"tenant_id": staff["tenant_id"], "staff_id": staff["id"], "date": today},
        {"$set": doc}, upsert=True,
    )
    await audit(staff["tenant_id"], staff["id"], "workforce.attendance.checkin", doc["id"])
    doc.pop("_id", None)
    return doc


@router.post("/workforce/attendance/checkout")
async def checkout(body: CheckinIn, staff: dict = Depends(get_current_staff)):
    today = _utcnow().strftime("%Y-%m-%d")
    now = _utcnow().isoformat()
    existing = await db.attendance.find_one(
        {"tenant_id": staff["tenant_id"], "staff_id": staff["id"], "date": today},
        {"_id": 0},
    )
    if not existing:
        raise HTTPException(400, "No check-in today")
    await db.attendance.update_one(
        {"id": existing["id"]},
        {"$set": {"checkout_ts": now,
                   "checkout_gps": {"latitude": body.latitude, "longitude": body.longitude}}},
    )
    await audit(staff["tenant_id"], staff["id"], "workforce.attendance.checkout", existing["id"])
    return {"success": True}


# ============================================================
# Bulk CSV import
# ============================================================

@router.get("/workforce/staff/template")
async def staff_template(user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["name", "phone", "email", "role", "hourly_rate", "base_salary", "daily_hours"])
    w.writerow(["Ravi Kumar", "9876500001", "ravi@example.com", "field_staff", 40, 0, 8])
    w.writerow(["Manju S", "9876500002", "manju@example.com", "field_staff", 50, 0, 8])
    w.writerow(["Priya R", "9876500003", "priya@example.com", "supervisor", 0, 18000, 9])
    return StreamingResponse(io.BytesIO(buf.getvalue().encode("utf-8")),
                              media_type="text/csv",
                              headers={"Content-Disposition": 'attachment; filename="staff_template.csv"'})


@router.post("/workforce/staff/import")
async def staff_import(file: UploadFile = File(...),
                        user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    raw = (await file.read()).decode("utf-8", errors="replace")
    reader = csv.DictReader(io.StringIO(raw))
    tid = user["tenant_id"]
    created = 0
    updated = 0
    errors: list = []
    for i, row in enumerate(reader, start=2):
        try:
            name = (row.get("name") or "").strip()
            phone = (row.get("phone") or "").strip()
            if not name or not phone:
                raise ValueError("name and phone required")
            role = (row.get("role") or "field_staff").strip().lower()
            if role in ("collector", "driver"):
                role = "field_staff"
            if role not in ("field_staff", "supervisor"):
                raise ValueError("role must be field_staff|supervisor")
            existing = await db.field_staff.find_one(
                {"tenant_id": tid, "phone": phone}, {"_id": 0}
            )
            doc = {
                "tenant_id": tid, "name": name, "phone": phone,
                "email": (row.get("email") or "").strip() or None,
                "role": role,
                "hourly_rate": float(row.get("hourly_rate") or 0),
                "base_salary": float(row.get("base_salary") or 0),
                "daily_hours": float(row["daily_hours"]) if row.get("daily_hours") else None,
                "status": "active",
            }
            if existing:
                await db.field_staff.update_one(
                    {"id": existing["id"]}, {"$set": {**doc, "updated_at": now_iso()}},
                )
                updated += 1
            else:
                doc["id"] = new_id()
                doc["staff_code"] = await generate_staff_code(tid, role)
                doc["created_at"] = now_iso()
                await db.field_staff.insert_one(doc)
                created += 1
        except Exception as e:
            errors.append({"row": i, "error": str(e)})
    await audit(tid, user["id"], "workforce.staff.import",
                meta={"created": created, "updated": updated, "errors": len(errors)})
    return {"created": created, "updated": updated, "errors": errors}
