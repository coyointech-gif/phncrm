"""Doctor workspace stage: schedule & availability, follow-ups, prescription drafts, MR numbers and partner Rx lookup."""
import asyncio
import hmac
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from core import db, new_id, now_iso, get_current_customer
from customer_alerts import EVENTS, notify_customer
from service_partners_routes import get_current_partner
from care_routes import doctor_only

router = APIRouter(tags=["care"])
log = logging.getLogger("care4")
IST = timezone(timedelta(hours=5, minutes=30))
WD = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
TIME = r"^([01]\d|2[0-3]):[0-5]\d$"
EVENTS.update({
    "followup_due": ("booking", "Follow-up due", "Your follow-up with{who} is due on {ref}.", True, "Book follow-up", "Booking early keeps your treatment on track."),
})


def _today():
    return datetime.now(IST).date()


def _doc(ctx):
    p = ctx["partner"]
    if p.get("subcategory") != "doctor":
        raise HTTPException(403, "Only doctors can use this")
    return p


# ---------------- MR numbers ----------------
async def ensure_mr(cust: dict) -> str:
    if cust.get("mr_no"):
        return cust["mr_no"]
    seq = await db.counters.find_one_and_update({"_id": f"mr:{cust['tenant_id']}"}, {"$inc": {"n": 1}}, upsert=True, return_document=True)
    mr = f"MR{seq['n']:07d}"
    r = await db.customers.update_one({"id": cust["id"], "mr_no": {"$in": [None, ""]}}, {"$set": {"mr_no": mr}})
    if not r.modified_count:
        return (await db.customers.find_one({"id": cust["id"]}, {"mr_no": 1}))["mr_no"]
    return mr


async def create_patient_profile(p: dict, phone10: str, name: str) -> dict:
    """Clinic-created patient profile (health only); the patient can later sign in with OTP on this number."""
    from customer_routes import normalize_phone, normalize_name
    now = now_iso()
    cust = {"id": new_id(), "tenant_id": p["tenant_id"], "name": (name or "Patient").strip(), "phone": phone10, "email": None, "phone_normalized": normalize_phone(phone10),
            "email_normalized": None, "name_normalized": normalize_name(name or "Patient"), "status": "health_only", "profile_complete": False, "source": "clinic_walkin",
            "registration_source": "partner", "registered_by_type": "partner", "registered_by_name": p.get("name"), "registered_by_partner": p["id"], "customer_type": "residential",
            "service_frequency": "on_demand", "address": "", "latitude": None, "longitude": None, "saved_places": [], "created_at": now, "registered_at": now}
    await db.customers.insert_one(cust)
    cust["mr_no"] = await ensure_mr(cust)
    return {"id": cust["id"], "name": cust["name"], "mr_no": cust["mr_no"]}


@router.get("/me/mr")
async def my_mr(cust=Depends(get_current_customer)):
    return {"mr_no": await ensure_mr(cust)}


# ---------------- Schedule & availability ----------------
class Window(BaseModel):
    weekday: str
    start_time: str = Field(pattern=TIME)
    end_time: str = Field(pattern=TIME)
    modes: List[str] = Field(default_factory=lambda: ["clinic"])


class Brk(BaseModel):
    weekday: str
    start_time: str = Field(pattern=TIME)
    end_time: str = Field(pattern=TIME)


class Settings(BaseModel):
    modes_enabled: dict = Field(default_factory=lambda: {"clinic": True, "teleconsult": True, "instant": True})
    duration_min: int = Field(15, ge=5, le=120)
    max_per_session: int = Field(12, ge=1, le=200)
    prevent_double_booking: bool = True
    followup_reminders: bool = True


class ScheduleIn(BaseModel):
    windows: List[Window]
    breaks: List[Brk] = Field(default_factory=list)
    settings: Settings


def _check_times(items):
    for w in items:
        if w.weekday not in WD:
            raise HTTPException(400, "weekday must be mon..sun")
        if w.start_time >= w.end_time:
            raise HTTPException(400, f"{w.weekday}: start must be before end")


async def _sched(pid):
    s = await db.doctor_schedules.find_one({"partner_id": pid}, {"_id": 0}) or {"partner_id": pid, "windows": []}
    s.setdefault("breaks", [])
    s.setdefault("leaves", [])
    s.setdefault("blocks", [])
    st = dict(s.get("settings") or {})
    if "duration_min" not in st:
        prof = await db.doctor_profiles.find_one({"partner_id": pid}, {"consult_duration_min": 1}) or {}
        st["duration_min"] = int(prof.get("consult_duration_min") or 15)
    s["settings"] = {**Settings().model_dump(), **st}
    s.setdefault("availability", "available")
    return s


def day_blocked(s: dict, d: str) -> Optional[str]:
    for lv in s.get("leaves", []):
        if lv["from"] <= d <= lv["to"]:
            return lv.get("reason") or "Leave"
    return None


def time_blocked(s: dict, d: str, wd: str, t: str) -> bool:
    if any(b["weekday"] == wd and b["start_time"] <= t < b["end_time"] for b in s.get("breaks", [])):
        return True
    return any(b["date"] == d and b["start_time"] <= t < b["end_time"] for b in s.get("blocks", []))


@router.get("/service-partners/me/care/schedule")
async def get_schedule(week_start: Optional[str] = None, ctx=Depends(doctor_only)):
    p = _doc(ctx)
    s = await _sched(p["id"])
    ws = date.fromisoformat(week_start) if week_start else _today() - timedelta(days=_today().weekday())
    end = ws + timedelta(days=7)
    rows = await db.health_bookings.find({"partner_id": p["id"], "type": "doctor", "status": {"$nin": ["cancelled", "no_show"]},
                                          "details.slot_date": {"$gte": ws.isoformat(), "$lt": end.isoformat()}}, {"_id": 0, "details.slot_date": 1, "details.slot_time": 1, "details.mode": 1}).to_list(3000)
    dur = s["settings"]["duration_min"]
    days = []
    for i in range(7):
        d = ws + timedelta(days=i)
        ds, wd = d.isoformat(), WD[d.weekday()]
        leave = day_blocked(s, ds)
        sessions = []
        for w in [w for w in s["windows"] if w["weekday"] == wd]:
            h1, m1 = map(int, w["start_time"].split(":"))
            h2, m2 = map(int, w["end_time"].split(":"))
            cap = min(((h2 * 60 + m2) - (h1 * 60 + m1)) // dur, s["settings"]["max_per_session"])
            booked = sum(1 for r in rows if r["details"].get("slot_date") == ds and w["start_time"] <= (r["details"].get("slot_time") or "") < w["end_time"])
            sessions.append({**w, "slots": cap, "booked": booked, "full": booked >= cap})
        status = "leave" if leave else "unavailable" if not sessions else "busy" if all(x["full"] for x in sessions) else "available"
        days.append({"date": ds, "weekday": wd, "status": status, "leave": leave, "sessions": sessions,
                     "breaks": [b for b in s["breaks"] if b["weekday"] == wd], "blocks": [b for b in s["blocks"] if b["date"] == ds]})
    summary = {m: sum(x["slots"] for dd in days for x in dd["sessions"] if m in x.get("modes", [])) for m in ("clinic", "teleconsult", "instant")}
    return {**s, "week_start": ws.isoformat(), "days": days, "summary": summary, "leave_days": sum(1 for dd in days if dd["leave"])}


@router.put("/service-partners/me/care/schedule")
async def put_schedule(body: ScheduleIn, ctx=Depends(doctor_only)):
    p = _doc(ctx)
    _check_times(body.windows)
    _check_times(body.breaks)
    for w in body.windows:
        if not set(w.modes) <= {"clinic", "teleconsult", "instant", "home"} or not w.modes:
            raise HTTPException(400, "Pick at least one valid mode for each session")
    by = {}
    for w in sorted(body.windows, key=lambda x: (x.weekday, x.start_time)):
        prev = by.get(w.weekday)
        if prev and w.start_time < prev.end_time:
            raise HTTPException(400, f"{w.weekday}: sessions overlap")
        by[w.weekday] = w
    upd = {"windows": [w.model_dump() for w in body.windows], "breaks": [b.model_dump() for b in body.breaks], "settings": body.settings.model_dump(),
           "tenant_id": p["tenant_id"], "updated_at": now_iso()}
    await db.doctor_schedules.update_one({"partner_id": p["id"]}, {"$set": upd}, upsert=True)
    await db.doctor_profiles.update_one({"partner_id": p["id"]}, {"$set": {"consult_duration_min": body.settings.duration_min}})
    return await get_schedule(None, ctx)


class LeaveIn(BaseModel):
    from_date: str
    to_date: str
    reason: Optional[str] = Field(None, max_length=120)


@router.post("/service-partners/me/care/schedule/leaves")
async def add_leave(body: LeaveIn, ctx=Depends(doctor_only)):
    p = _doc(ctx)
    try:
        f, t = date.fromisoformat(body.from_date), date.fromisoformat(body.to_date)
    except ValueError:
        raise HTTPException(400, "Dates must be YYYY-MM-DD")
    if t < f or f < _today():
        raise HTTPException(400, "Leave must start today or later and end after it starts")
    n = await db.health_bookings.count_documents({"partner_id": p["id"], "type": "doctor", "status": {"$in": ["pending", "confirmed"]},
                                                  "details.slot_date": {"$gte": f.isoformat(), "$lte": t.isoformat()}})
    lv = {"id": new_id(), "from": f.isoformat(), "to": t.isoformat(), "reason": body.reason, "created_at": now_iso()}
    await db.doctor_schedules.update_one({"partner_id": p["id"]}, {"$push": {"leaves": lv}, "$setOnInsert": {"windows": [], "tenant_id": p["tenant_id"]}}, upsert=True)
    return {"leave": lv, "affected_bookings": n}


@router.delete("/service-partners/me/care/schedule/leaves/{lid}")
async def del_leave(lid: str, ctx=Depends(doctor_only)):
    p = _doc(ctx)
    r = await db.doctor_schedules.update_one({"partner_id": p["id"]}, {"$pull": {"leaves": {"id": lid}}})
    if not r.modified_count:
        raise HTTPException(404, "Leave not found")
    return {"ok": True}


class BlockIn(BaseModel):
    date: str
    start_time: str = Field(pattern=TIME)
    end_time: str = Field(pattern=TIME)
    reason: Optional[str] = Field(None, max_length=120)


@router.post("/service-partners/me/care/schedule/blocks")
async def add_block(body: BlockIn, ctx=Depends(doctor_only)):
    p = _doc(ctx)
    date.fromisoformat(body.date)
    if body.start_time >= body.end_time:
        raise HTTPException(400, "Start must be before end")
    b = {"id": new_id(), **body.model_dump()}
    await db.doctor_schedules.update_one({"partner_id": p["id"]}, {"$push": {"blocks": b}, "$setOnInsert": {"windows": [], "tenant_id": p["tenant_id"]}}, upsert=True)
    return b


@router.delete("/service-partners/me/care/schedule/blocks/{bid}")
async def del_block(bid: str, ctx=Depends(doctor_only)):
    p = _doc(ctx)
    r = await db.doctor_schedules.update_one({"partner_id": p["id"]}, {"$pull": {"blocks": {"id": bid}}})
    if not r.modified_count:
        raise HTTPException(404, "Blocked time not found")
    return {"ok": True}


class CopyIn(BaseModel):
    from_day: str
    to_days: List[str]


@router.post("/service-partners/me/care/schedule/copy")
async def copy_day(body: CopyIn, ctx=Depends(doctor_only)):
    p = _doc(ctx)
    if body.from_day not in WD or not set(body.to_days) <= set(WD):
        raise HTTPException(400, "Unknown weekday")
    s = await _sched(p["id"])
    src = [w for w in s["windows"] if w["weekday"] == body.from_day]
    srcb = [b for b in s["breaks"] if b["weekday"] == body.from_day]
    keep = [w for w in s["windows"] if w["weekday"] not in body.to_days]
    keepb = [b for b in s["breaks"] if b["weekday"] not in body.to_days]
    wins = keep + [{**w, "weekday": d} for d in body.to_days for w in src]
    brks = keepb + [{**b, "weekday": d} for d in body.to_days for b in srcb]
    await db.doctor_schedules.update_one({"partner_id": p["id"]}, {"$set": {"windows": wins, "breaks": brks, "updated_at": now_iso()}}, upsert=True)
    return {"ok": True}


class AvailIn(BaseModel):
    availability: str


@router.put("/service-partners/me/care/schedule/availability")
async def set_avail(body: AvailIn, ctx=Depends(doctor_only)):
    p = _doc(ctx)
    if body.availability not in ("available", "busy", "on_break", "unavailable"):
        raise HTTPException(400, "Unknown availability")
    await db.doctor_schedules.update_one({"partner_id": p["id"]}, {"$set": {"availability": body.availability}}, upsert=True)
    return {"ok": True}


# ---------------- Follow-ups ----------------
async def create_followup(p, *, customer_id, patient_name, reason, due, booking_id=None, erx_id=None, by="doctor", plan_id=None, phone=None):
    doc = {"id": new_id(), "tenant_id": p["tenant_id"], "doctor_id": p["id"], "doctor_name": p.get("name"), "customer_id": customer_id, "patient_name": patient_name,
           "patient_phone": phone, "reason": reason, "due_date": due, "booking_id": booking_id, "erx_id": erx_id, "plan_id": plan_id,
           "status": "scheduled", "created_by": by, "created_at": now_iso(), "history": [{"status": "scheduled", "at": now_iso(), "due": due}]}
    await db.care_followups.insert_one(doc)
    doc.pop("_id", None)
    return doc


def _state(f, today):
    if f["status"] != "scheduled":
        return f["status"]
    return "due_today" if f["due_date"] == today else "overdue" if f["due_date"] < today else "upcoming"


@router.get("/service-partners/me/care/followups")
async def list_followups(tab: str = "all", q: Optional[str] = None, ctx=Depends(doctor_only)):
    p = _doc(ctx)
    today = _today().isoformat()
    rows = await db.care_followups.find({"doctor_id": p["id"]}, {"_id": 0}).sort("due_date", 1).to_list(3000)
    for r in rows:
        r["state"] = _state(r, today)
    stats = {k: sum(1 for r in rows if r["state"] == k) for k in ("due_today", "upcoming", "overdue", "completed", "missed")}
    stats["total"] = len(rows)
    month = today[:7]
    mrows = [r for r in rows if r["due_date"][:7] == month]
    summary = {"scheduled": len(mrows), "completed": sum(r["state"] == "completed" for r in mrows), "missed": sum(r["state"] in ("missed", "overdue") for r in mrows)}
    if tab != "all":
        rows = [r for r in rows if r["state"] == tab]
    if q:
        rx = q.lower()
        rows = [r for r in rows if rx in (r.get("patient_name") or "").lower() or rx in (r.get("reason") or "").lower() or rx in (r.get("patient_phone") or "")]
    s = await _sched(p["id"])
    return {"items": rows[:500], "stats": stats, "summary": summary, "reminders": s["settings"]["followup_reminders"],
            "plans": await db.care_followup_plans.find({"doctor_id": p["id"]}, {"_id": 0}).to_list(100)}


class FollowIn(BaseModel):
    phone: Optional[str] = None
    customer_id: Optional[str] = None
    patient_name: str = Field(min_length=2, max_length=80)
    reason: str = Field(min_length=2, max_length=120)
    due_date: Optional[str] = None
    plan_id: Optional[str] = None


@router.post("/service-partners/me/care/followups")
async def add_followup(body: FollowIn, ctx=Depends(doctor_only)):
    p = _doc(ctx)
    due = body.due_date
    if body.plan_id:
        pl = await db.care_followup_plans.find_one({"id": body.plan_id, "doctor_id": p["id"]}, {"_id": 0})
        if not pl:
            raise HTTPException(404, "Plan not found")
        due = due or (_today() + timedelta(days=pl["every_days"])).isoformat()
    if not due:
        raise HTTPException(400, "Pick a follow-up date or plan")
    if date.fromisoformat(due) < _today():
        raise HTTPException(400, "Follow-up date can't be in the past")
    cust = None
    if body.customer_id:
        cust = await db.customers.find_one({"id": body.customer_id, "tenant_id": p["tenant_id"]}, {"_id": 0, "id": 1, "phone": 1})
    elif body.phone:
        cust = await db.customers.find_one({"tenant_id": p["tenant_id"], "phone": {"$regex": re.escape(re.sub(r"\D", "", body.phone)[-10:]) + "$"}}, {"_id": 0, "id": 1, "phone": 1})
    return await create_followup(p, customer_id=cust and cust["id"], patient_name=body.patient_name, reason=body.reason, due=due, plan_id=body.plan_id,
                                 phone=(cust or {}).get("phone") or body.phone, by=ctx["user"].get("email"))


class FStatus(BaseModel):
    status: str
    reschedule_date: Optional[str] = None
    note: Optional[str] = Field(None, max_length=200)


@router.post("/service-partners/me/care/followups/{fid}/status")
async def followup_status(fid: str, body: FStatus, ctx=Depends(doctor_only)):
    p = _doc(ctx)
    f = await db.care_followups.find_one({"id": fid, "doctor_id": p["id"]}, {"_id": 0})
    if not f:
        raise HTTPException(404, "Follow-up not found")
    upd = {}
    if body.status == "reschedule":
        if not body.reschedule_date or date.fromisoformat(body.reschedule_date) < _today():
            raise HTTPException(400, "Pick a new date from today onwards")
        upd = {"due_date": body.reschedule_date, "status": "scheduled"}
    elif body.status in ("completed", "missed", "cancelled"):
        upd = {"status": body.status}
    else:
        raise HTTPException(400, "Unknown status")
    await db.care_followups.update_one({"id": fid}, {"$set": upd, "$push": {"history": {**upd, "at": now_iso(), "note": body.note}}})
    return {"ok": True}


class PlanIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    every_days: int = Field(ge=1, le=365)


@router.post("/service-partners/me/care/followups/plans")
async def add_plan(body: PlanIn, ctx=Depends(doctor_only)):
    p = _doc(ctx)
    doc = {"id": new_id(), "doctor_id": p["id"], "tenant_id": p["tenant_id"], **body.model_dump(), "created_at": now_iso()}
    await db.care_followup_plans.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.delete("/service-partners/me/care/followups/plans/{pid}")
async def del_plan(pid: str, ctx=Depends(doctor_only)):
    p = _doc(ctx)
    await db.care_followup_plans.delete_one({"id": pid, "doctor_id": p["id"]})
    return {"ok": True}


class RemIn(BaseModel):
    enabled: bool


@router.put("/service-partners/me/care/followups/reminders")
async def set_reminders(body: RemIn, ctx=Depends(doctor_only)):
    p = _doc(ctx)
    await db.doctor_schedules.update_one({"partner_id": p["id"]}, {"$set": {"settings.followup_reminders": body.enabled}}, upsert=True)
    return {"ok": True}


async def followup_sweep():
    today = _today()
    soon = (today + timedelta(days=1)).isoformat()
    for f in await db.care_followups.find({"status": "scheduled", "customer_id": {"$ne": None}, "due_date": {"$gte": today.isoformat(), "$lte": soon}}, {"_id": 0}).to_list(5000):
        s = await db.doctor_schedules.find_one({"partner_id": f["doctor_id"]}, {"settings": 1}) or {}
        if (s.get("settings") or {}).get("followup_reminders", True) is False:
            continue
        await notify_customer(tenant_id=f["tenant_id"], customer_id=f["customer_id"], event="followup_due", dedupe_key=f"fu:{f['id']}:{today.isoformat()}",
                              link="/me/care", ref_type="followup", ref_id=f["id"], ref_no=f["due_date"], who=f" {f.get('doctor_name') or 'your doctor'}")


async def care4_loop():
    while True:
        try:
            async for c in db.customers.find({"mr_no": {"$in": [None, ""]}}, {"_id": 0, "id": 1, "tenant_id": 1}).limit(500):
                await ensure_mr(c)
        except Exception:
            log.exception("care4 sweep failed")
        await asyncio.sleep(1800)


_bg_tasks = set()


@router.post("/cron/followup-reminders")
async def cron_followup_reminders(request: Request):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    secret = os.environ.get("WEBHOOK_CRON_SECRET") or ""
    hdr = request.headers.get("Authorization", "")
    if not secret or not hdr.startswith("Bearer ") or not hmac.compare_digest(hdr[7:], secret):
        raise HTTPException(401, "Unauthorized")
    try:
        env = await request.json()
    except Exception:
        env = None
    if env is not None and not isinstance(env, dict):
        raise HTTPException(400, "Invalid body")
    run_id = request.headers.get("X-Webhook-Id") or (env or {}).get("run_id") or f"fu-{_today().isoformat()}"
    if await db.cron_runs.find_one({"_id": run_id}):
        return {"accepted": True, "duplicate": True}
    await db.cron_runs.insert_one({"_id": run_id, "job": "followup-reminders", "at": now_iso()})
    t = asyncio.create_task(followup_sweep())
    _bg_tasks.add(t)
    t.add_done_callback(_bg_tasks.discard)
    return {"accepted": True}


# ---------------- Prescription builder drafts ----------------
@router.get("/service-partners/me/care/consults/{bid}/rx-builder")
async def rx_builder(bid: str, ctx=Depends(doctor_only)):
    p = _doc(ctx)
    b = await db.health_bookings.find_one({"id": bid, "partner_id": p["id"]}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Consultation not found")
    d = b.get("details") or {}
    cust = b.get("customer_id") and await db.customers.find_one({"id": b["customer_id"]}, {"_id": 0, "id": 1, "name": 1, "phone": 1, "gender": 1, "dob": 1, "mr_no": 1, "tenant_id": 1})
    if cust:
        cust["mr_no"] = await ensure_mr(cust)
    last = await db.e_prescriptions.find_one({"customer_id": b["customer_id"]}, {"_id": 0, "allergies": 1, "history": 1}, sort=[("created_at", -1)]) if b.get("customer_id") else None
    hp = {"allergies": (last or {}).get("allergies") or [], "history": (last or {}).get("history")}
    past = await db.e_prescriptions.find({"customer_id": b.get("customer_id"), "doctor_id": p["id"]} if b.get("customer_id") else {"booking_id": bid},
                                         {"_id": 0, "id": 1, "rx_no": 1, "diagnosis": 1, "created_at": 1}).sort("created_at", -1).to_list(10)
    erx = d.get("erx_id") and await db.e_prescriptions.find_one({"id": d["erx_id"]}, {"_id": 0})
    return {"booking": {"id": bid, "no": b.get("no"), "status": b.get("status"), "mode": d.get("mode"), "slot_date": d.get("slot_date"), "patient_name": d.get("patient_name"),
                        "patient_age": d.get("patient_age"), "patient_gender": d.get("patient_gender"), "vitals": d.get("vitals") or {}, "notes": d.get("clinical_notes"), "reason": d.get("reason") or d.get("symptoms")},
            "customer": cust or None, "health": hp or {}, "draft": d.get("rx_draft") or {}, "versions": d.get("rx_versions") or [], "past": past, "final": erx or None}


@router.get("/service-partners/me/care/consults/{bid}/history")
async def visit_history(bid: str, ctx=Depends(doctor_only)):
    p = _doc(ctx)
    b = await db.health_bookings.find_one({"id": bid, "partner_id": p["id"]}, {"_id": 0, "customer_id": 1, "tenant_id": 1})
    if not b:
        raise HTTPException(404, "Consultation not found")
    cid = b.get("customer_id")
    if not cid:
        return {"prescriptions": [], "vitals": [], "lab_results": [], "lab_reports": [], "customer_id": None}
    rx = await db.e_prescriptions.find({"customer_id": cid, "tenant_id": b["tenant_id"], "booking_id": {"$ne": bid}},
                                       {"_id": 0, "id": 1, "rx_no": 1, "doctor_name": 1, "doctor_id": 1, "diagnosis": 1, "complaints": 1, "medicines": 1, "tests": 1, "advice": 1, "followup_date": 1, "created_at": 1}
                                       ).sort("created_at", -1).to_list(20)
    for r in rx:
        r["mine"] = r.pop("doctor_id", None) == p["id"]
    vit = []
    async for v in db.health_bookings.find({"customer_id": cid, "tenant_id": b["tenant_id"], "type": "doctor", "details.vitals": {"$exists": True, "$ne": {}}},
                                           {"_id": 0, "id": 1, "no": 1, "details.vitals": 1, "details.slot_date": 1, "created_at": 1}).sort("created_at", -1).limit(15):
        vit.append({"booking_id": v["id"], "no": v.get("no"), "date": (v.get("details") or {}).get("slot_date") or v["created_at"][:10],
                    "current": v["id"] == bid, **{k: x for k, x in v["details"]["vitals"].items() if k != "at"}})
    from care6_routes import lab_history
    return {"prescriptions": rx, "vitals": vit, "customer_id": cid, **await lab_history(cid, b["tenant_id"])}


@router.put("/service-partners/me/care/consults/{bid}/rx-draft")
async def save_draft(bid: str, body: dict, ctx=Depends(doctor_only)):
    p = _doc(ctx)
    b = await db.health_bookings.find_one({"id": bid, "partner_id": p["id"]}, {"_id": 0, "details.rx_versions": 1, "details.erx_id": 1})
    if not b:
        raise HTTPException(404, "Consultation not found")
    if (b.get("details") or {}).get("erx_id"):
        raise HTTPException(409, "This prescription is already finalised")
    if len(str(body)) > 30000:
        raise HTTPException(400, "Prescription is too large")
    vers = (b.get("details") or {}).get("rx_versions") or []
    v = {"version": f"v1.{len(vers)}", "at": now_iso(), "by": p["name"], "action": "Draft created" if not vers else "Edited"}
    await db.health_bookings.update_one({"id": bid}, {"$set": {"details.rx_draft": body, "updated_at": now_iso()}, "$push": {"details.rx_versions": v}})
    return {"ok": True, "version": v}


# ---------------- Partner Rx lookup (pharmacy / lab counters) ----------------
class LookupIn(BaseModel):
    query: str = Field(min_length=4, max_length=20)


@router.post("/service-partners/me/rx-lookup")
async def rx_lookup(body: LookupIn, ctx=Depends(get_current_partner)):
    p = ctx["partner"]
    kind = "pharmacy" if p.get("subcategory") in ("pharmacy", "medicine_delivery") else "lab" if p.get("subcategory") in ("lab", "home_diagnosis") else None
    if not kind:
        raise HTTPException(403, "Only pharmacy and lab partners can look up prescriptions")
    q = body.query.strip().upper()
    if q.startswith("MR"):
        cust = await db.customers.find_one({"tenant_id": p["tenant_id"], "mr_no": q}, {"_id": 0})
    else:
        digits = re.sub(r"\D", "", q)[-10:]
        if len(digits) < 10:
            raise HTTPException(400, "Enter a 10-digit mobile number or an MR number")
        cust = await db.customers.find_one({"tenant_id": p["tenant_id"], "phone": {"$regex": digits + "$"}}, {"_id": 0})
    if not cust:
        raise HTTPException(404, "No patient found with this mobile or MR number")
    mr = await ensure_mr(cust)
    since = (datetime.now(timezone.utc) - timedelta(days=180)).isoformat()
    out = []
    for e in await db.e_prescriptions.find({"customer_id": cust["id"], "created_at": {"$gte": since}}, {"_id": 0}).sort("created_at", -1).to_list(30):
        items = e.get("medicines") if kind == "pharmacy" else [{"name": t} for t in e.get("tests") or []]
        if not items or e.get("request_pharmacy" if kind == "pharmacy" else "request_lab") is False:
            continue
        if kind == "pharmacy":
            items = [{**m, **(await _price(p["id"], m))} for m in items]
        else:
            from care5_routes import lab_match
            items = await lab_match(p["id"], [t["name"] for t in items])
            lb = e.get("lab_booking_id") and await db.health_bookings.find_one({"id": e["lab_booking_id"], "status": {"$nin": ["cancelled", "rejected", "no_show"]}}, {"_id": 0, "no": 1, "payment_status": 1, "partner_id": 1, "details.slot_date": 1})
            out.append({"id": e["id"], "rx_no": e["rx_no"], "date": e["created_at"], "doctor_name": e.get("doctor_name"), "registration_no": e.get("registration_no"),
                        "patient_name": e.get("patient_name"), "patient_age": e.get("patient_age"), "items": items, "address": cust.get("address"),
                        "lab_booking": lb and {"no": lb["no"], "paid": lb.get("payment_status") == "paid", "here": lb["partner_id"] == p["id"], "date": (lb.get("details") or {}).get("slot_date")}})
            continue
        mirror = await db.prescriptions.find_one({"erx_id": e["id"], "reorder_of": None}, {"_id": 0, "status": 1, "partner_id": 1, "order_no": 1, "quote_amount": 1})
        out.append({"quote_amount": (mirror or {}).get("quote_amount"), "fill_status": (mirror or {}).get("status"), "filled_here": (mirror or {}).get("partner_id") == p["id"], "order_no": (mirror or {}).get("order_no"),
                    "id": e["id"], "rx_no": e["rx_no"], "date": e["created_at"], "doctor_name": e.get("doctor_name"), "registration_no": e.get("registration_no"),
                    "patient_name": e.get("patient_name"), "patient_age": e.get("patient_age"), "items": items, "followup_date": e.get("followup_date")})
    await db.audit_logs.insert_one({"id": new_id(), "tenant_id": p["tenant_id"], "user_id": ctx["user"].get("id"), "action": "rx.lookup", "target": cust["id"],
                                    "meta": {"partner_id": p["id"], "kind": kind, "by": ctx["user"].get("email")}, "ip": "", "timestamp": now_iso()})
    ph = cust.get("phone") or ""
    return {"kind": kind, "patient": {"name": cust.get("name"), "mr_no": mr, "phone": ("•" * max(len(ph) - 4, 0) + ph[-4:]) if ph else None}, "prescriptions": out}


async def _price(pid, m):
    from mdb_stock import saleable_q, saleable_qty
    mid = m.get("medicine_id")
    if mid:
        b = await db.mdb_pharmacy_stock.find_one(saleable_q(pid, mid), {"_id": 0, "selling_rate": 1, "mrp": 1}, sort=[("exp_date", 1)])
        if b:
            return {"unit_price": b.get("selling_rate") or b.get("mrp") or 0, "in_stock": await saleable_qty(pid, mid)}
    pr = await db.partner_products.find_one({"partner_id": pid, "is_active": True, **({"mdb_medicine_id": mid} if mid else {"name": {"$regex": "^" + re.escape(m.get("name") or "-"), "$options": "i"}})},
                                           {"_id": 0, "price": 1, "stock": 1})
    return {"unit_price": (pr or {}).get("price") or 0, "in_stock": (pr or {}).get("stock")}


@router.get("/service-partners/me/rx-fill/price")
async def fill_price(medicine_id: str, ctx=Depends(get_current_partner)):
    return await _price(ctx["partner"]["id"], {"medicine_id": medicine_id})


class FillLine(BaseModel):
    name: str = Field(min_length=1, max_length=140)
    medicine_id: Optional[str] = None
    qty: int = Field(ge=1, le=1000)
    unit_price: float = Field(ge=0, le=100000)


class FillIn(BaseModel):
    mode: str = Field(pattern="^(app|counter)$")
    items: List[FillLine] = Field(min_length=1, max_length=40)
    fulfilment: str = Field("pickup", pattern="^(pickup|delivery)$")
    delivery_address: Optional[str] = Field(None, max_length=300)
    delivery_fee: float = Field(0, ge=0, le=5000)
    payment_method: str = Field("cash", pattern="^(cash|upi|card)$")
    note: Optional[str] = Field(None, max_length=500)


@router.post("/service-partners/me/rx-fill/{eid}")
async def rx_fill(eid: str, body: FillIn, ctx=Depends(get_current_partner)):
    from care_routes import QuoteIn, QuoteLine, _save_quote, money_split
    from commerce_routes import _next_order_no
    p = ctx["partner"]
    if p.get("subcategory") not in ("pharmacy", "medicine_delivery"):
        raise HTTPException(403, "Only pharmacy partners can fill prescriptions")
    e = await db.e_prescriptions.find_one({"id": eid, "tenant_id": p["tenant_id"]}, {"_id": 0})
    if not e or not e.get("customer_id") or not e.get("medicines") or e.get("request_pharmacy") is False:
        raise HTTPException(404, "Prescription not found")
    if e["created_at"] < (datetime.now(timezone.utc) - timedelta(days=180)).isoformat():
        raise HTTPException(400, "This prescription is older than 6 months")
    rx = await db.prescriptions.find_one({"erx_id": eid, "reorder_of": None}, {"_id": 0})
    if not rx:
        raise HTTPException(404, "Prescription not found")
    if rx["status"] == "ordered":
        raise HTTPException(409, f"Already filled — order {rx.get('order_no')}")
    if body.mode == "counter":
        from mdb_stock import saleable_qty
        for i in body.items:
            if i.medicine_id and (have := await saleable_qty(p["id"], i.medicine_id)) < i.qty:
                raise HTTPException(400, f"Only {have} of {i.name} in stock — lower the quantity or remove it")
    if body.mode == "app" and body.fulfilment == "delivery" and not (body.delivery_address or "").strip():
        raise HTTPException(400, "Add the delivery address")
    fee = body.delivery_fee if body.fulfilment == "delivery" else 0
    oid = new_id()
    lock = {"partner_id": p["id"], "partner_name": p["name"], "fulfilment": body.fulfilment, "delivery_address": body.delivery_address, "updated_at": now_iso()}
    if body.mode == "counter":
        lock.update(status="ordered", order_id=oid)
    r = await db.prescriptions.update_one({"id": rx["id"], "status": {"$ne": "ordered"}}, {"$set": lock})
    if not r.modified_count:
        raise HTTPException(409, "This prescription was just filled")
    rx.update(partner_id=p["id"], partner_name=p["name"], fulfilment=body.fulfilment, delivery_address=body.delivery_address)
    if body.mode == "app":
        q = QuoteIn(items=[QuoteLine(name=i.name, medicine_id=i.medicine_id, qty=i.qty, unit_price=i.unit_price) for i in body.items], delivery_fee=fee, note=body.note)
        r = await _save_quote(rx, q, p["name"])
        return {"mode": "app", "total": r["total"], "prescription_id": rx["id"]}
    cust = await db.customers.find_one({"id": e["customer_id"]}, {"_id": 0, "id": 1, "name": 1, "phone": 1})
    items = [{"product_id": None, "medicine_id": i.medicine_id, "name": i.name, "type": "sale", "qty": i.qty, "unit_price": i.unit_price,
              "line_total": round(i.qty * i.unit_price, 2)} for i in body.items]
    sub = round(sum(i["line_total"] for i in items), 2)
    total = round(sub + fee, 2)
    no = await _next_order_no(p["tenant_id"])
    by = ctx["user"].get("id")
    order = {"id": oid, "order_no": no, "tenant_id": p["tenant_id"], "partner_id": p["id"], "partner_name": p["name"], "partner_category": p.get("category"),
             "partner_subcategory": p.get("subcategory"), "customer_id": cust["id"], "customer_name": cust.get("name") or cust.get("phone"), "customer_phone": cust.get("phone"),
             "delivery_address": body.delivery_address or "Counter sale", "delivery_phone": cust.get("phone"), "customer_notes": body.note, "items": items,
             "subtotal": sub, "delivery_fee": fee, "deposit_total": 0.0, "total": total, "payment_method": "cod", "counter_payment": body.payment_method,
             "payment_status": "paid", "paid_at": now_iso(), "status": "delivered", "fulfilment": "counter", "money": await money_split(p["tenant_id"], p, total),
             "events": [{"status": "delivered", "at": now_iso(), "by": by, "by_kind": "partner", "note": f"Counter sale · paid by {body.payment_method.upper()}"}],
             "has_rental": False, "prescription": {"id": rx["id"], "rx_no": rx["rx_no"], "patient_name": rx.get("patient_name"), "patient_age": rx.get("patient_age"),
                                                    "doctor_name": rx.get("doctor_name"), "files": 0},
             "created_at": now_iso(), "updated_at": now_iso()}
    await db.partner_orders.insert_one(order)
    order.pop("_id", None)
    await db.prescriptions.update_one({"id": rx["id"]}, {"$set": {"status": "ordered", "order_id": oid, "order_no": no, "quote_amount": total, "updated_at": now_iso()},
                                                         "$push": {"history": {"status": "ordered", "at": now_iso(), "by": p["name"], "note": f"Counter sale {no}"}}})
    from mdb_stock import consume_fefo
    for i in body.items:
        if i.medicine_id:
            await consume_fefo(p["id"], i.medicine_id, i.qty, oid)
    return {"mode": "counter", "order": order}
