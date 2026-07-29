"""Module 8: Fleet Management — vehicles, trips, fuel, maintenance."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from typing import Optional
from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
)
from expense_routes import sync_fleet_expense, unlink_fleet_expense

router = APIRouter(tags=["fleet"])


class VehicleIn(BaseModel):
    vehicle_no: str
    type: str = "truck"  # truck, van, bike
    capacity_kg: float = Field(ge=0, default=0)
    status: str = "active"
    assigned_staff_id: Optional[str] = None
    current_odometer: float = Field(ge=0, default=0)


class TripIn(BaseModel):
    vehicle_id: str
    staff_id: Optional[str] = None
    start_time: str
    end_time: Optional[str] = None
    odometer_start: float
    odometer_end: Optional[float] = None
    distance: Optional[float] = None
    notes: str = ""


class FuelIn(BaseModel):
    vehicle_id: str
    date: str
    amount: float = Field(ge=0)
    liters: float = Field(ge=0)
    trip_id: Optional[str] = None


class MaintenanceIn(BaseModel):
    vehicle_id: str
    service_date: str
    next_due: Optional[str] = None
    cost: float = Field(ge=0, default=0)
    notes: str = ""


# ============= Vehicles =============
@router.post("/vehicles")
async def create_vehicle(body: VehicleIn,
                         user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if await db.vehicles.find_one({"tenant_id": user["tenant_id"], "vehicle_no": body.vehicle_no}):
        raise HTTPException(400, "Vehicle number already exists")
    if body.assigned_staff_id:
        clash = await db.vehicles.find_one(
            {"tenant_id": user["tenant_id"], "assigned_staff_id": body.assigned_staff_id},
            {"_id": 0},
        )
        if clash:
            raise HTTPException(400, "Staff already assigned to another vehicle")
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
           **body.model_dump(), "created_at": now_iso()}
    await db.vehicles.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "fleet.vehicle.create", doc["id"])
    doc.pop("_id", None)
    return doc


@router.get("/vehicles")
async def list_vehicles(user: dict = Depends(get_current_user)):
    return await db.vehicles.find({"tenant_id": user["tenant_id"]}, {"_id": 0}).to_list(2000)


@router.put("/vehicles/{vid}")
async def update_vehicle(vid: str, body: VehicleIn,
                         user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    existing = await db.vehicles.find_one({"id": vid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Not found")
    # Odometer cannot decrease
    if body.current_odometer < existing.get("current_odometer", 0):
        raise HTTPException(400, "Odometer cannot decrease")
    if body.assigned_staff_id and body.assigned_staff_id != existing.get("assigned_staff_id"):
        clash = await db.vehicles.find_one(
            {"tenant_id": user["tenant_id"],
             "assigned_staff_id": body.assigned_staff_id, "id": {"$ne": vid}},
            {"_id": 0},
        )
        if clash:
            raise HTTPException(400, "Staff already assigned to another vehicle")
    await db.vehicles.update_one(
        {"id": vid, "tenant_id": user["tenant_id"]},
        {"$set": body.model_dump()},
    )
    await audit(user["tenant_id"], user["id"], "fleet.vehicle.update", vid)
    return {"success": True}


@router.delete("/vehicles/{vid}")
async def delete_vehicle(vid: str,
                         user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    await db.vehicles.delete_one({"id": vid, "tenant_id": user["tenant_id"]})
    await audit(user["tenant_id"], user["id"], "fleet.vehicle.delete", vid)
    return {"success": True}


# ============= Trips =============
@router.post("/trips")
async def create_trip(body: TripIn,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    # Verify vehicle odometer
    v = await db.vehicles.find_one({"id": body.vehicle_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not v:
        raise HTTPException(400, "Invalid vehicle")
    if body.odometer_start < v.get("current_odometer", 0):
        raise HTTPException(400, "Odometer_start cannot be less than current odometer")
    data = body.model_dump()
    if data.get("odometer_end") is not None and data["odometer_end"] < data["odometer_start"]:
        raise HTTPException(400, "odometer_end < odometer_start")
    if data.get("odometer_end") is not None and data.get("distance") is None:
        data["distance"] = data["odometer_end"] - data["odometer_start"]
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
           **data, "created_at": now_iso()}
    await db.trips.insert_one(doc)
    # Update vehicle odometer
    if data.get("odometer_end") is not None:
        await db.vehicles.update_one(
            {"id": body.vehicle_id, "tenant_id": user["tenant_id"]},
            {"$set": {"current_odometer": data["odometer_end"]}},
        )
    await audit(user["tenant_id"], user["id"], "fleet.trip.create", doc["id"])
    doc.pop("_id", None)
    return doc


@router.get("/trips")
async def list_trips(vehicle_id: Optional[str] = None, staff_id: Optional[str] = None,
                     user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if vehicle_id:
        q["vehicle_id"] = vehicle_id
    if staff_id:
        q["staff_id"] = staff_id
    return await db.trips.find(q, {"_id": 0}).sort("start_time", -1).to_list(500)


# ============= Fuel =============
@router.post("/fuel")
async def create_fuel(body: FuelIn,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if not await db.vehicles.find_one({"id": body.vehicle_id, "tenant_id": user["tenant_id"]}):
        raise HTTPException(400, "Invalid vehicle")
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
           **body.model_dump(), "created_at": now_iso()}
    await db.fuel_logs.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "fleet.fuel.create", doc["id"])
    # Iter 134 — mirror into the Expense module.
    await sync_fleet_expense(
        kind="fleet_fuel", source_id=doc["id"],
        tenant_id=user["tenant_id"],
        expense_date=body.date, amount=body.amount,
        vehicle_id=body.vehicle_id,
        description=f"Fuel — {body.liters}L",
        created_by=user,
    )
    doc.pop("_id", None)
    return doc


@router.get("/fuel")
async def list_fuel(vehicle_id: Optional[str] = None,
                    user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if vehicle_id:
        q["vehicle_id"] = vehicle_id
    return await db.fuel_logs.find(q, {"_id": 0}).sort("date", -1).to_list(500)


@router.delete("/fuel/{fid}")
async def delete_fuel(fid: str,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    await db.fuel_logs.delete_one({"id": fid, "tenant_id": user["tenant_id"]})
    await audit(user["tenant_id"], user["id"], "fleet.fuel.delete", fid)
    # Iter 134 — drop the linked expense row too.
    await unlink_fleet_expense(kind="fleet_fuel", source_id=fid,
                                 tenant_id=user["tenant_id"])
    return {"success": True}


# ============= Maintenance =============
@router.post("/maintenance")
async def create_maint(body: MaintenanceIn,
                       user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
           **body.model_dump(), "created_at": now_iso()}
    await db.maintenance.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "fleet.maintenance.create", doc["id"])
    # Iter 134 — mirror into Expense (cost > 0 only).
    if body.cost and body.cost > 0:
        await sync_fleet_expense(
            kind="fleet_maintenance", source_id=doc["id"],
            tenant_id=user["tenant_id"],
            expense_date=body.service_date, amount=body.cost,
            vehicle_id=body.vehicle_id,
            description=body.notes or "Maintenance",
            created_by=user,
        )
    doc.pop("_id", None)
    return doc


@router.get("/maintenance")
async def list_maint(vehicle_id: Optional[str] = None,
                     user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if vehicle_id:
        q["vehicle_id"] = vehicle_id
    return await db.maintenance.find(q, {"_id": 0}).sort("service_date", -1).to_list(500)


@router.delete("/maintenance/{mid}")
async def delete_maint(mid: str,
                       user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    await db.maintenance.delete_one({"id": mid, "tenant_id": user["tenant_id"]})
    await audit(user["tenant_id"], user["id"], "fleet.maintenance.delete", mid)
    await unlink_fleet_expense(kind="fleet_maintenance", source_id=mid,
                                 tenant_id=user["tenant_id"])
    return {"success": True}
