"""Dashboard KPIs + Audit Logs viewer / analytics / exports."""
from __future__ import annotations

import re
import csv
from core import SafeCsvWriter
import io
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from core import (
    db, get_current_user, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
)

router = APIRouter(tags=["dashboard"])

ADMIN_DEP = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)

# Gap (minutes) above which we count a user as "inactive" between two events
INACTIVE_GAP_MIN = 30
# When a gap is small, treat it as time-spent attributed to the prior action.
SESSION_GAP_CAP_MIN = 30


# ============================================================
# Dashboard KPIs (unchanged)
# ============================================================
@router.get("/dashboard/kpis")
async def kpis(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    total_customers = await db.customers.count_documents({"tenant_id": tid})
    pending_customers = await db.customers.count_documents(
        {"tenant_id": tid, "status": "pending"})
    approved_customers = await db.customers.count_documents(
        {"tenant_id": tid, "status": "approved"})
    locations = await db.locations.count_documents({"tenant_id": tid})
    zones = await db.health_zones.count_documents({"tenant_id": tid})
    drop_points = await db.drop_locations.count_documents({"tenant_id": tid})
    staff = await db.users.count_documents({"tenant_id": tid})
    waste_types = await db.waste_types.count_documents({"tenant_id": tid})
    audit_today = await db.audit_logs.count_documents({"tenant_id": tid})
    by_status = [
        {"name": "Approved", "value": approved_customers},
        {"name": "Pending", "value": pending_customers},
        {"name": "Rejected",
         "value": await db.customers.count_documents(
             {"tenant_id": tid, "status": "rejected"})},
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


# ============================================================
# Audit Log filtering helpers
# ============================================================
def _parse_iso(value: Optional[str]) -> Optional[str]:
    """Accept YYYY-MM-DD or full ISO; returns the canonical ISO string or None."""
    if not value:
        return None
    try:
        if len(value) == 10:
            datetime.strptime(value, "%Y-%m-%d")
            return value
        # full ISO
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.isoformat()
    except (ValueError, TypeError):
        raise HTTPException(400, f"Invalid date: {value}")


async def _build_query(
    tenant_id: str,
    action: Optional[str],
    user_id: Optional[str],
    from_date: Optional[str],
    to_date: Optional[str],
) -> dict:
    q: dict = {"tenant_id": tenant_id}
    if action:
        q["action"] = {"$regex": re.escape(action), "$options": "i"}
    if user_id:
        q["user_id"] = user_id
    ts: dict = {}
    fd = _parse_iso(from_date)
    td = _parse_iso(to_date)
    if fd:
        # day-only → start of day UTC
        ts["$gte"] = (fd + "T00:00:00+00:00") if len(fd) == 10 else fd
    if td:
        ts["$lte"] = (td + "T23:59:59+00:00") if len(td) == 10 else td
    if ts:
        q["timestamp"] = ts
    return q


async def _enrich_actors(rows: list[dict]) -> list[dict]:
    user_ids = list({r.get("user_id") for r in rows if r.get("user_id")})
    umap: dict[str, dict] = {}
    if user_ids:
        async for u in db.users.find(
            {"id": {"$in": user_ids}},
            {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1},
        ):
            umap[u["id"]] = {**u, "_kind": "user"}
        # Iter 138 — audit actor rendering used to fall back to the raw
        # user UUID when the actor wasn't in db.users (customers on
        # /me, field staff on /staff-app, public-facing endpoints).
        # Look up the remaining ids in customers + field_staff so the
        # UI always shows a readable name.
        missing = [uid for uid in user_ids if uid not in umap]
        if missing:
            async for c in db.customers.find(
                {"id": {"$in": missing}},
                {"_id": 0, "id": 1, "name": 1, "email": 1, "phone": 1},
            ):
                umap[c["id"]] = {
                    "id": c["id"],
                    "name": c.get("name") or c.get("phone") or "",
                    "email": c.get("email") or c.get("phone") or "",
                    "role": "customer",
                    "_kind": "customer",
                }
            still_missing = [uid for uid in user_ids if uid not in umap]
            if still_missing:
                async for fs in db.field_staff.find(
                    {"id": {"$in": still_missing}},
                    {"_id": 0, "id": 1, "name": 1, "email": 1, "phone": 1},
                ):
                    umap[fs["id"]] = {
                        "id": fs["id"],
                        "name": fs.get("name") or fs.get("phone") or "",
                        "email": fs.get("email") or fs.get("phone") or "",
                        "role": "field_staff",
                        "_kind": "field_staff",
                    }
    for r in rows:
        u = umap.get(r.get("user_id")) or {}
        # Special "public" actor for self-register endpoints.
        raw_uid = r.get("user_id") or ""
        if not u and raw_uid == "public":
            r["actor"] = "Public"
            r["actor_email"] = ""
            r["actor_role"] = "public"
            continue
        r["actor"] = u.get("name") or raw_uid
        r["actor_email"] = u.get("email", "")
        r["actor_role"] = u.get("role", "")
    return rows


# ============================================================
# Audit Logs · list (filtered)
# ============================================================
@router.get("/audit-logs")
async def list_audit(
    limit: int = Query(300, le=2000),
    action: Optional[str] = None,
    user_id: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    user: dict = Depends(ADMIN_DEP),
):
    q = await _build_query(user["tenant_id"], action, user_id,
                            from_date, to_date)
    total = await db.audit_logs.count_documents(q)
    rows = await db.audit_logs.find(q, {"_id": 0}) \
        .sort("timestamp", -1).to_list(limit)
    rows = await _enrich_actors(rows)
    return {"total": total, "returned": len(rows), "rows": rows}


# ============================================================
# Audit Logs · distinct actors (for the user filter dropdown)
# ============================================================
@router.get("/audit-logs/actors")
async def list_actors(user: dict = Depends(ADMIN_DEP)):
    pipe = [
        {"$match": {"tenant_id": user["tenant_id"], "user_id": {"$ne": None}}},
        {"$group": {"_id": "$user_id", "events": {"$sum": 1},
                     "last": {"$max": "$timestamp"}}},
        {"$sort": {"events": -1}},
        {"$limit": 500},
    ]
    rows = await db.audit_logs.aggregate(pipe).to_list(500)
    user_ids = [r["_id"] for r in rows if r.get("_id")]
    umap: dict[str, dict] = {}
    if user_ids:
        async for u in db.users.find(
            {"id": {"$in": user_ids}},
            {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1},
        ):
            umap[u["id"]] = u
        # Fall back to customer + field_staff collections (Iter 138)
        missing = [uid for uid in user_ids if uid not in umap]
        if missing:
            async for c in db.customers.find(
                {"id": {"$in": missing}},
                {"_id": 0, "id": 1, "name": 1, "email": 1, "phone": 1},
            ):
                umap[c["id"]] = {
                    "name": c.get("name") or c.get("phone") or "",
                    "email": c.get("email") or c.get("phone") or "",
                    "role": "customer",
                }
            still_missing = [uid for uid in user_ids if uid not in umap]
            if still_missing:
                async for fs in db.field_staff.find(
                    {"id": {"$in": still_missing}},
                    {"_id": 0, "id": 1, "name": 1, "email": 1, "phone": 1},
                ):
                    umap[fs["id"]] = {
                        "name": fs.get("name") or fs.get("phone") or "",
                        "email": fs.get("email") or fs.get("phone") or "",
                        "role": "field_staff",
                    }
    out = []
    for r in rows:
        uid = r["_id"]
        u = umap.get(uid) or {}
        out.append({
            "user_id": uid,
            "name": u.get("name") or uid,
            "email": u.get("email", ""),
            "role": u.get("role", ""),
            "events": r["events"],
            "last": r.get("last", ""),
        })
    return out


# ============================================================
# Audit Logs · analytics (per filter window)
# ============================================================
def _ts_minutes(a: str, b: str) -> float:
    """Return minutes between two ISO timestamp strings (b - a)."""
    try:
        da = datetime.fromisoformat(a.replace("Z", "+00:00"))
        db_ = datetime.fromisoformat(b.replace("Z", "+00:00"))
        return abs((db_ - da).total_seconds()) / 60.0
    except Exception:  # noqa: BLE001
        return 0.0


def _compute_user_metrics(events: list[dict]) -> dict:
    """events sorted ASC by timestamp for a single user.

    Returns: {events_count, first, last, active_minutes,
              inactive_minutes, inactive_periods[], action_durations{} }
    """
    if not events:
        return {"events_count": 0, "first": "", "last": "",
                "active_minutes": 0.0, "inactive_minutes": 0.0,
                "inactive_periods": [], "action_durations": {}}
    first = events[0].get("timestamp", "")
    last = events[-1].get("timestamp", "")
    active = 0.0
    inactive = 0.0
    inactive_periods: list[dict] = []
    action_durations: dict[str, float] = {}
    for i in range(1, len(events)):
        prev = events[i - 1]
        curr = events[i]
        gap = _ts_minutes(prev.get("timestamp", ""), curr.get("timestamp", ""))
        if gap >= INACTIVE_GAP_MIN:
            inactive += gap
            inactive_periods.append({
                "from": prev.get("timestamp", ""),
                "to": curr.get("timestamp", ""),
                "minutes": round(gap, 1),
                "after_action": prev.get("action", ""),
            })
        else:
            spent = min(gap, SESSION_GAP_CAP_MIN)
            active += spent
            a = prev.get("action") or "unknown"
            action_durations[a] = action_durations.get(a, 0.0) + spent
    return {
        "events_count": len(events),
        "first": first,
        "last": last,
        "active_minutes": round(active, 1),
        "inactive_minutes": round(inactive, 1),
        "inactive_periods": inactive_periods[-10:],  # last 10 gaps
        "action_durations": action_durations,
    }


@router.get("/audit-logs/analytics")
async def audit_analytics(
    action: Optional[str] = None,
    user_id: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    user: dict = Depends(ADMIN_DEP),
):
    q = await _build_query(user["tenant_id"], action, user_id,
                            from_date, to_date)

    rows = await db.audit_logs.find(
        q, {"_id": 0, "user_id": 1, "action": 1,
             "timestamp": 1, "target": 1}) \
        .sort("timestamp", 1).to_list(20000)

    # By-user grouping
    by_user_events: dict[str, list[dict]] = {}
    for r in rows:
        uid = r.get("user_id") or "anonymous"
        by_user_events.setdefault(uid, []).append(r)

    user_ids = [uid for uid in by_user_events if uid != "anonymous"]
    umap: dict[str, dict] = {}
    if user_ids:
        async for u in db.users.find(
            {"id": {"$in": user_ids}},
            {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1},
        ):
            umap[u["id"]] = u

    # Per-user rollup
    per_user = []
    total_active = 0.0
    total_inactive = 0.0
    total_inactive_count = 0
    global_action_durations: dict[str, float] = {}
    for uid, evts in by_user_events.items():
        m = _compute_user_metrics(evts)
        u = umap.get(uid) or {}
        for a, mins in m["action_durations"].items():
            global_action_durations[a] = global_action_durations.get(a, 0.0) + mins
        total_active += m["active_minutes"]
        total_inactive += m["inactive_minutes"]
        total_inactive_count += len(m["inactive_periods"])
        per_user.append({
            "user_id": uid,
            "name": u.get("name") or uid,
            "email": u.get("email", ""),
            "role": u.get("role", ""),
            "events_count": m["events_count"],
            "first": m["first"],
            "last": m["last"],
            "active_minutes": m["active_minutes"],
            "inactive_minutes": m["inactive_minutes"],
            "inactive_periods": m["inactive_periods"],
            "top_actions": sorted(
                m["action_durations"].items(),
                key=lambda x: x[1], reverse=True)[:5],
        })
    per_user.sort(key=lambda r: r["events_count"], reverse=True)

    # Action / "page" frequencies
    action_counts: dict[str, int] = {}
    for r in rows:
        a = r.get("action") or "unknown"
        action_counts[a] = action_counts.get(a, 0) + 1
    top_visited = sorted(
        action_counts.items(), key=lambda x: x[1], reverse=True)[:15]
    most_spent = sorted(
        global_action_durations.items(), key=lambda x: x[1], reverse=True)[:15]

    # All inactive periods (across users), most recent first
    all_inactive: list[dict] = []
    for u in per_user:
        for p in u["inactive_periods"]:
            all_inactive.append({**p, "user": u["name"], "email": u["email"]})
    all_inactive.sort(key=lambda x: x.get("to", ""), reverse=True)

    return {
        "totals": {
            "total_activities": len(rows),
            "distinct_users": len(by_user_events),
            "active_minutes": round(total_active, 1),
            "inactive_minutes": round(total_inactive, 1),
            "inactive_periods_count": total_inactive_count,
            "distinct_actions": len(action_counts),
        },
        "per_user": per_user,
        "top_visited": [{"action": a, "count": c} for a, c in top_visited],
        "most_spent": [
            {"action": a, "minutes": round(m, 1)} for a, m in most_spent
        ],
        "inactive_periods": all_inactive[:50],
    }


# ============================================================
# Audit Logs · CSV / PDF export
# ============================================================
@router.get("/audit-logs/export.csv")
async def export_audit_csv(
    action: Optional[str] = None,
    user_id: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    user: dict = Depends(ADMIN_DEP),
):
    q = await _build_query(user["tenant_id"], action, user_id,
                            from_date, to_date)
    rows = await db.audit_logs.find(q, {"_id": 0}) \
        .sort("timestamp", -1).to_list(20000)
    rows = await _enrich_actors(rows)

    buf = io.StringIO()
    w = SafeCsvWriter(buf)
    w.writerow(["Timestamp", "Action", "Actor", "Actor Email",
                 "Target", "IP", "Meta"])
    for r in rows:
        w.writerow([
            r.get("timestamp", ""),
            r.get("action", ""),
            r.get("actor", ""),
            r.get("actor_email", ""),
            r.get("target", ""),
            r.get("ip", ""),
            str(r.get("meta") or ""),
        ])
    buf.seek(0)
    fname = f"audit-logs-{datetime.now(timezone.utc).strftime('%Y%m%d')}.csv"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/audit-logs/export.pdf")
async def export_audit_pdf(
    action: Optional[str] = None,
    user_id: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    user: dict = Depends(ADMIN_DEP),
):
    """Premium audit-trail PDF: cover meta-block + paginated table +
    analytics summary."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.colors import HexColor
    from reportlab.pdfgen import canvas

    q = await _build_query(user["tenant_id"], action, user_id,
                            from_date, to_date)
    rows = await db.audit_logs.find(q, {"_id": 0}) \
        .sort("timestamp", -1).to_list(20000)
    rows = await _enrich_actors(rows)

    # Inline analytics summary
    sorted_asc = sorted(rows, key=lambda r: r.get("timestamp", ""))
    by_user_events: dict[str, list[dict]] = {}
    for r in sorted_asc:
        by_user_events.setdefault(
            r.get("user_id") or "anonymous", []).append(r)
    total_active = total_inactive = 0.0
    inactive_count = 0
    action_counts: dict[str, int] = {}
    for evs in by_user_events.values():
        m = _compute_user_metrics(evs)
        total_active += m["active_minutes"]
        total_inactive += m["inactive_minutes"]
        inactive_count += len(m["inactive_periods"])
    for r in rows:
        a = r.get("action") or "unknown"
        action_counts[a] = action_counts.get(a, 0) + 1
    top = sorted(action_counts.items(),
                  key=lambda x: x[1], reverse=True)[:8]

    buf = io.BytesIO()
    page_w, page_h = A4
    c = canvas.Canvas(buf, pagesize=A4)
    accent = HexColor("#2D5A27")
    ink = HexColor("#1A1A1A")
    sub = HexColor("#5C5A55")

    def header(page_no: int):
        c.setFillColor(accent)
        c.rect(0, page_h - 18 * mm, page_w, 18 * mm, stroke=0, fill=1)
        c.setFillColorRGB(1, 1, 1)
        c.setFont("Helvetica-Bold", 11)
        c.drawString(14 * mm, page_h - 8 * mm, "Audit Trail Report")
        c.setFont("Helvetica", 8)
        rng = f"{from_date or 'beginning'} → {to_date or 'now'}"
        c.drawString(14 * mm, page_h - 13 * mm, f"Period: {rng}")
        c.setFont("Helvetica", 7)
        c.drawRightString(page_w - 14 * mm, page_h - 13 * mm,
                           f"Page {page_no}")

    def cover_meta():
        y = page_h - 26 * mm
        c.setFillColor(ink)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(14 * mm, y, "Filters")
        c.setFillColor(sub)
        c.setFont("Helvetica", 8)
        y -= 5 * mm
        c.drawString(14 * mm, y,
                      f"Action: {action or '—'}   "
                      f"User: {user_id or 'all users'}   "
                      f"From: {from_date or '—'}   "
                      f"To: {to_date or '—'}")
        y -= 9 * mm
        c.setFillColor(ink)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(14 * mm, y, "Summary")
        y -= 6 * mm
        c.setFillColor(sub)
        c.setFont("Helvetica", 8)
        c.drawString(14 * mm, y,
                      f"Total activities: {len(rows)}   "
                      f"Distinct users: {len(by_user_events)}   "
                      f"Active: {round(total_active,1)} min   "
                      f"Inactive: {round(total_inactive,1)} min   "
                      f"Inactive periods (>{INACTIVE_GAP_MIN}m): {inactive_count}")
        y -= 9 * mm
        c.setFillColor(ink)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(14 * mm, y, "Top actions")
        y -= 5 * mm
        c.setFillColor(sub)
        c.setFont("Helvetica", 8)
        for a, cnt in top:
            c.drawString(16 * mm, y, f"• {a}")
            c.drawRightString(110 * mm, y, str(cnt))
            y -= 4 * mm
        y -= 2 * mm
        return y - 3 * mm

    def table_header(y: float):
        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", 7.5)
        c.drawString(14 * mm, y, "TIMESTAMP")
        c.drawString(54 * mm, y, "ACTION")
        c.drawString(98 * mm, y, "ACTOR")
        c.drawString(140 * mm, y, "TARGET")
        c.setStrokeColor(accent)
        c.setLineWidth(0.4)
        c.line(14 * mm, y - 1.5, page_w - 14 * mm, y - 1.5)
        c.setFillColor(ink)
        c.setFont("Helvetica", 7)
        return y - 5 * mm

    page_no = 1
    header(page_no)
    y = cover_meta()
    y = table_header(y)
    for r in rows:
        if y < 18 * mm:
            c.setFillColor(sub)
            c.setFont("Helvetica-Oblique", 6.5)
            c.drawCentredString(page_w / 2, 10 * mm,
                                 "Confidential · tamper-evident audit trail")
            c.showPage()
            page_no += 1
            header(page_no)
            y = page_h - 26 * mm
            y = table_header(y)
        ts = (r.get("timestamp") or "")[:19].replace("T", " ")
        c.drawString(14 * mm, y, ts)
        c.drawString(54 * mm, y, (r.get("action") or "")[:26])
        c.drawString(98 * mm, y, (r.get("actor") or "")[:24])
        c.drawString(140 * mm, y, str(r.get("target") or "")[:32])
        y -= 4.2 * mm
    c.setFillColor(sub)
    c.setFont("Helvetica-Oblique", 6.5)
    c.drawCentredString(page_w / 2, 10 * mm,
                         "Confidential · tamper-evident audit trail")
    c.save()

    fname = f"audit-logs-{datetime.now(timezone.utc).strftime('%Y%m%d')}.pdf"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
