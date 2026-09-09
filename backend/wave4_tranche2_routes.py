"""Iter 231 · Wave 4 · AirQ Tranche 2 — Regulator + Partner + Staff surfaces.

Four sub-routers, each hitting the auth of its target audience:

  1. /gov/airq/*   — DGCA-shaped views (clearances, registry, incidents, pad
                     compliance). Auth: gov_users via require_roles(ROLE_GOVT).
  2. /gov/csr/*    — CSR funds ledger, impact reports, beneficiary logs,
                     compliance-report stubs.
  3. /partner/wave4/{hospital|builder|insurance}/* — service-partner
                     views keyed off partner.kind. Auth: get_current_partner.
  4. /staff-app/airq/* — aviation-crew tabs (my tasks, pre-flight, ePCR,
                     duty). Auth: get_current_staff (field_staff role in
                     the aviation set).

Depends on Tranche 1 collections (airq_pads, airq_aircraft, airq_missions,
airq_compliance_docs, helipad_approvals). No new external integrations.
"""
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional, List, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import (
    db, new_id, now_iso, audit, require_roles,
    get_current_staff, ROLE_GOVT,
)
from service_partners_routes import get_current_partner

logger = logging.getLogger("wave4.tranche2")

# ---- Sub-routers ---------------------------------------------------
gov_airq_router  = APIRouter(prefix="/gov/airq", tags=["wave4-gov-airq"])
gov_csr_router   = APIRouter(prefix="/gov/csr",  tags=["wave4-gov-csr"])
partner_router   = APIRouter(prefix="/partner/wave4", tags=["wave4-partner"])
staff_router     = APIRouter(prefix="/staff-app/airq", tags=["wave4-staff-airq"])

GOV_DEP = require_roles(ROLE_GOVT)
AVIATION_ROLES = {"pilot", "paramedic", "flight_nurse", "aviation_engineer"}


# =====================================================================
# 1. /gov/airq/* — DGCA-shaped regulator views
# =====================================================================
class ClearanceActionIn(BaseModel):
    action: Literal["approve", "reject", "request_info"]
    reference: Optional[str] = None      # DGCA/ATC clearance ref
    note: Optional[str] = None


@gov_airq_router.get("/clearances")
async def gov_list_clearances(status: Optional[str] = None,
                                    days: int = 30,
                                    user: dict = Depends(GOV_DEP)):
    """List AirQ missions from the DGCA point-of-view (all missions,
    but the view is read-mostly)."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"tenant_id": user["tenant_id"], "created_at": {"$gte": since}}
    if status: q["clearance_status"] = status
    rows = await db.airq_missions.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(300)
    return {"clearances": rows, "count": len(rows)}


@gov_airq_router.post("/clearances/{mid}/action")
async def gov_act_clearance(mid: str, body: ClearanceActionIn,
                                  user: dict = Depends(GOV_DEP)):
    m = await db.airq_missions.find_one(
        {"id": mid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not m: raise HTTPException(404, "Mission not found")
    new_status = {"approve": "cleared", "reject": "denied",
                    "request_info": "info_requested"}[body.action]
    now = now_iso()
    await db.airq_missions.update_one(
        {"id": mid},
        {"$set": {"clearance_status": new_status,
                     "clearance_ref": body.reference,
                     "clearance_at": now,
                     "clearance_by": user["id"],
                     "clearance_note": body.note},
          "$push": {"history": {"at": now, "status": f"clearance.{new_status}",
                                    "by": user["id"], "role": "dgca"}}})
    await audit(user["tenant_id"], user["id"], "gov.airq.clearance",
                 mid, meta={"status": new_status})
    return {"ok": True, "status": new_status}


@gov_airq_router.get("/registry/aircraft")
async def gov_registry_aircraft(user: dict = Depends(GOV_DEP)):
    rows = await db.airq_aircraft.find(
        {"tenant_id": user["tenant_id"]},
        {"_id": 0, "crew": 0}).sort("call_sign", 1).to_list(500)
    return {"aircraft": rows, "count": len(rows)}


@gov_airq_router.get("/registry/crew")
async def gov_registry_crew(user: dict = Depends(GOV_DEP)):
    rows = await db.office_staff.find(
        {"tenant_id": user["tenant_id"],
          "role": {"$in": list(AVIATION_ROLES)}},
        {"_id": 0, "password_hash": 0}).sort("name", 1).to_list(500)
    return {"crew": rows, "count": len(rows)}


@gov_airq_router.get("/pad-compliance")
async def gov_pad_compliance(user: dict = Depends(GOV_DEP)):
    """All active pads + pending approvals + expiring compliance docs
    scoped to `subject_kind=pad`."""
    pads = await db.airq_pads.find(
        {"tenant_id": user["tenant_id"]}, {"_id": 0}).to_list(500)
    pending = await db.helipad_approvals.count_documents(
        {"tenant_id": user["tenant_id"], "status": "submitted"})
    cutoff = (datetime.now(timezone.utc) + timedelta(days=30)
                ).isoformat()[:10]
    expiring = await db.airq_compliance_docs.count_documents({
        "tenant_id": user["tenant_id"], "status": "active",
        "subject_kind": "pad",
        "expires_on": {"$ne": None, "$lte": cutoff}})
    return {"pads": pads, "count": len(pads),
             "pending_approvals": pending,
             "expiring_docs_30d": expiring}


class GovIncidentIn(BaseModel):
    mission_id: Optional[str] = None
    aircraft_id: Optional[str] = None
    severity: Literal["low", "medium", "high", "critical"]
    summary: str
    reported_by: Optional[str] = None
    at: Optional[str] = None    # ISO


@gov_airq_router.post("/incidents")
async def gov_create_incident(body: GovIncidentIn,
                                     user: dict = Depends(GOV_DEP)):
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
            "incident_no": f"INC-{datetime.now(timezone.utc).strftime('%y%m%d')}"
                            f"-{new_id()[:5].upper()}",
            **body.dict(),
            "at": body.at or now_iso(),
            "status": "open",
            "created_at": now_iso(),
            "created_by": user["id"]}
    await db.airq_incidents.insert_one(doc)
    doc.pop("_id", None)
    return doc


@gov_airq_router.get("/incidents")
async def gov_list_incidents(severity: Optional[str] = None,
                                    status: Optional[str] = None,
                                    days: int = 90,
                                    user: dict = Depends(GOV_DEP)):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"tenant_id": user["tenant_id"], "created_at": {"$gte": since}}
    if severity: q["severity"] = severity
    if status:   q["status"]   = status
    rows = await db.airq_incidents.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(300)
    return {"incidents": rows, "count": len(rows)}


@gov_airq_router.post("/incidents/{iid}/close")
async def gov_close_incident(iid: str, note: Optional[str] = None,
                                    user: dict = Depends(GOV_DEP)):
    r = await db.airq_incidents.update_one(
        {"id": iid, "tenant_id": user["tenant_id"], "status": "open"},
        {"$set": {"status": "closed", "closed_at": now_iso(),
                     "closed_by": user["id"], "close_note": note}})
    if not r.matched_count: raise HTTPException(404, "Incident not found or already closed")
    return {"ok": True}


# =====================================================================
# 2. /gov/csr/* — CSR funds ledger + impact + beneficiaries + reports
# =====================================================================
class CsrFundIn(BaseModel):
    fund_code: str          # e.g. "CSR_INFOSYS_KL_2026"
    sponsor:   str
    region:    Optional[str] = None
    initial_balance: float = 0.0
    note:      Optional[str] = None


class CsrTopUpIn(BaseModel):
    amount: float
    ref:    Optional[str] = None
    note:   Optional[str] = None


class CsrAllocateIn(BaseModel):
    mission_id: str
    amount: float
    beneficiary_ref: Optional[str] = None
    note: Optional[str] = None


class CsrStoryIn(BaseModel):
    title: str
    body_md: str        # markdown draft
    mission_ids: Optional[List[str]] = None
    tags: Optional[List[str]] = None


@gov_csr_router.post("/funds")
async def csr_create_fund(body: CsrFundIn,
                              user: dict = Depends(GOV_DEP)):
    code = body.fund_code.upper()
    if await db.csr_funds.find_one({"tenant_id": user["tenant_id"], "fund_code": code}):
        raise HTTPException(409, "Fund code exists")
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
            "fund_code": code, "sponsor": body.sponsor,
            "region": body.region, "balance": body.initial_balance,
            "note": body.note, "created_at": now_iso(),
            "created_by": user["id"]}
    await db.csr_funds.insert_one(doc)
    if body.initial_balance > 0:
        await db.csr_ledger.insert_one({
            "id": new_id(), "tenant_id": user["tenant_id"],
            "fund_code": code, "kind": "top_up",
            "amount": body.initial_balance,
            "at": now_iso(), "by": user["id"]})
    doc.pop("_id", None)
    return doc


@gov_csr_router.get("/funds")
async def csr_list_funds(user: dict = Depends(GOV_DEP)):
    rows = await db.csr_funds.find(
        {"tenant_id": user["tenant_id"]}, {"_id": 0}).sort(
        "created_at", -1).to_list(200)
    return {"funds": rows, "count": len(rows)}


@gov_csr_router.post("/funds/{code}/top-up")
async def csr_top_up(code: str, body: CsrTopUpIn,
                        user: dict = Depends(GOV_DEP)):
    fund = await db.csr_funds.find_one(
        {"tenant_id": user["tenant_id"], "fund_code": code.upper()},
        {"_id": 0})
    if not fund: raise HTTPException(404, "Fund not found")
    await db.csr_funds.update_one(
        {"id": fund["id"]}, {"$inc": {"balance": body.amount}})
    await db.csr_ledger.insert_one({
        "id": new_id(), "tenant_id": user["tenant_id"],
        "fund_code": code.upper(), "kind": "top_up",
        "amount": body.amount, "ref": body.ref, "note": body.note,
        "at": now_iso(), "by": user["id"]})
    return {"ok": True}


@gov_csr_router.post("/funds/{code}/allocate")
async def csr_allocate(code: str, body: CsrAllocateIn,
                          user: dict = Depends(GOV_DEP)):
    fund = await db.csr_funds.find_one(
        {"tenant_id": user["tenant_id"], "fund_code": code.upper()},
        {"_id": 0})
    if not fund: raise HTTPException(404, "Fund not found")
    if fund["balance"] < body.amount:
        raise HTTPException(402, "Insufficient balance")
    mission = await db.airq_missions.find_one(
        {"id": body.mission_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not mission: raise HTTPException(404, "Mission not found")
    now = now_iso()
    await db.csr_funds.update_one(
        {"id": fund["id"]}, {"$inc": {"balance": -body.amount}})
    await db.csr_ledger.insert_one({
        "id": new_id(), "tenant_id": user["tenant_id"],
        "fund_code": code.upper(), "kind": "allocate",
        "amount": -body.amount,
        "mission_id": body.mission_id,
        "beneficiary_ref": body.beneficiary_ref,
        "note": body.note,
        "at": now, "by": user["id"]})
    await db.airq_missions.update_one(
        {"id": body.mission_id},
        {"$set": {"csr_fund_ref": code.upper(),
                     "csr_amount": body.amount,
                     "csr_allocated_at": now}})
    return {"ok": True, "new_balance": fund["balance"] - body.amount}


@gov_csr_router.get("/impact")
async def csr_impact(fund_code: Optional[str] = None,
                        days: int = 90,
                        user: dict = Depends(GOV_DEP)):
    """Aggregates all missions with csr_fund_ref set in the window."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"tenant_id": user["tenant_id"],
          "csr_fund_ref": {"$exists": True, "$ne": None},
          "created_at": {"$gte": since}}
    if fund_code: q["csr_fund_ref"] = fund_code.upper()
    missions = 0; completed = 0; total_amount = 0.0
    by_kind: dict = {}
    async for m in db.airq_missions.find(q, {"_id": 0}):
        missions += 1
        if m.get("status") == "completed":
            completed += 1
        total_amount += float(m.get("csr_amount") or 0)
        by_kind[m.get("mission_kind")] = by_kind.get(m.get("mission_kind"), 0) + 1
    cost_per_life = round(total_amount / completed, 2) if completed else None
    return {
        "days": days, "fund_code": fund_code,
        "missions": missions,
        "completed_missions": completed,
        "total_allocated": total_amount,
        "cost_per_life_saved": cost_per_life,
        "by_mission_kind": by_kind,
    }


@gov_csr_router.get("/beneficiaries")
async def csr_beneficiaries(fund_code: Optional[str] = None,
                                 days: int = 90,
                                 user: dict = Depends(GOV_DEP)):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"tenant_id": user["tenant_id"],
          "csr_fund_ref": {"$exists": True, "$ne": None},
          "created_at": {"$gte": since}}
    if fund_code: q["csr_fund_ref"] = fund_code.upper()
    rows = await db.airq_missions.find(
        q, {"_id": 0, "id": 1, "mission_no": 1, "patient_name": 1,
              "csr_fund_ref": 1, "csr_amount": 1, "mission_kind": 1,
              "status": 1, "created_at": 1}).sort(
        "created_at", -1).to_list(500)
    return {"beneficiaries": rows, "count": len(rows)}


@gov_csr_router.post("/stories")
async def csr_create_story(body: CsrStoryIn,
                                user: dict = Depends(GOV_DEP)):
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
            **body.dict(),
            "status": "draft",
            "created_at": now_iso(),
            "created_by": user["id"]}
    await db.csr_stories.insert_one(doc)
    doc.pop("_id", None)
    return doc


@gov_csr_router.get("/stories")
async def csr_list_stories(user: dict = Depends(GOV_DEP)):
    rows = await db.csr_stories.find(
        {"tenant_id": user["tenant_id"]}, {"_id": 0}).sort(
        "created_at", -1).to_list(200)
    return {"stories": rows, "count": len(rows)}


@gov_csr_router.get("/reports/compliance-stub")
async def csr_compliance_report(fund_code: Optional[str] = None,
                                     kind: Literal["FCRA", "80G", "CSR-2"] = "CSR-2",
                                     user: dict = Depends(GOV_DEP)):
    """Stub — returns a structured payload the frontend can render as
    a compliance PDF. Real PDF generation lands with a template later."""
    impact = await csr_impact(fund_code=fund_code, days=365, user=user)
    return {
        "template": kind,
        "fund_code": fund_code or "ALL",
        "generated_at": now_iso(),
        "generated_by": user["id"],
        "payload": impact,
        "note": "Stubbed. Wire a Jinja/reportlab template to emit a PDF.",
    }


# =====================================================================
# 3. /partner/wave4/{hospital|builder|insurance}/* — service-partner
#    scoped views keyed off partner.kind
# =====================================================================
def _require_partner_kind(ctx: dict, kind: str) -> dict:
    p = ctx.get("partner") or {}
    if p.get("kind") != kind:
        raise HTTPException(403,
                              f"This surface is for kind={kind}, "
                              f"you are kind={p.get('kind')}")
    return p


# ---- Hospital ------------------------------------------------------
@partner_router.get("/hospital/admissions")
async def hospital_admissions(status: Optional[str] = None,
                                  days: int = 30,
                                  ctx: dict = Depends(get_current_partner)):
    partner = _require_partner_kind(ctx, "hospital")
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"tenant_id": partner["tenant_id"],
          "receiving_hospital_id": partner["id"],
          "created_at": {"$gte": since}}
    if status: q["admission_status"] = status
    rows = await db.airq_missions.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(200)
    return {"admissions": rows, "count": len(rows)}


class HospitalAdmissionActionIn(BaseModel):
    action: Literal["accept", "reject"]
    note: Optional[str] = None


@partner_router.post("/hospital/admissions/{mid}/action")
async def hospital_act_admission(mid: str, body: HospitalAdmissionActionIn,
                                       ctx: dict = Depends(get_current_partner)):
    partner = _require_partner_kind(ctx, "hospital")
    m = await db.airq_missions.find_one(
        {"id": mid, "tenant_id": partner["tenant_id"],
          "receiving_hospital_id": partner["id"]}, {"_id": 0})
    if not m: raise HTTPException(404, "Admission not found")
    new_status = {"accept": "accepted", "reject": "rejected"}[body.action]
    now = now_iso()
    await db.airq_missions.update_one(
        {"id": mid},
        {"$set": {"admission_status": new_status,
                     "admission_at": now,
                     "admission_note": body.note},
          "$push": {"history": {"at": now, "status": f"admission.{new_status}",
                                    "by": ctx["user"]["id"], "role": "hospital"}}})
    return {"ok": True, "status": new_status}


class BedBoardIn(BaseModel):
    icu_total:  int = 0
    icu_free:   int = 0
    er_total:   int = 0
    er_free:    int = 0
    ot_total:   int = 0
    ot_free:    int = 0
    ventilators_total: int = 0
    ventilators_free:  int = 0


@partner_router.post("/hospital/bed-board")
async def hospital_update_bed_board(body: BedBoardIn,
                                          ctx: dict = Depends(get_current_partner)):
    partner = _require_partner_kind(ctx, "hospital")
    doc = {"tenant_id": partner["tenant_id"],
            "partner_id": partner["id"],
            "partner_name": partner.get("name"),
            **body.dict(),
            "at": now_iso(),
            "by": ctx["user"]["id"]}
    await db.hospital_bed_board.update_one(
        {"partner_id": partner["id"]},
        {"$set": doc, "$setOnInsert": {"id": new_id(),
                                             "created_at": now_iso()}},
        upsert=True)
    return {"ok": True}


@partner_router.get("/hospital/bed-board")
async def hospital_get_bed_board(ctx: dict = Depends(get_current_partner)):
    partner = _require_partner_kind(ctx, "hospital")
    row = await db.hospital_bed_board.find_one(
        {"partner_id": partner["id"]}, {"_id": 0})
    return row or {"partner_id": partner["id"]}


@partner_router.get("/hospital/helipad-status")
async def hospital_helipad_status(ctx: dict = Depends(get_current_partner)):
    partner = _require_partner_kind(ctx, "hospital")
    # Show all hospital_helipad or the pad linked to this hospital
    rows = await db.airq_pads.find(
        {"tenant_id": partner["tenant_id"],
          "kind": {"$in": ["hospital_helipad", "helipad"]}},
        {"_id": 0}).to_list(200)
    # Which are occupied? = have an active mission arriving/departing
    active_missions = await db.airq_missions.find(
        {"tenant_id": partner["tenant_id"],
          "status": {"$in": ["dispatched"]},
          "$or": [{"origin_pad_id": {"$in": [p["id"] for p in rows]}},
                     {"dest_pad_id":   {"$in": [p["id"] for p in rows]}}]},
        {"_id": 0, "origin_pad_id": 1, "dest_pad_id": 1,
          "aircraft_call_sign": 1, "mission_no": 1}).to_list(200)
    active_pad_ids = set()
    for m in active_missions:
        if m.get("origin_pad_id"): active_pad_ids.add(m["origin_pad_id"])
        if m.get("dest_pad_id"):   active_pad_ids.add(m["dest_pad_id"])
    for p in rows:
        p["occupied"] = p["id"] in active_pad_ids
    return {"pads": rows, "count": len(rows),
             "active_missions": active_missions}


# ---- Builder -------------------------------------------------------
@partner_router.get("/builder/pads")
async def builder_list_pads(ctx: dict = Depends(get_current_partner)):
    partner = _require_partner_kind(ctx, "builder")
    rows = await db.airq_pads.find(
        {"tenant_id": partner["tenant_id"],
          "builder_partner_id": partner["id"]}, {"_id": 0}).to_list(200)
    approvals = await db.helipad_approvals.find(
        {"tenant_id": partner["tenant_id"],
          "proposed_pad.builder_partner_id": partner["id"]},
        {"_id": 0}).sort("submitted_at", -1).to_list(100)
    return {"pads": rows, "approvals": approvals,
             "pads_count": len(rows),
             "approvals_count": len(approvals)}


class BuilderPadSubmitIn(BaseModel):
    name: str
    kind: Literal["helipad", "hospital_helipad", "hybrid"]
    lat: float
    lng: float
    district: Optional[str] = None
    lsgd: Optional[str] = None
    ward: Optional[str] = None
    surface: Optional[str] = None
    csr_public_use: bool = False


@partner_router.post("/builder/pads/submit")
async def builder_submit_pad(body: BuilderPadSubmitIn,
                                 ctx: dict = Depends(get_current_partner)):
    partner = _require_partner_kind(ctx, "builder")
    proposed = {**body.dict(),
                  "builder_partner_id": partner["id"],
                  "ownership": "builder"}
    doc = {
        "id": new_id(), "tenant_id": partner["tenant_id"],
        "approval_no": f"HPA-{datetime.now(timezone.utc).strftime('%y%m%d')}-"
                          f"{new_id()[:5].upper()}",
        "proposed_pad": proposed,
        "status": "submitted",
        "history": [{"at": now_iso(), "status": "submitted",
                         "by": ctx["user"]["id"], "role": "builder"}],
        "submitted_at": now_iso(),
        "submitted_by": ctx["user"]["id"],
    }
    await db.helipad_approvals.insert_one(doc)
    doc.pop("_id", None)
    return doc


class BuilderMouIn(BaseModel):
    title: str
    doc_url: str
    valid_till: Optional[str] = None
    exclusivity: bool = False
    note: Optional[str] = None


@partner_router.post("/builder/mou")
async def builder_upload_mou(body: BuilderMouIn,
                                 ctx: dict = Depends(get_current_partner)):
    partner = _require_partner_kind(ctx, "builder")
    doc = {"id": new_id(), "tenant_id": partner["tenant_id"],
            "partner_id": partner["id"], **body.dict(),
            "created_at": now_iso(),
            "created_by": ctx["user"]["id"]}
    await db.builder_mou.insert_one(doc)
    doc.pop("_id", None)
    return doc


@partner_router.get("/builder/mou")
async def builder_list_mou(ctx: dict = Depends(get_current_partner)):
    partner = _require_partner_kind(ctx, "builder")
    rows = await db.builder_mou.find(
        {"partner_id": partner["id"]}, {"_id": 0}).sort(
        "created_at", -1).to_list(100)
    return {"mou": rows, "count": len(rows)}


@partner_router.get("/builder/revenue")
async def builder_revenue(days: int = 90,
                              ctx: dict = Depends(get_current_partner)):
    partner = _require_partner_kind(ctx, "builder")
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    # Missions that used any of this builder's pads
    pad_ids = [p["id"] async for p in db.airq_pads.find(
        {"tenant_id": partner["tenant_id"],
          "builder_partner_id": partner["id"]},
        {"_id": 0, "id": 1})]
    if not pad_ids:
        return {"landings": 0, "revenue": 0.0, "per_pad": {}}
    q = {"tenant_id": partner["tenant_id"],
          "created_at": {"$gte": since},
          "$or": [{"origin_pad_id": {"$in": pad_ids}},
                     {"dest_pad_id":   {"$in": pad_ids}}]}
    landings = 0; per_pad: dict = {}
    async for m in db.airq_missions.find(q, {"_id": 0}):
        for k in ("origin_pad_id", "dest_pad_id"):
            pid = m.get(k)
            if pid in pad_ids:
                landings += 1
                per_pad[pid] = per_pad.get(pid, 0) + 1
    # Simple ₹500 per landing rate — makes it visible; real rates land later.
    rate = 500
    return {"landings": landings, "revenue": landings * rate,
             "per_pad": per_pad, "rate_per_landing": rate}


class MaintenanceIn(BaseModel):
    pad_id: str
    checklist: dict           # {night_lighting: bool, wind_sock: bool, ...}
    note: Optional[str] = None
    all_clear: bool = True


@partner_router.post("/builder/maintenance")
async def builder_log_maintenance(body: MaintenanceIn,
                                        ctx: dict = Depends(get_current_partner)):
    partner = _require_partner_kind(ctx, "builder")
    pad = await db.airq_pads.find_one(
        {"id": body.pad_id, "builder_partner_id": partner["id"]},
        {"_id": 0})
    if not pad: raise HTTPException(404, "Pad not found for this builder")
    doc = {"id": new_id(), "tenant_id": partner["tenant_id"],
            "partner_id": partner["id"], **body.dict(),
            "at": now_iso(), "by": ctx["user"]["id"]}
    await db.builder_maintenance.insert_one(doc)
    if not body.all_clear:
        await db.notifications.insert_one({
            "id": new_id(), "tenant_id": partner["tenant_id"],
            "recipient_type": "role", "recipient_id": "medical_officer",
            "kind": "builder.maintenance.warn",
            "at": now_iso(),
            "title": f"Pad {pad['name']} maintenance flag",
            "body": body.note or "Not all-clear",
            "meta": {"pad_id": body.pad_id}})
    doc.pop("_id", None)
    return doc


# ---- Insurance -----------------------------------------------------
class InsurancePolicyIn(BaseModel):
    policy_no: str
    holder_name: str
    holder_phone: Optional[str] = None
    coverage_ceiling: float
    per_case_cap: Optional[float] = None
    valid_till: Optional[str] = None
    scheme_code: Optional[str] = None    # link to wave4 schemes


@partner_router.post("/insurance/policies")
async def insurance_create_policy(body: InsurancePolicyIn,
                                        ctx: dict = Depends(get_current_partner)):
    partner = _require_partner_kind(ctx, "insurance")
    if await db.insurance_policies.find_one(
        {"partner_id": partner["id"], "policy_no": body.policy_no}):
        raise HTTPException(409, "Policy no exists")
    doc = {"id": new_id(), "tenant_id": partner["tenant_id"],
            "partner_id": partner["id"], **body.dict(),
            "status": "active",
            "created_at": now_iso(),
            "created_by": ctx["user"]["id"]}
    await db.insurance_policies.insert_one(doc)
    doc.pop("_id", None)
    return doc


@partner_router.get("/insurance/policies")
async def insurance_list_policies(ctx: dict = Depends(get_current_partner)):
    partner = _require_partner_kind(ctx, "insurance")
    rows = await db.insurance_policies.find(
        {"partner_id": partner["id"], "status": "active"},
        {"_id": 0}).sort("created_at", -1).to_list(500)
    return {"policies": rows, "count": len(rows)}


@partner_router.get("/insurance/claims")
async def insurance_claim_queue(days: int = 90,
                                     ctx: dict = Depends(get_current_partner)):
    """Reads wave4 scheme_claims where scheme_kind=insurance and matches
    a scheme this partner sponsors. Simplification: matches by
    scheme.sponsor == partner.name for now."""
    partner = _require_partner_kind(ctx, "insurance")
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    # Find schemes sponsored by this partner
    scheme_codes = [s["code"] async for s in db.schemes.find(
        {"tenant_id": partner["tenant_id"], "kind": "insurance",
          "sponsor": partner.get("name")},
        {"_id": 0, "code": 1})]
    if not scheme_codes:
        return {"claims": [], "count": 0, "matched_schemes": []}
    rows = await db.scheme_claims.find(
        {"tenant_id": partner["tenant_id"],
          "scheme_code": {"$in": scheme_codes},
          "created_at": {"$gte": since}},
        {"_id": 0}).sort("created_at", -1).to_list(500)
    return {"claims": rows, "count": len(rows),
             "matched_schemes": scheme_codes}


@partner_router.get("/insurance/fraud-flags")
async def insurance_fraud_flags(ctx: dict = Depends(get_current_partner)):
    """Runs simple rule engine: multiple claims same-day same-customer,
    claim > distance*10, or missing patient_name."""
    partner = _require_partner_kind(ctx, "insurance")
    scheme_codes = [s["code"] async for s in db.schemes.find(
        {"tenant_id": partner["tenant_id"], "kind": "insurance",
          "sponsor": partner.get("name")},
        {"_id": 0, "code": 1})]
    flags = []
    if not scheme_codes:
        return {"flags": [], "count": 0}
    # Gather claims + join mission
    claims = await db.scheme_claims.find(
        {"tenant_id": partner["tenant_id"],
          "scheme_code": {"$in": scheme_codes}},
        {"_id": 0}).to_list(500)
    by_cust_day: dict = {}
    for c in claims:
        mission = await db.airq_missions.find_one(
            {"id": c.get("hsr_id")}, {"_id": 0})   # hsr_id sometimes == mission id
        dist = float((mission or {}).get("distance_km") or 0)
        # Rule 1: amount > distance*10000 (extreme rate)
        if dist and float(c.get("amount_claimed", 0)) > dist * 10000:
            flags.append({"claim_id": c["id"], "reason": "amount_high_vs_distance",
                             "amount": c["amount_claimed"], "distance_km": dist})
        # Rule 2: missing patient_name on linked mission
        if mission and not mission.get("patient_name"):
            flags.append({"claim_id": c["id"], "reason": "missing_patient_name"})
        # Rule 3: multiple claims same customer same date
        day = (c.get("created_at") or "")[:10]
        key = (c.get("customer_id"), day)
        by_cust_day[key] = by_cust_day.get(key, 0) + 1
    for (cust, day), n in by_cust_day.items():
        if n > 1:
            flags.append({"customer_id": cust, "date": day,
                             "reason": "multiple_claims_same_day", "count": n})
    return {"flags": flags, "count": len(flags),
             "matched_schemes": scheme_codes}


# =====================================================================
# 4. /staff-app/airq/* — aviation-crew tabs
# =====================================================================
def _require_aviation_staff(staff: dict) -> dict:
    if staff.get("role") not in AVIATION_ROLES:
        raise HTTPException(403,
                              f"AirQ tabs are for aviation staff only. "
                              f"You are role={staff.get('role')}")
    return staff


@staff_router.get("/me")
async def staff_airq_me(staff: dict = Depends(get_current_staff)):
    _require_aviation_staff(staff)
    return {"id": staff["id"], "name": staff.get("name"),
             "role": staff.get("role"),
             "tenant_id": staff.get("tenant_id")}


@staff_router.get("/tasks")
async def staff_airq_tasks(days: int = 7,
                                staff: dict = Depends(get_current_staff)):
    _require_aviation_staff(staff)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"tenant_id": staff["tenant_id"],
          "crew_assigned.id": staff["id"],
          "created_at": {"$gte": since}}
    rows = await db.airq_missions.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(100)
    return {"tasks": rows, "count": len(rows)}


class PreflightIn(BaseModel):
    fuel_ok: bool
    engine_check_ok: bool
    weather_ok: bool
    weight_balance_ok: bool
    medical_kit_ok: bool
    comms_ok: bool
    dgca_permit_verified: bool
    note: Optional[str] = None


@staff_router.post("/missions/{mid}/preflight")
async def staff_preflight(mid: str, body: PreflightIn,
                              staff: dict = Depends(get_current_staff)):
    _require_aviation_staff(staff)
    m = await db.airq_missions.find_one(
        {"id": mid, "tenant_id": staff["tenant_id"],
          "crew_assigned.id": staff["id"]}, {"_id": 0})
    if not m: raise HTTPException(404, "Mission not assigned to you")
    all_pass = all([body.fuel_ok, body.engine_check_ok, body.weather_ok,
                     body.weight_balance_ok, body.medical_kit_ok,
                     body.comms_ok, body.dgca_permit_verified])
    doc = {"id": new_id(), "tenant_id": staff["tenant_id"],
            "mission_id": mid,
            **body.dict(), "all_pass": all_pass,
            "at": now_iso(), "by": staff["id"], "by_role": staff.get("role")}
    await db.airq_preflight_checks.insert_one(doc)
    await db.airq_missions.update_one(
        {"id": mid},
        {"$set": {"preflight_ok": all_pass,
                     "preflight_at": doc["at"],
                     "preflight_by": staff["id"]}})
    return {"ok": True, "all_pass": all_pass, "check_id": doc["id"]}


class EpcrIn(BaseModel):
    vitals: dict              # {hr, bp_sys, bp_dia, spo2, gcs, ...}
    interventions: List[str]  # ["oxygen 4L/min", "IV fluids", ...]
    medications: Optional[List[dict]] = None   # [{name, dose, route, time}]
    note: Optional[str] = None


@staff_router.post("/missions/{mid}/epcr")
async def staff_append_epcr(mid: str, body: EpcrIn,
                                staff: dict = Depends(get_current_staff)):
    _require_aviation_staff(staff)
    m = await db.airq_missions.find_one(
        {"id": mid, "tenant_id": staff["tenant_id"],
          "crew_assigned.id": staff["id"]}, {"_id": 0})
    if not m: raise HTTPException(404, "Mission not assigned to you")
    entry = {"id": new_id(),
              **body.dict(),
              "at": now_iso(),
              "by": staff["id"],
              "by_role": staff.get("role")}
    await db.airq_missions.update_one(
        {"id": mid}, {"$push": {"epcr": entry}})
    return {"ok": True, "entry_id": entry["id"]}


@staff_router.get("/missions/{mid}/epcr")
async def staff_view_epcr(mid: str,
                              staff: dict = Depends(get_current_staff)):
    _require_aviation_staff(staff)
    m = await db.airq_missions.find_one(
        {"id": mid, "tenant_id": staff["tenant_id"],
          "crew_assigned.id": staff["id"]},
        {"_id": 0, "epcr": 1, "mission_no": 1, "patient_name": 1})
    if not m: raise HTTPException(404, "Mission not assigned to you")
    return {"mission_no": m.get("mission_no"),
             "patient_name": m.get("patient_name"),
             "epcr": m.get("epcr") or []}


@staff_router.get("/duty")
async def staff_airq_duty(days: int = 30,
                              staff: dict = Depends(get_current_staff)):
    """Aviation duty log with fatigue check — hours in the last 7 days."""
    _require_aviation_staff(staff)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    completed = await db.airq_missions.count_documents({
        "tenant_id": staff["tenant_id"],
        "crew_assigned.id": staff["id"],
        "status": "completed",
        "created_at": {"$gte": since}})
    # Sum durations of missions where crew_assigned.id == me in the last 7d
    weekly_hours = 0.0
    async for m in db.airq_missions.find(
        {"tenant_id": staff["tenant_id"],
          "crew_assigned.id": staff["id"],
          "dispatched_at": {"$gte": week_ago}},
        {"_id": 0, "dispatched_at": 1, "completed_at": 1}):
        try:
            dt1 = datetime.fromisoformat(m["dispatched_at"].replace("Z", "+00:00"))
            dt2 = datetime.fromisoformat(
                (m.get("completed_at") or now_iso()).replace("Z", "+00:00"))
            weekly_hours += max(0, (dt2 - dt1).total_seconds() / 3600.0)
        except Exception:
            pass
    fatigue_flag = weekly_hours >= 40  # DGCA-lite threshold
    return {
        "days": days,
        "completed_missions": completed,
        "weekly_flight_hours": round(weekly_hours, 1),
        "fatigue_flag": fatigue_flag,
        "recommended_rest_hours": 12 if fatigue_flag else 0,
    }


# =====================================================================
# Seed / indexes
# =====================================================================
async def seed_and_backfill() -> None:
    try:
        await db.airq_incidents.create_index(
            [("tenant_id", 1), ("created_at", -1)])
        await db.csr_funds.create_index(
            [("tenant_id", 1), ("fund_code", 1)], unique=True)
        await db.csr_ledger.create_index(
            [("tenant_id", 1), ("fund_code", 1), ("at", -1)])
        await db.hospital_bed_board.create_index(
            [("partner_id", 1)], unique=True)
        await db.builder_mou.create_index(
            [("partner_id", 1), ("created_at", -1)])
        await db.builder_maintenance.create_index(
            [("partner_id", 1), ("at", -1)])
        await db.insurance_policies.create_index(
            [("partner_id", 1), ("policy_no", 1)], unique=True)
        await db.airq_preflight_checks.create_index(
            [("mission_id", 1), ("at", -1)])
    except Exception as e:
        logger.warning(f"tranche2 index setup skipped: {e}")
