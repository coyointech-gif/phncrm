"""Customer Management: list, create, verify, detail, register (public)."""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, EmailStr
from typing import Optional, List
import random
from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
)

router = APIRouter(tags=["customer"])


class CustomerIn(BaseModel):
    name: str
    phone: str = Field(min_length=6, max_length=20)
    alternate_phone: Optional[str] = None
    email: Optional[EmailStr] = None
    latitude: float
    longitude: float
    address: str = ""
    landmark: str = ""
    house_no: str = ""
    house_name: str = ""
    ward_id: Optional[str] = None
    lsgd_id: Optional[str] = None
    district_id: Optional[str] = None
    state_id: Optional[str] = None
    zone_id: Optional[str] = None
    haritha_mithram_id: Optional[str] = None
    vehicle_access: bool = True
    vehicle_type: Optional[str] = None  # 2_wheeler, 3_wheeler, 4_wheeler, 6_wheeler_truck
    waste_types: List[str] = []
    service_frequency: str = "weekly"  # weekly, bi-weekly, monthly
    customer_type: str = "residential"  # residential, commercial


class VerifyIn(BaseModel):
    decision: str  # approved / rejected
    note: Optional[str] = None


class OTPRequestIn(BaseModel):
    phone: str


class OTPVerifyIn(BaseModel):
    phone: str
    otp: str


class PublicRegisterIn(CustomerIn):
    otp: str  # must be verified


async def _ensure_unique_phone(tenant_id: str, phone: str, exclude_id: Optional[str] = None):
    q = {"tenant_id": tenant_id, "phone": phone}
    if exclude_id:
        q["id"] = {"$ne": exclude_id}
    ex = await db.customers.find_one(q, {"_id": 0})
    if ex:
        raise HTTPException(400, "Phone already registered")


async def _auto_map_zone(tenant_id: str, ward_id: Optional[str]) -> Optional[str]:
    if not ward_id:
        return None
    link = await db.health_zone_wards.find_one(
        {"tenant_id": tenant_id, "ward_id": ward_id}, {"_id": 0}
    )
    return link["zone_id"] if link else None


# ============= Admin-side =============
@router.post("/customers")
async def admin_create_customer(body: CustomerIn,
                                user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    await _ensure_unique_phone(user["tenant_id"], body.phone)
    if not (-90 <= body.latitude <= 90) or not (-180 <= body.longitude <= 180):
        raise HTTPException(400, "Invalid GPS")
    zone_id = body.zone_id or await _auto_map_zone(user["tenant_id"], body.ward_id)
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        **body.model_dump(),
        "zone_id": zone_id,
        "status": "approved",  # admin-created skips verification
        "source": "admin",
        "created_at": now_iso(),
        "created_by": user["id"],
    }
    await db.customers.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "customer.create", doc["id"],
                meta={"source": "admin"})
    doc.pop("_id", None)
    return doc


@router.get("/customers")
async def list_customers(status: Optional[str] = None,
                          q: Optional[str] = None,
                          ward_id: Optional[str] = None,
                          zone_id: Optional[str] = None,
                          user: dict = Depends(get_current_user)):
    query = {"tenant_id": user["tenant_id"]}
    if status:
        query["status"] = status
    if ward_id:
        query["ward_id"] = ward_id
    if zone_id:
        query["zone_id"] = zone_id
    if q:
        query["$or"] = [
            {"name": {"$regex": q, "$options": "i"}},
            {"phone": {"$regex": q, "$options": "i"}},
        ]
    return await db.customers.find(query, {"_id": 0}).sort("created_at", -1).to_list(2000)


@router.get("/customers/{cid}")
async def get_customer(cid: str, user: dict = Depends(get_current_user)):
    c = await db.customers.find_one({"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Not found")
    return c


@router.put("/customers/{cid}")
async def update_customer(cid: str, body: CustomerIn,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    existing = await db.customers.find_one({"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Not found")
    if body.phone != existing["phone"]:
        await _ensure_unique_phone(user["tenant_id"], body.phone, exclude_id=cid)
    zone_id = body.zone_id or await _auto_map_zone(user["tenant_id"], body.ward_id)
    await db.customers.update_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"$set": {**body.model_dump(), "zone_id": zone_id}},
    )
    await audit(user["tenant_id"], user["id"], "customer.update", cid)
    return {"success": True}


@router.post("/customers/{cid}/verify")
async def verify_customer(cid: str, body: VerifyIn,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if body.decision not in ("approved", "rejected"):
        raise HTTPException(400, "decision must be approved or rejected")
    res = await db.customers.update_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"$set": {"status": body.decision, "verified_by": user["id"],
                  "verified_at": now_iso(), "verify_note": body.note}},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], f"customer.verify.{body.decision}", cid,
                meta={"note": body.note})
    return {"success": True}


@router.delete("/customers/{cid}")
async def delete_customer(cid: str,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    await db.customers.delete_one({"id": cid, "tenant_id": user["tenant_id"]})
    await audit(user["tenant_id"], user["id"], "customer.delete", cid)
    return {"success": True}


# ============= Public OTP + Register (no auth) =============
@router.get("/public/locations")
async def public_locations(request: Request):
    import os
    tenant_id = request.headers.get("X-Tenant-Id") or os.environ.get(
        "DEFAULT_TENANT_ID", "tenant_rescigo_default"
    )
    return await db.locations.find(
        {"tenant_id": tenant_id},
        {"_id": 0, "id": 1, "name": 1, "type": 1, "parent_id": 1,
         "lsgd_type": 1, "ward_no": 1},
    ).to_list(5000)


@router.post("/public/otp/request")
async def otp_request(body: OTPRequestIn, request: Request):
    tenant_id = request.headers.get("X-Tenant-Id")
    if not tenant_id:
        # fallback default tenant
        import os
        tenant_id = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
    otp = "".join(str(random.randint(0, 9)) for _ in range(6))
    # DEV: otp is returned in response for simplicity (no SMS gateway wired)
    await db.otps.update_one(
        {"tenant_id": tenant_id, "phone": body.phone},
        {"$set": {"tenant_id": tenant_id, "phone": body.phone, "otp": otp,
                  "created_at": now_iso()}},
        upsert=True,
    )
    return {"sent": True, "dev_otp": otp}


@router.post("/public/otp/verify")
async def otp_verify(body: OTPVerifyIn, request: Request):
    tenant_id = request.headers.get("X-Tenant-Id")
    if not tenant_id:
        import os
        tenant_id = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
    doc = await db.otps.find_one({"tenant_id": tenant_id, "phone": body.phone}, {"_id": 0})
    if not doc or doc.get("otp") != body.otp:
        raise HTTPException(400, "Invalid OTP")
    await db.otps.update_one({"tenant_id": tenant_id, "phone": body.phone},
                             {"$set": {"verified": True, "verified_at": now_iso()}})
    return {"verified": True}


@router.post("/public/register")
async def public_register(body: PublicRegisterIn, request: Request):
    import os
    tenant_id = request.headers.get("X-Tenant-Id") or os.environ.get("DEFAULT_TENANT_ID",
                                                                      "tenant_rescigo_default")
    # verify OTP
    otp_doc = await db.otps.find_one({"tenant_id": tenant_id, "phone": body.phone}, {"_id": 0})
    if not otp_doc or not otp_doc.get("verified") or otp_doc.get("otp") != body.otp:
        raise HTTPException(400, "OTP not verified")
    await _ensure_unique_phone(tenant_id, body.phone)
    if not (-90 <= body.latitude <= 90) or not (-180 <= body.longitude <= 180):
        raise HTTPException(400, "Invalid GPS")
    zone_id = body.zone_id or await _auto_map_zone(tenant_id, body.ward_id)
    payload = body.model_dump(exclude={"otp"})
    doc = {
        "id": new_id(),
        "tenant_id": tenant_id,
        **payload,
        "zone_id": zone_id,
        "status": "pending",
        "source": "self",
        "created_at": now_iso(),
    }
    await db.customers.insert_one(doc)
    await audit(tenant_id, "public", "customer.self_register", doc["id"],
                meta={"phone": body.phone})
    doc.pop("_id", None)
    # clear OTP
    await db.otps.delete_one({"tenant_id": tenant_id, "phone": body.phone})
    return doc
