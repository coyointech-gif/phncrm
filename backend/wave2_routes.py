"""Iter 225 · Wave-2 remaining features.

Ships the 3 remaining Wave-2 primitives:
  1. OP Appointment booking — per-partner schedules, slot-locked
     bookings, live queue check-in, InstaBook priority.
  2. Prescription → Pharmacy auto-quote — customer uploads Rx image,
     Gemini Vision extracts drugs, we match against a `drug_master`
     and return a pharmacy quote. Ops can convert quote → HSR.
  3. Home Nursing / Physio scheduling — nurse roster, shift creation,
     visit assignment, visit-note capture on completion.
"""
import base64
import json
import logging
import os
from datetime import datetime, timedelta, timezone, date, time as _time
from typing import Optional, List, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, audit, require_roles

logger = logging.getLogger("wave2")

router     = APIRouter(prefix="/health-services",  tags=["health-wave2-admin"])
me_router  = APIRouter(prefix="/me",                tags=["health-wave2-customer"])

ADMIN_DEP = require_roles("superadmin", "admin", "manager",
                             "service_coordinator")


# ==================================================================
# 1. OP Appointments
# ==================================================================
# Model:
#   op_schedules   { id, partner_id, doctor_id, doctor_name,
#                    day_of_week (0-6), start_time "09:00", end_time "13:00",
#                    slot_minutes, max_concurrent, buffer_minutes,
#                    tenant_id, active }
#   op_slots       { id, partner_id, doctor_id, date "2026-02-10",
#                    time "09:00", capacity, booked_count,
#                    instabook_priority_used, tenant_id }
#   op_bookings    { id, slot_id, partner_id, doctor_id, customer_id,
#                    customer_name, customer_phone, is_instabook,
#                    instabook_tier, fee, booked_at, status,
#                    checked_in_at, queue_position }

_STATUS_FLOW = ["booked", "checked_in", "in_consult", "completed", "cancelled"]


class OpScheduleIn(BaseModel):
    partner_id: str
    doctor_id: str
    doctor_name: str
    day_of_week: int = Field(..., ge=0, le=6)
    start_time: str = "09:00"
    end_time: str = "13:00"
    slot_minutes: int = 10
    max_concurrent: int = 1
    buffer_minutes: int = 0
    active: bool = True


class OpBookingIn(BaseModel):
    slot_id: str
    customer_name: str
    customer_phone: str
    customer_id: Optional[str] = None
    is_instabook: bool = False
    instabook_tier: Optional[str] = None
    notes: Optional[str] = None


def _parse_hm(hm: str) -> _time:
    hh, mm = [int(x) for x in hm.split(":")]
    return _time(hh, mm)


def _generate_slots_for(schedule: dict, target_date: date) -> List[dict]:
    """Materialise concrete slots for a given date from a schedule."""
    if target_date.weekday() != schedule["day_of_week"]: return []
    start = _parse_hm(schedule["start_time"])
    end   = _parse_hm(schedule["end_time"])
    slots = []
    cur = datetime.combine(target_date, start)
    end_dt = datetime.combine(target_date, end)
    minutes = schedule["slot_minutes"] + schedule.get("buffer_minutes", 0)
    while cur + timedelta(minutes=schedule["slot_minutes"]) <= end_dt:
        slots.append({
            "id": new_id(),
            "partner_id": schedule["partner_id"],
            "doctor_id": schedule["doctor_id"],
            "doctor_name": schedule.get("doctor_name"),
            "date": target_date.isoformat(),
            "time": cur.strftime("%H:%M"),
            "capacity": schedule["max_concurrent"],
            "booked_count": 0,
            "instabook_used": 0,
            "instabook_cap": max(1, int(schedule["max_concurrent"] * 0.3)),
            "tenant_id": schedule.get("tenant_id"),
            "generated_at": now_iso(),
        })
        cur += timedelta(minutes=minutes)
    return slots


@router.post("/op-schedules")
async def create_op_schedule(body: OpScheduleIn,
                                user: dict = Depends(ADMIN_DEP)):
    # Ensure partner exists + health arm
    p = await db.service_partners.find_one(
        {"id": body.partner_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not p: raise HTTPException(404, "Partner not found")
    if p.get("arm") not in {"health", None} and p.get("category") != "health":
        raise HTTPException(400, "Partner is not in the health arm")
    doc = body.model_dump()
    doc.update({"id": new_id(), "tenant_id": user["tenant_id"],
                 "created_at": now_iso(), "created_by": user["id"]})
    await db.op_schedules.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.get("/op-schedules")
async def list_op_schedules(partner_id: Optional[str] = None,
                              user: dict = Depends(ADMIN_DEP)):
    q = {"tenant_id": user["tenant_id"]}
    if partner_id: q["partner_id"] = partner_id
    rows = await db.op_schedules.find(q, {"_id": 0}).to_list(500)
    return {"schedules": rows, "count": len(rows)}


@router.post("/op-schedules/{sid}/materialise")
async def materialise_slots(sid: str, days_ahead: int = 14,
                              user: dict = Depends(ADMIN_DEP)):
    """Generate concrete slots for the next N days. Idempotent — skips
    slots that already exist for that (partner, doctor, date, time)."""
    s = await db.op_schedules.find_one(
        {"id": sid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not s: raise HTTPException(404, "Schedule not found")
    if not s.get("active", True): return {"generated": 0}
    today = date.today()
    inserted = 0
    for d in range(days_ahead):
        target = today + timedelta(days=d)
        for slot in _generate_slots_for(s, target):
            existing = await db.op_slots.find_one({
                "partner_id": slot["partner_id"],
                "doctor_id": slot["doctor_id"],
                "date": slot["date"], "time": slot["time"],
            })
            if existing: continue
            await db.op_slots.insert_one(slot)
            inserted += 1
    return {"generated": inserted}


@me_router.get("/op/partners")
async def list_op_partners():
    """Public-safe list of health partners publishing OP slots.
    Filters to partners whose next 14 days have at least one slot."""
    tid = "tenant_rescigo_default"
    since = date.today().isoformat()
    partners_with_slots = await db.op_slots.distinct(
        "partner_id", {"date": {"$gte": since}, "tenant_id": tid})
    rows = await db.service_partners.find(
        {"id": {"$in": partners_with_slots}},
        {"_id": 0, "id":1, "name":1, "subcategory":1, "service_mode":1,
          "phone":1, "email":1}).to_list(200)
    return {"partners": rows, "count": len(rows)}


@me_router.get("/op/partners/{pid}/slots")
async def list_partner_slots(pid: str, days_ahead: int = 7):
    tid = "tenant_rescigo_default"
    since = date.today().isoformat()
    until = (date.today() + timedelta(days=days_ahead)).isoformat()
    rows = await db.op_slots.find(
        {"partner_id": pid, "tenant_id": tid,
          "date": {"$gte": since, "$lte": until}},
        {"_id": 0}).sort([("date", 1), ("time", 1)]).to_list(2000)
    # Group by doctor + date for the UI
    grouped: dict = {}
    for s in rows:
        key = f"{s['doctor_id']}·{s['date']}"
        grouped.setdefault(key, {"doctor_id": s["doctor_id"],
                                     "doctor_name": s.get("doctor_name"),
                                     "date": s["date"], "slots": []})
        s["available"] = s["capacity"] > s["booked_count"]
        grouped[key]["slots"].append(s)
    return {"days": list(grouped.values()), "count": len(rows)}


@me_router.post("/op/book")
async def book_op_slot(body: OpBookingIn, request: Request):
    """Optimistic-locked slot booking. Rejects double-booking via
    conditional update on the capacity counter."""
    tid = "tenant_rescigo_default"
    slot = await db.op_slots.find_one(
        {"id": body.slot_id, "tenant_id": tid}, {"_id": 0})
    if not slot: raise HTTPException(404, "Slot not found")
    if slot["booked_count"] >= slot["capacity"]:
        raise HTTPException(409, "Slot full")
    if body.is_instabook and slot.get("instabook_used", 0) >= slot.get("instabook_cap", 1):
        raise HTTPException(409, "InstaBook cap reached for this slot")
    # Check partner not fairness-paused for InstaBook
    if body.is_instabook:
        p = await db.service_partners.find_one(
            {"id": slot["partner_id"]}, {"_id": 0, "instabook_paused": 1})
        if p and p.get("instabook_paused"):
            raise HTTPException(403, "InstaBook is paused for this clinic")
    # Optimistic lock: increment counter only if still under capacity
    upd = {"$inc": {"booked_count": 1}}
    if body.is_instabook: upd["$inc"]["instabook_used"] = 1
    r = await db.op_slots.update_one(
        {"id": body.slot_id,
          "booked_count": slot["booked_count"]},
        upd)
    if r.modified_count == 0:
        raise HTTPException(409, "Slot just taken — please pick another")
    # Compute fee
    fee = 0
    if body.is_instabook:
        tier_fees = {"swift":99, "priority":149, "urgent":249}
        fee = tier_fees.get(body.instabook_tier or "swift", 99)
    booking = {
        "id": new_id(),
        "booking_no": "OP" + datetime.now(timezone.utc).strftime("%y%m%d")
                        + new_id().replace("-", "")[:5].upper(),
        "tenant_id": tid,
        "slot_id": body.slot_id,
        "partner_id": slot["partner_id"],
        "doctor_id": slot["doctor_id"],
        "doctor_name": slot.get("doctor_name"),
        "date": slot["date"],
        "time": slot["time"],
        "customer_id": body.customer_id,
        "customer_name": body.customer_name,
        "customer_phone": body.customer_phone,
        "is_instabook": body.is_instabook,
        "instabook_tier": body.instabook_tier,
        "fee": fee,
        "status": "booked",
        "notes": body.notes,
        "booked_at": now_iso(),
    }
    await db.op_bookings.insert_one(booking)
    # Also write an instabook_bookings row for the fairness watchdog
    await db.instabook_bookings.insert_one({
        "id": new_id(),
        "tenant_id": tid,
        "provider_id": slot["partner_id"],
        "is_instabook": body.is_instabook,
        "wait_seconds": 0,   # will be populated on check-in
        "created_at": now_iso(),
        "booking_id": booking["id"],
    })
    booking.pop("_id", None)
    return booking


@me_router.post("/op/{booking_id}/checkin")
async def op_checkin(booking_id: str):
    """Partner desk / kiosk checks the patient in on arrival. Starts
    the live queue counter and computes wait_seconds for fairness."""
    b = await db.op_bookings.find_one(
        {"id": booking_id}, {"_id": 0})
    if not b: raise HTTPException(404, "Booking not found")
    if b.get("checked_in_at"):
        return b
    now = now_iso()
    # Wait_seconds = check-in ts - booked_at ts
    try:
        wait = int((datetime.fromisoformat(now.replace("Z","+00:00"))
                     - datetime.fromisoformat(b["booked_at"].replace("Z","+00:00"))
                    ).total_seconds())
    except Exception:
        wait = 0
    await db.op_bookings.update_one(
        {"id": booking_id},
        {"$set": {"status":"checked_in", "checked_in_at": now}})
    await db.instabook_bookings.update_one(
        {"booking_id": booking_id},
        {"$set": {"wait_seconds": wait}})
    return await db.op_bookings.find_one({"id": booking_id}, {"_id": 0})


@me_router.get("/op/{booking_id}/queue-position")
async def op_queue_position(booking_id: str):
    """Live queue position: how many InstaBook + earlier-checked-in
    patients are ahead of this one at the same partner today."""
    b = await db.op_bookings.find_one(
        {"id": booking_id}, {"_id": 0})
    if not b: raise HTTPException(404, "Booking not found")
    if not b.get("checked_in_at"):
        return {"status":"not_checked_in"}
    # InstaBook takes precedence, then earlier check-ins
    ahead = await db.op_bookings.count_documents({
        "partner_id": b["partner_id"],
        "doctor_id": b["doctor_id"],
        "date": b["date"],
        "status": "checked_in",
        "id": {"$ne": booking_id},
        "$or": [
            {"is_instabook": True, "checked_in_at": {"$lte": b["checked_in_at"]}},
            {"checked_in_at": {"$lt": b["checked_in_at"]},
              "is_instabook": {"$ne": True}},
        ],
    })
    return {"position": ahead + 1,
             "eta_minutes": ahead * 10,   # 10 min avg consult
             "is_instabook": b.get("is_instabook", False),
             "status": b.get("status")}


@router.get("/op-bookings")
async def list_op_bookings(days: int = 7,
                              user: dict = Depends(ADMIN_DEP)):
    since = (date.today() - timedelta(days=days)).isoformat()
    rows = await db.op_bookings.find(
        {"tenant_id": user["tenant_id"],
          "date": {"$gte": since}},
        {"_id": 0}).sort([("date",-1),("time",1)]).to_list(500)
    return {"bookings": rows, "count": len(rows)}


# ==================================================================
# 2. Prescription → Pharmacy Auto-quote
# ==================================================================
DRUG_MASTER_SEED = [
    # (code, brand, generic, strength, form, price)
    ("PARA500",   "Crocin",   "Paracetamol",     "500mg",  "tab",  30),
    ("PARA650",   "Dolo",     "Paracetamol",     "650mg",  "tab",  35),
    ("AMOXI500",  "Mox",      "Amoxicillin",     "500mg",  "cap", 120),
    ("AZI500",    "Azithral", "Azithromycin",    "500mg",  "tab", 180),
    ("METFOR500", "Glycomet", "Metformin",       "500mg",  "tab",  45),
    ("METFOR850", "Glycomet-850", "Metformin",   "850mg",  "tab",  85),
    ("AMLOD5",    "Amlong",   "Amlodipine",      "5mg",    "tab",  60),
    ("TELMI40",   "Telma",    "Telmisartan",     "40mg",   "tab",  95),
    ("ATOR10",    "Atorva",   "Atorvastatin",    "10mg",   "tab",  75),
    ("PANTO40",   "Pantop",   "Pantoprazole",    "40mg",   "tab", 110),
    ("ONDO4",     "Emeset",   "Ondansetron",     "4mg",    "tab",  40),
    ("CETI10",    "Cetzine",  "Cetirizine",      "10mg",   "tab",  25),
    ("DICLO50",   "Voveran",  "Diclofenac",      "50mg",   "tab",  35),
    ("MONTE10",   "Montek",   "Montelukast",     "10mg",   "tab", 140),
    ("SALB100",   "Asthalin", "Salbutamol",      "100mcg", "inh", 220),
    ("INSULIN",   "Huminsulin", "Insulin",       "40IU/ml","vial",380),
]


class RxUploadIn(BaseModel):
    image_base64: str
    customer_id: Optional[str] = None
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    delivery_address: Optional[str] = None


async def _seed_drug_master() -> None:
    if await db.drug_master.count_documents({}) > 0: return
    docs = []
    for code, brand, generic, strength, form, price in DRUG_MASTER_SEED:
        docs.append({"id": new_id(), "code": code, "brand": brand,
                       "generic": generic, "strength": strength,
                       "form": form, "unit_price": price,
                       "stock": 100, "created_at": now_iso()})
    await db.drug_master.insert_many(docs)
    logger.info(f"Seeded {len(docs)} drugs in drug_master.")


@me_router.post("/pharmacy/rx-upload")
async def rx_upload(body: RxUploadIn, request: Request):
    """Customer uploads Rx image → Gemini Vision extracts drug lines →
    we match against drug_master → return a pharmacy quote for review."""
    api_key = os.environ.get("EMERGENT_LLM_KEY")
    if not api_key:
        raise HTTPException(500, "LLM key not configured")
    # Basic sanity check on the image
    try:
        b64 = body.image_base64
        if b64.startswith("data:"):
            b64 = b64.split(",", 1)[1]
        # Validate it decodes
        base64.b64decode(b64, validate=False)
    except Exception:
        raise HTTPException(400, "Invalid base64 image")

    from emergentintegrations.llm.chat import (
        LlmChat, UserMessage, ImageContent
    )
    system = """You are a pharmacy triage assistant. Extract prescription
lines from the uploaded image. Return ONLY valid JSON with this shape:
{ "drugs": [ { "name": "<drug name as written>",
                "strength": "<mg / ml if visible>",
                "quantity": <integer, e.g. 10>,
                "instructions": "<dose sig if visible>" } ],
  "doctor_name": "<if visible>",
  "date_on_rx": "<YYYY-MM-DD if visible>"
}
If you can't read the prescription confidently, return empty drugs array."""
    chat = LlmChat(api_key=api_key,
                     session_id=f"rx-{new_id()}",
                     system_message=system).with_model("gemini", "gemini-2.5-flash")
    try:
        msg = UserMessage(
            text="Extract drugs from this prescription image.",
            file_contents=[ImageContent(image_base64=b64)],
        )
        raw = await chat.send_message(msg)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"rx OCR call failed: {e}")
        raise HTTPException(502, "Rx OCR service unavailable")
    # Parse
    text = (raw or "").strip().strip("`")
    if "\n" in text and text.split("\n", 1)[0].startswith("json"):
        text = text.split("\n", 1)[1]
    try:
        parsed = json.loads(text)
    except Exception:
        parsed = {"drugs": [], "doctor_name": None, "date_on_rx": None}
    drugs_extracted = parsed.get("drugs", []) or []

    # Match each drug against drug_master by fuzzy generic/brand
    matched = []
    unmatched = []
    all_drugs = await db.drug_master.find({}, {"_id": 0}).to_list(200)
    for line in drugs_extracted:
        name = (line.get("name") or "").lower()
        strength = (line.get("strength") or "").lower().replace(" ", "")
        best = None
        for d in all_drugs:
            g = d["generic"].lower(); b = d["brand"].lower()
            s = d["strength"].lower().replace(" ", "")
            if g in name or b in name:
                if not strength or strength == s:
                    best = d; break
                if best is None:
                    best = d   # partial match
        if best:
            qty = max(1, int(line.get("quantity") or 10))
            matched.append({
                "code": best["code"], "brand": best["brand"],
                "generic": best["generic"], "strength": best["strength"],
                "form": best["form"], "unit_price": best["unit_price"],
                "quantity": qty, "line_total": qty * best["unit_price"],
                "instructions": line.get("instructions"),
                "in_stock": best.get("stock", 0) >= qty,
            })
        else:
            unmatched.append(line)
    subtotal = sum(m["line_total"] for m in matched)
    delivery_fee = 40 if subtotal < 500 else 0
    quote = {
        "id": new_id(),
        "quote_no": "PHQ" + datetime.now(timezone.utc).strftime("%y%m%d")
                        + new_id().replace("-", "")[:5].upper(),
        "tenant_id": "tenant_rescigo_default",
        "customer_id": body.customer_id,
        "customer_name": body.customer_name,
        "customer_phone": body.customer_phone,
        "delivery_address": body.delivery_address,
        "drugs_extracted": drugs_extracted,
        "matched": matched,
        "unmatched": unmatched,
        "doctor_name": parsed.get("doctor_name"),
        "date_on_rx": parsed.get("date_on_rx"),
        "subtotal": subtotal,
        "delivery_fee": delivery_fee,
        "total": subtotal + delivery_fee,
        "status": "quoted",
        "created_at": now_iso(),
    }
    await db.pharmacy_quotes.insert_one(quote)
    quote.pop("_id", None)
    return quote


@me_router.post("/pharmacy/quotes/{qid}/accept")
async def rx_quote_accept(qid: str, request: Request):
    """Customer accepts a quote → we open a `pharmacy_delivery` HSR
    and mark the quote as confirmed."""
    q = await db.pharmacy_quotes.find_one({"id": qid}, {"_id": 0})
    if not q: raise HTTPException(404, "Quote not found")
    if q["status"] != "quoted":
        raise HTTPException(400, f"Quote already {q['status']}")
    svc = await db.services_catalogue.find_one(
        {"code": "pharmacy_delivery", "arm": "health"}, {"_id": 0})
    hsr_no = "HSR" + datetime.now(timezone.utc).strftime("%y%m%d") + \
              new_id().replace("-", "")[:5].upper()
    hsr = {
        "id": new_id(), "hsr_no": hsr_no,
        "tenant_id": q["tenant_id"],
        "customer_id": q.get("customer_id"),
        "customer_name": q.get("customer_name"),
        "customer_phone": q.get("customer_phone"),
        "service_code": "pharmacy_delivery",
        "service_name": svc.get("name") if svc else "Pharmacy Delivery",
        "urgency": "priority",
        "status": "new",
        "address": q.get("delivery_address"),
        "notes": f"[Rx auto-quote] {len(q['matched'])} drug(s) · ₹{q['total']} · quote {q['quote_no']}",
        "source": "rx_autoquote",
        "quote_id": qid,
        "created_at": now_iso(),
    }
    await db.health_service_requests.insert_one(hsr)
    await db.pharmacy_quotes.update_one(
        {"id": qid},
        {"$set": {"status":"confirmed",
                    "confirmed_at": now_iso(),
                    "hsr_id": hsr["id"], "hsr_no": hsr_no}})
    hsr.pop("_id", None)
    return {"hsr": hsr, "quote_no": q["quote_no"]}


@router.get("/pharmacy/quotes")
async def list_pharmacy_quotes(days: int = 7, status: Optional[str] = None,
                                  user: dict = Depends(ADMIN_DEP)):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"tenant_id": user["tenant_id"], "created_at": {"$gte": since}}
    if status and status != "all": q["status"] = status
    rows = await db.pharmacy_quotes.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(500)
    return {"quotes": rows, "count": len(rows)}


@router.get("/pharmacy/drug-master")
async def list_drug_master(user: dict = Depends(ADMIN_DEP)):
    rows = await db.drug_master.find({}, {"_id": 0}).sort(
        "generic", 1).to_list(500)
    return {"drugs": rows, "count": len(rows)}


# ==================================================================
# 3. Home Nursing / Physio Scheduling
# ==================================================================
class NurseShiftIn(BaseModel):
    nurse_id: str
    nurse_name: str
    kind: Literal["nurse", "physio"] = "nurse"
    date: str   # YYYY-MM-DD
    start_time: str = "09:00"
    end_time: str = "18:00"
    max_visits: int = 8
    zone: Optional[str] = None
    active: bool = True


class NurseVisitIn(BaseModel):
    shift_id: str
    hsr_id: Optional[str] = None
    customer_id: Optional[str] = None
    customer_name: str
    customer_phone: str
    address: str
    planned_time: str   # HH:MM
    service_code: Optional[str] = None
    notes: Optional[str] = None


class VisitNoteIn(BaseModel):
    vitals: Optional[dict] = None       # bp / sugar / spo2 / temp
    procedures_done: Optional[List[str]] = None
    supplies_used: Optional[List[dict]] = None
    next_visit_at: Optional[str] = None
    notes: str
    photo_urls: Optional[List[str]] = None


@router.post("/nurses/shifts")
async def create_nurse_shift(body: NurseShiftIn,
                                user: dict = Depends(ADMIN_DEP)):
    if await db.nurse_shifts.find_one(
        {"tenant_id": user["tenant_id"], "nurse_id": body.nurse_id,
          "date": body.date}):
        raise HTTPException(409, "Shift already exists for this nurse/day")
    doc = body.model_dump()
    doc.update({"id": new_id(), "tenant_id": user["tenant_id"],
                 "created_at": now_iso(), "created_by": user["id"],
                 "visits_planned": 0})
    await db.nurse_shifts.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.get("/nurses/shifts")
async def list_nurse_shifts(date_from: Optional[str] = None,
                              nurse_id: Optional[str] = None,
                              user: dict = Depends(ADMIN_DEP)):
    q = {"tenant_id": user["tenant_id"]}
    if date_from: q["date"] = {"$gte": date_from}
    if nurse_id: q["nurse_id"] = nurse_id
    rows = await db.nurse_shifts.find(q, {"_id": 0}).sort(
        [("date", 1), ("start_time", 1)]).to_list(500)
    return {"shifts": rows, "count": len(rows)}


@router.post("/nurses/visits")
async def assign_visit(body: NurseVisitIn,
                          user: dict = Depends(ADMIN_DEP)):
    shift = await db.nurse_shifts.find_one(
        {"id": body.shift_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not shift: raise HTTPException(404, "Shift not found")
    if shift.get("visits_planned", 0) >= shift["max_visits"]:
        raise HTTPException(409, f"Shift full ({shift['max_visits']} visits max)")
    doc = body.model_dump()
    doc.update({
        "id": new_id(),
        "visit_no": "NV" + datetime.now(timezone.utc).strftime("%y%m%d")
                        + new_id().replace("-", "")[:5].upper(),
        "tenant_id": user["tenant_id"],
        "nurse_id": shift["nurse_id"],
        "nurse_name": shift["nurse_name"],
        "kind": shift["kind"],
        "date": shift["date"],
        "status": "planned",
        "created_at": now_iso(),
        "assigned_by": user["id"],
    })
    await db.nurse_visits.insert_one(doc)
    await db.nurse_shifts.update_one(
        {"id": body.shift_id}, {"$inc": {"visits_planned": 1}})
    doc.pop("_id", None)
    return doc


@router.get("/nurses/visits")
async def list_visits(date_from: Optional[str] = None,
                        nurse_id: Optional[str] = None,
                        status: Optional[str] = None,
                        user: dict = Depends(ADMIN_DEP)):
    q = {"tenant_id": user["tenant_id"]}
    if date_from: q["date"] = {"$gte": date_from}
    if nurse_id: q["nurse_id"] = nurse_id
    if status: q["status"] = status
    rows = await db.nurse_visits.find(q, {"_id": 0}).sort(
        [("date",1),("planned_time",1)]).to_list(500)
    return {"visits": rows, "count": len(rows)}


@router.post("/nurses/visits/{vid}/start")
async def start_visit(vid: str, user: dict = Depends(ADMIN_DEP)):
    r = await db.nurse_visits.update_one(
        {"id": vid, "tenant_id": user["tenant_id"]},
        {"$set": {"status":"in_progress", "started_at": now_iso()}})
    if not r.matched_count: raise HTTPException(404, "Visit not found")
    return await db.nurse_visits.find_one({"id": vid}, {"_id": 0})


@router.post("/nurses/visits/{vid}/complete")
async def complete_visit(vid: str, body: VisitNoteIn,
                            user: dict = Depends(ADMIN_DEP)):
    v = await db.nurse_visits.find_one(
        {"id": vid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not v: raise HTTPException(404, "Visit not found")
    await db.nurse_visits.update_one(
        {"id": vid},
        {"$set": {"status":"completed", "completed_at": now_iso(),
                    "visit_note": body.model_dump(exclude_unset=True),
                    "completed_by": user["id"]}})
    # If the visit was tied to an HSR, mark that HSR completed too
    if v.get("hsr_id"):
        await db.health_service_requests.update_one(
            {"id": v["hsr_id"]},
            {"$set": {"status":"completed", "completed_at": now_iso()},
              "$push": {"history": {"at": now_iso(), "status":"completed",
                                       "by": user["id"], "note":"Nurse visit closed"}}})
    return await db.nurse_visits.find_one({"id": vid}, {"_id": 0})


async def seed_and_backfill() -> None:
    """Boot-time hook — seed drug master + create indexes."""
    try:
        await _seed_drug_master()
    except Exception as e:   # noqa: BLE001
        logger.warning(f"drug_master seed skipped: {e}")
    try:
        await db.op_slots.create_index(
            [("partner_id",1),("doctor_id",1),("date",1),("time",1)],
            unique=True)
        await db.op_bookings.create_index([("slot_id",1)])
        await db.op_bookings.create_index([("partner_id",1),("date",1)])
        await db.nurse_shifts.create_index(
            [("tenant_id",1),("nurse_id",1),("date",1)], unique=True)
        await db.nurse_visits.create_index([("shift_id",1)])
        await db.pharmacy_quotes.create_index([("tenant_id",1),("created_at",-1)])
    except Exception as e:
        logger.warning(f"wave2 index setup skipped: {e}")
