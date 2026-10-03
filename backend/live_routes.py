"""Module 6: Live Operations Dashboard + Alerts."""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Optional
from datetime import datetime, timezone, timedelta
import csv, io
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
    # Iter 172 · drop bogus (0,0) pings and rows whose field_staff doc is
    # gone — they were the direct cause of the Live Ops map zooming out
    # to the whole planet.
    staff_ids = list({r["staff_id"] for r in rows})
    # Iter 240 · only surface staff that are currently ON DUTY (clocked in).
    # Logged-out staff must disappear from the live map — their last known
    # ping is stale and privacy-sensitive once their shift has ended.
    staff = await db.field_staff.find(
        {"tenant_id": tid, "id": {"$in": staff_ids}},
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "role": 1, "status": 1},
    ).to_list(500)
    smap = {s["id"]: s for s in staff}
    out = []
    for r in rows:
        try:
            lat = float(r.get("latitude")); lng = float(r.get("longitude"))
        except (TypeError, ValueError):
            continue
        if abs(lat) < 0.001 and abs(lng) < 0.001:
            continue  # unset / 0,0 ping
        s = smap.get(r["staff_id"])
        if not s:
            continue  # orphan tracking row
        if (s.get("status") or "").lower() != "on_duty":
            continue  # logged-out / off-duty staff hidden
        r["latitude"] = lat; r["longitude"] = lng
        r["staff_name"] = s["name"]
        r["role"] = s.get("role", "?")
        r["phone"] = s.get("phone")
        r["status"] = s.get("status")
        out.append(r)
    return out


# Iter 172 — customer geo-layer for the Live Operations map. Returns
# lightweight rows for every customer with valid lat/lng. Clients toggle
# this layer on/off; kept as a separate endpoint to avoid inflating
# /live/staff-locations for tenants with 3k+ customers.
@router.get("/live/customer-locations")
async def customer_locations(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    rows = []
    async for c in db.customers.find(
        {"tenant_id": tid, "status": {"$ne": "deleted"}},
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1,
         "priority_tier": 1, "latitude": 1, "longitude": 1,
         "last_location": 1, "location": 1,
         "responsible_field_staff_id": 1,
         "responsible_field_staff_name": 1},
    ):
        ll = c.get("last_location") or c.get("location") or {}
        # Iter 172 · explicit None checks so a legitimate 0.0 coord
        # doesn't silently fall through the `or` chain.
        def _pick(*vals):
            for v in vals:
                if v is not None: return v
            return None
        lat = _pick(c.get("latitude"), ll.get("lat"), ll.get("latitude"))
        lng = _pick(c.get("longitude"), ll.get("lng"), ll.get("longitude"))
        try:
            lat = float(lat); lng = float(lng)
        except (TypeError, ValueError):
            continue
        rows.append({
            "id": c["id"], "name": c.get("name"), "phone": c.get("phone"),
            "customer_code": c.get("customer_code"),
            "priority_tier": c.get("priority_tier"),
            "latitude": lat, "longitude": lng,
            "responsible_field_staff_id": c.get("responsible_field_staff_id"),
            "responsible_field_staff_name": c.get("responsible_field_staff_name"),
        })
    return rows


@router.post("/live/ping")
async def ping(body: StaffPingIn,
               user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    """Dev helper — in real system the mobile app pings this periodically."""
    if not (-90 <= body.latitude <= 90) or not (-180 <= body.longitude <= 180):
        raise HTTPException(400, "Invalid GPS")
    # Iter 210 — reject Null Island (uninitialised GPS reading). A real
    # (0,0) fix is in the Atlantic and we don't operate there.
    if abs(body.latitude) < 0.0005 and abs(body.longitude) < 0.0005:
        raise HTTPException(400, "GPS fix not ready (null island)")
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


# =====================================================================
# Iter 240 · Bulk alert operations
# =====================================================================
class AlertClearIn(BaseModel):
    status: Optional[str] = None     # only clear alerts matching this status
    severity: Optional[str] = None   # only clear alerts matching this severity
    scope: str = "open"              # "open" | "all"
    confirm: bool = False            # safety flag — must be true


@router.post("/alerts/clear-all")
async def clear_all_alerts(
    body: AlertClearIn,
    user: dict = Depends(require_roles(
        ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)),
):
    """Bulk-close every alert matching the given filter.

    * scope="open" (default) → only closes OPEN alerts.
    * scope="all"            → marks every non-closed alert as closed too.

    All matched rows get status="closed", handled_by + handled_at set
    to the actor + now, and an audit row is written with the total
    count (not per-alert) so audit logs don't drown in a bulk-clear."""
    if not body.confirm:
        raise HTTPException(400, "confirm=true required for bulk clear")
    q: dict = {"tenant_id": user["tenant_id"]}
    if body.scope == "open":
        q["status"] = {"$ne": "closed"}
    if body.status:
        q["status"] = body.status
    if body.severity:
        q["severity"] = body.severity
    now = now_iso()
    res = await db.alerts.update_many(
        q,
        {"$set": {"status": "closed",
                   "handled_by": user["id"],
                   "handled_at": now,
                   "cleared_by_bulk": True}},
    )
    await audit(user["tenant_id"], user["id"], "alert.clear-all", "bulk",
                 meta={"matched": res.matched_count,
                          "modified": res.modified_count,
                          "scope": body.scope,
                          "severity": body.severity,
                          "status_filter": body.status})
    return {"success": True, "cleared": res.modified_count,
             "matched": res.matched_count}


@router.get("/alerts/export.csv")
async def export_alerts_csv(
    status: Optional[str] = None,
    severity: Optional[str] = None,
    days: int = 90,
    user: dict = Depends(require_roles(
        ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)),
):
    """CSV export of alerts matching the filter."""
    q: dict = {"tenant_id": user["tenant_id"]}
    if status:   q["status"] = status
    if severity: q["severity"] = severity
    if days > 0:
        since = (datetime.now(timezone.utc) -
                   timedelta(days=max(1, min(days, 3650)))).isoformat()
        q["created_at"] = {"$gte": since}
    rows = await db.alerts.find(q, {"_id": 0}) \
        .sort("created_at", -1).to_list(10000)

    # Enrich handled_by with staff/user name for readability
    handler_ids = list({r.get("handled_by") for r in rows if r.get("handled_by")})
    name_map: dict = {}
    if handler_ids:
        async for u in db.users.find(
            {"id": {"$in": handler_ids},
              "tenant_id": user["tenant_id"]},
            {"_id": 0, "id": 1, "name": 1}):
            name_map[u["id"]] = u.get("name") or ""

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "created_at", "severity", "type", "message", "status",
        "handled_by", "handled_at", "staff_id", "subject_id",
    ])
    for r in rows:
        writer.writerow([
            r.get("created_at", ""),
            r.get("severity", ""),
            r.get("type", ""),
            (r.get("message") or "").replace("\n", " "),
            r.get("status", ""),
            name_map.get(r.get("handled_by") or "", r.get("handled_by") or ""),
            r.get("handled_at", ""),
            r.get("staff_id", ""),
            r.get("subject_id", ""),
        ])
    buf.seek(0)
    fname = f"alerts-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M')}.csv"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
