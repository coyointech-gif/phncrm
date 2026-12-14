"""Phase 5 — Health Service Booking module.

Adds doctor consultation, lab test, and ambulance booking on top of the
`service_partners` foundation (Phase 1). Reuses the customer-app JWT
(`get_current_customer`) and the partner JWT (`get_current_partner`).

Collections:
  • doctor_profiles      — extends a `service_partners` doc with medical
                            specialty + per-mode fees + weekly slot template
  • lab_tests            — catalog of tests offered by a single lab partner
  • ambulance_vehicles   — fleet of a single ambulance partner
  • health_bookings      — unified bookings: type ∈ {doctor, lab, ambulance}

Design choices:
  • One bookings collection (vs. three) keeps customer "My Bookings" lookups
    O(1). Each row carries `type` + a `details` blob with type-specific
    fields (chief_complaint, sample_type, pickup_address, vehicle_class…).
  • Slots are computed on the fly from the doctor's weekly template +
    existing booking dates — no pre-materialisation.
  • Lab reports are stored as base64 inside the booking doc (small PDFs are
    fine; large files should live behind the existing `/api/media` mount,
    but we keep the v1 simple).
"""
import re
import base64
import logging
from datetime import datetime, timezone, timedelta, date as date_cls
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, audit, get_current_customer
from service_partners_routes import get_current_partner

logger = logging.getLogger("health_booking")

partner_router = APIRouter(prefix="/service-partners/me",
                            tags=["health-partner"])
customer_router = APIRouter(prefix="/me", tags=["health-customer"])


BOOKING_TYPES = {"doctor", "lab", "ambulance"}

# Doctor consultation modes
CONSULT_MODES = {"teleconsult", "clinic", "home"}

# Booking lifecycle (kept generic across the three sub-types)
BOOKING_STATUSES = [
    "requested",      # customer just booked
    "confirmed",      # partner accepted (or auto-accepted)
    "in_progress",    # doctor visiting, sample collected, ambulance dispatched
    "completed",      # consult done / report uploaded / drop done
    "cancelled",      # by customer or partner
    "no_show",        # patient missed appointment
]

# Ambulance categories
AMB_CLASSES = {"BLS", "ALS", "ICU", "NEONATAL", "private"}
AMB_PURPOSES = {"emergency_assistance", "hospital_transfer", "opd_visit", "patient_discharge", "other"}
AMB_REQUEST_TYPES = {"emergency", "scheduled"}

# Lab sample types
LAB_SAMPLES = {"blood", "urine", "stool", "swab", "imaging", "other"}

# Test groups for the customer category chips, matched on name / code / description.
LAB_GROUPS = [
    ("Full Body Checkup", r"full\s*body|master\s*health|executive|wellness|package|profile\s*plus"),
    ("Diabetes", r"hba1c|glucose|sugar|diabet|insulin|\bfbs\b|\bppbs\b|\brbs\b"),
    ("Liver", r"liver|\blft\b|sgot|sgpt|bilirubin|hepat|\balt\b|\bast\b"),
    ("Kidney", r"kidney|\bkft\b|\brft\b|renal|creatinine|\burea\b|egfr|uric"),
    ("Thyroid", r"thyroid|\btsh\b|\bt3\b|\bt4\b"),
    ("Heart", r"lipid|cholesterol|cardiac|troponin|ecg|heart|hdl|ldl|triglycer"),
    ("Blood", r"cbc|blood\s*count|haemo|hemo|esr|platelet|hb\b|blood\s*group"),
    ("Vitamins", r"vitamin|\bvit\s*[bd]|\bb12\b|\biron\b|ferritin|calcium"),
    ("Infection", r"dengue|malaria|typhoid|widal|covid|hiv|hbsag|crp|culture"),
    ("Urine & Stool", r"urine|stool|routine\s*exam"),
    ("Women's Health", r"pregnan|beta\s*hcg|pcod|\bfsh\b|\blh\b|prolactin|\bpap\b|mammo"),
]


def lab_groups(text: str) -> list:
    t = (text or "").lower()
    return [g for g, rx in LAB_GROUPS if re.search(rx, t)]


# Weekdays (Mon=0 … Sun=6 to match Python's datetime.weekday())
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


# ============================================================
# Models — Doctor side
# ============================================================
class DoctorProfileIn(BaseModel):
    specialty: str = Field(..., min_length=2, max_length=80)
    qualifications: Optional[str] = None    # "MBBS, MD (Cardiology)"
    registration_no: Optional[str] = None   # MCI / state medical council reg
    bio: Optional[str] = None
    photo_url: Optional[str] = None
    languages: List[str] = Field(default_factory=list)
    years_experience: Optional[int] = None
    # Fees per mode (None means mode disabled)
    fee_teleconsult: Optional[float] = None
    fee_clinic: Optional[float] = None
    fee_home: Optional[float] = None
    # Default consult duration (minutes). Used to derive slot grid.
    consult_duration_min: int = Field(default=15, ge=5, le=120)


class SlotWindowIn(BaseModel):
    """A single recurring weekly availability window."""
    weekday: str                    # "mon" … "sun"
    start_time: str                 # "09:00"
    end_time: str                   # "13:00"
    modes: List[str] = Field(default_factory=lambda: ["clinic"])


class DoctorScheduleIn(BaseModel):
    windows: List[SlotWindowIn]


# ============================================================
# Models — Lab side
# ============================================================
class LabTestIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=160)
    code: Optional[str] = None              # NABL code, internal short code
    description: Optional[str] = None
    sample_type: str = "blood"
    price: float = Field(..., ge=0)
    home_collection_fee: float = Field(default=0, ge=0)
    prep_notes: Optional[str] = None        # "Fasting 8h", "First-pass urine"
    report_tat_hours: int = Field(default=24, ge=1, le=720)
    is_active: bool = True


class LabTestUpdate(BaseModel):
    name: Optional[str] = None
    code: Optional[str] = None
    description: Optional[str] = None
    sample_type: Optional[str] = None
    price: Optional[float] = None
    home_collection_fee: Optional[float] = None
    prep_notes: Optional[str] = None
    report_tat_hours: Optional[int] = None
    is_active: Optional[bool] = None


# ============================================================
# Models — Ambulance side
# ============================================================
class AmbulanceVehicleIn(BaseModel):
    registration_no: str = Field(..., min_length=4, max_length=20)
    vehicle_class: str = "BLS"      # BLS / ALS / ICU / private
    driver_name: Optional[str] = None
    driver_phone: Optional[str] = None
    equipped: List[str] = Field(default_factory=list)   # ["oxygen","ventilator"]
    base_fare: float = Field(default=0, ge=0)
    per_km_rate: float = Field(default=0, ge=0)
    is_active: bool = True


class AmbulanceVehicleUpdate(BaseModel):
    vehicle_class: Optional[str] = None
    driver_name: Optional[str] = None
    driver_phone: Optional[str] = None
    equipped: Optional[List[str]] = None
    base_fare: Optional[float] = None
    per_km_rate: Optional[float] = None
    is_active: Optional[bool] = None


# ============================================================
# Models — Customer booking
# ============================================================
class DoctorBookingIn(BaseModel):
    partner_id: str
    mode: str                                # teleconsult / clinic / home
    slot_date: str                           # "2026-05-04"
    slot_time: str                           # "11:30"
    chief_complaint: Optional[str] = None
    patient_name: Optional[str] = None
    patient_age: Optional[int] = None
    patient_gender: Optional[str] = None
    address: Optional[str] = None            # required for home visits
    phone: Optional[str] = None


class LabBookingIn(BaseModel):
    partner_id: str
    test_ids: List[str]                      # multiple tests in one booking
    visit_type: str = "home"                 # home / walk_in
    slot_date: str
    slot_time: str
    address: Optional[str] = None            # required for home
    phone: Optional[str] = None
    patient_name: Optional[str] = None
    patient_age: Optional[int] = None
    patient_gender: Optional[str] = None
    prescription_url: Optional[str] = None


class AmbulanceBookingIn(BaseModel):
    partner_id: str
    request_type: str = "emergency"          # emergency / scheduled
    vehicle_class: str = "BLS"
    pickup_address: str
    pickup_lat: Optional[float] = None
    pickup_lng: Optional[float] = None
    drop_address: Optional[str] = None
    drop_lat: Optional[float] = None
    drop_lng: Optional[float] = None
    drop_hospital_id: Optional[str] = None    # attach to a hospital → EmDispatch
    vehicle_id: Optional[str] = None          # the vehicle the customer picked on the map
    purpose: Optional[str] = None             # emergency_assistance / hospital_transfer / opd_visit / …
    category: Optional[str] = Field(None, max_length=40)  # landing category tapped
    scheduled_at: Optional[str] = None       # ISO; null for emergency
    patient_name: Optional[str] = None
    patient_age: Optional[int] = None
    contact_phone: Optional[str] = None
    notes: Optional[str] = None
    chief_complaint: Optional[str] = None
    payment_method: Optional[str] = Field(default=None, pattern="^(wallet|razorpay|cash)$")
    fare_total: Optional[float] = Field(default=None, ge=0)


class BookingStatusIn(BaseModel):
    status: str
    note: Optional[str] = None


class AmbulanceQuoteIn(BaseModel):
    partner_id: str
    vehicle_class: str = "BLS"
    vehicle_id: Optional[str] = None
    pickup_lat: float
    pickup_lng: float
    drop_lat: Optional[float] = None
    drop_lng: Optional[float] = None


class LabReportUploadIn(BaseModel):
    file_name: str
    content_base64: str                      # data:application/pdf;base64,...
    notes: Optional[str] = None


# ============================================================
# Helpers
# ============================================================
async def _next_booking_no(tenant_id: str, prefix: str) -> str:
    yr = datetime.now(timezone.utc).year
    key = f"{prefix}_no_{tenant_id}_{yr}"
    doc = await db.counters.find_one_and_update(
        {"_id": key},
        {"$inc": {"n": 1}},
        upsert=True, return_document=True,
    )
    n = (doc or {}).get("n", 1)
    return f"RSG-{prefix.upper()}-{yr}-{n:05d}"


async def _require_partner_subcategory(ctx: dict, allowed: set[str]):
    sub = ctx["partner"].get("subcategory")
    if sub not in allowed:
        raise HTTPException(403,
            f"This action is only available for partners of type {sorted(allowed)}; "
            f"your account is '{sub}'.")


async def _get_partner_or_404(partner_id: str, tenant_id: str,
                                allowed_subs: Optional[set[str]] = None) -> dict:
    p = await db.service_partners.find_one(
        {"id": partner_id, "tenant_id": tenant_id, "is_active": True},
        {"_id": 0},
    )
    if not p:
        raise HTTPException(404, "Partner not found or unavailable")
    if allowed_subs and p.get("subcategory") not in allowed_subs:
        raise HTTPException(400,
            f"Partner is type '{p.get('subcategory')}', not in {sorted(allowed_subs)}")
    return p


def _parse_hhmm(s: str) -> tuple[int, int]:
    h, m = s.split(":", 1)
    return int(h), int(m)


def _add_min(hhmm: str, mins: int) -> str:
    h, m = _parse_hhmm(hhmm)
    total = h * 60 + m + mins
    total = max(0, min(total, 23 * 60 + 59))
    return f"{total // 60:02d}:{total % 60:02d}"


# ============================================================
# PARTNER — DOCTOR
# ============================================================
@partner_router.get("/doctor/profile")
async def doctor_get_profile(ctx: dict = Depends(get_current_partner)):
    await _require_partner_subcategory(ctx, {"doctor"})
    prof = await db.doctor_profiles.find_one(
        {"partner_id": ctx["partner"]["id"]}, {"_id": 0},
    )
    sched = await db.doctor_schedules.find_one(
        {"partner_id": ctx["partner"]["id"]}, {"_id": 0},
    )
    return {"profile": prof, "schedule": sched}


@partner_router.put("/doctor/profile")
async def doctor_update_profile(body: DoctorProfileIn,
                                  ctx: dict = Depends(get_current_partner)):
    await _require_partner_subcategory(ctx, {"doctor"})
    # Validate that at least one fee/mode is enabled
    if all(v is None for v in (body.fee_teleconsult, body.fee_clinic, body.fee_home)):
        raise HTTPException(400, "Enable at least one consultation mode (teleconsult / clinic / home)")
    patch = {**body.model_dump(),
              "partner_id": ctx["partner"]["id"],
              "tenant_id": ctx["partner"]["tenant_id"],
              "updated_at": now_iso()}
    existing = await db.doctor_profiles.find_one(
        {"partner_id": ctx["partner"]["id"]}, {"_id": 0},
    )
    if existing:
        await db.doctor_profiles.update_one(
            {"partner_id": ctx["partner"]["id"]}, {"$set": patch},
        )
    else:
        patch["id"] = new_id()
        patch["created_at"] = now_iso()
        await db.doctor_profiles.insert_one(patch)
    await audit(ctx["partner"]["tenant_id"], ctx["user"]["id"],
                "doctor.profile.update", ctx["partner"]["id"])
    return await db.doctor_profiles.find_one(
        {"partner_id": ctx["partner"]["id"]}, {"_id": 0},
    )


@partner_router.put("/doctor/schedule")
async def doctor_update_schedule(body: DoctorScheduleIn,
                                    ctx: dict = Depends(get_current_partner)):
    await _require_partner_subcategory(ctx, {"doctor"})
    for w in body.windows:
        if w.weekday not in WEEKDAYS:
            raise HTTPException(400, f"weekday must be one of {WEEKDAYS}")
        if not all(m in CONSULT_MODES for m in w.modes):
            raise HTTPException(400, f"modes must be a subset of {sorted(CONSULT_MODES)}")
        try:
            _parse_hhmm(w.start_time)
            _parse_hhmm(w.end_time)
        except Exception:
            raise HTTPException(400, "time must be HH:MM")
    doc = {
        "partner_id": ctx["partner"]["id"],
        "tenant_id": ctx["partner"]["tenant_id"],
        "windows": [w.model_dump() for w in body.windows],
        "updated_at": now_iso(),
    }
    existing = await db.doctor_schedules.find_one(
        {"partner_id": ctx["partner"]["id"]}, {"_id": 0},
    )
    if existing:
        await db.doctor_schedules.update_one(
            {"partner_id": ctx["partner"]["id"]}, {"$set": doc},
        )
    else:
        doc["id"] = new_id()
        doc["created_at"] = now_iso()
        await db.doctor_schedules.insert_one(doc)
    return await db.doctor_schedules.find_one(
        {"partner_id": ctx["partner"]["id"]}, {"_id": 0},
    )


# ============================================================
# PARTNER — LAB
# ============================================================
@partner_router.get("/lab/tests")
async def lab_list_tests(ctx: dict = Depends(get_current_partner)):
    await _require_partner_subcategory(ctx, {"lab"})
    rows = await db.lab_tests.find(
        {"partner_id": ctx["partner"]["id"]}, {"_id": 0},
    ).sort("created_at", -1).to_list(2000)
    return {"tests": rows}


@partner_router.post("/lab/tests")
async def lab_create_test(body: LabTestIn,
                            ctx: dict = Depends(get_current_partner)):
    await _require_partner_subcategory(ctx, {"lab"})
    if body.sample_type not in LAB_SAMPLES:
        raise HTTPException(400, f"sample_type must be one of {sorted(LAB_SAMPLES)}")
    tid = new_id()
    doc = {
        "id": tid,
        "partner_id": ctx["partner"]["id"],
        "tenant_id": ctx["partner"]["tenant_id"],
        **body.model_dump(),
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    await db.lab_tests.insert_one(doc)
    doc.pop("_id", None)
    return doc


@partner_router.put("/lab/tests/{tid}")
async def lab_update_test(tid: str, body: LabTestUpdate,
                            ctx: dict = Depends(get_current_partner)):
    await _require_partner_subcategory(ctx, {"lab"})
    patch = {k: v for k, v in body.model_dump(exclude_unset=True).items()
              if v is not None}
    if not patch:
        t = await db.lab_tests.find_one(
            {"id": tid, "partner_id": ctx["partner"]["id"]}, {"_id": 0},
        )
        if not t:
            raise HTTPException(404, "Test not found")
        return t
    patch["updated_at"] = now_iso()
    res = await db.lab_tests.update_one(
        {"id": tid, "partner_id": ctx["partner"]["id"]}, {"$set": patch},
    )
    if not res.matched_count:
        raise HTTPException(404, "Test not found")
    return await db.lab_tests.find_one({"id": tid}, {"_id": 0})


@partner_router.delete("/lab/tests/{tid}")
async def lab_delete_test(tid: str, ctx: dict = Depends(get_current_partner)):
    await _require_partner_subcategory(ctx, {"lab"})
    res = await db.lab_tests.delete_one(
        {"id": tid, "partner_id": ctx["partner"]["id"]},
    )
    if not res.deleted_count:
        raise HTTPException(404, "Test not found")
    return {"ok": True}


# ============================================================
# PARTNER — AMBULANCE
# ============================================================
@partner_router.get("/ambulance/vehicles")
async def amb_list_vehicles(ctx: dict = Depends(get_current_partner)):
    await _require_partner_subcategory(ctx, {"ambulance"})
    rows = await db.ambulance_vehicles.find(
        {"partner_id": ctx["partner"]["id"]}, {"_id": 0},
    ).sort("created_at", -1).to_list(500)
    return {"vehicles": rows}


@partner_router.post("/ambulance/vehicles")
async def amb_create_vehicle(body: AmbulanceVehicleIn,
                                ctx: dict = Depends(get_current_partner)):
    await _require_partner_subcategory(ctx, {"ambulance"})
    if body.vehicle_class not in AMB_CLASSES:
        raise HTTPException(400, f"vehicle_class must be one of {sorted(AMB_CLASSES)}")
    vid = new_id()
    doc = {
        "id": vid,
        "partner_id": ctx["partner"]["id"],
        "tenant_id": ctx["partner"]["tenant_id"],
        **body.model_dump(),
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    await db.ambulance_vehicles.insert_one(doc)
    doc.pop("_id", None)
    return doc


@partner_router.put("/ambulance/vehicles/{vid}")
async def amb_update_vehicle(vid: str, body: AmbulanceVehicleUpdate,
                                ctx: dict = Depends(get_current_partner)):
    await _require_partner_subcategory(ctx, {"ambulance"})
    patch = {k: v for k, v in body.model_dump(exclude_unset=True).items()
              if v is not None}
    if patch.get("vehicle_class") and patch["vehicle_class"] not in AMB_CLASSES:
        raise HTTPException(400, f"vehicle_class must be one of {sorted(AMB_CLASSES)}")
    if not patch:
        v = await db.ambulance_vehicles.find_one(
            {"id": vid, "partner_id": ctx["partner"]["id"]}, {"_id": 0},
        )
        if not v:
            raise HTTPException(404, "Vehicle not found")
        return v
    patch["updated_at"] = now_iso()
    res = await db.ambulance_vehicles.update_one(
        {"id": vid, "partner_id": ctx["partner"]["id"]}, {"$set": patch},
    )
    if not res.matched_count:
        raise HTTPException(404, "Vehicle not found")
    return await db.ambulance_vehicles.find_one({"id": vid}, {"_id": 0})


@partner_router.delete("/ambulance/vehicles/{vid}")
async def amb_delete_vehicle(vid: str, ctx: dict = Depends(get_current_partner)):
    await _require_partner_subcategory(ctx, {"ambulance"})
    res = await db.ambulance_vehicles.delete_one(
        {"id": vid, "partner_id": ctx["partner"]["id"]},
    )
    if not res.deleted_count:
        raise HTTPException(404, "Vehicle not found")
    return {"ok": True}


# ============================================================
# PARTNER — BOOKINGS (shared across doctor/lab/ambulance)
# ============================================================
@partner_router.get("/health-bookings")
async def partner_list_bookings(status: Optional[str] = None,
                                  type: Optional[str] = None,
                                  limit: int = 200,
                                  ctx: dict = Depends(get_current_partner)):
    q: dict = {"partner_id": ctx["partner"]["id"]}
    if status:
        q["status"] = status
    if type:
        q["type"] = type
    rows = await db.health_bookings.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(limit)
    counts = {s: 0 for s in BOOKING_STATUSES}
    for r in rows:
        counts[r.get("status", "requested")] = counts.get(r.get("status"), 0) + 1
    return {"bookings": rows, "counts": counts}


@partner_router.put("/health-bookings/{bid}/status")
async def partner_update_booking_status(bid: str, body: BookingStatusIn,
                                            ctx: dict = Depends(get_current_partner)):
    if body.status not in BOOKING_STATUSES:
        raise HTTPException(400, f"status must be one of {BOOKING_STATUSES}")
    b = await db.health_bookings.find_one(
        {"id": bid, "partner_id": ctx["partner"]["id"]}, {"_id": 0},
    )
    if not b:
        raise HTTPException(404, "Booking not found")
    timeline = b.get("timeline", [])
    timeline.append({
        "at": now_iso(), "status": body.status,
        "by": "partner", "note": body.note or "",
    })
    await db.health_bookings.update_one(
        {"id": bid},
        {"$set": {"status": body.status, "timeline": timeline,
                  "updated_at": now_iso()}},
    )
    await audit(ctx["partner"]["tenant_id"], ctx["user"]["id"],
                "health_booking.status", bid,
                meta={"status": body.status})
    if body.status == "cancelled":
        from health_booking_payments import refund_if_paid
        await refund_if_paid(b, f"Refund — provider cancelled booking {b.get('no')}")
    return await db.health_bookings.find_one({"id": bid}, {"_id": 0})


class VehicleLocationIn(BaseModel):
    lat: float
    lng: float
    heading: Optional[float] = None    # 0-360 degrees, optional


@partner_router.post("/health-bookings/{bid}/vehicle-location")
async def partner_push_vehicle_location(bid: str, body: VehicleLocationIn,
                                            ctx: dict = Depends(get_current_partner)):
    """Ambulance vehicle GPS ping — appended to a bounded track history so
    the customer's live-tracker map can animate the approach in real time.
    Partner staff drivers push this every 5-15s from the field-app."""
    b = await db.health_bookings.find_one(
        {"id": bid, "partner_id": ctx["partner"]["id"], "type": "ambulance"},
        {"_id": 0, "id": 1, "status": 1, "details.vehicle.registration_no": 1},
    )
    if not b:
        raise HTTPException(404, "Ambulance booking not found")
    if b["status"] in {"completed", "cancelled", "no_show"}:
        raise HTTPException(400, f"Booking is {b['status']}; tracking disabled")
    ping = {"lat": float(body.lat), "lng": float(body.lng),
             "heading": body.heading, "ts": now_iso()}
    await db.health_bookings.update_one(
        {"id": bid},
        {"$set": {"vehicle_location": ping, "updated_at": now_iso()},
         "$push": {"vehicle_track": {"$each": [ping], "$slice": -30}}},
    )
    reg = ((b.get("details") or {}).get("vehicle") or {}).get("registration_no")
    if reg:  # keep the vehicle's live position for the customer "nearby" map
        await db.ambulance_vehicles.update_one({"partner_id": ctx["partner"]["id"], "registration_no": reg},
                                               {"$set": {"last_location": ping}})
    return {"ok": True, "ping": ping}


@partner_router.post("/ambulance/vehicles/{vid}/location")
async def partner_vehicle_location(vid: str, body: VehicleLocationIn, ctx: dict = Depends(get_current_partner)):
    """Idle GPS ping so free vehicles appear live on the customer map."""
    ping = {"lat": float(body.lat), "lng": float(body.lng), "heading": body.heading, "ts": now_iso()}
    r = await db.ambulance_vehicles.update_one({"id": vid, "partner_id": ctx["partner"]["id"]}, {"$set": {"last_location": ping}})
    if not r.matched_count:
        raise HTTPException(404, "Vehicle not found")
    return {"ok": True, "ping": ping}


@partner_router.post("/health-bookings/{bid}/lab-report")
async def partner_upload_lab_report(bid: str, body: LabReportUploadIn,
                                        ctx: dict = Depends(get_current_partner)):
    """Lab partners upload a report (base64) against a booking. Marks completed."""
    await _require_partner_subcategory(ctx, {"lab"})
    b = await db.health_bookings.find_one(
        {"id": bid, "partner_id": ctx["partner"]["id"], "type": "lab"},
        {"_id": 0},
    )
    if not b:
        raise HTTPException(404, "Lab booking not found")
    # Validate base64 content
    raw = body.content_base64
    if "," in raw:                          # strip data URL prefix
        raw = raw.split(",", 1)[1]
    try:
        decoded = base64.b64decode(raw, validate=True)
    except Exception:
        raise HTTPException(400, "Invalid base64 content")
    if len(decoded) > 8 * 1024 * 1024:
        raise HTTPException(400, "Report file too large (max 8 MB)")
    rep_id = new_id()
    report = {
        "id": rep_id,
        "file_name": body.file_name,
        "content_base64": raw,
        "notes": body.notes or "",
        "uploaded_at": now_iso(),
        "uploaded_by": ctx["user"]["id"],
    }
    reports = b.get("reports", [])
    reports.append(report)
    timeline = b.get("timeline", [])
    timeline.append({"at": now_iso(), "status": "completed",
                      "by": "partner", "note": f"Report uploaded: {body.file_name}"})
    await db.health_bookings.update_one(
        {"id": bid},
        {"$set": {"reports": reports, "status": "completed",
                  "timeline": timeline, "updated_at": now_iso()}},
    )
    return {"ok": True, "report_id": rep_id}


# ============================================================
# CUSTOMER — DOCTOR DISCOVERY + BOOKING
# ============================================================
@customer_router.get("/health/doctors")
async def cust_list_doctors(specialty: Optional[str] = None,
                              mode: Optional[str] = None,
                              q: Optional[str] = None,
                              cust: dict = Depends(get_current_customer)):
    """List doctor partners (subcategory='doctor') with embedded profile."""
    qdoc = {"tenant_id": cust["tenant_id"], "is_active": True,
             "subcategory": "doctor"}
    if q:
        qdoc["$or"] = [
            {"name": {"$regex": re.escape(q), "$options": "i"}},
            {"business_name": {"$regex": re.escape(q), "$options": "i"}},
        ]
    partners = await db.service_partners.find(qdoc, {"_id": 0}).to_list(500)
    out = []
    for p in partners:
        prof = await db.doctor_profiles.find_one(
            {"partner_id": p["id"]}, {"_id": 0},
        )
        if not prof:
            continue
        if specialty and prof.get("specialty", "").lower() != specialty.lower():
            continue
        if mode:
            fee_key = f"fee_{mode}"
            if not prof.get(fee_key):
                continue
        # Strip internal fields
        out.append({
            "id": p["id"],
            "name": p["name"],
            "address": p.get("address"),
            "phone": p.get("phone"),
            "lat": p.get("lat"), "lng": p.get("lng"),
            "service_mode": p.get("service_mode"),
            "profile": {
                "specialty": prof.get("specialty"),
                "qualifications": prof.get("qualifications"),
                "bio": prof.get("bio"),
                "photo_url": prof.get("photo_url"),
                "languages": prof.get("languages", []),
                "years_experience": prof.get("years_experience"),
                "fee_teleconsult": prof.get("fee_teleconsult"),
                "fee_clinic": prof.get("fee_clinic"),
                "fee_home": prof.get("fee_home"),
                "consult_duration_min": prof.get("consult_duration_min", 15),
            },
        })
    return {"doctors": out, "total": len(out)}


@customer_router.get("/health/doctors/{pid}/slots")
async def cust_doctor_slots(pid: str,
                              from_date: Optional[str] = None,
                              days: int = 7,
                              mode: Optional[str] = None,
                              cust: dict = Depends(get_current_customer)):
    """Compute upcoming slots for the next `days` days from the doctor's
    weekly template. Skips already-booked slots."""
    if days < 1 or days > 30:
        raise HTTPException(400, "days must be between 1 and 30")
    await _get_partner_or_404(pid, cust["tenant_id"], {"doctor"})
    prof = await db.doctor_profiles.find_one({"partner_id": pid}, {"_id": 0})
    sched = await db.doctor_schedules.find_one({"partner_id": pid}, {"_id": 0})
    if not prof or not sched:
        return {"days": []}
    dur = int(prof.get("consult_duration_min", 15))
    from care4_routes import day_blocked, time_blocked
    modes_on = (sched.get("settings") or {}).get("modes_enabled") or {}
    cap = int((sched.get("settings") or {}).get("max_per_session") or 999)
    start = date_cls.fromisoformat(from_date) if from_date else date_cls.today()
    # Pull existing bookings in window
    end = start + timedelta(days=days)
    bookings = await db.health_bookings.find(
        {"partner_id": pid, "type": "doctor",
         "status": {"$nin": ["cancelled", "no_show"]},
         "details.slot_date": {"$gte": start.isoformat(),
                                "$lt": end.isoformat()}},
        {"_id": 0, "details": 1, "status": 1},
    ).to_list(2000)
    booked = set()
    for b in bookings:
        d = b.get("details") or {}
        booked.add((d.get("slot_date"), d.get("slot_time")))

    out_days = []
    for d_off in range(days):
        d = start + timedelta(days=d_off)
        wd = WEEKDAYS[d.weekday()]
        slots = []
        if day_blocked(sched, d.isoformat()) or sched.get("availability") == "unavailable":
            continue
        for w in sched.get("windows", []):
            if w.get("weekday") != wd:
                continue
            if mode and (mode not in (w.get("modes") or []) or modes_on.get(mode) is False):
                continue
            w = {**w, "modes": [m for m in (w.get("modes") or []) if modes_on.get(m) is not False]}
            if not w["modes"]:
                continue
            t = w["start_time"]
            n_in = sum(1 for (bd, bt) in booked if bd == d.isoformat() and bt and w["start_time"] <= bt < w["end_time"])
            while t < w["end_time"]:
                if time_blocked(sched, d.isoformat(), wd, t) or n_in >= cap:
                    t = _add_min(t, dur)
                    continue
                # Avoid past slots for today
                now = datetime.now(timezone.utc)
                slot_dt = datetime.fromisoformat(f"{d.isoformat()}T{t}:00+00:00")
                if slot_dt < now - timedelta(minutes=5):
                    t = _add_min(t, dur)
                    continue
                key = (d.isoformat(), t)
                slots.append({
                    "time": t,
                    "modes": w.get("modes", []),
                    "available": key not in booked,
                })
                t = _add_min(t, dur)
        if slots:
            out_days.append({
                "date": d.isoformat(), "weekday": wd, "slots": slots,
            })
    return {"days": out_days}


@customer_router.post("/health/doctors/book")
async def cust_book_doctor(body: DoctorBookingIn,
                              cust: dict = Depends(get_current_customer)):
    if body.mode not in CONSULT_MODES:
        raise HTTPException(400, f"mode must be one of {sorted(CONSULT_MODES)}")
    p = await _get_partner_or_404(body.partner_id, cust["tenant_id"], {"doctor"})
    prof = await db.doctor_profiles.find_one(
        {"partner_id": p["id"]}, {"_id": 0},
    )
    if not prof:
        raise HTTPException(400, "This doctor has not completed their profile")
    fee = prof.get(f"fee_{body.mode}")
    if fee is None:
        raise HTTPException(400, f"This doctor doesn't offer '{body.mode}' mode")
    from care4_routes import day_blocked, time_blocked
    _s = await db.doctor_schedules.find_one({"partner_id": p["id"]}, {"_id": 0}) or {}
    _wd = WEEKDAYS[date_cls.fromisoformat(body.slot_date).weekday()]
    _in = any(w.get("weekday") == _wd and w["start_time"] <= body.slot_time < w["end_time"] and body.mode in (w.get("modes") or []) for w in _s.get("windows", []))
    if (day_blocked(_s, body.slot_date) or time_blocked(_s, body.slot_date, _wd, body.slot_time) or (_s.get("windows") and not _in)
            or ((_s.get("settings") or {}).get("modes_enabled") or {}).get(body.mode) is False or _s.get("availability") == "unavailable"):
        raise HTTPException(409, "The doctor is not available at this time. Please pick another slot.")
    if body.mode == "home" and not body.address:
        raise HTTPException(400, "Address is required for home consultations")
    # Validate slot uniqueness (best-effort)
    clash = await db.health_bookings.find_one({
        "partner_id": p["id"], "type": "doctor",
        "status": {"$nin": ["cancelled", "no_show"]},
        "details.slot_date": body.slot_date,
        "details.slot_time": body.slot_time,
    }, {"_id": 0, "id": 1})
    if clash:
        raise HTTPException(409, "That slot was just taken — pick another time")

    bid = new_id()
    no = await _next_booking_no(cust["tenant_id"], "DOC")
    doc = {
        "id": bid,
        "no": no,
        "tenant_id": cust["tenant_id"],
        "partner_id": p["id"],
        "partner_name": p["name"],
        "customer_id": cust["id"],
        "customer_phone": cust.get("phone"),
        "type": "doctor",
        "status": "requested",
        "amount": float(fee),
        "currency": "INR",
        "details": {
            "mode": body.mode,
            "specialty": prof.get("specialty"),
            "slot_date": body.slot_date,
            "slot_time": body.slot_time,
            "chief_complaint": body.chief_complaint,
            "patient_name": body.patient_name or cust.get("name"),
            "patient_age": body.patient_age,
            "patient_gender": body.patient_gender,
            "address": body.address,
            "phone": body.phone or cust.get("phone"),
            "duration_min": prof.get("consult_duration_min", 15),
        },
        "timeline": [{"at": now_iso(), "status": "requested",
                      "by": "customer", "note": ""}],
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    await db.health_bookings.insert_one(doc)
    if body.mode == "clinic":
        from care_routes import assign_token
        doc.setdefault("details", {})["token_no"] = await assign_token(doc)
    doc.pop("_id", None)
    await audit(cust["tenant_id"], cust["id"], "doctor.book", bid,
                meta={"partner_id": p["id"], "mode": body.mode})
    return doc


# ============================================================
# CUSTOMER — LAB DISCOVERY + BOOKING
# ============================================================
@customer_router.get("/health/lab-partners")
async def cust_list_lab_partners(q: Optional[str] = None,
                                    cust: dict = Depends(get_current_customer)):
    qdoc = {"tenant_id": cust["tenant_id"], "is_active": True,
             "subcategory": "lab"}
    if q:
        qdoc["$or"] = [
            {"name": {"$regex": re.escape(q), "$options": "i"}},
            {"business_name": {"$regex": re.escape(q), "$options": "i"}},
        ]
    partners = await db.service_partners.find(qdoc, {"_id": 0}).to_list(500)
    out = []
    for p in partners:
        cnt = await db.lab_tests.count_documents(
            {"partner_id": p["id"], "is_active": True},
        )
        out.append({
            "id": p["id"], "name": p["name"],
            "business_name": p.get("business_name"),
            "address": p.get("address"), "phone": p.get("phone"),
            "lat": p.get("lat"), "lng": p.get("lng"),
            "service_mode": p.get("service_mode"),
            "tests_count": cnt,
        })
    return {"partners": out}


@customer_router.get("/health/lab-partners/{pid}/tests")
async def cust_list_lab_tests(pid: str,
                                 q: Optional[str] = None,
                                 cust: dict = Depends(get_current_customer)):
    await _get_partner_or_404(pid, cust["tenant_id"], {"lab"})
    qdoc = {"partner_id": pid, "is_active": True}
    if q:
        qdoc["name"] = {"$regex": re.escape(q), "$options": "i"}
    tests = await db.lab_tests.find(qdoc, {"_id": 0}).sort("name", 1).to_list(2000)
    counts: dict = {}
    async for b in db.health_bookings.find({"partner_id": pid, "type": "lab", "status": {"$ne": "cancelled"}},
                                           {"_id": 0, "details.tests.id": 1}).limit(5000):
        for t in (b.get("details") or {}).get("tests") or []:
            counts[t.get("id")] = counts.get(t.get("id"), 0) + 1
    top = {k for k, _ in sorted(counts.items(), key=lambda x: -x[1])[:3] if counts[k] > 0}
    for t in tests:
        t["groups"] = lab_groups(f"{t.get('name', '')} {t.get('code') or ''} {t.get('description') or ''}")
        t["booked_count"] = counts.get(t["id"], 0)
        t["most_booked"] = t["id"] in top
    return {"tests": tests, "groups": [g for g, _ in LAB_GROUPS if any(g in t["groups"] for t in tests)]}


@customer_router.post("/health/lab/book")
async def cust_book_lab(body: LabBookingIn,
                            cust: dict = Depends(get_current_customer)):
    p = await _get_partner_or_404(body.partner_id, cust["tenant_id"], {"lab"})
    if body.visit_type not in {"home", "walk_in"}:
        raise HTTPException(400, "visit_type must be 'home' or 'walk_in'")
    if body.visit_type == "home" and not body.address:
        raise HTTPException(400, "Address is required for home collection")
    if not body.test_ids:
        raise HTTPException(400, "Select at least one test")
    tests = await db.lab_tests.find(
        {"partner_id": p["id"], "id": {"$in": body.test_ids}, "is_active": True},
        {"_id": 0},
    ).to_list(200)
    if len(tests) != len(set(body.test_ids)):
        raise HTTPException(400, "Some tests are no longer available")
    test_total = sum(float(t.get("price") or 0) for t in tests)
    home_fee = 0.0
    if body.visit_type == "home":
        home_fee = max((float(t.get("home_collection_fee") or 0) for t in tests), default=0.0)
    amount = test_total + home_fee
    bid = new_id()
    no = await _next_booking_no(cust["tenant_id"], "LAB")
    doc = {
        "id": bid,
        "no": no,
        "tenant_id": cust["tenant_id"],
        "partner_id": p["id"],
        "partner_name": p["name"],
        "customer_id": cust["id"],
        "customer_phone": cust.get("phone"),
        "type": "lab",
        "status": "requested",
        "amount": amount,
        "currency": "INR",
        "details": {
            "visit_type": body.visit_type,
            "slot_date": body.slot_date,
            "slot_time": body.slot_time,
            "tests": [{
                "id": t["id"], "name": t["name"], "code": t.get("code"),
                "sample_type": t.get("sample_type"),
                "price": float(t.get("price") or 0),
                "prep_notes": t.get("prep_notes"),
                "report_tat_hours": t.get("report_tat_hours"),
            } for t in tests],
            "home_collection_fee": home_fee,
            "address": body.address,
            "phone": body.phone or cust.get("phone"),
            "patient_name": body.patient_name or cust.get("name"),
            "patient_age": body.patient_age,
            "patient_gender": body.patient_gender,
            "prescription_url": body.prescription_url,
        },
        "timeline": [{"at": now_iso(), "status": "requested",
                       "by": "customer", "note": ""}],
        "reports": [],
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    await db.health_bookings.insert_one(doc)
    doc.pop("_id", None)
    return doc


# ============================================================
# CUSTOMER — AMBULANCE DISCOVERY + BOOKING
# ============================================================
@customer_router.get("/health/ambulance-partners")
async def cust_list_amb_partners(vehicle_class: Optional[str] = None,
                                    cust: dict = Depends(get_current_customer)):
    qdoc = {"tenant_id": cust["tenant_id"], "is_active": True,
             "subcategory": "ambulance"}
    partners = await db.service_partners.find(qdoc, {"_id": 0}).to_list(500)
    out = []
    for p in partners:
        vq = {"partner_id": p["id"], "is_active": True}
        if vehicle_class:
            vq["vehicle_class"] = vehicle_class
        vehicles = await db.ambulance_vehicles.find(
            vq, {"_id": 0},
        ).to_list(50)
        if not vehicles:
            continue
        classes = sorted({v.get("vehicle_class") for v in vehicles if v.get("vehicle_class")})
        out.append({
            "id": p["id"], "name": p["name"],
            "business_name": p.get("business_name"),
            "address": p.get("address"), "phone": p.get("phone"),
            "lat": p.get("lat"), "lng": p.get("lng"),
            "vehicle_classes": classes,
            "vehicles_count": len(vehicles),
            "base_fare": min((float(v.get("base_fare") or 0) for v in vehicles), default=None),
            "per_km_rate": min((float(v.get("per_km_rate") or 0) for v in vehicles), default=None),
        })
    return {"partners": out}


def _km(a_lat, a_lng, b_lat, b_lng) -> float:
    import math
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp, dl = p2 - p1, math.radians(b_lng - a_lng)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


@customer_router.get("/health/ambulance/nearby")
async def cust_amb_nearby(lat: float, lng: float, vehicle_class: Optional[str] = None, radius_km: float = 60,
                          cust: dict = Depends(get_current_customer)):
    """Every active ambulance near the customer: live GPS when fresh (≤15 min), else the provider's base."""
    partners = {p["id"]: p for p in await db.service_partners.find(
        {"tenant_id": cust["tenant_id"], "is_active": True, "subcategory": "ambulance"},
        {"_id": 0, "id": 1, "name": 1, "lat": 1, "lng": 1, "phone": 1}).to_list(500)}
    vq = {"partner_id": {"$in": list(partners)}, "is_active": True}
    if vehicle_class:
        vq["vehicle_class"] = vehicle_class
    fresh = (datetime.now(timezone.utc) - timedelta(minutes=15)).isoformat()
    busy = set()
    for b in await db.health_bookings.find({"tenant_id": cust["tenant_id"], "type": "ambulance", "status": {"$in": ["confirmed", "in_progress"]}},
                                           {"_id": 0, "details.vehicle": 1}).to_list(500):
        bv = (b.get("details") or {}).get("vehicle") or {}
        busy.update(x for x in (bv.get("id"), bv.get("registration_no")) if x)
    out, parked = [], {}
    for v in await db.ambulance_vehicles.find(vq, {"_id": 0}).to_list(500):
        p = partners[v["partner_id"]]
        loc = v.get("last_location") or {}
        live = bool(loc.get("ts") and loc["ts"] >= fresh)
        vlat, vlng = (loc["lat"], loc["lng"]) if live else (p.get("lat"), p.get("lng"))
        if vlat is None or vlng is None:
            continue
        if not live:  # vehicles parked at the same base: fan them out ~150 m so each pin is tappable
            import math
            n = parked[p["id"]] = parked.get(p["id"], -1) + 1
            if n:
                vlat, vlng = vlat + 0.0014 * math.cos(n * 2.1), vlng + 0.0014 * math.sin(n * 2.1)
        km = _km(lat, lng, vlat, vlng) * 1.3  # road factor
        if km > radius_km:
            continue
        out.append({"vehicle_id": v["id"], "partner_id": p["id"], "partner_name": p["name"], "vehicle_class": v.get("vehicle_class"),
                    "registration_no": v.get("registration_no"), "equipped": v.get("equipped", []),
                    "lat": vlat, "lng": vlng, "live": live, "busy": v["id"] in busy or (v.get("registration_no") or "-") in busy,
                    "distance_km": round(km, 1), "eta_min": max(3, round(km / 35 * 60) + 2),
                    "base_fare": float(v.get("base_fare") or 0) or 500.0, "per_km_rate": float(v.get("per_km_rate") or 0) or 30.0})
    out.sort(key=lambda x: (x["busy"], x["distance_km"]))
    return {"vehicles": out[:30]}


@customer_router.post("/health/ambulance/quote")
async def cust_amb_quote(body: AmbulanceQuoteIn,
                            cust: dict = Depends(get_current_customer)):
    """Real-road fare quote for an ambulance booking.

    Returns dead-head (partner→pickup) + trip (pickup→drop) legs plus the
    computed total using the selected vehicle's `base_fare` and
    `per_km_rate`. Uses OSRM for distances (falls back to haversine).
    """
    p = await _get_partner_or_404(body.partner_id, cust["tenant_id"], {"ambulance"})
    if body.vehicle_class not in AMB_CLASSES:
        raise HTTPException(400, f"vehicle_class must be one of {sorted(AMB_CLASSES)}")
    vq = {"partner_id": p["id"], "vehicle_class": body.vehicle_class, "is_active": True}
    if body.vehicle_id:
        vq["id"] = body.vehicle_id
    veh = await db.ambulance_vehicles.find_one(vq, {"_id": 0})
    base_fare = float((veh or {}).get("base_fare") or 0)
    per_km_rate = float((veh or {}).get("per_km_rate") or 0)
    if base_fare <= 0:
        base_fare = 500.0
    if per_km_rate <= 0:
        per_km_rate = 30.0

    from routing_service import road_route
    dead = None
    if p.get("lat") is not None and p.get("lng") is not None:
        dead = await road_route(p["lat"], p["lng"],
                                 body.pickup_lat, body.pickup_lng)

    trip = None
    if body.drop_lat is not None and body.drop_lng is not None:
        trip = await road_route(body.pickup_lat, body.pickup_lng,
                                 body.drop_lat, body.drop_lng)

    trip_km = float(trip["distance_km"]) if trip else 0.0
    distance_charge = round(trip_km * per_km_rate, 2)
    path = None
    if trip and body.drop_lat is not None:
        path = await _route_path(body.pickup_lat, body.pickup_lng, body.drop_lat, body.drop_lng)
    total = round(base_fare + distance_charge, 2)

    return {
        "partner_id": p["id"],
        "partner_name": p["name"],
        "vehicle_class": body.vehicle_class,
        "vehicle_available": bool(veh),
        "base_fare": base_fare,
        "per_km_rate": per_km_rate,
        "dead_head_km": dead["distance_km"] if dead else None,
        "dead_head_min": dead["duration_min"] if dead else None,
        "trip_km": trip["distance_km"] if trip else None,
        "trip_min": trip["duration_min"] if trip else None,
        "distance_charge": distance_charge,
        "total": total,
        "currency": "INR",
        "source": (trip or dead or {}).get("source") or "osrm",
        "path": path,
    }


async def _route_path(a_lat, a_lng, b_lat, b_lng):
    """Road line [[lat,lng],…] for the map; None when routing is unavailable."""
    import httpx
    from routing_service import OSRM_BASE
    try:
        async with httpx.AsyncClient(timeout=4.0) as hx:
            r = await hx.get(f"{OSRM_BASE}/route/v1/driving/{a_lng},{a_lat};{b_lng},{b_lat}?overview=simplified&geometries=geojson")
        coords = r.json()["routes"][0]["geometry"]["coordinates"]
        return [[c[1], c[0]] for c in coords][:400]
    except Exception:  # noqa: BLE001
        return None


@customer_router.post("/health/ambulance/book")
async def cust_book_amb(body: AmbulanceBookingIn,
                           cust: dict = Depends(get_current_customer)):
    p = await _get_partner_or_404(body.partner_id, cust["tenant_id"], {"ambulance"})
    if body.request_type not in AMB_REQUEST_TYPES:
        raise HTTPException(400, f"request_type must be one of {sorted(AMB_REQUEST_TYPES)}")
    if body.vehicle_class not in AMB_CLASSES:
        raise HTTPException(400, f"vehicle_class must be one of {sorted(AMB_CLASSES)}")
    if body.request_type == "scheduled" and not body.scheduled_at:
        raise HTTPException(400, "scheduled_at required for scheduled bookings")
    if body.request_type == "scheduled":
        try:
            at = datetime.fromisoformat(body.scheduled_at.replace("Z", "+00:00"))
            at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
        except ValueError:
            raise HTTPException(400, "scheduled_at must be an ISO date-time") from None
        if at < datetime.now(timezone.utc) - timedelta(minutes=5):
            raise HTTPException(400, "The scheduled time is in the past")
    # Snapshot the picked vehicle (or any free one of the class); never a vehicle already on a trip
    on_trip = set()
    for b in await db.health_bookings.find({"partner_id": p["id"], "type": "ambulance", "status": {"$in": ["confirmed", "in_progress"]}},
                                           {"_id": 0, "details.vehicle": 1}).to_list(500):
        bv = (b.get("details") or {}).get("vehicle") or {}
        on_trip.update(x for x in (bv.get("id"), bv.get("registration_no")) if x)
    vq = {"partner_id": p["id"], "vehicle_class": body.vehicle_class, "is_active": True}
    if body.vehicle_id:
        vq["id"] = body.vehicle_id
    cands = await db.ambulance_vehicles.find(vq, {"_id": 0}).to_list(50)
    veh = next((v for v in cands if v.get("id") not in on_trip and (not v.get("registration_no") or v["registration_no"] not in on_trip)), None)
    if cands and not veh:
        raise HTTPException(409, "That ambulance just got busy — pick another one on the map" if body.vehicle_id
                            else f"No free {body.vehicle_class} ambulance right now — try another type")
    if not veh:
        raise HTTPException(400, f"No active '{body.vehicle_class}' vehicle available")
    base = float(veh.get("base_fare") or 0) or 500.0
    per_km = float(veh.get("per_km_rate") or 0) or 30.0

    # ── Server-side fare recompute ── never trust the client. If both
    # pickup and drop coordinates are set, use OSRM to compute the trip
    # distance and derive `amount` from the vehicle's own tariff. Client
    # `fare_total`, if supplied, is stored for audit but only used as the
    # `amount` when we have no coordinates to compute against.
    trip_km = 0.0
    if (body.pickup_lat is not None and body.pickup_lng is not None
        and body.drop_lat is not None and body.drop_lng is not None):
        from routing_service import road_route
        route = await road_route(body.pickup_lat, body.pickup_lng,
                                  body.drop_lat, body.drop_lng)
        trip_km = float(route["distance_km"]) or 0.0
    server_fare = round(base + trip_km * per_km, 2)
    amount = server_fare if trip_km > 0 else float(body.fare_total or base)

    bid = new_id()
    no = await _next_booking_no(cust["tenant_id"], "AMB")
    doc = {
        "id": bid,
        "no": no,
        "tenant_id": cust["tenant_id"],
        "partner_id": p["id"],
        "partner_name": p["name"],
        "customer_id": cust["id"],
        "customer_phone": cust.get("phone"),
        "type": "ambulance",
        # Emergency requests auto-confirm; scheduled enter the "requested" funnel
        "status": "confirmed" if body.request_type == "emergency" else "requested",
        "amount": amount,
        "currency": "INR",
        "details": {
            "request_type": body.request_type,
            "vehicle_class": body.vehicle_class,
            "vehicle": {
                "id": veh.get("id"),
                "registration_no": veh.get("registration_no"),
                "driver_name": veh.get("driver_name"),
                "driver_phone": veh.get("driver_phone"),
                "equipped": veh.get("equipped", []),
            },
            "pickup_address": body.pickup_address,
            "pickup_lat": body.pickup_lat,
            "pickup_lng": body.pickup_lng,
            "drop_address": body.drop_address,
            "drop_lat": body.drop_lat,
            "drop_lng": body.drop_lng,
            "scheduled_at": body.scheduled_at,
            "patient_name": body.patient_name or cust.get("name"),
            "patient_age": body.patient_age,
            "contact_phone": body.contact_phone or cust.get("phone"),
            "notes": body.notes,
            "chief_complaint": body.chief_complaint,
            "drop_hospital_id": body.drop_hospital_id,
            "purpose": body.purpose if body.purpose in AMB_PURPOSES else None,
            "category": body.category,
            "base_fare": base,
            "per_km_rate": per_km,
            "payment_method": body.payment_method or "cash",
            "fare_total": body.fare_total,
            "server_fare": server_fare,
            "trip_km": trip_km,
        },
        "timeline": [{"at": now_iso(),
                       "status": "confirmed" if body.request_type == "emergency"
                                 else "requested",
                       "by": "customer", "note": body.request_type}],
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    await db.health_bookings.insert_one(doc)
    doc.pop("_id", None)

    # ── EmDispatch hook: create an incident on the receiving hospital's
    # dispatch console so their team sees the incoming vehicle in real time.
    if body.drop_hospital_id:
        try:
            from emdispatch_routes import _run_triage
            incident = {
                "id": new_id(),
                "tenant_id": cust["tenant_id"],
                "hospital_id": body.drop_hospital_id,
                "patient_name": body.patient_name or cust.get("name"),
                "patient_age": body.patient_age,
                "patient_phone": body.contact_phone or cust.get("phone"),
                "chief_complaint": (
                    body.chief_complaint
                    or body.notes
                    or f"{body.vehicle_class} ambulance {body.request_type} — inbound"
                ),
                "address": body.pickup_address,
                "lat": body.pickup_lat,
                "lng": body.pickup_lng,
                "source": "app",
                "channel": "ambulance-booking",
                "status": "open",
                "ambulance_booking_id": bid,
                "ambulance_booking_no": no,
                "ambulance_partner_id": p["id"],
                "ambulance_partner_name": p["name"],
                "ambulance_vehicle_class": body.vehicle_class,
                "request_type": body.request_type,
                "created_at": now_iso(),
                "created_by_name": cust.get("name") or "Customer",
            }
            triage = await _run_triage(incident)
            # Emergency ambulance bookings escalate to RED regardless of
            # keyword score — the customer already dialled 108.
            if body.request_type == "emergency" and triage.get("triage_priority") != "RED":
                triage["triage_priority"] = "RED"
                triage["triage_summary"] = (
                    "Escalated to RED — emergency ambulance dispatch."
                )
            incident.update(triage)
            await db.emdispatch_incidents.insert_one(incident)
            await db.health_bookings.update_one(
                {"id": bid},
                {"$set": {"emdispatch_incident_id": incident["id"]}},
            )
        except Exception as e:  # noqa
            logger.warning("Auto-create emdispatch incident failed: %s", e)

    return doc


# ============================================================
# CUSTOMER — MY BOOKINGS + CANCEL + REPORT VIEW
# ============================================================
@customer_router.get("/health/bookings/{bid}/tracking")
async def cust_track_ambulance(bid: str,
                                    cust: dict = Depends(get_current_customer)):
    """Live-tracker payload for an ambulance booking. Returns the latest
    vehicle ping (if any), the pickup point, the last 30 track points, and
    an OSRM-computed ETA from wherever the vehicle currently is (falls
    back to the partner's base if no vehicle location yet)."""
    b = await db.health_bookings.find_one(
        {"id": bid, "customer_id": cust["id"], "type": "ambulance"},
        {"_id": 0},
    )
    if not b:
        raise HTTPException(404, "Ambulance booking not found")

    details = b.get("details") or {}
    pickup_lat = details.get("pickup_lat")
    pickup_lng = details.get("pickup_lng")
    drop_lat = details.get("drop_lat")
    drop_lng = details.get("drop_lng")

    veh = b.get("vehicle_location")
    partner = None
    if b.get("partner_id"):
        partner = await db.service_partners.find_one(
            {"id": b["partner_id"]}, {"_id": 0, "name": 1, "phone": 1,
                                        "lat": 1, "lng": 1},
        )

    eta = None
    if pickup_lat is not None and pickup_lng is not None:
        from routing_service import road_route
        origin_lat, origin_lng = None, None
        if veh:
            origin_lat, origin_lng = veh.get("lat"), veh.get("lng")
        elif partner and partner.get("lat") is not None:
            origin_lat, origin_lng = partner["lat"], partner["lng"]
        if origin_lat is not None:
            r = await road_route(origin_lat, origin_lng, pickup_lat, pickup_lng)
            eta = {"distance_km": r["distance_km"],
                    "duration_min": r["duration_min"],
                    "source": r["source"]}

    return {
        "booking_id": bid,
        "status": b.get("status"),
        "type": "ambulance",
        "vehicle_class": details.get("vehicle_class"),
        "vehicle_location": veh,
        "vehicle_track": b.get("vehicle_track") or [],
        "pickup": {"lat": pickup_lat, "lng": pickup_lng,
                    "address": details.get("pickup_address")},
        "drop": {"lat": drop_lat, "lng": drop_lng,
                  "address": details.get("drop_address")},
        "partner": partner,
        "eta": eta,
        "updated_at": b.get("updated_at"),
    }


@customer_router.get("/health/bookings")
async def cust_list_my_bookings(type: Optional[str] = None,
                                   status: Optional[str] = None,
                                   limit: int = 200,
                                   cust: dict = Depends(get_current_customer)):
    q = {"customer_id": cust["id"]}
    if type:
        q["type"] = type
    if status:
        q["status"] = status
    rows = await db.health_bookings.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(limit)
    # Don't leak full base64 in list view
    for r in rows:
        for rep in r.get("reports", []) or []:
            rep.pop("content_base64", None); rep.pop("path", None); rep.pop("branded_path", None)
    return {"bookings": rows}


@customer_router.get("/health/bookings/{bid}")
async def cust_get_my_booking(bid: str,
                                 cust: dict = Depends(get_current_customer)):
    b = await db.health_bookings.find_one(
        {"id": bid, "customer_id": cust["id"]}, {"_id": 0},
    )
    if not b:
        raise HTTPException(404, "Booking not found")
    # Strip report payloads in detail view too — fetch via dedicated route
    for rep in b.get("reports", []) or []:
        rep.pop("content_base64", None); rep.pop("path", None); rep.pop("branded_path", None)
    return b


@customer_router.post("/health/bookings/{bid}/cancel")
async def cust_cancel_booking(bid: str,
                                 cust: dict = Depends(get_current_customer)):
    b = await db.health_bookings.find_one(
        {"id": bid, "customer_id": cust["id"]}, {"_id": 0},
    )
    if not b:
        raise HTTPException(404, "Booking not found")
    if b["status"] in {"completed", "cancelled", "no_show"}:
        raise HTTPException(400, f"Cannot cancel a {b['status']} booking")
    timeline = b.get("timeline", [])
    timeline.append({"at": now_iso(), "status": "cancelled",
                      "by": "customer", "note": ""})
    await db.health_bookings.update_one(
        {"id": bid},
        {"$set": {"status": "cancelled", "timeline": timeline,
                  "updated_at": now_iso()}},
    )
    from health_booking_payments import refund_if_paid
    refund = await refund_if_paid(b, f"Refund for cancelled booking {b.get('no')}")
    return {"ok": True, "refunded": bool(refund),
            "refund_amount": (refund or {}).get("amount")}


@customer_router.get("/health/bookings/{bid}/reports/{rep_id}/file")
async def cust_get_report_file(bid: str, rep_id: str,
                                  cust: dict = Depends(get_current_customer)):
    """Returns base64 file content of a single lab report so the frontend can
    render or download it."""
    b = await db.health_bookings.find_one(
        {"id": bid, "customer_id": cust["id"], "type": "lab"}, {"_id": 0},
    )
    if not b:
        raise HTTPException(404, "Booking not found")
    for rep in b.get("reports", []) or []:
        if rep.get("id") == rep_id:
            return {
                "id": rep["id"],
                "file_name": rep["file_name"],
                "content_base64": rep["content_base64"],
                "notes": rep.get("notes"),
                "uploaded_at": rep.get("uploaded_at"),
            }
    raise HTTPException(404, "Report not found")
