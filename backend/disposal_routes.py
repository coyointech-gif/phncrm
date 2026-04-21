"""Module 10: Disposal / Godown Management."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from typing import Optional, List
from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
)

router = APIRouter(tags=["disposal"])


class CheckinIn(BaseModel):
    vehicle_id: str
    staff_id: Optional[str] = None
    trip_id: Optional[str] = None
    collected_weight_kg: float = Field(ge=0, default=0)


class ReceiveIn(BaseModel):
    checkin_id: str
    qr_code: str
    weight_kg: float = Field(ge=0)
    manual: bool = False


class ReconcileIn(BaseModel):
    checkin_id: str


@router.post("/disposal/checkin")
async def checkin(body: CheckinIn,
                  user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if not await db.vehicles.find_one({"id": body.vehicle_id, "tenant_id": user["tenant_id"]}):
        raise HTTPException(400, "Invalid vehicle")
    # ensure no open checkin for this vehicle
    open_ci = await db.disposal_checkins.find_one(
        {"tenant_id": user["tenant_id"], "vehicle_id": body.vehicle_id, "status": "open"},
        {"_id": 0},
    )
    if open_ci:
        raise HTTPException(400, "Vehicle already checked in; reconcile first")
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
           **body.model_dump(),
           "arrival_time": now_iso(), "exit_time": None,
           "received_weight_kg": 0, "received_bag_count": 0,
           "status": "open",
           "created_at": now_iso()}
    await db.disposal_checkins.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "disposal.checkin", doc["id"])
    doc.pop("_id", None)
    return doc


@router.post("/disposal/receive")
async def receive(body: ReceiveIn,
                  user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    ci = await db.disposal_checkins.find_one(
        {"id": body.checkin_id, "tenant_id": user["tenant_id"]}, {"_id": 0}
    )
    if not ci or ci["status"] != "open":
        raise HTTPException(400, "Invalid or closed check-in")
    qr = await db.qr_bags.find_one({"qr_code": body.qr_code, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not qr:
        raise HTTPException(404, "QR not found")
    if qr["status"] not in ("collected", "assigned"):
        raise HTTPException(400, f"QR in '{qr['status']}' cannot be received")
    # Mark QR as received
    await db.qr_bags.update_one(
        {"qr_code": body.qr_code, "tenant_id": user["tenant_id"]},
        {"$set": {"status": "received", "received_at": now_iso(),
                  "received_weight_kg": body.weight_kg,
                  "received_checkin_id": body.checkin_id,
                  "manual_flag": body.manual if body.manual else qr.get("manual_flag", False)}},
    )
    # Append receipt
    receipt = {
        "id": new_id(), "tenant_id": user["tenant_id"],
        "checkin_id": body.checkin_id, "qr_code": body.qr_code, "qr_id": qr["id"],
        "weight_kg": body.weight_kg, "manual": body.manual,
        "timestamp": now_iso(),
    }
    await db.disposal_receipts.insert_one(receipt)
    # Update checkin totals
    await db.disposal_checkins.update_one(
        {"id": body.checkin_id, "tenant_id": user["tenant_id"]},
        {"$inc": {"received_weight_kg": body.weight_kg, "received_bag_count": 1}},
    )
    if body.manual:
        await db.alerts.insert_one({
            "id": new_id(), "tenant_id": user["tenant_id"],
            "type": "disposal.manual_entry", "severity": "low",
            "target_id": body.qr_code, "message": f"Manual entry at disposal: {body.qr_code}",
            "status": "open", "created_at": now_iso(),
        })
    await audit(user["tenant_id"], user["id"], "disposal.receive", body.qr_code,
                meta={"checkin_id": body.checkin_id, "weight_kg": body.weight_kg})
    receipt.pop("_id", None)
    return receipt


@router.post("/disposal/reconcile")
async def reconcile(body: ReconcileIn,
                    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    ci = await db.disposal_checkins.find_one(
        {"id": body.checkin_id, "tenant_id": user["tenant_id"]}, {"_id": 0}
    )
    if not ci:
        raise HTTPException(404, "Not found")
    if ci["status"] != "open":
        raise HTTPException(400, "Already reconciled")
    collected = float(ci.get("collected_weight_kg", 0))
    received = float(ci.get("received_weight_kg", 0))
    diff = received - collected
    pct = (abs(diff) / collected * 100) if collected > 0 else 0
    mismatch = abs(diff) > 1.0 and pct > 3.0  # > 1kg & >3% diff
    update = {
        "status": "reconciled",
        "exit_time": now_iso(),
        "diff_kg": round(diff, 2),
        "diff_pct": round(pct, 2),
        "mismatch": mismatch,
        "reconciled_by": user["id"],
    }
    await db.disposal_checkins.update_one(
        {"id": body.checkin_id, "tenant_id": user["tenant_id"]},
        {"$set": update},
    )
    if mismatch:
        await db.alerts.insert_one({
            "id": new_id(), "tenant_id": user["tenant_id"],
            "type": "disposal.mismatch", "severity": "high",
            "target_id": body.checkin_id,
            "message": f"Weight mismatch: collected {collected}kg vs received {received}kg ({pct:.1f}%)",
            "status": "open", "created_at": now_iso(),
        })
    await audit(user["tenant_id"], user["id"], "disposal.reconcile", body.checkin_id,
                meta={"diff_kg": diff, "mismatch": mismatch})
    return {**ci, **update}


@router.get("/disposal/checkins")
async def list_checkins(status: Optional[str] = None,
                        user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if status:
        q["status"] = status
    return await db.disposal_checkins.find(q, {"_id": 0}).sort("arrival_time", -1).to_list(500)


@router.get("/disposal/receipts")
async def list_receipts(checkin_id: Optional[str] = None,
                        user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if checkin_id:
        q["checkin_id"] = checkin_id
    return await db.disposal_receipts.find(q, {"_id": 0}).sort("timestamp", -1).to_list(500)
