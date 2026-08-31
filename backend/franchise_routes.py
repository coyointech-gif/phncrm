"""Module 16: Franchise & Partner Management."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, EmailStr
from typing import Optional, List
from datetime import datetime, timezone, timedelta
from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
)

router = APIRouter(tags=["franchise"])


class FranchiseIn(BaseModel):
    name: str
    contact_person: str
    phone: str
    email: Optional[EmailStr] = None
    address: str = ""
    territory_ward_ids: List[str] = []
    revenue_share_pct: float = Field(ge=0, le=100, default=70.0)
    status: str = "pending"  # pending, active, suspended
    kyc_docs: List[str] = []  # just URLs/references


class FranchiseStatusIn(BaseModel):
    status: str
    note: Optional[str] = None


class TerritoryIn(BaseModel):
    ward_ids: List[str]


class TrainingIn(BaseModel):
    title: str
    description: str = ""
    mandatory: bool = False


# ============= Franchise CRUD =============
@router.post("/franchise")
async def create_franchise(body: FranchiseIn,
                            user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    # No overlap: wards already in another franchise
    tid = user["tenant_id"]
    for wid in body.territory_ward_ids:
        existing = await db.franchises.find_one(
            {"tenant_id": tid, "territory_ward_ids": wid, "status": {"$ne": "suspended"}},
            {"_id": 0, "name": 1},
        )
        if existing:
            raise HTTPException(400, f"Ward {wid} already in franchise '{existing['name']}'")
    doc = {"id": new_id(), "tenant_id": tid,
           **body.model_dump(),
           "created_by": user["id"], "created_at": now_iso()}
    await db.franchises.insert_one(doc)
    await audit(tid, user["id"], "franchise.create", doc["id"],
                meta={"name": body.name, "wards": len(body.territory_ward_ids)})
    doc.pop("_id", None)
    return doc


@router.get("/franchise")
async def list_franchises(status: Optional[str] = None,
                           user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if status:
        q["status"] = status
    rows = await db.franchises.find(q, {"_id": 0}).sort("created_at", -1).to_list(500)
    # attach performance: count of approved customers in territory + revenue
    for r in rows:
        wards = r.get("territory_ward_ids", []) or []
        cust_count = await db.customers.count_documents(
            {"tenant_id": user["tenant_id"], "ward_id": {"$in": wards}}
        )
        r["customer_count"] = cust_count
        r["ward_count"] = len(wards)
    return rows


@router.get("/franchise/training")
async def list_training(user: dict = Depends(get_current_user)):
    return await db.training_modules.find(
        {"tenant_id": user["tenant_id"]}, {"_id": 0}
    ).to_list(100)


@router.get("/franchise/{fid}")
async def get_franchise(fid: str, user: dict = Depends(get_current_user)):
    f = await db.franchises.find_one({"id": fid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not f:
        raise HTTPException(404, "Not found")
    return f


@router.put("/franchise/{fid}/territory")
async def set_territory(fid: str, body: TerritoryIn,
                         user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    tid = user["tenant_id"]
    for wid in body.ward_ids:
        existing = await db.franchises.find_one(
            {"tenant_id": tid, "territory_ward_ids": wid, "id": {"$ne": fid},
             "status": {"$ne": "suspended"}},
            {"_id": 0, "name": 1},
        )
        if existing:
            raise HTTPException(400, f"Ward {wid} already in franchise '{existing['name']}'")
    res = await db.franchises.update_one(
        {"id": fid, "tenant_id": tid},
        {"$set": {"territory_ward_ids": body.ward_ids, "updated_at": now_iso()}},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(tid, user["id"], "franchise.territory.update", fid,
                meta={"wards": len(body.ward_ids)})
    return {"success": True}


@router.post("/franchise/{fid}/status")
async def set_status(fid: str, body: FranchiseStatusIn,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    if body.status not in ("pending", "active", "suspended"):
        raise HTTPException(400, "Invalid status")
    res = await db.franchises.update_one(
        {"id": fid, "tenant_id": user["tenant_id"]},
        {"$set": {"status": body.status, "status_note": body.note,
                  "updated_at": now_iso()}},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], f"franchise.status.{body.status}", fid)
    return {"success": True}


@router.delete("/franchise/{fid}")
async def delete_franchise(fid: str,
                            user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    await db.franchises.delete_one({"id": fid, "tenant_id": user["tenant_id"]})
    await audit(user["tenant_id"], user["id"], "franchise.delete", fid)
    return {"success": True}


# ============= Payouts =============
@router.post("/franchise/{fid}/payout/compute")
async def compute_payout(fid: str, start: str, end: str,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    """Compute payout for period [start, end] YYYY-MM-DD inclusive."""
    tid = user["tenant_id"]
    f = await db.franchises.find_one({"id": fid, "tenant_id": tid}, {"_id": 0})
    if not f:
        raise HTTPException(404, "Not found")
    wards = f.get("territory_ward_ids", []) or []
    # Paid invoices where customer's ward is in territory
    customers = await db.customers.find(
        {"tenant_id": tid, "ward_id": {"$in": wards}},
        {"_id": 0, "id": 1},
    ).to_list(5000)
    cids = [c["id"] for c in customers]
    pipeline = [
        {"$match": {"tenant_id": tid, "payment_status": "paid",
                    "customer_id": {"$in": cids},
                    "date": {"$gte": start, "$lte": end}}},
        {"$group": {"_id": None, "gross": {"$sum": "$total"}, "count": {"$sum": 1}}},
    ]
    rows = await db.invoices.aggregate(pipeline).to_list(1)
    gross = rows[0]["gross"] if rows else 0.0
    count = rows[0]["count"] if rows else 0
    share_pct = float(f.get("revenue_share_pct", 0))
    payout = round(gross * share_pct / 100, 2)
    platform_fee = round(gross - payout, 2)
    doc = {
        "id": new_id(), "tenant_id": tid, "franchise_id": fid,
        "period_start": start, "period_end": end,
        "gross_revenue": round(gross, 2), "invoice_count": count,
        "share_pct": share_pct, "payout": payout, "platform_fee": platform_fee,
        "status": "computed",
        "created_at": now_iso(), "created_by": user["id"],
    }
    await db.payouts.insert_one(doc)
    await audit(tid, user["id"], "franchise.payout.compute", fid,
                meta={"payout": payout, "gross": gross})
    doc.pop("_id", None)
    return doc


@router.get("/franchise/{fid}/payouts")
async def list_payouts(fid: str, user: dict = Depends(get_current_user)):
    return await db.payouts.find(
        {"tenant_id": user["tenant_id"], "franchise_id": fid}, {"_id": 0}
    ).sort("created_at", -1).to_list(100)


# ============= Training =============
@router.post("/franchise/training")
async def add_training(body: TrainingIn,
                        user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
           **body.model_dump(), "created_at": now_iso()}
    await db.training_modules.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "franchise.training.create", doc["id"])
    doc.pop("_id", None)
    return doc
