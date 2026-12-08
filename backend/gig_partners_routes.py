"""Gig Partner Marketplace (Phase 1).

A gig-partner (part-time field staff) network that layers on top of the
in-house field staff. Prepaid service requests with the "Also allow
authorised service partners to accept this job" flag get auto-dispatched
to the nearest available gig partner.

Collections (all new — do NOT conflict with existing `service_partners`
which is the B2B partner-business concept):

  * `gig_partners`           — one row per on-boarded gig partner (person)
  * `gig_partner_otp`        — passwordless phone-OTP challenges
  * `gig_dispatches`         — one row per SR dispatch attempt
  * `gig_dispatch_offers`    — one row per offer sent to a partner
  * `gig_earnings`           — one row per completed job (per partner)
  * `gig_settings`           — tenant-level dispatch / fee configuration
  * `gig_ratings`            — bidirectional ratings tied to a dispatch
  * `gig_strikes`            — audit log of strikes / suspensions

Auth model: phone + OTP → `gig_partner` JWT scope. The platform-wide
location gate already enforces GPS permission once the partner is in
the app shell.
"""
from __future__ import annotations
from core import SafeCsvWriter

import os
import secrets
import math
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Literal

import jwt
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from core import (
    db, new_id, now_iso, audit,
    get_current_user, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_ONBOARDING_MGR,
)

logger = logging.getLogger("gig_partners")

admin_router = APIRouter(prefix="/gig-partners", tags=["gig-partners-admin"])
app_router   = APIRouter(prefix="/gig-partner-app", tags=["gig-partner-app"])
dispatch_router = APIRouter(prefix="/gig-dispatch", tags=["gig-dispatch"])

# Full-write access: super/admin/manager. Onboarding managers (ROLE_ONBOARDING_MGR)
# can read + CRUD partners but ONLY within their assigned state/district
# hierarchy (enforced in each handler).
ADMIN_DEP = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
                            ROLE_ONBOARDING_MGR)
# Settings and onboarding-manager assignments stay super/admin/manager only.
FULL_ADMIN_DEP = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)

JWT_ALGO = "HS256"
JWT_TTL_HOURS = 24 * 7
OTP_TTL_MIN = 10
OTP_LEN = 6

TENANT_DEFAULT = "tenant_rescigo_default"

# ----- Default configuration ------------------------------------------------
DEFAULT_SETTINGS = {
    "dispatch_mode": "broadcast",         # broadcast | nearest_ring | round_robin
    "default_allow_partners": True,       # SR-form checkbox default state
    "offer_ttl_s": 30,
    "ring_steps_km": [5, 10, 20, 100],
    "awaiting_alert_min": 5,
    # Earning formula (per service type override possible later)
    "base_fee": 100.0,
    "free_km": 5.0,
    "per_km_rate": 30.0,
    "min_charge": 100.0,
    # Cancellation / grace
    "grace_window_s": 120,
    "acceptance_fee": 20.0,
    "cancellation_fee": 100.0,
    "no_show_fee": 50.0,
    # Compliance
    "decline_cooldown_min": 30,
    "decline_cooldown_threshold": 3,
    "daily_decline_suspension": 10,
    "cancel_after_accept_strike_window_days": 7,
    "cancel_after_accept_suspend_strikes": 3,
    "phantom_accept_window_min": 10,
    "rating_floor": 3.5,
    "rating_floor_window_orders": 20,
    # Payout
    "payout_grace_hours": 24,
}

RADIUS_OPTIONS = (5, 10, 20, 50, 100)
STATUS_PENDING = "pending"
STATUS_ACCEPTED = "accepted"
STATUS_DECLINED = "declined"
STATUS_EXPIRED = "expired"


def _jwt_secret() -> str:
    return os.environ.get("JWT_SECRET", "dev-secret-change-me")


def _mint_token(gp: dict) -> str:
    return jwt.encode({
        "sub": gp["id"], "scope": "gig_partner",
        "phone": gp["phone"], "tenant_id": gp["tenant_id"],
        "exp": datetime.now(timezone.utc) + timedelta(hours=JWT_TTL_HOURS),
    }, _jwt_secret(), algorithm=JWT_ALGO)


async def get_current_gig_partner(authorization: str = Header(default="")) -> dict:
    if not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Missing partner token")
    try:
        payload = jwt.decode(authorization.split(" ", 1)[1].strip(),
                             _jwt_secret(), algorithms=[JWT_ALGO])
    except Exception as e:  # noqa: BLE001
        raise HTTPException(401, f"Invalid token: {e}")
    if payload.get("scope") != "gig_partner":
        raise HTTPException(401, "Not a gig-partner token")
    gp = await db.gig_partners.find_one(
        {"id": payload["sub"]}, {"_id": 0, "pin_hash": 0},
    )
    if not gp:
        raise HTTPException(401, "Partner not found")
    if gp.get("status") == "suspended":
        raise HTTPException(403, "Account suspended — contact support")
    if gp.get("status") == "deleted":
        raise HTTPException(401, "Account not found")
    return gp


# ============================================================
# Haversine (km)
# ============================================================
def _km(a_lat: float, a_lng: float, b_lat: float, b_lng: float) -> float:
    R = 6371.0
    p1 = math.radians(a_lat); p2 = math.radians(b_lat)
    dp = math.radians(b_lat - a_lat); dl = math.radians(b_lng - a_lng)
    h = math.sin(dp/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return 2 * R * math.asin(math.sqrt(h))


# ============================================================
# Hierarchy — onboarding manager assigned states/districts
# ============================================================
def _actor_scope(user: dict) -> dict:
    """Return the state/district scope the actor is restricted to.
    Super/admin/manager → unrestricted (empty sets).
    Onboarding manager → whatever is set on their users row.
    """
    role = user.get("role")
    if role == ROLE_ONBOARDING_MGR:
        return {
            "limited": True,
            "state_ids": set(user.get("assigned_states") or []),
            "district_ids": set(user.get("assigned_districts") or []),
        }
    return {"limited": False, "state_ids": set(), "district_ids": set()}


def _in_scope(partner: dict, scope: dict) -> bool:
    """True when the partner falls inside the actor's hierarchy."""
    if not scope["limited"]:
        return True
    # If the onboarding manager has NO state/district assignment, lock
    # them out of everything (fail-safe).
    if not scope["state_ids"] and not scope["district_ids"]:
        return False
    pstate = partner.get("state_id")
    pdist = partner.get("district_id")
    if scope["district_ids"] and pdist and pdist in scope["district_ids"]:
        return True
    if scope["state_ids"] and pstate and pstate in scope["state_ids"]:
        return True
    return False


def _scope_filter(scope: dict) -> dict:
    """Mongo filter clause for the actor's hierarchy, so list queries
    only return partners the actor is allowed to see."""
    if not scope["limited"]:
        return {}
    ors = []
    if scope["district_ids"]:
        ors.append({"district_id": {"$in": list(scope["district_ids"])}})
    if scope["state_ids"]:
        ors.append({"state_id": {"$in": list(scope["state_ids"])}})
    if not ors:
        # Impossible match — onboarding manager has no assignment yet.
        return {"id": "__none__"}
    return {"$or": ors}


# ============================================================
# Settings
# ============================================================
async def get_settings(tenant_id: str) -> dict:
    s = await db.gig_settings.find_one({"tenant_id": tenant_id}, {"_id": 0})
    if not s:
        s = {"tenant_id": tenant_id, **DEFAULT_SETTINGS}
        await db.gig_settings.insert_one({**s})
    # Fill in any new keys added later.
    out = {**DEFAULT_SETTINGS, **s}
    return out


class SettingsIn(BaseModel):
    dispatch_mode: Optional[Literal["broadcast", "nearest_ring", "round_robin"]] = None
    default_allow_partners: Optional[bool] = None
    offer_ttl_s: Optional[int] = Field(default=None, ge=10, le=300)
    base_fee: Optional[float] = Field(default=None, ge=0)
    free_km: Optional[float] = Field(default=None, ge=0)
    per_km_rate: Optional[float] = Field(default=None, ge=0)
    min_charge: Optional[float] = Field(default=None, ge=0)
    grace_window_s: Optional[int] = Field(default=None, ge=0, le=3600)
    acceptance_fee: Optional[float] = Field(default=None, ge=0)
    cancellation_fee: Optional[float] = Field(default=None, ge=0)
    no_show_fee: Optional[float] = Field(default=None, ge=0)
    rating_floor: Optional[float] = Field(default=None, ge=0, le=5)


@admin_router.get("/settings")
async def admin_get_settings(user: dict = Depends(FULL_ADMIN_DEP)):
    return await get_settings(user["tenant_id"])


@admin_router.patch("/settings")
async def admin_patch_settings(body: SettingsIn, user: dict = Depends(FULL_ADMIN_DEP)):
    patch = {k: v for k, v in body.model_dump().items() if v is not None}
    if not patch:
        raise HTTPException(400, "No fields to update")
    await db.gig_settings.update_one(
        {"tenant_id": user["tenant_id"]},
        {"$set": patch, "$setOnInsert": {"tenant_id": user["tenant_id"]}},
        upsert=True,
    )
    await audit(user["tenant_id"], user["id"], "gig.settings.update",
                 "settings", meta=patch)
    return await get_settings(user["tenant_id"])


# ============================================================
# Admin: Partner CRUD
# ============================================================
class PartnerIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    phone: str = Field(min_length=6, max_length=20)
    email: Optional[str] = None
    aadhaar_no: Optional[str] = None
    pan_no: Optional[str] = None
    bank_account: Optional[str] = None
    upi_id: Optional[str] = None
    ifsc: Optional[str] = None
    vehicle_type: Optional[str] = None     # bike / scooter / auto / van / car / none
    vehicle_number: Optional[str] = None
    # Hierarchy — mandatory for onboarding-manager-created partners.
    state_id: Optional[str] = None
    district_id: Optional[str] = None
    assigned_lsgds: List[str] = Field(default_factory=list)
    assigned_drop_locations: List[str] = Field(default_factory=list)
    service_radius_km: int = Field(default=10, description="5|10|20|50|100")
    service_categories: List[str] = Field(default_factory=list)
    document_expiries: dict = Field(default_factory=dict)  # {licence: iso, insurance: iso}
    notes: Optional[str] = None


class PartnerPatch(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    status: Optional[Literal["active", "suspended", "pending", "deleted"]] = None
    aadhaar_no: Optional[str] = None
    pan_no: Optional[str] = None
    bank_account: Optional[str] = None
    upi_id: Optional[str] = None
    ifsc: Optional[str] = None
    vehicle_type: Optional[str] = None
    vehicle_number: Optional[str] = None
    state_id: Optional[str] = None
    district_id: Optional[str] = None
    assigned_lsgds: Optional[List[str]] = None
    assigned_drop_locations: Optional[List[str]] = None
    service_radius_km: Optional[int] = None
    service_categories: Optional[List[str]] = None
    document_expiries: Optional[dict] = None
    notes: Optional[str] = None


class SuspendIn(BaseModel):
    reason: str


@admin_router.get("")
async def list_partners(status: Optional[str] = None, q: Optional[str] = None,
                          user: dict = Depends(ADMIN_DEP)):
    query = {"tenant_id": user["tenant_id"]}
    if status:
        query["status"] = status
    else:
        query["status"] = {"$ne": "deleted"}
    scope = _actor_scope(user)
    query.update(_scope_filter(scope))
    rows = await db.gig_partners.find(query, {"_id": 0, "pin_hash": 0}).sort(
        "created_at", -1).to_list(5000)
    if q:
        needle = q.strip().lower()
        rows = [r for r in rows
                 if needle in (r.get("name") or "").lower()
                 or needle in (r.get("phone") or "")
                 or needle in (r.get("email") or "").lower()]
    return rows


@admin_router.post("")
async def create_partner(body: PartnerIn, user: dict = Depends(ADMIN_DEP)):
    if body.service_radius_km not in RADIUS_OPTIONS:
        raise HTTPException(400, f"service_radius_km must be one of {RADIUS_OPTIONS}")
    # Hierarchy enforcement for onboarding managers.
    scope = _actor_scope(user)
    if scope["limited"]:
        if not body.state_id and not body.district_id:
            raise HTTPException(400,
                "Pick a state or district you're authorised for.")
        probe = {"state_id": body.state_id, "district_id": body.district_id}
        if not _in_scope(probe, scope):
            raise HTTPException(403,
                "This state/district is outside your assigned region.")
    exists = await db.gig_partners.find_one({"tenant_id": user["tenant_id"],
                                                "phone": body.phone,
                                                "status": {"$ne": "deleted"}},
                                               {"_id": 0, "id": 1})
    if exists:
        raise HTTPException(409, "A partner with this phone already exists")
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        **body.model_dump(),
        "status": "active",
        "duty_status": "off",            # off | on
        "active_drop_locations": [],     # chosen at duty start
        "active_vehicle": None,
        "last_location": None,
        "orders_today": 0,
        "orders_lifetime": 0,
        "strikes": 0,
        "rating_sum": 0.0,
        "rating_count": 0,
        "rating_avg": None,
        "created_at": now_iso(),
        "created_by": user["id"],
        "created_by_role": user.get("role"),
    }
    await db.gig_partners.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "gig.partner.create",
                 doc["id"], meta={"name": body.name, "phone": body.phone,
                                     "state_id": body.state_id,
                                     "district_id": body.district_id})
    doc.pop("_id", None)
    return doc


@admin_router.patch("/{pid}")
async def update_partner(pid: str, body: PartnerPatch,
                           user: dict = Depends(ADMIN_DEP)):
    patch = {k: v for k, v in body.model_dump().items() if v is not None}
    if patch.get("service_radius_km") and patch["service_radius_km"] not in RADIUS_OPTIONS:
        raise HTTPException(400, f"service_radius_km must be one of {RADIUS_OPTIONS}")
    if not patch:
        raise HTTPException(400, "No fields to update")
    # Pull the row first so we can enforce hierarchy on BOTH the old
    # and the proposed-new region (prevents an onboarding manager from
    # yanking a partner out of their own scope).
    existing = await db.gig_partners.find_one(
        {"id": pid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not existing:
        raise HTTPException(404, "Partner not found")
    scope = _actor_scope(user)
    if scope["limited"]:
        if not _in_scope(existing, scope):
            raise HTTPException(403, "Partner is outside your assigned region.")
        probe = {
            "state_id":    patch.get("state_id",    existing.get("state_id")),
            "district_id": patch.get("district_id", existing.get("district_id")),
        }
        if not _in_scope(probe, scope):
            raise HTTPException(403, "You can't move a partner outside your region.")
        # Onboarding managers cannot flip status to "deleted"; use suspend.
        if patch.get("status") == "deleted":
            raise HTTPException(403, "Not allowed to hard-delete.")
    r = await db.gig_partners.update_one(
        {"id": pid, "tenant_id": user["tenant_id"]},
        {"$set": patch},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Partner not found")
    await audit(user["tenant_id"], user["id"], "gig.partner.update", pid,
                 meta=patch)
    gp = await db.gig_partners.find_one({"id": pid}, {"_id": 0, "pin_hash": 0})
    return gp


async def _check_mutate_partner(pid: str, user: dict) -> dict:
    """Fetch partner + hierarchy guard for suspend/reinstate paths."""
    existing = await db.gig_partners.find_one(
        {"id": pid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not existing:
        raise HTTPException(404, "Partner not found")
    scope = _actor_scope(user)
    if scope["limited"] and not _in_scope(existing, scope):
        raise HTTPException(403, "Partner is outside your assigned region.")
    return existing


@admin_router.post("/{pid}/suspend")
async def suspend_partner(pid: str, body: SuspendIn,
                            user: dict = Depends(ADMIN_DEP)):
    await _check_mutate_partner(pid, user)
    r = await db.gig_partners.update_one(
        {"id": pid, "tenant_id": user["tenant_id"]},
        {"$set": {"status": "suspended", "duty_status": "off",
                   "suspended_reason": body.reason,
                   "suspended_at": now_iso(),
                   "suspended_by": user["id"]}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Partner not found")
    await audit(user["tenant_id"], user["id"], "gig.partner.suspend", pid,
                 meta={"reason": body.reason})
    await db.gig_strikes.insert_one({
        "id": new_id(), "tenant_id": user["tenant_id"], "partner_id": pid,
        "kind": "suspend", "reason": body.reason,
        "actor": user["id"], "ts": now_iso(),
    })
    return {"ok": True}


@admin_router.post("/{pid}/reinstate")
async def reinstate_partner(pid: str, user: dict = Depends(ADMIN_DEP)):
    await _check_mutate_partner(pid, user)
    r = await db.gig_partners.update_one(
        {"id": pid, "tenant_id": user["tenant_id"]},
        {"$set": {"status": "active"},
          "$unset": {"suspended_reason": "", "suspended_at": "",
                       "suspended_by": ""}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Partner not found")
    await audit(user["tenant_id"], user["id"], "gig.partner.reinstate", pid)
    return {"ok": True}


# ============================================================
# Scope-aware helpers for the onboarding-manager UI
# ============================================================
@admin_router.get("/scope")
async def my_scope(user: dict = Depends(ADMIN_DEP)):
    """Expose the actor's state/district assignments so the frontend
    can pre-fill pickers and hide out-of-scope options."""
    scope = _actor_scope(user)
    out = {
        "limited": scope["limited"],
        "state_ids":    list(scope["state_ids"]),
        "district_ids": list(scope["district_ids"]),
        "states": [], "districts": [],
    }
    # Resolve the loc docs so the UI has names.
    all_ids = scope["state_ids"] | scope["district_ids"]
    if all_ids:
        async for loc in db.locations.find(
            {"id": {"$in": list(all_ids)},
              "tenant_id": user["tenant_id"]},
            {"_id": 0, "id": 1, "name": 1, "type": 1,
              "parent_id": 1, "district_id": 1}):
            if loc["type"] == "state":
                out["states"].append(loc)
            elif loc["type"] == "district":
                out["districts"].append(loc)
    return out


@admin_router.get("/drop-locations")
async def partner_drop_locations(user: dict = Depends(ADMIN_DEP)):
    """Return the drop locations the actor can pick for a new partner.
    For onboarding managers we filter down to drops that live inside
    their assigned district(s) / state(s)."""
    tid = user["tenant_id"]
    scope = _actor_scope(user)
    rows = await db.drop_locations.find({"tenant_id": tid},
                                            {"_id": 0}).to_list(5000)
    if not scope["limited"]:
        return rows
    allowed_district_ids = set(scope["district_ids"])
    # If states are assigned, expand to every district inside them.
    if scope["state_ids"]:
        async for d in db.locations.find(
            {"tenant_id": tid, "type": "district",
              "parent_id": {"$in": list(scope["state_ids"])}},
            {"_id": 0, "id": 1}):
            allowed_district_ids.add(d["id"])
    return [r for r in rows if r.get("district_id") in allowed_district_ids]


# ============================================================
# Onboarding-manager role assignment (super/admin only)
# ============================================================
class OnboardingAssignIn(BaseModel):
    user_id: str
    assigned_states: List[str] = Field(default_factory=list)
    assigned_districts: List[str] = Field(default_factory=list)


@admin_router.get("/onboarding-managers")
async def list_onboarding_managers(user: dict = Depends(FULL_ADMIN_DEP)):
    rows = await db.users.find(
        {"tenant_id": user["tenant_id"], "role": ROLE_ONBOARDING_MGR,
          "status": {"$ne": "deleted"}},
        {"_id": 0, "id": 1, "name": 1, "email": 1, "phone": 1,
          "assigned_states": 1, "assigned_districts": 1,
          "status": 1, "created_at": 1},
    ).to_list(500)
    return rows


@admin_router.post("/onboarding-managers/assign")
async def assign_onboarding_manager(body: OnboardingAssignIn,
                                        user: dict = Depends(FULL_ADMIN_DEP)):
    """Set / replace the state + district list on an onboarding manager.
    Validates every id is a real location in this tenant."""
    tid = user["tenant_id"]
    all_ids = set(body.assigned_states) | set(body.assigned_districts)
    if all_ids:
        found = set()
        async for loc in db.locations.find(
            {"tenant_id": tid, "id": {"$in": list(all_ids)}},
            {"_id": 0, "id": 1, "type": 1}):
            found.add(loc["id"])
        missing = all_ids - found
        if missing:
            raise HTTPException(400,
                f"Unknown state/district ids: {sorted(missing)}")
    r = await db.users.update_one(
        {"id": body.user_id, "tenant_id": tid,
          "role": ROLE_ONBOARDING_MGR},
        {"$set": {"assigned_states": body.assigned_states,
                   "assigned_districts": body.assigned_districts}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Onboarding manager not found")
    await audit(tid, user["id"], "gig.onboarding_mgr.assign", body.user_id,
                 meta={"states": body.assigned_states,
                          "districts": body.assigned_districts})
    return {"ok": True,
             "assigned_states": body.assigned_states,
             "assigned_districts": body.assigned_districts}


# ============================================================
# Partner App: phone OTP login
# ============================================================
class OtpStartIn(BaseModel):
    phone: str


class OtpVerifyIn(BaseModel):
    phone: str
    otp: str


@app_router.post("/login/start")
async def partner_login_start(body: OtpStartIn):
    phone = body.phone.strip()
    gp = await db.gig_partners.find_one(
        {"phone": phone, "status": {"$in": ["active"]}},
        {"_id": 0, "id": 1, "tenant_id": 1, "phone": 1},
    )
    # Always respond "ok" for the sake of enumeration safety; store OTP
    # only when a real active partner exists.
    code = f"{secrets.randbelow(10**OTP_LEN):0{OTP_LEN}d}"
    dev_otp = None
    if gp:
        await db.gig_partner_otp.update_one(
            {"phone": phone},
            {"$set": {"phone": phone, "otp": code,
                       "expires_at": (datetime.now(timezone.utc)
                                        + timedelta(minutes=OTP_TTL_MIN)).isoformat(),
                       "partner_id": gp["id"],
                       "tenant_id": gp["tenant_id"]}},
            upsert=True,
        )
        # In production this would go through the SMS / email provider.
        # For Phase 1 we expose it in dev mode to make QA frictionless.
        from sms_gateway import deliver_otp
        res = await deliver_otp(gp["tenant_id"], phone, code, "partner_login")
        dev_otp = res.get("dev_otp")
        return {"ok": True, "dev_otp": dev_otp, "sent_via": res["sent_via"], "masked_phone": res["masked_phone"]}
    return {"ok": True, "dev_otp": dev_otp}


@app_router.post("/login/verify")
async def partner_login_verify(body: OtpVerifyIn):
    phone = body.phone.strip()
    row = await db.gig_partner_otp.find_one({"phone": phone}, {"_id": 0})
    if not row:
        raise HTTPException(401, "No pending OTP")
    try:
        exp = datetime.fromisoformat(row["expires_at"])
    except Exception:  # noqa: BLE001
        raise HTTPException(401, "OTP expired")
    if exp < datetime.now(timezone.utc):
        raise HTTPException(401, "OTP expired")
    if row.get("otp") != body.otp.strip():
        raise HTTPException(401, "Invalid OTP")
    gp = await db.gig_partners.find_one(
        {"id": row["partner_id"]}, {"_id": 0, "pin_hash": 0},
    )
    if not gp or gp.get("status") != "active":
        raise HTTPException(403, "Account not active")
    token = _mint_token(gp)
    await db.gig_partner_otp.delete_one({"phone": phone})
    await db.gig_partners.update_one(
        {"id": gp["id"]}, {"$set": {"last_login_at": now_iso()}},
    )
    return {"access_token": token, "partner": gp}


# ============================================================
# Partner app: duty + status
# ============================================================
class DutyStartIn(BaseModel):
    active_drop_locations: List[str]
    active_vehicle: Optional[str] = None


class LocationPingIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: Optional[float] = None


@app_router.get("/me")
async def partner_me(gp: dict = Depends(get_current_gig_partner)):
    return gp


@app_router.post("/duty/on")
async def duty_on(body: DutyStartIn, gp: dict = Depends(get_current_gig_partner)):
    assigned = set(gp.get("assigned_drop_locations") or [])
    picks = [d for d in body.active_drop_locations if d in assigned]
    if not picks:
        raise HTTPException(400, "Pick at least one assigned drop location")
    await db.gig_partners.update_one(
        {"id": gp["id"]},
        {"$set": {"duty_status": "on",
                   "active_drop_locations": picks,
                   "active_vehicle": body.active_vehicle,
                   "duty_started_at": now_iso()}},
    )
    return {"ok": True}


@app_router.post("/duty/off")
async def duty_off(gp: dict = Depends(get_current_gig_partner)):
    await db.gig_partners.update_one(
        {"id": gp["id"]},
        {"$set": {"duty_status": "off",
                   "duty_ended_at": now_iso(),
                   "active_drop_locations": [],
                   "active_vehicle": None}},
    )
    return {"ok": True}


@app_router.post("/duty/switch-drops")
async def duty_switch_drops(body: DutyStartIn,
                              gp: dict = Depends(get_current_gig_partner)):
    assigned = set(gp.get("assigned_drop_locations") or [])
    picks = [d for d in body.active_drop_locations if d in assigned]
    if not picks:
        raise HTTPException(400, "Pick at least one assigned drop location")
    await db.gig_partners.update_one(
        {"id": gp["id"]},
        {"$set": {"active_drop_locations": picks,
                   "active_vehicle": body.active_vehicle}},
    )
    return {"ok": True}


@app_router.post("/location/ping")
async def partner_location_ping(body: LocationPingIn,
                                   gp: dict = Depends(get_current_gig_partner)):
    if abs(body.lat) < 0.0005 and abs(body.lng) < 0.0005:
        raise HTTPException(422, "GPS fix not ready")
    await db.gig_partners.update_one(
        {"id": gp["id"]},
        {"$set": {"last_location": {
            "lat": body.lat, "lng": body.lng,
            "accuracy_m": body.accuracy_m, "ts": now_iso()}}},
    )
    from gps_pings_service import record_ping
    await record_ping(tenant_id=gp["tenant_id"], actor_id=gp["id"],
                        group="gig_partner",
                        lat=body.lat, lng=body.lng, source="gig_partner_app")
    return {"ok": True, "ts": now_iso()}


# ============================================================
# DISPATCH ENGINE
# ============================================================
def _earning_for(settings: dict, distance_km: float) -> dict:
    extra = max(0.0, distance_km - settings["free_km"])
    base = settings["base_fee"] + extra * settings["per_km_rate"]
    total = max(base, settings["min_charge"])
    return {
        "distance_km": round(distance_km, 2),
        "base_fee": settings["base_fee"],
        "free_km": settings["free_km"],
        "per_km_rate": settings["per_km_rate"],
        "min_charge": settings["min_charge"],
        "extra_km": round(extra, 2),
        "estimated_earning": round(total, 2),
    }


async def _eligible_partners(tenant_id: str, pickup_lat: float, pickup_lng: float,
                                priority: str = "NORMAL") -> list[dict]:
    """Return partners that are on-duty, inside their declared radius,
    with a GPS ping newer than 2 min, sorted by distance ASC."""
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
    out: list[dict] = []
    async for p in db.gig_partners.find(
        {"tenant_id": tenant_id, "status": "active", "duty_status": "on"},
        {"_id": 0, "id": 1, "name": 1, "phone": 1,
         "service_radius_km": 1, "last_location": 1,
         "orders_today": 1, "rating_avg": 1,
         "decline_cooldown_until": 1, "assigned_lsgds": 1},
    ):
        ll = p.get("last_location") or {}
        lat = ll.get("lat"); lng = ll.get("lng"); ts = ll.get("ts")
        if lat is None or lng is None or not ts or ts < cutoff:
            continue
        cool = p.get("decline_cooldown_until")
        if cool and cool > now_iso():
            continue
        d = _km(lat, lng, pickup_lat, pickup_lng)
        if d > float(p.get("service_radius_km") or 10):
            continue
        p["distance_km"] = round(d, 2)
        out.append(p)
    out.sort(key=lambda x: x["distance_km"])
    return out


class DispatchStartIn(BaseModel):
    sr_id: str
    pickup_lat: float
    pickup_lng: float
    priority: Literal["NORMAL", "URGENT"] = "NORMAL"


async def _rotate_ring(dispatch_id: str, tenant_id: str) -> None:
    """Expire stale offers for a dispatch — pure maintenance helper."""
    now = now_iso()
    await db.gig_dispatch_offers.update_many(
        {"dispatch_id": dispatch_id, "status": STATUS_PENDING,
         "expires_at": {"$lt": now}},
        {"$set": {"status": STATUS_EXPIRED}},
    )


@dispatch_router.post("/start")
async def dispatch_start(body: DispatchStartIn, user: dict = Depends(ADMIN_DEP)):
    """Start dispatching an SR to eligible gig partners. Called by:
       1. Admin manually from the SR drawer.
       2. SR payment webhook (prepaid auto-dispatch).

    Idempotent: calling again for an already-open dispatch returns the
    existing dispatch.
    """
    sr = await db.service_requests.find_one(
        {"id": body.sr_id, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not sr:
        raise HTTPException(404, "SR not found")
    existing = await db.gig_dispatches.find_one(
        {"sr_id": body.sr_id, "state": {"$in": ["searching", "accepted"]}},
        {"_id": 0},
    )
    if existing:
        return existing

    settings = await get_settings(user["tenant_id"])
    eligible = await _eligible_partners(user["tenant_id"],
                                         body.pickup_lat, body.pickup_lng,
                                         body.priority)
    dispatch_id = new_id()
    now = now_iso()
    expires_at = (datetime.now(timezone.utc)
                   + timedelta(seconds=settings["offer_ttl_s"])).isoformat()

    doc = {
        "id": dispatch_id,
        "tenant_id": user["tenant_id"],
        "sr_id": body.sr_id,
        "pickup_lat": body.pickup_lat,
        "pickup_lng": body.pickup_lng,
        "priority": body.priority,
        "mode": settings["dispatch_mode"],
        "state": "searching",
        "attempt_count": 0,
        "accepted_partner_id": None,
        "created_at": now,
        "created_by": user["id"],
    }
    await db.gig_dispatches.insert_one(doc)

    mode = settings["dispatch_mode"]
    recipients = []
    if mode == "broadcast":
        recipients = eligible[:50]       # safety cap
    elif mode == "nearest_ring":
        recipients = eligible[:1]
    elif mode == "round_robin":
        # Partner with the fewest `orders_today` first; ties broken by distance.
        rr = sorted(eligible,
                     key=lambda p: (p.get("orders_today") or 0,
                                       p["distance_km"]))
        recipients = rr[:1]

    offers = []
    for p in recipients:
        offers.append({
            "id": new_id(),
            "tenant_id": user["tenant_id"],
            "dispatch_id": dispatch_id,
            "sr_id": body.sr_id,
            "partner_id": p["id"],
            "distance_km": p["distance_km"],
            "earning": _earning_for(settings, p["distance_km"]),
            "status": STATUS_PENDING,
            "expires_at": expires_at,
            "sent_at": now,
            "priority": body.priority,
        })
    if offers:
        await db.gig_dispatch_offers.insert_many(offers)
    await db.gig_dispatches.update_one(
        {"id": dispatch_id},
        {"$set": {"attempt_count": 1,
                   "eligible_count": len(eligible),
                   "offer_count": len(offers)}},
    )
    await db.service_requests.update_one(
        {"id": body.sr_id, "tenant_id": user["tenant_id"]},
        {"$set": {"gig_dispatch_id": dispatch_id,
                   "gig_dispatch_state": "searching"}},
    )
    await audit(user["tenant_id"], user["id"], "gig.dispatch.start",
                 body.sr_id, meta={"offers": len(offers),
                                      "mode": mode,
                                      "eligible": len(eligible)})
    doc["offer_count"] = len(offers)
    doc["eligible_count"] = len(eligible)
    doc.pop("_id", None)
    return doc


@dispatch_router.get("/{dispatch_id}")
async def dispatch_detail(dispatch_id: str, user: dict = Depends(ADMIN_DEP)):
    d = await db.gig_dispatches.find_one(
        {"id": dispatch_id, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not d:
        raise HTTPException(404, "Dispatch not found")
    offers = await db.gig_dispatch_offers.find(
        {"dispatch_id": dispatch_id}, {"_id": 0},
    ).sort("sent_at", 1).to_list(1000)
    d["offers"] = offers
    return d


@dispatch_router.get("")
async def dispatch_live(user: dict = Depends(ADMIN_DEP)):
    """List all active dispatches (searching / accepted) for the ops Live
    board."""
    rows = await db.gig_dispatches.find(
        {"tenant_id": user["tenant_id"],
         "state": {"$in": ["searching", "accepted"]}},
        {"_id": 0},
    ).sort("created_at", -1).to_list(500)
    return rows


# ----------------------------------------------------------------
# Partner-side offer actions
# ----------------------------------------------------------------
class DeclineIn(BaseModel):
    offer_id: str
    reason: Literal["traffic", "break", "out_of_area", "unsafe", "other"] = "other"


class AcceptIn(BaseModel):
    offer_id: str


@app_router.get("/offers")
async def partner_offers(gp: dict = Depends(get_current_gig_partner)):
    """Return any pending (not-yet-expired) offers for this partner."""
    await db.gig_dispatch_offers.update_many(
        {"partner_id": gp["id"], "status": STATUS_PENDING,
         "expires_at": {"$lt": now_iso()}},
        {"$set": {"status": STATUS_EXPIRED}},
    )
    rows = await db.gig_dispatch_offers.find(
        {"partner_id": gp["id"], "status": STATUS_PENDING},
        {"_id": 0},
    ).sort("sent_at", 1).to_list(50)
    # Enrich with SR + customer snapshot
    for r in rows:
        sr = await db.service_requests.find_one(
            {"id": r["sr_id"]},
            {"_id": 0, "id": 1, "request_no": 1, "service_category": 1,
             "customer_id": 1, "address": 1, "latitude": 1, "longitude": 1,
             "description": 1},
        )
        if sr:
            r["sr"] = sr
            cust = await db.customers.find_one(
                {"id": sr.get("customer_id")},
                {"_id": 0, "id": 1, "name": 1, "address": 1, "lsgd": 1},
            )
            if cust:
                r["customer"] = cust
    return rows


@app_router.post("/offers/accept")
async def accept_offer(body: AcceptIn, gp: dict = Depends(get_current_gig_partner)):
    now = now_iso()
    offer = await db.gig_dispatch_offers.find_one(
        {"id": body.offer_id, "partner_id": gp["id"]}, {"_id": 0},
    )
    if not offer:
        raise HTTPException(404, "Offer not found")
    if offer["status"] != STATUS_PENDING:
        raise HTTPException(409, f"Offer is already {offer['status']}")
    if offer["expires_at"] < now:
        await db.gig_dispatch_offers.update_one(
            {"id": body.offer_id}, {"$set": {"status": STATUS_EXPIRED}},
        )
        raise HTTPException(409, "Offer expired")
    # Atomic check-and-set on the dispatch row: only one partner can win.
    d = await db.gig_dispatches.find_one_and_update(
        {"id": offer["dispatch_id"], "state": "searching"},
        {"$set": {"state": "accepted",
                   "accepted_partner_id": gp["id"],
                   "accepted_at": now}},
        return_document=True,
    )
    if not d:
        raise HTTPException(409, "SR already taken")
    # Mark this offer accepted + cancel all siblings.
    await db.gig_dispatch_offers.update_one(
        {"id": body.offer_id},
        {"$set": {"status": STATUS_ACCEPTED, "accepted_at": now}},
    )
    await db.gig_dispatch_offers.update_many(
        {"dispatch_id": offer["dispatch_id"],
         "id": {"$ne": body.offer_id},
         "status": STATUS_PENDING},
        {"$set": {"status": STATUS_EXPIRED, "expired_at": now}},
    )
    # 4-digit arrival OTP
    arrival_otp = f"{secrets.randbelow(10000):04d}"
    # Update SR with partner info + arrival OTP
    await db.service_requests.update_one(
        {"id": offer["sr_id"]},
        {"$set": {
            "gig_dispatch_state": "accepted",
            "gig_partner_id": gp["id"],
            "gig_partner_name": gp.get("name"),
            "gig_partner_phone": gp.get("phone"),
            "arrival_otp": arrival_otp,
            "arrival_otp_verified": False,
            "assigned_to_type": "gig_partner",
            "accepted_at": now,
        }},
    )
    await audit(gp["tenant_id"], gp["id"], "gig.offer.accept",
                 offer["sr_id"], meta={"offer_id": body.offer_id})
    return {"ok": True, "offer_id": body.offer_id, "arrival_otp_customer": None,
             "sr_id": offer["sr_id"]}


@app_router.post("/offers/decline")
async def decline_offer(body: DeclineIn, gp: dict = Depends(get_current_gig_partner)):
    now = now_iso()
    offer = await db.gig_dispatch_offers.find_one(
        {"id": body.offer_id, "partner_id": gp["id"]}, {"_id": 0},
    )
    if not offer:
        raise HTTPException(404, "Offer not found")
    if offer["status"] != STATUS_PENDING:
        raise HTTPException(409, f"Offer already {offer['status']}")
    await db.gig_dispatch_offers.update_one(
        {"id": body.offer_id},
        {"$set": {"status": STATUS_DECLINED, "declined_at": now,
                   "decline_reason": body.reason}},
    )
    # Decline cooldown logic
    settings = await get_settings(gp["tenant_id"])
    recent_cutoff = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
    recent_declines = await db.gig_dispatch_offers.count_documents({
        "partner_id": gp["id"], "status": STATUS_DECLINED,
        "declined_at": {"$gte": recent_cutoff},
    })
    patch = {}
    if recent_declines >= settings["decline_cooldown_threshold"]:
        cool_until = (datetime.now(timezone.utc)
                        + timedelta(minutes=settings["decline_cooldown_min"]))
        patch["decline_cooldown_until"] = cool_until.isoformat()
    # Daily decline suspension check
    today_cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    today_declines = await db.gig_dispatch_offers.count_documents({
        "partner_id": gp["id"], "status": STATUS_DECLINED,
        "declined_at": {"$gte": today_cutoff},
    })
    if today_declines >= settings["daily_decline_suspension"]:
        patch["status"] = "suspended"
        patch["duty_status"] = "off"
        patch["suspended_reason"] = f"Auto: {today_declines} declines in 24h"
        patch["suspended_at"] = now
        await db.gig_strikes.insert_one({
            "id": new_id(), "tenant_id": gp["tenant_id"], "partner_id": gp["id"],
            "kind": "auto_suspend_decline", "reason": patch["suspended_reason"],
            "ts": now,
        })
    if patch:
        await db.gig_partners.update_one({"id": gp["id"]}, {"$set": patch})
    return {"ok": True, "cooldown": "decline_cooldown_until" in patch,
             "suspended": patch.get("status") == "suspended"}


# ----------------------------------------------------------------
# SR lifecycle driven by the partner
# ----------------------------------------------------------------
class ArrivalIn(BaseModel):
    sr_id: str
    otp: str


class CompleteIn(BaseModel):
    sr_id: str
    bill_amount: Optional[float] = None
    notes: Optional[str] = None


@app_router.post("/jobs/arrive")
async def mark_arrival(body: ArrivalIn, gp: dict = Depends(get_current_gig_partner)):
    sr = await db.service_requests.find_one(
        {"id": body.sr_id, "gig_partner_id": gp["id"]}, {"_id": 0},
    )
    if not sr:
        raise HTTPException(404, "SR not found or not yours")
    if sr.get("arrival_otp") != body.otp.strip():
        raise HTTPException(401, "Arrival OTP mismatch")
    await db.service_requests.update_one(
        {"id": body.sr_id},
        {"$set": {"arrival_otp_verified": True,
                   "gig_dispatch_state": "arrived",
                   "status": "IN_PROGRESS",
                   "arrived_at": now_iso()}},
    )
    return {"ok": True}


@app_router.post("/jobs/complete")
async def complete_job(body: CompleteIn, gp: dict = Depends(get_current_gig_partner)):
    sr = await db.service_requests.find_one(
        {"id": body.sr_id, "gig_partner_id": gp["id"]}, {"_id": 0},
    )
    if not sr:
        raise HTTPException(404, "SR not found or not yours")
    settings = await get_settings(gp["tenant_id"])
    pickup_lat = sr.get("latitude") or 0.0
    pickup_lng = sr.get("longitude") or 0.0
    ll = gp.get("last_location") or {}
    dist = _km(ll.get("lat") or pickup_lat, ll.get("lng") or pickup_lng,
                 pickup_lat, pickup_lng) if ll else 0.0
    earning = _earning_for(settings, dist)
    now = now_iso()
    earning_doc = {
        "id": new_id(),
        "tenant_id": gp["tenant_id"],
        "partner_id": gp["id"],
        "partner_name": gp.get("name"),
        "sr_id": body.sr_id,
        **earning,
        "bill_amount": body.bill_amount,
        "status": "pending",   # becomes payable after grace, then paid
        "payable_at": (datetime.now(timezone.utc)
                        + timedelta(hours=settings["payout_grace_hours"])).isoformat(),
        "created_at": now,
        "notes": body.notes,
    }
    await db.gig_earnings.insert_one(earning_doc)
    await db.service_requests.update_one(
        {"id": body.sr_id},
        {"$set": {"status": "COMPLETED",
                   "gig_dispatch_state": "completed",
                   "completed_at": now,
                   "completion_earning": earning["estimated_earning"]}},
    )
    await db.gig_dispatches.update_one(
        {"id": sr.get("gig_dispatch_id")},
        {"$set": {"state": "completed", "completed_at": now}},
    )
    await db.gig_partners.update_one(
        {"id": gp["id"]},
        {"$inc": {"orders_today": 1, "orders_lifetime": 1}},
    )
    await audit(gp["tenant_id"], gp["id"], "gig.job.complete",
                 body.sr_id, meta={"earning": earning["estimated_earning"]})
    earning_doc.pop("_id", None)
    return {"ok": True, "earning": earning_doc}


# ============================================================
# Earnings — partner-facing
# ============================================================
@app_router.get("/earnings")
async def partner_earnings(gp: dict = Depends(get_current_gig_partner),
                              scope: Literal["today", "week", "month", "all"] = "today"):
    now = datetime.now(timezone.utc)
    if scope == "today":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    elif scope == "week":
        start = (now - timedelta(days=7)).isoformat()
    elif scope == "month":
        start = (now - timedelta(days=30)).isoformat()
    else:
        start = "1970-01-01T00:00:00+00:00"
    rows = await db.gig_earnings.find(
        {"partner_id": gp["id"], "created_at": {"$gte": start}},
        {"_id": 0},
    ).sort("created_at", -1).to_list(2000)
    total = sum(float(r.get("estimated_earning") or 0) for r in rows)
    paid = sum(float(r.get("estimated_earning") or 0) for r in rows
                 if r.get("status") == "paid")
    pending = sum(float(r.get("estimated_earning") or 0) for r in rows
                    if r.get("status") == "pending")
    payable = sum(float(r.get("estimated_earning") or 0) for r in rows
                    if r.get("status") == "payable")
    return {"scope": scope, "total": round(total, 2),
             "paid": round(paid, 2),
             "pending": round(pending, 2),
             "payable": round(payable, 2),
             "count": len(rows), "rows": rows}


# ============================================================
# Admin payout dashboard
# ============================================================
class MarkPaidIn(BaseModel):
    earning_ids: List[str]
    reference: str = Field(min_length=2, max_length=120)
    note: Optional[str] = None


@admin_router.get("/payouts/summary")
async def payouts_summary(user: dict = Depends(ADMIN_DEP)):
    """Totals card for /finance/partner-payouts."""
    tid = user["tenant_id"]
    # Promote earnings whose payable_at has passed from pending → payable.
    await db.gig_earnings.update_many(
        {"tenant_id": tid, "status": "pending",
         "payable_at": {"$lt": now_iso()}},
        {"$set": {"status": "payable"}},
    )
    today_start = datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0).isoformat()
    month_start = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    agg = {
        "total_today": 0.0, "payable_now": 0.0, "paid_month": 0.0,
        "pending": 0.0, "partner_count": 0,
    }
    async for r in db.gig_earnings.find(
        {"tenant_id": tid, "created_at": {"$gte": month_start}},
        {"_id": 0, "status": 1, "estimated_earning": 1,
         "partner_id": 1, "created_at": 1},
    ):
        amt = float(r.get("estimated_earning") or 0)
        if r.get("created_at", "") >= today_start:
            agg["total_today"] += amt
        if r.get("status") == "payable":
            agg["payable_now"] += amt
        elif r.get("status") == "paid":
            agg["paid_month"] += amt
        elif r.get("status") == "pending":
            agg["pending"] += amt
    agg["partner_count"] = len(await db.gig_partners.distinct(
        "id", {"tenant_id": tid, "status": "active"}))
    for k in ("total_today", "payable_now", "paid_month", "pending"):
        agg[k] = round(agg[k], 2)
    return agg


@admin_router.get("/payouts")
async def payouts_list(status: Optional[str] = None,
                         partner_id: Optional[str] = None,
                         user: dict = Depends(ADMIN_DEP)):
    tid = user["tenant_id"]
    q = {"tenant_id": tid}
    if status:
        q["status"] = status
    if partner_id:
        q["partner_id"] = partner_id
    rows = await db.gig_earnings.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(5000)
    # Group by partner for the dashboard table
    by_partner: dict = {}
    for r in rows:
        pid = r["partner_id"]
        g = by_partner.setdefault(pid, {
            "partner_id": pid, "partner_name": r.get("partner_name"),
            "orders": 0, "pending": 0.0, "payable": 0.0, "paid": 0.0,
            "earnings": [],
        })
        amt = float(r.get("estimated_earning") or 0)
        g["orders"] += 1
        if r.get("status") == "pending":
            g["pending"] += amt
        elif r.get("status") == "payable":
            g["payable"] += amt
        elif r.get("status") == "paid":
            g["paid"] += amt
        g["earnings"].append(r)
    for g in by_partner.values():
        g["pending"] = round(g["pending"], 2)
        g["payable"] = round(g["payable"], 2)
        g["paid"] = round(g["paid"], 2)
    return list(by_partner.values())


@admin_router.post("/payouts/mark-paid")
async def mark_paid(body: MarkPaidIn, user: dict = Depends(ADMIN_DEP)):
    tid = user["tenant_id"]
    now = now_iso()
    r = await db.gig_earnings.update_many(
        {"tenant_id": tid, "id": {"$in": body.earning_ids},
         "status": {"$in": ["payable", "pending"]}},
        {"$set": {"status": "paid", "paid_at": now,
                   "paid_reference": body.reference,
                   "paid_note": body.note,
                   "paid_by": user["id"]}},
    )
    await audit(tid, user["id"], "gig.payout.mark-paid",
                 "bulk", meta={"count": r.modified_count,
                                 "reference": body.reference})
    return {"ok": True, "updated": r.modified_count}


@admin_router.get("/payouts/export.csv")
async def payouts_export(user: dict = Depends(ADMIN_DEP)):
    import csv, io
    tid = user["tenant_id"]
    rows = await db.gig_earnings.find({"tenant_id": tid},
                                          {"_id": 0}).sort(
                                            "created_at", -1).to_list(50000)
    buf = io.StringIO()
    w = SafeCsvWriter(buf)
    w.writerow(["created_at", "partner_name", "sr_id", "distance_km",
                 "estimated_earning", "status", "paid_at", "paid_reference"])
    for r in rows:
        w.writerow([
            r.get("created_at", ""), r.get("partner_name", ""),
            r.get("sr_id", ""), r.get("distance_km", ""),
            r.get("estimated_earning", ""), r.get("status", ""),
            r.get("paid_at", ""), r.get("paid_reference", ""),
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]), media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="gig-payouts.csv"'},
    )


# ============================================================
# Ratings (bi-directional)
# ============================================================
class RatingIn(BaseModel):
    sr_id: str
    stars: int = Field(ge=1, le=5)
    comment: Optional[str] = Field(default=None, max_length=500)


@app_router.post("/ratings/customer")
async def rate_customer(body: RatingIn, gp: dict = Depends(get_current_gig_partner)):
    """Partner rates the customer after a completed SR."""
    sr = await db.service_requests.find_one(
        {"id": body.sr_id, "gig_partner_id": gp["id"]}, {"_id": 0},
    )
    if not sr:
        raise HTTPException(404, "SR not found")
    await db.gig_ratings.insert_one({
        "id": new_id(), "tenant_id": gp["tenant_id"],
        "direction": "partner_to_customer",
        "sr_id": body.sr_id, "partner_id": gp["id"],
        "customer_id": sr.get("customer_id"),
        "stars": body.stars, "comment": body.comment,
        "ts": now_iso(),
    })
    return {"ok": True}


# Called by the admin or customer app once the SR is completed.
class CustomerRatingIn(RatingIn):
    pass


# This endpoint runs under the admin router so admin can rate on behalf
# of the customer. The customer app also hits a mirrored endpoint via
# /me/service-requests/{id}/rate-partner (NOT built here — Phase 1
# surface delegates to admin for simplicity).
@admin_router.post("/{pid}/ratings")
async def admin_rate_partner(pid: str, body: RatingIn,
                                user: dict = Depends(ADMIN_DEP)):
    settings = await get_settings(user["tenant_id"])
    sr = await db.service_requests.find_one(
        {"id": body.sr_id, "tenant_id": user["tenant_id"],
         "gig_partner_id": pid}, {"_id": 0},
    )
    if not sr:
        raise HTTPException(404, "SR not found or partner mismatch")
    await db.gig_ratings.insert_one({
        "id": new_id(), "tenant_id": user["tenant_id"],
        "direction": "customer_to_partner",
        "sr_id": body.sr_id, "partner_id": pid,
        "customer_id": sr.get("customer_id"),
        "stars": body.stars, "comment": body.comment,
        "ts": now_iso(), "recorded_by": user["id"],
    })
    gp = await db.gig_partners.find_one({"id": pid}, {"_id": 0})
    new_sum = (gp.get("rating_sum") or 0) + body.stars
    new_cnt = (gp.get("rating_count") or 0) + 1
    new_avg = round(new_sum / new_cnt, 2) if new_cnt else None
    patch = {"rating_sum": new_sum, "rating_count": new_cnt,
             "rating_avg": new_avg}
    # Auto-suspend floor check
    if (new_cnt >= settings["rating_floor_window_orders"]
            and new_avg is not None
            and new_avg < settings["rating_floor"]):
        patch["status"] = "suspended"
        patch["duty_status"] = "off"
        patch["suspended_reason"] = f"Auto: rating {new_avg} < {settings['rating_floor']}"
        patch["suspended_at"] = now_iso()
    await db.gig_partners.update_one({"id": pid}, {"$set": patch})
    return {"ok": True, "rating_avg": new_avg,
             "suspended": patch.get("status") == "suspended"}
