"""Iter 163 — Agent Push Alerts for URGENT customer SRs.

When a customer creates an URGENT or EMERGENCY service request from
the /me app, we don't want ops to be the bottleneck — the nearest
active field agent should get a push in real-time so they can accept
the job from the road. Once they tap "Accept" on their phone, the SR
flips to `SCHEDULED` with them assigned, before ops even open the
inbox panel.

Endpoints (staff-app / field-agent):
    POST /staff-app/push/register     — register FCM token
    POST /staff-app/push/unregister   — remove FCM token
    POST /staff-app/sr/{sr_id}/accept — accept an urgent SR from the alert

Called from:
    me_service_requests_routes.py → after SR insert if urgent
"""
from __future__ import annotations
import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from core import (db, new_id, now_iso, get_current_staff, require_roles,
                    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR,
                    ROLE_OFFICE, ROLE_OFFICE_NEW)
from routing_service import haversine_km, road_route
from fcm_push_routes import _fcm_send

log = logging.getLogger("rescigo.sr_alert")
router = APIRouter(tags=["sr-alerts"])

URGENT_PRIORITIES = {"URGENT", "EMERGENCY"}
_TOP_AGENT_CACHE_TTL = 30  # seconds


# ─── Pydantic ────────────────────────────────────────────────────
class StaffTokenBody(BaseModel):
    token: str
    device_name: Optional[str] = None
    platform: Optional[str] = None  # "android" · "ios" · "web"


# ─── Registration ────────────────────────────────────────────────
@router.post("/staff-app/push/register")
async def staff_push_register(body: StaffTokenBody,
                                staff: dict = Depends(get_current_staff)):
    if not body.token or len(body.token) < 10:
        raise HTTPException(422, "Invalid FCM token")
    now = now_iso()
    await db.fcm_tokens.update_one(
        {"tenant_id": staff["tenant_id"], "token": body.token},
        {"$set": {
            "tenant_id": staff["tenant_id"],
            "actor_type": "field_staff",
            "staff_id": staff["id"],
            "customer_id": None,
            "token": body.token,
            "device_name": body.device_name,
            "platform": body.platform or "android",
            "updated_at": now,
        },
         "$setOnInsert": {"id": new_id(), "created_at": now}},
        upsert=True,
    )
    return {"ok": True}


@router.post("/staff-app/push/unregister")
async def staff_push_unregister(body: StaffTokenBody,
                                  staff: dict = Depends(get_current_staff)):
    await db.fcm_tokens.delete_one({
        "tenant_id": staff["tenant_id"],
        "staff_id": staff["id"],
        "token": body.token,
    })
    return {"ok": True}


# ─── Accept from the push ────────────────────────────────────────
@router.post("/staff-app/sr/{sr_id}/accept")
async def staff_accept_urgent_sr(
    sr_id: str,
    staff: dict = Depends(get_current_staff),
):
    """Field agent accepts an urgent SR straight from the push. We
    assign them, flip status to SCHEDULED, and audit-log."""
    tid = staff["tenant_id"]
    sr = await db.service_requests.find_one(
        {"id": sr_id, "tenant_id": tid}, {"_id": 0},
    )
    if not sr:
        raise HTTPException(404, "Service request not found")
    if sr.get("assigned_staff_id") and sr["assigned_staff_id"] != staff["id"]:
        raise HTTPException(
            409,
            f"Already assigned to {sr.get('assigned_staff_name') or 'another agent'}",
        )
    now = now_iso()
    update = {
        "assigned_staff_id": staff["id"],
        "assigned_staff_name": staff.get("name"),
        "scheduled_date": (sr.get("scheduled_date")
                             or sr.get("preferred_date")
                             or datetime.now(timezone.utc).date().isoformat()),
        "scheduled_slot": (sr.get("scheduled_slot")
                             or sr.get("preferred_slot")),
        "status": "SCHEDULED" if sr.get("status") in ("NEW", "PENDING") else sr.get("status"),
        "accepted_at": now,
        "accepted_by_id": staff["id"],
        "accepted_by_name": staff.get("name"),
    }
    events = sr.get("events") or []
    events.append({
        "ts": now, "type": "accepted_by_agent",
        "actor": staff["id"], "actor_name": staff.get("name"),
        "source": "urgent_push",
    })
    update["events"] = events
    await db.service_requests.update_one(
        {"id": sr_id, "tenant_id": tid}, {"$set": update},
    )
    # Iter 164 — close out any pending alert log so the cascade
    # stops and the history panel shows the response time.
    alert = await db.sr_alert_log.find_one(
        {"sr_id": sr_id, "tenant_id": tid, "accepted_at": None},
        {"_id": 0, "id": 1, "ts": 1, "escalations": 1, "current_level": 1},
        sort=[("ts", -1)],
    )
    if alert:
        try:
            alert_ts = datetime.fromisoformat(alert["ts"].replace("Z", "+00:00"))
            response_seconds = round(
                (datetime.now(timezone.utc) - alert_ts).total_seconds(), 1
            )
        except Exception:  # noqa: BLE001
            response_seconds = None
        await db.sr_alert_log.update_one(
            {"id": alert["id"]},
            {"$set": {
                "accepted_at": now,
                "accepted_by_id": staff["id"],
                "accepted_by_name": staff.get("name"),
                "response_seconds": response_seconds,
                "accepted_at_level": alert.get("current_level") or 1,
                "cascade_ended_at": now,
                "cascade_ended_reason": "accepted",
                "final_level": alert.get("current_level") or 1,
            }},
        )
    return {"ok": True, "sr_id": sr_id, "status": update["status"]}


# ─── Alert dispatch ──────────────────────────────────────────────
async def _top_nearby_agents(sr: dict, tid: str, top_n: int = 3) -> list[dict]:
    """Reuse sr_inbox's logic (nearest active agent by road distance).
    Kept local so the /me SR create path doesn't take a hard dep on
    the whole ops module."""
    # Fresh field-staff pings
    from datetime import timedelta
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat()
    tracks = await db.staff_tracking.find(
        {"tenant_id": tid, "updated_at": {"$gte": cutoff}},
        {"_id": 0, "staff_id": 1, "latitude": 1, "longitude": 1, "updated_at": 1},
    ).to_list(500)
    if not tracks:
        return []
    ids = [t["staff_id"] for t in tracks if t.get("staff_id")]
    staff = {
        s["id"]: s
        for s in await db.field_staff.find(
            {"tenant_id": tid, "id": {"$in": ids}},
            {"_id": 0, "id": 1, "name": 1, "phone": 1, "status": 1},
        ).to_list(500)
    }
    # Extract SR/customer location
    lat = sr.get("lat") or sr.get("customer_lat")
    lng = sr.get("lng") or sr.get("customer_lng")
    if lat is None or lng is None:
        cust = await db.customers.find_one(
            {"id": sr.get("customer_id"), "tenant_id": tid},
            {"_id": 0, "last_location": 1, "location": 1, "lat": 1, "lng": 1},
        ) or {}
        ll = cust.get("last_location") or cust.get("location") or {}
        lat = ll.get("lat") or cust.get("lat")
        lng = ll.get("lng") or cust.get("lng")
    if lat is None or lng is None:
        # No GPS = we can't pick "nearest". Fall back to first available.
        candidates = [
            {"id": t["staff_id"], "name": staff.get(t["staff_id"], {}).get("name") or "",
              "road_km": None, "eta_min": None}
            for t in tracks[:top_n]
        ]
        return candidates
    lat = float(lat); lng = float(lng)
    ranked = []
    for t in tracks:
        try:
            slat = float(t["latitude"]); slng = float(t["longitude"])
        except (TypeError, ValueError, KeyError):
            continue
        s = staff.get(t.get("staff_id")) or {}
        d = haversine_km(lat, lng, slat, slng)
        if d > 15:  # broader radius for push (15 km) since they might drive over
            continue
        ranked.append({
            "id": t["staff_id"], "name": s.get("name") or t["staff_id"],
            "lat": slat, "lng": slng, "radial_km": round(d, 2),
        })
    ranked.sort(key=lambda x: x["radial_km"])
    ranked = ranked[:top_n]
    # Road distance for the shortlist
    routes = await asyncio.gather(*[
        road_route(a["lat"], a["lng"], lat, lng) for a in ranked
    ], return_exceptions=True)
    for a, r in zip(ranked, routes):
        if isinstance(r, dict):
            a["road_km"] = r["distance_km"]
            a["eta_min"] = r["duration_min"]
    ranked.sort(key=lambda x: x.get("road_km") or x["radial_km"])
    return ranked


async def _push_to_agent(sr: dict, agent: dict, tid: str, level: int) -> int:
    """Send the FCM push to a single agent. Returns push_count actually
    sent (0 if the agent has no registered tokens)."""
    tokens = await db.fcm_tokens.find(
        {"tenant_id": tid, "actor_type": "field_staff", "staff_id": agent["id"]},
        {"_id": 0, "token": 1},
    ).to_list(20)
    if not tokens:
        log.info("URGENT %s picked agent %s (L%d) but no FCM token",
                  sr.get("request_no"), agent["id"], level)
        return 0
    prefix = "URGENT" if level == 1 else f"URGENT · Escalated L{level}"
    title = f"{prefix} · {sr.get('service_category') or 'Service'} request"
    km = agent.get("road_km") or agent.get("radial_km") or "?"
    eta = agent.get("eta_min")
    body = (f"{sr.get('customer_name') or 'A customer'} · {sr.get('customer_phone') or ''}"
             f" · {km} km"
             + (f" · ~{round(eta)} min" if eta else "")
             + ". Tap to accept.")
    count = 0
    for tok in tokens:
        if _fcm_send(
            tok["token"], title, body,
            data={
                "kind": "urgent_sr",
                "escalation_level": str(level),
                "sr_id": sr.get("id") or "",
                "request_no": sr.get("request_no") or "",
                "customer_id": sr.get("customer_id") or "",
                "priority": (sr.get("priority") or "").upper(),
                "open_url": f"/staff-app/sr/{sr.get('id')}",
            },
        ):
            count += 1
    return count


async def _escalate_cascade(alert_id: str, sr_id: str, tid: str,
                              candidates: list, level: int,
                              delay_s: int = 60) -> None:
    """Iter 164 — if the current level's agent hasn't accepted within
    `delay_s`, push the next candidate. Chain-called from itself
    (level → level+1) until candidates are exhausted or the SR is
    accepted."""
    await asyncio.sleep(delay_s)
    # Check acceptance state
    sr = await db.service_requests.find_one(
        {"id": sr_id, "tenant_id": tid},
        {"_id": 0, "assigned_staff_id": 1, "status": 1, "accepted_at": 1},
    ) or {}
    if sr.get("accepted_at") or sr.get("assigned_staff_id"):
        # Someone accepted — cascade ends here.
        await db.sr_alert_log.update_one(
            {"id": alert_id},
            {"$set": {"cascade_ended_at": now_iso(),
                       "cascade_ended_reason": "accepted",
                       "final_level": level}},
        )
        log.info("URGENT %s accepted before L%d escalation",
                  sr_id, level + 1)
        return
    next_level = level + 1
    if next_level > len(candidates):
        await db.sr_alert_log.update_one(
            {"id": alert_id},
            {"$set": {"cascade_ended_at": now_iso(),
                       "cascade_ended_reason": "exhausted",
                       "final_level": level}},
        )
        log.warning("URGENT %s cascade exhausted after L%d — no agent accepted",
                     sr_id, level)
        return
    next_agent = candidates[next_level - 1]
    push_count = await _push_to_agent(sr, next_agent, tid, next_level)
    # Refetch full SR for the body — the small projection above lacks
    # customer name / phone.
    sr_full = await db.service_requests.find_one(
        {"id": sr_id, "tenant_id": tid}, {"_id": 0},
    ) or {}
    push_count = await _push_to_agent(sr_full, next_agent, tid, next_level)
    await db.sr_alert_log.update_one(
        {"id": alert_id},
        {"$push": {"escalations": {
            "level": next_level,
            "agent_id": next_agent["id"],
            "agent_name": next_agent.get("name"),
            "km": next_agent.get("road_km") or next_agent.get("radial_km"),
            "eta_min": next_agent.get("eta_min"),
            "push_count": push_count,
            "ts": now_iso(),
        }},
         "$set": {"current_level": next_level}},
    )
    # Recurse for the next hop.
    asyncio.create_task(_escalate_cascade(alert_id, sr_id, tid,
                                              candidates, next_level, delay_s))


async def notify_urgent_sr(sr: dict) -> dict:
    """Fire-and-forget push to the top nearby agent, with 60-second
    cascade to runners-up if nobody accepts. Never raises."""
    priority = (sr.get("priority") or "").upper()
    if priority not in URGENT_PRIORITIES:
        return {"skipped": "not_urgent"}
    tid = sr.get("tenant_id")
    if not tid:
        return {"skipped": "no_tenant"}
    try:
        candidates = await _top_nearby_agents(sr, tid, top_n=3)
    except Exception as e:  # noqa: BLE001
        log.exception("nearby-agent lookup failed: %s", e)
        return {"skipped": "lookup_error", "error": str(e)[:200]}
    if not candidates:
        return {"skipped": "no_active_agents"}
    top = candidates[0]
    push_count = await _push_to_agent(sr, top, tid, level=1)
    # Insert the alert log FIRST so escalate_cascade has an id to update.
    alert_id = new_id()
    await db.sr_alert_log.insert_one({
        "id": alert_id,
        "tenant_id": tid,
        "sr_id": sr.get("id"),
        "request_no": sr.get("request_no"),
        "customer_id": sr.get("customer_id"),
        "customer_name": sr.get("customer_name"),
        "priority": priority,
        "candidates": [{"id": c["id"], "name": c.get("name"),
                         "km": c.get("road_km") or c.get("radial_km"),
                         "eta_min": c.get("eta_min")}
                        for c in candidates],
        "escalations": [{
            "level": 1,
            "agent_id": top["id"],
            "agent_name": top.get("name"),
            "km": top.get("road_km") or top.get("radial_km"),
            "eta_min": top.get("eta_min"),
            "push_count": push_count,
            "ts": now_iso(),
        }],
        "current_level": 1,
        "final_level": None,
        "accepted_at": None,
        "accepted_by_id": None,
        "accepted_by_name": None,
        "response_seconds": None,
        "cascade_ended_at": None,
        "cascade_ended_reason": None,
        "ts": now_iso(),
    })
    # Schedule the 60-second cascade check.
    if len(candidates) > 1:
        asyncio.create_task(_escalate_cascade(
            alert_id, sr.get("id"), tid, candidates, level=1, delay_s=60,
        ))
    return {
        "alert_id": alert_id,
        "top_agent_id": top["id"],
        "top_agent_name": top.get("name"),
        "push_count": push_count,
        "candidate_count": len(candidates),
    }


# ─── History for the ops panel ───────────────────────────────────
@router.get("/operations/sr-alerts/history")
async def sr_alert_history(
    days: int = 7,
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN,
                                          ROLE_MANAGER, ROLE_COORDINATOR,
                                          ROLE_OFFICE, ROLE_OFFICE_NEW)),
):
    """Iter 164 — audit trail for the Push Alert History panel.
    Every URGENT SR ever pushed, plus per-alert timeline and computed
    response-time percentiles per agent."""
    from datetime import timedelta
    tid = user["tenant_id"]
    days = max(1, min(int(days or 7), 90))
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows = await db.sr_alert_log.find(
        {"tenant_id": tid, "ts": {"$gte": since}},
        {"_id": 0},
    ).sort("ts", -1).to_list(500)
    # Per-agent stats (from the accepted alerts)
    per_agent: dict = {}
    accepted = 0
    exhausted = 0
    pending = 0
    for r in rows:
        if r.get("accepted_at"):
            accepted += 1
            aid = r.get("accepted_by_id"); aname = r.get("accepted_by_name")
            secs = r.get("response_seconds")
            if aid and secs is not None:
                s = per_agent.setdefault(aid, {
                    "id": aid, "name": aname or aid,
                    "accepted": 0, "total_seconds": 0, "fastest_s": None,
                })
                s["accepted"] += 1
                s["total_seconds"] += secs
                s["fastest_s"] = secs if s["fastest_s"] is None else min(s["fastest_s"], secs)
        elif r.get("cascade_ended_reason") == "exhausted":
            exhausted += 1
        else:
            pending += 1
    stats = []
    for s in per_agent.values():
        avg = round(s["total_seconds"] / max(s["accepted"], 1), 1)
        stats.append({
            "id": s["id"], "name": s["name"],
            "accepted": s["accepted"],
            "avg_response_s": avg,
            "fastest_s": s["fastest_s"],
        })
    stats.sort(key=lambda x: x["accepted"], reverse=True)
    return {
        "since": since,
        "days": days,
        "total_alerts": len(rows),
        "accepted": accepted,
        "exhausted": exhausted,
        "pending": pending,
        "agent_stats": stats,
        "alerts": rows,
    }
