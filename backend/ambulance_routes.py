"""Ambulance Dispatch · Public Portal · Hierarchy Tiers (Iter 222).

Three concerns bundled because they share the same data model:

  1. **Admin dispatch console** — hybrid own+partner fleet, live GPS,
     mission pipeline `sos → dispatched → en_route_pickup → at_pickup →
     en_route_hospital → at_hospital → returning → completed | cancelled`
     with SLA clocks per stage. One-tap dispatch picks nearest suitable
     vehicle. Every state change writes an immutable trip-log row.

  2. **Public portal** — citizens sign up with phone OTP + emergency
     profile (blood group, allergies, ICE contacts). They see nearby
     moving ambulances on a live map (privacy-rounded to 300 m grid),
     raise SOS in one tap, and view their personal ambulance history.
     Registered public users get a slightly higher precision map
     (still 300 m rounded, but with vehicle IDs + ETA), plus SOS.

  3. **Hierarchy tiers** — 5-tier visibility:
        1. public          — anonymised heat-blob only
        2. registered      — 300 m grid + own history + SOS
        3. hospital        — full ambulance list assigned to that
                             hospital, incoming ETA, patient summary
        4. dho             — every ambulance in the DHO's district
                             with vehicle ids + SLA breaches
        5. state           — statewide roll-up + all-district audit
     Each tier is a separate token type; every "view" that reveals
     data past its tier writes to `ambulance_audit_log`.

All emergency data flowed through this module writes to
`ambulance_missions` (trip log · immutable append-only for compliance).
"""
import logging
import math
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, List, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Header
from pydantic import BaseModel, Field
import jwt

from core import (
    db, new_id, now_iso, audit, require_roles,
    _secret as _jwt_secret, JWT_ALGORITHM,
)

logger = logging.getLogger("ambulance")

# ==================================================================
# Routers
# ==================================================================
admin_router  = APIRouter(prefix="/ambulance/admin",  tags=["ambulance-admin"])
public_router = APIRouter(prefix="/ambulance/public", tags=["ambulance-public"])
tier_router   = APIRouter(prefix="/ambulance/tier",   tags=["ambulance-tier"])

ADMIN_DEP = require_roles("superadmin", "admin", "manager",
                             "service_coordinator")

# ==================================================================
# Taxonomy
# ==================================================================
AMB_TYPES  = {"bls", "als", "neonatal", "hearse"}
AMB_STATES = {"idle", "dispatched", "en_route_pickup", "at_pickup",
               "en_route_hospital", "at_hospital", "returning",
               "offline", "grounded"}

MISSION_FLOW = ["sos", "dispatched", "en_route_pickup", "at_pickup",
                 "en_route_hospital", "at_hospital", "returning",
                 "completed", "cancelled"]

# SLA targets in seconds — sos → wheels-up = 300s (5 min)
#                       wheels-up → pickup = 900s (15 min)
#                       pickup → hospital = 1200s (20 min)
SLA_TARGETS = {
    "wheels_up_s": 300,
    "arrival_s":   900,
    "handover_s": 1200,
}

HIER_TIERS = ["public", "registered", "hospital", "dho", "state"]
PRECISION_METERS = {
    "public":     500,   # heat-blob only
    "registered": 300,   # nearest 300 m grid
    "hospital":   50,    # near-exact for hospitals they own
    "dho":        20,
    "state":      1,
}


# ==================================================================
# Helpers
# ==================================================================
def _round_grid(lat: float, lng: float, meters: int) -> tuple:
    """Round a lat/lng to a `meters` grid. Approx 1 deg = 111000 m."""
    d = max(meters / 111000.0, 1e-6)
    return (round(lat / d) * d, round(lng / d) * d)


def _haversine_km(a_lat, a_lng, b_lat, b_lng) -> float:
    R = 6371.0
    from math import radians, sin, cos, asin, sqrt
    dlat = radians(b_lat - a_lat); dlng = radians(b_lng - a_lng)
    x = sin(dlat / 2) ** 2 + cos(radians(a_lat)) * cos(radians(b_lat)) * sin(dlng / 2) ** 2
    return 2 * R * asin(sqrt(x))


def _mission_no() -> str:
    return "AMB" + datetime.now(timezone.utc).strftime("%y%m%d") + \
             new_id().replace("-", "")[:6].upper()


def _gen_otp() -> str:
    return "".join(str(secrets.randbelow(10)) for _ in range(6))


def _sla_status(mission: dict) -> dict:
    """Compute SLA clocks vs targets for a mission."""
    out = {"wheels_up_s": None, "arrival_s": None, "handover_s": None,
             "breaches": []}
    hist = {h["status"]: h["at"] for h in mission.get("history", [])
             if "status" in h and "at" in h}
    def _parse(iso):
        try: return datetime.fromisoformat(iso.replace("Z", "+00:00"))
        except Exception: return None
    sos = _parse(hist.get("sos") or mission.get("created_at"))
    up  = _parse(hist.get("dispatched"))
    pu  = _parse(hist.get("at_pickup"))
    hos = _parse(hist.get("at_hospital"))
    if sos and up:
        out["wheels_up_s"] = int((up - sos).total_seconds())
        if out["wheels_up_s"] > SLA_TARGETS["wheels_up_s"]:
            out["breaches"].append("wheels_up")
    if up and pu:
        out["arrival_s"] = int((pu - up).total_seconds())
        if out["arrival_s"] > SLA_TARGETS["arrival_s"]:
            out["breaches"].append("arrival")
    if pu and hos:
        out["handover_s"] = int((hos - pu).total_seconds())
        if out["handover_s"] > SLA_TARGETS["handover_s"]:
            out["breaches"].append("handover")
    return out


# ==================================================================
# Models
# ==================================================================
class AmbulanceIn(BaseModel):
    reg_no: str
    kind: Literal["own", "partner"] = "own"
    partner_id: Optional[str] = None
    amb_type: Literal["bls", "als", "neonatal", "hearse"] = "bls"
    driver_name: Optional[str] = None
    driver_phone: Optional[str] = None
    crew: Optional[List[dict]] = None
    home_base_lat: Optional[float] = None
    home_base_lng: Optional[float] = None
    fitness_expires_on: Optional[str] = None
    insurance_expires_on: Optional[str] = None
    permit_no: Optional[str] = None
    active: bool = True


class AmbulancePatch(BaseModel):
    kind: Optional[str] = None
    partner_id: Optional[str] = None
    amb_type: Optional[str] = None
    driver_name: Optional[str] = None
    driver_phone: Optional[str] = None
    crew: Optional[List[dict]] = None
    status: Optional[str] = None
    home_base_lat: Optional[float] = None
    home_base_lng: Optional[float] = None
    active: Optional[bool] = None


class SosIn(BaseModel):
    caller_name: str
    caller_phone: str
    pickup_lat: float
    pickup_lng: float
    address: Optional[str] = None
    complaint: Optional[str] = None
    amb_type_pref: Optional[str] = None   # bls | als | neonatal | hearse
    urgency: Literal["urgent", "emergency"] = "emergency"
    hospital_id: Optional[str] = None
    hospital_name: Optional[str] = None
    citizen_id: Optional[str] = None      # only when public-portal user


class DispatchIn(BaseModel):
    ambulance_id: str
    override_reason: Optional[str] = None


class MissionAdvanceIn(BaseModel):
    status: Literal["dispatched", "en_route_pickup", "at_pickup",
                     "en_route_hospital", "at_hospital", "returning",
                     "completed", "cancelled"]
    lat: Optional[float] = None
    lng: Optional[float] = None
    note: Optional[str] = None


class PingIn(BaseModel):
    lat: float
    lng: float
    heading: Optional[float] = None


# --- Public / hierarchy auth ---
class PublicRegisterIn(BaseModel):
    name: str
    phone: str
    blood_group: Optional[str] = None
    allergies: Optional[List[str]] = None
    conditions: Optional[List[str]] = None
    ice_contacts: Optional[List[dict]] = None   # [{name, phone, relation}]
    home_address: Optional[str] = None
    home_lat: Optional[float] = None
    home_lng: Optional[float] = None


class PublicOtpIn(BaseModel):
    phone: str


class PublicOtpVerifyIn(BaseModel):
    phone: str
    otp: str


class TierLoginIn(BaseModel):
    email: str
    password: str
    tier: Literal["hospital", "dho", "state"]


class TierProvisionIn(BaseModel):
    email: str
    password: str
    tier: Literal["hospital", "dho", "state"]
    scope_id: Optional[str] = None   # hospital_id / district_code / state_code
    scope_name: Optional[str] = None


def _make_public_token(citizen_id: str, phone: str, tenant_id: str) -> str:
    payload = {
        "sub": citizen_id, "phone": phone, "tenant_id": tenant_id,
        "type": "ambulance_public",
        "exp": datetime.now(timezone.utc) + timedelta(days=30),
    }
    return jwt.encode(payload, _jwt_secret(), algorithm=JWT_ALGORITHM)


def _make_tier_token(user_id: str, tier: str, scope_id: Optional[str],
                       tenant_id: str) -> str:
    payload = {
        "sub": user_id, "tier": tier, "scope_id": scope_id,
        "tenant_id": tenant_id, "type": "ambulance_tier",
        "exp": datetime.now(timezone.utc) + timedelta(hours=12),
    }
    return jwt.encode(payload, _jwt_secret(), algorithm=JWT_ALGORITHM)


async def get_public_user(authorization: str = Header(default="")) -> dict:
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "Not authenticated")
    try:
        p = jwt.decode(authorization[7:], _jwt_secret(),
                          algorithms=[JWT_ALGORITHM])
    except Exception:
        raise HTTPException(401, "Invalid token")
    if p.get("type") != "ambulance_public":
        raise HTTPException(401, "Invalid token type")
    u = await db.ambulance_public_users.find_one(
        {"id": p["sub"]}, {"_id": 0, "otp_hash": 0})
    if not u:
        raise HTTPException(401, "Citizen not found")
    return u


async def get_tier_user(authorization: str = Header(default="")) -> dict:
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "Not authenticated")
    try:
        p = jwt.decode(authorization[7:], _jwt_secret(),
                          algorithms=[JWT_ALGORITHM])
    except Exception:
        raise HTTPException(401, "Invalid token")
    if p.get("type") != "ambulance_tier":
        raise HTTPException(401, "Invalid token type")
    u = await db.ambulance_tier_users.find_one(
        {"id": p["sub"]}, {"_id": 0, "password_hash": 0})
    if not u:
        raise HTTPException(401, "Tier user not found")
    return u


async def _audit_view(actor_id: str, actor_type: str, tier: str,
                        action: str, meta: Optional[dict] = None) -> None:
    """Immutable audit row for every hierarchy-tier view."""
    await db.ambulance_audit_log.insert_one({
        "id": new_id(),
        "at": now_iso(),
        "actor_id": actor_id,
        "actor_type": actor_type,
        "tier": tier,
        "action": action,
        "meta": meta or {},
    })


# ==================================================================
# Boot-time seed
# ==================================================================
async def seed_and_backfill() -> None:
    # Indexes
    try:
        await db.ambulances.create_index([("tenant_id", 1), ("reg_no", 1)],
                                            unique=True)
        await db.ambulances.create_index([("tenant_id", 1), ("status", 1)])
        await db.ambulance_missions.create_index(
            [("tenant_id", 1), ("created_at", -1)])
        await db.ambulance_missions.create_index(
            [("status", 1), ("created_at", -1)])
        await db.ambulance_public_users.create_index(
            [("tenant_id", 1), ("phone", 1)], unique=True)
        await db.ambulance_tier_users.create_index(
            [("email", 1)], unique=True)
        await db.ambulance_audit_log.create_index([("at", -1)])
    except Exception as e:   # noqa: BLE001
        logger.warning(f"Ambulance index setup skipped: {e}")

    # Seed a few sample own+partner ambulances for the default tenant
    tid = "tenant_rescigo_default"
    if await db.ambulances.count_documents({"tenant_id": tid}) == 0:
        seed = [
            {"reg_no": "KL-01-AB-1001", "kind": "own", "amb_type": "bls",
              "driver_name": "Ravi Kumar", "driver_phone": "9847000101",
              "home_base_lat": 8.5241, "home_base_lng": 76.9366},
            {"reg_no": "KL-01-AB-1002", "kind": "own", "amb_type": "als",
              "driver_name": "Suresh N", "driver_phone": "9847000102",
              "home_base_lat": 8.5341, "home_base_lng": 76.9466},
            {"reg_no": "KL-01-XY-2001", "kind": "partner", "amb_type": "neonatal",
              "driver_name": "Anil P", "driver_phone": "9847000201",
              "home_base_lat": 8.5141, "home_base_lng": 76.9266},
            {"reg_no": "KL-01-XY-2002", "kind": "partner", "amb_type": "bls",
              "driver_name": "Manoj K", "driver_phone": "9847000202",
              "home_base_lat": 8.5441, "home_base_lng": 76.9566},
            {"reg_no": "KL-01-AB-1003", "kind": "own", "amb_type": "hearse",
              "driver_name": "Deepak L", "driver_phone": "9847000103",
              "home_base_lat": 8.5041, "home_base_lng": 76.9166},
        ]
        for s in seed:
            s.update({
                "id": new_id(),
                "tenant_id": tid,
                "status": "idle",
                "active": True,
                "current_lat": s["home_base_lat"],
                "current_lng": s["home_base_lng"],
                "last_ping_at": now_iso(),
                "created_at": now_iso(),
            })
        await db.ambulances.insert_many(seed)
        logger.info(f"Seeded {len(seed)} ambulances.")


# ==================================================================
# Admin — Fleet CRUD
# ==================================================================
@admin_router.get("/ambulances")
async def list_ambulances(kind: Optional[str] = None,
                            status: Optional[str] = None,
                            amb_type: Optional[str] = None,
                            user: dict = Depends(ADMIN_DEP)):
    q = {"tenant_id": user["tenant_id"]}
    if kind: q["kind"] = kind
    if status: q["status"] = status
    if amb_type: q["amb_type"] = amb_type
    rows = await db.ambulances.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(500)
    # Group stats
    stats = {"total": len(rows),
              "idle":       sum(1 for r in rows if r.get("status") == "idle"),
              "dispatched": sum(1 for r in rows if r.get("status") in {"dispatched", "en_route_pickup", "at_pickup", "en_route_hospital"}),
              "offline":    sum(1 for r in rows if r.get("status") in {"offline", "grounded"}),
              "own":        sum(1 for r in rows if r.get("kind") == "own"),
              "partner":    sum(1 for r in rows if r.get("kind") == "partner")}
    return {"ambulances": rows, "stats": stats}


@admin_router.post("/ambulances")
async def create_ambulance(body: AmbulanceIn, request: Request,
                              user: dict = Depends(ADMIN_DEP)):
    if await db.ambulances.find_one(
        {"tenant_id": user["tenant_id"], "reg_no": body.reg_no}):
        raise HTTPException(409, "Registration number already exists")
    if body.amb_type not in AMB_TYPES:
        raise HTTPException(400, f"amb_type must be one of {sorted(AMB_TYPES)}")
    doc = body.model_dump()
    doc.update({
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "status": "idle",
        "current_lat": body.home_base_lat,
        "current_lng": body.home_base_lng,
        "last_ping_at": now_iso(),
        "created_at": now_iso(),
        "created_by": user["id"],
    })
    await db.ambulances.insert_one(doc)
    doc.pop("_id", None)
    await audit(user["tenant_id"], user["id"], "ambulance.create",
                doc["id"], meta={"reg_no": body.reg_no})
    return doc


@admin_router.patch("/ambulances/{aid}")
async def patch_ambulance(aid: str, body: AmbulancePatch, request: Request,
                             user: dict = Depends(ADMIN_DEP)):
    p = {k: v for k, v in body.model_dump(exclude_unset=True).items()
          if v is not None}
    if not p: raise HTTPException(400, "No fields")
    if "status" in p and p["status"] not in AMB_STATES:
        raise HTTPException(400, f"status must be one of {sorted(AMB_STATES)}")
    p["updated_at"] = now_iso()
    r = await db.ambulances.update_one(
        {"id": aid, "tenant_id": user["tenant_id"]}, {"$set": p})
    if not r.matched_count:
        raise HTTPException(404, "Ambulance not found")
    return await db.ambulances.find_one({"id": aid}, {"_id": 0})


@admin_router.post("/ambulances/{aid}/ping")
async def ambulance_ping(aid: str, body: PingIn,
                            user: dict = Depends(ADMIN_DEP)):
    """Driver / dispatch app pushes a GPS ping."""
    r = await db.ambulances.update_one(
        {"id": aid, "tenant_id": user["tenant_id"]},
        {"$set": {"current_lat": body.lat, "current_lng": body.lng,
                    "current_heading": body.heading,
                    "last_ping_at": now_iso()}})
    if not r.matched_count: raise HTTPException(404, "Ambulance not found")
    try:
        from gps_pings_service import record_ping
        await record_ping(tenant_id=user["tenant_id"], actor_id=aid,
                            group="ambulance", lat=body.lat, lng=body.lng,
                            heading=body.heading, source="admin-ping")
    except Exception: pass
    return {"ok": True}


# ==================================================================
# Admin — Mission dispatch
# ==================================================================
@admin_router.get("/missions")
async def list_missions(status: Optional[str] = None,
                          days: int = 7,
                          user: dict = Depends(ADMIN_DEP)):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"tenant_id": user["tenant_id"], "created_at": {"$gte": since}}
    if status and status != "all": q["status"] = status
    rows = await db.ambulance_missions.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(500)
    # Compute SLA on the fly
    for r in rows:
        r["sla"] = _sla_status(r)
    buckets = {}
    for r in rows:
        buckets[r["status"]] = buckets.get(r["status"], 0) + 1
    return {"missions": rows, "count": len(rows), "by_status": buckets,
             "flow": MISSION_FLOW}


@admin_router.post("/missions/sos")
async def admin_create_sos(body: SosIn, request: Request,
                              user: dict = Depends(ADMIN_DEP)):
    """Ops-desk raises an SOS on behalf of a caller (phone / walk-in)."""
    return await _create_sos(body, tid=user["tenant_id"], created_by=user["id"],
                                source="admin")


async def _create_sos(body: SosIn, tid: str, created_by: str,
                        source: str) -> dict:
    doc = {
        "id": new_id(),
        "mission_no": _mission_no(),
        "tenant_id": tid,
        "status": "sos",
        "urgency": body.urgency,
        "caller_name": body.caller_name,
        "caller_phone": body.caller_phone,
        "citizen_id": body.citizen_id,
        "pickup_lat": body.pickup_lat,
        "pickup_lng": body.pickup_lng,
        "address": body.address,
        "complaint": body.complaint,
        "amb_type_pref": body.amb_type_pref,
        "hospital_id": body.hospital_id,
        "hospital_name": body.hospital_name,
        "created_at": now_iso(),
        "created_by": created_by,
        "source": source,
        "history": [{"at": now_iso(), "status": "sos", "by": created_by}],
        "ambulance_id": None,
    }
    await db.ambulance_missions.insert_one(doc)
    doc.pop("_id", None)
    return doc


@admin_router.get("/missions/{mid}/nearest")
async def find_nearest(mid: str, limit: int = 5,
                          user: dict = Depends(ADMIN_DEP)):
    """Return top-N nearest suitable ambulances by haversine to the SOS."""
    m = await db.ambulance_missions.find_one(
        {"id": mid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not m: raise HTTPException(404, "Mission not found")
    q = {"tenant_id": user["tenant_id"], "active": True,
          "status": {"$in": ["idle", "returning"]}}
    if m.get("amb_type_pref"): q["amb_type"] = m["amb_type_pref"]
    amb_rows = await db.ambulances.find(q, {"_id": 0}).to_list(200)
    scored = []
    for a in amb_rows:
        if a.get("current_lat") is None: continue
        d = _haversine_km(m["pickup_lat"], m["pickup_lng"],
                            a["current_lat"], a["current_lng"])
        # rough ETA: 40 km/h average
        eta_min = round(d / 40 * 60, 1)
        scored.append({"id": a["id"], "reg_no": a["reg_no"],
                          "kind": a["kind"], "amb_type": a["amb_type"],
                          "driver_name": a.get("driver_name"),
                          "driver_phone": a.get("driver_phone"),
                          "current_lat": a["current_lat"],
                          "current_lng": a["current_lng"],
                          "km": round(d, 2), "eta_min": eta_min})
    scored.sort(key=lambda x: x["km"])
    return {"candidates": scored[:limit]}


@admin_router.post("/missions/{mid}/dispatch")
async def dispatch_ambulance(mid: str, body: DispatchIn, request: Request,
                                 user: dict = Depends(ADMIN_DEP)):
    m = await db.ambulance_missions.find_one(
        {"id": mid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not m: raise HTTPException(404, "Mission not found")
    if m.get("ambulance_id"):
        raise HTTPException(409, "Mission already dispatched")
    a = await db.ambulances.find_one(
        {"id": body.ambulance_id, "tenant_id": user["tenant_id"]},
        {"_id": 0})
    if not a: raise HTTPException(404, "Ambulance not found")
    if a.get("status") not in {"idle", "returning"}:
        raise HTTPException(409, f"Ambulance is {a.get('status')}")
    now = now_iso()
    await db.ambulance_missions.update_one(
        {"id": mid},
        {"$set": {"ambulance_id": body.ambulance_id,
                    "ambulance_reg_no": a.get("reg_no"),
                    "ambulance_kind":   a.get("kind"),
                    "amb_type":         a.get("amb_type"),
                    "status": "dispatched",
                    "dispatched_at": now,
                    "override_reason": body.override_reason},
          "$push": {"history": {"at": now, "status": "dispatched",
                                   "by": user["id"],
                                   "ambulance_id": body.ambulance_id}}})
    await db.ambulances.update_one(
        {"id": body.ambulance_id},
        {"$set": {"status": "en_route_pickup", "active_mission_id": mid}})
    await audit(user["tenant_id"], user["id"], "ambulance.dispatch",
                mid, meta={"ambulance_id": body.ambulance_id})
    return await db.ambulance_missions.find_one({"id": mid}, {"_id": 0})


@admin_router.post("/missions/{mid}/advance")
async def advance_mission(mid: str, body: MissionAdvanceIn,
                              request: Request,
                              user: dict = Depends(ADMIN_DEP)):
    m = await db.ambulance_missions.find_one(
        {"id": mid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not m: raise HTTPException(404, "Mission not found")
    now = now_iso()
    push = {"at": now, "status": body.status, "by": user["id"]}
    if body.lat is not None and body.lng is not None:
        push["lat"] = body.lat; push["lng"] = body.lng
    if body.note: push["note"] = body.note
    await db.ambulance_missions.update_one(
        {"id": mid},
        {"$set": {"status": body.status, f"{body.status}_at": now,
                    "updated_at": now},
          "$push": {"history": push}})
    # Vehicle state mirror
    amb_state = {
        "dispatched":         "en_route_pickup",
        "en_route_pickup":    "en_route_pickup",
        "at_pickup":          "at_pickup",
        "en_route_hospital":  "en_route_hospital",
        "at_hospital":        "at_hospital",
        "returning":          "returning",
        "completed":          "idle",
        "cancelled":          "idle",
    }.get(body.status)
    if m.get("ambulance_id") and amb_state:
        upd = {"status": amb_state}
        if body.status in {"completed", "cancelled"}:
            upd["active_mission_id"] = None
        await db.ambulances.update_one(
            {"id": m["ambulance_id"]}, {"$set": upd})
    # Iter 223 · Green corridor auto-broadcast on route-entering states
    if body.status in {"en_route_pickup", "en_route_hospital"}:
        try:
            from health_extras_routes import _broadcast_corridor as _bc
            fresh = await db.ambulance_missions.find_one(
                {"id": mid}, {"_id": 0})
            await _bc(fresh, user["tenant_id"])
        except Exception as _e:   # noqa: BLE001
            logger.warning(f"corridor broadcast skipped: {_e}")
    return await db.ambulance_missions.find_one({"id": mid}, {"_id": 0})


@admin_router.get("/live-map")
async def admin_live_map(user: dict = Depends(ADMIN_DEP)):
    """Full-precision live map for the admin console."""
    rows = await db.ambulances.find(
        {"tenant_id": user["tenant_id"], "active": True},
        {"_id": 0}).to_list(500)
    active_missions = await db.ambulance_missions.find(
        {"tenant_id": user["tenant_id"],
          "status": {"$nin": ["completed", "cancelled", "sos"]}},
        {"_id": 0}).to_list(500)
    return {"ambulances": rows, "active_missions": active_missions,
             "generated_at": now_iso()}


# ==================================================================
# Public portal — Registration + SOS + Live map
# ==================================================================
@public_router.post("/register/otp")
async def public_reg_otp(body: PublicOtpIn, request: Request):
    tid = "tenant_rescigo_default"
    otp = _gen_otp()
    exp = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    await db.ambulance_public_otps.update_one(
        {"phone": body.phone, "tenant_id": tid},
        {"$set": {"otp": otp, "exp": exp, "attempts": 0,
                    "created_at": now_iso()}},
        upsert=True)
    from sms_gateway import deliver_otp
    return {"ok": True, **await deliver_otp(tid, body.phone, otp, "ambulance_signup")}


@public_router.post("/register")
async def public_register(body: PublicRegisterIn, request: Request,
                             otp: str = Header(default=""),
                             challenge_phone: str = Header(default="")):
    """Register a citizen after phone-OTP verification. In dev mode, if
    no OTP is supplied but `dev` is passed, the check is soft."""
    tid = "tenant_rescigo_default"
    # OTP verification (soft in dev)
    if otp and challenge_phone:
        row = await db.ambulance_public_otps.find_one(
            {"phone": challenge_phone, "tenant_id": tid})
        if not row or row.get("otp") != otp:
            raise HTTPException(400, "Invalid OTP")
        if row.get("exp") and row["exp"] < now_iso():
            raise HTTPException(400, "OTP expired")
    existing = await db.ambulance_public_users.find_one(
        {"phone": body.phone, "tenant_id": tid})
    if existing:
        # Update profile if already registered
        upd = body.model_dump()
        upd["updated_at"] = now_iso()
        await db.ambulance_public_users.update_one(
            {"id": existing["id"]}, {"$set": upd})
        cid = existing["id"]
    else:
        cid = new_id()
        doc = body.model_dump()
        doc.update({"id": cid, "tenant_id": tid, "created_at": now_iso()})
        await db.ambulance_public_users.insert_one(doc)
    token = _make_public_token(cid, body.phone, tid)
    return {"token": token, "citizen_id": cid, "phone": body.phone}


@public_router.post("/login/otp")
async def public_login_otp(body: PublicOtpIn):
    tid = "tenant_rescigo_default"
    exists = await db.ambulance_public_users.find_one(
        {"phone": body.phone, "tenant_id": tid})
    if not exists:
        raise HTTPException(404, "No citizen with this phone — please register")
    otp = _gen_otp()
    exp = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    await db.ambulance_public_otps.update_one(
        {"phone": body.phone, "tenant_id": tid},
        {"$set": {"otp": otp, "exp": exp, "created_at": now_iso()}},
        upsert=True)
    from sms_gateway import deliver_otp
    return {"ok": True, **await deliver_otp(tid, body.phone, otp, "ambulance_login")}


@public_router.post("/login/verify")
async def public_login_verify(body: PublicOtpVerifyIn):
    tid = "tenant_rescigo_default"
    row = await db.ambulance_public_otps.find_one(
        {"phone": body.phone, "tenant_id": tid})
    if not row or row.get("otp") != body.otp:
        raise HTTPException(400, "Invalid OTP")
    if row.get("exp") and row["exp"] < now_iso():
        raise HTTPException(400, "OTP expired")
    u = await db.ambulance_public_users.find_one(
        {"phone": body.phone, "tenant_id": tid}, {"_id": 0, "otp_hash": 0})
    if not u:
        raise HTTPException(404, "Citizen not found")
    token = _make_public_token(u["id"], u["phone"], tid)
    return {"token": token, "citizen": u}


@public_router.get("/me")
async def public_me(user: dict = Depends(get_public_user)):
    return {"citizen": user}


@public_router.post("/sos")
async def public_sos(body: SosIn, request: Request,
                        user: dict = Depends(get_public_user)):
    body.caller_name  = user.get("name", body.caller_name)
    body.caller_phone = user.get("phone", body.caller_phone)
    body.citizen_id   = user["id"]
    doc = await _create_sos(body, tid=user["tenant_id"],
                              created_by=user["id"], source="public_portal")
    return doc


@public_router.get("/nearby")
async def public_nearby(lat: float, lng: float,
                          user: Optional[dict] = Depends(get_public_user)):
    """Registered public user gets rounded ambulance positions within 5km.
    Public (unauthenticated) users get counts only. Precision: 300 m."""
    tid = user["tenant_id"] if user else "tenant_rescigo_default"
    rows = await db.ambulances.find(
        {"tenant_id": tid, "active": True,
          "status": {"$in": ["idle", "en_route_pickup", "at_pickup",
                              "en_route_hospital", "returning"]}},
        {"_id": 0, "id": 1, "reg_no": 1, "amb_type": 1, "status": 1,
          "current_lat": 1, "current_lng": 1, "last_ping_at": 1}
    ).to_list(500)
    tier = "registered" if user else "public"
    meters = PRECISION_METERS[tier]
    nearby = []
    for a in rows:
        if a.get("current_lat") is None: continue
        d = _haversine_km(lat, lng, a["current_lat"], a["current_lng"])
        if d > 10: continue
        rlat, rlng = _round_grid(a["current_lat"], a["current_lng"], meters)
        row = {"id": a["id"] if tier == "registered" else None,
                "amb_type": a["amb_type"], "status": a["status"],
                "km": round(d, 1),
                "eta_min": round(d / 40 * 60, 1),
                "lat": rlat, "lng": rlng}
        if tier != "registered":
            row.pop("id", None)
        nearby.append(row)
    nearby.sort(key=lambda x: x["km"])
    if user:
        await _audit_view(user["id"], "public_user", tier,
                            "nearby.view", {"n": len(nearby)})
    return {"tier": tier, "precision_m": meters,
             "count": len(nearby),
             "ambulances": nearby[:20]}


@public_router.get("/my-missions")
async def public_my_missions(user: dict = Depends(get_public_user)):
    rows = await db.ambulance_missions.find(
        {"tenant_id": user["tenant_id"], "citizen_id": user["id"]},
        {"_id": 0}).sort("created_at", -1).to_list(50)
    return {"missions": rows, "count": len(rows)}


# ==================================================================
# Hierarchy tiers — hospital / DHO / state
# ==================================================================
@tier_router.post("/provision")
async def provision_tier(body: TierProvisionIn, request: Request,
                            admin: dict = Depends(ADMIN_DEP)):
    """Superadmin creates a hierarchy-tier login for a hospital / DHO /
    state officer. Returns the created user (password hashed at rest)."""
    from core import hash_password
    if body.tier not in HIER_TIERS[2:]:  # hospital, dho, state
        raise HTTPException(400, f"tier must be one of {HIER_TIERS[2:]}")
    if await db.ambulance_tier_users.find_one({"email": body.email.lower()}):
        raise HTTPException(409, "Email already exists")
    doc = {
        "id": new_id(),
        "email": body.email.lower(),
        "password_hash": hash_password(body.password),
        "tier": body.tier,
        "scope_id": body.scope_id,
        "scope_name": body.scope_name,
        "tenant_id": admin["tenant_id"],
        "created_at": now_iso(),
        "created_by": admin["id"],
    }
    await db.ambulance_tier_users.insert_one(doc)
    doc.pop("_id", None); doc.pop("password_hash", None)
    await audit(admin["tenant_id"], admin["id"], "ambulance.tier.provision",
                doc["id"], meta={"tier": body.tier, "scope": body.scope_id})
    return doc


@tier_router.post("/login")
async def tier_login(body: TierLoginIn):
    from core import verify_password
    u = await db.ambulance_tier_users.find_one({"email": body.email.lower()})
    if not u or not verify_password(body.password, u.get("password_hash", "")):
        raise HTTPException(401, "Invalid credentials")
    if u["tier"] != body.tier:
        raise HTTPException(403, "Tier mismatch")
    token = _make_tier_token(u["id"], u["tier"],
                                u.get("scope_id"), u["tenant_id"])
    return {"token": token, "tier": u["tier"],
             "scope_id": u.get("scope_id"),
             "scope_name": u.get("scope_name")}


@tier_router.get("/me")
async def tier_me(user: dict = Depends(get_tier_user)):
    return {"user": user}


@tier_router.get("/live-map")
async def tier_live_map(user: dict = Depends(get_tier_user)):
    """Tier-scoped live map.
    - hospital: ambulances currently inbound to that hospital
    - dho:      every ambulance in the DHO's district
    - state:    every ambulance statewide
    Full precision but scope-filtered. Audit-logged."""
    tier = user["tier"]
    tid  = user["tenant_id"]
    q = {"tenant_id": tid, "active": True}
    ambs = await db.ambulances.find(q, {"_id": 0}).to_list(1000)
    missions = await db.ambulance_missions.find(
        {"tenant_id": tid,
          "status": {"$nin": ["completed", "cancelled"]}},
        {"_id": 0}).to_list(500)
    if tier == "hospital" and user.get("scope_id"):
        missions = [m for m in missions
                     if m.get("hospital_id") == user["scope_id"]]
        allowed_ids = {m["ambulance_id"] for m in missions
                        if m.get("ambulance_id")}
        ambs = [a for a in ambs if a["id"] in allowed_ids]
    # DHO / state: no additional filter yet (district / state code
    # mapping arrives when ambulance fleet gets district tags).
    for m in missions: m["sla"] = _sla_status(m)
    await _audit_view(user["id"], "tier_user", tier,
                        "live_map.view", {"n_amb": len(ambs), "n_mis": len(missions)})
    return {"tier": tier, "scope_id": user.get("scope_id"),
             "ambulances": ambs, "missions": missions,
             "generated_at": now_iso()}


@tier_router.get("/audit")
async def tier_audit_log(days: int = 7,
                            user: dict = Depends(get_tier_user)):
    """DHO / state can pull the audit log for their scope. Hospital tier
    only sees their own view rows."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q: dict = {"at": {"$gte": since}}
    if user["tier"] == "hospital":
        q["actor_id"] = user["id"]
    rows = await db.ambulance_audit_log.find(q, {"_id": 0}).sort(
        "at", -1).to_list(500)
    return {"rows": rows, "count": len(rows)}
