"""Dashboard KPIs + Audit logs viewer."""
from fastapi import APIRouter, Depends, Query
from core import db, get_current_user, require_roles, ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard/kpis")
async def kpis(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    total_customers = await db.customers.count_documents({"tenant_id": tid})
    pending_customers = await db.customers.count_documents({"tenant_id": tid, "status": "pending"})
    approved_customers = await db.customers.count_documents({"tenant_id": tid, "status": "approved"})
    locations = await db.locations.count_documents({"tenant_id": tid})
    zones = await db.health_zones.count_documents({"tenant_id": tid})
    drop_points = await db.drop_locations.count_documents({"tenant_id": tid})
    staff = await db.users.count_documents({"tenant_id": tid})
    waste_types = await db.waste_types.count_documents({"tenant_id": tid})
    audit_today = await db.audit_logs.count_documents({"tenant_id": tid})

    # customers by status for chart
    by_status = [
        {"name": "Approved", "value": approved_customers},
        {"name": "Pending", "value": pending_customers},
        {"name": "Rejected",
         "value": await db.customers.count_documents({"tenant_id": tid, "status": "rejected"})},
    ]
    return {
        "total_customers": total_customers,
        "pending_customers": pending_customers,
        "approved_customers": approved_customers,
        "locations": locations,
        "zones": zones,
        "drop_points": drop_points,
        "staff": staff,
        "waste_types": waste_types,
        "audit_events": audit_today,
        "customers_by_status": by_status,
    }


@router.get("/audit-logs")
async def list_audit(limit: int = Query(100, le=500),
                     action: str = None,
                     user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    q = {"tenant_id": user["tenant_id"]}
    if action:
        q["action"] = {"$regex": action, "$options": "i"}
    logs = await db.audit_logs.find(q, {"_id": 0}).sort("timestamp", -1).to_list(limit)
    # resolve user names
    user_ids = list({row.get("user_id") for row in logs if row.get("user_id")})
    users = await db.users.find({"id": {"$in": user_ids}},
                                 {"_id": 0, "id": 1, "name": 1, "email": 1}).to_list(200)
    umap = {u["id"]: u for u in users}
    for row in logs:
        u = umap.get(row.get("user_id"))
        row["actor"] = u["name"] if u else row.get("user_id")
    return logs
