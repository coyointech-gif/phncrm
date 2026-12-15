"""Module 11: Fraud & Control — detection rules + background monitor."""
import asyncio
import math
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional
from datetime import datetime, timezone, timedelta
from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW,
)

router = APIRouter(tags=["fraud"])


# ---------- Models ----------
class RulesIn(BaseModel):
    gps_deviation_km: float = 0.5          # distance from expected customer
    idle_minutes: int = 20                 # on-duty but stationary
    missed_task_grace_minutes: int = 30    # past end_time without completion
    manual_entry_threshold_pct: float = 5.0  # % of manual QR scans


def _haversine_km(lat1, lon1, lat2, lon2) -> float:
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2))
         * math.sin(dlon / 2) ** 2)
    return 2 * R * math.asin(math.sqrt(a))


async def _get_rules(tenant_id: str) -> dict:
    doc = await db.fraud_rules.find_one({"tenant_id": tenant_id}, {"_id": 0})
    if not doc:
        return RulesIn().model_dump()
    return {k: doc.get(k, v) for k, v in RulesIn().model_dump().items()}


async def _emit_alert(tenant_id: str, atype: str, severity: str, target_id: str,
                      message: str, meta: Optional[dict] = None):
    # dedupe: skip if identical open alert in last hour
    recent = await db.alerts.find_one(
        {"tenant_id": tenant_id, "type": atype, "target_id": target_id,
         "status": "open", "created_at": {"$gte": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()}},
        {"_id": 0},
    )
    if recent:
        return
    await db.alerts.insert_one({
        "id": new_id(), "tenant_id": tenant_id,
        "type": atype, "severity": severity,
        "target_id": target_id, "message": message, "meta": meta or {},
        "status": "open", "created_at": now_iso(),
    })


async def run_detection_for_tenant(tenant_id: str) -> dict:
    """Return count of alerts raised per rule."""
    rules = await _get_rules(tenant_id)
    raised = {"gps_deviation": 0, "idle": 0, "missed_task": 0,
              "manual_entry_ratio": 0}

    # 1. GPS deviation — staff location vs their in_progress task's customer GPS
    locs = await db.staff_tracking.find({"tenant_id": tenant_id}, {"_id": 0}).to_list(500)
    for loc in locs:
        task = await db.tasks.find_one(
            {"tenant_id": tenant_id, "assigned_staff_id": loc["staff_id"],
             "status": "in_progress"},
            {"_id": 0},
        )
        if not task or task.get("latitude") is None:
            continue
        d = _haversine_km(loc["latitude"], loc["longitude"],
                          task["latitude"], task["longitude"])
        if d > rules["gps_deviation_km"]:
            await _emit_alert(
                tenant_id, "fraud.gps_deviation", "high", loc["staff_id"],
                f"Staff {d:.2f}km from assigned task",
                {"distance_km": round(d, 2), "task_id": task["id"]},
            )
            raised["gps_deviation"] += 1

    # 2. Idle staff — on_duty but no recent location update or activity=idle
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=rules["idle_minutes"])
    for loc in locs:
        staff = await db.field_staff.find_one(
            {"id": loc["staff_id"], "tenant_id": tenant_id}, {"_id": 0}
        )
        if not staff or staff.get("status") != "on_duty":
            continue
        updated = loc.get("updated_at")
        if loc.get("activity") == "idle" or (
            updated and datetime.fromisoformat(updated) < cutoff
        ):
            await _emit_alert(
                tenant_id, "fraud.idle", "medium", loc["staff_id"],
                f"Staff idle for {rules['idle_minutes']}+ minutes",
                {"last_update": updated},
            )
            raised["idle"] += 1

    # 3. Missed task — past end_time + grace without completion
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    now_time = datetime.now(timezone.utc).strftime("%H:%M")
    tasks = await db.tasks.find(
        {"tenant_id": tenant_id, "date": today, "status": {"$in": ["pending", "in_progress"]}},
        {"_id": 0},
    ).to_list(2000)
    for t in tasks:
        end = t.get("end_time") or "23:59"
        if end < now_time:
            # compute grace
            try:
                eh, em = map(int, end.split(":"))
                end_dt = datetime.now(timezone.utc).replace(hour=eh, minute=em, second=0, microsecond=0)
                if datetime.now(timezone.utc) > end_dt + timedelta(minutes=rules["missed_task_grace_minutes"]):
                    await _emit_alert(
                        tenant_id, "fraud.missed_task", "medium", t["id"],
                        f"Task past end-time + {rules['missed_task_grace_minutes']}min grace",
                        {"customer": t.get("customer_name"), "end_time": end},
                    )
                    raised["missed_task"] += 1
            except Exception:
                pass

    # 4. Manual-entry ratio — if > threshold % of recent scans were manual
    recent_qr = await db.qr_bags.find(
        {"tenant_id": tenant_id, "status": {"$in": ["received", "processed"]}},
        {"_id": 0, "manual_flag": 1},
    ).limit(200).to_list(200)
    if len(recent_qr) >= 20:
        manual = sum(1 for q in recent_qr if q.get("manual_flag"))
        pct = manual / len(recent_qr) * 100
        if pct > rules["manual_entry_threshold_pct"]:
            await _emit_alert(
                tenant_id, "fraud.manual_entry_ratio", "high", "qr_system",
                f"Manual QR entry ratio {pct:.1f}% exceeds {rules['manual_entry_threshold_pct']}% threshold",
                {"pct": round(pct, 2), "sample": len(recent_qr)},
            )
            raised["manual_entry_ratio"] += 1
    return raised


# ---------- Endpoints ----------
@router.get("/fraud/rules")
async def get_rules(user: dict = Depends(get_current_user)):
    return await _get_rules(user["tenant_id"])


@router.put("/fraud/rules")
async def set_rules(body: RulesIn,
                    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW))):
    await db.fraud_rules.update_one(
        {"tenant_id": user["tenant_id"]},
        {"$set": {"tenant_id": user["tenant_id"], **body.model_dump()}},
        upsert=True,
    )
    await audit(user["tenant_id"], user["id"], "fraud.rules.update")
    return {"success": True}


@router.post("/fraud/run")
async def run_now(user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW))):
    raised = await run_detection_for_tenant(user["tenant_id"])
    await audit(user["tenant_id"], user["id"], "fraud.run", meta=raised)
    return {"raised": raised}


@router.get("/fraud/audit")
async def fraud_audit_stream(limit: int = 100,
                              user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW))):
    logs = await db.alerts.find(
        {"tenant_id": user["tenant_id"], "type": {"$regex": "^fraud\\."}},
        {"_id": 0},
    ).sort("created_at", -1).to_list(limit)
    return logs


# ---------- Background loop ----------
_loop_task = None


async def _background_loop():
    """Run detection for every tenant every 60 seconds."""
    while True:
        try:
            tenants = await db.tenants.find({}, {"_id": 0, "id": 1}).to_list(500)
            for t in tenants:
                try:
                    await run_detection_for_tenant(t["id"])
                except Exception as e:
                    print(f"[fraud] detection error tenant={t['id']}: {e}")
        except Exception as e:
            print(f"[fraud] loop error: {e}")
        await asyncio.sleep(60)


def start_background():
    global _loop_task
    if _loop_task is None or _loop_task.done():
        _loop_task = asyncio.create_task(_background_loop())


def stop_background():
    global _loop_task
    if _loop_task and not _loop_task.done():
        _loop_task.cancel()
