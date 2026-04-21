"""Master Control: Locations, Health Zones, Collection Schedules, Drop Locations."""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from typing import Optional, List
from core import (
    db, get_current_user, get_tenant_id, audit, new_id, now_iso,
    require_roles, ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE,
)

router = APIRouter(tags=["master"])

LOC_TYPES = ["state", "district", "lsgd", "ward"]
HIERARCHY = {"state": None, "district": "state", "lsgd": "district", "ward": "lsgd"}


# ---------------- Models ----------------
class LocationIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    type: str
    parent_id: Optional[str] = None


class ZoneIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    ward_ids: List[str] = []


class ScheduleIn(BaseModel):
    zone_id: Optional[str] = None
    ward_id: Optional[str] = None
    days: List[str]
    start_time: str
    end_time: str


class DropLocationIn(BaseModel):
    name: str
    latitude: float
    longitude: float
    zone_id: Optional[str] = None
    available_days: List[str] = []
    start_time: str = "06:00"
    end_time: str = "18:00"


# ============= Locations =============
@router.post("/locations")
async def create_location(body: LocationIn, request: Request,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if body.type not in LOC_TYPES:
        raise HTTPException(400, "Invalid type")
    expected_parent = HIERARCHY[body.type]
    if expected_parent is None:
        if body.parent_id:
            raise HTTPException(400, "State cannot have parent")
    else:
        if not body.parent_id:
            raise HTTPException(400, f"{body.type} requires a {expected_parent} parent")
        parent = await db.locations.find_one(
            {"id": body.parent_id, "tenant_id": user["tenant_id"], "type": expected_parent}, {"_id": 0}
        )
        if not parent:
            raise HTTPException(400, f"Invalid parent. A {body.type} must be created under a {expected_parent}")
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "name": body.name,
        "type": body.type,
        "parent_id": body.parent_id,
        "created_at": now_iso(),
    }
    await db.locations.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "master.location.create", doc["id"],
                meta={"type": body.type, "name": body.name})
    doc.pop("_id", None)
    return doc


@router.get("/locations")
async def list_locations(type: Optional[str] = None, parent_id: Optional[str] = None,
                         user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if type:
        q["type"] = type
    if parent_id:
        q["parent_id"] = parent_id
    items = await db.locations.find(q, {"_id": 0}).to_list(5000)
    return items


@router.get("/locations/tree")
async def location_tree(user: dict = Depends(get_current_user)):
    items = await db.locations.find({"tenant_id": user["tenant_id"]}, {"_id": 0}).to_list(10000)
    by_parent = {}
    for it in items:
        by_parent.setdefault(it.get("parent_id"), []).append(it)

    def build(node):
        return {**node, "children": [build(c) for c in by_parent.get(node["id"], [])]}

    roots = [build(r) for r in by_parent.get(None, [])]
    return roots


@router.put("/locations/{loc_id}")
async def update_location(loc_id: str, body: LocationIn,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    loc = await db.locations.find_one({"id": loc_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not loc:
        raise HTTPException(404, "Not found")
    await db.locations.update_one(
        {"id": loc_id, "tenant_id": user["tenant_id"]},
        {"$set": {"name": body.name}},
    )
    await audit(user["tenant_id"], user["id"], "master.location.update", loc_id)
    return {"success": True}


@router.delete("/locations/{loc_id}")
async def delete_location(loc_id: str,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    loc = await db.locations.find_one({"id": loc_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not loc:
        raise HTTPException(404, "Not found")
    # check children
    child = await db.locations.find_one({"parent_id": loc_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if child:
        raise HTTPException(400, "Cannot delete: has child locations")
    # check linked customers
    cust = await db.customers.find_one(
        {"$or": [{"ward_id": loc_id}, {"lsgd_id": loc_id}], "tenant_id": user["tenant_id"]}, {"_id": 0}
    )
    if cust:
        raise HTTPException(400, "Cannot delete: linked to customers")
    await db.locations.delete_one({"id": loc_id, "tenant_id": user["tenant_id"]})
    await audit(user["tenant_id"], user["id"], "master.location.delete", loc_id)
    return {"success": True}


# ============= Health Zones =============
@router.post("/zones")
async def create_zone(body: ZoneIn,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    # Ward can only belong to one zone: check
    for wid in body.ward_ids:
        existing = await db.health_zone_wards.find_one(
            {"tenant_id": user["tenant_id"], "ward_id": wid}, {"_id": 0}
        )
        if existing:
            raise HTTPException(400, f"Ward {wid} already in another zone")
    zone = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "name": body.name,
        "created_at": now_iso(),
    }
    await db.health_zones.insert_one(zone)
    for wid in body.ward_ids:
        await db.health_zone_wards.insert_one({
            "id": new_id(), "tenant_id": user["tenant_id"],
            "zone_id": zone["id"], "ward_id": wid,
        })
    await audit(user["tenant_id"], user["id"], "master.zone.create", zone["id"],
                meta={"name": body.name, "wards": len(body.ward_ids)})
    zone.pop("_id", None)
    return zone


@router.get("/zones")
async def list_zones(user: dict = Depends(get_current_user)):
    zones = await db.health_zones.find({"tenant_id": user["tenant_id"]}, {"_id": 0}).to_list(1000)
    for z in zones:
        links = await db.health_zone_wards.find(
            {"tenant_id": user["tenant_id"], "zone_id": z["id"]}, {"_id": 0}
        ).to_list(1000)
        z["ward_ids"] = [ln["ward_id"] for ln in links]
    return zones


@router.put("/zones/{zone_id}")
async def update_zone(zone_id: str, body: ZoneIn,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    zone = await db.health_zones.find_one({"id": zone_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not zone:
        raise HTTPException(404, "Not found")
    # validate exclusivity
    for wid in body.ward_ids:
        existing = await db.health_zone_wards.find_one(
            {"tenant_id": user["tenant_id"], "ward_id": wid, "zone_id": {"$ne": zone_id}}, {"_id": 0}
        )
        if existing:
            raise HTTPException(400, f"Ward {wid} already in another zone")
    await db.health_zones.update_one(
        {"id": zone_id, "tenant_id": user["tenant_id"]},
        {"$set": {"name": body.name}},
    )
    await db.health_zone_wards.delete_many({"tenant_id": user["tenant_id"], "zone_id": zone_id})
    for wid in body.ward_ids:
        await db.health_zone_wards.insert_one({
            "id": new_id(), "tenant_id": user["tenant_id"],
            "zone_id": zone_id, "ward_id": wid,
        })
    await audit(user["tenant_id"], user["id"], "master.zone.update", zone_id)
    return {"success": True}


@router.delete("/zones/{zone_id}")
async def delete_zone(zone_id: str,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    await db.health_zone_wards.delete_many({"tenant_id": user["tenant_id"], "zone_id": zone_id})
    await db.health_zones.delete_one({"id": zone_id, "tenant_id": user["tenant_id"]})
    await audit(user["tenant_id"], user["id"], "master.zone.delete", zone_id)
    return {"success": True}


# ============= Collection Schedules =============
@router.post("/schedules")
async def create_schedule(body: ScheduleIn,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if not body.days:
        raise HTTPException(400, "At least one day required")
    if not body.zone_id and not body.ward_id:
        raise HTTPException(400, "Either zone_id or ward_id required")
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "zone_id": body.zone_id,
        "ward_id": body.ward_id,
        "days": body.days,
        "start_time": body.start_time,
        "end_time": body.end_time,
        "created_at": now_iso(),
    }
    await db.collection_schedules.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "master.schedule.create", doc["id"])
    doc.pop("_id", None)
    return doc


@router.get("/schedules")
async def list_schedules(user: dict = Depends(get_current_user)):
    return await db.collection_schedules.find({"tenant_id": user["tenant_id"]}, {"_id": 0}).to_list(1000)


@router.put("/schedules/{sid}")
async def update_schedule(sid: str, body: ScheduleIn,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if not body.days:
        raise HTTPException(400, "At least one day required")
    res = await db.collection_schedules.update_one(
        {"id": sid, "tenant_id": user["tenant_id"]},
        {"$set": body.model_dump()},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "master.schedule.update", sid)
    return {"success": True}


@router.delete("/schedules/{sid}")
async def delete_schedule(sid: str,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    await db.collection_schedules.delete_one({"id": sid, "tenant_id": user["tenant_id"]})
    await audit(user["tenant_id"], user["id"], "master.schedule.delete", sid)
    return {"success": True}


# ============= Drop Locations =============
@router.post("/drop-locations")
async def create_drop(body: DropLocationIn,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if not (-90 <= body.latitude <= 90) or not (-180 <= body.longitude <= 180):
        raise HTTPException(400, "Invalid GPS coordinates")
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
           **body.model_dump(), "created_at": now_iso()}
    await db.drop_locations.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "master.drop.create", doc["id"])
    doc.pop("_id", None)
    return doc


@router.get("/drop-locations")
async def list_drops(user: dict = Depends(get_current_user)):
    return await db.drop_locations.find({"tenant_id": user["tenant_id"]}, {"_id": 0}).to_list(1000)


@router.put("/drop-locations/{did}")
async def update_drop(did: str, body: DropLocationIn,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if not (-90 <= body.latitude <= 90) or not (-180 <= body.longitude <= 180):
        raise HTTPException(400, "Invalid GPS coordinates")
    res = await db.drop_locations.update_one(
        {"id": did, "tenant_id": user["tenant_id"]},
        {"$set": body.model_dump()},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "master.drop.update", did)
    return {"success": True}


@router.delete("/drop-locations/{did}")
async def delete_drop(did: str,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    await db.drop_locations.delete_one({"id": did, "tenant_id": user["tenant_id"]})
    await audit(user["tenant_id"], user["id"], "master.drop.delete", did)
    return {"success": True}
