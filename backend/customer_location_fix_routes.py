"""Fix customers imported without LSGD / ward (XX codes): list + manual fill + proper customer code."""
from __future__ import annotations

import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import (ROLE_ADMIN, ROLE_COORDINATOR, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW, ROLE_SUPERADMIN,
                  audit, db, now_iso, require_roles)
from customer_id_service import generate_customer_code

router = APIRouter(tags=["customer-location-fix"])
_staff = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW, ROLE_COORDINATOR)
_MISSING = {"$or": [{"lsgd_id": {"$in": [None, ""]}}, {"ward_id": {"$in": [None, ""]}},
                    {"customer_code": {"$regex": "^XX"}}]}
_PROJ = {"_id": 0, "id": 1, "name": 1, "customer_code": 1, "phone": 1, "address": 1, "house_name": 1,
         "landmark": 1, "latitude": 1, "longitude": 1, "district_id": 1, "lsgd_id": 1, "ward_id": 1,
         "status": 1, "created_at": 1}


@router.get("/customers-location-fix")
async def list_missing(page: int = 1, page_size: int = 50, q: Optional[str] = None,
                       user: dict = Depends(_staff)):
    tid = user["tenant_id"]
    query = {"tenant_id": tid, "deleted_at": {"$in": [None, ""]}, **_MISSING}
    if q and q.strip():
        qe = re.escape(q.strip())
        query = {"$and": [query, {"$or": [{"name": {"$regex": qe, "$options": "i"}},
                                          {"phone": {"$regex": qe, "$options": "i"}},
                                          {"customer_code": {"$regex": qe, "$options": "i"}}]}]}
    page_size = max(10, min(page_size, 200))
    total = await db.customers.count_documents(query)
    rows = await db.customers.find(query, _PROJ).sort("customer_code", 1).skip((max(page, 1) - 1) * page_size) \
        .limit(page_size).to_list(page_size)
    stats = {
        "xx_codes": await db.customers.count_documents({"tenant_id": tid, "customer_code": {"$regex": "^XX"}}),
        "no_lsgd_or_ward": await db.customers.count_documents(
            {"tenant_id": tid, "$or": [{"lsgd_id": {"$in": [None, ""]}}, {"ward_id": {"$in": [None, ""]}}]}),
    }
    return {"total": total, "page": page, "page_size": page_size, "rows": rows, "stats": stats}


class LocationFixIn(BaseModel):
    district_id: Optional[str] = None
    lsgd_id: str = Field(min_length=1)
    ward_id: str = Field(min_length=1)
    address: Optional[str] = Field(default=None, max_length=500)
    regenerate_code: bool = True


@router.patch("/customers-location-fix/{cid}")
async def fix_location(cid: str, body: LocationFixIn, user: dict = Depends(_staff)):
    tid = user["tenant_id"]
    c = await db.customers.find_one({"id": cid, "tenant_id": tid}, _PROJ)
    if not c:
        raise HTTPException(404, "Customer not found")
    lsgd = await db.locations.find_one({"id": body.lsgd_id, "tenant_id": tid, "type": "lsgd"}, {"_id": 0})
    ward = await db.locations.find_one({"id": body.ward_id, "tenant_id": tid, "type": "ward"}, {"_id": 0})
    if not lsgd or not ward or ward.get("parent_id") != lsgd["id"]:
        raise HTTPException(400, "Pick a valid LSGD and a ward inside it")
    upd = {"lsgd_id": lsgd["id"], "ward_id": ward["id"], "district_id": lsgd.get("parent_id") or body.district_id,
           "updated_at": now_iso(), "location_fixed_by": user["id"], "location_fixed_at": now_iso()}
    if body.address is not None and body.address.strip():
        upd["address"] = body.address.strip()
    push = {}
    old_code = c.get("customer_code") or ""
    if body.regenerate_code and old_code.startswith("XX"):
        new_code = await generate_customer_code(tid, lsgd.get("name") or "")
        if not new_code.startswith("XX"):
            upd["customer_code"] = new_code
            upd["old_customer_code"] = old_code
            push = {"$addToSet": {"legacy_codes": old_code}}
    await db.customers.update_one({"id": cid, "tenant_id": tid}, {"$set": upd, **push})
    await audit(tid, user["id"], "customer.location_fix", cid,
                meta={"lsgd": lsgd.get("name"), "ward": ward.get("name"), "old_code": old_code,
                      "new_code": upd.get("customer_code")})
    return {"success": True, "customer_code": upd.get("customer_code", old_code), "old_customer_code": old_code,
            "lsgd": lsgd.get("name"), "ward": ward.get("name")}
