"""Field Staff Mobile App: OTP login, start-duty → collect (QR scan) → end-duty."""
import os
import secrets
import urllib.parse
from datetime import datetime, timezone, timedelta
import asyncio
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import (
    db, audit, new_id, now_iso, create_staff_token, get_current_staff,
)
from workforce_routes import (
    _active_session as _workforce_active_session,
    _recalc as _workforce_recalc,
    _utcnow as _workforce_utcnow,
    IDLE_THRESHOLD_SEC as _WORKFORCE_IDLE_SEC,
)

router = APIRouter(tags=["staff-app"])

LIFECYCLE = ["generated", "assigned", "collected", "received", "processed"]


def _default_tenant(request: Request) -> str:
    return request.headers.get("X-Tenant-Id") or os.environ.get(
        "DEFAULT_TENANT_ID", "tenant_rescigo_default"
    )


# ---------------- Models ----------------
class OTPReqIn(BaseModel):
    phone: str = Field(min_length=6, max_length=20)


class OTPVerifyIn(BaseModel):
    phone: str
    otp: str
    device_id: Optional[str] = None


class StartDutyIn(BaseModel):
    latitude: float
    longitude: float
    odometer_start: Optional[float] = None
    vehicle_id: Optional[str] = None


class PingIn(BaseModel):
    latitude: float
    longitude: float
    activity: str = "active"  # active, idle, break


class CollectIn(BaseModel):
    qr_code: str
    weight_kg: float = Field(ge=0)
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    manual: bool = False  # true when typed instead of scanned


# Iter 170 — multi-select bag collection. Field staff picks a set of the
# customer's currently in-house bags and marks them all collected in one
# tap. `weight_kg` per bag is optional (falls back to the delivered /
# assigned weight when known, else 0 — staff can refine later on the
# collection summary screen).
class BulkCollectItem(BaseModel):
    qr_code: str
    weight_kg: Optional[float] = None


class BulkCollectIn(BaseModel):
    items: List[BulkCollectItem]
    latitude: Optional[float] = None
    longitude: Optional[float] = None


class EndDutyIn(BaseModel):
    latitude: float
    longitude: float
    odometer_end: Optional[float] = None
    notes: str = ""


# ---------------- Auth ----------------

async def _sr_prepaid(sr):
    from invoice_prepaid import sr_prepaid_info
    return await sr_prepaid_info(sr["tenant_id"], sr["id"]) if sr and sr.get("tenant_id") else None

@router.post("/public/staff/login/otp")
async def staff_otp(body: OTPReqIn, request: Request):
    tenant_id = _default_tenant(request)
    staff = await db.field_staff.find_one(
        {"tenant_id": tenant_id, "phone": body.phone}, {"_id": 0}
    )
    if not staff:
        raise HTTPException(404, "Phone not registered as staff")
    if staff.get("status") == "inactive":
        raise HTTPException(403, "Staff account inactive")
    otp = "".join(str(secrets.randbelow(10)) for _ in range(6))
    await db.otps.update_one(
        {"tenant_id": tenant_id, "phone": body.phone},
        {"$set": {"tenant_id": tenant_id, "phone": body.phone, "otp": otp,
                  "purpose": "staff_login", "created_at": now_iso()}},
        upsert=True,
    )
    from sms_gateway import deliver_otp
    return {"sent": True, **await deliver_otp(tenant_id, body.phone, otp, "staff_login", staff.get("email"))}


@router.post("/public/staff/login/verify")
async def staff_verify(body: OTPVerifyIn, request: Request):
    tenant_id = _default_tenant(request)
    doc = await db.otps.find_one({"tenant_id": tenant_id, "phone": body.phone}, {"_id": 0})
    if not doc or doc.get("otp") != body.otp or doc.get("purpose") != "staff_login":
        raise HTTPException(400, "Invalid OTP")
    staff = await db.field_staff.find_one(
        {"tenant_id": tenant_id, "phone": body.phone}, {"_id": 0}
    )
    if not staff:
        raise HTTPException(404, "Staff not found")
    if staff.get("status") == "inactive":
        raise HTTPException(403, "Staff account inactive")
    # Device binding: if staff has device_id set & mismatch → reject
    if staff.get("device_id") and body.device_id and staff["device_id"] != body.device_id:
        raise HTTPException(403, "Device not authorised for this staff. Contact admin.")
    # Auto-bind first device
    if body.device_id and not staff.get("device_id"):
        await db.field_staff.update_one(
            {"id": staff["id"], "tenant_id": tenant_id},
            {"$set": {"device_id": body.device_id}},
        )
        staff["device_id"] = body.device_id

    await db.otps.delete_one({"tenant_id": tenant_id, "phone": body.phone})
    token = create_staff_token(staff["id"], staff["phone"], tenant_id, body.device_id or "")
    await audit(tenant_id, staff["id"], "staff.login", meta={"phone": body.phone})
    return {
        "token": token,
        "staff": {
            "id": staff["id"], "name": staff["name"], "phone": staff["phone"],
            "role": staff.get("role"), "status": staff.get("status"),
            "zone_id": staff.get("zone_id"),
        },
    }


# ---------------- Profile + duty state ----------------
@router.get("/staff-app/me")
async def me(staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    # Iter 170 — auto-idle end removed at user request; kept the call so
    # any residual idle-accounting side effects still run.
    await _workforce_active_session(tid, staff["id"])
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    att = await db.attendance.find_one(
        {"tenant_id": tid, "staff_id": staff["id"], "date": today},
        {"_id": 0},
    )
    return {
        "staff": {
            "id": staff["id"], "name": staff["name"], "phone": staff["phone"],
            "role": staff.get("role"), "status": staff.get("status"),
        },
        "duty": att,
        "on_duty": bool(att and att.get("end_at") is None and att.get("start_at")),
    }


@router.post("/staff-app/logout")
async def staff_logout(staff: dict = Depends(get_current_staff)):
    """Stop any active duty session before the token is discarded on-device.
    This enforces the 'logout ⇒ duty stops' contract."""
    ws = await _workforce_active_session(staff["tenant_id"], staff["id"])
    if ws:
        # workforce_routes helper handles session-close + attendance-close +
        # field_staff.status + staff_tracking.activity in one atomic block
        from workforce_routes import _auto_end_field_staff_duty
        await _auto_end_field_staff_duty(staff["tenant_id"], staff["id"],
                                          ws, reason="logout")
    await audit(staff["tenant_id"], staff["id"], "staff.logout", staff["phone"])
    return {"success": True}


@router.get("/staff-app/summary")
async def summary(staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    total = await db.tasks.count_documents(
        {"tenant_id": tid, "assigned_staff_id": staff["id"], "date": today}
    )
    done = await db.tasks.count_documents(
        {"tenant_id": tid, "assigned_staff_id": staff["id"], "date": today, "status": "completed"}
    )
    pending = await db.tasks.count_documents(
        {"tenant_id": tid, "assigned_staff_id": staff["id"], "date": today, "status": "pending"}
    )
    in_prog = await db.tasks.count_documents(
        {"tenant_id": tid, "assigned_staff_id": staff["id"], "date": today, "status": "in_progress"}
    )
    # bags collected today
    start_iso = f"{today}T00:00:00+00:00"
    bags = await db.qr_bags.count_documents(
        {"tenant_id": tid, "collected_by": staff["id"], "collected_at": {"$gte": start_iso}}
    )
    wt_rows = await db.qr_bags.aggregate([
        {"$match": {"tenant_id": tid, "collected_by": staff["id"],
                     "collected_at": {"$gte": start_iso}}},
        {"$group": {"_id": None, "kg": {"$sum": "$collected_weight_kg"}}},
    ]).to_list(1)
    kg = wt_rows[0]["kg"] if wt_rows else 0
    att = await db.attendance.find_one(
        {"tenant_id": tid, "staff_id": staff["id"], "date": today}, {"_id": 0}
    )
    return {
        "date": today,
        "tasks": {"total": total, "done": done, "pending": pending, "in_progress": in_prog},
        "bags_collected": bags,
        "kg_collected": round(kg, 2),
        "duty": att,
    }


# ---------------- Nearby overlays (Iter 170) ----------------
# One-shot endpoint that gathers everything the TaskMap layer picker
# needs: other on-duty field staff, drop / godown locations, and the
# staff's currently-assigned customers with GPS. Client filters by
# radius and layer chips.
def _haversine_km(a_lat: float, a_lng: float, b_lat: float, b_lng: float) -> float:
    from math import radians, sin, cos, atan2, sqrt
    R = 6371.0
    d_lat = radians(b_lat - a_lat); d_lng = radians(b_lng - a_lng)
    la1 = radians(a_lat); la2 = radians(b_lat)
    h = sin(d_lat / 2) ** 2 + cos(la1) * cos(la2) * sin(d_lng / 2) ** 2
    return 2 * R * atan2(sqrt(h), sqrt(1 - h))


@router.get("/staff-app/nearby")
async def nearby_overlays(
    lat: float, lng: float,
    radius_km: float = 5.0,
    staff: dict = Depends(get_current_staff),
):
    tid = staff["tenant_id"]
    if not (-90 <= lat <= 90) or not (-180 <= lng <= 180):
        raise HTTPException(400, "Invalid GPS")
    radius_km = max(0.5, min(radius_km, 50.0))

    # 1 · Other field staff — live positions from staff_tracking, excluding
    # self and offline entries.
    other_staff = []
    async for row in db.staff_tracking.find(
        {"tenant_id": tid, "staff_id": {"$ne": staff["id"]},
         "activity": {"$ne": "offline"}},
        {"_id": 0, "staff_id": 1, "latitude": 1, "longitude": 1,
         "activity": 1, "updated_at": 1},
    ):
        try:
            plat = float(row.get("latitude")); plng = float(row.get("longitude"))
        except (TypeError, ValueError):
            continue
        km = _haversine_km(lat, lng, plat, plng)
        if km > radius_km:
            continue
        fs = await db.field_staff.find_one(
            {"id": row["staff_id"], "tenant_id": tid},
            {"_id": 0, "name": 1, "phone": 1, "role": 1},
        )
        if not fs:
            continue
        other_staff.append({
            "id": row["staff_id"], "name": fs.get("name"),
            "phone": fs.get("phone"), "role": fs.get("role"),
            "lat": plat, "lng": plng,
            "activity": row.get("activity"), "km": round(km, 2),
        })

    # 2 · Drop locations & 3 · Godowns — single collection, split by `access`.
    drops = []
    godowns = []
    async for d in db.drop_locations.find(
        {"tenant_id": tid},
        {"_id": 0, "id": 1, "name": 1, "latitude": 1, "longitude": 1,
         "access": 1, "available_days": 1, "start_time": 1, "end_time": 1},
    ):
        try:
            plat = float(d.get("latitude")); plng = float(d.get("longitude"))
        except (TypeError, ValueError):
            continue
        km = _haversine_km(lat, lng, plat, plng)
        if km > radius_km:
            continue
        item = {
            "id": d["id"], "name": d.get("name"),
            "lat": plat, "lng": plng, "km": round(km, 2),
            "available_days": d.get("available_days") or [],
            "start_time": d.get("start_time"),
            "end_time": d.get("end_time"),
        }
        if (d.get("access") or "public") == "private":
            godowns.append(item)
        else:
            drops.append(item)

    # 4 · Customers assigned to this staff with GPS (permanent responsibility
    # OR pending/in-progress task today or later).
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    cust_ids: set = set()
    async for t in db.tasks.find(
        {"tenant_id": tid, "assigned_staff_id": staff["id"],
         "status": {"$in": ["pending", "in_progress"]},
         "date": {"$gte": today}},
        {"_id": 0, "customer_id": 1},
    ):
        if t.get("customer_id"): cust_ids.add(t["customer_id"])
    async for c in db.customers.find(
        {"tenant_id": tid, "responsible_field_staff_id": staff["id"]},
        {"_id": 0, "id": 1},
    ):
        cust_ids.add(c["id"])
    customers = []
    if cust_ids:
        async for c in db.customers.find(
            {"tenant_id": tid, "id": {"$in": list(cust_ids)}},
            {"_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1,
             "priority_tier": 1, "latitude": 1, "longitude": 1,
             "last_location": 1, "location": 1},
        ):
            ll = c.get("last_location") or c.get("location") or {}
            # Iter 170 · prefer the registered service address; fall back to
            # the customer's own last-known phone ping only if that's absent.
            plat = c.get("latitude") or ll.get("lat") or ll.get("latitude")
            plng = c.get("longitude") or ll.get("lng") or ll.get("longitude")
            try:
                plat = float(plat); plng = float(plng)
            except (TypeError, ValueError):
                continue
            km = _haversine_km(lat, lng, plat, plng)
            if km > radius_km:
                continue
            customers.append({
                "id": c["id"], "name": c.get("name"), "phone": c.get("phone"),
                "customer_code": c.get("customer_code"),
                "priority_tier": c.get("priority_tier"),
                "lat": plat, "lng": plng, "km": round(km, 2),
            })

    # Sort each layer by distance so the client can render nearest-first.
    other_staff.sort(key=lambda x: x["km"])
    drops.sort(key=lambda x: x["km"])
    godowns.sort(key=lambda x: x["km"])
    customers.sort(key=lambda x: x["km"])
    return {
        "center": {"lat": lat, "lng": lng},
        "radius_km": radius_km,
        "field_staff": other_staff,
        "drop_locations": drops,
        "godowns": godowns,
        "customers": customers,
    }


# ---------------- Duty ----------------
@router.post("/staff-app/start-duty")
async def start_duty(body: StartDutyIn, staff: dict = Depends(get_current_staff)):
    if not (-90 <= body.latitude <= 90) or not (-180 <= body.longitude <= 180):
        raise HTTPException(400, "Invalid GPS")
    # Iter 210 — reject Null Island (0,0). Staff can't start duty without
    # a real GPS fix; letting it through pins them off the coast of Africa
    # on the EagleEye map for the rest of the day.
    if abs(body.latitude) < 0.0005 and abs(body.longitude) < 0.0005:
        raise HTTPException(400, "GPS fix not ready — please enable location and retry")
    tid = staff["tenant_id"]
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    existing = await db.attendance.find_one(
        {"tenant_id": tid, "staff_id": staff["id"], "date": today}, {"_id": 0}
    )
    if existing and existing.get("start_at") and not existing.get("end_at"):
        raise HTTPException(400, "Duty already started for today")
    doc = {
        "id": existing["id"] if existing else new_id(),
        "tenant_id": tid,
        "staff_id": staff["id"],
        "staff_name": staff["name"],
        "date": today,
        "start_at": now_iso(),
        "start_location": {"latitude": body.latitude, "longitude": body.longitude},
        "odometer_start": body.odometer_start,
        "vehicle_id": body.vehicle_id,
        "end_at": None,
        "bags_collected": 0,
        "total_kg": 0.0,
    }
    await db.attendance.update_one(
        {"tenant_id": tid, "staff_id": staff["id"], "date": today},
        {"$set": doc}, upsert=True,
    )
    # mark staff on_duty + initial ping
    await db.field_staff.update_one(
        {"id": staff["id"], "tenant_id": tid},
        {"$set": {"status": "on_duty"}},
    )
    await db.staff_tracking.update_one(
        {"tenant_id": tid, "staff_id": staff["id"]},
        {"$set": {"tenant_id": tid, "staff_id": staff["id"],
                  "latitude": body.latitude, "longitude": body.longitude,
                  "activity": "active", "updated_at": now_iso()}},
        upsert=True,
    )
    # Also create a workforce duty session (for breaks / idle / payroll tracking)
    if not await _workforce_active_session(tid, staff["id"]):
        now_ws = _workforce_utcnow().isoformat()
        await db.staff_duty_sessions.insert_one({
            "id": new_id(), "tenant_id": tid, "staff_id": staff["id"],
            "start_time": now_ws, "end_time": None,
            "events": [{"ts": now_ws, "type": "start_duty",
                         "gps": {"latitude": body.latitude, "longitude": body.longitude}}],
            "last_activity_ts": now_ws,
            "status": "ON_DUTY_ACTIVE",
            "break_ms": 0, "inactive_ms": 0, "active_ms": 0,
            "inactive_ms_accum": 0,
        })
    await audit(tid, staff["id"], "staff.duty.start")
    import wc_notify
    asyncio.create_task(wc_notify.on_duty_started(tid, staff))
    return {"success": True, "duty": doc}


@router.post("/staff-app/ping")
async def ping(body: PingIn, staff: dict = Depends(get_current_staff)):
    if not (-90 <= body.latitude <= 90) or not (-180 <= body.longitude <= 180):
        raise HTTPException(400, "Invalid GPS")
    # Iter 210 — silently ignore Null Island (0,0). The staff app fires
    # its first ping before the browser's GPS has a real fix; letting
    # that write through parks the marker off the coast of Africa in
    # EagleEye. Returning 200 with no-op keeps the retry loop happy.
    if abs(body.latitude) < 0.0005 and abs(body.longitude) < 0.0005:
        return {"success": True, "skipped": "no_gps_fix_yet"}
    await db.staff_tracking.update_one(
        {"tenant_id": staff["tenant_id"], "staff_id": staff["id"]},
        {"$set": {"tenant_id": staff["tenant_id"], "staff_id": staff["id"],
                  "latitude": body.latitude, "longitude": body.longitude,
                  "activity": body.activity, "updated_at": now_iso()}},
        upsert=True,
    )
    # Iter 153 — persist a rolling breadcrumb for the EagleEye map.
    from gps_pings_service import record_ping
    await record_ping(
        tenant_id=staff["tenant_id"], actor_id=staff["id"], group="field",
        lat=body.latitude, lng=body.longitude, source="staff_app_ping",
    )
    # Heartbeat into workforce session for 5-min auto-idle accounting
    s = await _workforce_active_session(staff["tenant_id"], staff["id"])
    if s:
        from datetime import datetime as _dt, timezone as _tz
        def _p(v):
            try:
                return _dt.fromisoformat((v or "").replace("Z", "+00:00"))
            except Exception:
                return None
        now = _workforce_utcnow()
        last = _p(s.get("last_activity_ts")) or now
        gap = (now - last).total_seconds()
        upd = {"last_activity_ts": now.isoformat()}
        if s["status"] == "ON_DUTY_ACTIVE" and gap > _WORKFORCE_IDLE_SEC:
            upd["inactive_ms_accum"] = (s.get("inactive_ms_accum", 0) or 0) + int(
                (gap - _WORKFORCE_IDLE_SEC) * 1000
            )
        if s["status"] != "ON_BREAK":
            upd["status"] = "ON_DUTY_ACTIVE"
        await db.staff_duty_sessions.update_one({"id": s["id"]}, {"$set": upd})
    return {"success": True}


# Iter 130 — Route deviation alarm. Field staff app calls this when the
# staff is moving AWAY from their next assigned stop (distance to the
# stop grew across 3+ consecutive GPS pings). The event is logged and a
# lightweight office notification is dropped into `office_alerts` so the
# ops dashboard can flash a banner without needing WebSockets. Rate-limit
# to 1 alert per (staff, task) every 5 minutes so we don't spam ops when
# a staff drives around a block.
class RouteDeviationIn(BaseModel):
    task_id: str
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    distance_km: float = Field(ge=0, le=20000)
    trend_km: float  # signed — positive = moving away


@router.post("/staff-app/route-deviation")
async def route_deviation(body: RouteDeviationIn,
                            staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    # Auth boundary: the task must exist in this tenant AND be assigned to
    # the calling staff. Otherwise a compromised device could spam ops with
    # fake alerts for any random task_id.
    task = await db.tasks.find_one(
        {"tenant_id": tid, "id": body.task_id},
        {"_id": 0, "id": 1, "customer_name": 1, "customer_id": 1,
         "sr_request_no": 1, "assigned_staff_id": 1, "status": 1},
    )
    if not task:
        raise HTTPException(404, "Task not found")
    if task.get("assigned_staff_id") not in (staff["id"], None):
        # None is allowed (unassigned pool) but any other staff owns it.
        raise HTTPException(403, "Task not assigned to you")
    # De-dupe: one open alert per (staff, task) every 5 min.
    cutoff = (_workforce_utcnow() - timedelta(minutes=5)).isoformat()
    recent = await db.office_alerts.find_one({
        "tenant_id": tid, "type": "route_deviation",
        "staff_id": staff["id"], "task_id": body.task_id,
        "created_at": {"$gte": cutoff},
    })
    if recent:
        return {"success": True, "deduped": True}
    alert = {
        "id": new_id(),
        "tenant_id": tid,
        "type": "route_deviation",
        "severity": "warning",
        "staff_id": staff["id"],
        "staff_name": staff.get("name"),
        "task_id": body.task_id,
        "customer_id": task.get("customer_id"),
        "customer_name": task.get("customer_name"),
        "sr_request_no": task.get("sr_request_no"),
        "latitude": body.latitude,
        "longitude": body.longitude,
        "distance_km": round(body.distance_km, 3),
        "trend_km": round(body.trend_km, 3),
        "message": f"{staff.get('name') or 'Field staff'} is moving away from "
                   f"{(task.get('customer_name') or 'the next stop')} "
                   f"(now ~{body.distance_km:.2f} km, +{body.trend_km:.2f} km).",
        "acknowledged": False,
        "created_at": now_iso(),
    }
    await db.office_alerts.insert_one(alert)
    await audit(tid, staff["id"], "route_deviation",
                 f"task={body.task_id} dist={body.distance_km:.2f}km "
                 f"trend=+{body.trend_km:.2f}km")
    return {"success": True, "alert_id": alert["id"]}


@router.get("/office-alerts")
async def list_office_alerts(only_open: bool = True,
                              staff: dict = Depends(get_current_staff)):
    """Small helper for ops dashboards. Kept under staff-app because
    field-staff GPS is the only source right now, but the endpoint itself
    is read-only and safe to expose to the office role too."""
    q = {"tenant_id": staff["tenant_id"]}
    if only_open:
        q["acknowledged"] = False
    rows = await db.office_alerts.find(q, {"_id": 0}) \
        .sort("created_at", -1).to_list(200)
    return rows


# Break duration cap (per shift). Configurable via env, default 60 min.
BREAK_CAP_MS = int(os.environ.get("STAFF_BREAK_CAP_MINUTES", "60")) * 60 * 1000


def _tally_break_ms(events: list, on_break_since: Optional[datetime] = None) -> int:
    """Sum of completed break windows in `events`. If `on_break_since` is
    provided, includes the currently-open break up to now."""
    from datetime import datetime as _dt
    total = 0
    cur = None
    for ev in events or []:
        try:
            ts = _dt.fromisoformat((ev.get("ts") or "").replace("Z", "+00:00"))
        except Exception:
            continue
        t = ev.get("type")
        if t == "break_start":
            cur = ts
        elif t == "break_end" and cur:
            total += int((ts - cur).total_seconds() * 1000)
            cur = None
    if on_break_since and cur:
        total += int((_workforce_utcnow() - cur).total_seconds() * 1000)
    return max(0, total)


@router.post("/staff-app/break")
async def take_break(staff: dict = Depends(get_current_staff)):
    s = await _workforce_active_session(staff["tenant_id"], staff["id"])
    if not s:
        raise HTTPException(400, "No active duty session")
    if s["status"] == "ON_BREAK":
        return {"success": True, "status": "ON_BREAK"}
    # Enforce total-break cap for THIS shift.
    used_ms = _tally_break_ms(s.get("events", []))
    if used_ms >= BREAK_CAP_MS:
        raise HTTPException(400, {
            "code": "break_cap_reached",
            "message": (
                f"You have already used your {BREAK_CAP_MS // 60000}-min break "
                "quota for this shift."
            ),
            "used_ms": used_ms, "cap_ms": BREAK_CAP_MS,
        })
    now_dt = _workforce_utcnow()
    now = now_dt.isoformat()
    events = s.get("events", []) + [{"ts": now, "type": "break_start"}]
    await db.staff_duty_sessions.update_one(
        {"id": s["id"]}, {"$set": {"status": "ON_BREAK", "events": events}}
    )
    await audit(staff["tenant_id"], staff["id"], "staff.duty.break", s["id"])
    return {
        "success": True, "status": "ON_BREAK",
        "break_used_ms": used_ms, "break_cap_ms": BREAK_CAP_MS,
    }


@router.post("/staff-app/resume")
async def resume(staff: dict = Depends(get_current_staff)):
    s = await _workforce_active_session(staff["tenant_id"], staff["id"])
    if not s:
        raise HTTPException(400, "No active duty session")
    if s["status"] not in ("ON_BREAK", "INACTIVE"):
        return {"success": True, "status": s["status"]}
    now = _workforce_utcnow().isoformat()
    ev_type = "break_end" if s["status"] == "ON_BREAK" else "activity"
    events = s.get("events", []) + [{"ts": now, "type": ev_type}]
    await db.staff_duty_sessions.update_one(
        {"id": s["id"]},
        {"$set": {"status": "ON_DUTY_ACTIVE", "events": events, "last_activity_ts": now}},
    )
    await audit(staff["tenant_id"], staff["id"], "staff.duty.resume", s["id"])
    return {"success": True, "status": "ON_DUTY_ACTIVE"}


@router.post("/staff-app/end-duty")
async def end_duty(body: EndDutyIn, staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    att = await db.attendance.find_one(
        {"tenant_id": tid, "staff_id": staff["id"], "date": today}, {"_id": 0}
    )
    if not att or not att.get("start_at"):
        raise HTTPException(400, "Duty not started")
    if att.get("end_at"):
        raise HTTPException(400, "Duty already ended")

    # Aggregate today's collections
    start_iso = f"{today}T00:00:00+00:00"
    bags = await db.qr_bags.count_documents(
        {"tenant_id": tid, "collected_by": staff["id"], "collected_at": {"$gte": start_iso}}
    )
    wt_rows = await db.qr_bags.aggregate([
        {"$match": {"tenant_id": tid, "collected_by": staff["id"],
                     "collected_at": {"$gte": start_iso}}},
        {"$group": {"_id": None, "kg": {"$sum": "$collected_weight_kg"}}},
    ]).to_list(1)
    total_kg = wt_rows[0]["kg"] if wt_rows else 0

    await db.attendance.update_one(
        {"id": att["id"], "tenant_id": tid},
        {"$set": {
            "end_at": now_iso(),
            "end_location": {"latitude": body.latitude, "longitude": body.longitude},
            "odometer_end": body.odometer_end,
            "bags_collected": bags,
            "total_kg": round(total_kg, 2),
            "notes": body.notes,
        }},
    )
    await db.field_staff.update_one(
        {"id": staff["id"], "tenant_id": tid},
        {"$set": {"status": "active"}},
    )
    await db.staff_tracking.update_one(
        {"tenant_id": tid, "staff_id": staff["id"]},
        {"$set": {"activity": "offline",
                  "latitude": body.latitude, "longitude": body.longitude,
                  "updated_at": now_iso()}},
    )
    # Close workforce duty session
    ws = await _workforce_active_session(tid, staff["id"])
    if ws:
        now_ws = _workforce_utcnow().isoformat()
        ws["events"] = ws.get("events", []) + [
            {"ts": now_ws, "type": "end_duty",
             "gps": {"latitude": body.latitude, "longitude": body.longitude}},
        ]
        ws["end_time"] = now_ws
        ws = await _workforce_recalc(ws)
        await db.staff_duty_sessions.update_one(
            {"id": ws["id"]},
            {"$set": {"end_time": now_ws, "status": "OFF_DUTY",
                       "events": ws["events"],
                       "break_ms": ws["break_ms"], "inactive_ms": ws["inactive_ms"],
                       "active_ms": ws["active_ms"], "total_ms": ws["total_ms"]}},
        )
    await audit(tid, staff["id"], "staff.duty.end",
                meta={"bags": bags, "kg": round(total_kg, 2)})
    return {"success": True, "bags": bags, "total_kg": round(total_kg, 2)}


# ---------------- Tasks ----------------

async def _resolve_waste_names(tid: str, ids):
    """Iter 74 — batch-resolve waste_type IDs → display names. Empty
    or missing IDs return []; unknown IDs are silently dropped so a
    stale customer record never breaks the whole card."""
    if not ids:
        return []
    rows = await db.waste_types.find(
        {"tenant_id": tid, "id": {"$in": list(ids)}},
        {"_id": 0, "id": 1, "waste_name": 1, "name": 1, "subcategory": 1},
    ).to_list(50)
    return [r.get("waste_name") or r.get("name") or r.get("subcategory")
             for r in rows if r.get("waste_name") or r.get("name") or r.get("subcategory")]


@router.get("/staff-app/tasks")
async def my_tasks(date: Optional[str] = None, staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    d = date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    # Iter 79 — staff sees three buckets in one list:
    #   1. Today's tasks (any status).
    #   2. Backlog: earlier-dated tasks still pending / in_progress
    #      (so a task assigned yesterday and never completed doesn't
    #      silently vanish when the calendar rolls).
    #   3. Upcoming: future-dated pending / in_progress tasks — this
    #      is what the customer sees on their /me dashboard, and it
    #      was previously missing here, so SCHEDULED SRs assigned for
    #      a future date never surfaced to the field staff.
    tasks = await db.tasks.find(
        {"tenant_id": tid, "assigned_staff_id": staff["id"],
         "$or": [
             {"date": d},
             {"date": {"$lt": d},
              "status": {"$in": ["pending", "in_progress", "skipped"]},
              "sr_deleted": {"$ne": True}, "sr_detached_at": None},
             {"date": {"$gt": d},
              "status": {"$in": ["pending", "in_progress", "skipped"]},
              "sr_deleted": {"$ne": True}, "sr_detached_at": None},
         ]},
        {"_id": 0},
    ).sort([("date", 1), ("sequence", 1), ("created_at", 1)]).to_list(500)
    # Pre-fetch all referenced SRs in one round-trip for enrichment
    sr_ids = [t.get("service_request_id") for t in tasks if t.get("service_request_id")]
    srs = {}
    if sr_ids:
        async for s in db.service_requests.find(
            {"id": {"$in": sr_ids}, "tenant_id": tid},
            {"_id": 0, "id": 1, "package_id": 1, "package_name": 1,
             "waste_category": 1, "service_category_type": 1,
             "priority": 1, "extra_charge_ids": 1, "description": 1,
             "estimated_weight_kg": 1, "request_no": 1,
             "status": 1, "scheduled_date": 1, "assigned_staff_id": 1},
        ):
            srs[s["id"]] = s
    # Iter 85 — defensive filter for backlog rows: if the SR that spawned
    # the task has since been moved to a terminal state (COMPLETED /
    # CANCELLED / REJECTED), or its `scheduled_date` was pushed to today
    # or later (reschedule), or it was reassigned to a different staff,
    # the task should NOT appear as backlog for this staff. The write-side
    # cascades already handle most of this, but this belt-and-braces filter
    # protects against legacy inconsistent rows.
    TERMINAL_SR = {"COMPLETED", "CANCELLED", "REJECTED", "DELETED"}
    def _keep(t):
        if not (t.get("date") and t["date"] < d):
            return True  # only filter backlog rows
        sr = srs.get(t.get("service_request_id"))
        if not sr:
            return True  # no SR link — nothing to cross-check against
        if sr.get("status") in TERMINAL_SR:
            return False
        if sr.get("scheduled_date") and sr["scheduled_date"] >= d:
            return False
        if sr.get("assigned_staff_id") and sr["assigned_staff_id"] != staff["id"]:
            return False
        return True
    tasks = [t for t in tasks if _keep(t)]

    # Iter 132 — same-day pending bag-delivery lookup. If this same staff
    # has an assigned or out_for_delivery challan for the SAME customer
    # on the SAME day as the collection task, surface it on the task so
    # the field staff sees a banner and can complete the delivery first.
    task_cust_ids = list({t.get("customer_id") for t in tasks if t.get("customer_id")})
    delivery_by_cid_date: dict = {}
    if task_cust_ids:
        async for ch in db.delivery_challans.find(
            {"tenant_id": tid, "assigned_staff_id": staff["id"],
              "customer_id": {"$in": task_cust_ids},
              "status": {"$in": ["assigned", "out_for_delivery"]}},
            # Iter 132 fix — inclusion-only projection. Mixing
            # delivery_pin:0 with inclusion keys made Mongo throw 31254.
            {"_id": 0, "id": 1, "challan_no": 1, "customer_id": 1,
              "delivery_date": 1, "bag_count": 1, "count": 1, "status": 1},
        ):
            key = (ch["customer_id"], (ch.get("delivery_date") or "")[:10])
            # Keep earliest by delivery_date (assigned before out_for_delivery
            # doesn't matter here — same staff, same customer, same day).
            if key not in delivery_by_cid_date:
                delivery_by_cid_date[key] = ch

    # Determine the "current" task — the first pending/in_progress task
    # WITHIN today (not backlog) so the route lock stays sane.
    next_active_id = None
    for t in tasks:
        if t.get("date") and t["date"] < d:
            continue  # skip backlog when picking the current active
        if t["status"] in ("pending", "in_progress"):
            next_active_id = t["id"]
            break
    for t in tasks:
        c = await db.customers.find_one(
            {"id": t.get("customer_id"), "tenant_id": tid},
            {"_id": 0, "name": 1, "phone": 1, "address": 1, "landmark": 1,
             "latitude": 1, "longitude": 1, "package_id": 1, "customer_code": 1,
             "primary_waste_types": 1},
        )
        t["customer"] = c
        # Iter 74 — resolve declared primary-waste IDs → names so the
        # field-staff task card can show a chip row for van planning.
        pw_ids = (c or {}).get("primary_waste_types") or []
        t["primary_waste_names"] = await _resolve_waste_names(tid, pw_ids)
        t["bags_count"] = await db.qr_bags.count_documents(
            {"tenant_id": tid, "task_id": t["id"],
             "status": {"$in": ["collected", "received", "processed"]}}
        )
        # Service-request enrichment for live billing
        sr = srs.get(t.get("service_request_id")) or {}
        t["sr_package_id"] = sr.get("package_id") or (c or {}).get("package_id")
        t["sr_package_name"] = sr.get("package_name")
        t["sr_waste_category"] = sr.get("waste_category")
        t["sr_service_category_type"] = sr.get("service_category_type")
        t["sr_priority"] = sr.get("priority") or t.get("priority")
        t["sr_extra_charge_ids"] = sr.get("extra_charge_ids") or []
        t["sr_description"] = sr.get("description")
        t["sr_request_no"] = sr.get("request_no")
        # Build Google Maps directions URL if we have GPS
        if (c or {}).get("latitude") and (c or {}).get("longitude") and not t.get("nav_url"):
            t["nav_url"] = (
                f"https://www.google.com/maps/dir/?api=1"
                f"&destination={c['latitude']},{c['longitude']}"
            )
        # Iter 132 — attach pending bag delivery info (same staff, same
        # customer, same date) so the task detail can show a banner and
        # deep-link to the delivery page.
        pbd = delivery_by_cid_date.get((t.get("customer_id"), t.get("date")))
        if pbd:
            t["pending_bag_delivery"] = {
                "id": pbd["id"],
                "challan_no": pbd.get("challan_no"),
                # Iter 132 fix — canonical challan field is `count`; keep
                # bag_count fallback for legacy rows.
                "bag_count": pbd.get("count") if pbd.get("count") is not None
                             else pbd.get("bag_count"),
                "delivery_date": pbd.get("delivery_date"),
                "status": pbd.get("status"),
            }
        else:
            t["pending_bag_delivery"] = None
        # Route-locking: only the next active task is unlocked.
        # Backlog tasks (from earlier days) are always unlocked so staff
        # can clear them in any order.
        if t["status"] in ("completed", "missed", "cancelled"):
            t["locked"] = False  # historic
        elif t["status"] == "skipped":
            t["locked"] = False  # Iter 185 — always tap-able so staff can reopen
        elif t.get("date") and t["date"] < d:
            t["locked"] = False  # backlog — always accessible
        elif next_active_id is None:
            t["locked"] = False
        else:
            t["locked"] = (t["id"] != next_active_id)
        t["is_current"] = (t["id"] == next_active_id)
        # Backlog flag — task's date is before today's requested date
        t["is_backlog"] = bool(t.get("date") and t["date"] < d)
    return tasks


@router.get("/staff-app/tasks/{tid_}")
async def task_detail(tid_: str, staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    t = await db.tasks.find_one(
        {"id": tid_, "tenant_id": tid, "assigned_staff_id": staff["id"]},
        {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    c = await db.customers.find_one(
        {"id": t.get("customer_id"), "tenant_id": tid}, {"_id": 0}
    )
    bags = await db.qr_bags.find(
        {"tenant_id": tid, "task_id": tid_,
         "status": {"$in": ["collected", "received", "processed"]}},
        {"_id": 0, "qr_code": 1, "collected_weight_kg": 1, "collected_at": 1,
         "manual_flag": 1, "status": 1},
    ).sort("collected_at", -1).to_list(100)
    # Iter 132 — same-day pending bag-delivery banner data.
    pending_bag_delivery = None
    if t.get("customer_id") and t.get("date"):
        ch = await db.delivery_challans.find_one(
            {"tenant_id": tid, "assigned_staff_id": staff["id"],
              "customer_id": t["customer_id"],
              "delivery_date": t["date"],
              "status": {"$in": ["assigned", "out_for_delivery"]}},
            {"_id": 0, "id": 1, "challan_no": 1, "bag_count": 1, "count": 1,
              "delivery_date": 1, "status": 1},
        )
        if ch:
            pending_bag_delivery = {
                "id": ch["id"], "challan_no": ch.get("challan_no"),
                "bag_count": ch.get("count") if ch.get("count") is not None
                             else ch.get("bag_count"),
                "delivery_date": ch.get("delivery_date"),
                "status": ch.get("status"),
            }
    return {"task": t, "customer": c, "bags": bags,
             "pending_bag_delivery": pending_bag_delivery}


@router.get("/staff-app/tasks/{tid_}/collection-context")
async def task_collection_context(tid_: str, staff: dict = Depends(get_current_staff)):
    """One-shot fetch of everything the collection screen needs so the staff
    can start work without any additional taps:
      · Customer profile (name, phone, address, GPS, HM ID, LSGD/ward)
      · Service request (frequency, special instructions, requested package)
      · Package + its `items` (waste categories with allowed_quantity + excess_rate)
      · Waste types belonging to those categories (for weight-entry rows)
      · Assigned QR bags still unused for this customer (drives QR-vs-manual mode)
      · Extra charges (tenant catalogue)
      · Any bags already collected on this task (idempotency guard)
    Server decides `use_qr_bags` = there is at least one un-used bag assigned
    to this customer OR to this task.
    """
    tid = staff["tenant_id"]
    t = await db.tasks.find_one(
        {"id": tid_, "tenant_id": tid, "assigned_staff_id": staff["id"]},
        {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")

    # Customer
    customer = await db.customers.find_one(
        {"id": t.get("customer_id"), "tenant_id": tid}, {"_id": 0},
    )
    # Service request
    sr = None
    if t.get("service_request_id"):
        sr = await db.service_requests.find_one(
            {"id": t["service_request_id"], "tenant_id": tid}, {"_id": 0},
        )
    # Package — prefer SR's package_id, fall back to customer's
    package_id = (sr or {}).get("package_id") or (customer or {}).get("package_id")
    package = None
    if package_id:
        package = await db.packages.find_one(
            {"id": package_id, "tenant_id": tid}, {"_id": 0},
        )

    # Compute the waste-type roster + category-level allowances. The package
    # `items[]` stores the allowance PER CATEGORY (not per waste_type_id).
    # So if the package's D-BMW slot allows 5 kg total, that 5 kg is shared
    # across every D-BMW waste_type (Baby Diapers, Adult Diapers, Sanitary
    # Pads, etc). Returning it per-waste-type would triple-count the
    # allowance in the UI.
    included_types: list[dict] = []
    category_allowances: list[dict] = []
    if package and package.get("items"):
        cat_meta: dict[str, dict] = {}
        for it in package["items"]:
            if it.get("kind") != "waste":
                continue
            cat = it.get("category")
            if cat and cat not in cat_meta:
                meta = {
                    "category": cat,
                    "package_name_label": it.get("name"),
                    "allowed_quantity_kg": float(it.get("allowed_quantity") or 0),
                    "excess_rate_per_kg": float(it.get("excess_rate") or 0),
                }
                cat_meta[cat] = meta
                category_allowances.append(meta)
        if cat_meta:
            async for w in db.waste_types.find(
                {"status": {"$ne": "inactive"}, "tenant_id": tid, "category": {"$in": list(cat_meta.keys())}},
                {"_id": 0, "id": 1, "category": 1, "subcategory": 1,
                 "waste_name": 1, "customer_rate": 1, "rate_per_kg": 1,
                 "transaction_type": 1},
            ):
                included_types.append({
                    "waste_type_id": w["id"],
                    "waste_name": w.get("waste_name"),
                    "category": w.get("category"),
                    "subcategory": w.get("subcategory"),
                    "customer_rate": float(w.get("customer_rate") or 0),
                    "rate_per_kg": float(w.get("rate_per_kg") or 0),
                    "transaction_type": w.get("transaction_type") or "CHARGE",
                })

    # Iter 193 fix — assigned_bags previously included "generated" and
    # "assigned" statuses. Those bags haven't been physically handed
    # to the customer yet (they're still with the field staff / on a
    # pending delivery challan). Showing them here made staff wrongly
    # believe the customer already had the bags, and hid the "Bag
    # delivery pending" banner. Restrict to `delivered` only.
    # `task_id` fallback stays so already-attached bags remain visible.
    assigned_bags = await db.qr_bags.find(
        {"tenant_id": tid,
         "$or": [
             {"customer_id": t.get("customer_id"), "status": "delivered"},
             {"task_id": tid_, "status": {"$in": ["delivered", "collected", "received", "processed"]}},
         ]},
        {"_id": 0, "id": 1, "qr_code": 1, "status": 1, "color": 1,
         "bag_type": 1, "waste_type_id": 1, "customer_id": 1, "prefix": 1},
    ).sort("qr_code", 1).to_list(200)

    # Already-collected bags on this task (for idempotency / summary hydration)
    collected_bags = await db.qr_bags.find(
        {"tenant_id": tid, "task_id": tid_,
         "status": {"$in": ["collected", "received", "processed"]}},
        {"_id": 0, "qr_code": 1, "status": 1, "collected_weight_kg": 1,
         "waste_type_id": 1, "color": 1, "bag_type": 1, "manual_flag": 1,
         "collected_at": 1},
    ).sort("collected_at", -1).to_list(200)

    # Extra charge catalogue
    extras = await db.extra_charges.find(
        {"tenant_id": tid, "status": {"$ne": "inactive"}}, {"_id": 0},
    ).sort("amount", 1).to_list(200)

    # Finance settings — draft-vs-issue toggle + non-QR override cats.
    fs = await db.finance_settings.find_one(
        {"tenant_id": tid},
        {"_id": 0, "invoice_verification_required": 1, "allow_non_qr_categories": 1},
    )
    allow_non_qr_cats = list((fs or {}).get("allow_non_qr_categories") or [])

    # Decide bag mode: QR if the customer has any unused assigned bags OR
    # the task already has collected QR bags (idempotent re-open).
    use_qr_bags = bool(assigned_bags) or bool(collected_bags)
    # Non-QR override: if any of the package's included categories is
    # allow-listed by the superadmin, expose non_qr_allowed=True so the UI
    # can offer a "collect non-QR" toggle (e.g., D-BMW / Biomedical).
    pkg_cats = [c["category"] for c in category_allowances]
    non_qr_categories = [c for c in pkg_cats if c in allow_non_qr_cats]
    non_qr_allowed = bool(non_qr_categories)

    # LSGD / ward names for the customer card
    lsgd_name = None; ward_name = None
    if customer and customer.get("lsgd_id"):
        lsgd = await db.lsgds.find_one({"id": customer["lsgd_id"]}, {"_id": 0, "name": 1})
        lsgd_name = (lsgd or {}).get("name")
    if customer and customer.get("ward_id"):
        w = await db.wards.find_one({"id": customer["ward_id"]}, {"_id": 0, "name": 1})
        ward_name = (w or {}).get("name")
    # Iter 187.1 — resolve primary_waste_names for the hero chip.
    pw_names: list[str] = []
    if customer and customer.get("primary_waste_types"):
        pw_names = await _resolve_waste_names(tid, customer["primary_waste_types"])

    # Iter 132 — same-day pending bag-delivery banner data.
    pending_bag_delivery = None
    if t.get("customer_id") and t.get("date"):
        ch = await db.delivery_challans.find_one(
            {"tenant_id": tid, "assigned_staff_id": staff["id"],
              "customer_id": t["customer_id"],
              "delivery_date": t["date"],
              "status": {"$in": ["assigned", "out_for_delivery"]}},
            {"_id": 0, "id": 1, "challan_no": 1, "bag_count": 1, "count": 1,
              "delivery_date": 1, "status": 1},
        )
        if ch:
            pending_bag_delivery = {
                "id": ch["id"], "challan_no": ch.get("challan_no"),
                "bag_count": ch.get("count") if ch.get("count") is not None
                             else ch.get("bag_count"),
                "delivery_date": ch.get("delivery_date"),
                "status": ch.get("status"),
            }

    return {
        "task": t,
        "customer": (customer or {}) | {
            "lsgd_name": lsgd_name, "ward_name": ward_name,
            "primary_waste_names": pw_names,
        }
                     if customer else None,
        "service_request": {
            "id": (sr or {}).get("id"),
            "request_no": (sr or {}).get("request_no"),
            "package_id": (sr or {}).get("package_id"),
            "package_name": (sr or {}).get("package_name"),
            "frequency": (sr or {}).get("frequency"),
            "special_instructions": (sr or {}).get("special_instructions")
                                      or (sr or {}).get("notes"),
            "scheduled_at": (sr or {}).get("scheduled_at"),
            "waste_types": (sr or {}).get("waste_types") or [],
            "extra_charge_ids": (sr or {}).get("extra_charge_ids") or [],
            "prepaid": await _sr_prepaid(sr),
        } if sr else None,
        "package": package,
        "included_types": included_types,
        "category_allowances": category_allowances,
        "assigned_bags": assigned_bags,
        "collected_bags": collected_bags,
        "extra_charges": extras,
        "use_qr_bags": use_qr_bags,
        "non_qr_allowed": non_qr_allowed,
        "non_qr_categories": non_qr_categories,
        "invoice_verification_required": bool(
            (fs or {}).get("invoice_verification_required", True)
        ),
        "pending_bag_delivery": pending_bag_delivery,
    }



@router.post("/staff-app/tasks/{tid_}/navigation-started")
async def mark_navigation_started(tid_: str, staff: dict = Depends(get_current_staff)):
    """Iter 204 · Called by the staff app when the collector taps Navigate.
    Stamps `navigation_started_at` so the customer's tracking page can
    switch from "field staff assigned" to "on the way · ETA X min"."""
    tid = staff["tenant_id"]
    t = await db.tasks.find_one(
        {"id": tid_, "tenant_id": tid, "assigned_staff_id": staff["id"]},
        {"_id": 0, "id": 1, "navigation_started_at": 1},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t.get("navigation_started_at"):
        return {"already": True,
                 "navigation_started_at": t["navigation_started_at"]}
    now = datetime.now(timezone.utc).isoformat()
    await db.tasks.update_one(
        {"id": tid_, "tenant_id": tid},
        {"$set": {"navigation_started_at": now,
                    "navigation_started_by": staff.get("name")}},
    )
    import wc_notify
    full = await db.tasks.find_one({"id": tid_, "tenant_id": tid}, {"_id": 0})
    asyncio.create_task(wc_notify.on_accepted(tid, full, staff))
    return {"ok": True, "navigation_started_at": now}


class ReachedIn(BaseModel):
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    override_reason: Optional[str] = Field(None, max_length=300)


@router.post("/staff-app/tasks/{tid_}/reached")
async def mark_reached(tid_: str, body: ReachedIn, staff: dict = Depends(get_current_staff)):
    """GPS-verified arrival at the customer's location (manual override needs a reason)."""
    import wc_notify
    from routing_service import haversine_km
    tid = staff["tenant_id"]
    t = await db.tasks.find_one({"id": tid_, "tenant_id": tid, "assigned_staff_id": staff["id"]}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Task not found")
    if t["status"] not in ("pending", "in_progress"):
        raise HTTPException(400, f"Cannot mark arrival for a '{t['status']}' task")
    if t.get("reached_at"):
        return {"already": True, "reached_at": t["reached_at"], "distance_m": t.get("reached_distance_m")}
    cfg = await wc_notify.get_config(tid)
    dist = None
    if body.latitude is not None and body.longitude is not None and t.get("latitude") is not None:
        dist = round(haversine_km(body.latitude, body.longitude, t["latitude"], t["longitude"]) * 1000)
    override = (body.override_reason or "").strip()
    if (dist is None or dist > cfg["reach_radius_m"]) and not override:
        msg = "GPS not available" if dist is None else f"You are {dist} m away (limit {cfg['reach_radius_m']} m)"
        raise HTTPException(409, f"GPS_FAR: {msg}. Move closer or give a reason to confirm manually.")
    now = now_iso()
    await db.tasks.update_one({"id": tid_}, {"$set": {
        "reached_at": now, "reached_lat": body.latitude, "reached_lng": body.longitude, "reached_distance_m": dist,
        "reached_override": override or None, "navigation_started_at": t.get("navigation_started_at") or now, "updated_at": now}})
    await audit(tid, staff["id"], "staff.task.reached" + (".override" if override else ""), tid_,
                meta={"distance_m": dist, "reason": override or None})
    asyncio.create_task(wc_notify.on_reached(tid, t, staff))
    return {"ok": True, "reached_at": now, "distance_m": dist, "verified": not override}


@router.post("/staff-app/tasks/{tid_}/start")
async def start_task(tid_: str, staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    # Enforce: no check-in → no task
    ws = await _workforce_active_session(tid, staff["id"])
    if not ws or ws.get("status") in ("OFF_DUTY", None):
        raise HTTPException(403, "You must start duty before working on tasks.")
    if ws.get("status") == "ON_BREAK":
        raise HTTPException(403, "You are on break. Tap Resume to continue.")
    t = await db.tasks.find_one(
        {"id": tid_, "tenant_id": tid, "assigned_staff_id": staff["id"]},
        {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t["status"] != "pending":
        raise HTTPException(400, f"Cannot start task in '{t['status']}'")
    # Route-locking: must complete previous open task first (sequence-based)
    today = t.get("date") or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if t.get("sequence") is not None:
        blocker = await db.tasks.find_one(
            {"tenant_id": tid, "assigned_staff_id": staff["id"], "date": today,
             "id": {"$ne": tid_},
             "status": {"$in": ["pending", "in_progress"]},
             "sequence": {"$lt": t.get("sequence")}},
            {"_id": 0, "id": 1, "sequence": 1, "customer_name": 1},
            sort=[("sequence", 1)],
        )
    else:
        blocker = await db.tasks.find_one(
            {"tenant_id": tid, "assigned_staff_id": staff["id"], "date": today,
             "id": {"$ne": tid_},
             "status": {"$in": ["pending", "in_progress"]},
             "created_at": {"$lt": t.get("created_at") or now_iso()}},
            {"_id": 0, "id": 1, "customer_name": 1},
            sort=[("created_at", 1)],
        )
    if blocker:
        raise HTTPException(
            423,
            f"Locked. Complete the earlier task for '{blocker.get('customer_name') or 'previous customer'}' first.",
        )
    await db.tasks.update_one(
        {"id": tid_, "tenant_id": tid},
        {"$set": {"status": "in_progress", "start_time": now_iso(),
                  "started_at": now_iso(),
                  "started_by_staff_id": staff["id"],
                  "started_by_staff_name": staff.get("name"),
                  "updated_at": now_iso()}},
    )
    await db.task_logs.insert_one({
        "id": new_id(), "tenant_id": tid, "task_id": tid_,
        "status": "in_progress", "note": "staff started",
        "user_id": staff["id"], "timestamp": now_iso(),
    })
    import wc_notify
    asyncio.create_task(wc_notify.on_started(tid, t))
    return {"success": True}


# ---------------- Customer notification ----------------
@router.post("/staff-app/tasks/{tid_}/notify-whatsapp")
async def notify_customer_whatsapp(tid_: str, staff: dict = Depends(get_current_staff)):
    """Build a wa.me URL for the assigned customer using the spec template.
    Returns: {url, message, phone}. Frontend opens the URL in a new tab."""
    tid = staff["tenant_id"]
    t = await db.tasks.find_one(
        {"id": tid_, "tenant_id": tid, "assigned_staff_id": staff["id"]},
        {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    c = await db.customers.find_one(
        {"id": t.get("customer_id"), "tenant_id": tid},
        {"_id": 0, "phone": 1, "name": 1},
    )
    if not c or not c.get("phone"):
        raise HTTPException(400, "Customer phone not on file")
    msg = (
        "Dear Customer,\n\n"
        "I am your assigned collection staff.\n"
        "I have started your collection job and will reach your location shortly.\n\n"
        "– Rescigo Health"
    )
    # Strip non-digits and prepend country code if missing
    digits = "".join(ch for ch in str(c["phone"]) if ch.isdigit())
    if len(digits) == 10:
        digits = "91" + digits
    url = f"https://wa.me/{digits}?text={urllib.parse.quote(msg)}"
    await audit(tid, staff["id"], "staff.task.whatsapp_notify", tid_)
    return {"url": url, "message": msg, "phone": c["phone"]}


# ---------------- Lookups for live billing ----------------
@router.get("/staff-app/lookups")
async def staff_lookups(staff: dict = Depends(get_current_staff)):
    """One-shot fetch for dropdowns the staff app needs: packages, waste
    categories+types, and extra charges (filtered to NOT priority-mapped, since
    those are handled separately by the request itself)."""
    tid = staff["tenant_id"]
    pkgs = await db.packages.find(
        {"tenant_id": tid, "status": {"$ne": "inactive"}},
        {"_id": 0},
    ).sort("price", 1).to_list(500)
    wts = await db.waste_types.find(
        {"status": {"$ne": "inactive"}, "tenant_id": tid},
        {"_id": 0, "id": 1, "category": 1, "subcategory": 1,
         "waste_name": 1, "name": 1, "rate_per_kg": 1, "customer_rate": 1},
    ).to_list(2000)
    cat_map: dict = {}
    for r in wts:
        cat = (r.get("category") or "Other").strip() or "Other"
        cat_map.setdefault(cat, []).append({
            "id": r["id"],
            "name": r.get("waste_name") or r.get("name") or r.get("subcategory") or cat,
            "rate_per_kg": float(r.get("customer_rate") or r.get("rate_per_kg") or 0),
        })
    waste_categories = [{"category": k, "types": v} for k, v in sorted(cat_map.items())]
    extras = await db.extra_charges.find(
        {"tenant_id": tid, "$or": [{"priority": None},
                                     {"priority": {"$exists": False}}]},
        {"_id": 0},
    ).sort("amount", 1).to_list(200)
    return {"packages": pkgs, "waste_categories": waste_categories,
             "extra_charges": extras}


@router.get("/staff-app/qr/{code}")
async def staff_qr_resolve(code: str, task_id: Optional[str] = None,
                            staff: dict = Depends(get_current_staff)):
    """Resolve a QR code → returns customer + waste category + status. If
    `task_id` is provided, validates that the QR is allowed for that task's
    customer (or unassigned). Used by the staff scan/manual entry flow."""
    tid = staff["tenant_id"]
    qr = await db.qr_bags.find_one(
        {"qr_code": code.upper().strip(), "tenant_id": tid}, {"_id": 0},
    )
    if not qr:
        raise HTTPException(404, f"QR {code} not found")
    if qr.get("status") in ("collected", "received", "processed"):
        raise HTTPException(400, f"QR already {qr['status']}")
    if task_id:
        t = await db.tasks.find_one(
            {"id": task_id, "tenant_id": tid, "assigned_staff_id": staff["id"]},
            {"_id": 0, "customer_id": 1},
        )
        if not t:
            raise HTTPException(404, "Task not found")
        if qr.get("customer_id") and qr["customer_id"] != t.get("customer_id"):
            raise HTTPException(400, "QR is assigned to a different customer")
    # Hydrate waste category if waste_type_id is on the bag
    waste_category = None
    waste_name = None
    if qr.get("waste_type_id"):
        wt = await db.waste_types.find_one(
            {"id": qr["waste_type_id"], "tenant_id": tid},
            {"_id": 0, "category": 1, "waste_name": 1, "name": 1},
        )
        if wt:
            waste_category = wt.get("category")
            waste_name = wt.get("waste_name") or wt.get("name")
    # Hydrate assigned customer + package snapshot (for the scan-preview card)
    assigned_customer = None
    assigned_package = None
    if qr.get("customer_id"):
        cu = await db.customers.find_one(
            {"id": qr["customer_id"], "tenant_id": tid},
            {"_id": 0, "id": 1, "name": 1, "phone": 1, "package_id": 1},
        )
        if cu:
            assigned_customer = {"id": cu["id"], "name": cu.get("name"),
                                   "phone": cu.get("phone")}
            # First try customer.package_id. If it's orphan (package deleted),
            # fall back to the task's SR package_id when a task_id is present.
            if cu.get("package_id"):
                pk = await db.packages.find_one(
                    {"id": cu["package_id"], "tenant_id": tid},
                    {"_id": 0, "id": 1, "name": 1, "price": 1},
                )
                if pk:
                    assigned_package = pk
            if not assigned_package and task_id:
                t = await db.tasks.find_one(
                    {"id": task_id, "tenant_id": tid},
                    {"_id": 0, "service_request_id": 1},
                )
                if t and t.get("service_request_id"):
                    sr = await db.service_requests.find_one(
                        {"id": t["service_request_id"], "tenant_id": tid},
                        {"_id": 0, "package_id": 1},
                    )
                    if sr and sr.get("package_id"):
                        pk = await db.packages.find_one(
                            {"id": sr["package_id"], "tenant_id": tid},
                            {"_id": 0, "id": 1, "name": 1, "price": 1},
                        )
                        if pk:
                            assigned_package = pk
    return {
        "qr_code": qr["qr_code"],
        "status": qr.get("status"),
        "customer_id": qr.get("customer_id"),
        "customer": assigned_customer,
        "package": assigned_package,
        "waste_type_id": qr.get("waste_type_id"),
        "waste_category": waste_category,
        "waste_name": waste_name,
        "prefix": qr.get("prefix"),
        "color": qr.get("color"),
        "bag_type": qr.get("bag_type"),
    }


# ---------------- Draft invoice + task complete ----------------
class StaffWasteEntry(BaseModel):
    waste_type_id: str
    quantity_kg: float = Field(ge=0)
    qr_code: Optional[str] = None  # QR bag, if scanned/typed
    manual: bool = False  # true when typed (no QR)
    category: Optional[str] = None  # informational, populated from waste type


class StaffPackageBlock(BaseModel):
    package_id: str
    waste_category: Optional[str] = None
    waste_lines: List[StaffWasteEntry] = Field(default_factory=list)


class StaffDraftInvoiceIn(BaseModel):
    bag_type: Literal["qr", "non_qr", "mixed"] = "qr"
    primary: StaffPackageBlock  # main package (from the SR)
    cross_sells: List[StaffPackageBlock] = Field(default_factory=list)
    extra_charge_ids: List[str] = Field(default_factory=list)
    notes: Optional[str] = None
    distance_km: float = 0
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    gps_accuracy: Optional[float] = None
    gps_address: Optional[str] = None


@router.post("/staff-app/tasks/{tid_}/draft-invoice")
async def staff_draft_invoice(
    tid_: str,
    body: StaffDraftInvoiceIn,
    staff: dict = Depends(get_current_staff),
):
    """Generate a DRAFT invoice from the field, push it to admin pending list,
    and complete the task in one transaction. Mirrors `_calc_items` from
    finance_routes (imported lazily to avoid circular)."""
    from finance_routes import (
        ManualInvoiceIn, WasteItem, _calc_items, _next_invoice_no, _aggregate_gst,
        _get_settings, _public_base_url, _build_ebill_url,
    )

    tid = staff["tenant_id"]
    # Enforce duty + route-lock
    ws = await _workforce_active_session(tid, staff["id"])
    if not ws or ws.get("status") in ("OFF_DUTY", None):
        raise HTTPException(403, "You must start duty before completing tasks.")
    if ws.get("status") == "ON_BREAK":
        raise HTTPException(403, "You are on break. Tap Resume to continue.")
    t = await db.tasks.find_one(
        {"id": tid_, "tenant_id": tid, "assigned_staff_id": staff["id"]},
        {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t["status"] not in ("pending", "in_progress"):
        raise HTTPException(400, f"Cannot complete task in '{t['status']}'")

    # Validate package exists for primary block
    pkg = await db.packages.find_one(
        {"id": body.primary.package_id, "tenant_id": tid}, {"_id": 0}
    )
    if not pkg:
        raise HTTPException(400, f"Invalid package {body.primary.package_id}")

    # Iter 54 — Two-pass to keep bag mutations atomic w.r.t. downstream
    # validation. Previously we flipped bags to `collected` and wrote the
    # chain-of-custody rows inline while walking the blocks; if the
    # customer lookup or `_calc_items` below raised, bags were stranded
    # in `collected` with no invoice and the "already collected" guard
    # made re-scanning impossible. Now Pass 1 only validates + collects
    # what we intend to write; Pass 2 persists after all validation
    # succeeds (mirrors `/pos/scan-bag` and `/pos/submit-draft-invoice`).

    # ── Pass 1: validate everything, gather planned writes ──
    started_at = now_iso()
    bag_codes_used: List[str] = []
    waste_lines_for_calc: List[WasteItem] = []
    planned_bag_updates: List[dict] = []
    planned_custody_rows: List[dict] = []
    planned_alerts: List[dict] = []

    for blk in [body.primary] + list(body.cross_sells):
        for wl in blk.waste_lines:
            qty = float(wl.quantity_kg or 0)
            if qty <= 0:
                continue
            waste_lines_for_calc.append(WasteItem(
                waste_type_id=wl.waste_type_id,
                quantity_kg=qty,
            ))
            if wl.qr_code:
                code = wl.qr_code.upper().strip()
                qr = await db.qr_bags.find_one(
                    {"qr_code": code, "tenant_id": tid}, {"_id": 0}
                )
                if not qr:
                    raise HTTPException(404, f"QR {code} not found")
                if qr.get("status") in ("collected", "received", "processed"):
                    # Iter 170 · idempotent no-op if the bag was already
                    # collected on THIS task (e.g. via the bulk-collect
                    # panel). Only reject if it belongs to another task.
                    if qr.get("task_id") == tid_:
                        # Skip the "collect" write, but keep the waste-line
                        # in the billing calc using the recorded weight.
                        prev_kg = float(qr.get("collected_weight_kg") or qty)
                        if prev_kg != qty:
                            # Refresh the recorded weight to what the invoice
                            # is now billing (staff may have adjusted).
                            planned_bag_updates.append({
                                "code": code,
                                "upd": {"collected_weight_kg": qty,
                                         "weight_kg": qty,
                                         "updated_at": started_at},
                            })
                        bag_codes_used.append(code)
                        continue
                    raise HTTPException(400, f"QR {code} already {qr['status']}")
                if qr.get("customer_id") and qr["customer_id"] != t.get("customer_id"):
                    raise HTTPException(400, f"QR {code} is assigned to a different customer")
                # Auto-correct waste_type_id from the QR if it was stamped at
                # bag generation time (prevents staff from miscategorising).
                if qr.get("waste_type_id") and qr["waste_type_id"] != wl.waste_type_id:
                    wl.waste_type_id = qr["waste_type_id"]
                    if waste_lines_for_calc and waste_lines_for_calc[-1].quantity_kg == qty:
                        waste_lines_for_calc[-1] = WasteItem(
                            waste_type_id=qr["waste_type_id"], quantity_kg=qty,
                        )
                bag_upd = {
                    "status": "collected",
                    "collected_at": started_at,
                    "collected_by": staff["id"],
                    "collected_weight_kg": qty,
                    "weight_kg": qty,
                    "task_id": tid_,
                    "customer_id": qr.get("customer_id") or t.get("customer_id"),
                    "waste_type_id": wl.waste_type_id,
                    "manual_flag": bool(wl.manual),
                    "updated_at": started_at,
                }
                if body.latitude is not None and body.longitude is not None:
                    bag_upd["collected_latitude"] = body.latitude
                    bag_upd["collected_longitude"] = body.longitude
                planned_bag_updates.append({"code": code, "upd": bag_upd})
                planned_custody_rows.append({
                    "id": new_id(), "tenant_id": tid,
                    "qr_code": code, "qr_id": qr["id"],
                    "event": "collected",
                    "actor_type": "field_staff",
                    "actor_id": staff["id"], "actor_name": staff.get("name"),
                    "customer_id": qr.get("customer_id") or t.get("customer_id"),
                    "task_id": tid_,
                    "weight_kg": qty,
                    "waste_type_id": wl.waste_type_id,
                    "manual": bool(wl.manual),
                    "gps": ({"latitude": body.latitude, "longitude": body.longitude,
                               "address": getattr(body, "gps_address", None)}
                              if body.latitude is not None else None),
                    "source": "task_draft_invoice",
                    "timestamp": started_at,
                })
                bag_codes_used.append(code)
                if wl.manual:
                    planned_alerts.append({
                        "id": new_id(), "tenant_id": tid,
                        "type": "qr.manual_entry", "severity": "low",
                        "target_id": qr["id"],
                        "message": f"Manual entry on QR {code} by {staff['name']}",
                        "status": "open", "created_at": started_at,
                    })

    # Build the calc body. We compute against the PRIMARY package; cross-sell
    # waste lines are charged at customer_rate (no package-allowance benefits).
    customer = await db.customers.find_one(
        {"id": t.get("customer_id"), "tenant_id": tid}, {"_id": 0},
    )
    if not customer:
        raise HTTPException(400, "Customer not found")
    customer_snapshot = {
        "id": customer["id"], "name": customer["name"],
        "phone": customer.get("phone", ""), "address": customer.get("address", ""),
    }

    # Run calc for primary package + ITS waste_lines first
    primary_waste_for_calc: List[WasteItem] = []
    for wl in body.primary.waste_lines:
        if float(wl.quantity_kg or 0) > 0:
            primary_waste_for_calc.append(WasteItem(
                waste_type_id=wl.waste_type_id,
                quantity_kg=float(wl.quantity_kg),
            ))
    from invoice_prepaid import merge_booked_extras, sr_prepaid_info
    _sr_b = await db.service_requests.find_one(
        {"id": t.get("service_request_id"), "tenant_id": tid},
        {"_id": 0, "extra_charge_ids": 1},
    ) if t.get("service_request_id") else None
    booked_extra_ids = (_sr_b or {}).get("extra_charge_ids") or []
    extra_ids = merge_booked_extras(body.extra_charge_ids, booked_extra_ids)
    primary_body = ManualInvoiceIn(
        customer_id=t.get("customer_id"),
        package_id=body.primary.package_id,
        waste_lines=primary_waste_for_calc,
        product_lines=[],
        extra_charge_ids=extra_ids,
        distance_km=float(body.distance_km or 0),
    )
    calc = await _calc_items(tid, primary_body)
    items = list(calc["items"])
    subtotal = float(calc["subtotal"])
    inclusive_total = float(calc.get("inclusive_total", 0.0))

    # Append cross-sell blocks. Each block runs through _calc_items (without
    # extra_charges/distance which were already booked on primary) and we
    # append its items + subtotal.
    for blk in body.cross_sells:
        blk_waste_for_calc: List[WasteItem] = []
        for wl in blk.waste_lines:
            if float(wl.quantity_kg or 0) > 0:
                blk_waste_for_calc.append(WasteItem(
                    waste_type_id=wl.waste_type_id,
                    quantity_kg=float(wl.quantity_kg),
                ))
        if not blk_waste_for_calc and not blk.package_id:
            continue
        blk_body = ManualInvoiceIn(
            customer_id=t.get("customer_id"),
            package_id=blk.package_id,
            waste_lines=blk_waste_for_calc,
            product_lines=[],
            extra_charge_ids=[],
            distance_km=0,
        )
        sub = await _calc_items(tid, blk_body)
        # Tag a section header item for clarity
        items.append({
            "label": f"— Cross-sell: {blk.waste_category or 'Add-on category'} —",
            "qty": "", "rate": 0, "amount": 0, "section_header": True,
        })
        items.extend(sub["items"])
        subtotal += float(sub["subtotal"])
        inclusive_total += float(sub.get("inclusive_total", 0.0))

    settings = await _get_settings(tid)
    gst_rate = float(settings["gst_rate"])
    _agg = _aggregate_gst(items, gst_rate)  # per-line GST, same as office/manual invoices
    gst_amount = _agg["gst_amount"]
    total = _agg["total"]

    # Tenant-wide toggle (iter 39): if verification is OFF the staff-created
    # invoice is issued immediately (skips the office review queue).
    verify_required = bool(settings.get("invoice_verification_required", True))
    initial_status = "draft" if verify_required else "issued"
    initial_payment = "draft" if verify_required else "unpaid"

    invoice_no = await _next_invoice_no(tid, settings["invoice_prefix"])
    invoice = {
        "id": new_id(),
        "tenant_id": tid,
        "invoice_no": invoice_no,
        "customer": customer_snapshot,
        "customer_id": t.get("customer_id"),
        "package_id": body.primary.package_id,
        "items": items,
        "subtotal": round(subtotal, 2),
        "gst_rate": gst_rate,
        "gst_amount": gst_amount,
        "gst_added": _agg["gst_added"],
        "gst_embedded": _agg["gst_embedded"],
        "gst_breakdown": _agg["breakdown"],
        "total": total,
        "payment_status": initial_payment,  # iter 39: driven by tenant toggle
        "status": initial_status,
        "manual_flag": False,
        "source": "staff_field",
        "created_by": staff["id"],
        "created_by_id": staff["id"],
        "created_by_name": staff.get("name"),
        "created_by_role": "field_staff",
        "created_by_phone": staff.get("phone"),
        "task_id": tid_,
        "service_request_id": t.get("service_request_id"),
        "service_request_no": t.get("service_request_no"),
        "field_staff_id": staff["id"],
        "field_staff_name": staff.get("name"),
        "field_started_at": t.get("started_at") or started_at,
        "field_completed_at": started_at,
        "field_gps": ({"latitude": body.latitude, "longitude": body.longitude,
                        "accuracy": body.gps_accuracy,
                        "address": body.gps_address,
                        "captured_at": started_at}
                       if body.latitude is not None else None),
        "field_bag_codes": bag_codes_used,
        "field_bag_type": body.bag_type,
        "field_notes": body.notes,
        "extra_charge_ids": extra_ids,
        "sr_booked_extra_charge_ids": booked_extra_ids,
        "sr_prepaid_amount": ((await sr_prepaid_info(tid, t.get("service_request_id"))) or {}).get("amount"),
        "created_at": now_iso(),
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    }
    base_url = ""  # noqa: F841 — admin will finalize ebill on approve
    invoice["ebill_url"] = ""  # admin will finalize ebill on approve
    # When verification is OFF, finalize the ebill URL right now.
    if not verify_required:
        try:
            from public_urls import production_base_url
            base = await production_base_url(tid)
            invoice["ebill_url"] = _build_ebill_url(base, invoice_no)
        except Exception:
            pass
    await db.invoices.insert_one(invoice)
    from whatsapp_core import on_invoice_created
    on_invoice_created(invoice["id"])

    # ── Pass 2: commit the QR-bag mutations only after calc + invoice
    # persistence succeeded. If any of the validation steps above raised,
    # bags stay in their pre-scan status (`generated`) and the field
    # staff can retry cleanly.
    for pb in planned_bag_updates:
        await db.qr_bags.update_one(
            {"qr_code": pb["code"], "tenant_id": tid}, {"$set": pb["upd"]}
        )
    if planned_custody_rows:
        await db.qr_chain_of_custody.insert_many(planned_custody_rows)
    if planned_alerts:
        await db.alerts.insert_many(planned_alerts)

    # Mark task completed & link invoice
    await db.tasks.update_one(
        {"id": tid_, "tenant_id": tid},
        {"$set": {
            "status": "completed",
            "end_time": now_iso(),
            "completed_at": now_iso(),
            "completed_by_staff_id": staff["id"],
            "draft_invoice_id": invoice["id"],
            "draft_invoice_no": invoice_no,
            "field_total": total,
            "field_subtotal": invoice["subtotal"],
            "field_bag_count": len(bag_codes_used),
            "field_gps": invoice.get("field_gps"),
            "updated_at": now_iso(),
        }},
    )
    await db.task_logs.insert_one({
        "id": new_id(), "tenant_id": tid, "task_id": tid_,
        "status": "completed", "note": f"draft invoice {invoice_no} generated",
        "user_id": staff["id"], "timestamp": now_iso(),
    })
    # Back-link on the SR (so the admin Pending Invoices view can flag it)
    auto_next_id = None
    if t.get("service_request_id"):
        await db.service_requests.update_one(
            {"id": t["service_request_id"], "tenant_id": tid},
            {"$set": {
                "status": "COMPLETED",
                "completed_at": now_iso(),
                "draft_invoice_id": invoice["id"],
                "draft_invoice_no": invoice_no,
                "field_completed_by_staff_id": staff["id"],
                "field_completed_by_staff_name": staff.get("name"),
            }},
        )
        # Iter 75 — auto-schedule the next SR if customer opted in.
        # Fetch the just-completed SR fresh so the helper has the
        # canonical doc (customer_id, package_id, dates).
        try:
            sr_doc = await db.service_requests.find_one(
                {"id": t["service_request_id"], "tenant_id": tid}, {"_id": 0},
            )
            if sr_doc:
                from service_requests_routes import _auto_schedule_next_sr
                auto_next_id = await _auto_schedule_next_sr(sr_doc, actor=staff)
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning("auto_schedule from staff task failed: %s", e)
    await audit(
        tid, staff["id"], "staff.task.complete_with_invoice", tid_,
        meta={"invoice_no": invoice_no, "total": total,
              "bags": len(bag_codes_used), "extras": len(extra_ids),
              "cross_sells": len(body.cross_sells)},
    )
    invoice.pop("_id", None)
    return {
        "success": True,
        "invoice_id": invoice["id"],
        "invoice_no": invoice_no,
        "status": initial_status,
        "total": total,
        "subtotal": invoice["subtotal"],
        "gst_amount": gst_amount,
        "items": items,
        "bag_codes": bag_codes_used,
        "auto_scheduled_next_id": auto_next_id,
    }


@router.post("/staff-app/tasks/{tid_}/collect")
async def collect_bag(tid_: str, body: CollectIn, staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    # Enforce: no check-in → no task collection
    ws = await _workforce_active_session(tid, staff["id"])
    if not ws or ws.get("status") in ("OFF_DUTY", None):
        raise HTTPException(403, "You must start duty before collecting bags.")
    if ws.get("status") == "ON_BREAK":
        raise HTTPException(403, "You are on break. Tap Resume to continue.")
    t = await db.tasks.find_one(
        {"id": tid_, "tenant_id": tid, "assigned_staff_id": staff["id"]},
        {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t["status"] not in ("pending", "in_progress"):
        raise HTTPException(400, f"Task is {t['status']}; cannot collect")
    # auto-start if pending
    if t["status"] == "pending":
        await db.tasks.update_one(
            {"id": tid_, "tenant_id": tid},
            {"$set": {"status": "in_progress", "start_time": now_iso(),
                      "updated_at": now_iso()}},
        )

    qr = await db.qr_bags.find_one(
        {"qr_code": body.qr_code, "tenant_id": tid}, {"_id": 0}
    )
    if not qr:
        raise HTTPException(404, f"QR {body.qr_code} not found")
    order = {s: i for i, s in enumerate(LIFECYCLE)}
    # Iter 171 — real bags reach a `delivered` state (challan hand-off)
    # which is not part of LIFECYCLE. Guard with .get() and treat any
    # pre-collected non-terminal state as "ready to collect".
    if order.get(qr.get("status") or "generated", -1) >= order["collected"]:
        raise HTTPException(400, f"QR already in '{qr['status']}'")

    # If QR is assigned to another customer, reject
    if qr.get("customer_id") and t.get("customer_id") and \
       qr["customer_id"] != t["customer_id"]:
        raise HTTPException(400, "QR assigned to a different customer")

    update = {
        "status": "collected",
        "collected_at": now_iso(),
        "collected_by": staff["id"],
        "collected_weight_kg": body.weight_kg,
        "task_id": tid_,
        "customer_id": qr.get("customer_id") or t.get("customer_id"),
        "updated_at": now_iso(),
    }
    if body.manual:
        update["manual_flag"] = True
        await db.alerts.insert_one({
            "id": new_id(), "tenant_id": tid,
            "type": "qr.manual_entry", "severity": "low",
            "target_id": qr["id"],
            "message": f"Manual entry on QR {body.qr_code} by {staff['name']}",
            "status": "open", "created_at": now_iso(),
        })
    if body.latitude is not None and body.longitude is not None:
        update["collected_latitude"] = body.latitude
        update["collected_longitude"] = body.longitude
        await db.staff_tracking.update_one(
            {"tenant_id": tid, "staff_id": staff["id"]},
            {"$set": {"latitude": body.latitude, "longitude": body.longitude,
                      "activity": "active", "updated_at": now_iso()}},
            upsert=True,
        )

    await db.qr_bags.update_one(
        {"qr_code": body.qr_code, "tenant_id": tid},
        {"$set": update},
    )

    # Compute CO2
    if qr.get("waste_type_id"):
        wt = await db.waste_types.find_one(
            {"id": qr["waste_type_id"], "tenant_id": tid}, {"_id": 0}
        )
        if wt:
            co2 = round(body.weight_kg * float(wt.get("co2_factor", 0)), 3)
            await db.qr_bags.update_one(
                {"qr_code": body.qr_code, "tenant_id": tid},
                {"$set": {"co2_kg": co2, "weight_kg": body.weight_kg}},
            )
    else:
        await db.qr_bags.update_one(
            {"qr_code": body.qr_code, "tenant_id": tid},
            {"$set": {"weight_kg": body.weight_kg}},
        )

    await audit(tid, staff["id"], "staff.qr.collect", body.qr_code,
                meta={"weight_kg": body.weight_kg, "manual": body.manual})
    updated = await db.qr_bags.find_one(
        {"qr_code": body.qr_code, "tenant_id": tid}, {"_id": 0}
    )
    return {"success": True, "bag": updated}


# Iter 170 · Customer bag ledger for the multi-select Start-Job screen.
# Iter 194 · Restricted to status='delivered' — bags in 'assigned' or
# 'out_for_delivery' are still with the field staff and shouldn't be
# collected as if they were at the customer. Returns every bag
# physically at the customer plus a summary of totals + already-
# collected counts.
@router.get("/staff-app/tasks/{tid_}/customer-bags")
async def customer_bags(tid_: str, staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    t = await db.tasks.find_one(
        {"id": tid_, "tenant_id": tid, "assigned_staff_id": staff["id"]},
        {"_id": 0, "customer_id": 1},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    cust_id = t.get("customer_id")
    if not cust_id:
        return {"customer_id": None, "in_house": [], "totals": {
            "total_at_customer": 0, "assigned": 0, "delivered": 0,
            "collected_ever": 0, "collected_today": 0,
        }}
    # In-house = only status=delivered (Iter 193 fix). Bags in status
    # "assigned" are still with the staff / on an open challan and are
    # NOT yet at the customer.
    in_house = await db.qr_bags.find(
        {"tenant_id": tid, "customer_id": cust_id, "status": "delivered"},
        {"_id": 0, "id": 1, "qr_code": 1, "seq": 1, "status": 1,
         "color": 1, "waste_category": 1, "waste_type_id": 1,
         "waste_name": 1, "weight_kg": 1,
         "assigned_at": 1, "delivered_at": 1,
         "batch_id": 1, "assigned_challan_no": 1},
    ).sort("seq", 1).to_list(500)
    collected_ever = await db.qr_bags.count_documents(
        {"tenant_id": tid, "customer_id": cust_id,
         "status": {"$in": ["collected", "received", "processed"]}},
    )
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    collected_today = await db.qr_bags.count_documents(
        {"tenant_id": tid, "customer_id": cust_id,
         "status": {"$in": ["collected", "received", "processed"]},
         "collected_at": {"$gte": f"{today}T00:00:00+00:00"}},
    )
    return {
        "customer_id": cust_id,
        "in_house": in_house,
        "totals": {
            "total_at_customer": len(in_house),
            # Iter 193 fix — `in_house` is now delivered-only, so
            # `assigned` here is always 0. Kept in the payload for FE
            # backward compat.
            "assigned": 0,
            "delivered": len(in_house),
            "collected_ever": collected_ever,
            "collected_today": collected_today,
        },
    }


@router.post("/staff-app/tasks/{tid_}/collect-bulk")
async def collect_bulk_bags(tid_: str, body: BulkCollectIn,
                              staff: dict = Depends(get_current_staff)):
    """Multi-select bag collection triggered from Start-Job. Marks every
    qr_code in `items` as `collected`, updates chain-of-custody, and
    keeps counters in sync so /customer-bags reflects the new totals
    immediately."""
    tid = staff["tenant_id"]
    ws = await _workforce_active_session(tid, staff["id"])
    if not ws or ws.get("status") in ("OFF_DUTY", None):
        raise HTTPException(403, "You must start duty before collecting bags.")
    if ws.get("status") == "ON_BREAK":
        raise HTTPException(403, "You are on break. Tap Resume to continue.")
    t = await db.tasks.find_one(
        {"id": tid_, "tenant_id": tid, "assigned_staff_id": staff["id"]},
        {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t["status"] not in ("pending", "in_progress"):
        raise HTTPException(400, f"Task is {t['status']}; cannot collect")
    if not body.items:
        raise HTTPException(400, "Pick at least one bag")
    # Auto-start the task
    if t["status"] == "pending":
        await db.tasks.update_one(
            {"id": tid_, "tenant_id": tid},
            {"$set": {"status": "in_progress", "start_time": now_iso(),
                       "updated_at": now_iso()}},
        )
    order = {s: i for i, s in enumerate(LIFECYCLE)}
    collected: List[dict] = []
    skipped: List[dict] = []
    total_weight = 0.0
    # Iter 171 — resolve a default waste_type_id from the customer's
    # package. Packages persist their waste rules on `items[]` (kind
    # 'waste', category, allowed_quantity, excess_rate) and the actual
    # waste types live in db.waste_types keyed by category — mirrors the
    # resolution used by /collection-context.
    default_wt_id_by_cat: dict = {}
    default_wt_id_any: Optional[str] = None
    default_wt_name_by_id: dict = {}
    cust = await db.customers.find_one(
        {"id": t.get("customer_id"), "tenant_id": tid},
        {"_id": 0, "package_id": 1},
    ) if t.get("customer_id") else None
    if cust and cust.get("package_id"):
        pkg = await db.packages.find_one(
            {"id": cust["package_id"], "tenant_id": tid},
            {"_id": 0, "items": 1},
        ) or {}
        pkg_cats = [it.get("category") for it in (pkg.get("items") or [])
                     if it.get("kind") == "waste" and it.get("category")]
        if pkg_cats:
            async for w in db.waste_types.find(
                {"status": {"$ne": "inactive"}, "tenant_id": tid, "category": {"$in": pkg_cats}},
                {"_id": 0, "id": 1, "category": 1, "waste_name": 1},
            ):
                wid = w["id"]; cat = w.get("category")
                default_wt_id_any = default_wt_id_any or wid
                if cat and cat not in default_wt_id_by_cat:
                    default_wt_id_by_cat[cat] = wid
                default_wt_name_by_id[wid] = w.get("waste_name")

    for item in body.items:
        qr = await db.qr_bags.find_one(
            {"qr_code": item.qr_code, "tenant_id": tid}, {"_id": 0},
        )
        if not qr:
            skipped.append({"qr_code": item.qr_code, "reason": "not_found"})
            continue
        if order.get(qr.get("status") or "generated", -1) >= order["collected"]:
            skipped.append({"qr_code": item.qr_code,
                            "reason": f"already {qr.get('status')}"})
            continue
        if qr.get("customer_id") and t.get("customer_id") and \
           qr["customer_id"] != t["customer_id"]:
            skipped.append({"qr_code": item.qr_code,
                            "reason": "belongs to another customer"})
            continue
        weight = item.weight_kg
        if weight is None:
            weight = float(qr.get("weight_kg") or 0.0)
        weight = float(weight or 0.0)
        # Resolve waste_type_id (falls back to package default so
        # downstream billing can pick up the bag).
        wt_id = qr.get("waste_type_id")
        if not wt_id:
            wt_id = default_wt_id_by_cat.get(qr.get("waste_category")) \
                or default_wt_id_any
        upd: dict = {
            "status": "collected",
            "collected_at": now_iso(),
            "collected_by": staff["id"],
            "collected_by_name": staff.get("name"),
            "collected_weight_kg": weight,
            "weight_kg": weight,
            "task_id": tid_,
            "customer_id": qr.get("customer_id") or t.get("customer_id"),
            "updated_at": now_iso(),
        }
        if wt_id:
            upd["waste_type_id"] = wt_id
        if body.latitude is not None and body.longitude is not None:
            upd["collected_latitude"] = body.latitude
            upd["collected_longitude"] = body.longitude
        # CO2 factor + waste_name — prefer db.waste_types lookup so we
        # get an authoritative name; fall back to the package-derived
        # cache when the type wasn't found on the bag.
        if wt_id:
            wt = await db.waste_types.find_one(
                {"id": wt_id, "tenant_id": tid},
                {"_id": 0, "co2_factor": 1, "waste_name": 1, "name": 1},
            ) or {}
            upd["co2_kg"] = round(weight * float(wt.get("co2_factor", 0)), 3)
            upd["waste_name"] = (wt.get("waste_name") or wt.get("name")
                                  or default_wt_name_by_id.get(wt_id)
                                  or qr.get("waste_name"))
        await db.qr_bags.update_one(
            {"qr_code": item.qr_code, "tenant_id": tid},
            {"$set": upd,
             "$push": {"chain_of_custody": {
                 "at": now_iso(), "event": "collected",
                 "actor_id": staff["id"], "actor_name": staff.get("name"),
                 "task_id": tid_, "weight_kg": weight,
                 "latitude": body.latitude, "longitude": body.longitude,
             }}},
        )
        total_weight += weight
        collected.append({"qr_code": item.qr_code, "weight_kg": weight,
                          "waste_type_id": wt_id})
    # Live-update the staff position so the map stays fresh
    if body.latitude is not None and body.longitude is not None:
        await db.staff_tracking.update_one(
            {"tenant_id": tid, "staff_id": staff["id"]},
            {"$set": {"latitude": body.latitude, "longitude": body.longitude,
                       "activity": "active", "updated_at": now_iso()}},
            upsert=True,
        )
    await audit(tid, staff["id"], "staff.qr.collect_bulk", tid_,
                meta={"count": len(collected), "skipped": len(skipped)})
    return {
        "success": True,
        "collected_count": len(collected),
        "skipped_count": len(skipped),
        "total_weight_kg": round(total_weight, 2),
        "collected": collected,
        "skipped": skipped,
    }


@router.post("/staff-app/tasks/{tid_}/complete")
async def complete_task(tid_: str, staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    t = await db.tasks.find_one(
        {"id": tid_, "tenant_id": tid, "assigned_staff_id": staff["id"]},
        {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t["status"] != "in_progress":
        raise HTTPException(400, f"Cannot complete task in '{t['status']}'")
    await db.tasks.update_one(
        {"id": tid_, "tenant_id": tid},
        {"$set": {"status": "completed", "end_time": now_iso(),
                  "updated_at": now_iso()}},
    )
    await db.task_logs.insert_one({
        "id": new_id(), "tenant_id": tid, "task_id": tid_,
        "status": "completed", "note": "staff completed",
        "user_id": staff["id"], "timestamp": now_iso(),
    })
    await audit(tid, staff["id"], "staff.task.complete", tid_)
    return {"success": True}


@router.post("/staff-app/tasks/{tid_}/miss")
async def miss_task(tid_: str, staff: dict = Depends(get_current_staff)):
    """Mark as missed with reason (e.g., customer not home)."""
    tid = staff["tenant_id"]
    t = await db.tasks.find_one(
        {"id": tid_, "tenant_id": tid, "assigned_staff_id": staff["id"]},
        {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t["status"] not in ("pending", "in_progress"):
        raise HTTPException(400, f"Cannot miss task in '{t['status']}'")
    await db.tasks.update_one(
        {"id": tid_, "tenant_id": tid},
        {"$set": {"status": "missed", "end_time": now_iso(), "updated_at": now_iso()}},
    )
    await audit(tid, staff["id"], "staff.task.miss", tid_)
    return {"success": True}


# Iter 185 · Field staff Skip flow.
# Reasons that KEEP the task in the list (skipped → reopen later):
#   later_service     — customer asked to come later today / this week
#   wrong_address     — address mismatch; ops will correct, task stays open
# Reasons that CANCEL the underlying SR:
#   no_customer       — customer wasn't home / didn't respond
#   gate_closed
#   no_pickup         — nothing to collect (already handed to municipality etc.)
#   no_service_till   — customer travelling; snooze_until date used to
#                       reschedule the SR to that date (and cancel today's task)
SKIP_KEEP_REASONS = {"later_service", "wrong_address", "customer_unavailable", "customer_reschedule", "waste_not_ready",
                     "access_restricted", "customer_refused", "vehicle_breakdown", "operational_issue", "other"}
SKIP_CANCEL_REASONS = {"no_customer", "gate_closed", "no_pickup", "no_service_till"}


class TaskSkipIn(BaseModel):
    reason: str
    notes: Optional[str] = None
    # For no_service_till only; ISO YYYY-MM-DD.
    snooze_until: Optional[str] = None


@router.post("/staff-app/tasks/{tid_}/skip")
async def skip_task(tid_: str, body: TaskSkipIn,
                     staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    reason = (body.reason or "").strip().lower()
    if reason not in SKIP_KEEP_REASONS and reason not in SKIP_CANCEL_REASONS:
        raise HTTPException(400, f"Unknown skip reason '{body.reason}'")
    if reason == "other" and len((body.notes or "").strip()) < 3:
        raise HTTPException(400, "Please add remarks for 'Other'")
    t = await db.tasks.find_one(
        {"id": tid_, "tenant_id": tid, "assigned_staff_id": staff["id"]},
        {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t["status"] not in ("pending", "in_progress"):
        raise HTTPException(400, f"Cannot skip task in '{t['status']}'")

    keep = reason in SKIP_KEEP_REASONS
    now = now_iso()
    task_patch: dict = {
        "skip_reason": reason,
        "skip_notes": body.notes,
        "skipped_at": now,
        "skipped_by": staff["id"],
        "updated_at": now,
    }
    if keep:
        task_patch["status"] = "skipped"        # stays in list, reopen-able
    else:
        task_patch["status"] = "cancelled"
        task_patch["end_time"] = now

    await db.tasks.update_one(
        {"id": tid_, "tenant_id": tid}, {"$set": task_patch},
    )

    # Cascade to the underlying SR when a cancel-reason is chosen.
    sr_id = t.get("service_request_id")
    if sr_id and not keep:
        if reason == "no_service_till" and body.snooze_until:
            # Reschedule the SR to the snooze date, keep task cancelled.
            await db.service_requests.update_one(
                {"id": sr_id, "tenant_id": tid},
                {"$set": {"scheduled_date": body.snooze_until,
                            "status": "SCHEDULED",
                            "updated_at": now,
                            "skip_history": t.get("skip_history", []) + [{
                                "task_id": tid_, "reason": reason,
                                "snooze_until": body.snooze_until,
                                "notes": body.notes, "at": now,
                                "by": staff["id"],
                            }]}},
            )
        else:
            await db.service_requests.update_one(
                {"id": sr_id, "tenant_id": tid},
                {"$set": {"status": "CANCELLED",
                            "cancellation_reason": reason,
                            "cancelled_at": now,
                            "cancelled_by": staff["id"],
                            "updated_at": now}},
            )
    await audit(tid, staff["id"], f"staff.task.skip.{reason}", tid_)
    import wc_notify
    asyncio.create_task(wc_notify.on_skipped(tid, t, staff, reason, body.notes))
    return {"success": True, "status": task_patch["status"], "reason": reason}


@router.post("/staff-app/tasks/{tid_}/reopen")
async def reopen_skipped_task(tid_: str,
                                staff: dict = Depends(get_current_staff)):
    """Move a task back from 'skipped' to 'pending' so the field staff
    can pick it up again the same day."""
    tid = staff["tenant_id"]
    t = await db.tasks.find_one(
        {"id": tid_, "tenant_id": tid, "assigned_staff_id": staff["id"]},
        {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t["status"] != "skipped":
        raise HTTPException(400, f"Task is '{t['status']}' — nothing to reopen")
    await db.tasks.update_one(
        {"id": tid_, "tenant_id": tid},
        {"$set": {"status": "pending",
                    "reopened_at": now_iso(),
                    "updated_at": now_iso()},
          "$unset": {"skipped_at": ""}},
    )
    await audit(tid, staff["id"], "staff.task.reopen", tid_)
    return {"success": True, "status": "pending"}


# ═══════════════════════════════════════════════════════════════════════
# Iter 40 · Field Staff App + POS Phase A (backend foundation)
# ═══════════════════════════════════════════════════════════════════════

class DutyResumeIn(BaseModel):
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    notes: Optional[str] = None


@router.post("/staff-app/duty/resume")
async def duty_resume(body: DutyResumeIn, staff: dict = Depends(get_current_staff)):
    """Resume a stopped duty session for TODAY. Reopens the same attendance
    row (clears end_at + end_location + end summaries) so the day continues
    on the SAME session — no new attendance row is created. Also reopens
    the workforce duty session and pushes a 'resume' event.
    """
    tid = staff["tenant_id"]
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    att = await db.attendance.find_one(
        {"tenant_id": tid, "staff_id": staff["id"], "date": today}, {"_id": 0},
    )
    if not att or not att.get("start_at"):
        raise HTTPException(400, "No duty session for today to resume")
    if not att.get("end_at"):
        raise HTTPException(400, "Duty is not stopped — nothing to resume")

    now = now_iso()
    resumes = list(att.get("resume_events") or [])
    resumes.append({
        "resumed_at": now,
        "prev_stopped_at": att.get("end_at"),
        "location": {"latitude": body.latitude, "longitude": body.longitude},
    })
    await db.attendance.update_one(
        {"id": att["id"], "tenant_id": tid},
        {"$set": {
            "end_at": None,
            "end_location": None,
            "resumed_at": now,
            "resume_events": resumes,
            "notes": body.notes or att.get("notes"),
        }},
    )
    await db.field_staff.update_one(
        {"id": staff["id"], "tenant_id": tid},
        {"$set": {"status": "on_duty"}},
    )
    # Reopen workforce session (if one was closed today). The
    # staff_duty_sessions collection doesn't store a plain `date` field —
    # match today's window on `start_time` instead.
    day_start = f"{today}T00:00:00+00:00"
    day_end = f"{today}T23:59:59+00:00"
    ws = await db.staff_duty_sessions.find_one(
        {"tenant_id": tid, "staff_id": staff["id"],
         "start_time": {"$gte": day_start, "$lte": day_end},
         "status": "OFF_DUTY"},
        sort=[("start_time", -1)],
    )
    if ws:
        now_ws = _workforce_utcnow().isoformat()
        events = ws.get("events", []) + [
            {"ts": now_ws, "type": "resume_duty",
             "gps": {"latitude": body.latitude, "longitude": body.longitude}},
        ]
        await db.staff_duty_sessions.update_one(
            {"id": ws["id"]},
            {"$set": {"end_time": None, "status": "ON_DUTY_ACTIVE",
                       "events": events, "last_activity_ts": now_ws}},
        )
    else:
        # No prior session to reopen — start a fresh one so route locking
        # and heartbeats work post-resume.
        now_ws = _workforce_utcnow().isoformat()
        await db.staff_duty_sessions.insert_one({
            "id": new_id(), "tenant_id": tid, "staff_id": staff["id"],
            "start_time": now_ws, "end_time": None,
            "events": [{"ts": now_ws, "type": "resume_duty",
                         "gps": {"latitude": body.latitude, "longitude": body.longitude}}],
            "last_activity_ts": now_ws,
            "status": "ON_DUTY_ACTIVE",
            "break_ms": 0, "inactive_ms": 0, "active_ms": 0,
            "inactive_ms_accum": 0,
        })
    await audit(tid, staff["id"], "staff.duty.resume",
                meta={"prev_stopped_at": att.get("end_at")})
    return {"success": True, "resumed_at": now, "attendance_id": att["id"]}


# ---------------- Pending Tasks (last 4 days) ----------------
@router.get("/staff-app/deliveries")
async def my_deliveries(staff: dict = Depends(get_current_staff)):
    """Bag-delivery challans assigned to this field staff. Returns all
    `assigned` challans (today + backlog) so the dedicated Deliveries
    page can group them. Excludes `draft` (not yet assigned) and
    `delivered` (already handed over)."""
    tid = staff["tenant_id"]
    rows = await db.delivery_challans.find(
        {"tenant_id": tid,
          "assigned_staff_id": staff["id"],
          "status": {"$in": ["assigned", "out_for_delivery"]}},
        {"_id": 0, "bag_ids": 0},
    ).sort("delivery_date", 1).to_list(200)
    # Enrich each row with customer GPS + landmark for the field-staff
    # deliveries card (Navigate button + address line).
    cust_ids = list({r.get("customer_id") for r in rows if r.get("customer_id")})
    if cust_ids:
        cust_map = {}
        async for c in db.customers.find(
            {"id": {"$in": cust_ids}, "tenant_id": tid},
            {"_id": 0, "id": 1, "latitude": 1, "longitude": 1,
              "landmark": 1, "customer_code": 1, "primary_waste_types": 1},
        ):
            cust_map[c["id"]] = c
        # Batch-resolve waste-type names once for the whole set instead
        # of one round-trip per delivery.
        all_pw_ids = {pw for c in cust_map.values()
                        for pw in (c.get("primary_waste_types") or [])}
        pw_names = {}
        if all_pw_ids:
            async for wt in db.waste_types.find(
                {"status": {"$ne": "inactive"}, "tenant_id": tid, "id": {"$in": list(all_pw_ids)}},
                {"_id": 0, "id": 1, "waste_name": 1, "name": 1, "subcategory": 1},
            ):
                pw_names[wt["id"]] = (wt.get("waste_name") or wt.get("name")
                                        or wt.get("subcategory"))
        for r in rows:
            c = cust_map.get(r.get("customer_id")) or {}
            r["customer_latitude"] = c.get("latitude")
            r["customer_longitude"] = c.get("longitude")
            r["customer_landmark"] = c.get("landmark")
            r["customer_code"] = c.get("customer_code")
            r["primary_waste_names"] = [
                pw_names[pw] for pw in (c.get("primary_waste_types") or [])
                if pw in pw_names
            ]
    return rows


@router.post("/staff-app/deliveries/{cid}/complete")
async def complete_delivery(cid: str,
                              body: dict,
                              staff: dict = Depends(get_current_staff)):
    """Field staff marks a challan as `delivered`. Same effect as the
    admin `/delivery-challans/{cid}/deliver` endpoint but scoped to the
    staff app auth. Bags flip to `delivered`, invoice.due_date set.

    Iter 67 — requires the 6-digit `delivery_pin` (shared with the
    customer at request time) in the body. Wrong attempts are counted
    on the challan doc so office can spot brute-force patterns.
    Accepts either legacy `assigned` or new `out_for_delivery` states.
    """
    tid = staff["tenant_id"]
    ch = await db.delivery_challans.find_one(
        {"id": cid, "tenant_id": tid,
          "assigned_staff_id": staff["id"]},
        {"_id": 0},
    )
    if not ch:
        raise HTTPException(404, "Delivery not assigned to you")
    if ch.get("status") == "delivered":
        return {"success": True, "already": True}
    if ch.get("status") not in ("assigned", "out_for_delivery"):
        raise HTTPException(
            400,
            f"Delivery not in an active state "
            f"(current: {ch.get('status')})",
        )
    # PIN gate — enforced when the challan carries a PIN.
    expected_pin = (ch.get("delivery_pin") or "").strip()
    supplied_pin = ((body or {}).get("delivery_pin") or "").strip()
    if expected_pin:
        if not supplied_pin:
            raise HTTPException(
                400, "Delivery PIN is required. Ask the customer for their 6-digit PIN.",
            )
        if supplied_pin != expected_pin:
            await db.delivery_challans.update_one(
                {"id": cid, "tenant_id": tid},
                {"$inc": {"pin_wrong_attempts": 1}},
            )
            attempts = (ch.get("pin_wrong_attempts") or 0) + 1
            raise HTTPException(
                403,
                f"Incorrect delivery PIN (attempt {attempts}). Ask "
                f"office to regenerate the PIN if the customer can't "
                f"find theirs.",
            )
    now = now_iso()
    conf = {k: v for k, v in (body or {}).items()
              if k in ("signed_by_name", "signed_by_phone",
                        "signed_by_relation", "latitude", "longitude",
                        "notes") and v not in (None, "")}
    await db.delivery_challans.update_one(
        {"id": cid, "tenant_id": tid},
        {"$set": {"status": "delivered", "delivered_at": now,
                    "delivered_by": staff["id"],
                    "delivery_confirmation": conf,
                    "pin_verified_at": now if expected_pin else None}},
    )
    if ch.get("bag_ids"):
        await db.qr_bags.update_many(
            {"id": {"$in": ch["bag_ids"]}, "tenant_id": tid,
              "status": {"$in": ["assigned", "generated"]}},
            {"$set": {"status": "delivered", "delivered_at": now,
                        "challan_id": cid}},
        )
    if ch.get("invoice_id"):
        inv_upd = {"due_date": ch.get("delivery_date") or now[:10],
                    "due_delivered_at": now, "delivery_date": now[:10]}
        # Iter 64 — mirror the delivery GPS onto the invoice so the
        # detailed-report PDF can plot a directions URL from customer
        # saved pin → actual delivery point.
        if conf.get("latitude") is not None and conf.get("longitude") is not None:
            inv_upd["delivery_gps"] = {
                "latitude": conf["latitude"],
                "longitude": conf["longitude"],
                "captured_at": now,
                "signed_by_name": conf.get("signed_by_name"),
                "signed_by_relation": conf.get("signed_by_relation"),
            }
        await db.invoices.update_one(
            {"id": ch["invoice_id"], "tenant_id": tid},
            {"$set": inv_upd},
        )
    return {"success": True, "status": "delivered"}


# ---------------- Pending Tasks (last 4 days) ----------------
@router.get("/staff-app/pending-tasks")
async def pending_tasks(staff: dict = Depends(get_current_staff)):
    """List INCOMPLETE tasks assigned to this field staff from the last 4
    days. Excludes: completed, missed, cancelled, rescheduled (moved to a
    new date), reassigned (assigned_staff_id changed elsewhere).
    """
    tid = staff["tenant_id"]
    today = datetime.now(timezone.utc).date()
    cutoff = (today - timedelta(days=4)).strftime("%Y-%m-%d")
    today_str = today.strftime("%Y-%m-%d")
    rows = await db.tasks.find(
        {"tenant_id": tid,
         "assigned_staff_id": staff["id"],
         "date": {"$gte": cutoff, "$lt": today_str},
         "status": {"$in": ["pending", "in_progress"]},
         "sr_deleted": {"$ne": True},
         "sr_detached_at": None},
        {"_id": 0},
    ).sort([("date", 1), ("sequence", 1)]).to_list(200)
    for t in rows:
        c = await db.customers.find_one(
            {"id": t.get("customer_id"), "tenant_id": tid},
            {"_id": 0, "name": 1, "phone": 1, "address": 1, "landmark": 1,
             "latitude": 1, "longitude": 1, "package_id": 1, "customer_code": 1},
        )
        t["customer"] = c
        sr = None
        if t.get("service_request_id"):
            sr = await db.service_requests.find_one(
                {"id": t["service_request_id"], "tenant_id": tid},
                {"_id": 0, "id": 1, "request_no": 1, "package_name": 1,
                 "priority": 1, "description": 1, "scheduled_date": 1,
                 "last_reassign_reason": 1, "last_reschedule_reason": 1},
            )
        t["sr"] = sr
        t["pending_since_days"] = (
            (today - datetime.strptime(t["date"], "%Y-%m-%d").date()).days
        )
        if (c or {}).get("latitude") and (c or {}).get("longitude"):
            t["nav_url"] = (f"https://www.google.com/maps/dir/?api=1"
                             f"&destination={c['latitude']},{c['longitude']}")
    return rows


# ---------------- Task summary counters (My Tasks header) ----------------
@router.get("/staff-app/task-summary")
async def task_summary(staff: dict = Depends(get_current_staff)):
    """Header stats for the My Tasks page — today's date, day of week, and
    assigned/completed/pending counters for TODAY."""
    tid = staff["tenant_id"]
    now = datetime.now(timezone.utc)
    today_str = now.strftime("%Y-%m-%d")
    base = {"tenant_id": tid, "assigned_staff_id": staff["id"], "date": today_str,
             "sr_deleted": {"$ne": True}}
    assigned = await db.tasks.count_documents(base)
    completed = await db.tasks.count_documents({**base, "status": "completed"})
    missed = await db.tasks.count_documents({**base, "status": "missed"})
    pending = assigned - completed - missed
    return {
        "today": today_str,
        "day_of_week": now.strftime("%A"),
        "assigned": assigned,
        "completed": completed,
        "missed": missed,
        "pending": max(0, pending),
    }


# ---------------- Notifications ----------------
@router.get("/staff-app/notifications")
async def list_notifications(limit: int = 50,
                              staff: dict = Depends(get_current_staff)):
    """Recent notifications for this field staff — newest first. Combines
    per-recipient staff notifications (from iter39 SR reschedule/reassign
    and invoice reject) with tenant-wide announcements (recipient_id=null)."""
    tid = staff["tenant_id"]
    rows = await db.notifications.find(
        {"tenant_id": tid, "recipient_type": "staff",
         "$or": [{"recipient_id": staff["id"]},
                  {"recipient_id": None},
                  {"recipient_id": {"$exists": False}}],
         "dismissed_at": None},
        {"_id": 0},
    ).sort("created_at", -1).limit(min(limit, 200)).to_list(200)
    return rows


@router.get("/staff-app/notifications/unread-count")
async def unread_notification_count(staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    n = await db.notifications.count_documents(
        {"tenant_id": tid, "recipient_type": "staff",
         "$or": [{"recipient_id": staff["id"]},
                  {"recipient_id": None},
                  {"recipient_id": {"$exists": False}}],
         "read_at": None, "dismissed_at": None},
    )
    return {"unread": n}


@router.patch("/staff-app/notifications/{nid}/read")
async def mark_notification_read(nid: str,
                                  staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    r = await db.notifications.update_one(
        {"id": nid, "tenant_id": tid,
         "$or": [{"recipient_id": staff["id"]},
                  {"recipient_id": None},
                  {"recipient_id": {"$exists": False}}]},
        {"$set": {"read_at": now_iso()}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Notification not found")
    return {"success": True}


@router.post("/staff-app/notifications/mark-all-read")
async def mark_all_read(staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    r = await db.notifications.update_many(
        {"tenant_id": tid, "recipient_type": "staff",
         "$or": [{"recipient_id": staff["id"]},
                  {"recipient_id": None},
                  {"recipient_id": {"$exists": False}}],
         "read_at": None},
        {"$set": {"read_at": now_iso()}},
    )
    return {"success": True, "marked": r.modified_count}


# ---------------- POS · Scan bag (validate + hydrate) ----------------
class PosScanIn(BaseModel):
    qr_code: str = Field(min_length=3, max_length=64)


@router.get("/staff-app/customers/{cid}/special-collection-dates")
async def staff_customer_special_dates(cid: str,
                                          staff: dict = Depends(get_current_staff)):
    """Upcoming special-collection dates the staff sees while creating an SR
    for this customer. Info-only banner (no auto-fill) per iter68 spec."""
    from master_routes import get_customer_special_dates
    rows = await get_customer_special_dates(staff["tenant_id"], cid,
                                             upcoming_only=True)
    return {"rules": rows}



@router.get("/staff-app/customers/search")
async def staff_customer_search(
    q: str = "", limit: int = 20, staff: dict = Depends(get_current_staff),
):
    """Field-staff-safe customer lookup for POS walk-up flows where a
    scanned bag isn't pre-assigned to a customer. Matches by name,
    phone, customer_code, or address prefix. Returns lightweight rows."""
    tid = staff["tenant_id"]
    q = (q or "").strip()
    if len(q) < 2:
        return []
    import re
    rx = re.compile(re.escape(q), re.IGNORECASE)
    query = {
        "tenant_id": tid,
        "status": {"$ne": "deleted"},
        "$or": [
            {"name": rx}, {"phone": rx}, {"customer_code": rx},
            {"address": rx}, {"landmark": rx}, {"haritha_mithram_id": rx},
        ],
    }
    docs = await db.customers.find(
        query,
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "address": 1, "landmark": 1,
         "customer_code": 1, "package_id": 1, "lsgd_id": 1, "ward_id": 1},
    ).limit(max(1, min(limit, 50))).to_list(50)
    # Enrich with package name for the picker
    pkg_ids = list({d.get("package_id") for d in docs if d.get("package_id")})
    pkg_map = {}
    if pkg_ids:
        async for p in db.packages.find(
            {"tenant_id": tid, "id": {"$in": pkg_ids}},
            {"_id": 0, "id": 1, "name": 1, "price": 1},
        ):
            pkg_map[p["id"]] = p
    for d in docs:
        d["package"] = pkg_map.get(d.get("package_id") or "")
    return docs


@router.post("/staff-app/pos/scan-bag")
async def pos_scan_bag(body: PosScanIn, staff: dict = Depends(get_current_staff)):
    """POS bag scanner. Given a QR code, returns everything needed to bill:
    bag details, assigned customer, package (auto-detected on first scan),
    waste category, remaining quantity vs. the customer's package limits.

    Returns HTTP 400 with a machine-readable `code` when the bag is
    invalid/used/cancelled/disposed/wrong-customer so the mobile app can
    surface a targeted error banner.
    """
    tid = staff["tenant_id"]
    code = (body.qr_code or "").upper().strip()
    if not code:
        raise HTTPException(400, "QR code is required")
    qr = await db.qr_bags.find_one({"tenant_id": tid, "qr_code": code}, {"_id": 0})
    if not qr:
        raise HTTPException(404, {"code": "not_found", "message": f"QR {code} is not in the system"})
    # Validation cascade — return machine-readable error codes for UI banners
    status = (qr.get("status") or "").lower()
    if status in ("cancelled", "void"):
        raise HTTPException(400, {"code": "cancelled", "message": f"Bag {code} was cancelled"})
    if status == "disposed":
        raise HTTPException(400, {"code": "disposed", "message": f"Bag {code} was already disposed"})
    if status in ("collected", "received", "processed"):
        raise HTTPException(400, {"code": "already_used",
                                    "message": f"Bag {code} already {status}"})

    # Hydrate customer + package
    cust = None
    if qr.get("customer_id"):
        cust = await db.customers.find_one(
            {"id": qr["customer_id"], "tenant_id": tid},
            {"_id": 0, "id": 1, "name": 1, "phone": 1, "address": 1,
             "landmark": 1, "package_id": 1, "customer_code": 1,
             "lsgd_id": 1, "ward_id": 1},
        )
    package = None
    if cust and cust.get("package_id"):
        package = await db.packages.find_one(
            {"id": cust["package_id"], "tenant_id": tid},
            {"_id": 0, "id": 1, "name": 1, "price": 1, "gst_percent": 1,
             "gst_inclusive": 1, "items": 1},
        )

    # Waste details
    waste_category = qr.get("waste_category"); waste_name = None
    if qr.get("waste_type_id"):
        wt = await db.waste_types.find_one(
            {"id": qr["waste_type_id"], "tenant_id": tid},
            {"_id": 0, "category": 1, "waste_name": 1, "name": 1, "unit": 1},
        )
        if wt:
            waste_category = wt.get("category")
            waste_name = wt.get("waste_name") or wt.get("name")

    # Remaining quantity for the customer's package for this category (this
    # billing cycle) — sum of already-collected bags in the current month.
    remaining_kg = None; included_kg = None
    if package and waste_category:
        cat_item = next(
            (i for i in (package.get("items") or [])
             if (i.get("category") == waste_category or i.get("kind") == "waste")),
            None,
        )
        if cat_item:
            included_kg = float(cat_item.get("allowed_quantity") or 0)
            month = datetime.now(timezone.utc).strftime("%Y-%m")
            month_iso_start = f"{month}-01T00:00:00+00:00"
            agg = await db.qr_bags.aggregate([
                {"$match": {"tenant_id": tid, "customer_id": qr.get("customer_id"),
                             "collected_at": {"$gte": month_iso_start},
                             "waste_type_id": qr.get("waste_type_id")}},
                {"$group": {"_id": None, "kg": {"$sum": "$collected_weight_kg"}}},
            ]).to_list(1)
            already = float(agg[0]["kg"]) if agg else 0.0
            remaining_kg = round(max(0.0, included_kg - already), 3)

    return {
        "bag": {
            "qr_code": qr["qr_code"],
            "status": qr.get("status") or "issued",
            "color": qr.get("color"),
            "bag_type": qr.get("bag_type"),
            "prefix": qr.get("prefix"),
        },
        "customer": cust,
        "package": package,
        "waste": {
            "waste_type_id": qr.get("waste_type_id"),
            "waste_category": waste_category,
            "waste_name": waste_name,
        },
        "billing_hint": {
            "included_kg": included_kg,
            "remaining_kg": remaining_kg,
            "cycle_month": datetime.now(timezone.utc).strftime("%Y-%m"),
        },
    }


# ═══════════════════════════════════════════════════════════════════════
# Iter 41 · Duty state + POS Phase B
# ═══════════════════════════════════════════════════════════════════════

@router.get("/staff-app/duty/state")
async def duty_state(staff: dict = Depends(get_current_staff)):
    """Unified duty state for the field-staff mobile Duty page.
    Returns today's attendance, active workforce session, break usage vs
    the 60-min cap, pending-tasks summary, and a `prompt` field indicating
    what the app should show on landing:
      - `resume`  : today's duty is stopped → offer Resume
      - `start`   : no duty for today → offer Start
      - `active`  : duty is running (or on break)
    """
    tid = staff["tenant_id"]
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    att = await db.attendance.find_one(
        {"tenant_id": tid, "staff_id": staff["id"], "date": today}, {"_id": 0},
    )
    ws = await _workforce_active_session(tid, staff["id"])
    # Break metrics — pull events from the workforce session (or the most
    # recent one for today if there's no active session).
    events: list = []
    if ws:
        events = ws.get("events") or []
    else:
        last = await db.staff_duty_sessions.find_one(
            {"tenant_id": tid, "staff_id": staff["id"],
             "start_time": {"$gte": f"{today}T00:00:00+00:00"}},
            {"_id": 0}, sort=[("start_time", -1)],
        )
        events = (last or {}).get("events") or []
    on_break = bool(ws and ws.get("status") == "ON_BREAK")
    break_used_ms = _tally_break_ms(events, on_break_since=on_break)
    break_remaining_ms = max(0, BREAK_CAP_MS - break_used_ms)
    # Pending tasks (last 4 days) — same defensive filter as the
    # /staff-app/tasks backlog query. We aggregate over tasks joined
    # with their SR so rescheduled / reassigned / terminal SRs never
    # inflate the "pending pickup" banner on Duty.
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=4)).strftime("%Y-%m-%d")
    pipe = [
        {"$match": {
            "tenant_id": tid, "assigned_staff_id": staff["id"],
            "date": {"$gte": cutoff, "$lt": today},
            "status": {"$in": ["pending", "in_progress"]},
            "sr_deleted": {"$ne": True}, "sr_detached_at": None,
        }},
        {"$lookup": {
            "from": "service_requests", "localField": "service_request_id",
            "foreignField": "id", "as": "_sr",
        }},
        {"$addFields": {"_sr": {"$arrayElemAt": ["$_sr", 0]}}},
        {"$match": {
            "$or": [
                {"_sr": None},
                {"$and": [
                    {"_sr.status": {"$nin": ["COMPLETED", "CANCELLED", "REJECTED", "DELETED"]}},
                    {"$or": [
                        {"_sr.scheduled_date": None},
                        {"_sr.scheduled_date": {"$lt": today}},
                    ]},
                    {"$or": [
                        {"_sr.assigned_staff_id": None},
                        {"_sr.assigned_staff_id": staff["id"]},
                    ]},
                ]},
            ],
        }},
        {"$count": "n"},
    ]
    agg = await db.tasks.aggregate(pipe).to_list(1)
    pending_from_earlier = (agg[0]["n"] if agg else 0)
    # Iter 86 — "Cleared today" scoreboard: how many backlog rows
    # (task.date < today) has this staff member closed out today?
    # Counts anything with completed_at inside today's UTC day. Gives
    # supervisors + the staff themselves a positive metric to chase.
    today_start = f"{today}T00:00:00+00:00"
    today_end   = f"{today}T23:59:59.999+00:00"
    cleared_today = await db.tasks.count_documents({
        "tenant_id": tid, "assigned_staff_id": staff["id"],
        "date": {"$lt": today},
        "status": "completed",
        "completed_at": {"$gte": today_start, "$lte": today_end},
    })

    # Determine prompt
    started_today = bool(att and att.get("start_at"))
    ended_today = bool(att and att.get("end_at"))
    if started_today and not ended_today:
        prompt = "active"
    elif started_today and ended_today:
        prompt = "resume"
    else:
        prompt = "start"

    return {
        "today": today,
        "attendance": att,
        "duty_status": (ws or {}).get("status") or ("OFF_DUTY" if not ws else "ON_DUTY_ACTIVE"),
        "on_break": on_break,
        "prompt": prompt,
        "resume_available": (prompt == "resume"),
        "break": {
            "used_ms": break_used_ms,
            "cap_ms": BREAK_CAP_MS,
            "remaining_ms": break_remaining_ms,
            "on_break": on_break,
        },
        "pending_from_earlier": pending_from_earlier,
        "cleared_today": cleared_today,
    }


@router.post("/staff-app/duty/break-end")
async def duty_break_end(staff: dict = Depends(get_current_staff)):
    """Explicit break-end endpoint (alias for `/staff-app/resume` used from
    the Duty page's Break-End button; kept separate so audit trails
    distinguish 'break end' from 'resume from stopped')."""
    s = await _workforce_active_session(staff["tenant_id"], staff["id"])
    if not s:
        raise HTTPException(400, "No active duty session")
    if s.get("status") != "ON_BREAK":
        return {"success": True, "status": s.get("status") or "ON_DUTY_ACTIVE"}
    now = _workforce_utcnow().isoformat()
    events = s.get("events", []) + [{"ts": now, "type": "break_end"}]
    await db.staff_duty_sessions.update_one(
        {"id": s["id"]},
        {"$set": {"status": "ON_DUTY_ACTIVE", "events": events,
                    "last_activity_ts": now}},
    )
    await audit(staff["tenant_id"], staff["id"], "staff.duty.break_end", s["id"])
    used_ms = _tally_break_ms(events)
    return {
        "success": True, "status": "ON_DUTY_ACTIVE",
        "break_used_ms": used_ms, "break_cap_ms": BREAK_CAP_MS,
    }


# ---------------- POS Phase B: Multi-bag session invoice ----------------
class PosBagLine(BaseModel):
    qr_code: str
    weight_kg: float = Field(ge=0)
    waste_type_id: Optional[str] = None  # falls back to bag's stamped type
    manual: bool = False


class PosNonQrLine(BaseModel):
    """Iter 214 — loose (non-QR) waste line for phone-first POS flow.
    Field staff enters bulk weight against a waste_type when the bag
    itself doesn't carry a QR code (biomedical, sanitary, etc.)."""
    waste_type_id: str
    quantity_kg: float = Field(ge=0)


class PosCreateInvoiceIn(BaseModel):
    customer_id: Optional[str] = None  # auto-detected from first bag if omitted
    package_id: Optional[str] = None   # falls back to customer's package
    bags: List[PosBagLine] = Field(default_factory=list)                # min_length=1 → 0 (Iter 214)
    non_qr_lines: List[PosNonQrLine] = Field(default_factory=list)      # Iter 214
    extra_charge_ids: List[str] = Field(default_factory=list)
    notes: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    gps_accuracy: Optional[float] = None
    gps_address: Optional[str] = None
    distance_km: float = 0


@router.get("/staff-app/pos/customer-context/{cid}")
async def pos_customer_context(cid: str, staff: dict = Depends(get_current_staff)):
    """Iter 214 — phone-first POS. Returns everything the walk-up
    invoice form needs for a customer picked by phone number, mirroring
    `/staff-app/tasks/{tid}/collection-context` but without a task
    (no service-request, no `pending_bag_delivery`, no
    `collected_bags` — those only exist against a task)."""
    tid = staff["tenant_id"]
    customer = await db.customers.find_one(
        {"id": cid, "tenant_id": tid}, {"_id": 0},
    )
    if not customer:
        raise HTTPException(404, "Customer not found")

    package_id = customer.get("package_id")
    package = None
    if package_id:
        package = await db.packages.find_one(
            {"id": package_id, "tenant_id": tid}, {"_id": 0},
        )

    included_types: list[dict] = []
    category_allowances: list[dict] = []
    if package and package.get("items"):
        cat_meta: dict[str, dict] = {}
        for it in package["items"]:
            if it.get("kind") != "waste":
                continue
            cat = it.get("category")
            if cat and cat not in cat_meta:
                meta = {
                    "category": cat,
                    "package_name_label": it.get("name"),
                    "allowed_quantity_kg": float(it.get("allowed_quantity") or 0),
                    "excess_rate_per_kg": float(it.get("excess_rate") or 0),
                }
                cat_meta[cat] = meta
                category_allowances.append(meta)
        if cat_meta:
            async for w in db.waste_types.find(
                {"status": {"$ne": "inactive"}, "tenant_id": tid, "category": {"$in": list(cat_meta.keys())}},
                {"_id": 0, "id": 1, "category": 1, "subcategory": 1,
                  "waste_name": 1, "customer_rate": 1, "rate_per_kg": 1,
                  "transaction_type": 1},
            ):
                included_types.append({
                    "waste_type_id": w["id"],
                    "waste_name": w.get("waste_name"),
                    "category": w.get("category"),
                    "subcategory": w.get("subcategory"),
                    "customer_rate": float(w.get("customer_rate") or 0),
                    "rate_per_kg": float(w.get("rate_per_kg") or 0),
                    "transaction_type": w.get("transaction_type") or "CHARGE",
                })

    # Delivered-and-not-yet-collected QR bags for this customer.
    assigned_bags = await db.qr_bags.find(
        {"tenant_id": tid, "customer_id": cid, "status": "delivered"},
        {"_id": 0, "id": 1, "qr_code": 1, "status": 1, "color": 1,
          "bag_type": 1, "waste_type_id": 1, "waste_category": 1, "customer_id": 1, "prefix": 1},
    ).sort("qr_code", 1).to_list(200)

    extras = await db.extra_charges.find(
        {"tenant_id": tid, "status": {"$ne": "inactive"}}, {"_id": 0},
    ).sort("amount", 1).to_list(200)

    fs = await db.finance_settings.find_one(
        {"tenant_id": tid},
        {"_id": 0, "invoice_verification_required": 1, "allow_non_qr_categories": 1},
    )
    allow_non_qr_cats = list((fs or {}).get("allow_non_qr_categories") or [])
    pkg_cats = [c["category"] for c in category_allowances]
    non_qr_categories = [c for c in pkg_cats if c in allow_non_qr_cats]
    non_qr_allowed = bool(non_qr_categories)

    return {
        "customer": customer,
        "package": package,
        "included_types": included_types,
        "category_allowances": category_allowances,
        "assigned_bags": assigned_bags,
        "extra_charges": extras,
        "use_qr_bags": bool(assigned_bags),
        "non_qr_allowed": non_qr_allowed,
        "non_qr_categories": non_qr_categories,
        "invoice_verification_required": bool(
            (fs or {}).get("invoice_verification_required", True)
        ),
    }


class PosPreviewLine(BaseModel):
    waste_type_id: str
    quantity_kg: float = Field(ge=0)
    source: Literal["qr", "non_qr"] = "qr"


class PosPreviewIn(BaseModel):
    customer_id: str
    package_id: Optional[str] = None
    lines: List[PosPreviewLine] = Field(default_factory=list)
    extra_charge_ids: List[str] = Field(default_factory=list)


@router.post("/staff-app/pos/preview-invoice")
async def pos_preview_invoice(body: PosPreviewIn, staff: dict = Depends(get_current_staff)):
    """Read-only bill preview using the same calc as create-invoice."""
    from finance_routes import ManualInvoiceIn, WasteItem, _calc_items, _aggregate_gst, _get_settings
    tid = staff["tenant_id"]
    customer = await db.customers.find_one(
        {"id": body.customer_id, "tenant_id": tid}, {"_id": 0, "package_id": 1})
    if not customer:
        raise HTTPException(404, "Customer not found")
    package_id = body.package_id or customer.get("package_id")
    lines = [ln for ln in body.lines if ln.quantity_kg > 0]
    breakdown: dict = {}
    if lines:
        names = {w["id"]: w async for w in db.waste_types.find(
            {"tenant_id": tid, "id": {"$in": list({ln.waste_type_id for ln in lines})}},
            {"_id": 0, "id": 1, "waste_name": 1, "category": 1})}
        for ln in lines:
            w = names.get(ln.waste_type_id) or {}
            row = breakdown.setdefault(ln.waste_type_id, {
                "waste_type_id": ln.waste_type_id, "waste_name": w.get("waste_name") or "Waste",
                "category": w.get("category"), "qr_kg": 0.0, "qr_bags": 0, "loose_kg": 0.0})
            if ln.source == "qr":
                row["qr_kg"] += ln.quantity_kg
                row["qr_bags"] += 1
            else:
                row["loose_kg"] += ln.quantity_kg
    if not lines and not body.extra_charge_ids:
        return {"items": [], "breakdown": [], "subtotal": 0, "gst_amount": 0, "total": 0}
    calc = await _calc_items(tid, ManualInvoiceIn(
        customer_id=body.customer_id, package_id=package_id,
        waste_lines=[WasteItem(waste_type_id=ln.waste_type_id, quantity_kg=ln.quantity_kg) for ln in lines],
        product_lines=[], extra_charge_ids=body.extra_charge_ids, distance_km=0,
    ))
    settings = await _get_settings(tid)
    agg = _aggregate_gst(calc["items"], float(settings["gst_rate"]))
    for r in breakdown.values():
        r["qr_kg"] = round(r["qr_kg"], 2)
        r["loose_kg"] = round(r["loose_kg"], 2)
    return {"items": calc["items"], "breakdown": list(breakdown.values()),
            "subtotal": round(float(calc["subtotal"]), 2),
            "gst_amount": agg["gst_amount"], "total": agg["total"]}



@router.post("/staff-app/pos/create-invoice")
async def pos_create_invoice(
    body: PosCreateInvoiceIn,
    staff: dict = Depends(get_current_staff),
):
    """POS multi-bag invoice creation (walk-up / non-task flow).

    - Validates every QR bag (must be issued & unused)
    - Auto-detects customer from first bag if `customer_id` omitted; every
      subsequent bag must resolve to the SAME customer.
    - Marks each bag `collected` and writes a Chain-of-Custody entry.
    - Creates a DRAFT (or issued, per tenant setting) invoice.
    """
    from finance_routes import (
        ManualInvoiceIn, WasteItem, _calc_items, _next_invoice_no, _aggregate_gst,
        _get_settings, _build_ebill_url,
    )

    tid = staff["tenant_id"]
    # Enforce duty + not-on-break
    ws = await _workforce_active_session(tid, staff["id"])
    if not ws or ws.get("status") in ("OFF_DUTY", None):
        raise HTTPException(403, "You must start duty before creating a POS invoice.")
    if ws.get("status") == "ON_BREAK":
        raise HTTPException(403, "You are on break. Tap Resume to continue.")

    if not body.bags and not body.non_qr_lines and not body.extra_charge_ids:
        raise HTTPException(400, "Add a bag, a loose weight or an extra charge")

    # Pass 1 — validate every bag and normalise
    normalised: list[dict] = []
    detected_customer_id = body.customer_id
    for line in body.bags:
        code = (line.qr_code or "").upper().strip()
        if not code:
            raise HTTPException(400, "Bag qr_code is required")
        qr = await db.qr_bags.find_one({"tenant_id": tid, "qr_code": code}, {"_id": 0})
        if not qr:
            raise HTTPException(404, f"QR {code} not found")
        status = (qr.get("status") or "").lower()
        if status in ("collected", "received", "processed"):
            raise HTTPException(400, f"QR {code} already {status}")
        if status in ("cancelled", "void", "disposed"):
            raise HTTPException(400, f"QR {code} is {status}")
        if detected_customer_id is None and qr.get("customer_id"):
            detected_customer_id = qr["customer_id"]
        if qr.get("customer_id") and detected_customer_id and \
           qr["customer_id"] != detected_customer_id:
            raise HTTPException(400, f"QR {code} belongs to another customer")
        wtype = line.waste_type_id or qr.get("waste_type_id")
        qty = float(line.weight_kg or 0)
        if qty <= 0:
            raise HTTPException(400, f"QR {code}: weight must be > 0")
        normalised.append({"qr": qr, "code": code, "waste_type_id": wtype,
                            "qty": qty, "manual": bool(line.manual)})

    if not detected_customer_id:
        # Iter 214 — phone-first POS: `customer_id` was omitted AND no
        # bag was scanned. This is an operator error — surface it.
        raise HTTPException(400, "Pick a customer first (search by phone).")
    customer = await db.customers.find_one(
        {"id": detected_customer_id, "tenant_id": tid}, {"_id": 0},
    )
    if not customer:
        raise HTTPException(400, "Customer not found")
    package_id = body.package_id or customer.get("package_id")
    if not package_id:
        raise HTTPException(400, "No package on this customer & none provided.")
    pkg = await db.packages.find_one({"id": package_id, "tenant_id": tid}, {"_id": 0})
    if not pkg:
        raise HTTPException(400, f"Invalid package {package_id}")
    if any(not n["waste_type_id"] for n in normalised):
        pkg_cats = [it.get("category") for it in pkg.get("items") or []
                    if it.get("kind") == "waste" and it.get("category")]
        pkg_types = await db.waste_types.find(
            {"tenant_id": tid, "category": {"$in": pkg_cats}, "status": {"$ne": "inactive"}},
            {"_id": 0, "id": 1, "category": 1},
        ).to_list(200)
        for n in normalised:
            if n["waste_type_id"]:
                continue
            cat = n["qr"].get("waste_category")
            pick = next((w for w in pkg_types if w["category"] == cat), None) \
                or (pkg_types[0] if pkg_types else None)
            if not pick:
                raise HTTPException(400, f"QR {n['code']}: pick a waste type for this bag.")
            n["waste_type_id"] = pick["id"]

    # Pass 2 — mark bags collected + write chain-of-custody
    started_at = now_iso()
    bag_codes_used: list[str] = []
    for n in normalised:
        upd = {
            "status": "collected",
            "collected_at": started_at,
            "collected_by": staff["id"],
            "collected_weight_kg": n["qty"],
            "weight_kg": n["qty"],
            "customer_id": detected_customer_id,
            "waste_type_id": n["waste_type_id"],
            "manual_flag": n["manual"],
            "updated_at": started_at,
            "source": "pos",
        }
        if body.latitude is not None and body.longitude is not None:
            upd["collected_latitude"] = body.latitude
            upd["collected_longitude"] = body.longitude
        await db.qr_bags.update_one(
            {"qr_code": n["code"], "tenant_id": tid}, {"$set": upd}
        )
        # Chain-of-custody log entry (write-through on every scan)
        await db.qr_chain_of_custody.insert_one({
            "id": new_id(), "tenant_id": tid,
            "qr_code": n["code"], "qr_id": n["qr"]["id"],
            "event": "collected",
            "actor_type": "field_staff",
            "actor_id": staff["id"], "actor_name": staff.get("name"),
            "customer_id": detected_customer_id,
            "weight_kg": n["qty"],
            "waste_type_id": n["waste_type_id"],
            "manual": n["manual"],
            "gps": ({"latitude": body.latitude, "longitude": body.longitude,
                       "address": body.gps_address}
                      if body.latitude is not None else None),
            "source": "pos",
            "timestamp": started_at,
        })
        bag_codes_used.append(n["code"])
        if n["manual"]:
            await db.alerts.insert_one({
                "id": new_id(), "tenant_id": tid,
                "type": "qr.manual_entry", "severity": "low",
                "target_id": n["qr"]["id"],
                "message": f"POS manual entry on QR {n['code']} by {staff['name']}",
                "status": "open", "created_at": started_at,
            })

    # Build the calc input — combine QR bag lines + non-QR loose lines
    waste_lines: list[WasteItem] = [
        WasteItem(waste_type_id=n["waste_type_id"], quantity_kg=n["qty"])
        for n in normalised
    ]
    # Iter 214 — non-QR (loose) waste lines from the phone-first POS flow
    for nq in body.non_qr_lines:
        q = float(nq.quantity_kg or 0)
        if q <= 0:
            continue
        waste_lines.append(WasteItem(
            waste_type_id=nq.waste_type_id, quantity_kg=q,
        ))
    if not waste_lines and not body.extra_charge_ids:
        raise HTTPException(400, "Enter at least one weight or extra charge")
    calc_body = ManualInvoiceIn(
        customer_id=detected_customer_id,
        package_id=package_id,
        waste_lines=waste_lines,
        product_lines=[],
        extra_charge_ids=body.extra_charge_ids,
        distance_km=float(body.distance_km or 0),
    )
    calc = await _calc_items(tid, calc_body)
    settings = await _get_settings(tid)
    gst_rate = float(settings["gst_rate"])
    subtotal = float(calc["subtotal"])
    _agg = _aggregate_gst(calc["items"], gst_rate)  # per-line GST, same as office/manual invoices
    gst_amount = _agg["gst_amount"]
    total = _agg["total"]

    verify_required = bool(settings.get("invoice_verification_required", True))
    initial_status = "draft" if verify_required else "issued"
    initial_payment = "draft" if verify_required else "unpaid"
    invoice_no = await _next_invoice_no(tid, settings["invoice_prefix"])
    customer_snapshot = {
        "id": customer["id"], "name": customer["name"],
        "phone": customer.get("phone", ""), "address": customer.get("address", ""),
    }
    invoice = {
        "id": new_id(), "tenant_id": tid,
        "invoice_no": invoice_no,
        "customer": customer_snapshot, "customer_id": detected_customer_id,
        "package_id": package_id,
        "items": calc["items"],
        "subtotal": round(subtotal, 2),
        "gst_rate": gst_rate, "gst_amount": gst_amount, "total": total,
        "gst_added": _agg["gst_added"], "gst_embedded": _agg["gst_embedded"],
        "gst_breakdown": _agg["breakdown"],
        "payment_status": initial_payment, "status": initial_status,
        "manual_flag": False, "source": "pos_field",
        "created_by": staff["id"], "created_by_id": staff["id"],
        "created_by_name": staff.get("name"),
        "created_by_role": "field_staff",
        "created_by_phone": staff.get("phone"),
        "field_staff_id": staff["id"], "field_staff_name": staff.get("name"),
        "field_completed_at": started_at,
        "field_gps": ({"latitude": body.latitude, "longitude": body.longitude,
                        "accuracy": body.gps_accuracy,
                        "address": body.gps_address,
                        "captured_at": started_at}
                       if body.latitude is not None else None),
        "field_bag_codes": bag_codes_used,
        "field_bag_type": (
            "mixed" if bag_codes_used and body.non_qr_lines
            else ("non_qr" if body.non_qr_lines else "qr")
        ),
        "field_notes": body.notes,
        "extra_charge_ids": body.extra_charge_ids,
        "created_at": now_iso(),
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    }
    invoice["ebill_url"] = ""
    if not verify_required:
        try:
            from public_urls import production_base_url
            base = await production_base_url(tid)
            invoice["ebill_url"] = _build_ebill_url(base, invoice_no)
        except Exception:
            pass
    await db.invoices.insert_one(invoice)
    from whatsapp_core import on_invoice_created
    on_invoice_created(invoice["id"])
    # Link the bags back to the invoice for audit lookups
    await db.qr_bags.update_many(
        {"tenant_id": tid, "qr_code": {"$in": bag_codes_used}},
        {"$set": {"invoice_id": invoice["id"], "invoice_no": invoice_no}},
    )
    await audit(
        tid, staff["id"], "staff.pos.invoice_create", invoice_no,
        meta={"total": total, "bags": len(bag_codes_used),
                "customer_id": detected_customer_id},
    )
    invoice.pop("_id", None)
    return {
        "success": True,
        "invoice_id": invoice["id"],
        "invoice_no": invoice_no,
        "status": initial_status,
        "total": total,
        "subtotal": invoice["subtotal"],
        "gst_amount": gst_amount,
        "items": calc["items"],
        "bag_codes": bag_codes_used,
        "customer": customer_snapshot,
    }
