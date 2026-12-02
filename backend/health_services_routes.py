"""Health Services command centre — Wave 1 foundation.

Ships three primitives so every later Health-arm feature has a home:

  1. `services_catalogue` — arm-tagged (hygiene | health | happiness) master
      catalogue. Seeds Wave-1 health services on first boot.
  2. `arm` field + `health_profile` + `catalogue_bindings` sub-docs on
      `service_partners`. One-shot backfill on startup so existing
      retail / delivery / health partners get `arm="hygiene"` (or
      "health" when their existing category was already health).
  3. `health_service_requests` (HSR) collection with the standard
      pipeline `new → triaged → provider_assigned → confirmed →
      in_progress → completed | cancelled`.
  4. Generic `InstaBook` priority booking primitive: arm-tagged (works
      for health OP today, other arms later). Charges the priority fee
      up-front, caps daily slots per provider, refunds if we can't fit.
  5. `trust_verifications` shared vault for Health licences today,
      Happiness sitter checks tomorrow, Hygiene worker IDs later.

Everything is superadmin/admin gated for now; customer-app endpoints
will be layered on in Wave 2.
"""
import re
import logging
from datetime import datetime, timezone
from typing import Optional, List, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, audit, require_roles
from payment_summary import (recorded_payment, RecordPaymentIn, payment_patch,
                             csv_response, payment_csv_cells, period_range, ist_date)

logger = logging.getLogger("health_services")

router = APIRouter(prefix="/health-services", tags=["health-services"])

ADMIN_DEP = require_roles("superadmin", "admin", "manager")

# ---- Canonical taxonomy ----
ARMS = {"hygiene", "health", "happiness"}

# Wave-1 seed services (health arm). Keep this list small on purpose —
# admins expand it via the CMS.
HEALTH_SEED = [
    # (code, name, category, subcategory, base_price, mode, needs_licensed_pro)
    ("gp_consult",          "GP Consultation",                "consult",    "doctor",     299,  "clinic",  True),
    ("specialist_consult",  "Specialist Consultation",        "consult",    "doctor",     599,  "clinic",  True),
    ("home_nurse_visit",    "Home Nursing Visit",             "nursing",    "home",       499,  "home",    True),
    ("physio_home",         "Home Physiotherapy",             "therapy",    "home",       599,  "home",    True),
    ("home_diag",           "Home Diagnostics · Sample pickup", "diagnostics", "home_lab", 299,  "home",    True),
    ("radiology_scan",      "Radiology (X-ray/USG/MRI/CT)",   "diagnostics","radiology",  899,  "clinic",  True),
    ("pharmacy_delivery",   "Pharmacy Delivery",              "pharmacy",   "delivery",   0,    "delivery",True),
    ("wheelchair_rent",     "Wheelchair · Daily rental",      "equipment",  "rental",     149,  "delivery",False),
    ("oxygen_concentrator", "Oxygen Concentrator · Daily",    "equipment",  "rental",     499,  "delivery",False),
    ("hospital_bed",        "Hospital Bed · Daily",           "equipment",  "rental",     349,  "delivery",False),
    ("bipap_cpap_rent",     "BiPAP / CPAP · Daily",           "equipment",  "rental",     599,  "delivery",False),
    ("nebuliser_rent",      "Nebuliser · Daily",              "equipment",  "rental",     99,   "delivery",False),
    ("ambulance_bls",       "Ambulance · Basic Life Support", "ambulance",  "bls",        1499, "on_call", True),
    ("ambulance_als",       "Ambulance · Advanced Life Support","ambulance","als",        3499, "on_call", True),
    ("ambulance_neonatal",  "Ambulance · Neonatal",           "ambulance",  "neonatal",   4499, "on_call", True),
    ("ambulance_hearse",    "Ambulance · Mortuary transfer",  "ambulance",  "hearse",     2499, "on_call", False),
    ("home_vaccination",    "Home Vaccination",               "wellness",   "home",       399,  "home",    True),
    ("elder_care_visit",    "Elder Care Home Visit",          "elder",      "home",       499,  "home",    True),
    ("postnatal_visit",     "Postnatal Home Visit",           "wellness",   "home",       599,  "home",    True),
    ("lactation_consult",   "Lactation Consultation",         "wellness",   "consult",    499,  "hybrid",  True),
    ("mental_counsel",      "Mental Health Counselling",      "wellness",   "consult",    799,  "hybrid",  True),
    ("dietician_consult",   "Dietician Consultation",         "wellness",   "consult",    399,  "hybrid",  True),
    ("checkup_basic",       "Preventive Checkup · Basic",     "diagnostics","package",    999,  "hybrid",  False),
    ("checkup_advanced",    "Preventive Checkup · Advanced",  "diagnostics","package",    2499, "hybrid",  False),
    ("second_opinion",      "Second Opinion",                 "consult",    "doctor",     999,  "hybrid",  True),
    ("op_appointment",      "OP Appointment · Clinic visit",  "consult",    "op",         0,    "clinic",  True),
]

INSTABOOK_TIERS = [
    {"code": "swift",   "label": "Swift · ≤ 30 min",  "fee": 99},
    {"code": "priority","label": "Priority · ≤ 20 min","fee": 149},
    {"code": "urgent",  "label": "Urgent · ≤ 10 min", "fee": 249},
]

HSR_STATUS_FLOW = [
    "new", "triaged", "provider_assigned", "confirmed",
    "in_progress", "completed", "cancelled",
]


# ================================================================
# Models
# ================================================================
class CatalogueIn(BaseModel):
    code: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=2, max_length=180)
    arm: Literal["hygiene", "health", "happiness"] = "health"
    category: str = Field(..., min_length=2, max_length=64)
    subcategory: Optional[str] = None
    base_price: float = Field(default=0, ge=0)
    mode: str = "hybrid"     # clinic | home | delivery | on_call | hybrid
    needs_licensed_pro: bool = False
    active: bool = True
    commission_pct: Optional[float] = Field(default=None, ge=0, le=100)
    home_visit_surcharge: Optional[float] = Field(default=0, ge=0)
    icon: Optional[str] = None
    description: Optional[str] = None
    sort_order: Optional[int] = 100


class CataloguePatch(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    subcategory: Optional[str] = None
    base_price: Optional[float] = None
    mode: Optional[str] = None
    needs_licensed_pro: Optional[bool] = None
    active: Optional[bool] = None
    commission_pct: Optional[float] = None
    home_visit_surcharge: Optional[float] = None
    icon: Optional[str] = None
    description: Optional[str] = None
    sort_order: Optional[int] = None


class PartnerArmPatch(BaseModel):
    arm: Optional[Literal["hygiene", "health", "happiness"]] = None
    health_profile: Optional[dict] = None
    catalogue_bindings: Optional[List[dict]] = None


class HsrCreate(BaseModel):
    customer_id: Optional[str] = None
    customer_name: str
    customer_phone: str
    service_code: str
    urgency: Literal["routine", "priority", "urgent", "emergency"] = "routine"
    address: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    notes: Optional[str] = None
    scheduled_at: Optional[str] = None   # ISO string
    is_instabook: bool = False
    instabook_tier: Optional[str] = None


class HsrPatch(BaseModel):
    status: Optional[str] = None
    provider_id: Optional[str] = None
    provider_name: Optional[str] = None
    scheduled_at: Optional[str] = None
    notes: Optional[str] = None
    cancel_reason: Optional[str] = None


class TrustDocIn(BaseModel):
    subject_type: Literal["partner", "staff", "sitter", "worker"]
    subject_id: str
    subject_name: str
    doc_type: str   # medical_council | pan | nabh | nabl | drug_licence | police_clearance | ...
    doc_no: Optional[str] = None
    file_url: Optional[str] = None
    issued_on: Optional[str] = None
    expires_on: Optional[str] = None
    notes: Optional[str] = None


# ================================================================
# Boot-time seed + backfill
# ================================================================
async def seed_and_backfill() -> None:
    """Seed the services_catalogue with Wave-1 defaults, add `arm` +
    health_profile + catalogue_bindings on service_partners, and create
    indexes. Idempotent."""
    # 1) Catalogue seed
    existing = {d["code"] async for d in db.services_catalogue.find({}, {"code": 1, "_id": 0})}
    to_insert = []
    for row in HEALTH_SEED:
        code, name, cat, sub, price, mode, licensed = row
        if code in existing:
            continue
        to_insert.append({
            "id": new_id(),
            "code": code,
            "name": name,
            "arm": "health",
            "category": cat,
            "subcategory": sub,
            "base_price": price,
            "mode": mode,
            "needs_licensed_pro": licensed,
            "active": True,
            "commission_pct": 12.0,
            "home_visit_surcharge": 0.0,
            "sort_order": 100,
            "created_at": now_iso(),
        })
    if to_insert:
        await db.services_catalogue.insert_many(to_insert)
        logger.info(f"Seeded {len(to_insert)} health services in catalogue.")

    # 2) Partner backfill — arm defaults from existing category
    #    (existing partners created before arm-tagging get "hygiene"
    #     for retail/delivery slice, "health" for the health slice).
    async for p in db.service_partners.find(
        {"arm": {"$exists": False}},
        {"id": 1, "category": 1, "_id": 0},
    ):
        arm = "health" if p.get("category") == "health" else "hygiene"
        await db.service_partners.update_one(
            {"id": p["id"]},
            {"$set": {"arm": arm,
                       "health_profile": {},
                       "catalogue_bindings": []}},
        )

    # 3) Indexes
    try:
        await db.services_catalogue.create_index(
            [("arm", 1), ("code", 1)], unique=True)
        await db.health_service_requests.create_index(
            [("tenant_id", 1), ("created_at", -1)])
        await db.health_service_requests.create_index(
            [("tenant_id", 1), ("status", 1)])
        await db.health_service_requests.create_index(
            [("customer_id", 1), ("created_at", -1)])
        await db.instabook_bookings.create_index(
            [("tenant_id", 1), ("provider_id", 1), ("booked_date", 1)])
        await db.trust_verifications.create_index(
            [("subject_type", 1), ("subject_id", 1)])
        await db.trust_verifications.create_index([("expires_on", 1)])
    except Exception as e:   # noqa: BLE001
        logger.warning(f"Health-services index setup skipped: {e}")


# ================================================================
# Catalogue endpoints
# ================================================================
@router.get("/catalogue")
async def list_catalogue(arm: Optional[str] = None,
                          active: Optional[bool] = None,
                          category: Optional[str] = None,
                          user: dict = Depends(ADMIN_DEP)):
    q = {}
    if arm:
        if arm not in ARMS:
            raise HTTPException(400, f"arm must be one of {sorted(ARMS)}")
        q["arm"] = arm
    if active is not None:
        q["active"] = active
    if category:
        q["category"] = category
    rows = await db.services_catalogue.find(q, {"_id": 0}).sort(
        [("arm", 1), ("sort_order", 1), ("name", 1)]).to_list(2000)
    return {"services": rows,
             "count": len(rows),
             "arms": sorted(ARMS)}


@router.post("/catalogue")
async def create_catalogue_row(body: CatalogueIn,
                                 request: Request,
                                 user: dict = Depends(ADMIN_DEP)):
    if body.arm not in ARMS:
        raise HTTPException(400, f"arm must be one of {sorted(ARMS)}")
    if await db.services_catalogue.find_one({"arm": body.arm, "code": body.code}):
        raise HTTPException(409, "code already exists for this arm")
    doc = body.model_dump()
    doc["id"] = new_id()
    doc["created_at"] = now_iso()
    doc["created_by"] = user["id"]
    await db.services_catalogue.insert_one(doc)
    doc.pop("_id", None)
    await audit(user["tenant_id"], user["id"], "catalogue.create", doc["id"],
                meta={"arm": body.arm, "code": body.code})
    return doc


@router.patch("/catalogue/{sid}")
async def patch_catalogue_row(sid: str, body: CataloguePatch,
                                request: Request,
                                user: dict = Depends(ADMIN_DEP)):
    p = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    if not p:
        raise HTTPException(400, "No fields to update")
    p["updated_at"] = now_iso()
    r = await db.services_catalogue.update_one({"id": sid}, {"$set": p})
    if not r.matched_count:
        raise HTTPException(404, "Catalogue row not found")
    fresh = await db.services_catalogue.find_one({"id": sid}, {"_id": 0})
    await audit(user["tenant_id"], user["id"], "catalogue.update", sid,
                meta={"fields": list(p.keys())})
    return fresh


@router.delete("/catalogue/{sid}")
async def delete_catalogue_row(sid: str,
                                 request: Request,
                                 user: dict = Depends(ADMIN_DEP)):
    r = await db.services_catalogue.delete_one({"id": sid})
    if not r.deleted_count:
        raise HTTPException(404, "Catalogue row not found")
    await audit(user["tenant_id"], user["id"], "catalogue.delete", sid)
    return {"deleted": True}


# ================================================================
# Partner extension (arm + health_profile + catalogue bindings)
# ================================================================
@router.get("/partners")
async def list_health_partners(subcategory: Optional[str] = None,
                                 active: Optional[bool] = None,
                                 q: Optional[str] = None,
                                 user: dict = Depends(ADMIN_DEP)):
    """Slim health-slice partner list for the Health command centre."""
    qdoc = {"tenant_id": user["tenant_id"], "arm": "health"}
    # Some legacy rows have `category=health` but no arm yet — include
    # them so ops still sees the full list before the backfill runs.
    qdoc = {"tenant_id": user["tenant_id"],
             "$or": [{"arm": "health"}, {"category": "health"}]}
    if subcategory:
        qdoc["subcategory"] = subcategory
    if active is not None:
        qdoc["is_active"] = active
    if q:
        qdoc["$and"] = [{"$or": [
            {"name": {"$regex": re.escape(q), "$options": "i"}},
            {"business_name": {"$regex": re.escape(q), "$options": "i"}},
            {"email": {"$regex": re.escape(q), "$options": "i"}},
        ]}]
    rows = await db.service_partners.find(qdoc, {"_id": 0}).sort(
        "created_at", -1).to_list(2000)
    return {"partners": rows, "count": len(rows)}


@router.patch("/partners/{pid}")
async def update_partner_health(pid: str, body: PartnerArmPatch,
                                  request: Request,
                                  user: dict = Depends(ADMIN_DEP)):
    p = await db.service_partners.find_one(
        {"id": pid, "tenant_id": user["tenant_id"]}, {"_id": 0, "id": 1})
    if not p:
        raise HTTPException(404, "Partner not found")
    patch = {k: v for k, v in body.model_dump(exclude_unset=True).items()
              if v is not None}
    if not patch:
        raise HTTPException(400, "No fields to update")
    patch["updated_at"] = now_iso()
    await db.service_partners.update_one({"id": pid}, {"$set": patch})
    await audit(user["tenant_id"], user["id"], "partner.health_profile",
                pid, meta={"fields": list(patch.keys())})
    fresh = await db.service_partners.find_one({"id": pid}, {"_id": 0})
    return fresh


# ================================================================
# HSR — Health Service Requests
# ================================================================
@router.get("/hsr")
async def list_hsr(status: Optional[str] = None,
                    urgency: Optional[str] = None,
                    service_code: Optional[str] = None,
                    q: Optional[str] = None,
                    limit: int = 100,
                    user: dict = Depends(ADMIN_DEP)):
    limit = min(max(limit, 1), 500)
    qdoc = {"tenant_id": user["tenant_id"]}
    if status and status != "all":
        qdoc["status"] = status
    if urgency:
        qdoc["urgency"] = urgency
    if service_code:
        qdoc["service_code"] = service_code
    if q:
        qdoc["$or"] = [
            {"customer_name": {"$regex": re.escape(q), "$options": "i"}},
            {"customer_phone": {"$regex": re.escape(q), "$options": "i"}},
            {"hsr_no": {"$regex": re.escape(q), "$options": "i"}},
        ]
    rows = await db.health_service_requests.find(qdoc, {"_id": 0}).sort(
        "created_at", -1).limit(limit).to_list(limit)
    from service_delay import health_last_dates, delay_info
    _hl = await health_last_dates(user["tenant_id"], [r.get("customer_id") for r in rows])
    for r in rows:
        r["payment_summary"] = recorded_payment(r)
        r["health_delay"] = delay_info(_hl.get(r.get("customer_id")))

    total = await db.health_service_requests.count_documents(
        {"tenant_id": user["tenant_id"]})
    # Status-bucket counts for the top-of-page tiles
    pipeline = [
        {"$match": {"tenant_id": user["tenant_id"]}},
        {"$group": {"_id": "$status", "count": {"$sum": 1}}},
    ]
    buckets = {b["_id"]: b["count"]
                async for b in db.health_service_requests.aggregate(pipeline)}
    return {"hsrs": rows, "count": len(rows),
             "total": total, "by_status": buckets,
             "flow": HSR_STATUS_FLOW}


@router.post("/hsr")
async def create_hsr(body: HsrCreate,
                      request: Request,
                      user: dict = Depends(ADMIN_DEP)):
    svc = await db.services_catalogue.find_one(
        {"code": body.service_code, "arm": "health"}, {"_id": 0})
    if not svc:
        raise HTTPException(400, "Unknown service code")
    hsr_no = "HSR" + datetime.now(timezone.utc).strftime("%y%m%d") + \
              new_id().replace("-", "")[:5].upper()
    doc = {
        "id": new_id(),
        "hsr_no": hsr_no,
        "tenant_id": user["tenant_id"],
        "customer_id": body.customer_id,
        "customer_name": body.customer_name,
        "customer_phone": body.customer_phone,
        "service_code": body.service_code,
        "service_name": svc.get("name"),
        "urgency": body.urgency,
        "status": "new",
        "address": body.address,
        "lat": body.lat, "lng": body.lng,
        "notes": body.notes,
        "scheduled_at": body.scheduled_at,
        "is_instabook": bool(body.is_instabook),
        "instabook_tier": body.instabook_tier,
        "created_at": now_iso(),
        "created_by": user["id"],
        "history": [{"at": now_iso(), "status": "new", "by": user["id"]}],
    }
    await db.health_service_requests.insert_one(doc)
    doc.pop("_id", None)
    await audit(user["tenant_id"], user["id"], "hsr.create", doc["id"],
                meta={"service": body.service_code, "urgency": body.urgency})
    return doc


@router.patch("/hsr/{hid}")
async def patch_hsr(hid: str, body: HsrPatch,
                     request: Request,
                     user: dict = Depends(ADMIN_DEP)):
    hsr = await db.health_service_requests.find_one(
        {"id": hid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not hsr:
        raise HTTPException(404, "HSR not found")
    if body.status and body.status not in HSR_STATUS_FLOW:
        raise HTTPException(400, f"status must be one of {HSR_STATUS_FLOW}")
    p = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    if not p:
        raise HTTPException(400, "No fields to update")
    p["updated_at"] = now_iso()
    hist_entry = {"at": now_iso(), "by": user["id"], "fields": list(p.keys())}
    if body.status:
        hist_entry["status"] = body.status
    await db.health_service_requests.update_one(
        {"id": hid}, {"$set": p, "$push": {"history": hist_entry}})
    fresh = await db.health_service_requests.find_one(
        {"id": hid}, {"_id": 0})
    await audit(user["tenant_id"], user["id"], "hsr.update", hid,
                meta={"fields": list(p.keys())})
    return fresh


async def _record_payment(coll, kind: str, rid: str, body: RecordPaymentIn, user: dict):
    q = {"id": rid, "tenant_id": user["tenant_id"]}
    doc = await coll.find_one(q, {"_id": 0, "id": 1, "payment_status": 1})
    if not doc:
        raise HTTPException(404, "Not found")
    if doc.get("payment_status") == "paid":
        raise HTTPException(409, "Payment already recorded")
    await coll.update_one(q, {"$set": payment_patch(body, user)})
    if kind == "health_booking":
        from prepaid_sync import record_health_payment
        await record_health_payment(rid)
    await audit(user["tenant_id"], user["id"], f"{kind}.payment_recorded", rid,
                meta={"amount": body.amount, "source": body.source, "payment_id": body.payment_id})
    fresh = await coll.find_one(q, {"_id": 0})
    return recorded_payment(fresh, fresh.get("amount"))


@router.post("/hsr/{hid}/payment")
async def record_hsr_payment(hid: str, body: RecordPaymentIn, user: dict = Depends(ADMIN_DEP)):
    return await _record_payment(db.health_service_requests, "hsr", hid, body, user)


@router.get("/bookings")
async def list_health_bookings(type: Optional[str] = None,
                               status: Optional[str] = None,
                               payment: Optional[Literal["paid", "unpaid"]] = None,
                               q: Optional[str] = None,
                               limit: int = 200,
                               user: dict = Depends(ADMIN_DEP)):
    limit = min(max(limit, 1), 1000)
    qdoc = {"tenant_id": user["tenant_id"]}
    if type and type != "all":
        qdoc["type"] = type
    if status and status != "all":
        qdoc["status"] = status
    if payment == "paid":
        qdoc["payment_status"] = "paid"
    elif payment == "unpaid":
        qdoc["payment_status"] = {"$ne": "paid"}
    if q:
        qdoc["$or"] = [{"no": {"$regex": re.escape(q), "$options": "i"}},
                       {"customer_phone": {"$regex": re.escape(q), "$options": "i"}},
                       {"partner_name": {"$regex": re.escape(q), "$options": "i"}},
                       {"details.patient_name": {"$regex": re.escape(q), "$options": "i"}}]
    rows = await db.health_bookings.find(qdoc, {"_id": 0, "timeline": 0}).sort(
        "created_at", -1).limit(limit).to_list(limit)
    for r in rows:
        r["payment_summary"] = recorded_payment(r, r.get("amount"))
    return {"bookings": rows, "count": len(rows)}


@router.post("/bookings/{bid}/payment")
async def record_booking_payment(bid: str, body: RecordPaymentIn, user: dict = Depends(ADMIN_DEP)):
    return await _record_payment(db.health_bookings, "health_booking", bid, body, user)


async def _paid_rows(coll, tid: str, from_date: Optional[str], to_date: Optional[str]) -> tuple:
    lo, hi = (from_date, to_date) if from_date and to_date else period_range("month")
    rows = await coll.find({"tenant_id": tid, "payment_status": {"$in": ["paid", "refunded"]}},
                           {"_id": 0, "timeline": 0, "history": 0}).to_list(50000)
    rows = [r for r in rows if lo <= (ist_date((r.get("payment") or {}).get("paid_at")) or "") <= hi]
    rows.sort(key=lambda r: (r.get("payment") or {}).get("paid_at") or "")
    return lo, hi, rows


@router.get("/hsr/export.csv")
async def export_hsr_payments(from_date: Optional[str] = None, to_date: Optional[str] = None,
                              user: dict = Depends(ADMIN_DEP)):
    lo, hi, rows = await _paid_rows(db.health_service_requests, user["tenant_id"], from_date, to_date)
    from service_delay import health_last_dates, delay_info
    _hl = await health_last_dates(user["tenant_id"], [r.get("customer_id") for r in rows])
    header = ["HSR No", "Customer", "Phone", "Service", "Status", "Payment", "Amount (INR)",
              "Payment Date", "Payment ID", "Source", "Prepaid", "Health delay (days)", "Last health service"]

    def _dl(r):
        d = delay_info(_hl.get(r.get("customer_id")))
        return ["Never serviced" if d["days"] is None else d["days"], d["last_date"] or ""]
    data = [[r.get("hsr_no"), r.get("customer_name"), r.get("customer_phone"), r.get("service_name"),
             r.get("status"), *payment_csv_cells(recorded_payment(r)),
             "Yes" if (r.get("payment") or {}).get("prepaid") else "No", *_dl(r)] for r in rows]
    return csv_response(f"hsr-payments_{lo}_to_{hi}.csv", header, data)


@router.get("/bookings/export.csv")
async def export_booking_payments(from_date: Optional[str] = None, to_date: Optional[str] = None,
                                  user: dict = Depends(ADMIN_DEP)):
    lo, hi, rows = await _paid_rows(db.health_bookings, user["tenant_id"], from_date, to_date)
    header = ["Booking No", "Type", "Provider", "Patient", "Phone", "Status", "Payment",
              "Amount (INR)", "Payment Date", "Payment ID", "Source", "Prepaid"]
    data = [[r.get("no"), r.get("type"), r.get("partner_name"), (r.get("details") or {}).get("patient_name"),
             r.get("customer_phone"), r.get("status"), *payment_csv_cells(recorded_payment(r, r.get("amount"))),
             "Yes" if (r.get("payment") or {}).get("prepaid") else "No"] for r in rows]
    return csv_response(f"health-bookings-payments_{lo}_to_{hi}.csv", header, data)


# ================================================================
# InstaBook priority primitive (arm-tagged, generic)
# ================================================================
@router.get("/instabook/tiers")
async def list_instabook_tiers(user: dict = Depends(ADMIN_DEP)):
    return {"tiers": INSTABOOK_TIERS}


@router.get("/instabook/fairness")
async def instabook_fairness(user: dict = Depends(ADMIN_DEP)):
    """Fairness dashboard — free-tier vs InstaBook wait, per-provider
    daily cap utilisation, refund count. Wave-1 returns an in-memory
    aggregation over the current `instabook_bookings` collection."""
    pipeline = [
        {"$match": {"tenant_id": user["tenant_id"]}},
        {"$group": {
            "_id": {"provider": "$provider_id", "date": "$booked_date"},
            "priority_count": {"$sum": {"$cond": [
                {"$eq": ["$is_instabook", True]}, 1, 0]}},
            "regular_count": {"$sum": {"$cond": [
                {"$eq": ["$is_instabook", False]}, 1, 0]}},
            "refunds": {"$sum": {"$cond": [
                {"$eq": ["$refunded", True]}, 1, 0]}},
        }},
        {"$sort": {"_id.date": -1}},
        {"$limit": 90},
    ]
    rows = [r async for r in db.instabook_bookings.aggregate(pipeline)]
    return {"buckets": rows, "count": len(rows)}


# ================================================================
# Trust & Verification vault
# ================================================================
@router.get("/trust")
async def list_trust(subject_type: Optional[str] = None,
                      subject_id: Optional[str] = None,
                      expiring_days: Optional[int] = None,
                      user: dict = Depends(ADMIN_DEP)):
    q = {"tenant_id": user["tenant_id"]}
    if subject_type:
        q["subject_type"] = subject_type
    if subject_id:
        q["subject_id"] = subject_id
    if expiring_days is not None:
        cutoff = datetime.now(timezone.utc).isoformat()
        q["expires_on"] = {"$lte": cutoff}
    rows = await db.trust_verifications.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(500)
    return {"docs": rows, "count": len(rows)}


@router.post("/trust")
async def create_trust(body: TrustDocIn,
                        request: Request,
                        user: dict = Depends(ADMIN_DEP)):
    doc = body.model_dump()
    doc["id"] = new_id()
    doc["tenant_id"] = user["tenant_id"]
    doc["status"] = "active"
    doc["created_at"] = now_iso()
    doc["created_by"] = user["id"]
    await db.trust_verifications.insert_one(doc)
    doc.pop("_id", None)
    await audit(user["tenant_id"], user["id"], "trust.add", doc["id"],
                meta={"subject": body.subject_id, "type": body.doc_type})
    return doc


@router.delete("/trust/{tid}")
async def delete_trust(tid: str, user: dict = Depends(ADMIN_DEP)):
    r = await db.trust_verifications.delete_one(
        {"id": tid, "tenant_id": user["tenant_id"]})
    if not r.deleted_count:
        raise HTTPException(404, "Trust doc not found")
    await audit(user["tenant_id"], user["id"], "trust.delete", tid)
    return {"deleted": True}


# ================================================================
# Command centre summary — top-of-page tiles
# ================================================================
@router.get("/summary")
async def health_summary(user: dict = Depends(ADMIN_DEP)):
    tid = user["tenant_id"]
    services = await db.services_catalogue.count_documents(
        {"arm": "health", "active": True})
    partners = await db.service_partners.count_documents(
        {"tenant_id": tid, "$or": [{"arm": "health"}, {"category": "health"}]})
    hsr_total = await db.health_service_requests.count_documents(
        {"tenant_id": tid})
    hsr_open = await db.health_service_requests.count_documents(
        {"tenant_id": tid,
          "status": {"$nin": ["completed", "cancelled"]}})
    trust_expiring = await db.trust_verifications.count_documents({
        "tenant_id": tid,
        "expires_on": {"$lte": datetime.now(timezone.utc).isoformat()},
    })
    return {
        "services_active": services,
        "partners_health": partners,
        "hsr_total": hsr_total,
        "hsr_open": hsr_open,
        "trust_expiring": trust_expiring,
    }
