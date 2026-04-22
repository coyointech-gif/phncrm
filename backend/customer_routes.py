"""Customer Management: list, create, verify, detail, register (public)."""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, EmailStr
from typing import Optional, List, Literal
import random
from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE,
)
from customer_id_service import generate_customer_code

router = APIRouter(tags=["customer"])


class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    phone: str = Field(min_length=6, max_length=20)
    alternate_phone: Optional[str] = None
    email: Optional[str] = None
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
    vehicle_type: Optional[str] = None
    waste_types: List[str] = []
    service_frequency: Literal["weekly", "bi-weekly", "monthly", "on_demand"] = "weekly"
    customer_type: Literal["residential", "commercial"] = "residential"
    # New (iter 10)
    preferred_service_category: Optional[Literal["drop", "home_service", "both"]] = None
    package_id: Optional[str] = None
    service_status: Literal["active", "inactive", "temporarily_unavailable", "stopped"] = "active"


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


async def _resolve_lsgd_name(tenant_id: str, lsgd_id: Optional[str]) -> str:
    if not lsgd_id:
        raise HTTPException(400, "lsgd_id is required to generate customer ID")
    lsgd = await db.locations.find_one(
        {"id": lsgd_id, "tenant_id": tenant_id, "type": "lsgd"},
        {"_id": 0, "name": 1},
    )
    if not lsgd or not lsgd.get("name"):
        raise HTTPException(400, "LSGD not found for the given lsgd_id")
    return lsgd["name"]


# ============= Admin-side =============
@router.post("/customers")
async def admin_create_customer(body: CustomerIn,
                                user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    await _ensure_unique_phone(user["tenant_id"], body.phone)
    if not (-90 <= body.latitude <= 90) or not (-180 <= body.longitude <= 180):
        raise HTTPException(400, "Invalid GPS")
    lsgd_name = await _resolve_lsgd_name(user["tenant_id"], body.lsgd_id)
    customer_code = await generate_customer_code(user["tenant_id"], lsgd_name)
    zone_id = body.zone_id or await _auto_map_zone(user["tenant_id"], body.ward_id)
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        **body.model_dump(),
        "customer_code": customer_code,
        "zone_id": zone_id,
        "status": "approved",  # admin-created skips verification
        "source": "admin",
        "created_at": now_iso(),
        "registered_at": now_iso(),
        "registered_by_type": user["role"],  # admin / manager / etc.
        "registered_by_id": user["id"],
        "registered_by_name": user.get("name") or user.get("email"),
        "approved_at": now_iso(),
        "approved_by_id": user["id"],
        "approved_by_name": user.get("name") or user.get("email"),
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
    update_payload = body.model_dump()
    # Never regenerate/overwrite the immutable customer_code
    update_payload.pop("customer_code", None)
    await db.customers.update_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"$set": {**update_payload, "zone_id": zone_id}},
    )
    await audit(user["tenant_id"], user["id"], "customer.update", cid)
    return {"success": True}


@router.post("/customers/{cid}/verify")
async def verify_customer(cid: str, body: VerifyIn,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if body.decision not in ("approved", "rejected"):
        raise HTTPException(400, "decision must be approved or rejected")
    now = now_iso()
    update: dict = {
        "status": body.decision,
        "verified_by": user["id"],
        "verified_at": now,
        "verify_note": body.note,
    }
    if body.decision == "approved":
        update["approved_at"] = now
        update["approved_by_id"] = user["id"]
        update["approved_by_name"] = user.get("name") or user.get("email")
    res = await db.customers.update_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"$set": update},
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


# ============= 360° Customer Profile =============
class NoteIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)
    tag: str = "note"  # note | action | followup


@router.get("/customers/{cid}/profile")
async def customer_profile(cid: str, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    c = await db.customers.find_one({"id": cid, "tenant_id": tid}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Not found")

    if c.get("package_id"):
        pkg = await db.packages.find_one(
            {"id": c["package_id"], "tenant_id": tid},
            {"_id": 0, "id": 1, "name": 1, "price": 1,
             "gst_percent": 1, "gst_inclusive": 1},
        )
        if pkg:
            c["package_snapshot"] = pkg

    # Activity (audit logs)
    activity = await db.audit_logs.find(
        {"tenant_id": tid, "target_id": cid}, {"_id": 0}
    ).sort("at", -1).to_list(200)

    # Services / tasks
    services = await db.tasks.find(
        {"tenant_id": tid, "customer_id": cid}, {"_id": 0}
    ).sort("date", -1).to_list(500)
    svc_counts = {"pending": 0, "in_progress": 0, "completed": 0, "missed": 0}
    for t in services:
        svc_counts[t.get("status", "pending")] = svc_counts.get(t.get("status", "pending"), 0) + 1

    # Waste (QR bags)
    bags = await db.qr_bags.find(
        {"tenant_id": tid, "customer_id": cid}, {"_id": 0}
    ).sort("collected_at", -1).to_list(500)
    total_kg = sum((b.get("collected_weight_kg") or b.get("weight_kg") or 0) for b in bags)
    total_co2 = sum(b.get("co2_kg", 0) for b in bags)
    by_waste: dict = {}
    for b in bags:
        wt_id = b.get("waste_type_id", "unknown")
        by_waste.setdefault(wt_id, {"kg": 0, "co2": 0, "bags": 0})
        by_waste[wt_id]["kg"] += b.get("collected_weight_kg") or b.get("weight_kg") or 0
        by_waste[wt_id]["co2"] += b.get("co2_kg") or 0
        by_waste[wt_id]["bags"] += 1
    # resolve waste type names
    wt_ids = list(by_waste.keys())
    if wt_ids:
        wts = await db.waste_types.find(
            {"id": {"$in": wt_ids}, "tenant_id": tid}, {"_id": 0, "id": 1, "waste_name": 1, "category": 1}
        ).to_list(100)
        wt_map = {w["id"]: w.get("waste_name") or w.get("category") or "Waste" for w in wts}
        for wid in list(by_waste.keys()):
            by_waste[wt_map.get(wid, wid)] = by_waste.pop(wid)

    # Payments
    invoices = await db.invoices.find(
        {"tenant_id": tid, "customer_id": cid}, {"_id": 0}
    ).sort("created_at", -1).to_list(200)
    paid = [i for i in invoices if i.get("payment_status") == "paid"]
    unpaid = [i for i in invoices if i.get("payment_status") == "unpaid"]
    total_paid = sum(i.get("total", 0) for i in paid)
    total_due = sum(i.get("total", 0) for i in unpaid)
    payments = await db.payments.find(
        {"tenant_id": tid, "customer_id": cid}, {"_id": 0}
    ).sort("created_at", -1).to_list(200)

    # Complaints
    tickets = await db.tickets.find(
        {"tenant_id": tid, "customer_id": cid}, {"_id": 0}
    ).sort("created_at", -1).to_list(100)

    # Risk — use alerts targeted at this customer or their bags
    bag_ids = [b["id"] for b in bags if b.get("id")]
    alerts_q: dict = {"tenant_id": tid,
                       "$or": [{"customer_id": cid}, {"target_id": cid}]}
    if bag_ids:
        alerts_q["$or"].append({"target_id": {"$in": bag_ids}})
    alerts = await db.alerts.find(alerts_q, {"_id": 0}).sort("created_at", -1).to_list(100)
    open_alerts = [a for a in alerts if a.get("status") != "resolved"]
    # simple compliance score: 100 - (open_alerts * 10) - (missed_services * 5)
    score = 100 - min(60, len(open_alerts) * 10) - min(30, svc_counts.get("missed", 0) * 5)
    score = max(0, score)

    # Communications
    comms = await db.communications.find(
        {"tenant_id": tid, "customer_id": cid}, {"_id": 0}
    ).sort("created_at", -1).to_list(200)

    # Notes
    notes = await db.customer_notes.find(
        {"tenant_id": tid, "customer_id": cid}, {"_id": 0}
    ).sort("created_at", -1).to_list(200)

    return {
        "customer": c,
        "activity": activity,
        "services": {"counts": svc_counts, "items": services[:50]},
        "waste": {
            "total_kg": round(total_kg, 2),
            "total_co2_kg": round(total_co2, 2),
            "total_bags": len(bags),
            "by_waste": by_waste,
        },
        "payments": {
            "invoices": invoices,
            "paid_count": len(paid), "unpaid_count": len(unpaid),
            "total_paid": round(total_paid, 2),
            "total_due": round(total_due, 2),
            "transactions": payments,
        },
        "qr_bags": bags[:100],
        "complaints": tickets,
        "risk": {
            "score": score,
            "open_alerts": len(open_alerts),
            "alerts": alerts,
        },
        "communications": comms,
        "notes": notes,
    }


@router.get("/customers/{cid}/notes")
async def list_notes(cid: str, user: dict = Depends(get_current_user)):
    return await db.customer_notes.find(
        {"tenant_id": user["tenant_id"], "customer_id": cid}, {"_id": 0}
    ).sort("created_at", -1).to_list(200)


@router.post("/customers/{cid}/notes")
async def create_note(cid: str, body: NoteIn,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE))):
    c = await db.customers.find_one({"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Customer not found")
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "customer_id": cid,
        "body": body.body,
        "tag": body.tag,
        "author_id": user["id"],
        "author_name": user.get("name") or user.get("email"),
        "created_at": now_iso(),
    }
    await db.customer_notes.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "customer.note.add", cid,
                meta={"tag": body.tag})
    doc.pop("_id", None)
    return doc


@router.delete("/customers/{cid}/notes/{nid}")
async def delete_note(cid: str, nid: str,
                       user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    await db.customer_notes.delete_one(
        {"id": nid, "tenant_id": user["tenant_id"], "customer_id": cid}
    )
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
    lsgd_name = await _resolve_lsgd_name(tenant_id, body.lsgd_id)
    customer_code = await generate_customer_code(tenant_id, lsgd_name)
    zone_id = body.zone_id or await _auto_map_zone(tenant_id, body.ward_id)
    payload = body.model_dump(exclude={"otp"})
    doc = {
        "id": new_id(),
        "tenant_id": tenant_id,
        **payload,
        "customer_code": customer_code,
        "zone_id": zone_id,
        "status": "pending",
        "source": "self",
        "created_at": now_iso(),
        "registered_at": now_iso(),
        "registered_by_type": "self",
        "registered_by_id": None,
        "registered_by_name": body.name,
    }
    await db.customers.insert_one(doc)
    await audit(tenant_id, "public", "customer.self_register", doc["id"],
                meta={"phone": body.phone})
    doc.pop("_id", None)
    # clear OTP
    await db.otps.delete_one({"tenant_id": tenant_id, "phone": body.phone})
    return doc
