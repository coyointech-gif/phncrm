"""Quick health sign-up: name + phone (+ email) + passcode → phone OTP → location → Health-only access.
Full profile (current registration form) unlocks waste-management services after office approval."""
import os
import re
import secrets
from datetime import datetime, timezone, timedelta
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, audit, hash_password, create_customer_token, get_current_customer
from customer_routes import (CustomerIn, normalize_phone, normalize_email, normalize_name, _ensure_unique_phone,
                             _build_normalized_and_detect, _resolve_lsgd_name, generate_customer_code, _auto_map_zone)

router = APIRouter(tags=["quick-signup"])
HEALTH_ONLY = "health_only"
LABELS = ("home", "hostel", "office", "clinic", "commercial", "custom")


def _tid(request: Request) -> str:
    return request.headers.get("X-Tenant-Id") or os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")


def _phone10(p: str) -> str:
    d = re.sub(r"\D", "", p or "")
    if len(d) == 12 and d.startswith("91"):
        d = d[2:]
    elif len(d) == 11 and d.startswith("0"):
        d = d[1:]
    if not re.fullmatch(r"[6-9]\d{9}", d):
        raise HTTPException(400, "Enter a valid 10-digit mobile number")
    return d


def _check_pin(pin: str):
    if not re.fullmatch(r"\d{6}", pin or ""):
        raise HTTPException(400, "Passcode must be exactly 6 digits")
    if re.fullmatch(r"(\d)\1{5}", pin) or pin in ("123456", "654321"):
        raise HTTPException(400, "Please pick a less predictable passcode")


def _clean_email(e: Optional[str]) -> Optional[str]:
    e = (e or "").strip()
    if e and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", e):
        raise HTTPException(400, "Enter a valid email or leave it empty")
    return e or None


async def _ensure_new_phone(tid: str, phone: str):
    try:
        await _ensure_unique_phone(tid, normalize_phone(phone))
    except HTTPException:
        raise HTTPException(409, {"code": "phone_already_registered",
                                  "message": "This number already has an account. Please log in.",
                                  "login_url": "/me/login"})


def customer_payload(c: dict) -> dict:
    return {
        "id": c["id"], "name": c["name"], "phone": c["phone"], "email": c.get("email"),
        "address": c.get("address", ""), "zone_id": c.get("zone_id"), "ward_id": c.get("ward_id"),
        "latitude": c.get("latitude"), "longitude": c.get("longitude"),
        "customer_type": c.get("customer_type", "residential"),
        "service_frequency": c.get("service_frequency", "weekly"),
        "status": c.get("status") or "pending_verification", "customer_code": c.get("customer_code"),
        "saved_places": c.get("saved_places") or [],
        "default_place_id": c.get("default_place_id"),
    }


class QuickOtpIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    phone: str
    email: Optional[str] = None
    pin: str


class QuickVerifyIn(QuickOtpIn):
    otp: str = Field(min_length=6, max_length=6)


@router.post("/public/quick-signup/otp")
async def quick_otp(body: QuickOtpIn, request: Request):
    tid = _tid(request)
    phone = _phone10(body.phone)
    _check_pin(body.pin)
    email = _clean_email(body.email)
    await _ensure_new_phone(tid, phone)
    prev = await db.otps.find_one({"tenant_id": tid, "phone": phone, "purpose": "quick_signup"}, {"_id": 0})
    if prev and prev.get("created_at", "") > (datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat():
        raise HTTPException(429, "Please wait 30 seconds before asking for a new code")
    otp = f"{secrets.randbelow(1_000_000):06d}"
    await db.otps.update_one({"tenant_id": tid, "phone": phone},
                             {"$set": {"tenant_id": tid, "phone": phone, "otp": otp, "purpose": "quick_signup",
                                       "attempts": 0, "created_at": now_iso()}}, upsert=True)
    from sms_gateway import deliver_otp
    return {"sent": True, **await deliver_otp(tid, phone, otp, "quick_signup", email)}


@router.post("/public/quick-signup/verify")
async def quick_verify(body: QuickVerifyIn, request: Request):
    tid = _tid(request)
    phone = _phone10(body.phone)
    _check_pin(body.pin)
    email = _clean_email(body.email)
    doc = await db.otps.find_one({"tenant_id": tid, "phone": phone, "purpose": "quick_signup"}, {"_id": 0})
    if not doc or doc.get("created_at", "") < (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat():
        raise HTTPException(400, "Code expired — tap Resend code")
    if (doc.get("attempts") or 0) >= 5:
        raise HTTPException(429, "Too many wrong codes — tap Resend code")
    if not secrets.compare_digest(doc.get("otp", ""), body.otp):
        await db.otps.update_one({"tenant_id": tid, "phone": phone}, {"$inc": {"attempts": 1}})
        raise HTTPException(400, "Wrong code — please check and try again")
    await _ensure_new_phone(tid, phone)
    now = now_iso()
    cust = {
        "id": new_id(), "tenant_id": tid, "name": body.name.strip(), "phone": phone, "email": email,
        "phone_normalized": normalize_phone(phone), "email_normalized": normalize_email(email),
        "name_normalized": normalize_name(body.name), "status": HEALTH_ONLY, "profile_complete": False,
        "source": "quick_signup", "registration_source": "direct", "registered_by_type": "self",
        "registered_by_name": body.name.strip(), "customer_type": "residential", "service_frequency": "on_demand",
        "address": "", "latitude": None, "longitude": None, "saved_places": [], "phone_verified_at": now,
        "pin_hash": hash_password(body.pin), "created_at": now, "registered_at": now,
    }
    await db.customers.insert_one(cust)
    await db.otps.delete_one({"tenant_id": tid, "phone": phone})
    await audit(tid, "public", "customer.quick_signup", cust["id"], meta={"phone": phone})
    return {"token": create_customer_token(cust["id"], phone, tid), "has_pin": True, "customer": customer_payload(cust)}


class PlaceIn(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    address: str = Field(default="", max_length=400)
    label: str
    custom_label: Optional[str] = Field(default=None, max_length=40)
    make_default: bool = False


def _places_out(c: dict) -> dict:
    places = c.get("saved_places") or []
    did = c.get("default_place_id")
    if places and not any(p["id"] == did for p in places):
        did = places[0]["id"]
    return {"places": places, "default_place_id": did}


async def _apply_default(cust: dict, place: dict) -> dict:
    upd = {"default_place_id": place["id"]}
    # Verified waste-service customers keep the office-verified pickup address; health-only ones follow the default.
    if cust.get("status") == HEALTH_ONLY or cust.get("latitude") is None:
        upd.update(latitude=place["latitude"], longitude=place["longitude"],
                   address=place.get("address") or cust.get("address", ""))
    return upd


@router.get("/me/saved-places")
async def list_places(cust: dict = Depends(get_current_customer)):
    return _places_out(cust)


@router.post("/me/saved-places")
async def save_place(body: PlaceIn, cust: dict = Depends(get_current_customer)):
    if body.label not in LABELS:
        raise HTTPException(400, "Pick Home, Hostel, Office, Clinic, Commercial or a custom name")
    name = (body.custom_label or "").strip() if body.label == "custom" else body.label.title()
    if not name:
        raise HTTPException(400, "Type a name for this place")
    place = {"id": new_id(), "label": body.label, "name": name, "latitude": body.latitude,
             "longitude": body.longitude, "address": body.address.strip(), "created_at": now_iso()}
    old = cust.get("saved_places") or []
    replaced = next((p for p in old if p.get("name", "").lower() == name.lower()), None)
    places = [p for p in old if p is not replaced] + [place]
    if len(places) > 10:  # keep the default when trimming the oldest
        keep = cust.get("default_place_id")
        drop = next((p for p in places if p["id"] != keep), None)
        places = [p for p in places if p is not drop]
    upd = {"saved_places": places}
    if body.make_default or not old or (replaced and replaced["id"] == cust.get("default_place_id")):
        upd.update(await _apply_default(cust, place))
    await db.customers.update_one({"id": cust["id"], "tenant_id": cust["tenant_id"]}, {"$set": upd})
    fresh = await db.customers.find_one({"id": cust["id"]}, {"_id": 0})
    return {"place": place, **_places_out(fresh), "customer": customer_payload(fresh)}


@router.post("/me/saved-places/{pid}/default")
async def set_default_place(pid: str, cust: dict = Depends(get_current_customer)):
    place = next((p for p in cust.get("saved_places") or [] if p["id"] == pid), None)
    if not place:
        raise HTTPException(404, "Saved place not found")
    await db.customers.update_one({"id": cust["id"], "tenant_id": cust["tenant_id"]},
                                  {"$set": await _apply_default(cust, place)})
    fresh = await db.customers.find_one({"id": cust["id"]}, {"_id": 0})
    return {**_places_out(fresh), "customer": customer_payload(fresh)}


@router.delete("/me/saved-places/{pid}")
async def delete_place(pid: str, cust: dict = Depends(get_current_customer)):
    places = cust.get("saved_places") or []
    if not any(p["id"] == pid for p in places):
        raise HTTPException(404, "Saved place not found")
    rest = [p for p in places if p["id"] != pid]
    upd = {"saved_places": rest}
    if cust.get("default_place_id") == pid:
        upd.update(await _apply_default(cust, rest[0]) if rest else {"default_place_id": None})
    await db.customers.update_one({"id": cust["id"], "tenant_id": cust["tenant_id"]}, {"$set": upd})
    fresh = await db.customers.find_one({"id": cust["id"]}, {"_id": 0})
    return {**_places_out(fresh), "customer": customer_payload(fresh)}


REMINDER_EVERY_DAYS = 3
REMINDER_MAX = 5


@router.get("/me/profile-reminder")
async def profile_reminder(cust: dict = Depends(get_current_customer)):
    """Pop-up reminder for quick sign-ups: every 3 days after sign-up, up to 5 times, until the profile is complete."""
    if cust.get("status") != HEALTH_ONLY:
        return {"show": False}
    shown = cust.get("profile_reminders") or []
    if len(shown) >= REMINDER_MAX:
        return {"show": False}
    since = shown[-1] if shown else cust.get("created_at")
    try:
        due = datetime.fromisoformat(since) + timedelta(days=REMINDER_EVERY_DAYS)
    except (TypeError, ValueError):
        due = datetime.now(timezone.utc)
    if due.tzinfo is None:
        due = due.replace(tzinfo=timezone.utc)
    return {"show": datetime.now(timezone.utc) >= due, "number": len(shown) + 1, "max": REMINDER_MAX}


@router.post("/me/profile-reminder/seen")
async def profile_reminder_seen(cust: dict = Depends(get_current_customer)):
    if cust.get("status") == HEALTH_ONLY:
        await db.customers.update_one({"id": cust["id"], "tenant_id": cust["tenant_id"]},
                                      {"$push": {"profile_reminders": now_iso()}})
    return {"ok": True}


class CompleteProfileIn(CustomerIn):
    haritha_mithram_id: Optional[str] = None
    waste_types: List[str] = []


@router.post("/me/complete-profile")
async def complete_profile(body: CompleteProfileIn, cust: dict = Depends(get_current_customer)):
    """Quick sign-up customer fills the full registration form → pending office approval (current flow)."""
    if cust.get("status") != HEALTH_ONLY:
        raise HTTPException(400, "Your profile is already complete")
    tid = cust["tenant_id"]
    body.phone = cust["phone"]
    norm, _hard, soft = await _build_normalized_and_detect(tid, body, exclude_id=cust["id"])
    code = await generate_customer_code(tid, await _resolve_lsgd_name(tid, body.lsgd_id))
    zone_id = await _auto_map_zone(tid, body.ward_id) if body.ward_id else None
    patch = body.model_dump(exclude={"phone", "zone_id"})
    patch.update(norm)
    patch.update({
        "customer_code": code, "zone_id": zone_id, "status": "pending_verification", "profile_complete": True,
        "profile_completed_at": now_iso(),
        "duplicate_flag": {"hard": False, "soft": soft["matched"], "soft_matches": [
            {"id": m["id"], "name": m.get("name"), "customer_code": m.get("customer_code"),
             "reasons": m.get("reasons", []), "similarity": m.get("similarity")} for m in soft.get("matches", [])]},
    })
    await db.customers.update_one({"id": cust["id"], "tenant_id": tid}, {"$set": patch})
    await audit(tid, cust["id"], "customer.profile_completed", cust["id"])
    fresh = await db.customers.find_one({"id": cust["id"]}, {"_id": 0})
    return {"customer": customer_payload(fresh)}
