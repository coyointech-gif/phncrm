"""Module 9: QR Bag & Inventory."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from typing import Optional
from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
)

router = APIRouter(tags=["qr"])

LIFECYCLE = ["generated", "assigned", "collected", "received", "processed"]


class QrGenerateIn(BaseModel):
    count: int = Field(ge=1, le=5000)
    waste_type_id: Optional[str] = None
    batch_label: Optional[str] = None


class QrAssignIn(BaseModel):
    qr_id: str
    customer_id: str


class QrScanIn(BaseModel):
    qr_code: str
    transition: str  # collected, received, processed
    weight_kg: Optional[float] = None
    staff_id: Optional[str] = None
    manual: bool = False


def _qr_code(seq: int, batch: str) -> str:
    return f"RSG-{batch}-{seq:06d}"


@router.post("/qr/generate")
async def generate_qr(body: QrGenerateIn,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    batch_id = new_id()[:8].upper()
    batch_label = body.batch_label or batch_id
    # Determine starting seq
    last = await db.qr_bags.find({"tenant_id": user["tenant_id"]}, {"_id": 0}).sort("seq", -1).limit(1).to_list(1)
    start_seq = (last[0]["seq"] + 1) if last else 1
    docs = []
    for i in range(body.count):
        seq = start_seq + i
        docs.append({
            "id": new_id(), "tenant_id": user["tenant_id"],
            "seq": seq,
            "qr_code": _qr_code(seq, batch_label),
            "batch_id": batch_id, "batch_label": batch_label,
            "waste_type_id": body.waste_type_id,
            "status": "generated",
            "customer_id": None,
            "weight_kg": None,
            "created_at": now_iso(),
        })
    await db.qr_bags.insert_many(docs)
    await audit(user["tenant_id"], user["id"], "qr.batch.generate", batch_id,
                meta={"count": body.count})
    return {"batch_id": batch_id, "batch_label": batch_label, "count": body.count,
            "first_code": docs[0]["qr_code"], "last_code": docs[-1]["qr_code"]}


@router.get("/qr")
async def list_qr(status: Optional[str] = None, batch_id: Optional[str] = None,
                  customer_id: Optional[str] = None, limit: int = 200,
                  user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if status:
        q["status"] = status
    if batch_id:
        q["batch_id"] = batch_id
    if customer_id:
        q["customer_id"] = customer_id
    return await db.qr_bags.find(q, {"_id": 0}).sort("seq", -1).to_list(min(limit, 1000))


@router.get("/qr/batches")
async def list_batches(user: dict = Depends(get_current_user)):
    """Aggregated batches summary."""
    pipeline = [
        {"$match": {"tenant_id": user["tenant_id"]}},
        {"$group": {
            "_id": {"batch_id": "$batch_id", "batch_label": "$batch_label", "status": "$status"},
            "count": {"$sum": 1},
        }},
    ]
    rows = await db.qr_bags.aggregate(pipeline).to_list(5000)
    agg = {}
    for r in rows:
        b = r["_id"]["batch_id"]
        agg.setdefault(b, {"batch_id": b, "batch_label": r["_id"]["batch_label"],
                           "total": 0, "by_status": {}})
        agg[b]["total"] += r["count"]
        agg[b]["by_status"][r["_id"]["status"]] = r["count"]
    return list(agg.values())


@router.post("/qr/assign")
async def assign_qr(body: QrAssignIn,
                    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    qr = await db.qr_bags.find_one({"id": body.qr_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not qr:
        raise HTTPException(404, "QR not found")
    if qr["status"] != "generated":
        raise HTTPException(400, f"QR already in '{qr['status']}' state; only 'generated' can be assigned")
    cust = await db.customers.find_one({"id": body.customer_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not cust:
        raise HTTPException(400, "Invalid customer")
    await db.qr_bags.update_one(
        {"id": body.qr_id, "tenant_id": user["tenant_id"]},
        {"$set": {"status": "assigned", "customer_id": body.customer_id, "assigned_at": now_iso()}},
    )
    await audit(user["tenant_id"], user["id"], "qr.assign", body.qr_id,
                meta={"customer_id": body.customer_id})
    return {"success": True}


@router.post("/qr/scan")
async def scan_qr(body: QrScanIn,
                  user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if body.transition not in ("collected", "received", "processed"):
        raise HTTPException(400, "Invalid transition")
    qr = await db.qr_bags.find_one({"qr_code": body.qr_code, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not qr:
        raise HTTPException(404, "QR not found")
    order = {s: i for i, s in enumerate(LIFECYCLE)}
    if order[body.transition] <= order[qr["status"]]:
        raise HTTPException(400, f"Cannot move {qr['status']} -> {body.transition}")
    update = {"status": body.transition, "updated_at": now_iso(), f"{body.transition}_at": now_iso()}
    if body.weight_kg is not None:
        update[f"{body.transition}_weight_kg"] = body.weight_kg
    if body.staff_id:
        update[f"{body.transition}_by"] = body.staff_id
    if body.manual:
        update["manual_flag"] = True
        # create alert
        await db.alerts.insert_one({
            "id": new_id(), "tenant_id": user["tenant_id"],
            "type": "qr.manual_entry", "severity": "low",
            "target_id": qr["id"], "message": f"Manual entry on QR {body.qr_code}",
            "status": "open", "created_at": now_iso(),
        })
    await db.qr_bags.update_one(
        {"qr_code": body.qr_code, "tenant_id": user["tenant_id"]},
        {"$set": update},
    )
    await audit(user["tenant_id"], user["id"], f"qr.scan.{body.transition}", body.qr_code,
                meta={"manual": body.manual, "weight_kg": body.weight_kg})
    return {"success": True, "new_status": body.transition}


@router.get("/qr/inventory")
async def inventory(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    total = await db.qr_bags.count_documents({"tenant_id": tid})
    by_status = {}
    for s in LIFECYCLE:
        by_status[s] = await db.qr_bags.count_documents({"tenant_id": tid, "status": s})
    # missing = assigned+collected not received
    missing = by_status["assigned"] + by_status["collected"] - by_status["received"]
    return {"total": total, "by_status": by_status, "estimated_missing": max(0, missing)}
