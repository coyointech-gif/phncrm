"""Iter 229 · Wave 4 — AirQ · Schemes · ABDM uplift · Happiness Arm.

4 sub-modules mounted under one router file:

  1. **AirQ (Air Ambulance + Drones)** — pad registry (helipad/dronepad),
     aircraft/drone registry, aeromedical missions on top of the ground
     ambulance layer, DGCA flight-log stub.
  2. **Schemes (Karunya / KASP + Corporate)** — scheme registry (govt
     & corporate), corporate wallet accounts, per-customer eligibility
     check, claim log with reconciliation status.
  3. **ABDM M1/M2 uplift** — care-context registration, consent
     artefact life-cycle (grant → revoke), health-info transaction log
     that extends the ABHA link created in wave 3.
  4. **Happiness Arm activation** — filters the shared catalogue /
     partners / HSR pipeline down to `arm=happiness`, plus a lightweight
     mood-diary log so the arm has its own analytics signal.

Deliberately compact plumbing layer, deeper flows land in later
iterations (DGCA API, real ABDM Gateway signatures, Karunya claim
XMLs).
"""
import re
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Optional, List, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, audit, require_roles

logger = logging.getLogger("wave4")

router     = APIRouter(prefix="/wave4",     tags=["health-wave4"])
me_router  = APIRouter(prefix="/me/wave4",  tags=["health-wave4-customer"])

ADMIN_DEP  = require_roles("superadmin", "admin", "manager",
                            "service_coordinator", "finance")
FINANCE_DEP = require_roles("superadmin", "admin", "finance")


def _haversine_km(a_lat: float, a_lng: float,
                    b_lat: float, b_lng: float) -> float:
    import math
    R = 6371.0
    dlat = math.radians(b_lat - a_lat)
    dlng = math.radians(b_lng - a_lng)
    x = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(a_lat)) * math.cos(math.radians(b_lat)) *
         math.sin(dlng / 2) ** 2)
    return 2 * R * math.asin(math.sqrt(x))


# =====================================================================
# 1. AirQ — Air Ambulance / Drones
# =====================================================================
class PadIn(BaseModel):
    name: str
    kind: Literal["helipad", "dronepad", "hospital_helipad",
                    "hybrid", "runway", "airport"]
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)
    address: Optional[str] = None
    surface: Optional[Literal["concrete", "grass", "rooftop",
                                "mixed", "asphalt", "gravel"]] = None
    night_ops: bool = False
    dgca_id: Optional[str] = None      # DGCA-issued site ID
    contact_phone: Optional[str] = None
    # --- Iter 230 uplift ---------------------------------------------
    district:      Optional[str] = None    # display name (legacy)
    lsgd:          Optional[str] = None    # local self-govt body (display name)
    ward:          Optional[str] = None    # display name
    helipad_id:    Optional[str] = None    # internal id (auto-gen on approval submit)
    ownership:     Optional[Literal["public", "private", "hospital",
                                        "builder", "govt"]] = None
    licence_no:    Optional[str] = None
    builder_partner_id: Optional[str] = None
    csr_public_use: bool = False
    # --- Iter 232 jurisdiction FKs + govt_id ------------------------
    state_id:      Optional[str] = None
    district_id:   Optional[str] = None
    lsgd_id:       Optional[str] = None
    ward_id:       Optional[str] = None
    govt_id:       Optional[str] = None    # auto-gen on approval submit


class AircraftIn(BaseModel):
    call_sign: str                      # e.g. VT-RSG1 for chopper, RSG-D01 for drone
    kind: Literal["helicopter", "fixed_wing", "drone"]
    make_model: Optional[str] = None
    range_km: Optional[float] = 300.0
    max_payload_kg: Optional[float] = None
    home_pad_id: Optional[str] = None
    dgca_reg_no: Optional[str] = None
    crew: Optional[List[str]] = None    # names/ids
    status: Literal["available", "in_flight", "maintenance", "grounded"] = "available"
    # --- Iter 230 taxonomy uplift ------------------------------------
    category:     Optional[Literal["air_ambulance", "cargo_medical",
                                       "surveillance", "delivery"]] = None
    sub_category: Optional[str] = None    # e.g. "twin-engine turbine"
    ambulance_type: Optional[Literal["Level A", "Level B", "Level C",
                                          "Level D", "Neonatal"]] = None
    manufacturer: Optional[str] = None
    model:        Optional[str] = None


class AeroMissionIn(BaseModel):
    mission_kind: Literal["patient_evac", "organ_transfer", "blood_delivery",
                           "medicine_drop", "specialist_shuttle"]
    origin_lat: float
    origin_lng: float
    dest_lat: float
    dest_lng: float
    origin_pad_id: Optional[str] = None
    dest_pad_id: Optional[str] = None
    patient_id: Optional[str] = None
    priority: Literal["P0", "P1", "P2"] = "P1"
    notes: Optional[str] = None
    ground_mission_id: Optional[str] = None   # linked ambulance_missions.id


class AeroDispatchIn(BaseModel):
    aircraft_id: str
    pilot_in_command: Optional[str] = None
    override_reason: Optional[str] = None


class FlightLogIn(BaseModel):
    at: Optional[str] = None            # ISO datetime, defaults now()
    lat: Optional[float] = None
    lng: Optional[float] = None
    altitude_m: Optional[float] = None
    event: Literal["takeoff", "waypoint", "landing", "abort",
                     "mayday", "note"] = "waypoint"
    note: Optional[str] = None


# ---- Pad registry --------------------------------------------------
@router.post("/airq/pads")
async def create_pad(body: PadIn, user: dict = Depends(ADMIN_DEP)):
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
            **body.dict(), "created_at": now_iso(),
            "created_by": user["id"]}
    await db.airq_pads.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.get("/airq/pads")
async def list_pads(kind: Optional[str] = None,
                       user: dict = Depends(ADMIN_DEP)):
    q = {"tenant_id": user["tenant_id"]}
    if kind: q["kind"] = kind
    rows = await db.airq_pads.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(500)
    return {"pads": rows, "count": len(rows)}


@router.get("/airq/pads/near")
async def pads_near(lat: float, lng: float, radius_km: float = 100,
                       kind: Optional[str] = None,
                       user: dict = Depends(ADMIN_DEP)):
    q = {"tenant_id": user["tenant_id"]}
    if kind: q["kind"] = kind
    scored = []
    async for p in db.airq_pads.find(q, {"_id": 0}):
        d = _haversine_km(lat, lng, p["lat"], p["lng"])
        if d <= radius_km:
            scored.append({**p, "km": round(d, 2)})
    scored.sort(key=lambda x: x["km"])
    return {"pads": scored[:20], "count": len(scored)}


# ---- Iter 233 · Bulk CSV import -----------------------------------
class BulkPadImportIn(BaseModel):
    csv_text: str
    dry_run: bool = False


@router.post("/airq/pads/bulk-import")
async def bulk_import_pads(body: BulkPadImportIn,
                                user: dict = Depends(ADMIN_DEP)):
    """CSV bulk import for helipads.

    Required columns:  name, kind, lat, lng
    Optional columns:  state, district, lsgd, ward, ownership,
                        surface, licence_no, helipad_id, govt_id,
                        night_ops (true/false), csr_public_use,
                        contact_phone, dgca_id, builder_partner_id

    `state|district|lsgd|ward` values are matched **case-insensitively
    by name** against the shared `locations` tree, and the matched IDs
    are persisted as `state_id/district_id/lsgd_id/ward_id`. If a name
    can't be resolved, the row still imports but the FK is left blank
    and a warning is emitted for that row.
    """
    import csv, io
    reader = csv.DictReader(io.StringIO(body.csv_text))
    required = {"name", "kind", "lat", "lng"}
    header = set(reader.fieldnames or [])
    missing = required - header
    if missing:
        raise HTTPException(400, f"Missing required columns: {sorted(missing)}")

    async def _resolve_by_name(kind: str, name: Optional[str],
                                    parent_id: Optional[str] = None) -> Optional[str]:
        if not name: return None
        q = {"tenant_id": user["tenant_id"], "type": kind,
              "name": {"$regex": f"^{name.strip()}$", "$options": "i"}}
        if parent_id: q["parent_id"] = parent_id
        row = await db.locations.find_one(q, {"_id": 0, "id": 1})
        return row["id"] if row else None

    inserted = 0; skipped = 0
    warnings: list[dict] = []
    errors:   list[dict] = []
    docs_to_insert: list[dict] = []

    for idx, row in enumerate(reader, start=2):  # start=2 (CSV row incl. header)
        try:
            name = (row.get("name") or "").strip()
            kind = (row.get("kind") or "").strip().lower()
            lat  = float((row.get("lat") or "").strip())
            lng  = float((row.get("lng") or "").strip())
            if not name or kind not in {"helipad", "dronepad",
                                              "hospital_helipad", "hybrid",
                                              "runway", "airport"}:
                errors.append({"row": idx, "reason": "bad name or kind"})
                skipped += 1; continue
            state_id    = await _resolve_by_name("state",    row.get("state"))
            district_id = await _resolve_by_name("district", row.get("district"),
                                                     parent_id=state_id)
            lsgd_id     = await _resolve_by_name("lsgd",     row.get("lsgd"),
                                                     parent_id=district_id)
            ward_id     = await _resolve_by_name("ward",     row.get("ward"),
                                                     parent_id=lsgd_id)
            row_warn = []
            for k, v in (("state", state_id), ("district", district_id),
                           ("lsgd", lsgd_id), ("ward", ward_id)):
                if (row.get(k) or "").strip() and not v:
                    row_warn.append(f"unresolved {k} '{row.get(k)}'")
            if row_warn:
                warnings.append({"row": idx, "warnings": row_warn})

            def _bool(x): return (x or "").strip().lower() in {"true","1","yes","y"}
            doc = {
                "id": new_id(), "tenant_id": user["tenant_id"],
                "name": name, "kind": kind,
                "lat": lat, "lng": lng,
                "address":       (row.get("address") or None),
                "surface":       (row.get("surface") or None) or None,
                "night_ops":     _bool(row.get("night_ops")),
                "dgca_id":       (row.get("dgca_id") or None),
                "contact_phone": (row.get("contact_phone") or None),
                "district":      (row.get("district") or None),
                "lsgd":          (row.get("lsgd") or None),
                "ward":          (row.get("ward") or None),
                "helipad_id":    (row.get("helipad_id") or None),
                "ownership":     (row.get("ownership") or None) or None,
                "licence_no":    (row.get("licence_no") or None),
                "builder_partner_id": (row.get("builder_partner_id") or None),
                "csr_public_use": _bool(row.get("csr_public_use")),
                "state_id":      state_id,
                "district_id":   district_id,
                "lsgd_id":       lsgd_id,
                "ward_id":       ward_id,
                "govt_id":       (row.get("govt_id") or None),
                "created_at":    now_iso(),
                "created_by":    user["id"],
                "import_batch_at": now_iso(),
            }
            docs_to_insert.append(doc)
        except Exception as e:   # noqa: BLE001
            errors.append({"row": idx, "reason": str(e)})
            skipped += 1
    if not body.dry_run and docs_to_insert:
        await db.airq_pads.insert_many(docs_to_insert)
        inserted = len(docs_to_insert)
        await audit(user["tenant_id"], user["id"],
                     "airq.pads.bulk_import",
                     "airq_pads", meta={"inserted": inserted,
                                           "skipped": skipped})
    return {
        "dry_run": body.dry_run,
        "inserted": inserted if not body.dry_run else 0,
        "would_insert": len(docs_to_insert) if body.dry_run else None,
        "skipped": skipped,
        "warnings": warnings,
        "errors": errors,
    }


# ---- Aircraft registry ---------------------------------------------
@router.post("/airq/aircraft")
async def create_aircraft(body: AircraftIn, user: dict = Depends(ADMIN_DEP)):
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
            **body.dict(), "created_at": now_iso()}
    await db.airq_aircraft.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.get("/airq/aircraft")
async def list_aircraft(kind: Optional[str] = None,
                          status: Optional[str] = None,
                          user: dict = Depends(ADMIN_DEP)):
    q = {"tenant_id": user["tenant_id"]}
    if kind: q["kind"] = kind
    if status: q["status"] = status
    rows = await db.airq_aircraft.find(q, {"_id": 0}).sort(
        "call_sign", 1).to_list(500)
    return {"aircraft": rows, "count": len(rows)}


@router.patch("/airq/aircraft/{aid}/status")
async def set_aircraft_status(aid: str, status: str,
                                  user: dict = Depends(ADMIN_DEP)):
    if status not in {"available", "in_flight", "maintenance", "grounded"}:
        raise HTTPException(400, "Invalid status")
    r = await db.airq_aircraft.update_one(
        {"id": aid, "tenant_id": user["tenant_id"]},
        {"$set": {"status": status, "status_at": now_iso()}})
    if not r.matched_count: raise HTTPException(404, "Aircraft not found")
    return {"ok": True, "status": status}


# ---- Aeromedical missions ------------------------------------------
@router.post("/airq/missions")
async def create_aero_mission(body: AeroMissionIn,
                                  user: dict = Depends(ADMIN_DEP)):
    dist_km = round(_haversine_km(body.origin_lat, body.origin_lng,
                                       body.dest_lat, body.dest_lng), 2)
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "mission_no": f"AQ-{datetime.now(timezone.utc).strftime('%y%m%d')}-"
                       f"{new_id()[:5].upper()}",
        **body.dict(),
        "distance_km": dist_km,
        "status": "requested",
        "aircraft_id": None,
        "flight_log": [],
        "history": [{"at": now_iso(), "status": "requested",
                       "by": user["id"]}],
        "created_at": now_iso(),
        "created_by": user["id"],
    }
    await db.airq_missions.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "airq.mission.create",
                 doc["id"], meta={"mission_no": doc["mission_no"],
                                    "kind": body.mission_kind,
                                    "priority": body.priority})
    doc.pop("_id", None)
    return doc


@router.get("/airq/missions")
async def list_aero_missions(status: Optional[str] = None,
                                  days: int = 30,
                                  user: dict = Depends(ADMIN_DEP)):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"tenant_id": user["tenant_id"], "created_at": {"$gte": since}}
    if status: q["status"] = status
    rows = await db.airq_missions.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(200)
    return {"missions": rows, "count": len(rows)}


@router.post("/airq/missions/{mid}/candidates")
async def aero_candidates(mid: str, limit: int = 5,
                              user: dict = Depends(ADMIN_DEP)):
    """Rank available aircraft by distance to origin pad/coords."""
    m = await db.airq_missions.find_one(
        {"id": mid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not m: raise HTTPException(404, "Mission not found")
    scored = []
    async for ac in db.airq_aircraft.find(
        {"tenant_id": user["tenant_id"], "status": "available"},
        {"_id": 0}):
        pad = None
        if ac.get("home_pad_id"):
            pad = await db.airq_pads.find_one(
                {"id": ac["home_pad_id"]}, {"_id": 0})
        d = None
        if pad:
            d = _haversine_km(pad["lat"], pad["lng"],
                                m["origin_lat"], m["origin_lng"])
        # filter by aircraft range if known
        if ac.get("range_km") and d and d > ac["range_km"]:
            continue
        scored.append({**ac, "km_to_origin": round(d, 2) if d else None,
                          "eta_min": round(d / 200 * 60, 1) if d and ac["kind"]=="helicopter" else
                                     round(d / 80 * 60, 1) if d else None})
    scored.sort(key=lambda x: (x["km_to_origin"] is None, x["km_to_origin"]))
    return {"candidates": scored[:limit]}


@router.post("/airq/missions/{mid}/dispatch")
async def dispatch_aero_mission(mid: str, body: AeroDispatchIn,
                                     user: dict = Depends(ADMIN_DEP)):
    m = await db.airq_missions.find_one(
        {"id": mid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not m: raise HTTPException(404, "Mission not found")
    if m.get("aircraft_id"):
        raise HTTPException(409, "Mission already dispatched")
    ac = await db.airq_aircraft.find_one(
        {"id": body.aircraft_id, "tenant_id": user["tenant_id"]},
        {"_id": 0})
    if not ac: raise HTTPException(404, "Aircraft not found")
    if ac.get("status") != "available":
        raise HTTPException(409, f"Aircraft is {ac.get('status')}")
    now = now_iso()
    await db.airq_missions.update_one(
        {"id": mid},
        {"$set": {"aircraft_id": body.aircraft_id,
                     "aircraft_call_sign": ac.get("call_sign"),
                     "aircraft_kind": ac.get("kind"),
                     "pilot_in_command": body.pilot_in_command,
                     "status": "dispatched",
                     "dispatched_at": now,
                     "override_reason": body.override_reason},
          "$push": {"history": {"at": now, "status": "dispatched",
                                    "by": user["id"],
                                    "aircraft_id": body.aircraft_id}}})
    await db.airq_aircraft.update_one(
        {"id": body.aircraft_id},
        {"$set": {"status": "in_flight",
                    "active_mission_id": mid,
                    "status_at": now}})
    await audit(user["tenant_id"], user["id"], "airq.dispatch",
                 mid, meta={"aircraft_id": body.aircraft_id})
    return await db.airq_missions.find_one({"id": mid}, {"_id": 0})


@router.post("/airq/missions/{mid}/log")
async def append_flight_log(mid: str, body: FlightLogIn,
                                 user: dict = Depends(ADMIN_DEP)):
    """DGCA-style flight-log entry. Kept as an append-only array on the
    mission — regulators need the full timeline preserved."""
    m = await db.airq_missions.find_one(
        {"id": mid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not m: raise HTTPException(404, "Mission not found")
    entry = {
        "at": body.at or now_iso(),
        "lat": body.lat, "lng": body.lng,
        "altitude_m": body.altitude_m,
        "event": body.event,
        "note": body.note,
        "by": user["id"],
    }
    await db.airq_missions.update_one(
        {"id": mid}, {"$push": {"flight_log": entry}})
    # Mayday auto-escalates
    if body.event == "mayday":
        await db.notifications.insert_one({
            "id": new_id(),
            "tenant_id": user["tenant_id"],
            "recipient_type": "role",
            "recipient_id": "medical_officer",
            "kind": "airq.mayday",
            "at": now_iso(),
            "title": f"MAYDAY · Mission {m.get('mission_no')}",
            "body": f"Aircraft {m.get('aircraft_call_sign')} declared mayday. "
                     f"{body.note or 'No details.'}",
            "meta": {"mission_id": mid},
        })
    return {"ok": True, "log_entries": len(m.get("flight_log", [])) + 1}


@router.post("/airq/missions/{mid}/complete")
async def complete_aero_mission(mid: str, note: Optional[str] = None,
                                     user: dict = Depends(ADMIN_DEP)):
    m = await db.airq_missions.find_one(
        {"id": mid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not m: raise HTTPException(404, "Mission not found")
    if m.get("status") == "completed":
        raise HTTPException(409, "Already completed")
    now = now_iso()
    await db.airq_missions.update_one(
        {"id": mid},
        {"$set": {"status": "completed", "completed_at": now,
                     "completion_note": note},
          "$push": {"history": {"at": now, "status": "completed",
                                    "by": user["id"]}}})
    if m.get("aircraft_id"):
        await db.airq_aircraft.update_one(
            {"id": m["aircraft_id"]},
            {"$set": {"status": "available", "status_at": now},
              "$unset": {"active_mission_id": ""}})
    return {"ok": True}


# =====================================================================
# Iter 230 · AirQ Tranche 1 — Cases · Crew · Compliance · Escalation ·
#                              Pad-approvals · Super-Admin KPIs
# =====================================================================

# ----- Cases: enriched wrapper around a mission ---------------------
class CaseUpdateIn(BaseModel):
    case_status: Optional[Literal["intake", "triaged", "in_flight",
                                        "handed_over", "closed",
                                        "cancelled"]] = None
    patient_name: Optional[str] = None
    patient_phone: Optional[str] = None
    receiving_hospital_id: Optional[str] = None
    receiving_hospital_name: Optional[str] = None
    diagnosis_summary: Optional[str] = None
    insurance_ref: Optional[str] = None
    csr_fund_ref: Optional[str] = None
    case_note: Optional[str] = None


@router.get("/airq/cases")
async def list_airq_cases(status: Optional[str] = None,
                              days: int = 30,
                              user: dict = Depends(ADMIN_DEP)):
    """Cases surface = missions decorated with case-level context.
    Uses the mission itself as the source of truth — no separate table."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"tenant_id": user["tenant_id"], "created_at": {"$gte": since}}
    if status: q["case_status"] = status
    rows = await db.airq_missions.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(500)
    return {"cases": rows, "count": len(rows)}


@router.patch("/airq/missions/{mid}/case")
async def update_case(mid: str, body: CaseUpdateIn,
                          user: dict = Depends(ADMIN_DEP)):
    m = await db.airq_missions.find_one(
        {"id": mid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not m: raise HTTPException(404, "Mission not found")
    updates = {k: v for k, v in body.dict().items() if v is not None}
    if not updates: raise HTTPException(400, "No fields to update")
    now = now_iso()
    push = None
    if body.case_status:
        push = {"at": now, "status": body.case_status,
                 "by": user["id"], "kind": "case"}
    op = {"$set": {**updates, "case_updated_at": now,
                     "case_updated_by": user["id"]}}
    if push: op["$push"] = {"history": push}
    await db.airq_missions.update_one({"id": mid}, op)
    await audit(user["tenant_id"], user["id"], "airq.case.update",
                 mid, meta=updates)
    return {"ok": True, "fields": list(updates.keys())}


# ----- Crew: derived view over office_staff -------------------------
_AVIATION_ROLES = {"pilot", "paramedic", "flight_nurse", "aviation_engineer"}


@router.get("/airq/crew")
async def list_crew(role: Optional[str] = None,
                        user: dict = Depends(ADMIN_DEP)):
    q = {"tenant_id": user["tenant_id"]}
    if role:
        if role not in _AVIATION_ROLES:
            raise HTTPException(400, "Invalid aviation role")
        q["role"] = role
    else:
        q["role"] = {"$in": list(_AVIATION_ROLES)}
    rows = await db.office_staff.find(
        q, {"_id": 0, "password_hash": 0}).sort("name", 1).to_list(500)
    return {"crew": rows, "count": len(rows),
             "roles": sorted(list(_AVIATION_ROLES))}


class CrewAssignIn(BaseModel):
    crew_ids: List[str] = Field(..., min_items=1)
    pilot_in_command: Optional[str] = None


@router.post("/airq/missions/{mid}/crew")
async def assign_crew(mid: str, body: CrewAssignIn,
                          user: dict = Depends(ADMIN_DEP)):
    m = await db.airq_missions.find_one(
        {"id": mid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not m: raise HTTPException(404, "Mission not found")
    # Verify every crew id exists and has an aviation role
    ok_ids = []
    async for s in db.office_staff.find(
        {"id": {"$in": body.crew_ids},
          "tenant_id": user["tenant_id"],
          "role": {"$in": list(_AVIATION_ROLES)}},
        {"_id": 0, "id": 1, "name": 1, "role": 1}):
        ok_ids.append(s)
    if len(ok_ids) != len(body.crew_ids):
        raise HTTPException(400, "One or more crew ids missing an aviation role")
    now = now_iso()
    await db.airq_missions.update_one(
        {"id": mid},
        {"$set": {"crew_assigned": ok_ids,
                     "pilot_in_command": body.pilot_in_command,
                     "crew_assigned_at": now},
          "$push": {"history": {"at": now, "status": "crew_assigned",
                                    "by": user["id"],
                                    "crew_ids": body.crew_ids}}})
    await audit(user["tenant_id"], user["id"], "airq.crew.assign",
                 mid, meta={"count": len(ok_ids)})
    return {"ok": True, "crew": ok_ids}


# ----- Compliance: DGCA docs, certs, route clearances --------------
class ComplianceDocIn(BaseModel):
    doc_kind: Literal["dgca_permit", "airworthiness_cert",
                        "pilot_licence", "route_clearance",
                        "insurance_cert", "atc_notam", "other"]
    subject_kind: Literal["aircraft", "pad", "crew", "mission",
                            "operator"]
    subject_id: str
    doc_url: Optional[str] = None
    doc_ref: Optional[str] = None
    issued_by: Optional[str] = None
    issued_on: Optional[str] = None
    expires_on: Optional[str] = None
    note: Optional[str] = None


@router.post("/airq/compliance/docs")
async def add_compliance_doc(body: ComplianceDocIn,
                                    user: dict = Depends(ADMIN_DEP)):
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
            **body.dict(),
            "status": "active",
            "created_at": now_iso(),
            "created_by": user["id"]}
    await db.airq_compliance_docs.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.get("/airq/compliance/docs")
async def list_compliance_docs(subject_kind: Optional[str] = None,
                                       subject_id: Optional[str] = None,
                                       doc_kind: Optional[str] = None,
                                       expiring_within_days: Optional[int] = None,
                                       user: dict = Depends(ADMIN_DEP)):
    q = {"tenant_id": user["tenant_id"], "status": "active"}
    if subject_kind: q["subject_kind"] = subject_kind
    if subject_id:   q["subject_id"] = subject_id
    if doc_kind:     q["doc_kind"] = doc_kind
    rows = await db.airq_compliance_docs.find(q, {"_id": 0}).sort(
        "expires_on", 1).to_list(500)
    if expiring_within_days is not None:
        cutoff = (datetime.now(timezone.utc)
                    + timedelta(days=expiring_within_days)
                    ).isoformat()[:10]
        rows = [r for r in rows if (r.get("expires_on") or "9999-12-31") <= cutoff]
    return {"docs": rows, "count": len(rows)}


@router.delete("/airq/compliance/docs/{did}")
async def archive_compliance_doc(did: str,
                                        user: dict = Depends(ADMIN_DEP)):
    r = await db.airq_compliance_docs.update_one(
        {"id": did, "tenant_id": user["tenant_id"]},
        {"$set": {"status": "archived", "archived_at": now_iso(),
                    "archived_by": user["id"]}})
    if not r.matched_count: raise HTTPException(404, "Doc not found")
    return {"ok": True}


# ----- Escalation engine (rules first) ------------------------------
class EscalateIn(BaseModel):
    reason: Literal["weather", "aircraft_fault", "hospital_full",
                      "atc_denied", "pilot_unavailable", "other"]
    context: Optional[dict] = None


@router.post("/airq/missions/{mid}/escalate")
async def escalate_mission(mid: str, body: EscalateIn,
                                 user: dict = Depends(ADMIN_DEP)):
    """Rules-first rerouting proposal.
    Returns: alternate available aircraft (proximity+range), alternate
    pads near destination within 50 km, and (if reason=hospital_full)
    nearest partner hospitals with beds. Idempotently records the
    escalation on the mission history."""
    m = await db.airq_missions.find_one(
        {"id": mid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not m: raise HTTPException(404, "Mission not found")

    # ---- alt aircraft (excluding current) --------------------------
    alt_ac = []
    async for ac in db.airq_aircraft.find(
        {"tenant_id": user["tenant_id"], "status": "available",
          "id": {"$ne": m.get("aircraft_id") or ""}},
        {"_id": 0}):
        d_km = None
        if ac.get("home_pad_id"):
            p = await db.airq_pads.find_one(
                {"id": ac["home_pad_id"]}, {"_id": 0})
            if p:
                d_km = round(_haversine_km(
                    p["lat"], p["lng"],
                    m["origin_lat"], m["origin_lng"]), 2)
        if ac.get("range_km") and d_km and d_km > ac["range_km"]:
            continue
        alt_ac.append({"id": ac["id"], "call_sign": ac["call_sign"],
                          "kind": ac["kind"],
                          "km_to_origin": d_km})
    alt_ac.sort(key=lambda x: (x["km_to_origin"] is None, x["km_to_origin"]))

    # ---- alt pads near dest ----------------------------------------
    alt_pads = []
    async for p in db.airq_pads.find(
        {"tenant_id": user["tenant_id"]}, {"_id": 0}):
        d = _haversine_km(m["dest_lat"], m["dest_lng"],
                             p["lat"], p["lng"])
        if d <= 50:
            alt_pads.append({"id": p["id"], "name": p["name"],
                                "kind": p["kind"], "km_to_dest": round(d, 2)})
    alt_pads.sort(key=lambda x: x["km_to_dest"])

    # ---- alt hospitals (if reason == hospital_full) ---------------
    alt_hospitals = []
    if body.reason == "hospital_full":
        async for h in db.hospitals.find(
            {"tenant_id": user["tenant_id"]}, {"_id": 0}):
            if h.get("lat") is None or h.get("lng") is None: continue
            d = _haversine_km(m["dest_lat"], m["dest_lng"],
                                 h["lat"], h["lng"])
            if d <= 60:
                alt_hospitals.append({"id": h["id"], "name": h.get("name"),
                                            "km_to_dest": round(d, 2)})
        alt_hospitals.sort(key=lambda x: x["km_to_dest"])

    escalation = {
        "id": new_id(),
        "at": now_iso(),
        "by": user["id"],
        "reason": body.reason,
        "context": body.context or {},
        "proposed": {
            "alt_aircraft": alt_ac[:5],
            "alt_pads": alt_pads[:5],
            "alt_hospitals": alt_hospitals[:5],
        },
    }
    await db.airq_missions.update_one(
        {"id": mid},
        {"$push": {"escalations": escalation,
                     "history": {"at": escalation["at"],
                                    "status": "escalated",
                                    "by": user["id"],
                                    "reason": body.reason}}})
    # Notify Ops HQ
    await db.notifications.insert_one({
        "id": new_id(), "tenant_id": user["tenant_id"],
        "recipient_type": "role", "recipient_id": "medical_officer",
        "kind": "airq.escalation",
        "at": escalation["at"],
        "title": f"Escalation · {m.get('mission_no')} · {body.reason}",
        "body": f"{len(alt_ac)} alt aircraft · {len(alt_pads)} alt pads"
                  + (f" · {len(alt_hospitals)} alt hospitals"
                       if body.reason == "hospital_full" else ""),
        "meta": {"mission_id": mid, "escalation_id": escalation["id"]},
    })
    return escalation


# ----- Pad approvals (builder-submitted → govt/ops approves) --------
class PadApprovalSubmitIn(BaseModel):
    proposed_pad: PadIn


class PadApprovalActionIn(BaseModel):
    action: Literal["approve", "reject", "request_info"]
    note: Optional[str] = None


@router.post("/airq/pad-approvals")
async def submit_pad_approval(body: PadApprovalSubmitIn,
                                    user: dict = Depends(ADMIN_DEP)):
    proposed = body.proposed_pad.dict()

    # --- Iter 232: auto-generate helipad_id + govt_id if not supplied ---
    async def _resolve_short(loc_id: Optional[str], fallback: str) -> str:
        if not loc_id:
            return fallback
        row = await db.locations.find_one(
            {"id": loc_id, "tenant_id": user["tenant_id"]},
            {"_id": 0, "name": 1})
        if not row: return fallback
        return "".join(ch for ch in (row["name"] or "").upper()
                          if ch.isalnum())[:3] or fallback
    if not proposed.get("helipad_id"):
        st = await _resolve_short(proposed.get("state_id"), "IN")
        dt = await _resolve_short(proposed.get("district_id"), "GEN")
        seq = new_id()[:5].upper()
        proposed["helipad_id"] = f"HP-{st}-{dt}-{seq}"
    if not proposed.get("govt_id"):
        proposed["govt_id"] = (
            f"GID-{datetime.now(timezone.utc).strftime('%y')}-"
            f"{new_id()[:6].upper()}")

    doc = {
        "id": new_id(),
        "approval_no": f"HPA-{datetime.now(timezone.utc).strftime('%y%m%d')}-"
                          f"{new_id()[:5].upper()}",
        "tenant_id": user["tenant_id"],
        "proposed_pad": proposed,
        "status": "submitted",
        "history": [{"at": now_iso(), "status": "submitted",
                         "by": user["id"]}],
        "submitted_at": now_iso(),
        "submitted_by": user["id"],
    }
    await db.helipad_approvals.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.get("/airq/pad-approvals")
async def list_pad_approvals(status: Optional[str] = None,
                                     user: dict = Depends(ADMIN_DEP)):
    q = {"tenant_id": user["tenant_id"]}
    if status: q["status"] = status
    rows = await db.helipad_approvals.find(q, {"_id": 0}).sort(
        "submitted_at", -1).to_list(500)
    return {"approvals": rows, "count": len(rows)}


@router.post("/airq/pad-approvals/{aid}/action")
async def act_on_pad_approval(aid: str, body: PadApprovalActionIn,
                                     user: dict = Depends(ADMIN_DEP)):
    doc = await db.helipad_approvals.find_one(
        {"id": aid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not doc: raise HTTPException(404, "Approval not found")
    if doc.get("status") in {"approved", "rejected"}:
        raise HTTPException(409, "Already finalised")
    new_status = {"approve": "approved", "reject": "rejected",
                    "request_info": "info_requested"}[body.action]
    now = now_iso()
    updates = {"status": new_status, "acted_at": now,
                 "acted_by": user["id"], "action_note": body.note}
    op = {"$set": updates,
           "$push": {"history": {"at": now, "status": new_status,
                                      "by": user["id"],
                                      "note": body.note}}}
    # If approved → materialise into airq_pads
    if body.action == "approve":
        pad_body = doc["proposed_pad"]
        pad_doc = {"id": new_id(), "tenant_id": user["tenant_id"],
                    **pad_body, "approved_via": aid,
                    "created_at": now, "created_by": user["id"]}
        await db.airq_pads.insert_one(pad_doc)
        pad_doc.pop("_id", None)
        updates["created_pad_id"] = pad_doc["id"]
        op["$set"] = updates
    await db.helipad_approvals.update_one({"id": aid}, op)
    return {"ok": True, "status": new_status}


# ----- Super-Admin AirQ KPI dashboard -------------------------------
SUPER_DEP = require_roles("superadmin", "admin")


@router.get("/airq/superadmin/kpis")
async def airq_superadmin_kpis(days: int = 30,
                                     user: dict = Depends(SUPER_DEP)):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    tenant = user["tenant_id"]

    pipe_status = [
        {"$match": {"tenant_id": tenant, "created_at": {"$gte": since}}},
        {"$group": {"_id": "$status", "n": {"$sum": 1}}},
    ]
    by_status = {r["_id"]: r["n"]
                    async for r in db.airq_missions.aggregate(pipe_status)}

    pipe_kind = [
        {"$match": {"tenant_id": tenant, "created_at": {"$gte": since}}},
        {"$group": {"_id": "$mission_kind", "n": {"$sum": 1}}},
    ]
    by_kind = {r["_id"]: r["n"]
                  async for r in db.airq_missions.aggregate(pipe_kind)}

    total = sum(by_status.values())
    completed = by_status.get("completed", 0)
    escalated = await db.airq_missions.count_documents({
        "tenant_id": tenant, "created_at": {"$gte": since},
        "escalations.0": {"$exists": True},
    })
    aircraft_total = await db.airq_aircraft.count_documents(
        {"tenant_id": tenant})
    aircraft_in_flight = await db.airq_aircraft.count_documents(
        {"tenant_id": tenant, "status": "in_flight"})
    pending_approvals = await db.helipad_approvals.count_documents(
        {"tenant_id": tenant, "status": "submitted"})

    # Compliance docs expiring within 30 days
    cutoff = (datetime.now(timezone.utc) + timedelta(days=30)
                ).isoformat()[:10]
    expiring = await db.airq_compliance_docs.count_documents({
        "tenant_id": tenant, "status": "active",
        "expires_on": {"$ne": None, "$lte": cutoff}})

    return {
        "days": days,
        "missions_total": total,
        "missions_completed": completed,
        "success_rate_pct": round(completed / total * 100, 1) if total else None,
        "missions_by_status": by_status,
        "missions_by_kind": by_kind,
        "escalated_missions": escalated,
        "aircraft_total": aircraft_total,
        "aircraft_in_flight": aircraft_in_flight,
        "pending_pad_approvals": pending_approvals,
        "compliance_docs_expiring_30d": expiring,
    }


@router.get("/airq/superadmin/heatmap")
async def airq_superadmin_heatmap(days: int = 30,
                                          user: dict = Depends(SUPER_DEP)):
    """Origin lat/lng of every mission in the window — feed to
    a Leaflet heat layer on the frontend."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    points = []
    async for m in db.airq_missions.find(
        {"tenant_id": user["tenant_id"], "created_at": {"$gte": since}},
        {"_id": 0, "origin_lat": 1, "origin_lng": 1,
          "priority": 1, "mission_kind": 1, "status": 1}):
        if m.get("origin_lat") and m.get("origin_lng"):
            weight = {"P0": 3, "P1": 2, "P2": 1}.get(m.get("priority"), 1)
            points.append({"lat": m["origin_lat"], "lng": m["origin_lng"],
                              "weight": weight,
                              "kind": m.get("mission_kind"),
                              "status": m.get("status")})
    return {"points": points, "count": len(points)}


# =====================================================================
# 2. Schemes (Karunya / KASP + Corporate)
# =====================================================================
class SchemeIn(BaseModel):
    code: str                            # e.g. "KARUNYA", "KASP", "CORP_INFOSYS"
    name: str
    kind: Literal["govt", "corporate", "insurance"]
    sponsor: Optional[str] = None        # dept name / corporate legal name
    coverage_ceiling: float = 0.0
    per_service_cap: Optional[float] = None
    eligibility_rules: Optional[dict] = None    # {min_age, bpl_only, aadhaar_req, ...}
    covered_service_codes: Optional[List[str]] = None
    active: bool = True


class CorpWalletIn(BaseModel):
    scheme_code: str
    corp_id: Optional[str] = None       # links to `service_partners` if corp is a customer
    balance: float = 0.0
    top_up_note: Optional[str] = None


class EligibilityCheckIn(BaseModel):
    customer_id: str
    scheme_code: str
    service_code: Optional[str] = None


class ClaimIn(BaseModel):
    hsr_id: str
    scheme_code: str
    customer_id: str
    amount_claimed: float
    claim_ref: Optional[str] = None     # external claim number if pre-assigned
    note: Optional[str] = None


class ClaimReconIn(BaseModel):
    amount_settled: float
    settled_ref: Optional[str] = None
    status: Literal["approved", "partial", "rejected"] = "approved"
    note: Optional[str] = None


@router.post("/schemes")
async def create_scheme(body: SchemeIn, user: dict = Depends(ADMIN_DEP)):
    if await db.schemes.find_one({"tenant_id": user["tenant_id"],
                                        "code": body.code.upper()}):
        raise HTTPException(409, "Scheme code already exists")
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
            **body.dict(), "code": body.code.upper(),
            "created_at": now_iso(), "created_by": user["id"]}
    await db.schemes.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.get("/schemes")
async def list_schemes(kind: Optional[str] = None,
                          active: Optional[bool] = None,
                          user: dict = Depends(ADMIN_DEP)):
    q = {"tenant_id": user["tenant_id"]}
    if kind: q["kind"] = kind
    if active is not None: q["active"] = active
    rows = await db.schemes.find(q, {"_id": 0}).sort("code", 1).to_list(500)
    return {"schemes": rows, "count": len(rows)}


@router.post("/schemes/{code}/wallet/top-up")
async def top_up_wallet(code: str, body: CorpWalletIn,
                             user: dict = Depends(FINANCE_DEP)):
    scheme = await db.schemes.find_one(
        {"tenant_id": user["tenant_id"], "code": code.upper()}, {"_id": 0})
    if not scheme: raise HTTPException(404, "Scheme not found")
    txn = {"id": new_id(), "tenant_id": user["tenant_id"],
            "scheme_code": code.upper(),
            "kind": "top_up", "amount": body.balance,
            "note": body.top_up_note, "corp_id": body.corp_id,
            "at": now_iso(), "by": user["id"]}
    await db.scheme_wallet_txns.insert_one(txn)
    # Materialise a running balance in `scheme_wallets` (one per scheme+corp)
    await db.scheme_wallets.update_one(
        {"tenant_id": user["tenant_id"], "scheme_code": code.upper(),
          "corp_id": body.corp_id or "__default__"},
        {"$inc": {"balance": body.balance},
          "$setOnInsert": {"id": new_id(), "created_at": now_iso()}},
        upsert=True)
    return {"ok": True, "txn_id": txn["id"]}


@router.get("/schemes/{code}/wallet")
async def get_wallet(code: str, corp_id: Optional[str] = None,
                        user: dict = Depends(ADMIN_DEP)):
    w = await db.scheme_wallets.find_one(
        {"tenant_id": user["tenant_id"], "scheme_code": code.upper(),
          "corp_id": corp_id or "__default__"}, {"_id": 0})
    return w or {"balance": 0.0, "scheme_code": code.upper(),
                    "corp_id": corp_id or "__default__"}


@router.post("/schemes/eligibility")
async def check_eligibility(body: EligibilityCheckIn,
                                  user: dict = Depends(ADMIN_DEP)):
    """Runs eligibility_rules against the customer's profile. Returns
    `eligible`, `reasons[]`, and remaining coverage (from wallet)."""
    scheme = await db.schemes.find_one(
        {"tenant_id": user["tenant_id"], "code": body.scheme_code.upper(),
          "active": True}, {"_id": 0})
    if not scheme: raise HTTPException(404, "Scheme not found or inactive")
    cust = await db.customers.find_one(
        {"id": body.customer_id}, {"_id": 0, "dob": 1, "flags": 1,
                                        "govt_ids": 1, "profile": 1,
                                        "phone": 1})
    if not cust: raise HTTPException(404, "Customer not found")

    reasons = []
    ok = True
    rules = scheme.get("eligibility_rules") or {}
    # age check
    if rules.get("min_age") and cust.get("dob"):
        try:
            dob = datetime.fromisoformat(cust["dob"].split("T")[0])
            age = (datetime.now(timezone.utc).replace(tzinfo=None) - dob).days // 365
            if age < rules["min_age"]:
                ok = False; reasons.append(f"age {age} < min {rules['min_age']}")
        except Exception:
            pass
    if rules.get("max_age") and cust.get("dob"):
        try:
            dob = datetime.fromisoformat(cust["dob"].split("T")[0])
            age = (datetime.now(timezone.utc).replace(tzinfo=None) - dob).days // 365
            if age > rules["max_age"]:
                ok = False; reasons.append(f"age {age} > max {rules['max_age']}")
        except Exception:
            pass
    if rules.get("bpl_only"):
        if not (cust.get("flags") or {}).get("bpl"):
            ok = False; reasons.append("BPL flag missing")
    if rules.get("aadhaar_req"):
        if not (cust.get("govt_ids") or {}).get("aadhaar"):
            ok = False; reasons.append("Aadhaar not on file")
    # service coverage
    if body.service_code and scheme.get("covered_service_codes"):
        if body.service_code not in scheme["covered_service_codes"]:
            ok = False
            reasons.append(f"service {body.service_code} not covered")

    # remaining wallet
    w = await db.scheme_wallets.find_one(
        {"tenant_id": user["tenant_id"],
          "scheme_code": body.scheme_code.upper(),
          "corp_id": "__default__"}, {"_id": 0}) or {}
    remaining = w.get("balance", 0.0)
    return {"eligible": ok, "reasons": reasons,
             "scheme": body.scheme_code.upper(),
             "coverage_ceiling": scheme.get("coverage_ceiling"),
             "per_service_cap": scheme.get("per_service_cap"),
             "wallet_balance": remaining}


@router.post("/schemes/claims")
async def create_claim(body: ClaimIn, user: dict = Depends(ADMIN_DEP)):
    scheme = await db.schemes.find_one(
        {"tenant_id": user["tenant_id"], "code": body.scheme_code.upper()},
        {"_id": 0})
    if not scheme: raise HTTPException(404, "Scheme not found")
    hsr = await db.health_service_requests.find_one(
        {"id": body.hsr_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not hsr: raise HTTPException(404, "HSR not found")

    # Debit the wallet if scheme is corporate
    if scheme["kind"] == "corporate":
        w = await db.scheme_wallets.find_one(
            {"tenant_id": user["tenant_id"],
              "scheme_code": body.scheme_code.upper(),
              "corp_id": "__default__"}, {"_id": 0})
        if not w or w.get("balance", 0) < body.amount_claimed:
            raise HTTPException(402, "Insufficient wallet balance")
        await db.scheme_wallets.update_one(
            {"id": w["id"]},
            {"$inc": {"balance": -body.amount_claimed}})
        await db.scheme_wallet_txns.insert_one({
            "id": new_id(), "tenant_id": user["tenant_id"],
            "scheme_code": body.scheme_code.upper(),
            "kind": "claim_debit", "amount": -body.amount_claimed,
            "hsr_id": body.hsr_id,
            "at": now_iso(), "by": user["id"]})

    claim = {
        "id": new_id(), "tenant_id": user["tenant_id"],
        "claim_no": f"CL-{datetime.now(timezone.utc).strftime('%y%m%d')}-"
                       f"{new_id()[:5].upper()}",
        "hsr_id": body.hsr_id,
        "scheme_code": body.scheme_code.upper(),
        "scheme_kind": scheme["kind"],
        "customer_id": body.customer_id,
        "amount_claimed": body.amount_claimed,
        "amount_settled": None,
        "claim_ref": body.claim_ref,
        "status": "submitted",
        "note": body.note,
        "created_at": now_iso(),
        "created_by": user["id"],
    }
    await db.scheme_claims.insert_one(claim)
    await audit(user["tenant_id"], user["id"], "scheme.claim",
                 claim["id"], meta={"scheme": body.scheme_code,
                                       "hsr": body.hsr_id,
                                       "amount": body.amount_claimed})
    claim.pop("_id", None)
    return claim


@router.get("/schemes/claims")
async def list_claims(status: Optional[str] = None,
                          scheme_code: Optional[str] = None,
                          days: int = 90,
                          user: dict = Depends(ADMIN_DEP)):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"tenant_id": user["tenant_id"], "created_at": {"$gte": since}}
    if status: q["status"] = status
    if scheme_code: q["scheme_code"] = scheme_code.upper()
    rows = await db.scheme_claims.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(500)
    return {"claims": rows, "count": len(rows)}


@router.post("/schemes/claims/{cid}/reconcile")
async def reconcile_claim(cid: str, body: ClaimReconIn,
                                user: dict = Depends(FINANCE_DEP)):
    c = await db.scheme_claims.find_one(
        {"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not c: raise HTTPException(404, "Claim not found")
    if c.get("status") in {"approved", "rejected"} and c.get("amount_settled") is not None:
        raise HTTPException(409, "Already reconciled")
    r = await db.scheme_claims.update_one(
        {"id": cid},
        {"$set": {"status": body.status,
                     "amount_settled": body.amount_settled,
                     "settled_ref": body.settled_ref,
                     "reconcile_note": body.note,
                     "reconciled_at": now_iso(),
                     "reconciled_by": user["id"]}})
    return {"ok": True, "matched": r.matched_count}


# =====================================================================
# 3. ABDM M1 / M2 uplift — Care-context + Consent artefacts + HI flow
# =====================================================================
class CareContextIn(BaseModel):
    customer_id: str
    reference: str                     # opaque care-context ref (e.g. hsr id)
    display: str                       # human-readable label
    hi_type: Literal["OPConsultation", "Prescription", "DiagnosticReport",
                       "DischargeSummary", "HealthDocumentRecord"]
    encounter_date: Optional[str] = None
    care_context_ref: Optional[str] = None    # ABDM Gateway ref after registration


class ConsentArtefactIn(BaseModel):
    customer_id: str
    requester_hip: str                 # HIP/HIU ID requesting data
    purpose: Literal["care_mgmt", "self_read", "billing", "research"]
    hi_types: List[str]
    from_date: str                     # ISO
    to_date: str                       # ISO
    expires_on: str                    # ISO
    note: Optional[str] = None


class ConsentActionIn(BaseModel):
    action: Literal["grant", "deny", "revoke"]
    reason: Optional[str] = None


class HiTransactionIn(BaseModel):
    consent_id: str
    care_context_id: str
    status: Literal["queued", "transmitted", "acknowledged", "failed"] = "queued"
    fhir_bundle_ref: Optional[str] = None
    error_code: Optional[str] = None


@router.post("/abdm/care-contexts")
async def register_care_context(body: CareContextIn,
                                     user: dict = Depends(ADMIN_DEP)):
    link = await db.abha_links.find_one(
        {"tenant_id": user["tenant_id"],
          "customer_id": body.customer_id, "status": "active"},
        {"_id": 0})
    if not link: raise HTTPException(400, "Customer has no active ABHA link")
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
            "customer_id": body.customer_id,
            "abha_id_norm": link["abha_id_norm"],
            **body.dict(), "created_at": now_iso(),
            "created_by": user["id"], "status": "registered"}
    await db.abdm_care_contexts.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.get("/abdm/care-contexts")
async def list_care_contexts(customer_id: Optional[str] = None,
                                  user: dict = Depends(ADMIN_DEP)):
    q = {"tenant_id": user["tenant_id"]}
    if customer_id: q["customer_id"] = customer_id
    rows = await db.abdm_care_contexts.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(500)
    return {"contexts": rows, "count": len(rows)}


@router.post("/abdm/consents")
async def create_consent_artefact(body: ConsentArtefactIn,
                                       user: dict = Depends(ADMIN_DEP)):
    link = await db.abha_links.find_one(
        {"tenant_id": user["tenant_id"],
          "customer_id": body.customer_id, "status": "active"},
        {"_id": 0})
    if not link: raise HTTPException(400, "Customer has no active ABHA link")
    doc = {
        "id": new_id(), "tenant_id": user["tenant_id"],
        "consent_no": f"CN-{datetime.now(timezone.utc).strftime('%y%m%d')}-"
                          f"{new_id()[:5].upper()}",
        "customer_id": body.customer_id,
        "abha_id_norm": link["abha_id_norm"],
        **body.dict(),
        "status": "requested",
        "history": [{"at": now_iso(), "status": "requested",
                        "by": user["id"]}],
        "created_at": now_iso(),
        "created_by": user["id"],
    }
    await db.abdm_consents.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.post("/abdm/consents/{cid}/action")
async def act_on_consent(cid: str, body: ConsentActionIn,
                              user: dict = Depends(ADMIN_DEP)):
    c = await db.abdm_consents.find_one(
        {"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not c: raise HTTPException(404, "Consent not found")
    new_status = {"grant": "granted", "deny": "denied",
                   "revoke": "revoked"}[body.action]
    if c.get("status") == "revoked":
        raise HTTPException(409, "Already revoked")
    if body.action == "revoke" and c.get("status") != "granted":
        raise HTTPException(409, "Only granted consents can be revoked")
    await db.abdm_consents.update_one(
        {"id": cid},
        {"$set": {"status": new_status, "acted_at": now_iso(),
                    "acted_by": user["id"], "action_reason": body.reason},
          "$push": {"history": {"at": now_iso(), "status": new_status,
                                    "by": user["id"],
                                    "reason": body.reason}}})
    return {"ok": True, "status": new_status}


@router.get("/abdm/consents")
async def list_consents(customer_id: Optional[str] = None,
                             status: Optional[str] = None,
                             user: dict = Depends(ADMIN_DEP)):
    q = {"tenant_id": user["tenant_id"]}
    if customer_id: q["customer_id"] = customer_id
    if status: q["status"] = status
    rows = await db.abdm_consents.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(500)
    return {"consents": rows, "count": len(rows)}


@router.post("/abdm/hi-transactions")
async def log_hi_transaction(body: HiTransactionIn,
                                   user: dict = Depends(ADMIN_DEP)):
    """Health-info transaction — the actual data exchange under a
    consent artefact. Kept as an append-only log for audit."""
    c = await db.abdm_consents.find_one(
        {"id": body.consent_id, "tenant_id": user["tenant_id"]},
        {"_id": 0})
    if not c: raise HTTPException(404, "Consent not found")
    if c.get("status") != "granted":
        raise HTTPException(403, "Consent is not in granted state")
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
            **body.dict(),
            "customer_id": c["customer_id"],
            "abha_id_norm": c.get("abha_id_norm"),
            "at": now_iso(),
            "by": user["id"]}
    await db.abdm_hi_transactions.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.get("/abdm/hi-transactions")
async def list_hi_transactions(consent_id: Optional[str] = None,
                                     days: int = 30,
                                     user: dict = Depends(ADMIN_DEP)):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"tenant_id": user["tenant_id"], "at": {"$gte": since}}
    if consent_id: q["consent_id"] = consent_id
    rows = await db.abdm_hi_transactions.find(q, {"_id": 0}).sort(
        "at", -1).to_list(500)
    return {"transactions": rows, "count": len(rows)}


# =====================================================================
# 4. Happiness Arm activation
# =====================================================================
class MoodEntryIn(BaseModel):
    mood: Literal["awful", "low", "okay", "good", "great"]
    energy: Optional[int] = Field(None, ge=1, le=10)
    sleep_hours: Optional[float] = None
    activities: Optional[List[str]] = None
    note: Optional[str] = None


MOOD_SCORE = {"awful": 1, "low": 2, "okay": 3, "good": 4, "great": 5}


@router.get("/happiness/services")
async def happiness_services(user: dict = Depends(ADMIN_DEP)):
    rows = await db.services_catalogue.find(
        {"tenant_id": user["tenant_id"], "arm": "happiness"},
        {"_id": 0}).sort("name", 1).to_list(500)
    return {"services": rows, "count": len(rows)}


@router.get("/happiness/partners")
async def happiness_partners(user: dict = Depends(ADMIN_DEP)):
    rows = await db.service_partners.find(
        {"tenant_id": user["tenant_id"], "arm": "happiness"},
        {"_id": 0, "password_hash": 0}).sort("name", 1).to_list(500)
    return {"partners": rows, "count": len(rows)}


@router.get("/happiness/hsr")
async def happiness_hsr(status: Optional[str] = None,
                             days: int = 30,
                             user: dict = Depends(ADMIN_DEP)):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"tenant_id": user["tenant_id"], "arm": "happiness",
          "created_at": {"$gte": since}}
    if status: q["status"] = status
    rows = await db.health_service_requests.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(500)
    return {"hsr": rows, "count": len(rows)}


@router.get("/happiness/analytics")
async def happiness_analytics(days: int = 30,
                                   user: dict = Depends(ADMIN_DEP)):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    # Mood-diary aggregate
    pipeline = [
        {"$match": {"tenant_id": user["tenant_id"],
                       "at": {"$gte": since}}},
        {"$group": {"_id": "$mood", "n": {"$sum": 1}}},
    ]
    dist = {"awful": 0, "low": 0, "okay": 0, "good": 0, "great": 0}
    total = 0; weighted = 0
    async for r in db.mood_entries.aggregate(pipeline):
        dist[r["_id"]] = r["n"]
        total += r["n"]
        weighted += r["n"] * MOOD_SCORE.get(r["_id"], 3)
    happiness_index = round(weighted / total, 2) if total else None
    # HSR count
    hsr_n = await db.health_service_requests.count_documents(
        {"tenant_id": user["tenant_id"], "arm": "happiness",
          "created_at": {"$gte": since}})
    return {
        "days": days,
        "mood_entries": total,
        "distribution": dist,
        "happiness_index": happiness_index,   # 1..5
        "happiness_hsr_count": hsr_n,
    }


@me_router.post("/happiness/mood")
async def log_mood(body: MoodEntryIn,
                        customer: dict = Depends(__import__(
                            "core", fromlist=["get_current_customer"]
                        ).get_current_customer)):
    doc = {"id": new_id(),
            "tenant_id": customer.get("tenant_id"),
            "customer_id": customer["id"],
            **body.dict(),
            "at": now_iso()}
    await db.mood_entries.insert_one(doc)
    doc.pop("_id", None)
    return doc


@me_router.get("/happiness/mood")
async def list_my_mood(days: int = 30,
                            customer: dict = Depends(__import__(
                                "core", fromlist=["get_current_customer"]
                            ).get_current_customer)):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows = await db.mood_entries.find(
        {"customer_id": customer["id"], "at": {"$gte": since}},
        {"_id": 0}).sort("at", -1).to_list(500)
    return {"entries": rows, "count": len(rows)}


# =====================================================================
# Iter 232 · AirQ Accounts + Auth + Locations (jurisdiction lookup)
# =====================================================================
import hashlib, secrets, jwt as _jwt_mod
from core import (
    JWT_ALGORITHM, ACCESS_TOKEN_MINUTES,
    _secret as _core_secret,
    hash_password, verify_password,
)

AIRQ_SUBTYPES = {"pad_operator", "aeromed_admin", "dgca", "state_aviation"}
AVIATION_REG_SUBTYPES = {"dgca", "state_aviation"}
OTP_TTL_MINUTES = 10
OTP_LENGTH = 6


def _hash_pw(pw: str) -> str:
    """Iter 233 — bcrypt via shared core helper."""
    return hash_password(pw)


def _verify_pw(pw: str, hashed: str) -> bool:
    """Verify against bcrypt hash; transparently accept legacy
    salt$sha256 hashes so existing accounts keep working.
    Returns (ok, needs_rehash) via a sentinel handled by the caller."""
    if not hashed:
        return False
    if hashed.startswith("$2"):        # bcrypt
        return verify_password(pw, hashed)
    # Legacy salt$sha256 fallback
    try:
        salt, h = hashed.split("$", 1)
    except ValueError:
        return False
    return hashlib.sha256((salt+pw).encode()).hexdigest() == h


def _is_legacy_hash(hashed: str) -> bool:
    return bool(hashed) and not hashed.startswith("$2")


def _airq_token(uid: str, subtype: str, tenant_id: str) -> str:
    payload = {
        "sub": uid, "subtype": subtype,
        "tenant_id": tenant_id, "type": "airq_account",
        "exp": datetime.now(timezone.utc)
                  + timedelta(minutes=ACCESS_TOKEN_MINUTES),
    }
    return _jwt_mod.encode(payload, _core_secret(), algorithm=JWT_ALGORITHM)


async def get_current_airq_account(authorization: str = "") -> dict:
    """Dep for AirQ-account scoped routes."""
    from fastapi import Header
    # This is a dep body, not a route — use plain header extract
    raise NotImplementedError   # replaced below


# Proper header dep
from fastapi import Header


async def _airq_account_dep(authorization: str = Header(default="")) -> dict:
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "Not authenticated")
    token = authorization[7:]
    try:
        payload = _jwt_mod.decode(token, _core_secret(),
                                    algorithms=[JWT_ALGORITHM])
    except _jwt_mod.ExpiredSignatureError:
        raise HTTPException(401, "Token expired")
    except _jwt_mod.InvalidTokenError:
        raise HTTPException(401, "Invalid token")
    if payload.get("type") != "airq_account":
        raise HTTPException(401, "Invalid token type")
    acc = await db.airq_accounts.find_one(
        {"id": payload["sub"], "is_active": {"$ne": False}},
        {"_id": 0, "password_hash": 0})
    if not acc:
        raise HTTPException(401, "Account not found or deactivated")
    return acc


# ---- Admin CRUD for accounts ---------------------------------------
class AirqAccountIn(BaseModel):
    email:        str
    password:     str = Field(..., min_length=6)
    name:         str
    subtype:      Literal["pad_operator", "aeromed_admin",
                            "dgca", "state_aviation"]
    phone:        Optional[str] = None
    pad_id:       Optional[str] = None    # for pad_operator
    aircraft_ids: Optional[List[str]] = None  # for aeromed_admin
    # Aviation regulator scope (dgca / state_aviation)
    state_ids:    Optional[List[str]] = None
    all_states:   bool = False
    require_otp:  Optional[bool] = None    # auto-True for regulator subtypes


class AirqAccountUpdateIn(BaseModel):
    name:         Optional[str] = None
    phone:        Optional[str] = None
    password:     Optional[str] = None
    is_active:    Optional[bool] = None
    pad_id:       Optional[str] = None
    aircraft_ids: Optional[List[str]] = None
    state_ids:    Optional[List[str]] = None
    all_states:   Optional[bool] = None
    require_otp:  Optional[bool] = None


@router.post("/airq/accounts")
async def create_airq_account(body: AirqAccountIn,
                                    user: dict = Depends(ADMIN_DEP)):
    email = body.email.lower().strip()
    if await db.airq_accounts.find_one(
        {"tenant_id": user["tenant_id"], "email": email}):
        raise HTTPException(409, "Account with this email exists")
    if body.subtype == "pad_operator" and not body.pad_id:
        raise HTTPException(400, "pad_operator needs pad_id")
    if body.subtype in AVIATION_REG_SUBTYPES:
        if not body.all_states and not body.state_ids:
            raise HTTPException(400,
                                  "dgca/state_aviation needs state_ids or all_states=true")
    pad = None
    if body.pad_id:
        pad = await db.airq_pads.find_one(
            {"id": body.pad_id, "tenant_id": user["tenant_id"]},
            {"_id": 0})
        if not pad: raise HTTPException(404, "pad_id not found")
    # OTP is mandatory for aviation regulators unless override is False
    require_otp = (body.require_otp
                    if body.require_otp is not None
                    else body.subtype in AVIATION_REG_SUBTYPES)
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "email": email,
        "name": body.name,
        "phone": body.phone,
        "subtype": body.subtype,
        "pad_id": body.pad_id,
        "aircraft_ids": body.aircraft_ids or [],
        "state_ids":  body.state_ids or [],
        "all_states": bool(body.all_states),
        "require_otp": bool(require_otp),
        "password_hash": _hash_pw(body.password),
        "is_active": True,
        "created_at": now_iso(),
        "created_by": user["id"],
    }
    await db.airq_accounts.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "airq.account.create",
                 doc["id"], meta={"email": email, "subtype": body.subtype})

    # Iter 233 — auto-send welcome email (best-effort, never blocks).
    email_status = "skipped"
    try:
        email_status = await _send_airq_welcome_email(
            account=doc, temp_password=body.password, pad=pad,
            tenant_id=user["tenant_id"], actor=user["id"])
    except Exception as e:   # noqa: BLE001
        logger.warning(f"airq welcome email failed: {e}")
        email_status = f"failed:{e.__class__.__name__}"

    doc.pop("_id", None); doc.pop("password_hash", None)
    doc["welcome_email"] = email_status
    return doc


async def _send_airq_welcome_email(*, account: dict, temp_password: str,
                                          pad: Optional[dict],
                                          tenant_id: str,
                                          actor: str) -> str:
    """One-tap onboarding email — pad_operator gets helipad IDs, aeromed
    admin gets a fleet link. Returns 'sent' | 'skipped:reason'."""
    from email_service import send_email
    portal_url = os.environ.get("PUBLIC_APP_URL",
                                    "https://www.rescigo.in").rstrip("/") + "/airq/login"
    if account["subtype"] == "pad_operator" and pad:
        subj = f"Rescigo AirQ · Your helipad {pad.get('name')} is live"
        body = f"""
<div style="font-family:Inter,system-ui,sans-serif;max-width:520px;margin:0 auto;padding:24px;background:#F5F3EE;color:#1F1D18;">
  <h2 style="margin:0 0 8px;font-size:22px;">Welcome to Rescigo AirQ, {account['name']}!</h2>
  <p style="color:#5C5A55;margin:0 0 16px;">Your helipad is registered and your operator account is ready. Sign in and start receiving flight coordination alerts.</p>

  <div style="background:white;border:1px solid #E5E2D9;border-radius:8px;padding:16px;margin-bottom:16px;">
    <div style="font-size:11px;text-transform:uppercase;letter-spacing:.1em;color:#8A8780;">Helipad</div>
    <div style="font-size:16px;font-weight:600;margin:2px 0 8px;">{pad.get('name')}</div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;font-size:12px;">
      <div><b>Helipad ID</b><br/><code>{pad.get('helipad_id') or '—'}</code></div>
      <div><b>Govt ID</b><br/><code>{pad.get('govt_id') or '—'}</code></div>
      <div><b>Kind</b><br/>{pad.get('kind')}</div>
      <div><b>Ownership</b><br/>{pad.get('ownership') or '—'}</div>
    </div>
  </div>

  <div style="background:white;border:1px solid #E5E2D9;border-radius:8px;padding:16px;margin-bottom:16px;">
    <div style="font-size:11px;text-transform:uppercase;letter-spacing:.1em;color:#8A8780;">Sign-in</div>
    <div style="margin:8px 0;">URL: <a href="{portal_url}">{portal_url}</a></div>
    <div style="margin:4px 0;">Email: <code>{account['email']}</code></div>
    <div style="margin:4px 0;">Temp password: <code>{temp_password}</code></div>
    <div style="font-size:11px;color:#B45309;margin-top:8px;">⚠ Reset your password after the first sign-in.</div>
  </div>

  <a href="{portal_url}" style="display:inline-block;padding:10px 20px;background:#0F766E;color:white;border-radius:6px;text-decoration:none;font-weight:500;">Sign in to AirQ portal</a>
</div>
"""
    elif account["subtype"] == "aeromed_admin":
        fleet = "full fleet" if not account.get("aircraft_ids") \
                                 else f"{len(account['aircraft_ids'])} aircraft"
        subj = "Rescigo AirQ · Aeromed admin access is live"
        body = f"""
<div style="font-family:Inter,system-ui,sans-serif;max-width:520px;margin:0 auto;padding:24px;background:#F5F3EE;color:#1F1D18;">
  <h2 style="margin:0 0 8px;font-size:22px;">Welcome, {account['name']}.</h2>
  <p style="color:#5C5A55;margin:0 0 16px;">Your aeromed admin account is ready. You have oversight of <b>{fleet}</b>.</p>
  <div style="background:white;border:1px solid #E5E2D9;border-radius:8px;padding:16px;margin-bottom:16px;">
    <div>URL: <a href="{portal_url}">{portal_url}</a></div>
    <div>Email: <code>{account['email']}</code></div>
    <div>Temp password: <code>{temp_password}</code></div>
    <div style="font-size:11px;color:#B45309;margin-top:8px;">⚠ Reset your password after the first sign-in.</div>
  </div>
  <a href="{portal_url}" style="display:inline-block;padding:10px 20px;background:#0F766E;color:white;border-radius:6px;text-decoration:none;font-weight:500;">Sign in</a>
</div>
"""
    else:
        return "skipped:unsupported_subtype"

    try:
        await send_email(
            to=account["email"], subject=subj, html=body,
            template_kind="airq_account_welcome",
            tenant_id=tenant_id,
            related_id=account["id"],
            related_kind="airq_account",
            actor=actor,
        )
        return "sent"
    except Exception as e:   # noqa: BLE001
        return f"failed:{e.__class__.__name__}"


@router.post("/airq/accounts/{aid}/resend-welcome")
async def resend_welcome(aid: str, user: dict = Depends(ADMIN_DEP)):
    """Resend welcome email with a freshly-rotated temp password.
    Handy when the original email bounces."""
    acc = await db.airq_accounts.find_one(
        {"id": aid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not acc: raise HTTPException(404, "Account not found")
    temp = secrets.token_urlsafe(9)
    await db.airq_accounts.update_one(
        {"id": aid},
        {"$set": {"password_hash": _hash_pw(temp),
                    "updated_at": now_iso(), "updated_by": user["id"]}})
    pad = None
    if acc.get("pad_id"):
        pad = await db.airq_pads.find_one(
            {"id": acc["pad_id"]}, {"_id": 0})
    status = await _send_airq_welcome_email(
        account=acc, temp_password=temp, pad=pad,
        tenant_id=user["tenant_id"], actor=user["id"])
    return {"ok": True, "email_status": status}


# ---- Iter 233 — Impersonation (superadmin only) --------------------
IMPERSONATE_DEP = require_roles("superadmin")


@router.post("/airq/accounts/{aid}/impersonate")
async def impersonate_airq_account(aid: str,
                                          user: dict = Depends(IMPERSONATE_DEP)):
    """Mint an airq_account JWT for the target account without needing
    their password. Audit-logged; token has a compressed 30-min lifetime
    and carries `impersonated_by`."""
    acc = await db.airq_accounts.find_one(
        {"id": aid, "tenant_id": user["tenant_id"]},
        {"_id": 0, "password_hash": 0})
    if not acc: raise HTTPException(404, "Account not found")
    if not acc.get("is_active", True):
        raise HTTPException(409, "Account is inactive")
    payload = {
        "sub": acc["id"], "subtype": acc["subtype"],
        "tenant_id": acc["tenant_id"], "type": "airq_account",
        "impersonated_by": user["id"],
        "impersonated_at": now_iso(),
        "exp": datetime.now(timezone.utc) + timedelta(minutes=30),
    }
    tok = _jwt_mod.encode(payload, _core_secret(), algorithm=JWT_ALGORITHM)
    await audit(user["tenant_id"], user["id"], "airq.account.impersonate",
                 acc["id"], meta={"email": acc["email"],
                                     "subtype": acc["subtype"]})
    return {
        "access_token": tok,
        "token_type": "bearer",
        "expires_in_seconds": 30 * 60,
        "subtype": acc["subtype"],
        "account": {k: acc.get(k) for k in
                      ("id", "email", "name", "subtype", "pad_id",
                        "aircraft_ids", "phone")},
    }


@router.get("/airq/accounts")
async def list_airq_accounts(subtype: Optional[str] = None,
                                    user: dict = Depends(ADMIN_DEP)):
    q = {"tenant_id": user["tenant_id"]}
    if subtype:
        if subtype not in AIRQ_SUBTYPES:
            raise HTTPException(400, "Invalid subtype")
        q["subtype"] = subtype
    rows = await db.airq_accounts.find(
        q, {"_id": 0, "password_hash": 0}).sort(
        "created_at", -1).to_list(500)
    return {"accounts": rows, "count": len(rows)}


@router.patch("/airq/accounts/{aid}")
async def update_airq_account(aid: str, body: AirqAccountUpdateIn,
                                    user: dict = Depends(ADMIN_DEP)):
    updates: dict = {k: v for k, v in body.dict().items()
                        if v is not None and k != "password"}
    if body.password:
        updates["password_hash"] = _hash_pw(body.password)
    if not updates: raise HTTPException(400, "No fields to update")
    r = await db.airq_accounts.update_one(
        {"id": aid, "tenant_id": user["tenant_id"]},
        {"$set": {**updates, "updated_at": now_iso(),
                     "updated_by": user["id"]}})
    if not r.matched_count: raise HTTPException(404, "Account not found")
    return {"ok": True, "fields": list(updates.keys())}


# ---- AirQ-account self-auth ----------------------------------------
airq_auth_router = APIRouter(prefix="/airq-auth", tags=["airq-account-auth"])


class AirqLoginIn(BaseModel):
    email: str
    password: str


@airq_auth_router.post("/login")
async def airq_account_login(body: AirqLoginIn):
    email = body.email.lower().strip()
    acc = await db.airq_accounts.find_one(
        {"email": email, "is_active": {"$ne": False}}, {"_id": 0})
    if not acc or not _verify_pw(body.password, acc.get("password_hash", "")):
        raise HTTPException(401, "Invalid email or password")
    # Transparent bcrypt migration for legacy salt$sha256 hashes.
    if _is_legacy_hash(acc.get("password_hash", "")):
        try:
            await db.airq_accounts.update_one(
                {"id": acc["id"]},
                {"$set": {"password_hash": _hash_pw(body.password),
                            "password_migrated_at": now_iso()}})
        except Exception as e:   # noqa: BLE001
            logger.warning(f"airq legacy hash migration skipped: {e}")

    # 2-step (email OTP) — auto-required for regulator subtypes.
    if acc.get("require_otp"):
        challenge_id = await _issue_airq_otp(acc)
        return {
            "requires_otp": True,
            "challenge_id": challenge_id,
            "ttl_seconds": OTP_TTL_MINUTES * 60,
            "email_masked": _mask_email(acc["email"]),
            "subtype": acc["subtype"],
        }

    token = _airq_token(acc["id"], acc["subtype"], acc["tenant_id"])
    return {
        "access_token": token,
        "token_type": "bearer",
        "subtype": acc["subtype"],
        "account": {k: acc.get(k) for k in
                      ("id", "email", "name", "subtype", "pad_id",
                        "aircraft_ids", "state_ids", "all_states",
                        "phone")},
    }


def _mask_email(e: str) -> str:
    if "@" not in e: return e
    local, domain = e.split("@", 1)
    if len(local) <= 2: return f"*@{domain}"
    return f"{local[0]}{'*'*(len(local)-2)}{local[-1]}@{domain}"


def _gen_airq_otp() -> str:
    return "".join(secrets.choice("0123456789") for _ in range(OTP_LENGTH))


async def _issue_airq_otp(acc: dict) -> str:
    """Mint an OTP challenge for an AirQ regulator account. Emails the
    code via Resend; best-effort. Returns the challenge_id."""
    challenge_id = new_id()
    otp = _gen_airq_otp()
    await db.airq_login_otps.insert_one({
        "id": challenge_id,
        "account_id": acc["id"],
        "email": acc["email"],
        "otp_hash": _hash_pw(otp),
        "expires_at": (datetime.now(timezone.utc)
                          + timedelta(minutes=OTP_TTL_MINUTES)).isoformat(),
        "attempts": 0,
        "consumed": False,
        "resend_count": 0,
        "created_at": now_iso(),
    })
    try:
        from email_service import send_email
        subj = f"Rescigo AirQ · {otp[:3]} {otp[3:]} is your sign-in code"
        body = f"""
<div style="font-family:Inter,system-ui,sans-serif;max-width:480px;margin:0 auto;padding:24px;background:#0F172A;color:#E2E8F0;border-radius:12px;">
  <h2 style="margin:0 0 8px;font-size:20px;color:#67E8F9;">AirQ · Regulator sign-in</h2>
  <p style="margin:0 0 20px;color:#94A3B8;">Hi {acc.get('name') or 'there'}, use this
  code to complete your sign-in as <b style="color:#E2E8F0;">{acc['subtype']}</b>.</p>
  <div style="font-size:32px;font-weight:700;letter-spacing:.6em;padding:16px 24px;background:rgba(103,232,249,.08);border:1px solid rgba(103,232,249,.3);border-radius:8px;text-align:center;color:#67E8F9;">
    {otp}
  </div>
  <p style="margin:20px 0 0;font-size:11px;color:#64748B;">
    Expires in {OTP_TTL_MINUTES} min · Never share this code.
  </p>
</div>
"""
        await send_email(
            to=acc["email"], subject=subj, html=body,
            template_kind="airq_login_otp",
            tenant_id=acc["tenant_id"],
            related_id=acc["id"], related_kind="airq_account",
            actor=acc["id"], actor_name=acc.get("name"),
        )
    except Exception as e:   # noqa: BLE001
        logger.warning(f"airq OTP email send failed: {e}")
    return challenge_id


class AirqVerifyOtpIn(BaseModel):
    challenge_id: str
    otp: str


@airq_auth_router.post("/login/verify-otp")
async def airq_verify_otp(body: AirqVerifyOtpIn):
    ch = await db.airq_login_otps.find_one({"id": body.challenge_id})
    if not ch: raise HTTPException(400, "Invalid or expired challenge")
    if ch.get("consumed"): raise HTTPException(400, "Challenge already used")
    exp = datetime.fromisoformat(ch["expires_at"].replace("Z", "+00:00"))
    if datetime.now(timezone.utc) > exp:
        raise HTTPException(400, "OTP expired — request a new one")
    if ch.get("attempts", 0) >= 5:
        raise HTTPException(429, "Too many attempts — request a new OTP")
    ok = _verify_pw(body.otp, ch.get("otp_hash", ""))
    await db.airq_login_otps.update_one(
        {"id": body.challenge_id},
        {"$inc": {"attempts": 1},
          "$set": {"consumed": True} if ok else {}})
    if not ok:
        raise HTTPException(401, "Wrong OTP")
    acc = await db.airq_accounts.find_one(
        {"id": ch["account_id"], "is_active": {"$ne": False}},
        {"_id": 0, "password_hash": 0})
    if not acc: raise HTTPException(401, "Account gone or inactive")
    token = _airq_token(acc["id"], acc["subtype"], acc["tenant_id"])
    return {
        "access_token": token,
        "token_type": "bearer",
        "subtype": acc["subtype"],
        "account": {k: acc.get(k) for k in
                      ("id", "email", "name", "subtype", "pad_id",
                        "aircraft_ids", "state_ids", "all_states", "phone")},
    }


class AirqResendOtpIn(BaseModel):
    challenge_id: str


@airq_auth_router.post("/login/resend-otp")
async def airq_resend_otp(body: AirqResendOtpIn):
    ch = await db.airq_login_otps.find_one({"id": body.challenge_id})
    if not ch: raise HTTPException(400, "Invalid challenge")
    if ch.get("resend_count", 0) >= 3:
        raise HTTPException(429, "Resend limit reached — start login again")
    acc = await db.airq_accounts.find_one(
        {"id": ch["account_id"], "is_active": {"$ne": False}}, {"_id": 0})
    if not acc: raise HTTPException(401, "Account gone or inactive")
    await db.airq_login_otps.update_one(
        {"id": body.challenge_id},
        {"$set": {"consumed": True},
          "$inc": {"resend_count": 1}})
    new_challenge = await _issue_airq_otp(acc)
    return {"challenge_id": new_challenge,
             "ttl_seconds": OTP_TTL_MINUTES * 60,
             "email_masked": _mask_email(acc["email"])}


@airq_auth_router.get("/me")
async def airq_account_me(acc: dict = Depends(_airq_account_dep)):
    return acc


@airq_auth_router.get("/summary")
async def airq_account_summary(acc: dict = Depends(_airq_account_dep)):
    """Scoped dashboard payload — depends on subtype."""
    tenant = acc["tenant_id"]
    if acc["subtype"] == "pad_operator":
        pad = await db.airq_pads.find_one(
            {"id": acc.get("pad_id"), "tenant_id": tenant}, {"_id": 0})
        # active missions touching this pad
        active = await db.airq_missions.find(
            {"tenant_id": tenant, "status": {"$in": ["dispatched"]},
              "$or": [{"origin_pad_id": acc.get("pad_id")},
                         {"dest_pad_id":   acc.get("pad_id")}]},
            {"_id": 0}).to_list(50)
        # pending approvals for this pad
        approvals = await db.helipad_approvals.find(
            {"tenant_id": tenant,
              "proposed_pad.helipad_id": (pad or {}).get("helipad_id")},
            {"_id": 0}).to_list(20)
        return {"subtype": "pad_operator",
                 "pad": pad, "active_missions": active,
                 "approvals": approvals}
    if acc["subtype"] == "aeromed_admin":
        ids = acc.get("aircraft_ids") or []
        aircraft = await db.airq_aircraft.find(
            {"tenant_id": tenant, "id": {"$in": ids}} if ids else
            {"tenant_id": tenant}, {"_id": 0}).to_list(200)
        # Missions where mission.aircraft_id in ids
        q = {"tenant_id": tenant}
        if ids: q["aircraft_id"] = {"$in": ids}
        missions = await db.airq_missions.find(q, {"_id": 0}).sort(
            "created_at", -1).to_list(50)
        return {"subtype": "aeromed_admin",
                 "aircraft": aircraft, "missions": missions,
                 "aircraft_count": len(aircraft),
                 "missions_count": len(missions)}
    if acc["subtype"] in AVIATION_REG_SUBTYPES:
        # Scope by state: pull pad ids in assigned states (or all-states)
        state_ids = acc.get("state_ids") or []
        all_states = bool(acc.get("all_states"))
        pad_filter: dict = {"tenant_id": tenant}
        state_names = []
        if not all_states and state_ids:
            pad_filter["state_id"] = {"$in": state_ids}
            state_names = [r["name"] async for r in db.locations.find(
                {"id": {"$in": state_ids}, "type": "state"},
                {"_id": 0, "name": 1})]
        pad_ids = [p["id"] async for p in
                     db.airq_pads.find(pad_filter, {"_id": 0, "id": 1})]
        # Clearance queue: missions touching those pads (or all)
        mq = {"tenant_id": tenant}
        if pad_ids:
            mq["$or"] = [{"origin_pad_id": {"$in": pad_ids}},
                          {"dest_pad_id":   {"$in": pad_ids}}]
        elif not all_states:
            # Regulator with 0 pads in scope — return empty
            return {"subtype": acc["subtype"], "state_names": state_names,
                     "pads_count": 0, "clearances": [], "incidents": [],
                     "pending_approvals": []}
        missions = await db.airq_missions.find(mq, {"_id": 0}).sort(
            "created_at", -1).to_list(200)
        incidents = await db.airq_incidents.find(
            {"tenant_id": tenant, "status": "open"},
            {"_id": 0}).sort("created_at", -1).to_list(50)
        approvals = await db.helipad_approvals.find(
            {"tenant_id": tenant, "status": "submitted"},
            {"_id": 0}).sort("submitted_at", -1).to_list(50)
        return {
            "subtype": acc["subtype"],
            "state_names": state_names,
            "all_states": all_states,
            "pads_count": len(pad_ids),
            "clearances": missions,
            "incidents": incidents,
            "pending_approvals": approvals,
        }
    raise HTTPException(400, "Unsupported subtype")


# ---- Iter 235 · Regulator activity feed + audit PDF export --------
@airq_auth_router.get("/activity")
async def airq_activity_feed(limit: int = 30,
                                    acc: dict = Depends(_airq_account_dep)):
    """Rolling 'who cleared what' feed for regulator peers. Reads audit
    logs of AirQ regulatory actions across the tenant. Anonymised to
    initials + action for privacy."""
    if acc["subtype"] not in AVIATION_REG_SUBTYPES:
        raise HTTPException(403, "Regulator-only feed")
    rows = await db.audit_logs.find(
        {"tenant_id": acc["tenant_id"],
          "action": {"$in": ["gov.airq.clearance", "airq.dispatch",
                                 "airq.case.update"]}},
        {"_id": 0}).sort("at", -1).to_list(min(limit, 100))
    # Attach actor initials
    actor_ids = list({r.get("actor") for r in rows if r.get("actor")})
    users = {u["id"]: u.get("name") or u.get("email") or "Officer"
                async for u in db.users.find(
                {"id": {"$in": actor_ids}},
                {"_id": 0, "id": 1, "name": 1, "email": 1})}
    def _initials(name):
        parts = (name or "?").split()
        return "".join(p[0].upper() for p in parts[:2]) or "??"
    feed = []
    for r in rows:
        n = users.get(r.get("actor"), "Officer")
        feed.append({
            "at": r.get("at"),
            "action": r.get("action"),
            "actor_initials": _initials(n),
            "subject_id": r.get("subject_id"),
            "meta": r.get("meta") or {},
        })
    return {"feed": feed, "count": len(feed)}


@airq_auth_router.get("/audit-export.pdf")
async def airq_audit_pdf_export(days: int = 30,
                                       acc: dict = Depends(_airq_account_dep)):
    """DGCA-grade audit PDF — clearance actions + incident logs for the
    regulator's scope over the last `days` days. Ends with a signature
    block stubbed with the regulator's account name + timestamp."""
    if acc["subtype"] not in AVIATION_REG_SUBTYPES:
        raise HTTPException(403, "Regulator-only export")
    since = (datetime.now(timezone.utc) - timedelta(days=days))
    since_iso = since.isoformat()

    # Fetch data in the regulator's scope
    tenant = acc["tenant_id"]
    scope_states = acc.get("state_ids") or []
    all_states   = bool(acc.get("all_states"))
    pad_filter = {"tenant_id": tenant}
    if not all_states and scope_states:
        pad_filter["state_id"] = {"$in": scope_states}
    pad_ids = [p["id"] async for p in
                 db.airq_pads.find(pad_filter, {"_id": 0, "id": 1})]
    mq = {"tenant_id": tenant, "created_at": {"$gte": since_iso}}
    if not all_states and pad_ids:
        mq["$or"] = [{"origin_pad_id": {"$in": pad_ids}},
                      {"dest_pad_id":   {"$in": pad_ids}}]
    elif not all_states:
        mq["_impossible_"] = True    # ensure empty set
    missions = await db.airq_missions.find(mq, {"_id": 0}).sort(
        "created_at", -1).to_list(500)
    incidents = await db.airq_incidents.find(
        {"tenant_id": tenant, "created_at": {"$gte": since_iso}},
        {"_id": 0}).sort("created_at", -1).to_list(500)

    # Render PDF via reportlab
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer,
                                        Table, TableStyle, PageBreak)
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib import colors
    from reportlab.lib.units import cm
    import io, hashlib
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4,
                                leftMargin=1.6*cm, rightMargin=1.6*cm,
                                topMargin=1.8*cm, bottomMargin=1.6*cm,
                                title="AirQ Audit Export")
    s = getSampleStyleSheet()
    title_s = ParagraphStyle("t", parent=s["Title"], fontSize=18,
                                  textColor=colors.HexColor("#0F172A"))
    h_s = ParagraphStyle("h", parent=s["Heading2"], fontSize=12,
                             textColor=colors.HexColor("#0F766E"))
    small_s = ParagraphStyle("sm", parent=s["Normal"], fontSize=9,
                                  textColor=colors.HexColor("#5C5A55"))
    story = []
    scope_label = ("All states (national)" if all_states
                     else ", ".join(
                         [n async for n in
                             (r["name"] async for r in db.locations.find(
                                 {"id": {"$in": scope_states}}, {"_id":0,"name":1}))])
                     or "no states")
    story += [Paragraph("Rescigo AirQ — Audit export", title_s),
                Spacer(1, 6),
                Paragraph(
                    f"Regulator: <b>{acc['name']}</b> ({acc['subtype']})<br/>"
                    f"Email: {acc['email']}<br/>"
                    f"Scope: {scope_label}<br/>"
                    f"Window: last {days} days (since {since_iso[:10]})<br/>"
                    f"Generated: {now_iso()}", small_s),
                Spacer(1, 14)]

    # Clearance actions table
    story.append(Paragraph(f"Clearance actions ({len(missions)})", h_s))
    story.append(Spacer(1, 6))
    rows = [["Mission", "Kind", "Aircraft", "Status", "Cleared at", "Ref"]]
    for m in missions[:200]:
        rows.append([
            m.get("mission_no", "-"),
            m.get("mission_kind", "-"),
            m.get("aircraft_call_sign", "-"),
            m.get("clearance_status") or m.get("status", "-"),
            (m.get("clearance_at") or "")[:16],
            m.get("clearance_ref", "-"),
        ])
    if len(rows) > 1:
        tbl = Table(rows, repeatRows=1, colWidths=[3.2*cm]*6)
        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#0F172A")),
            ("TEXTCOLOR",  (0,0), (-1,0), colors.white),
            ("FONTSIZE",   (0,0), (-1,-1), 8),
            ("GRID",       (0,0), (-1,-1), 0.25, colors.HexColor("#E5E2D9")),
            ("BOTTOMPADDING", (0,0), (-1,-1), 4),
        ]))
        story.append(tbl)
    else:
        story.append(Paragraph("No clearance actions in window.", small_s))

    story += [Spacer(1, 18),
                Paragraph(f"Incident logs ({len(incidents)})", h_s),
                Spacer(1, 6)]
    inc_rows = [["Incident", "Severity", "At", "Status", "Summary"]]
    for i in incidents[:200]:
        inc_rows.append([
            i.get("incident_no", "-"),
            i.get("severity", "-"),
            (i.get("at") or "")[:16],
            i.get("status", "-"),
            (i.get("summary") or "")[:60],
        ])
    if len(inc_rows) > 1:
        it = Table(inc_rows, repeatRows=1,
                     colWidths=[2.8*cm, 2*cm, 2.6*cm, 2*cm, 9.6*cm])
        it.setStyle(TableStyle([
            ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#B91C1C")),
            ("TEXTCOLOR",  (0,0), (-1,0), colors.white),
            ("FONTSIZE",   (0,0), (-1,-1), 8),
            ("GRID",       (0,0), (-1,-1), 0.25, colors.HexColor("#E5E2D9")),
        ]))
        story.append(it)
    else:
        story.append(Paragraph("No incidents in window.", small_s))

    # Signature block (stubbed digital signature)
    sig_payload = f"{acc['id']}|{now_iso()}|{len(missions)}|{len(incidents)}"
    sig_hash = hashlib.sha256(sig_payload.encode()).hexdigest()[:32].upper()
    story += [Spacer(1, 24),
                Paragraph("— Digital signature (stub) —", h_s),
                Spacer(1, 6),
                Paragraph(
                    f"Signed by: <b>{acc['name']}</b> · {acc['subtype']}<br/>"
                    f"Signed at: {now_iso()}<br/>"
                    f"SHA-256: <font face='Courier'>{sig_hash}</font><br/>"
                    f"This stub will be replaced with a real X.509 signature "
                    f"once DGCA issues certificates to Rescigo regulators.",
                    small_s)]

    doc.build(story)
    buf.seek(0)
    from fastapi.responses import Response
    filename = f"airq-audit-{acc['subtype']}-{datetime.now(timezone.utc).strftime('%Y%m%d')}.pdf"
    await audit(acc["tenant_id"], acc["id"], "airq.audit_export",
                 acc["id"], meta={"days": days,
                                     "missions": len(missions),
                                     "incidents": len(incidents),
                                     "sig_hash": sig_hash})
    return Response(content=buf.getvalue(),
                     media_type="application/pdf",
                     headers={"Content-Disposition":
                                f'attachment; filename="{filename}"'})


# =====================================================================
# Iter 236 · Pad-operator self-service portal
# (Profile · Settings · Pad on/off · Dispatches · Staff · Revenue)
# =====================================================================
LANDING_FEE_INR = 500   # matches the builder ledger rate


async def _require_pad_operator(acc: dict) -> dict:
    """Guard + fetch the pad this operator owns."""
    if acc["subtype"] != "pad_operator":
        raise HTTPException(403, "Pad-operator only")
    if not acc.get("pad_id"):
        raise HTTPException(400, "No pad assigned to account")
    pad = await db.airq_pads.find_one(
        {"id": acc["pad_id"], "tenant_id": acc["tenant_id"]}, {"_id": 0})
    if not pad:
        raise HTTPException(404, "Assigned pad not found")
    return pad


# ---- Profile (name/phone/contact/address) --------------------------
class PadProfileIn(BaseModel):
    name: Optional[str] = None            # account holder name
    phone: Optional[str] = None
    contact_phone: Optional[str] = None   # phone printed on the pad
    address: Optional[str] = None


@airq_auth_router.get("/pad/profile")
async def pad_profile_get(acc: dict = Depends(_airq_account_dep)):
    pad = await _require_pad_operator(acc)
    return {"account": {k: acc.get(k) for k in
                          ("id", "name", "email", "phone", "subtype")},
             "pad": pad}


@airq_auth_router.patch("/pad/profile")
async def pad_profile_update(body: PadProfileIn,
                                    acc: dict = Depends(_airq_account_dep)):
    pad = await _require_pad_operator(acc)
    acc_updates: dict = {}
    pad_updates: dict = {}
    if body.name is not None:  acc_updates["name"] = body.name
    if body.phone is not None: acc_updates["phone"] = body.phone
    if body.contact_phone is not None: pad_updates["contact_phone"] = body.contact_phone
    if body.address       is not None: pad_updates["address"]       = body.address
    if not acc_updates and not pad_updates:
        raise HTTPException(400, "No fields to update")
    now = now_iso()
    if acc_updates:
        await db.airq_accounts.update_one(
            {"id": acc["id"]},
            {"$set": {**acc_updates, "updated_at": now,
                        "updated_by": acc["id"]}})
    if pad_updates:
        await db.airq_pads.update_one(
            {"id": pad["id"]},
            {"$set": {**pad_updates, "updated_at": now,
                        "updated_by": acc["id"]}})
    await audit(acc["tenant_id"], acc["id"], "airq.pad_operator.profile.update",
                 acc["id"], meta={"acc": list(acc_updates.keys()),
                                     "pad": list(pad_updates.keys())})
    return {"ok": True,
             "account_fields": list(acc_updates.keys()),
             "pad_fields": list(pad_updates.keys())}


# ---- Settings (notif prefs + password change) ----------------------
class PadSettingsIn(BaseModel):
    notify_dispatch_email: Optional[bool] = None
    notify_dispatch_sms:   Optional[bool] = None
    notify_maintenance_email: Optional[bool] = None
    current_password: Optional[str] = None
    new_password:     Optional[str] = None


@airq_auth_router.get("/pad/settings")
async def pad_settings_get(acc: dict = Depends(_airq_account_dep)):
    await _require_pad_operator(acc)
    prefs = acc.get("notify_prefs") or {
        "notify_dispatch_email": True,
        "notify_dispatch_sms": False,
        "notify_maintenance_email": True,
    }
    return {"prefs": prefs}


@airq_auth_router.patch("/pad/settings")
async def pad_settings_update(body: PadSettingsIn,
                                     acc: dict = Depends(_airq_account_dep)):
    await _require_pad_operator(acc)
    updates: dict = {}
    prefs = acc.get("notify_prefs") or {}
    for k in ("notify_dispatch_email", "notify_dispatch_sms",
              "notify_maintenance_email"):
        v = getattr(body, k)
        if v is not None: prefs[k] = bool(v)
    if any(getattr(body, k) is not None for k in prefs.keys()):
        updates["notify_prefs"] = prefs
    if body.new_password:
        if len(body.new_password) < 6:
            raise HTTPException(400, "New password must be 6+ chars")
        # Fetch full account to verify current password
        full = await db.airq_accounts.find_one({"id": acc["id"]})
        if not full or not _verify_pw(body.current_password or "",
                                            full.get("password_hash", "")):
            raise HTTPException(401, "Current password is wrong")
        updates["password_hash"] = _hash_pw(body.new_password)
        updates["password_migrated_at"] = now_iso()
    if not updates: raise HTTPException(400, "No fields to update")
    await db.airq_accounts.update_one(
        {"id": acc["id"]},
        {"$set": {**updates, "updated_at": now_iso(),
                    "updated_by": acc["id"]}})
    await audit(acc["tenant_id"], acc["id"], "airq.pad_operator.settings.update",
                 acc["id"],
                 meta={"password_changed": "password_hash" in updates,
                          "prefs_changed": "notify_prefs" in updates})
    return {"ok": True,
             "prefs": prefs,
             "password_changed": "password_hash" in updates}


# ---- Pad On/Off with reason + off-till date ------------------------
class PadStatusIn(BaseModel):
    status: Literal["on", "off"]
    off_reason: Optional[str] = None
    off_until:  Optional[str] = None    # ISO date (YYYY-MM-DD)


@airq_auth_router.get("/pad/status")
async def pad_status_get(acc: dict = Depends(_airq_account_dep)):
    pad = await _require_pad_operator(acc)
    return {
        "status": pad.get("operational_status") or "on",
        "off_reason": pad.get("off_reason"),
        "off_until":  pad.get("off_until"),
        "off_at":     pad.get("off_at"),
        "history":    (pad.get("status_history") or [])[-20:],
    }


@airq_auth_router.patch("/pad/status")
async def pad_status_set(body: PadStatusIn,
                                acc: dict = Depends(_airq_account_dep)):
    pad = await _require_pad_operator(acc)
    now = now_iso()
    ev = {"at": now, "by": acc["id"], "status": body.status,
           "off_reason": body.off_reason, "off_until": body.off_until}
    if body.status == "off":
        if not body.off_reason:
            raise HTTPException(400, "off_reason is required when going off")
        set_op = {"operational_status": "off",
                     "off_reason": body.off_reason,
                     "off_until": body.off_until,
                     "off_at": now}
    else:  # on
        set_op = {"operational_status": "on",
                     "off_reason": None, "off_until": None, "off_at": None,
                     "back_on_at": now}
    await db.airq_pads.update_one(
        {"id": pad["id"]},
        {"$set": set_op, "$push": {"status_history": ev}})
    await audit(acc["tenant_id"], acc["id"], "airq.pad_operator.status",
                 pad["id"], meta={"status": body.status,
                                     "off_reason": body.off_reason,
                                     "off_until": body.off_until})
    return {"ok": True, **set_op}


# ---- Incoming dispatches (rich detail) -----------------------------
@airq_auth_router.get("/pad/dispatches")
async def pad_dispatches(days: int = 30,
                                acc: dict = Depends(_airq_account_dep)):
    pad = await _require_pad_operator(acc)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"tenant_id": acc["tenant_id"],
          "$or": [{"origin_pad_id": pad["id"]},
                    {"dest_pad_id":   pad["id"]}],
          "created_at": {"$gte": since}}
    rows = await db.airq_missions.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(200)
    # Enrich with aircraft (kind/model) since flights carry only the call sign
    ac_ids = list({m.get("aircraft_id") for m in rows if m.get("aircraft_id")})
    ac_map: dict = {}
    if ac_ids:
        async for a in db.airq_aircraft.find(
            {"id": {"$in": ac_ids}, "tenant_id": acc["tenant_id"]},
            {"_id": 0, "id": 1, "call_sign": 1, "kind": 1,
              "make_model": 1, "model": 1, "category": 1,
              "ambulance_type": 1}):
            ac_map[a["id"]] = a
    dispatches = []
    for m in rows:
        direction = "arrival" if m.get("dest_pad_id") == pad["id"] \
                                else "departure"
        payload_kind = ("passenger"
                          if m.get("mission_kind") in
                             ("patient_evac", "specialist_shuttle")
                          else "cargo")
        dispatches.append({
            "id":          m.get("id"),
            "mission_no":  m.get("mission_no"),
            "mission_kind": m.get("mission_kind"),
            "direction":   direction,       # arrival | departure
            "payload_kind": payload_kind,
            "priority":    m.get("priority"),
            "status":      m.get("status"),
            "case_status": m.get("case_status"),
            "clearance_status": m.get("clearance_status"),
            "eta":         m.get("dispatched_at") or m.get("created_at"),
            "aircraft":    ac_map.get(m.get("aircraft_id") or "", {}),
            "aircraft_call_sign": m.get("aircraft_call_sign"),
            "patient":     {
                "name":  m.get("patient_name"),
                "phone": m.get("patient_phone"),
                "diagnosis": m.get("diagnosis_summary"),
                "receiving_hospital": m.get("receiving_hospital_name"),
            } if payload_kind == "passenger" else None,
            "item":        {
                "kind":    m.get("mission_kind"),
                "notes":   m.get("notes"),
            } if payload_kind == "cargo" else None,
            "origin": {"lat": m.get("origin_lat"),
                          "lng": m.get("origin_lng")},
            "dest":   {"lat": m.get("dest_lat"),
                          "lng": m.get("dest_lng")},
            "created_at":  m.get("created_at"),
            "completed_at": m.get("completed_at"),
        })
    return {"dispatches": dispatches, "count": len(dispatches),
             "pad": {"id": pad["id"], "name": pad.get("name"),
                       "helipad_id": pad.get("helipad_id")}}


# ---- Staff & Managers under this pad -------------------------------
class PadStaffIn(BaseModel):
    name:  str
    email: str
    password: str = Field(..., min_length=6)
    phone: Optional[str] = None
    role:  Literal["manager", "staff"] = "staff"


class PadStaffUpdateIn(BaseModel):
    name:     Optional[str] = None
    phone:    Optional[str] = None
    role:     Optional[Literal["manager", "staff"]] = None
    is_active: Optional[bool] = None
    password: Optional[str] = None


@airq_auth_router.get("/pad/staff")
async def pad_staff_list(acc: dict = Depends(_airq_account_dep)):
    pad = await _require_pad_operator(acc)
    rows = await db.airq_pad_staff.find(
        {"tenant_id": acc["tenant_id"], "pad_id": pad["id"]},
        {"_id": 0, "password_hash": 0}).sort("created_at", -1).to_list(200)
    return {"staff": rows, "count": len(rows)}


@airq_auth_router.post("/pad/staff")
async def pad_staff_create(body: PadStaffIn,
                                  acc: dict = Depends(_airq_account_dep)):
    pad = await _require_pad_operator(acc)
    email = body.email.lower().strip()
    if await db.airq_pad_staff.find_one(
        {"tenant_id": acc["tenant_id"], "email": email}):
        raise HTTPException(409, "Staff with this email already exists")
    doc = {
        "id": new_id(),
        "tenant_id": acc["tenant_id"],
        "pad_id": pad["id"],
        "parent_account_id": acc["id"],
        "name": body.name, "email": email, "phone": body.phone,
        "role": body.role,
        "password_hash": _hash_pw(body.password),
        "is_active": True,
        "created_at": now_iso(),
        "created_by": acc["id"],
    }
    await db.airq_pad_staff.insert_one(doc)
    await audit(acc["tenant_id"], acc["id"], "airq.pad_operator.staff.create",
                 doc["id"], meta={"email": email, "role": body.role})
    doc.pop("_id", None); doc.pop("password_hash", None)
    return doc


@airq_auth_router.patch("/pad/staff/{sid}")
async def pad_staff_update(sid: str, body: PadStaffUpdateIn,
                                  acc: dict = Depends(_airq_account_dep)):
    pad = await _require_pad_operator(acc)
    updates: dict = {k: v for k, v in body.dict().items()
                      if v is not None and k != "password"}
    if body.password:
        if len(body.password) < 6:
            raise HTTPException(400, "Password must be 6+ chars")
        updates["password_hash"] = _hash_pw(body.password)
    if not updates: raise HTTPException(400, "No fields to update")
    r = await db.airq_pad_staff.update_one(
        {"id": sid, "tenant_id": acc["tenant_id"], "pad_id": pad["id"]},
        {"$set": {**updates, "updated_at": now_iso(),
                    "updated_by": acc["id"]}})
    if not r.matched_count: raise HTTPException(404, "Staff not found")
    await audit(acc["tenant_id"], acc["id"], "airq.pad_operator.staff.update",
                 sid, meta={"fields": list(updates.keys())})
    return {"ok": True, "fields": list(updates.keys())}


@airq_auth_router.delete("/pad/staff/{sid}")
async def pad_staff_delete(sid: str,
                                  acc: dict = Depends(_airq_account_dep)):
    pad = await _require_pad_operator(acc)
    r = await db.airq_pad_staff.delete_one(
        {"id": sid, "tenant_id": acc["tenant_id"], "pad_id": pad["id"]})
    if not r.deleted_count: raise HTTPException(404, "Staff not found")
    await audit(acc["tenant_id"], acc["id"], "airq.pad_operator.staff.delete",
                 sid)
    return {"ok": True}


# ---- Revenue (₹500 per landing at this pad) ------------------------
@airq_auth_router.get("/pad/revenue")
async def pad_revenue(days: int = 30,
                             acc: dict = Depends(_airq_account_dep)):
    pad = await _require_pad_operator(acc)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    # A landing = a mission that terminates at (or completes at) this pad.
    q = {"tenant_id": acc["tenant_id"],
          "dest_pad_id": pad["id"],
          "created_at": {"$gte": since}}
    completed = 0
    inflight  = 0
    by_kind: dict = {}
    landings: list = []
    async for m in db.airq_missions.find(q, {"_id": 0}):
        kind = m.get("mission_kind") or "unknown"
        by_kind[kind] = by_kind.get(kind, 0) + 1
        if m.get("status") == "completed":
            completed += 1
        else:
            inflight += 1
        landings.append({
            "mission_no":  m.get("mission_no"),
            "mission_kind": kind,
            "status":      m.get("status"),
            "created_at":  m.get("created_at"),
            "completed_at": m.get("completed_at"),
            "amount_inr":  (LANDING_FEE_INR
                              if m.get("status") == "completed" else 0),
        })
    revenue = completed * LANDING_FEE_INR
    projected = (completed + inflight) * LANDING_FEE_INR
    return {
        "days": days,
        "landing_fee_inr": LANDING_FEE_INR,
        "completed_landings": completed,
        "inflight_landings":  inflight,
        "revenue_inr":        revenue,
        "projected_inr":      projected,
        "by_kind":            by_kind,
        "landings":           landings[:100],
        "pad": {"id": pad["id"], "name": pad.get("name"),
                  "helipad_id": pad.get("helipad_id")},
    }


# ---- Locations lookup (state/district/lsgd/ward) -------------------
@router.get("/airq/locations")
async def airq_locations(type: Literal["state", "district", "lsgd", "ward"],
                              parent_id: Optional[str] = None,
                              q: Optional[str] = None,
                              user: dict = Depends(ADMIN_DEP)):
    """Reads the shared /locations tree already used by customer_routes.
    Enables the admin Pad Approval modal to render dependent dropdowns."""
    filt = {"tenant_id": user["tenant_id"], "type": type}
    if parent_id: filt["parent_id"] = parent_id
    if q: filt["name"] = {"$regex": re.escape(q), "$options": "i"}
    rows = await db.locations.find(
        filt, {"_id": 0, "id": 1, "name": 1, "parent_id": 1}).sort(
        "name", 1).to_list(500)
    return {"locations": rows, "count": len(rows)}


# =====================================================================
# Seed + backfill
# =====================================================================
async def seed_and_backfill() -> None:
    try:
        await db.airq_pads.create_index([("tenant_id", 1), ("kind", 1)])
        await db.airq_aircraft.create_index(
            [("tenant_id", 1), ("call_sign", 1)], unique=True)
        await db.airq_missions.create_index(
            [("tenant_id", 1), ("created_at", -1)])
        await db.airq_compliance_docs.create_index(
            [("tenant_id", 1), ("subject_kind", 1), ("subject_id", 1)])
        await db.airq_compliance_docs.create_index(
            [("tenant_id", 1), ("expires_on", 1)])
        await db.helipad_approvals.create_index(
            [("tenant_id", 1), ("status", 1)])
        await db.airq_accounts.create_index(
            [("tenant_id", 1), ("email", 1)], unique=True)
        await db.airq_login_otps.create_index(
            [("id", 1)], unique=True)
        await db.airq_login_otps.create_index(
            [("account_id", 1), ("created_at", -1)])
        await db.airq_pad_staff.create_index(
            [("tenant_id", 1), ("email", 1)], unique=True)
        await db.airq_pad_staff.create_index(
            [("tenant_id", 1), ("pad_id", 1)])
        await db.schemes.create_index(
            [("tenant_id", 1), ("code", 1)], unique=True)
        await db.scheme_wallets.create_index(
            [("tenant_id", 1), ("scheme_code", 1), ("corp_id", 1)],
            unique=True)
        await db.scheme_claims.create_index(
            [("tenant_id", 1), ("created_at", -1)])
        await db.abdm_care_contexts.create_index(
            [("tenant_id", 1), ("customer_id", 1)])
        await db.abdm_consents.create_index(
            [("tenant_id", 1), ("customer_id", 1)])
        await db.abdm_hi_transactions.create_index(
            [("tenant_id", 1), ("at", -1)])
        await db.mood_entries.create_index(
            [("customer_id", 1), ("at", -1)])
    except Exception as e:
        logger.warning(f"wave4 index setup skipped: {e}")

    # Seed default schemes if missing
    try:
        existing = await db.schemes.count_documents(
            {"tenant_id": "tenant_rescigo_default"})
        if existing == 0:
            defaults = [
                {"code": "KARUNYA", "name": "Karunya Benevolent Fund",
                  "kind": "govt", "sponsor": "Govt of Kerala",
                  "coverage_ceiling": 300000, "per_service_cap": 50000,
                  "eligibility_rules": {"bpl_only": True,
                                             "aadhaar_req": True},
                  "active": True},
                {"code": "KASP", "name": "Karunya Arogya Suraksha Padhathi",
                  "kind": "govt", "sponsor": "Govt of Kerala",
                  "coverage_ceiling": 500000,
                  "eligibility_rules": {"aadhaar_req": True},
                  "active": True},
            ]
            for s in defaults:
                await db.schemes.insert_one({
                    "id": new_id(), "tenant_id": "tenant_rescigo_default",
                    **s, "created_at": now_iso(),
                    "created_by": "system"})
    except Exception as e:
        logger.warning(f"wave4 scheme seed skipped: {e}")
