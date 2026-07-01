"""Collection & Disposal Agencies — CRUD for super-admin.

Two related collections:
  - `collection_agencies` — who picks up waste (Rescigo, Franchise Partner,
                             Municipality, NGO, Private Agency etc.)
  - `disposal_agencies`   — where waste ends up (KEIL, IMAGE CBWTF,
                             Maridi Eco Industries, etc.)

Both are tagged with state + district so registration certificates can
show a dropdown filtered by the customer's LSGD region.
"""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import (
    db, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, get_current_user,
)

router = APIRouter(tags=["agencies"])
ADMIN_DEP = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN)

# ---------- shared model ----------
class AgencyIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    kind: str = Field(default="collection",
                       description="collection | disposal")
    state: str = Field("", max_length=60)
    district: str = Field("", max_length=60)
    lsgd_name: str = Field("", max_length=120,
                            description="Optional LSGD name (Panchayat/Municipality/Corporation)")
    lsgd_type: str = Field("", max_length=40,
                            description="panchayat | municipality | corporation")
    address: str = Field("", max_length=400)
    contact_person: str = Field("", max_length=80)
    phone: str = Field("", max_length=25)
    email: str = Field("", max_length=100)
    logo_url: str = Field("", max_length=500)
    license_no: str = Field("", max_length=60,
                             description="CPCB/SPCB licence for disposal agencies")
    valid_until: str = Field("", max_length=15,
                              description="Licence expiry ISO date (YYYY-MM-DD)")
    notes: str = Field("", max_length=400)
    active: bool = True

    def normalise(self) -> dict:
        if self.kind not in ("collection", "disposal"):
            raise HTTPException(400, "kind must be 'collection' or 'disposal'")
        return self.model_dump()


def _collection(kind: str):
    if kind == "collection":
        return db.collection_agencies
    if kind == "disposal":
        return db.disposal_agencies
    raise HTTPException(400, "kind must be 'collection' or 'disposal'")


# ---------- Endpoints ----------
@router.get("/agencies")
async def list_agencies(kind: str,
                         state: Optional[str] = None,
                         district: Optional[str] = None,
                         active_only: bool = False,
                         user: dict = Depends(get_current_user)):
    """List agencies of a given `kind` (`collection` | `disposal`),
    optionally filtered by state/district. Read-only for any signed-in
    staff so the certificate wizard can populate its dropdowns."""
    q: dict = {"tenant_id": user["tenant_id"]}
    if state:
        q["state"] = state
    if district:
        q["district"] = district
    if active_only:
        q["active"] = True
    return await _collection(kind).find(q, {"_id": 0}).sort("name", 1).to_list(1000)


@router.post("/agencies")
async def create_agency(body: AgencyIn, user: dict = Depends(ADMIN_DEP)):
    payload = body.normalise()
    coll = _collection(payload["kind"])
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
            **payload, "created_at": now_iso(),
            "created_by": user["id"]}
    await coll.insert_one(doc)
    await audit(user["tenant_id"], user["id"],
                f"agency.{payload['kind']}.create", doc["id"])
    doc.pop("_id", None)
    return doc


@router.put("/agencies/{aid}")
async def update_agency(aid: str, body: AgencyIn,
                          user: dict = Depends(ADMIN_DEP)):
    payload = body.normalise()
    payload["updated_at"] = now_iso()
    payload["updated_by"] = user["id"]
    coll = _collection(payload["kind"])
    res = await coll.update_one(
        {"id": aid, "tenant_id": user["tenant_id"]}, {"$set": payload},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"],
                f"agency.{payload['kind']}.update", aid)
    return {"success": True}


@router.delete("/agencies/{aid}")
async def delete_agency(aid: str, kind: str,
                          user: dict = Depends(ADMIN_DEP)):
    coll = _collection(kind)
    res = await coll.delete_one({"id": aid, "tenant_id": user["tenant_id"]})
    if res.deleted_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], f"agency.{kind}.delete", aid)
    return {"success": True}


# Bulk-seed helper — creates a starter set of Kerala agencies on first run.
async def seed_defaults():
    import os
    tid = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
    if await db.disposal_agencies.count_documents({"tenant_id": tid}) > 0:
        return
    disposals = [
        {"name": "KEIL — Kerala Enviro Infrastructure Ltd",
         "kind": "disposal", "state": "Kerala", "district": "Palakkad",
         "address": "Ambalappara, Palakkad",
         "license_no": "SPCB/KL/CBWTF/012", "phone": "+91 484 265 0233"},
        {"name": "IMAGE CBWTF",
         "kind": "disposal", "state": "Kerala", "district": "Thiruvananthapuram",
         "address": "IMAGE Building, Vellayambalam, Trivandrum",
         "license_no": "SPCB/KL/CBWTF/008"},
        {"name": "Maridi Eco Industries",
         "kind": "disposal", "state": "Karnataka", "district": "Bengaluru Rural",
         "address": "Anekal, Bengaluru",
         "license_no": "SPCB/KA/CBWTF/041"},
    ]
    for d in disposals:
        await db.disposal_agencies.insert_one({
            "id": new_id(), "tenant_id": tid, **d,
            "active": True, "created_at": now_iso(),
        })

    collections = [
        {"name": "Rescigo Health",
         "state": "Kerala", "district": "Thiruvananthapuram",
         "contact_person": "Ops Desk", "phone": "+91 70259 67117"},
        {"name": "React Disaster Management",
         "state": "Kerala", "district": "Ernakulam"},
        {"name": "Trivandrum Corporation",
         "state": "Kerala", "district": "Thiruvananthapuram",
         "lsgd_name": "Thiruvananthapuram Corporation",
         "lsgd_type": "corporation"},
        {"name": "Ernakulam Municipal Council",
         "state": "Kerala", "district": "Ernakulam",
         "lsgd_name": "Ernakulam Municipality",
         "lsgd_type": "municipality"},
    ]
    for c in collections:
        await db.collection_agencies.insert_one({
            "id": new_id(), "tenant_id": tid, "kind": "collection",
            **c, "active": True, "created_at": now_iso(),
        })
