"""Government User Module — read-only dashboards with jurisdiction filtering.

Role: `govt`. A government user is bound to a jurisdiction — state / district / LSGD.
All endpoints return only records belonging to that jurisdiction.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from core import db, get_current_user, require_roles, ROLE_GOVT

router = APIRouter(prefix="/gov", tags=["gov"])


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def _jurisdiction_filter(user: dict) -> dict:
    """Return a MongoDB query filter restricting to the gov user's jurisdiction.

    Filtering is applied on customer/zone/ward collections by:
      - state_id (broadest)
      - district_id
      - lsgd_id (narrowest)
    """
    q: dict = {"tenant_id": user["tenant_id"]}
    if user.get("gov_lsgd_id"):
        q["lsgd_id"] = user["gov_lsgd_id"]
    elif user.get("gov_district_id"):
        q["district_id"] = user["gov_district_id"]
    elif user.get("gov_state_id"):
        q["state_id"] = user["gov_state_id"]
    return q


@router.get("/me")
async def me(user: dict = Depends(require_roles(ROLE_GOVT))):
    return {
        "id": user["id"], "name": user.get("name"), "email": user.get("email"),
        "role": user["role"],
        "jurisdiction": {
            "state_id": user.get("gov_state_id"),
            "district_id": user.get("gov_district_id"),
            "lsgd_id": user.get("gov_lsgd_id"),
        },
        "department": user.get("gov_department"),
    }


@router.get("/summary")
async def summary(user: dict = Depends(require_roles(ROLE_GOVT))):
    jq = await _jurisdiction_filter(user)

    # Customers in jurisdiction
    cust_q = {**jq, "status": {"$in": ["active", "approved"]}}
    total_customers = await db.customers.count_documents(cust_q)
    pending_customers = await db.customers.count_documents(
        {**jq, "status": {"$in": ["pending_verification", "pending"]}}
    )

    # Waste collected (last 30 days) from qr_bags filtered by customer jurisdiction
    # Simpler: aggregate qr_bags tied to customers within jurisdiction
    since = (_utcnow() - timedelta(days=30)).isoformat()
    # Build jurisdiction-aware customer id list (projection)
    cust_ids = [
        c["id"] async for c in db.customers.find(cust_q, {"_id": 0, "id": 1})
    ]
    waste_pipeline = [
        {"$match": {"tenant_id": user["tenant_id"],
                     "collected_at": {"$gte": since},
                     "customer_id": {"$in": cust_ids} if cust_ids else {"$in": [""]}}},
        {"$group": {"_id": None,
                     "bags": {"$sum": 1},
                     "kg": {"$sum": "$collected_weight_kg"},
                     "co2": {"$sum": "$co2_kg"}}},
    ]
    agg = await db.qr_bags.aggregate(waste_pipeline).to_list(1)
    wm = agg[0] if agg else {"bags": 0, "kg": 0, "co2": 0}

    # Zones / wards
    zones = await db.health_zones.count_documents(jq)
    wards = await db.locations.count_documents({**jq, "type": "ward"})

    # Complaints (last 30 days) for customers in jurisdiction
    complaints_open = await db.tickets.count_documents({
        "tenant_id": user["tenant_id"],
        "customer_id": {"$in": cust_ids} if cust_ids else {"$in": [""]},
        "status": {"$in": ["open", "in_progress"]},
    })

    return {
        "jurisdiction": {
            "state_id": user.get("gov_state_id"),
            "district_id": user.get("gov_district_id"),
            "lsgd_id": user.get("gov_lsgd_id"),
        },
        "customers": {"active": total_customers, "pending": pending_customers},
        "zones": zones,
        "wards": wards,
        "waste_30d": {
            "bags": int(wm.get("bags") or 0),
            "kg": round(float(wm.get("kg") or 0), 2),
            "co2_kg": round(float(wm.get("co2") or 0), 2),
        },
        "complaints_open": complaints_open,
    }


@router.get("/customers")
async def list_customers(limit: int = 500,
                          user: dict = Depends(require_roles(ROLE_GOVT))):
    jq = await _jurisdiction_filter(user)
    rows = await db.customers.find(
        jq, {"_id": 0, "password_hash": 0, "kyc_documents": 0},
    ).sort("created_at", -1).to_list(min(limit, 1000))
    return rows


@router.get("/zones")
async def list_zones(user: dict = Depends(require_roles(ROLE_GOVT))):
    jq = await _jurisdiction_filter(user)
    return await db.health_zones.find(jq, {"_id": 0}).to_list(1000)


@router.get("/compliance-map")
async def compliance_map(user: dict = Depends(require_roles(ROLE_GOVT))):
    """Return customer GPS points + a simple compliance score (0-100)."""
    jq = await _jurisdiction_filter(user)
    cursor = db.customers.find(
        {**jq, "latitude": {"$ne": None}},
        {"_id": 0, "id": 1, "name": 1, "customer_code": 1, "latitude": 1,
         "longitude": 1, "status": 1, "ward_id": 1, "zone_id": 1},
    )
    points = []
    async for c in cursor:
        # Score: active = 100, pending = 50, inactive = 30, else = 40
        s = c.get("status")
        score = 100 if s in ("active", "approved") else (
            50 if s and "pending" in s else (30 if s == "inactive" else 40)
        )
        c["score"] = score
        points.append(c)
    return {"count": len(points), "points": points}


@router.get("/waste-report")
async def waste_report(period: str = "monthly",
                        user: dict = Depends(require_roles(ROLE_GOVT))):
    jq = await _jurisdiction_filter(user)
    now = _utcnow()
    if period == "daily":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "weekly":
        start = (now - timedelta(days=7)).replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "yearly":
        start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    else:
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    cust_ids = [
        c["id"] async for c in db.customers.find(jq, {"_id": 0, "id": 1})
    ]
    from_iso = start.isoformat()
    pipeline = [
        {"$match": {"tenant_id": user["tenant_id"],
                     "collected_at": {"$gte": from_iso},
                     "customer_id": {"$in": cust_ids} if cust_ids else {"$in": [""]}}},
        {"$group": {"_id": "$waste_type_id",
                     "bags": {"$sum": 1},
                     "kg": {"$sum": "$collected_weight_kg"},
                     "co2": {"$sum": "$co2_kg"}}},
    ]
    rows = await db.qr_bags.aggregate(pipeline).to_list(500)
    # resolve waste type names
    wt_ids = [r["_id"] for r in rows if r.get("_id")]
    wtm: dict = {}
    if wt_ids:
        async for wt in db.waste_types.find(
            {"tenant_id": user["tenant_id"], "id": {"$in": wt_ids}},
            {"_id": 0, "id": 1, "waste_name": 1, "category": 1},
        ):
            wtm[wt["id"]] = wt
    out = []
    for r in rows:
        wt = wtm.get(r.get("_id"), {})
        out.append({
            "waste_type_id": r.get("_id"),
            "waste_name": wt.get("waste_name") or "Unknown",
            "category": wt.get("category"),
            "bags": int(r.get("bags") or 0),
            "kg": round(float(r.get("kg") or 0), 2),
            "co2_kg": round(float(r.get("co2") or 0), 2),
        })
    out.sort(key=lambda x: -x["kg"])
    return {"period": period, "from": from_iso, "to": now.isoformat(), "rows": out}


@router.get("/complaints")
async def list_complaints(status: Optional[str] = None,
                           user: dict = Depends(require_roles(ROLE_GOVT))):
    jq = await _jurisdiction_filter(user)
    cust_ids = [
        c["id"] async for c in db.customers.find(jq, {"_id": 0, "id": 1})
    ]
    q = {"tenant_id": user["tenant_id"],
         "customer_id": {"$in": cust_ids} if cust_ids else {"$in": [""]}}
    if status:
        q["status"] = status
    rows = await db.tickets.find(q, {"_id": 0}).sort("created_at", -1).to_list(500)
    return rows
