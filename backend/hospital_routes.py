"""Hospital directory — used by:
  • Ambulance partners to declare which hospitals they're attached to
  • Ambulance drop-address picker to show attached hospitals to customers
  • Super-admin CMS to maintain the master list

Endpoints:
  /admin/hospitals               CRUD (super-admin)
  /admin/hospitals/lookup        Search dropdown for the service-partner form
  /me/hospitals/attached         Customer — attached to a given ambulance partner
"""
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, require_roles, audit, get_current_customer

ADMIN_DEP = require_roles("superadmin", "admin")
CUST_DEP = Depends(get_current_customer)


admin_router = APIRouter(prefix="/admin/hospitals", tags=["admin-hospitals"])
customer_router = APIRouter(tags=["customer-hospitals"])


def _scope(user: dict) -> dict:
    return {"tenant_id": user["tenant_id"]}


# ─────────── Models ───────────
class HospitalIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=160)
    speciality: Optional[str] = None
    is_super_speciality: bool = False
    has_trauma_care: bool = False
    has_road_accident_care: bool = False
    has_air_ambulance: bool = False
    state: Optional[str] = None
    district: Optional[str] = None
    lsgd: Optional[str] = None
    address: Optional[str] = None
    pincode: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    is_active: bool = True


class HospitalUpdate(BaseModel):
    name: Optional[str] = None
    speciality: Optional[str] = None
    is_super_speciality: Optional[bool] = None
    has_trauma_care: Optional[bool] = None
    has_road_accident_care: Optional[bool] = None
    has_air_ambulance: Optional[bool] = None
    state: Optional[str] = None
    district: Optional[str] = None
    lsgd: Optional[str] = None
    address: Optional[str] = None
    pincode: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    is_active: Optional[bool] = None


# ─────────── Admin CRUD ───────────
@admin_router.get("")
async def list_hospitals(
    q: Optional[str] = None,
    state: Optional[str] = None,
    district: Optional[str] = None,
    is_active: Optional[bool] = None,
    limit: int = 200,
    user: dict = Depends(ADMIN_DEP),
):
    query = _scope(user)
    if q:
        query["$or"] = [
            {"name": {"$regex": q, "$options": "i"}},
            {"speciality": {"$regex": q, "$options": "i"}},
            {"district": {"$regex": q, "$options": "i"}},
        ]
    if state: query["state"] = state
    if district: query["district"] = district
    if is_active is not None: query["is_active"] = is_active
    docs = await db.hospitals.find(query, {"_id": 0}).sort("name", 1).limit(limit).to_list(length=limit)
    return {"hospitals": docs, "count": len(docs)}


@admin_router.get("/lookup")
async def hospital_lookup(q: Optional[str] = None, limit: int = 30,
                           user: dict = Depends(ADMIN_DEP)):
    """Lightweight search — used by the ambulance-partner attach-hospital picker."""
    query = {**_scope(user), "is_active": True}
    if q:
        query["name"] = {"$regex": q, "$options": "i"}
    docs = await db.hospitals.find(
        query,
        {"_id": 0, "id": 1, "name": 1, "district": 1, "state": 1,
         "speciality": 1, "is_super_speciality": 1,
         "has_trauma_care": 1, "has_air_ambulance": 1},
    ).sort("name", 1).limit(limit).to_list(length=limit)
    return {"hospitals": docs}


@admin_router.post("")
async def create_hospital(body: HospitalIn, user: dict = Depends(ADMIN_DEP)):
    hid = new_id()
    doc = {
        "id": hid,
        **_scope(user),
        **body.model_dump(),
        "created_at": now_iso(),
        "created_by_id": user["id"],
    }
    await db.hospitals.insert_one(doc)
    doc.pop("_id", None)
    await audit(user["tenant_id"], user["id"], "hospital.create", hid)
    return doc


@admin_router.get("/{hid}")
async def get_hospital(hid: str, user: dict = Depends(ADMIN_DEP)):
    doc = await db.hospitals.find_one({"id": hid, **_scope(user)}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Hospital not found")
    return doc


@admin_router.put("/{hid}")
async def update_hospital(hid: str, body: HospitalUpdate, user: dict = Depends(ADMIN_DEP)):
    upd = {k: v for k, v in body.model_dump(exclude_none=True).items()}
    if not upd:
        raise HTTPException(400, "Nothing to update")
    upd["updated_at"] = now_iso()
    r = await db.hospitals.update_one(
        {"id": hid, **_scope(user)}, {"$set": upd},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Hospital not found")
    doc = await db.hospitals.find_one({"id": hid, **_scope(user)}, {"_id": 0})
    await audit(user["tenant_id"], user["id"], "hospital.update", hid)
    return doc


@admin_router.delete("/{hid}")
async def delete_hospital(hid: str, user: dict = Depends(ADMIN_DEP)):
    r = await db.hospitals.delete_one({"id": hid, **_scope(user)})
    if r.deleted_count == 0:
        raise HTTPException(404, "Hospital not found")
    await audit(user["tenant_id"], user["id"], "hospital.delete", hid)
    return {"ok": True}


# ─────────── Customer ───────────
@customer_router.get("/me/ambulance/{pid}/hospitals")
async def attached_hospitals_for_customer(
    pid: str, cust: dict = CUST_DEP,
):
    """Returns hospitals attached to an ambulance partner. When the partner
    has the "any hospital" flag set (or no explicit attachments), the entire
    active hospital directory is returned so the customer can still pick."""
    p = await db.service_partners.find_one(
        {"id": pid, "tenant_id": cust["tenant_id"], "is_active": True},
        {"_id": 0, "attached_hospital_ids": 1, "any_hospital": 1},
    )
    if not p:
        raise HTTPException(404, "Ambulance partner not found")
    if p.get("any_hospital") or not p.get("attached_hospital_ids"):
        query = {"tenant_id": cust["tenant_id"], "is_active": True}
    else:
        query = {"tenant_id": cust["tenant_id"], "is_active": True,
                  "id": {"$in": list(p["attached_hospital_ids"])}}
    docs = await db.hospitals.find(
        query,
        {"_id": 0, "id": 1, "name": 1, "speciality": 1, "is_super_speciality": 1,
         "has_trauma_care": 1, "has_road_accident_care": 1, "has_air_ambulance": 1,
         "district": 1, "state": 1, "address": 1, "phone": 1, "lat": 1, "lng": 1},
    ).sort("name", 1).limit(200).to_list(length=200)
    return {"hospitals": docs, "any_hospital": bool(p.get("any_hospital"))}
