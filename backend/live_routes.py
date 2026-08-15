"""Module 6: Live Operations Dashboard + Alerts."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional
from datetime import datetime, timezone
from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
)

router = APIRouter(tags=["live"])


class StaffPingIn(BaseModel):
    staff_id: str
    latitude: float
    longitude: float
    activity: str = "idle"  # idle, active, offline


class AlertAckIn(BaseModel):
    status: str = "acknowledged"  # acknowledged, closed


@router.get("/live/kpis")
async def live_kpis(date: Optional[str] = None, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    today = date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    total_tasks = await db.tasks.count_documents({"tenant_id": tid, "date": today})
    completed = await db.tasks.count_documents({"tenant_id": tid, "date": today, "status": "completed"})
    in_progress = await db.tasks.count_documents({"tenant_id": tid, "date": today, "status": "in_progress"})
    pending = await db.tasks.count_documents({"tenant_id": tid, "date": today, "status": "pending"})
    missed = await db.tasks.count_documents({"tenant_id": tid, "date": today, "status": "missed"})

    on_duty = await db.field_staff.count_documents({"tenant_id": tid, "status": "on_duty"})
    active_staff = await db.field_staff.count_documents({"tenant_id": tid, "status": "active"})
    alerts_open = await db.alerts.count_documents({"tenant_id": tid, "status": "open"})
    completion_pct = round((completed / total_tasks * 100), 1) if total_tasks else 0

    # Zone breakdown
    pipeline = [
        {"$match": {"tenant_id": tid, "date": today}},
        {"$group": {"_id": {"zone": "$zone_id", "status": "$status"}, "count": {"$sum": 1}}},
    ]
    rows = await db.tasks.aggregate(pipeline).to_list(2000)
    zone_rows = {}
    for r in rows:
        z = r["_id"]["zone"] or "unassigned"
        zone_rows.setdefault(z, {"zone_id": z, "total": 0, "completed": 0, "pending": 0, "missed": 0})
        zone_rows[z]["total"] += r["count"]
        s = r["_id"]["status"]
        if s in zone_rows[z]:
            zone_rows[z][s] = r["count"]

    return {
        "date": today,
        "total_tasks": total_tasks, "completed": completed, "in_progress": in_progress,
        "pending": pending, "missed": missed, "completion_pct": completion_pct,
        "on_duty": on_duty, "active_staff": active_staff, "alerts_open": alerts_open,
        "zones": list(zone_rows.values()),
    }


@router.get("/live/staff-locations")
async def staff_locations(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    rows = await db.staff_tracking.find({"tenant_id": tid}, {"_id": 0}).to_list(500)
    # Enrich with staff name
    staff_ids = list({r["staff_id"] for r in rows})
    staff = await db.field_staff.find(
        {"tenant_id": tid, "id": {"$in": staff_ids}},
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "role": 1},
    ).to_list(500)
    smap = {s["id"]: s for s in staff}
    for r in rows:
        s = smap.get(r["staff_id"])
        r["staff_name"] = s["name"] if s else r["staff_id"]
        r["role"] = s["role"] if s else "?"
    return rows


@router.post("/live/ping")
async def ping(body: StaffPingIn,
               user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    """Dev helper — in real system the mobile app pings this periodically."""
    if not (-90 <= body.latitude <= 90) or not (-180 <= body.longitude <= 180):
        raise HTTPException(400, "Invalid GPS")
    await db.staff_tracking.update_one(
        {"tenant_id": user["tenant_id"], "staff_id": body.staff_id},
        {"$set": {
            "tenant_id": user["tenant_id"], "staff_id": body.staff_id,
            "latitude": body.latitude, "longitude": body.longitude,
            "activity": body.activity, "updated_at": now_iso(),
        }},
        upsert=True,
    )
    # Iter 153 — also drop a breadcrumb into the rolling gps_pings feed
    # so EagleEye can draw the full day's route for this field staff.
    from gps_pings_service import record_ping
    await record_ping(
        tenant_id=user["tenant_id"], actor_id=body.staff_id, group="field",
        lat=body.latitude, lng=body.longitude, source="live_ping",
    )
    return {"success": True}


@router.get("/alerts")
async def list_alerts(status: Optional[str] = None, severity: Optional[str] = None,
                      user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if status:
        q["status"] = status
    if severity:
        q["severity"] = severity
    return await db.alerts.find(q, {"_id": 0}).sort("created_at", -1).to_list(500)


@router.post("/alerts/{aid}/ack")
async def ack_alert(aid: str, body: AlertAckIn,
                    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if body.status not in ("acknowledged", "closed"):
        raise HTTPException(400, "Invalid status")
    res = await db.alerts.update_one(
        {"id": aid, "tenant_id": user["tenant_id"]},
        {"$set": {"status": body.status, "handled_by": user["id"],
                  "handled_at": now_iso()}},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], f"alert.{body.status}", aid)
    return {"success": True}
