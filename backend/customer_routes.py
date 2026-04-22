"""Customer Management: list, create, verify, detail, register (public).

Iter-15 — Duplicate Detection + Verification Queue.
 - All new customers land in `status = "pending_verification"`.
 - Hard duplicate (phone) is blocked at the DB level (unique index on
   tenant_id + phone_normalized) and defensively at API layer.
 - Soft duplicate (email match / name similarity in same ward) is flagged
   via `duplicate_flag` on the customer doc but does NOT block.
 - Activation only through `POST /customers/{id}/verify` → status "active".
 - Merge endpoint absorbs duplicate into target and marks source "rejected".
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, EmailStr
from typing import Optional, List, Literal
import random
from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_COORDINATOR,
)
from customer_id_service import generate_customer_code
from customer_normalize import normalize_phone, normalize_email, normalize_name
from customer_duplicate import detect_duplicates

# Back-compat: some older docs have status in {"pending", "approved"}.
# Canonical values going forward: "pending_verification" | "active" | "rejected".
LEGACY_STATUS_MAP = {"pending": "pending_verification", "approved": "active"}


def _canon_status(s: Optional[str]) -> str:
    return LEGACY_STATUS_MAP.get(s or "", s or "pending_verification")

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


async def _ensure_unique_phone(tenant_id: str, phone_normalized: Optional[str],
                                 exclude_id: Optional[str] = None):
    """Enforce hard-duplicate rule. Uses normalized phone."""
    if not phone_normalized:
        raise HTTPException(400, "Phone is required")
    q: dict = {"tenant_id": tenant_id, "phone_normalized": phone_normalized}
    if exclude_id:
        q["id"] = {"$ne": exclude_id}
    ex = await db.customers.find_one(q, {"_id": 0, "id": 1, "name": 1})
    if ex:
        raise HTTPException(
            409,
            f"Phone already registered (customer: {ex.get('name', '')} / {ex.get('id')})",
        )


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


async def _build_normalized_and_detect(
    tenant_id: str, body: "CustomerIn", exclude_id: Optional[str] = None,
) -> tuple[dict, dict, dict]:
    """Returns (norm_fields, hard, soft). Raises 409 on hard duplicate."""
    phone_n = normalize_phone(body.phone)
    email_n = normalize_email(body.email)
    name_n = normalize_name(body.name)
    await _ensure_unique_phone(tenant_id, phone_n, exclude_id=exclude_id)
    hard, soft = await detect_duplicates(
        tenant_id, phone_n, email_n, name_n, body.ward_id, exclude_id=exclude_id,
    )
    # Hard is normally caught by _ensure_unique_phone; keep defensive return.
    if hard["matched"]:
        raise HTTPException(409, "Phone already registered")
    norm = {
        "phone_normalized": phone_n,
        "email_normalized": email_n,
        "name_normalized": name_n,
    }
    return norm, hard, soft


# ============= Admin-side =============
@router.post("/customers")
async def admin_create_customer(body: CustomerIn,
                                user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_COORDINATOR))):
    if not (-90 <= body.latitude <= 90) or not (-180 <= body.longitude <= 180):
        raise HTTPException(400, "Invalid GPS")
    norm, hard, soft = await _build_normalized_and_detect(user["tenant_id"], body)
    lsgd_name = await _resolve_lsgd_name(user["tenant_id"], body.lsgd_id)
    customer_code = await generate_customer_code(user["tenant_id"], lsgd_name)
    zone_id = body.zone_id or await _auto_map_zone(user["tenant_id"], body.ward_id)
    duplicate_flag = {
        "hard": False,
        "soft": soft["matched"],
        "soft_matches": [
            {"id": m["id"], "name": m.get("name"),
             "customer_code": m.get("customer_code"),
             "reasons": m.get("reasons", []),
             "similarity": m.get("similarity")}
            for m in soft.get("matches", [])
        ],
    }
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        **body.model_dump(),
        **norm,
        "customer_code": customer_code,
        "zone_id": zone_id,
        # Iter-15: no direct activation — all entries go through the queue.
        "status": "pending_verification",
        "source": "admin",
        "created_at": now_iso(),
        "registered_at": now_iso(),
        "registered_by_type": user["role"],
        "registered_by_id": user["id"],
        "registered_by_name": user.get("name") or user.get("email"),
        "created_by": user["id"],
        "duplicate_flag": duplicate_flag,
    }
    await db.customers.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "customer.create", doc["id"],
                meta={"source": "admin", "soft_dup": soft["matched"]})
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
        # Allow the caller to use canonical or legacy values interchangeably.
        wanted = {status}
        if status == "pending_verification":
            wanted.add("pending")
        elif status == "active":
            wanted.add("approved")
        elif status == "pending":
            wanted.add("pending_verification")
        elif status == "approved":
            wanted.add("active")
        query["status"] = {"$in": list(wanted)}
    if ward_id:
        query["ward_id"] = ward_id
    if zone_id:
        query["zone_id"] = zone_id
    if q:
        query["$or"] = [
            {"name": {"$regex": q, "$options": "i"}},
            {"phone": {"$regex": q, "$options": "i"}},
            {"customer_code": {"$regex": q, "$options": "i"}},
        ]
    rows = await db.customers.find(query, {"_id": 0}).sort("created_at", -1).to_list(2000)
    for r in rows:
        r["status"] = _canon_status(r.get("status"))
    return rows


# -------- Duplicate validation (runs the same checks as create, no persist) --------
# NOTE: Must be declared BEFORE /customers/{cid} so FastAPI's matcher doesn't
# treat "validate" / "verification-queue" as a cid.
class ValidateIn(BaseModel):
    name: str
    phone: str
    email: Optional[str] = None
    ward_id: Optional[str] = None
    exclude_id: Optional[str] = None  # useful when editing an existing customer


@router.post("/customers/validate")
async def validate_customer_inputs(body: ValidateIn,
                                     user: dict = Depends(get_current_user)):
    phone_n = normalize_phone(body.phone)
    email_n = normalize_email(body.email)
    name_n = normalize_name(body.name)
    hard, soft = await detect_duplicates(
        user["tenant_id"], phone_n, email_n, name_n, body.ward_id, body.exclude_id,
    )
    return {
        "normalized": {
            "phone_normalized": phone_n,
            "email_normalized": email_n,
            "name_normalized": name_n,
        },
        "hard": hard,
        "soft": soft,
        "block": hard["matched"],
        "warn": soft["matched"],
    }


@router.get("/customers/verification-queue")
async def verification_queue(
    include_rejected: bool = False,
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_COORDINATOR)),
):
    statuses = ["pending_verification", "pending"]  # pending = legacy alias
    if include_rejected:
        statuses.append("rejected")
    rows = await db.customers.find(
        {"tenant_id": user["tenant_id"], "status": {"$in": statuses}},
        {"_id": 0},
    ).sort("created_at", -1).to_list(500)
    for r in rows:
        r["status"] = _canon_status(r.get("status"))
    return rows


@router.get("/customers/{cid}")
async def get_customer(cid: str, user: dict = Depends(get_current_user)):
    c = await db.customers.find_one({"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Not found")
    c["status"] = _canon_status(c.get("status"))
    return c


@router.put("/customers/{cid}")
async def update_customer(cid: str, body: CustomerIn,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR))):
    existing = await db.customers.find_one({"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Not found")
    phone_n = normalize_phone(body.phone)
    email_n = normalize_email(body.email)
    name_n = normalize_name(body.name)
    if phone_n != existing.get("phone_normalized"):
        await _ensure_unique_phone(user["tenant_id"], phone_n, exclude_id=cid)
    zone_id = body.zone_id or await _auto_map_zone(user["tenant_id"], body.ward_id)
    update_payload = body.model_dump()
    # Never regenerate/overwrite the immutable customer_code
    update_payload.pop("customer_code", None)
    update_payload.update({
        "phone_normalized": phone_n,
        "email_normalized": email_n,
        "name_normalized": name_n,
        "zone_id": zone_id,
    })
    await db.customers.update_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"$set": update_payload},
    )
    await audit(user["tenant_id"], user["id"], "customer.update", cid)
    return {"success": True}


@router.post("/customers/{cid}/verify")
async def verify_customer(cid: str, body: VerifyIn,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR))):
    # Accept legacy "approved" for backward compat from older frontends.
    raw = (body.decision or "").lower()
    decision = "active" if raw in ("approved", "active") else raw
    if decision not in ("active", "rejected"):
        raise HTTPException(400, "decision must be active (approved) or rejected")
    now = now_iso()
    update: dict = {
        "status": decision,
        "verified_by": user["id"],
        "verified_at": now,
        "verify_note": body.note,
    }
    if decision == "active":
        update["approved_at"] = now
        update["approved_by_id"] = user["id"]
        update["approved_by_name"] = user.get("name") or user.get("email")
    else:
        update["rejected_at"] = now
        update["rejected_by_id"] = user["id"]
        update["rejected_by_name"] = user.get("name") or user.get("email")
        update["rejected_reason"] = body.note
    res = await db.customers.update_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"$set": update},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], f"customer.verify.{decision}", cid,
                meta={"note": body.note})
    return {"success": True, "status": decision}


# -------- Merge duplicate into target --------
class MergeIn(BaseModel):
    target_id: str  # existing customer to absorb into


_PROTECTED_FIELDS = {
    "id", "tenant_id", "customer_code", "created_at", "registered_at",
    "registered_by_type", "registered_by_id", "registered_by_name",
    "phone", "phone_normalized", "created_by",
}


@router.post("/customers/{cid}/merge")
async def merge_customer(cid: str, body: MergeIn,
                         user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR))):
    if cid == body.target_id:
        raise HTTPException(400, "Cannot merge customer into itself")
    tid = user["tenant_id"]
    source = await db.customers.find_one({"id": cid, "tenant_id": tid}, {"_id": 0})
    target = await db.customers.find_one({"id": body.target_id, "tenant_id": tid}, {"_id": 0})
    if not source:
        raise HTTPException(404, "Source not found")
    if not target:
        raise HTTPException(404, "Target not found")

    # Fill any gaps on the target without overwriting existing truthy values
    updates: dict = {}
    for k, v in source.items():
        if k in _PROTECTED_FIELDS:
            continue
        if v in (None, "", [], {}):
            continue
        if not target.get(k):
            updates[k] = v
    if updates:
        await db.customers.update_one(
            {"id": body.target_id, "tenant_id": tid},
            {"$set": {**updates, "updated_at": now_iso()}},
        )
    # Flag source as merged-into target and rejected
    await db.customers.update_one(
        {"id": cid, "tenant_id": tid},
        {"$set": {
            "status": "rejected",
            "merged_into": body.target_id,
            "rejected_reason": "merged",
            "rejected_at": now_iso(),
            "rejected_by_id": user["id"],
            "rejected_by_name": user.get("name") or user.get("email"),
        }},
    )
    await audit(tid, user["id"], "customer.merge", cid,
                meta={"target_id": body.target_id, "filled_fields": list(updates.keys())})
    return {"success": True, "target_id": body.target_id, "filled_fields": list(updates.keys())}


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
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_COORDINATOR))):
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
                       user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR))):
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
    if not (-90 <= body.latitude <= 90) or not (-180 <= body.longitude <= 180):
        raise HTTPException(400, "Invalid GPS")
    norm, hard, soft = await _build_normalized_and_detect(tenant_id, body)
    lsgd_name = await _resolve_lsgd_name(tenant_id, body.lsgd_id)
    customer_code = await generate_customer_code(tenant_id, lsgd_name)
    zone_id = body.zone_id or await _auto_map_zone(tenant_id, body.ward_id)
    payload = body.model_dump(exclude={"otp"})
    duplicate_flag = {
        "hard": False,
        "soft": soft["matched"],
        "soft_matches": [
            {"id": m["id"], "name": m.get("name"),
             "customer_code": m.get("customer_code"),
             "reasons": m.get("reasons", []),
             "similarity": m.get("similarity")}
            for m in soft.get("matches", [])
        ],
    }
    doc = {
        "id": new_id(),
        "tenant_id": tenant_id,
        **payload,
        **norm,
        "customer_code": customer_code,
        "zone_id": zone_id,
        "status": "pending_verification",
        "source": "self",
        "created_at": now_iso(),
        "registered_at": now_iso(),
        "registered_by_type": "self",
        "registered_by_id": None,
        "registered_by_name": body.name,
        "duplicate_flag": duplicate_flag,
    }
    await db.customers.insert_one(doc)
    await audit(tenant_id, "public", "customer.self_register", doc["id"],
                meta={"phone": body.phone, "soft_dup": soft["matched"]})
    doc.pop("_id", None)
    # clear OTP
    await db.otps.delete_one({"tenant_id": tenant_id, "phone": body.phone})
    return doc
