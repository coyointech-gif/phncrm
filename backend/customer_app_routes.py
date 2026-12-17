"""Customer-side Mobile Dashboard APIs: OTP login, profile, bookings, tracking, dues, certificates."""
import re
import io
import asyncio
import os
import secrets
from datetime import datetime, timezone
from math import atan2, cos, radians, sin, sqrt
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from core import (
    db, audit, new_id, now_iso, create_customer_token, get_current_customer,
)
from pdf_service import generate_invoice_pdf
from certificates_routes import _render_cert_pdf

router = APIRouter(tags=["customer-app"])

WEEKDAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _default_tenant(request: Request) -> str:
    return request.headers.get("X-Tenant-Id") or os.environ.get(
        "DEFAULT_TENANT_ID", "tenant_rescigo_default"
    )


# ---------------- Models ----------------
class OTPRequestIn(BaseModel):
    phone: str = Field(min_length=6, max_length=20)


class OTPVerifyIn(BaseModel):
    phone: str
    otp: str


# Iter 138 — Customer PIN login (post-registration). OTP is retained
# only for registration + PIN reset. Everyday login uses PIN.
class PinLoginIn(BaseModel):
    phone: str
    pin: str = Field(min_length=6, max_length=6)


class PinSetIn(BaseModel):
    phone: str
    otp: str  # must match a verified OTP for this phone (reset flow)
    new_pin: str = Field(min_length=6, max_length=6)


class PickupRequestIn(BaseModel):
    waste_type_ids: list[str] = []
    preferred_date: Optional[str] = None  # YYYY-MM-DD
    preferred_slot: Optional[str] = "anytime"  # morning, afternoon, evening, anytime
    notes: str = ""


# ---------------- Auth: Login OTP for existing customer ----------------
@router.get("/public/catalog")
async def public_catalog(request: Request):
    """Public lightweight catalog for customer app (waste types for pickup form)."""
    tid = _default_tenant(request)
    waste_types = await db.waste_types.find(
        {"status": {"$ne": "inactive"}, "tenant_id": tid}, {"_id": 0, "id": 1, "waste_name": 1, "category": 1, "co2_factor": 1}
    ).to_list(100)
    # normalise to `name` for the customer app
    for w in waste_types:
        w["name"] = w.pop("waste_name", w.get("category", "Item"))
    return {"waste_types": waste_types}


_LOGIN_OK_STATUSES = ("approved", "active", "pending", "pending_verification", "rejected", "health_only")


def _normalize_phone(p: str) -> str:
    """Strip non-digits and keep the last 10 digits for canonical match."""
    import re as _re
    digits = _re.sub(r"\D", "", p or "")
    return digits[-10:] if len(digits) >= 10 else digits


def _phone_query(tenant_id: str, phone: str) -> dict:
    """Build a Mongo query that matches a phone regardless of stored format
    (handles `94466 13341`, `+91 94466-13341`, `9446613341`, etc.)."""
    import re as _re
    digits = _normalize_phone(phone)
    if not digits or len(digits) < 7:
        return {"tenant_id": tenant_id, "phone": phone}
    # Match any phone whose stripped digits END with the input digits.
    pattern = r".*" + r"\D*".join(digits) + r"$"
    return {"tenant_id": tenant_id,
            "phone": {"$regex": pattern}}


@router.post("/public/customer/login/otp")
async def login_otp(body: OTPRequestIn, request: Request):
    tenant_id = _default_tenant(request)
    customer = await db.customers.find_one(_phone_query(tenant_id, body.phone), {"_id": 0})
    if not customer:
        raise HTTPException(404, "No account found for this phone")
    if customer.get("status") not in _LOGIN_OK_STATUSES:
        raise HTTPException(403, f"Account is {customer.get('status', 'pending')} — please contact support")
    otp = "".join(str(secrets.randbelow(10)) for _ in range(6))
    # Store OTP keyed against the *canonical* stored phone so verify can match.
    canonical_phone = customer["phone"]
    await db.otps.update_one(
        {"tenant_id": tenant_id, "phone": canonical_phone},
        {"$set": {"tenant_id": tenant_id, "phone": canonical_phone, "otp": otp,
                  "purpose": "login", "created_at": now_iso()}},
        upsert=True,
    )
    from sms_gateway import deliver_otp
    return {"sent": True, **await deliver_otp(tenant_id, canonical_phone, otp, "customer_login", customer.get("email"))}


@router.post("/public/customer/login/verify")
async def login_verify(body: OTPVerifyIn, request: Request):
    tenant_id = _default_tenant(request)
    customer = await db.customers.find_one(_phone_query(tenant_id, body.phone), {"_id": 0})
    if not customer:
        raise HTTPException(404, "Customer not found")
    canonical_phone = customer["phone"]
    doc = await db.otps.find_one({"tenant_id": tenant_id, "phone": canonical_phone}, {"_id": 0})
    if not doc or doc.get("otp") != body.otp:
        raise HTTPException(400, "Invalid OTP")
    if customer.get("status") not in _LOGIN_OK_STATUSES:
        raise HTTPException(403, "Account not approved")
    await db.otps.delete_one({"tenant_id": tenant_id, "phone": canonical_phone})
    token = create_customer_token(customer["id"], customer["phone"], tenant_id)
    await audit(tenant_id, customer["id"], "customer.login", meta={"phone": body.phone})
    return {
        "token": token,
        # Iter 138 — tell the UI if this account still needs to set a PIN.
        # If false the client shows an inline "Set passcode" step before
        # entering the app.
        "has_pin": bool(customer.get("pin_hash")),
        "customer": {
            "id": customer["id"], "name": customer["name"], "phone": customer["phone"],
            "email": customer.get("email"), "address": customer.get("address", ""),
            "zone_id": customer.get("zone_id"), "ward_id": customer.get("ward_id"),
            "latitude": customer.get("latitude"), "longitude": customer.get("longitude"),
            "customer_type": customer.get("customer_type", "residential"),
            "service_frequency": customer.get("service_frequency", "weekly"),
            # Iter 220 — surface verification status so the customer app
            # can gate the Hygiene module for pending / rejected users.
            "status": customer.get("status") or "pending_verification",
            "customer_code": customer.get("customer_code"),
        },
    }


# ─────────────────────────────────────────────────────────────
# Iter 138 — PIN-based customer login (post-registration everyday flow)
# ─────────────────────────────────────────────────────────────

@router.post("/public/customer/login/pin")
async def login_pin(body: PinLoginIn, request: Request):
    """Everyday customer login. Uses the 6-digit passcode set during
    registration. OTP is reserved for account creation + PIN reset."""
    tenant_id = _default_tenant(request)
    customer = await db.customers.find_one(_phone_query(tenant_id, body.phone), {"_id": 0})
    if not customer:
        raise HTTPException(404, "No account found for this phone")
    if customer.get("status") not in _LOGIN_OK_STATUSES:
        raise HTTPException(403, f"Account is {customer.get('status', 'pending')} — please contact support")
    if not customer.get("pin_hash"):
        # Older accounts registered before PIN was mandatory — nudge them
        # through the OTP flow and then set-a-PIN screen.
        raise HTTPException(409, {
            "code": "no_pin_set",
            "message": "This account was registered before PIN login. Login with OTP once and set a passcode.",
        })
    from core import verify_password
    if not verify_password(body.pin, customer["pin_hash"]):
        await audit(tenant_id, customer["id"], "customer.login_pin_failed",
                    meta={"phone": body.phone})
        raise HTTPException(401, "Incorrect passcode")
    token = create_customer_token(customer["id"], customer["phone"], tenant_id)
    await audit(tenant_id, customer["id"], "customer.login_pin",
                meta={"phone": body.phone})
    return {
        "token": token,
        "customer": {
            "id": customer["id"], "name": customer["name"], "phone": customer["phone"],
            "email": customer.get("email"), "address": customer.get("address", ""),
            "zone_id": customer.get("zone_id"), "ward_id": customer.get("ward_id"),
            "latitude": customer.get("latitude"), "longitude": customer.get("longitude"),
            "customer_type": customer.get("customer_type", "residential"),
            "service_frequency": customer.get("service_frequency", "weekly"),
            # Iter 220 — status for Hygiene-gate on customer app.
            "status": customer.get("status") or "pending_verification",
            "customer_code": customer.get("customer_code"),
        },
    }


class PinForgotIn(BaseModel):
    phone: str


@router.post("/public/customer/pin/forgot")
async def pin_forgot(body: PinForgotIn, request: Request):
    """Iter 138 — Forgot-passcode flow. Looks up the customer by phone,
    generates a 6-digit OTP, and sends it to their registered EMAIL
    (falls back to phone SMS gateway if no email on file). Returns the
    channel that was used so the UI can show the right hint.

    The OTP is stored via the existing `db.otps` collection keyed on the
    canonical phone — so `POST /public/customer/login/pin/reset` (which
    already accepts phone+otp+new_pin) can be reused verbatim."""
    tenant_id = _default_tenant(request)
    customer = await db.customers.find_one(_phone_query(tenant_id, body.phone), {"_id": 0})
    if not customer:
        raise HTTPException(404, "No account found for this phone")
    if customer.get("status") not in _LOGIN_OK_STATUSES:
        raise HTTPException(403, "Account not approved")
    otp = "".join(str(secrets.randbelow(10)) for _ in range(6))
    canonical_phone = customer["phone"]
    await db.otps.update_one(
        {"tenant_id": tenant_id, "phone": canonical_phone},
        {"$set": {"tenant_id": tenant_id, "phone": canonical_phone, "otp": otp,
                    "purpose": "pin_reset", "created_at": now_iso()}},
        upsert=True,
    )
    email_addr = (customer.get("email") or "").strip()
    channels = {"email": False, "mobile": False}
    email_hint = ""
    if email_addr:
        try:
            from email_service import send_email
            html = f"""
                <div style="font-family:system-ui,sans-serif;max-width:560px;margin:0 auto;padding:24px">
                  <div style="font-size:13px;letter-spacing:.18em;text-transform:uppercase;color:#5C5A55">Rescigo · Reset passcode</div>
                  <h2 style="font-family:Georgia,serif;font-size:22px;margin:8px 0 16px;color:#1A1A1A">
                    Your passcode reset code
                  </h2>
                  <div style="font-size:32px;letter-spacing:8px;font-weight:700;color:#2D5A27;
                              background:#F4F8F2;border:1px solid #E5E2D9;border-radius:8px;
                              padding:18px;text-align:center;font-family:monospace">{otp}</div>
                  <p style="color:#5C5A55;font-size:13px;line-height:1.55;margin-top:18px">
                    Enter this 6-digit code on the passcode reset page and choose a new 6-digit passcode.
                    The code expires in 10 minutes.
                  </p>
                  <p style="color:#8A8780;font-size:11px;margin-top:24px">
                    If you didn't request this, you can safely ignore this email — your existing passcode is unchanged.
                  </p>
                </div>
            """
            await send_email(
                to=email_addr,
                subject=f"Rescigo · {otp} — reset your passcode",
                html=html, template_kind="customer_pin_reset",
                tenant_id=tenant_id,
                tags=[{"name": "kind", "value": "pin_reset"}],
            )
            channels["email"] = True
            # Mask the address for privacy: rex****@example.com
            local, _, domain = email_addr.partition("@")
            masked = (local[:2] + "*" * max(1, len(local) - 2)) if local else "***"
            email_hint = f"{masked}@{domain}" if domain else email_addr
        except Exception:  # noqa: BLE001
            pass
    from sms_gateway import deliver_otp
    sms = await deliver_otp(tenant_id, canonical_phone, otp, "pin_reset")
    channels["mobile"] = "sms" in sms["sent_via"]
    await audit(tenant_id, customer["id"], "customer.pin_reset_requested",
                meta={"phone": body.phone, "email_sent": channels["email"]})
    resp = {"sent": True, "channels": channels, "email_masked": email_hint, **sms}
    if channels["email"]:
        resp.pop("dev_otp", None)
    return resp


class MePinSetIn(BaseModel):
    new_pin: str = Field(min_length=6, max_length=6)


@router.post("/me/pin/set")
async def me_pin_set(body: MePinSetIn, cust: dict = Depends(get_current_customer)):
    """Iter 138 — Authenticated PIN set. Used when an existing customer
    logs in with OTP for the first time after PIN was introduced — the
    UI asks them to set a passcode before entering the app. Also
    reusable when the customer wants to change their PIN from within
    settings."""
    new_pin = (body.new_pin or "").strip()
    if not (new_pin.isdigit() and len(new_pin) == 6):
        raise HTTPException(400, "PIN must be exactly 6 digits")
    # Reject the same trivial-weak patterns the frontend does.
    if new_pin in ("123456", "654321") or len(set(new_pin)) == 1:
        raise HTTPException(400, "Please pick a less predictable passcode")
    from core import hash_password
    await db.customers.update_one(
        {"id": cust["id"], "tenant_id": cust["tenant_id"]},
        {"$set": {"pin_hash": hash_password(new_pin), "pin_updated_at": now_iso()}},
    )
    await audit(cust["tenant_id"], cust["id"], "customer.pin_set",
                meta={"phone": cust.get("phone")})
    return {"success": True}


@router.post("/public/customer/login/pin/reset")
async def login_pin_reset(body: PinSetIn, request: Request):
    """Reset the passcode via OTP. Same OTP flow as before —
    `POST /public/customer/login/otp` sends the code, then this endpoint
    consumes it and stores a fresh `pin_hash`."""
    tenant_id = _default_tenant(request)
    customer = await db.customers.find_one(_phone_query(tenant_id, body.phone), {"_id": 0})
    if not customer:
        raise HTTPException(404, "Customer not found")
    canonical_phone = customer["phone"]
    doc = await db.otps.find_one({"tenant_id": tenant_id, "phone": canonical_phone}, {"_id": 0})
    if not doc or doc.get("otp") != body.otp:
        raise HTTPException(400, "Invalid OTP")
    new_pin = (body.new_pin or "").strip()
    if not (new_pin.isdigit() and len(new_pin) == 6):
        raise HTTPException(400, "PIN must be exactly 6 digits")
    # Iter 138 — mirror the weak-pattern guard used by /me/pin/set so
    # neither entry point can bypass password quality.
    if new_pin in ("123456", "654321") or len(set(new_pin)) == 1:
        raise HTTPException(400, "Please pick a less predictable passcode")
    from core import hash_password
    await db.customers.update_one(
        {"id": customer["id"], "tenant_id": tenant_id},
        {"$set": {"pin_hash": hash_password(new_pin), "pin_updated_at": now_iso()}},
    )
    await db.otps.delete_one({"tenant_id": tenant_id, "phone": canonical_phone})
    await audit(tenant_id, customer["id"], "customer.pin_reset",
                meta={"phone": body.phone})
    return {"success": True}


# ---------------- Profile ----------------
@router.get("/me")
async def me(cust: dict = Depends(get_current_customer)):
    """Return the customer's full profile with resolved location names + schedule."""
    tid = cust["tenant_id"]
    loc_ids = [cust.get(k) for k in ("state_id", "district_id",
                                       "lsgd_id", "ward_id") if cust.get(k)]
    by_id = {}
    if loc_ids:
        rows = await db.locations.find(
            {"tenant_id": tid, "id": {"$in": loc_ids}},
            {"_id": 0, "id": 1, "name": 1},
        ).to_list(20)
        by_id = {r["id"]: r["name"] for r in rows}
    zone_name = None
    if cust.get("zone_id"):
        z = await db.health_zones.find_one(
            {"id": cust["zone_id"], "tenant_id": tid}, {"_id": 0, "name": 1})
        if z:
            zone_name = z.get("name")
    return {
        "id": cust["id"], "name": cust["name"],
        "customer_code": cust.get("customer_code"),
        "phone": cust["phone"],
        "alternate_phone": cust.get("alternate_phone"),
        "email": cust.get("email"),
        "address": cust.get("address", ""),
        "landmark": cust.get("landmark", ""),
        "house_no": cust.get("house_no", ""),
        "house_name": cust.get("house_name", ""),
        "state_id": cust.get("state_id"),
        "state_name": by_id.get(cust.get("state_id")),
        "district_id": cust.get("district_id"),
        "district_name": by_id.get(cust.get("district_id")),
        "lsgd_id": cust.get("lsgd_id"),
        "lsgd_name": by_id.get(cust.get("lsgd_id")),
        "ward_id": cust.get("ward_id"),
        "ward_name": by_id.get(cust.get("ward_id")),
        "zone_id": cust.get("zone_id"),
        "zone_name": zone_name,
        "haritha_mithram_id": cust.get("haritha_mithram_id"),
        "latitude": cust.get("latitude"), "longitude": cust.get("longitude"),
        "customer_type": cust.get("customer_type"),
        "service_frequency": cust.get("service_frequency"),
        "vehicle_access": cust.get("vehicle_access", False),
        "vehicle_type": cust.get("vehicle_type"),
        "waste_types": cust.get("waste_types", []),
        "primary_waste_types": cust.get("primary_waste_types", []),
        "auto_schedule_frequency": cust.get("auto_schedule_frequency", "on_demand"),
        "auto_schedule_package_id": cust.get("auto_schedule_package_id"),
        "package_id": cust.get("package_id"),
        "package_assigned": bool(cust.get("package_id") and await db.packages.find_one(
            {"id": cust["package_id"], "tenant_id": tid, "status": {"$ne": "inactive"}}, {"_id": 1})),
        "status": cust.get("status"),
        "profile_complete": cust.get("status") != "health_only",
        "saved_places": cust.get("saved_places") or [],
        "service_status": cust.get("service_status", "active"),
        "created_at": cust.get("created_at"),
    }


class CustomerProfileUpdateIn(BaseModel):
    name: Optional[str] = None
    alternate_phone: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None
    landmark: Optional[str] = None
    house_no: Optional[str] = None
    house_name: Optional[str] = None
    haritha_mithram_id: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    vehicle_access: Optional[bool] = None
    vehicle_type: Optional[str] = None
    # Iter 73 — customer can update their declared primary waste (D-BMW).
    primary_waste_types: Optional[List[str]] = None
    # Iter 75 — auto-schedule preference. One of:
    #   on_demand | weekly | alt_weekly | monthly
    # Combined with auto_schedule_package_id: which package to auto-book
    # every cycle. When on_demand, no auto-creation ever happens.
    auto_schedule_frequency: Optional[str] = None
    auto_schedule_package_id: Optional[str] = None


@router.put("/me")
async def update_me(body: CustomerProfileUpdateIn,
                     cust: dict = Depends(get_current_customer)):
    """Customers can edit their own profile (limited safe fields).
    Anything that affects billing / zone / status is admin-only on purpose."""
    update = {k: v for k, v in body.model_dump(exclude_unset=True).items()
                if v is not None or k in ("alternate_phone", "email",
                                            "landmark", "house_name",
                                            "haritha_mithram_id")}
    if not update:
        return {"updated": 0}
    # Iter 75 — normalise + validate auto-schedule frequency.
    if "auto_schedule_frequency" in update:
        freq = (update["auto_schedule_frequency"] or "").strip().lower() or "on_demand"
        if freq not in ("on_demand", "weekly", "alt_weekly", "monthly"):
            raise HTTPException(
                400,
                "auto_schedule_frequency must be one of: on_demand, "
                "weekly, alt_weekly, monthly.",
            )
        update["auto_schedule_frequency"] = freq
    update["updated_at"] = now_iso()
    await db.customers.update_one(
        {"id": cust["id"], "tenant_id": cust["tenant_id"]},
        {"$set": update},
    )
    # Sync addr / coords to active service requests + tasks (same logic as admin path)
    addr_changed = any(k in update for k in
                        ("address", "landmark", "house_no", "house_name",
                          "latitude", "longitude"))
    if addr_changed:
        await db.service_requests.update_many(
            {"tenant_id": cust["tenant_id"], "customer_id": cust["id"],
              "status": {"$in": ["NEW", "QUOTED", "APPROVED",
                                  "SCHEDULED", "IN_PROGRESS"]}},
            {"$set": {
                "customer_address": update.get("address", cust.get("address")),
                "customer_latitude": update.get("latitude", cust.get("latitude")),
                "customer_longitude": update.get("longitude", cust.get("longitude")),
                "address_synced_at": now_iso(),
            }},
        )
    await audit(cust["tenant_id"], cust["id"], "customer.self_update",
                cust["id"], meta={"fields": list(update.keys())})
    return {"updated": 1, "fields": list(update.keys())}


# ---------------- Dashboard summary ----------------
@router.get("/me/dues")
async def me_dues(cust: dict = Depends(get_current_customer)):
    from service_delay import customer_due
    return await customer_due(cust["tenant_id"], cust["id"])


@router.get("/me/summary")
async def summary(cust: dict = Depends(get_current_customer)):
    tid = cust["tenant_id"]
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    dues = await db.invoices.aggregate([
        {"$match": {"tenant_id": tid, "customer_id": cust["id"], "payment_status": "unpaid"}},
        {"$group": {"_id": None, "amount": {"$sum": "$total"}, "count": {"$sum": 1}}},
    ]).to_list(1)
    dues_amount = dues[0]["amount"] if dues else 0
    dues_count = dues[0]["count"] if dues else 0

    co2_pipeline = [
        {"$match": {"tenant_id": tid, "customer_id": cust["id"]}},
        {"$group": {"_id": None, "kg": {"$sum": "$weight_kg"},
                    "co2": {"$sum": "$co2_kg"}, "bags": {"$sum": 1}}},
    ]
    co2_rows = await db.qr_bags.aggregate(co2_pipeline).to_list(1)
    total_kg = co2_rows[0]["kg"] if co2_rows else 0
    total_co2 = co2_rows[0]["co2"] if co2_rows else 0
    total_bags = co2_rows[0]["bags"] if co2_rows else 0

    next_task = await db.tasks.find_one(
        {"tenant_id": tid, "customer_id": cust["id"],
         "status": {"$in": ["pending", "in_progress"]},
         "date": {"$gte": today}},
        {"_id": 0}, sort=[("date", 1)],
    )
    completed_tasks = await db.tasks.count_documents(
        {"tenant_id": tid, "customer_id": cust["id"], "status": "completed"}
    )
    open_tickets = await db.tickets.count_documents(
        {"tenant_id": tid, "customer_id": cust["id"],
         "status": {"$in": ["open", "in_progress"]}}
    )
    certs = await db.certificates.count_documents(
        {"tenant_id": tid, "customer_id": cust["id"]}
    )

    # Wallet + reward balances — shown on dashboard's wallet strip
    cust_doc = await db.customers.find_one(
        {"id": cust["id"], "tenant_id": tid},
        {"_id": 0, "wallet_balance": 1, "reward_wallet": 1},
    ) or {}
    wallet_balance = round(float(cust_doc.get("wallet_balance") or 0), 2)
    rw = cust_doc.get("reward_wallet") or {}
    reward_available = float(rw.get("available") or 0)

    return {
        "dues": {"amount": round(dues_amount, 2), "count": dues_count},
        "impact": {"kg": round(total_kg, 2), "co2_kg": round(total_co2, 2),
                    "bags": total_bags},
        "next_task": next_task,
        "completed_tasks": completed_tasks,
        "open_tickets": open_tickets,
        "certificates": certs,
        "wallet": wallet_balance,
        "rewards": reward_available,
    }


# ---------------- Schedule ----------------
@router.get("/me/schedule")
async def my_schedule(cust: dict = Depends(get_current_customer)):
    tid = cust["tenant_id"]
    q: dict = {"tenant_id": tid}
    ors = []
    if cust.get("zone_id"):
        ors.append({"zone_id": cust["zone_id"]})
    if cust.get("ward_id"):
        ors.append({"ward_id": cust["ward_id"]})
    if ors:
        q["$or"] = ors
    schedules = await db.collection_schedules.find(q, {"_id": 0}).to_list(50)

    # next 14-day projection
    today = datetime.now(timezone.utc)
    upcoming = []
    for i in range(0, 14):
        d = today.replace(hour=0, minute=0, second=0, microsecond=0)
        d_date = d.fromordinal(today.toordinal() + i)
        wd = WEEKDAY_NAMES[d_date.weekday()]
        for s in schedules:
            days = [x.lower() for x in s.get("days", [])]
            if wd in days:
                upcoming.append({
                    "date": d_date.strftime("%Y-%m-%d"),
                    "weekday": wd,
                    "start_time": s.get("start_time"),
                    "end_time": s.get("end_time"),
                    "zone_id": s.get("zone_id"),
                })
                break  # first match per date
    return {"schedules": schedules, "upcoming": upcoming}


# ---------------- Special Collection Dates (customer view) ----------------
@router.get("/me/special-collection-dates")
async def my_special_collection_dates(cust: dict = Depends(get_current_customer)):
    """Upcoming special collection days that apply to this customer's zone /
    LSGD / district (used by the customer dashboard card)."""
    from master_routes import get_customer_special_dates
    rows = await get_customer_special_dates(cust["tenant_id"], cust["id"],
                                              upcoming_only=True)
    return {"rules": rows}



# ---------------- Pickup requests ----------------
@router.post("/me/pickup-requests")
async def create_pickup(body: PickupRequestIn, cust: dict = Depends(get_current_customer)):
    if cust.get("status") == "health_only":
        raise HTTPException(403, "Complete your profile to use waste-management services")
    doc = {
        "id": new_id(),
        "tenant_id": cust["tenant_id"],
        "customer_id": cust["id"],
        "customer_snapshot": {"name": cust["name"], "phone": cust["phone"],
                              "address": cust.get("address", "")},
        "zone_id": cust.get("zone_id"),
        "ward_id": cust.get("ward_id"),
        "latitude": cust.get("latitude"),
        "longitude": cust.get("longitude"),
        "waste_type_ids": body.waste_type_ids,
        "preferred_date": body.preferred_date,
        "preferred_slot": body.preferred_slot,
        "notes": body.notes,
        "status": "pending",  # pending, accepted, assigned, completed, cancelled
        "created_at": now_iso(),
    }
    await db.pickup_requests.insert_one(doc)
    await audit(cust["tenant_id"], cust["id"], "customer.pickup.request", doc["id"])
    doc.pop("_id", None)
    return doc


@router.get("/me/pickup-requests")
async def list_pickups(cust: dict = Depends(get_current_customer)):
    return await db.pickup_requests.find(
        {"tenant_id": cust["tenant_id"], "customer_id": cust["id"]},
        {"_id": 0},
    ).sort("created_at", -1).to_list(100)


@router.delete("/me/pickup-requests/{rid}")
async def cancel_pickup(rid: str, cust: dict = Depends(get_current_customer)):
    r = await db.pickup_requests.find_one(
        {"id": rid, "tenant_id": cust["tenant_id"], "customer_id": cust["id"]},
        {"_id": 0},
    )
    if not r:
        raise HTTPException(404, "Not found")
    if r["status"] not in ("pending", "accepted"):
        raise HTTPException(400, "Cannot cancel at current status")
    await db.pickup_requests.update_one(
        {"id": rid},
        {"$set": {"status": "cancelled", "cancelled_at": now_iso()}},
    )
    return {"success": True}


# ---------------- Tasks / Tracking ----------------
@router.get("/me/tasks")
async def my_tasks(limit: int = 30, cust: dict = Depends(get_current_customer)):
    return await db.tasks.find(
        {"tenant_id": cust["tenant_id"], "customer_id": cust["id"]},
        {"_id": 0},
    ).sort("date", -1).to_list(limit)


def _haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat/2)**2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon/2)**2
    return 2 * r * atan2(sqrt(a), sqrt(1-a))


@router.get("/me/tasks/{tid_}/tracking")
async def track_task(tid_: str, cust: dict = Depends(get_current_customer)):
    tid = cust["tenant_id"]
    # Iter 203 · shared enrichment — pulls package, extra charges, invoice
    # and vehicle so the customer detail view can show the full life
    # cycle of their booking (booked → scheduled → out → collected →
    # invoiced → paid) without extra round-trips.
    async def _enrich_sr(sr: dict) -> dict:
        if not sr:
            return sr
        sr.pop("_id", None)
        if sr.get("package_id"):
            pkg = await db.packages.find_one(
                {"tenant_id": tid, "id": sr["package_id"]},
                {"_id": 0, "name": 1, "price": 1, "billing_cycle": 1,
                 "features": 1, "colour": 1, "color": 1},
            )
            if pkg:
                sr["package_name"] = sr.get("package_name") or pkg.get("name")
                sr["package_price"] = float(pkg.get("price") or 0)
                sr["package_billing_cycle"] = pkg.get("billing_cycle")
                sr["package_features"] = pkg.get("features") or []
                sr["package_colour"] = pkg.get("colour") or pkg.get("color")
        ids = sr.get("extra_charge_ids") or []
        if ids:
            rows = await db.extra_charges.find(
                {"tenant_id": tid, "id": {"$in": ids}},
                {"_id": 0, "id": 1, "type": 1, "amount": 1,
                 "description": 1, "priority": 1},
            ).to_list(len(ids) + 5)
            # Iter 203 · drop zero-amount extras — they're noise on the
            # customer detail page (e.g. "Regular Service Charge · ₹0.00").
            sr["extra_charges"] = [{
                "id": r["id"],
                "label": r.get("description") or r.get("type") or "Extra",
                "amount": float(r.get("amount") or 0),
                "priority": r.get("priority"),
            } for r in rows if float(r.get("amount") or 0) > 0]
        sr["extra_charges_total"] = round(
            sum(x.get("amount", 0) for x in (sr.get("extra_charges") or [])), 2,
        )
        # Iter 203 fix · payable_total = null (not 0) when neither a
        # package nor a quote is on the SR — prevents the mobile UI
        # from confidently rendering a misleading '₹0' amount.
        _pkg_price = sr.get("package_price")
        _extras_total = sr.get("extra_charges_total") or 0
        if _pkg_price is None and not _extras_total and not sr.get("quote_amount"):
            sr["payable_total"] = None
        else:
            sr["payable_total"] = round(
                float(_pkg_price or 0) + float(_extras_total), 2,
            )
        # Invoice snapshot — prefer finalised invoice_id, fall back to draft.
        inv_id = sr.get("invoice_id") or sr.get("draft_invoice_id")
        if inv_id:
            inv = await db.invoices.find_one(
                {"tenant_id": tid, "id": inv_id},
                {"_id": 0, "id": 1, "invoice_no": 1, "status": 1,
                 "payment_status": 1, "total": 1, "subtotal": 1,
                 "excess_kg": 1, "excess_total": 1, "excess_lines": 1,
                 "issued_at": 1, "issued_date": 1, "paid_at": 1,
                 "public_pay_url": 1, "pay_url": 1,
                 "ebill_url": 1, "payment_link_url": 1},
            )
            if inv:
                # Iter 203 fix · public_pay_url may be blank on legacy
                # invoices; fall back to the always-present ebill_url
                # (no-auth /ebill/{invoice_no} page which itself has a
                # Pay Now button using the public_create_order route).
                inv.setdefault(
                    "public_pay_url",
                    inv.get("ebill_url") or inv.get("payment_link_url"),
                )
                sr["invoice"] = inv
        return sr

    t = await db.tasks.find_one(
        {"id": tid_, "tenant_id": tid, "customer_id": cust["id"]},
        {"_id": 0},
    )
    if not t:
        sr = await db.service_requests.find_one(
            {"id": tid_, "tenant_id": tid, "customer_id": cust["id"]},
            {"_id": 0},
        )
        # Iter 203 fix · MeRequests.jsx links with the SR id, so the
        # path id will match the SR row NOT its task. Resolve sr.task_id
        # here and fall through to the full task+staff+vehicle payload
        # instead of always returning pending_scheduling.
        if sr and sr.get("task_id"):
            t = await db.tasks.find_one(
                {"id": sr["task_id"], "tenant_id": tid},
                {"_id": 0},
            )
        if not t:
            if sr:
                enriched = await _enrich_sr(sr)
                return {
                    "task": None,
                    "staff": None,
                    "staff_location": None,
                    "eta_minutes": None,
                    "pending_scheduling": True,
                    "service_request": enriched,
                    "message": ("Your request is pending review and scheduling. "
                                 "You'll see live tracking here once a pickup is assigned."),
                }
            raise HTTPException(404, "Task not found")
    tracking = {"task": t, "staff": None, "staff_location": None, "eta_minutes": None}
    # Iter 203 · attach the source SR too so the mobile detail view can
    # keep showing package + invoice + priority even after a task is
    # spawned.
    sr_ref = None
    if t.get("service_request_id"):
        sr_ref = await db.service_requests.find_one(
            {"id": t["service_request_id"], "tenant_id": tid},
            {"_id": 0},
        )
    if sr_ref:
        tracking["service_request"] = await _enrich_sr(sr_ref)
    # Vehicle details (if any)
    if t.get("assigned_vehicle_id"):
        veh = await db.vehicles.find_one(
            {"tenant_id": tid, "id": t["assigned_vehicle_id"]},
            {"_id": 0, "id": 1, "vehicle_no": 1, "registration_no": 1,
             "type": 1, "capacity_kg": 1, "model": 1},
        )
        if veh:
            tracking["vehicle"] = veh
    # Iter 204 · Expose navigation_started_at + terminal-state flag so
    # the customer app can gate ETA/distance behind an actual navigate
    # tap (not just "task assigned") and switch to "Assignment
    # completed" once the job is done / invoiced.
    tracking["navigation_started_at"] = t.get("navigation_started_at")
    tracking["assignment_terminal"] = bool(
        t.get("status") == "completed"
        or (sr_ref and (sr_ref.get("status") == "COMPLETED"
                          or sr_ref.get("invoice_id")
                          or sr_ref.get("draft_invoice_id")))
    )
    if t.get("assigned_staff_id"):
        staff = await db.field_staff.find_one(
            {"id": t["assigned_staff_id"], "tenant_id": tid},
            {"_id": 0, "id": 1, "name": 1, "phone": 1, "role": 1},
        )
        tracking["staff"] = staff
        # Iter 204 · Only expose live location + ETA once the collector
        # has tapped Navigate AND the job isn't already done. Before
        # that we show only "field staff assigned"; afterwards it flips
        # to "Assignment completed".
        show_live = (
            t.get("navigation_started_at")
            and not tracking["assignment_terminal"]
        )
        if show_live:
            loc = await db.staff_tracking.find_one(
                {"staff_id": t["assigned_staff_id"], "tenant_id": tid}, {"_id": 0}
            )
            if loc:
                tracking["staff_location"] = {
                    "latitude": loc.get("latitude"), "longitude": loc.get("longitude"),
                    "activity": loc.get("activity"), "updated_at": loc.get("updated_at"),
                }
                dest = _dest_point(t, sr_ref, cust)
                if dest and loc.get("latitude") and loc.get("longitude"):
                    tracking["customer_location"] = {"latitude": dest[0], "longitude": dest[1]}
                    road = await _road_eta(loc["latitude"], loc["longitude"], dest[0], dest[1])
                    if road:
                        tracking.update(road)
                    else:
                        km = _haversine_km(dest[0], dest[1], loc["latitude"], loc["longitude"])
                        # rough ETA at 20 km/h urban average
                        tracking["eta_minutes"] = round(km / 20 * 60)
                        tracking["distance_km"] = round(km, 2)
                        tracking["eta_source"] = "straight_line"
    return tracking


def _dest_point(t: dict, sr: Optional[dict], cust: dict):
    for src in (t, sr or {}, cust):
        lat, lng = src.get("latitude"), src.get("longitude")
        if isinstance(lat, (int, float)) and isinstance(lng, (int, float)) and (abs(lat) > 0.001 or abs(lng) > 0.001):
            return float(lat), float(lng)
    return None


_ROAD_CACHE: dict = {}


async def _road_eta(slat, slng, dlat, dlng):
    """Road distance/ETA (live traffic when Google is set up) — cached 60s per ~50 m of staff movement."""
    import time
    key = (round(slat, 3), round(slng, 3), round(dlat, 4), round(dlng, 4))
    hit = _ROAD_CACHE.get(key)
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    from maps_route_routes import _google, _osrm, Pt
    pts = [Pt(lat=slat, lng=slng), Pt(lat=dlat, lng=dlng)]
    res = None
    for fn in (_google, _osrm):
        try:
            res = await fn(pts, False)
        except Exception:  # noqa: BLE001
            res = None
        if res:
            break
    out = None
    if res and res.get("path"):
        mins = res.get("traffic_min") or res.get("duration_min")
        out = {"eta_minutes": max(1, round(mins)), "distance_km": res["distance_km"],
               "route_path": res["path"][::max(1, len(res["path"]) // 300)] + [res["path"][-1]],
               "has_traffic": bool(res.get("has_traffic")), "eta_source": res["provider"]}
    if len(_ROAD_CACHE) > 2000:
        _ROAD_CACHE.clear()
    _ROAD_CACHE[key] = (time.time(), out)
    return out


# ---------------- Invoices / Dues ----------------
@router.get("/me/invoices")
async def my_invoices(cust: dict = Depends(get_current_customer)):
    return await db.invoices.find(
        {"tenant_id": cust["tenant_id"], "customer_id": cust["id"]},
        {"_id": 0},
    ).sort("created_at", -1).to_list(200)


@router.get("/me/invoices/{iid}/pdf")
async def my_invoice_pdf(iid: str, cust: dict = Depends(get_current_customer)):
    inv = await db.invoices.find_one(
        {"id": iid, "tenant_id": cust["tenant_id"], "customer_id": cust["id"]},
        {"_id": 0},
    )
    if not inv:
        raise HTTPException(404, "Not found")
    tenant = await db.tenants.find_one({"id": cust["tenant_id"]}, {"_id": 0}) or {}
    # Always use the sanitised production base URL so the e-bill link on
    # the PDF resolves to www.rescigo.in and never a preview host.
    from public_urls import production_base_url
    base = await production_base_url(cust["tenant_id"])
    ebill_url = f"{base}/ebill/{inv['invoice_no']}"
    pdf = generate_invoice_pdf(inv, tenant, inv["customer"], ebill_url)
    return StreamingResponse(
        io.BytesIO(pdf), media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{inv["invoice_no"]}.pdf"'},
    )


# ---------------- Certificates ----------------
@router.get("/me/certificates")
async def my_certs(cust: dict = Depends(get_current_customer)):
    return await db.certificates.find(
        {"tenant_id": cust["tenant_id"], "customer_id": cust["id"]},
        {"_id": 0},
    ).sort("issued_at", -1).to_list(100)


@router.get("/me/certificates/{cid}/pdf")
async def my_cert_pdf(cid: str, cust: dict = Depends(get_current_customer)):
    cert = await db.certificates.find_one(
        {"id": cid, "tenant_id": cust["tenant_id"], "customer_id": cust["id"]},
        {"_id": 0},
    )
    if not cert:
        raise HTTPException(404, "Not found")
    tenant = await db.tenants.find_one({"id": cust["tenant_id"]}, {"_id": 0}) or {}
    verify_url = f"/verify/cert/{cert['cert_no']}"
    pdf = _render_cert_pdf(cert, cert["customer_snapshot"], tenant, verify_url)
    return StreamingResponse(
        io.BytesIO(pdf), media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{cert["cert_no"]}.pdf"'},
    )


# ---------------- Tickets (customer-side) ----------------
class TicketIn(BaseModel):
    issue: str = Field(min_length=3, max_length=1000)
    priority: str = "medium"  # low, medium, high


@router.post("/me/tickets")
async def create_my_ticket(body: TicketIn, cust: dict = Depends(get_current_customer)):
    if body.priority not in ("low", "medium", "high"):
        raise HTTPException(400, "Invalid priority")
    # generate ticket_no via sequence (same collection as crm)
    seq_doc = await db.ticket_sequence.find_one_and_update(
        {"tenant_id": cust["tenant_id"]},
        {"$inc": {"seq": 1}},
        upsert=True, return_document=True,
    )
    seq = seq_doc.get("seq", 1)
    ticket_no = f"TKT-{datetime.now(timezone.utc).strftime('%Y')}-{seq:06d}"
    doc = {
        "id": new_id(),
        "tenant_id": cust["tenant_id"],
        "ticket_no": ticket_no,
        "customer_id": cust["id"],
        "customer_name": cust["name"],
        "phone": cust["phone"],
        "issue": body.issue,
        "priority": body.priority,
        "status": "open",
        "source": "customer_app",
        "created_at": now_iso(),
    }
    await db.tickets.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.get("/me/tickets")
async def list_my_tickets(cust: dict = Depends(get_current_customer)):
    return await db.tickets.find(
        {"tenant_id": cust["tenant_id"], "customer_id": cust["id"]},
        {"_id": 0},
    ).sort("created_at", -1).to_list(100)


# ============================================================
# Phase 2 — Service marketplace discovery (Retail/Health/Delivery)
# Customers browse partners from the unified portal. Booking & cart
# flows attach in Phase 3+ once catalogs go live.
# ============================================================
SERVICE_TILES = [
    # path → category dropdown shown on the customer portal home.
    # `existing` flags route into already-shipped flows (waste pickup, etc.).
    {"key": "waste",      "label": "Waste Collection", "icon": "Leaf",
      "category": None, "subcategory": None, "existing": True,
      "blurb": "Schedule pickups · track bags · pay dues"},
    {"key": "pharmacy",   "label": "Pharmacy",         "icon": "Pill",
      "category": "retail", "subcategory": "pharmacy",
      "blurb": "Order medicines · home delivery"},
    {"key": "rental",     "label": "Equipment Rental", "icon": "Wheelchair",
      "category": "retail", "subcategory": "equipment_rental",
      "blurb": "Wheelchairs · oxygen concentrators · hospital beds"},
    {"key": "biohazard",  "label": "Biohazard Store",  "icon": "Warning",
      "category": "retail", "subcategory": "biohazard_store",
      "blurb": "PPE · gloves · safety supplies"},
    {"key": "doctor",     "label": "Doctor Consultation", "icon": "Stethoscope",
      "category": "health", "subcategory": "doctor",
      "blurb": "Teleconsult · clinic · home visits"},
    {"key": "lab",        "label": "Lab Tests",        "icon": "TestTube",
      "category": "health", "subcategory": "lab",
      "blurb": "Sample collection at home · digital reports"},
    {"key": "ambulance",  "label": "Ambulance",        "icon": "Ambulance",
      "category": "health", "subcategory": "ambulance",
      "blurb": "Emergency · scheduled · ICU transport"},
    {"key": "home_nursing", "label": "Home Nursing",   "icon": "FirstAid",
      "category": "health", "subcategory": "home_nursing",
      "blurb": "Trained caregivers · post-op recovery"},
]


def _haversine_km(a_lat, a_lng, b_lat, b_lng) -> float:
    if None in (a_lat, a_lng, b_lat, b_lng):
        return float("inf")
    r = 6371.0
    p1, p2 = radians(a_lat), radians(b_lat)
    dphi = radians(b_lat - a_lat)
    dlmb = radians(b_lng - a_lng)
    h = sin(dphi / 2) ** 2 + cos(p1) * cos(p2) * sin(dlmb / 2) ** 2
    return 2 * r * atan2(sqrt(h), sqrt(1 - h))


@router.get("/me/services-overview")
async def services_overview(cust: dict = Depends(get_current_customer)):
    """Returns the service tiles + how many partners are available for each.

    Counts are tenant-scoped and only include active partners so the dashboard
    never shows a "browse" tile that would dead-end on an empty list. The
    `waste` tile is always shown — it routes into the existing pickup flow.
    """
    rows = await db.service_partners.find(
        {"tenant_id": cust["tenant_id"], "is_active": True},
        {"_id": 0, "subcategory": 1, "category": 1},
    ).to_list(5000)
    by_sub: dict = {}
    by_cat: dict = {}
    for r in rows:
        s = r.get("subcategory")
        c = r.get("category")
        if s:
            by_sub[s] = by_sub.get(s, 0) + 1
        if c:
            by_cat[c] = by_cat.get(c, 0) + 1
    tiles = []
    for t in SERVICE_TILES:
        tile = {**t}
        if t["existing"] if t.get("existing") else False:
            # Waste — pull count from customer task pipeline (not partners).
            tile["available_count"] = None
        else:
            tile["available_count"] = by_sub.get(t["subcategory"], 0)
        tiles.append(tile)
    return {"tiles": tiles, "by_category": by_cat, "by_subcategory": by_sub}


@router.get("/me/partners")
async def list_partners_for_customer(
    category: Optional[str] = None,
    subcategory: Optional[str] = None,
    near_lat: Optional[float] = None,
    near_lng: Optional[float] = None,
    q: Optional[str] = None,
    cust: dict = Depends(get_current_customer),
):
    """Browse active partners by category. Optional GPS filter sorts by
    haversine distance and includes radius-coverage checks (a partner with
    no GPS or radius is always included — admins can tighten later)."""
    qdoc: dict = {"tenant_id": cust["tenant_id"], "is_active": True}
    if category:
        qdoc["category"] = category
    if subcategory:
        qdoc["subcategory"] = subcategory
    if q:
        qdoc["$or"] = [
            {"name": {"$regex": re.escape(q), "$options": "i"}},
            {"business_name": {"$regex": re.escape(q), "$options": "i"}},
        ]
    rows = await db.service_partners.find(qdoc, {"_id": 0}).to_list(2000)
    if near_lat is None or near_lng is None:
        near_lat, near_lng = _customer_latlng(cust)
    # Distance + radius coverage
    out = []
    for p in rows:
        dist = None
        in_radius = True
        if near_lat is not None and near_lng is not None:
            dist = _haversine_km(near_lat, near_lng, p.get("lat"), p.get("lng"))
            if dist != float("inf") and p.get("service_radius_km"):
                in_radius = dist <= float(p["service_radius_km"])
        out.append({
            "id": p["id"],
            "name": p["name"],
            "business_name": p.get("business_name"),
            "category": p["category"],
            "subcategory": p["subcategory"],
            "phone": p.get("phone"),
            "address": p.get("address"),
            "lat": p.get("lat"), "lng": p.get("lng"),
            "service_mode": p.get("service_mode"),
            "service_radius_km": p.get("service_radius_km"),
            "hours_open": p.get("hours_open"),
            "hours_close": p.get("hours_close"),
            "days_open": p.get("days_open") or [],
            "distance_km": round(dist, 2) if dist not in (None, float("inf")) else None,
            "in_radius": in_radius,
            "home_delivery": bool(p.get("home_delivery")),
            "delivery_time_text": p.get("delivery_time_text"),
            "offer_text": p.get("offer_text"),
            "highlight_text": p.get("highlight_text"),
        })
    if near_lat is not None and near_lng is not None:
        out.sort(key=lambda x: (
            0 if x["in_radius"] else 1,
            x["distance_km"] if x["distance_km"] is not None else 1e9,
        ))
    else:
        out.sort(key=lambda x: x["name"].lower())
    if near_lat is not None and near_lng is not None:
        await _attach_road(out[:15], near_lat, near_lng)
    return {"partners": out, "total": len(out),
            "origin": {"lat": near_lat, "lng": near_lng} if near_lat is not None else None}


_ROAD_CACHE: dict = {}


def _customer_latlng(cust: dict):
    ll = cust.get("last_location") or {}
    lat = cust.get("lat") or ll.get("lat")
    lng = cust.get("lng") or ll.get("lng")
    return (float(lat), float(lng)) if lat is not None and lng is not None else (None, None)


async def _road_for(p: dict, lat: float, lng: float) -> None:
    """Actual road distance + driving time partner → customer (cached 10 min)."""
    import time as _t
    from routing_service import road_route
    if p.get("lat") is None or p.get("lng") is None:
        return
    key = (p["id"], round(lat, 3), round(lng, 3))
    hit = _ROAD_CACHE.get(key)
    if not hit or hit[0] < _t.time():
        try:
            r = await asyncio.wait_for(road_route(float(p["lat"]), float(p["lng"]), lat, lng), 12)
        except Exception:  # noqa: BLE001
            r = None
        if len(_ROAD_CACHE) > 5000:
            _ROAD_CACHE.clear()
        hit = (_t.time() + 600, r)
        _ROAD_CACHE[key] = hit
    r = hit[1]
    if r and r.get("source") != "fallback":
        p["road_distance_km"] = r.get("distance_km")
        p["travel_min"] = r.get("duration_traffic_min") or r.get("duration_min")
        p["route_source"] = r.get("source")


async def _attach_road(rows: list, lat: float, lng: float) -> None:
    await asyncio.gather(*[_road_for(p, lat, lng) for p in rows])


@router.get("/me/partners/{pid}")
async def partner_detail_for_customer(pid: str,
                                          cust: dict = Depends(get_current_customer)):
    p = await db.service_partners.find_one(
        {"id": pid, "tenant_id": cust["tenant_id"], "is_active": True},
        {"_id": 0},
    )
    if not p:
        raise HTTPException(404, "Partner not found or unavailable")
    # Strip sensitive admin-only fields before returning
    p.pop("created_by", None)
    p.pop("subscription_plan_id", None)
    p.pop("commission_pct", None)   # internal economics
    lat, lng = _customer_latlng(cust)
    if lat is not None:
        await _road_for(p, lat, lng)
    return p


# ────────── Delivery / home-service quote ──────────
class DeliveryQuoteIn(BaseModel):
    partner_id: str
    customer_lat: float
    customer_lng: float
    order_amount: Optional[float] = 0.0


@router.post("/me/partners/delivery-quote")
async def partner_delivery_quote(body: DeliveryQuoteIn,
                                     cust: dict = Depends(get_current_customer)):
    """Compute delivery charge + convenience fee for a home-service booking.

    Uses haversine distance between the partner's location and the customer's
    lat/lng. Falls back to sensible defaults when the partner hasn't configured
    a rate: ₹30/km · ₹500 min-order · ₹100 convenience fee.
    """
    p = await db.service_partners.find_one(
        {"id": body.partner_id, "tenant_id": cust["tenant_id"], "is_active": True},
        {"_id": 0},
    )
    if not p:
        raise HTTPException(404, "Partner not found or unavailable")
    p_lat = p.get("lat")
    p_lng = p.get("lng")
    if p_lat is None or p_lng is None:
        raise HTTPException(400, "Partner location is not set — delivery quote unavailable")

    # Real road distance & travel time via OSRM (falls back to haversine × 1.25).
    from routing_service import road_route
    route = await road_route(p_lat, p_lng, body.customer_lat, body.customer_lng)
    distance_km = route["distance_km"]
    duration_min = route["duration_min"]

    rate = float(p.get("delivery_rate_per_km") or 30.0)
    min_order = float(p.get("min_order_amount") or 500.0)
    convenience = float(p.get("convenience_charge") or 100.0)
    radius = float(p.get("service_radius_km") or 10)
    order_amount = float(body.order_amount or 0)

    delivery_charge = round(distance_km * rate, 2)
    convenience_applied = order_amount < min_order and order_amount > 0
    convenience_amount = round(convenience, 2) if convenience_applied else 0.0
    total_extra = round(delivery_charge + convenience_amount, 2)

    return {
        "partner_id": body.partner_id,
        "partner_name": p.get("name"),
        "distance_km": distance_km,
        "duration_min": duration_min,
        "route_source": route["source"],
        "within_service_radius": distance_km <= radius,
        "service_radius_km": radius,
        "delivery_rate_per_km": rate,
        "delivery_charge": delivery_charge,
        "min_order_amount": min_order,
        "convenience_charge": convenience,
        "convenience_applied": convenience_applied,
        "convenience_amount": convenience_amount,
        "order_amount": order_amount,
        "total_extra": total_extra,
    }


class NearbyHospitalsIn(BaseModel):
    lat: float
    lng: float
    radius_km: float = 15


@router.get("/me/hospitals/nearby")
async def nearby_hospitals(
    lat: float, lng: float, radius_km: float = 15,
    cust: dict = Depends(get_current_customer),
):
    """List active hospital / clinic / ambulance partners within `radius_km`
    of the given point. Used by the ambulance-drop picker to suggest nearby
    hospitals as one-tap chips."""
    docs = await db.service_partners.find(
        {
            "tenant_id": cust["tenant_id"],
            "is_active": True,
            "lat": {"$exists": True, "$ne": None},
            "$or": [
                {"category": "hospital"},
                {"subcategory": {"$in": ["hospital", "clinic", "emergency"]}},
            ],
        },
        {"_id": 0, "id": 1, "name": 1, "lat": 1, "lng": 1,
         "subcategory": 1, "category": 1, "phone": 1, "address": 1},
    ).limit(80).to_list(length=80)
    out = []
    for p in docs:
        d = _haversine_km(lat, lng, p["lat"], p["lng"])
        if d <= radius_km:
            out.append({
                "id": p.get("id"),
                "name": p.get("name"),
                "lat": p.get("lat"),
                "lng": p.get("lng"),
                "subcategory": p.get("subcategory"),
                "phone": p.get("phone"),
                "address": p.get("address"),
                "haversine_km": round(d, 2),
            })
    # Cheapest cut: keep the closest 12 by straight-line, then upgrade to real
    # road distance + ETA via OSRM in parallel.
    out.sort(key=lambda x: x["haversine_km"])
    top = out[:12]
    if top:
        from routing_service import road_route
        import asyncio
        results = await asyncio.gather(*[
            road_route(lat, lng, p["lat"], p["lng"]) for p in top
        ], return_exceptions=False)
        for p, r in zip(top, results):
            p["distance_km"] = r["distance_km"]
            p["duration_min"] = r["duration_min"]
            p["route_source"] = r["source"]
        top.sort(key=lambda x: x["distance_km"])
    return {"hospitals": top}



class SimpleRouteIn(BaseModel):
    from_lat: float
    from_lng: float
    to_lat: float
    to_lng: float


@router.post("/me/partners/route")
async def customer_route(body: SimpleRouteIn,
                            cust: dict = Depends(get_current_customer)):
    """Real-road distance between two arbitrary points via OSRM. Used by the
    ambulance map view to label each partner marker with a live ETA + km
    from the customer's current position."""
    from routing_service import road_route
    r = await road_route(body.from_lat, body.from_lng, body.to_lat, body.to_lng)
    return {
        "distance_km": r["distance_km"],
        "duration_min": r["duration_min"],
        "source": r["source"],
    }


class CustomerLocationPingIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: Optional[float] = None    # browser reported accuracy


@router.post("/me/location/ping")
async def customer_location_ping(body: CustomerLocationPingIn,
                                     cust: dict = Depends(get_current_customer)):
    """Iter 153 — customer app pushes foreground GPS here every ~90s so
    the EagleEye map and dispatchers see WHERE a caller currently is
    (instead of just their last booking pickup). We update `customers`
    with the latest point AND append to the rolling `gps_pings` feed
    used by the map breadcrumb polyline. Best-effort; if the customer
    denied the browser permission the app simply never calls us.

    Iter 155 — reject pings whose reported browser accuracy is worse
    than 50m so the map isn't polluted with kilometre-off IP-based
    fixes. 10m is the target, but WiFi fixes routinely come in at
    ~20-40m so we cap at 50 rather than 10.
    """
    if body.accuracy_m is not None and body.accuracy_m > 50:
        raise HTTPException(422, f"GPS accuracy {body.accuracy_m}m exceeds 50m cap")
    # Iter 210 — reject Null Island (uninitialised GPS reading) so we
    # never park a customer marker off the coast of Africa on EagleEye.
    if abs(body.lat) < 0.0005 and abs(body.lng) < 0.0005:
        raise HTTPException(422, "GPS fix not ready")
    now = now_iso()
    await db.customers.update_one(
        {"id": cust["id"], "tenant_id": cust["tenant_id"]},
        {"$set": {
            "last_location": {
                "lat": float(body.lat), "lng": float(body.lng),
                "accuracy_m": body.accuracy_m, "ts": now,
            },
        }},
    )
    from gps_pings_service import record_ping
    await record_ping(
        tenant_id=cust["tenant_id"], actor_id=cust["id"], group="customer",
        lat=body.lat, lng=body.lng, source="customer_app",
    )
    return {"ok": True, "ts": now}


class CustomerLocationUpdateIn(BaseModel):
    latitude: float
    longitude: float
    accuracy_m: Optional[float] = None
    address: Optional[str] = None  # reverse-geocoded string (best-effort)


# Iter 177 — when a customer's saved service address has no coords (or
# has a bogus 0,0 / off-country fallback), the customer app prompts
# them to update on next login. This endpoint writes the canonical
# `latitude`/`longitude` on the customer doc (not just the transient
# last_location ping), so downstream Ops screens (Live Ops map,
# Assignment matrix, EagleEye) see the real service address.
@router.post("/me/location/update")
async def customer_location_update(body: CustomerLocationUpdateIn,
                                     cust: dict = Depends(get_current_customer)):
    if not (-90 <= body.latitude <= 90) or not (-180 <= body.longitude <= 180):
        raise HTTPException(422, "Invalid latitude / longitude")
    if body.accuracy_m is not None and body.accuracy_m > 100:
        # Slightly looser cap than the ping endpoint because this is a
        # one-shot manual update that the customer explicitly initiated.
        raise HTTPException(422, f"GPS accuracy {body.accuracy_m}m exceeds 100m cap")
    upd: dict = {
        "latitude": float(body.latitude),
        "longitude": float(body.longitude),
        "location_verified_at": now_iso(),
        "location_source": "customer_app_prompt",
        "last_location": {
            "lat": float(body.latitude), "lng": float(body.longitude),
            "accuracy_m": body.accuracy_m, "ts": now_iso(),
        },
    }
    if body.address:
        upd["address"] = body.address.strip()[:500]
    await db.customers.update_one(
        {"id": cust["id"], "tenant_id": cust["tenant_id"]},
        {"$set": upd},
    )
    # Also drop a ping so the breadcrumb polyline picks it up.
    try:
        from gps_pings_service import record_ping
        await record_ping(
            tenant_id=cust["tenant_id"], actor_id=cust["id"], group="customer",
            lat=body.latitude, lng=body.longitude, source="customer_app_prompt",
        )
    except Exception:
        pass
    return {"ok": True, "latitude": body.latitude, "longitude": body.longitude}


def _is_location_invalid(customer: dict) -> bool:
    """Return True if the customer's saved service address coords are
    missing, (0,0), or well outside the tenant's country bounding box
    (India for Rescigo — lat 6..36, lng 68..98)."""
    try:
        lat = customer.get("latitude")
        lng = customer.get("longitude")
        if lat is None or lng is None:
            return True
        lat = float(lat); lng = float(lng)
    except (TypeError, ValueError):
        return True
    if abs(lat) < 0.1 and abs(lng) < 0.1:
        return True
    # India bounding box (loose).
    if lat < 6 or lat > 36 or lng < 68 or lng > 98:
        return True
    return False


@router.get("/me/location/status")
async def customer_location_status(cust: dict = Depends(get_current_customer)):
    """Iter 177 — the customer app calls this on first render after
    login; if `needs_update=True` it shows the 'Please share your
    location' modal."""
    invalid = _is_location_invalid(cust)
    return {
        "needs_update": invalid,
        "latitude": cust.get("latitude"),
        "longitude": cust.get("longitude"),
        "reason": (
            "missing" if cust.get("latitude") is None else
            "zero_zero" if abs(float(cust.get("latitude") or 0)) < 0.1
                          and abs(float(cust.get("longitude") or 0)) < 0.1 else
            "out_of_country" if invalid else
            "ok"
        ),
    }

