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
from core import SafeCsvWriter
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
    # Iter 170 — auto-end on inactivity was removed at user request; a
    # duty session now stays open until the staff explicitly ends it or
    # a supervisor closes it via the admin panel. `inactive_ms` is still
    # accumulated so payroll can see idle gaps.
    return await db.staff_duty_sessions.find_one(
        {"tenant_id": tenant_id, "staff_id": staff_id, "end_time": None},
        {"_id": 0},
    )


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
    w = SafeCsvWriter(buf)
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


# ============================================================
# =====  ITER 103 · REPORTS & PERFORMANCE TRACKING  ==========
# ============================================================
# Provides:
#   1. Break-and-activity report as CSV + PDF (date-range / month)
#   2. Per-staff performance aggregation across every business
#      domain (customers, tickets, SRs, invoices, bags, chats,
#      leads, waste pickups).

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.lib import colors as _rl_colors
from reportlab.lib.enums import TA_LEFT
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
)


def _parse_date(s: Optional[str], default: datetime) -> datetime:
    if not s:
        return default
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return default


def _month_bounds(month: str) -> tuple:
    """month = 'YYYY-MM' → (start_iso, end_iso)."""
    y, m = map(int, month.split("-"))
    start = datetime(y, m, 1, tzinfo=timezone.utc)
    end = datetime(y + (m // 12), (m % 12) + 1, 1, tzinfo=timezone.utc)
    return start, end


# Audit-log action codes that count as a "login" / "logout".  Anything that
# begins the staff's working day (auth OTP verify, mobile auth login, staff
# app login, or explicit duty start) is treated as a login; anything that
# terminates the day (logout endpoints or duty end) is treated as a logout.
_LOGIN_ACTIONS = {
    "auth.login", "auth.login.otp_verified",
    "staff.login", "workforce.duty.start", "my_duty.start",
}
_LOGOUT_ACTIONS = {
    "auth.logout", "staff.logout", "workforce.duty.end", "my_duty.end",
}
SUMMARY_CUSTOMERS = "__customers__"
SUMMARY_SYSTEM = "__system__"


def _is_login_action(a: str) -> bool:
    if not a:
        return False
    if a in _LOGIN_ACTIONS:
        return True
    return a.startswith("mobile_auth.") and a.endswith(".password_login")


def _is_logout_action(a: str) -> bool:
    if not a:
        return False
    if a in _LOGOUT_ACTIONS:
        return True
    return a.startswith("mobile_auth.") and a.endswith(".logout")


def _login_logout_from_logs(logs: List[dict]) -> dict:
    """Scan audit logs and return per-user attendance boundaries.

    Result:
      {
        user_id: {
          "first_login":  "<earliest login ISO>"  | None,
          "last_logout":  "<latest logout ISO>"   | None,
          "dates":        ["YYYY-MM-DD", ...],     # unique sorted
          "per_day": {
            "YYYY-MM-DD": {"first_login": iso|None, "last_logout": iso|None}
          }
        }
      }
    """
    out: dict = {}
    for l in logs:
        uid = l.get("user_id")
        ts = l.get("timestamp") or ""
        action = l.get("action") or ""
        if not uid or not ts:
            continue
        is_in = _is_login_action(action)
        is_out = _is_logout_action(action)
        if not (is_in or is_out):
            continue
        date = ts[:10]
        cell = out.setdefault(uid, {"first_login": None, "last_logout": None,
                                      "dates": set(), "per_day": {}})
        cell["dates"].add(date)
        day = cell["per_day"].setdefault(date,
                                          {"first_login": None, "last_logout": None})
        if is_in:
            if not cell["first_login"] or ts < cell["first_login"]:
                cell["first_login"] = ts
            if not day["first_login"] or ts < day["first_login"]:
                day["first_login"] = ts
        if is_out:
            if not cell["last_logout"] or ts > cell["last_logout"]:
                cell["last_logout"] = ts
            if not day["last_logout"] or ts > day["last_logout"]:
                day["last_logout"] = ts
    for uid, c in out.items():
        c["dates"] = sorted(c["dates"])
    return out


def _fmt_ts_short(iso: Optional[str]) -> str:
    """Render an ISO timestamp as `MM-DD HH:MM` for tight PDF columns."""
    if not iso:
        return "—"
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return dt.strftime("%d %b · %H:%M")
    except Exception:
        return iso[:16].replace("T", " ")


def _fmt_time_only(iso: Optional[str]) -> str:
    if not iso:
        return "—"
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return dt.strftime("%H:%M")
    except Exception:
        return iso[11:16] if len(iso) >= 16 else iso


async def _aggregate_activity(tid: str, start: datetime, end: datetime,
                                user_id: Optional[str] = None) -> dict:
    """Cross-collection activity roll-up used by both the workforce
    report PDF and the performance tracking page."""
    q_range = {"$gte": start.isoformat(), "$lt": end.isoformat()}
    match = {"tenant_id": tid, "timestamp": q_range}
    if user_id:
        match["user_id"] = user_id

    # Grouped audit-log counts per user_id + action
    pipe = [
        {"$match": match},
        {"$group": {"_id": {"user_id": "$user_id", "action": "$action"},
                     "n": {"$sum": 1}}},
    ]
    rows = await db.audit_logs.aggregate(pipe).to_list(20000)

    # Bucket the raw actions into human-friendly headings so the UI
    # doesn't need to know every single audit code.
    # Iter 220c — matchers now line up with the audit codes actually
    # emitted by the codebase (see `db.audit_logs` in prod). Previously
    # several buckets were empty because the matcher used a bare
    # `invoice.create` / `payment.verify` etc. that nothing writes.
    BUCKETS = [
        ("Customers added",        lambda a: a == "customer.create"),
        ("Customers edited",       lambda a: a == "customer.update"),
        ("Customers verified",     lambda a: a in {
            "customer.verify", "customer.approve",
            "customer.verify.active", "customer.verify.approved",
        }),
        ("Service requests created", lambda a: a in {
            "sr.create", "service_request.create", "service_request.auto_generate",
            "service_request.auto_schedule",
        }),
        ("Service requests assigned", lambda a: a in {
            "sr.assign", "service_request.assign", "service_request.reassign",
            "service_request.schedule", "service_request.reschedule",
            "assignments.quick_edit",
        }),
        ("Invoices generated",     lambda a: a in {
            "invoice.create", "invoice.generate",
            "finance.invoice.create", "finance.invoice.from_request",
            "staff.pos.invoice_create",
        }),
        ("Invoices approved",      lambda a: a in {
            "invoice.approve",
            "finance.invoice.finalize_draft", "finance.invoice.approve",
        }),
        ("Payments verified",      lambda a: a in {
            "payment.verify", "payment.confirm",
            "finance.payment.manual_verify", "finance.payment.demo_confirm",
            "razorpay.public.captured",
        }),
        ("Bags distributed",       lambda a: a in {
            "bag.distribute", "bag.assign", "qr.assign",
            "qr.bags.assign-range", "staff.qr.collect_bulk", "staff.qr.collect",
        }),
        ("Tickets created",        lambda a: a in {
            "crm.ticket.create", "ticket.create",
        }),
        ("Leads created",          lambda a: a in {
            "chat.lead.create", "lead.create", "lead.convert",
        }),
        ("Chats handled",          lambda a: a in {
            "chat.assign", "chat.reply", "chat.close",
        }),
        ("Waste pickups",          lambda a: a in {
            "pickup.complete", "sr.complete",
            "service_request.complete", "staff.task.complete",
            "staff.task.complete_with_invoice",
        }),
    ]

    per_user: dict = {}
    for r in rows:
        uid = r["_id"].get("user_id") or "unknown"
        action = r["_id"].get("action") or "?"
        cell = per_user.setdefault(uid, {"actions": {}, "buckets": {b[0]: 0 for b in BUCKETS}, "total": 0})
        cell["actions"][action] = cell["actions"].get(action, 0) + r["n"]
        cell["total"] += r["n"]
        for label, matcher in BUCKETS:
            if matcher(action):
                cell["buckets"][label] += r["n"]

    # Hydrate names: office users → field staff; customers / system merge into summary rows.
    ids = [u for u in per_user.keys() if u and u != "unknown"]
    umap = {u["id"]: u async for u in db.users.find(
        {"tenant_id": tid, "id": {"$in": ids}}, {"_id": 0, "id": 1, "name": 1, "role": 1, "email": 1})}
    rest = [u for u in ids if u not in umap]
    if rest:
        async for f in db.field_staff.find({"tenant_id": tid, "id": {"$in": rest}},
                                           {"_id": 0, "id": 1, "name": 1, "phone": 1}):
            umap[f["id"]] = {"name": f.get("name") or f"Staff · {(f.get('phone') or '')[-4:]}",
                             "role": "field_staff"}
    rest = [u for u in rest if u not in umap]
    cust_ids = set()
    if rest:
        cust_ids = {c["id"] async for c in db.customers.find(
            {"tenant_id": tid, "id": {"$in": rest}}, {"_id": 0, "id": 1})}
    summary = {
        SUMMARY_CUSTOMERS: {"name": "Customers (self-service)", "role": "summary"},
        SUMMARY_SYSTEM: {"name": "System / online payments", "role": "summary"},
    }
    merged: dict = {}
    for uid, cell in per_user.items():
        if uid not in umap:
            key = SUMMARY_CUSTOMERS if uid in cust_ids else SUMMARY_SYSTEM
            m = merged.setdefault(key, {"actions": {}, "buckets": {b[0]: 0 for b in BUCKETS},
                                        "total": 0, "members": 0})
            m["members"] += 1
            m["total"] += cell["total"]
            for k, v in cell["actions"].items():
                m["actions"][k] = m["actions"].get(k, 0) + v
            for k, v in cell["buckets"].items():
                m["buckets"][k] += v
    result = []
    for uid, cell in per_user.items():
        if uid in umap:
            u = umap[uid]
            result.append({"user_id": uid, "name": u.get("name"), "role": u.get("role"),
                           "email": u.get("email"), "buckets": cell["buckets"],
                           "total": cell["total"], "actions": cell["actions"]})
    result.sort(key=lambda r: r["total"], reverse=True)
    for key in (SUMMARY_CUSTOMERS, SUMMARY_SYSTEM):
        if key in merged:
            m = merged[key]
            result.append({"user_id": key, **summary[key], "email": None, "is_summary": True,
                           "members": m["members"], "buckets": m["buckets"],
                           "total": m["total"], "actions": m["actions"]})
    return {"bucket_labels": [b[0] for b in BUCKETS], "rows": result}


async def _staff_time_totals(tid: str, start: datetime, end: datetime,
                              user_id: Optional[str] = None) -> dict:
    """Duty time per person from office (user_duty_sessions) and field
    (staff_duty_sessions) sessions overlapping the window, with per-day
    start / end / last-activity used for attendance."""
    from office_staff_routes import _recalc as _office_recalc
    win = {"start_time": {"$lt": end.isoformat()},
           "$or": [{"end_time": None}, {"end_time": {"$gte": start.isoformat()}}]}
    by_user: dict = {}
    for coll, key, recalc in ((db.user_duty_sessions, "user_id", _office_recalc),
                              (db.staff_duty_sessions, "staff_id", _recalc)):
        q = {"tenant_id": tid, **win}
        if user_id:
            q[key] = user_id
        async for s in coll.find(q, {"_id": 0}).limit(5000):
            if not s.get("end_time"):
                s = await recalc(s)
            uid = s.get(key) or "unknown"
            cell = by_user.setdefault(uid, {"active_ms": 0, "break_ms": 0, "inactive_ms": 0,
                                            "days": set(), "per_day": {}})
            cell["active_ms"] += s.get("active_ms", 0) or 0
            cell["break_ms"] += s.get("break_ms", 0) or 0
            cell["inactive_ms"] += s.get("inactive_ms", 0) or 0
            day = (s.get("start_time") or "")[:10]
            if not day:
                continue
            cell["days"].add(day)
            d = cell["per_day"].setdefault(day, {"start": None, "end": None, "last_activity": None})
            st, en, la = s.get("start_time"), s.get("end_time"), s.get("last_activity_ts")
            if st and (not d["start"] or st < d["start"]):
                d["start"] = st
            if en and (not d["end"] or en > d["end"]):
                d["end"] = en
            if la and (not d["last_activity"] or la > d["last_activity"]):
                d["last_activity"] = la
    for c in by_user.values():
        c["days"] = len(c["days"])
    return by_user


@router.get("/workforce/report/activity")
async def workforce_activity_report(
    user_id: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    month: Optional[str] = None,
    format: str = "json",           # json | csv | pdf
    user: dict = Depends(get_current_user),
):
    """Break-and-activity report over an arbitrary date range or
    a specific YYYY-MM month. Returns raw audit rows + per-user
    time totals. Format json (default), csv, or pdf."""
    tid = user["tenant_id"]
    if month:
        start, end = _month_bounds(month)
        label = month
    else:
        now = datetime.now(timezone.utc)
        start = _parse_date(start_date, now.replace(day=1, hour=0, minute=0, second=0, microsecond=0))
        end = _parse_date(end_date, now)
        # end is inclusive in intent — bump one day for the range query
        end = end.replace(hour=23, minute=59, second=59)
        label = f"{start.date().isoformat()} → {end.date().isoformat()}"

    q = {"tenant_id": tid,
         "timestamp": {"$gte": start.isoformat(), "$lt": end.isoformat()}}
    if user_id:
        q["user_id"] = user_id
    logs = await db.audit_logs.find(q, {"_id": 0}) \
        .sort("timestamp", 1).to_list(100000)

    time_totals = await _staff_time_totals(tid, start, end, user_id)
    activity = await _aggregate_activity(tid, start, end, user_id)
    attendance = _login_logout_from_logs(logs)

    if format == "json":
        return {"label": label, "logs": logs, "time_totals": time_totals,
                "activity": activity, "attendance": attendance}

    if format == "csv":
        buf = io.StringIO()
        w = SafeCsvWriter(buf)
        w.writerow(["Timestamp", "User", "Action", "Target", "Meta"])
        umap = {r["user_id"]: r["name"] for r in activity["rows"]}
        for l in logs:
            w.writerow([
                l.get("timestamp", "")[:19],
                umap.get(l.get("user_id")) or l.get("user_id") or "—",
                l.get("action", ""),
                l.get("target", "") or "",
                str(l.get("meta") or "")[:200],
            ])
        safe = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in label)
        return StreamingResponse(
            iter([buf.getvalue()]), media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="activity_{safe}.csv"'},
        )

    # ---- PDF ----
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=1.5 * cm,
                              bottomMargin=1.5 * cm, leftMargin=1.5 * cm,
                              rightMargin=1.5 * cm)
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="H", fontSize=16, spaceAfter=6,
                                textColor=_rl_colors.HexColor("#2D5A27")))
    styles.add(ParagraphStyle(name="Sub", fontSize=10, spaceAfter=12,
                                textColor=_rl_colors.HexColor("#5C5A55")))
    styles.add(ParagraphStyle(name="Sect", fontSize=12, spaceAfter=6,
                                textColor=_rl_colors.HexColor("#1A3317"), spaceBefore=10))
    story = []
    tenant_name = os.environ.get("TENANT_DISPLAY_NAME", "Rescigo Health")
    story.append(Paragraph(f"{tenant_name} · Staff Activity Report", styles["H"]))
    story.append(Paragraph(f"Period · {label}", styles["Sub"]))

    # Section 1 — daily time totals
    story.append(Paragraph("Working hours &amp; break totals", styles["Sect"]))
    # Merge the users that appear in workforce sessions with anyone who
    # only shows up in audit-log login/logout events so the operator can
    # still see attendance boundaries even if a session record is missing.
    all_uids = set(time_totals.keys()) | set(attendance.keys())
    if not all_uids:
        story.append(Paragraph("<i>No workforce sessions in this window.</i>", styles["Sub"]))
    else:
        umap = {r["user_id"]: r for r in activity["rows"]}
        tt_data = [["Staff", "Role", "Days", "First login", "Last logout",
                     "Working hrs", "Break mins", "Idle mins"]]
        # Sort by active_ms desc, users without a session go to the bottom.
        def _sort_key(uid: str):
            c = time_totals.get(uid, {})
            return c.get("active_ms", 0)
        for uid in sorted(all_uids, key=_sort_key, reverse=True):
            c = time_totals.get(uid, {"active_ms": 0, "break_ms": 0,
                                       "inactive_ms": 0, "days": 0})
            att = attendance.get(uid, {})
            u = umap.get(uid, {})
            days_val = c.get("days") or len(att.get("dates") or [])
            tt_data.append([
                u.get("name") or uid[:8],
                (u.get("role") or "—").replace("_", " "),
                str(days_val),
                _fmt_ts_short(att.get("first_login")),
                _fmt_ts_short(att.get("last_logout")),
                f'{c.get("active_ms", 0) / 3600000:.1f}',
                f'{c.get("break_ms", 0) / 60000:.0f}',
                f'{c.get("inactive_ms", 0) / 60000:.0f}',
            ])
        t = Table(tt_data, hAlign="LEFT",
                   colWidths=[3.2*cm, 2.2*cm, 1.1*cm, 2.6*cm, 2.6*cm,
                              2.0*cm, 2.0*cm, 2.0*cm])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), _rl_colors.HexColor("#EDF7EA")),
            ("TEXTCOLOR",  (0, 0), (-1, 0), _rl_colors.HexColor("#1A3317")),
            ("FONTNAME",   (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE",   (0, 0), (-1, -1), 7.5),
            ("GRID",       (0, 0), (-1, -1), 0.25, _rl_colors.HexColor("#E5E2D9")),
            ("ALIGN",      (2, 1), (2, -1), "RIGHT"),
            ("ALIGN",      (5, 1), (-1, -1), "RIGHT"),
            ("VALIGN",     (0, 0), (-1, -1), "MIDDLE"),
        ]))
        story.append(t)

    # Section 1b — per-day attendance breakdown (dates + first login + last logout)
    if attendance:
        story.append(Spacer(1, 0.4 * cm))
        story.append(Paragraph("Daily attendance — first login &amp; last logout",
                                styles["Sect"]))
        umap_names = {r["user_id"]: r.get("name") for r in activity["rows"]}
        # Also pick up names from users, field_staff and customers so unknown
        # entries in the daily breakdown surface meaningful names.
        missing = [uid for uid in attendance.keys()
                    if not umap_names.get(uid) or umap_names.get(uid) == "Unknown user"]
        if missing:
            more_users = await db.users.find(
                {"tenant_id": tid, "id": {"$in": missing}},
                {"_id": 0, "id": 1, "name": 1},
            ).to_list(1000)
            for m in more_users:
                if m.get("name"):
                    umap_names[m["id"]] = m["name"]
            still = [uid for uid in missing if not umap_names.get(uid) or umap_names.get(uid) == "Unknown user"]
            if still:
                more_staff = await db.field_staff.find(
                    {"tenant_id": tid, "id": {"$in": still}},
                    {"_id": 0, "id": 1, "name": 1, "phone": 1},
                ).to_list(1000)
                for m in more_staff:
                    if m.get("name") or m.get("phone"):
                        umap_names[m["id"]] = m.get("name") or f"Staff · {m.get('phone', '')[-4:]}"
        day_rows = [["Staff", "Date", "First login", "Last logout"]]
        # Order: staff (by name) → date asc
        ordered = sorted(
            attendance.items(),
            key=lambda kv: (umap_names.get(kv[0]) or kv[0]).lower(),
        )
        for uid, att in ordered:
            name = umap_names.get(uid) or (uid or "?")[:8]
            for date in att.get("dates", []):
                day = att["per_day"].get(date, {})
                day_rows.append([
                    name, date,
                    _fmt_time_only(day.get("first_login")),
                    _fmt_time_only(day.get("last_logout")),
                ])
        if len(day_rows) > 1:
            dt = Table(day_rows, hAlign="LEFT", repeatRows=1,
                        colWidths=[5.0*cm, 3.0*cm, 3.0*cm, 3.0*cm])
            dt.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), _rl_colors.HexColor("#F0F7EE")),
                ("FONTNAME",   (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE",   (0, 0), (-1, -1), 8),
                ("GRID",       (0, 0), (-1, -1), 0.25, _rl_colors.HexColor("#E5E2D9")),
                ("ALIGN",      (2, 1), (-1, -1), "CENTER"),
            ]))
            story.append(dt)

    # Section 2 — activity buckets per staff
    story.append(PageBreak())
    story.append(Paragraph("Activities performed", styles["Sect"]))
    if not activity["rows"]:
        story.append(Paragraph("<i>No audited activities in this window.</i>", styles["Sub"]))
    else:
        labels = activity["bucket_labels"]
        head = ["Staff"] + [_l[:10] for _l in labels] + ["Total"]
        data = [head]
        for r in activity["rows"][:60]:
            row = [r["name"] or (r["user_id"] or "?")[:8]]
            for l in labels:
                v = r["buckets"].get(l, 0)
                row.append(str(v) if v else "")
            row.append(str(r["total"]))
            data.append(row)
        t = Table(data, hAlign="LEFT", repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), _rl_colors.HexColor("#DDE7F1")),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 7),
            ("GRID", (0, 0), (-1, -1), 0.25, _rl_colors.HexColor("#E5E2D9")),
            ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
        ]))
        story.append(t)

    # Section 3 — raw log tail (last 200)
    story.append(PageBreak())
    story.append(Paragraph("Recent activity trail (latest 200)", styles["Sect"]))
    umap = {r["user_id"]: r["name"] for r in activity["rows"]}
    trail = [["When", "Staff", "Action", "Target"]]
    for l in logs[-200:][::-1]:
        trail.append([
            l.get("timestamp", "")[:19],
            umap.get(l.get("user_id")) or (l.get("user_id") or "—")[:12],
            l.get("action", ""),
            (l.get("target", "") or "")[:32],
        ])
    if len(trail) > 1:
        t = Table(trail, hAlign="LEFT", colWidths=[3.4*cm, 3.5*cm, 4.5*cm, 5.5*cm])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), _rl_colors.HexColor("#F0F7EE")),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 7),
            ("GRID", (0, 0), (-1, -1), 0.25, _rl_colors.HexColor("#E5E2D9")),
        ]))
        story.append(t)

    doc.build(story)
    buf.seek(0)
    safe = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in label)
    return StreamingResponse(
        iter([buf.getvalue()]), media_type="application/pdf",
        headers={"Content-Disposition":
                  f'attachment; filename="activity_{safe}.pdf"'},
    )


@router.get("/workforce/performance")
async def workforce_performance(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    month: Optional[str] = None,
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)),
):
    """Performance tracking — per-staff activity counts + time totals
    in the same JSON envelope. Powers the /workforce/performance UI."""
    tid = user["tenant_id"]
    if month:
        start, end = _month_bounds(month)
        label = month
    else:
        now = datetime.now(timezone.utc)
        start = _parse_date(start_date, now.replace(day=1, hour=0, minute=0, second=0, microsecond=0))
        end = _parse_date(end_date, now)
        end = end.replace(hour=23, minute=59, second=59)
        label = f"{start.date().isoformat()} → {end.date().isoformat()}"

    activity = await _aggregate_activity(tid, start, end)
    time_totals = await _staff_time_totals(tid, start, end)

    # Attendance boundaries (first login / last logout) from audit_logs.
    # Pre-filter at Mongo layer to only pull login/logout actions —
    # avoids scanning up to 100k unrelated rows into memory.
    login_action_filter = {"$or": [
        {"action": {"$in": list(_LOGIN_ACTIONS | _LOGOUT_ACTIONS)}},
        {"action": {"$regex": r"^mobile_auth\..*\.(password_login|logout)$"}},
    ]}
    att_logs = await db.audit_logs.find(
        {"tenant_id": tid,
         "timestamp": {"$gte": start.isoformat(), "$lt": end.isoformat()},
         **login_action_filter},
        {"_id": 0, "user_id": 1, "action": 1, "timestamp": 1},
    ).to_list(length=None)
    attendance = _login_logout_from_logs(att_logs)

    # Last audit activity per person per day (fallback "last logout" when nobody signs out).
    last_act: dict = {}
    async for r in db.audit_logs.aggregate([
        {"$match": {"tenant_id": tid, "timestamp": {"$gte": start.isoformat(), "$lt": end.isoformat()}}},
        {"$group": {"_id": {"u": "$user_id", "d": {"$substrBytes": ["$timestamp", 0, 10]}},
                    "last": {"$max": "$timestamp"}}},
    ]):
        last_act.setdefault(r["_id"].get("u"), {})[r["_id"].get("d")] = r["last"]

    umap = {r["user_id"]: r for r in activity["rows"]}
    staff_rows = [r for r in activity["rows"] if not r.get("is_summary")]
    summary_rows = [r for r in activity["rows"] if r.get("is_summary")]
    for uid, c in time_totals.items():
        if uid in umap:
            continue
        udoc = await db.users.find_one({"id": uid, "tenant_id": tid}, {"_id": 0, "name": 1, "role": 1})
        if not udoc:
            f = await db.field_staff.find_one({"id": uid, "tenant_id": tid}, {"_id": 0, "name": 1})
            udoc = {"name": (f or {}).get("name"), "role": "field_staff"} if f else None
        if not udoc:
            continue
        u = {"user_id": uid, "name": udoc.get("name") or "Staff", "role": udoc.get("role"),
             "buckets": {b: 0 for b in activity["bucket_labels"]}, "total": 0, "actions": {}}
        umap[uid] = u
        staff_rows.append(u)

    for r in staff_rows:
        uid = r["user_id"]
        c = time_totals.get(uid) or {}
        att = attendance.get(uid, {})
        sess_days = c.get("per_day") or {}
        days = sorted(set(att.get("per_day", {}).keys()) | set(sess_days.keys()))
        first_login = last_logout = None
        inferred = False
        worked = 0.0
        for d in days:
            a = (att.get("per_day") or {}).get(d, {})
            sd = sess_days.get(d, {})
            fi = min([t for t in (a.get("first_login"), sd.get("start")) if t], default=None)
            lo = max([t for t in (a.get("last_logout"), sd.get("end")) if t], default=None)
            day_inferred = False
            if not lo:
                lo = max([t for t in (sd.get("last_activity"), (last_act.get(uid) or {}).get(d)) if t],
                         default=None)
                day_inferred = bool(lo)
            if fi and (not first_login or fi < first_login):
                first_login = fi
            if lo and (not last_logout or lo > last_logout):
                last_logout, inferred = lo, day_inferred
            if fi and lo and not c:
                try:
                    delta = (datetime.fromisoformat(lo.replace("Z", "+00:00"))
                             - datetime.fromisoformat(fi.replace("Z", "+00:00"))).total_seconds()
                    worked += max(0.0, delta)
                except ValueError:
                    pass
        r["active_hours"] = round((c.get("active_ms", 0) / 3600000) if c else worked / 3600, 1)
        r["break_minutes"] = round(c.get("break_ms", 0) / 60000)
        r["idle_minutes"] = round(c.get("inactive_ms", 0) / 60000)
        r["days_worked"] = len(days)
        r["first_login"] = first_login
        r["last_logout"] = last_logout
        r["last_logout_inferred"] = inferred
        r["attendance_dates"] = days
    for r in summary_rows:
        r.update(active_hours=0, break_minutes=0, idle_minutes=0, days_worked=0,
                 first_login=None, last_logout=None, last_logout_inferred=False, attendance_dates=[])

    staff_rows.sort(key=lambda r: r["total"] + r["active_hours"] * 5, reverse=True)
    activity["rows"] = staff_rows + summary_rows
    return {"label": label, "attendance": attendance, **activity}


import os  # noqa: E402

