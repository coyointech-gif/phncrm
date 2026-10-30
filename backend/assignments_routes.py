"""Iter 165 — Operations · Field/Office Staff Assignment Matrix.

Persistent assignment model:
  customers.responsible_field_staff_id / name
  customers.responsible_office_staff_id / name
  customers.assigned_vehicle_id / no
  customers.service_days: ["mon","tue",...]

Temporary overrides live in `customer_assignments_temp` and take
precedence over the permanent fields for the covered service date.
A daily 00:05 sweep marks past overrides as expired.

Every change lands in `assignment_history` for the audit trail.
"""
from __future__ import annotations
from core import SafeCsvWriter
import re
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional, List, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import (db, audit, new_id, now_iso, get_current_user, require_roles,
                    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR,
                    ROLE_OFFICE, ROLE_OFFICE_NEW)
from routing_service import road_route, haversine_km

log = logging.getLogger("rescigo.assignments")
router = APIRouter(tags=["assignments"])

OPS_ROLES = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
              ROLE_COORDINATOR, ROLE_OFFICE, ROLE_OFFICE_NEW)

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


# ─── Pydantic ────────────────────────────────────────────────────
class BulkAssignIn(BaseModel):
    customer_ids: List[str] = Field(min_length=1)
    responsible_field_staff_id: Optional[str] = None
    responsible_office_staff_id: Optional[str] = None
    assigned_vehicle_id: Optional[str] = None
    service_days: List[str] = []   # subset of DAYS
    reason: Optional[str] = None


class ReassignIn(BaseModel):
    customer_id: str
    kind: Literal["temporary", "permanent"]
    responsible_field_staff_id: Optional[str] = None
    responsible_office_staff_id: Optional[str] = None
    service_request_id: Optional[str] = None
    apply_date: Optional[str] = None  # YYYY-MM-DD, required for temp
    reason: str = Field(min_length=3)


class BuildRouteIn(BaseModel):
    field_staff_id: Optional[str] = None
    vehicle_id: Optional[str] = None
    day_of_week: Optional[str] = None
    date: str  # target date YYYY-MM-DD
    customer_ids: List[str] = Field(min_length=1)  # customer picks after uncheck
    # Iter 167 — also create Service Requests for every picked
    # customer so the field agent's queue reflects real SRs, not
    # just anonymous "visit tasks".
    create_service_requests: bool = False
    sr_category: Optional[str] = "route_visit"
    # Iter 168 — start location for the nearest-neighbour anchor.
    # If start_lat + start_lng are provided, they win over the field
    # staff's last GPS ping. `start_label` is stored on each task/SR
    # so the field agent sees "starts from Aluva godown" etc.
    start_lat: Optional[float] = None
    start_lng: Optional[float] = None
    start_label: Optional[str] = None


# ─── Helpers ─────────────────────────────────────────────────────
async def _log_history(tid: str, customer_id: str, actor: dict,
                        kind: str, before: dict, after: dict,
                        reason: str = None, sr_id: str = None,
                        apply_date: str = None):
    await db.assignment_history.insert_one({
        "id": new_id(), "tenant_id": tid,
        "customer_id": customer_id,
        "kind": kind,  # bulk_assign · permanent · temporary · temp_expired
        "before": before, "after": after,
        "reason": reason,
        "service_request_id": sr_id,
        "apply_date": apply_date,
        "changed_by": actor.get("id"),
        "changed_by_name": actor.get("name") or actor.get("email"),
        "ts": now_iso(),
    })


async def _snapshot_customer(cust: dict) -> dict:
    return {
        "field_staff_id": cust.get("responsible_field_staff_id"),
        "field_staff_name": cust.get("responsible_field_staff_name"),
        "office_staff_id": cust.get("responsible_office_staff_id"),
        "office_staff_name": cust.get("responsible_office_staff_name"),
        "vehicle_id": cust.get("assigned_vehicle_id"),
        "vehicle_no": cust.get("assigned_vehicle_no"),
        "service_days": cust.get("service_days") or [],
    }


# ─── Bulk assign ─────────────────────────────────────────────────
@router.post("/operations/assignments/bulk")
async def bulk_assign(body: BulkAssignIn,
                        user: dict = Depends(require_roles(*OPS_ROLES))):
    tid = user["tenant_id"]
    for d in body.service_days:
        if d not in DAYS:
            raise HTTPException(422, f"Invalid day: {d}")
    # Fetch names of staff/vehicle for denormalised storage.
    field_name = office_name = vehicle_no = None
    if body.responsible_field_staff_id:
        s = await db.field_staff.find_one(
            {"id": body.responsible_field_staff_id, "tenant_id": tid},
            {"_id": 0, "name": 1})
        if not s: raise HTTPException(404, "Field staff not found")
        field_name = s.get("name")
    if body.responsible_office_staff_id:
        s = await db.users.find_one(
            {"id": body.responsible_office_staff_id, "tenant_id": tid},
            {"_id": 0, "name": 1, "email": 1})
        if not s: raise HTTPException(404, "Office staff not found")
        office_name = s.get("name") or s.get("email")
    if body.assigned_vehicle_id:
        v = await db.vehicles.find_one(
            {"id": body.assigned_vehicle_id, "tenant_id": tid},
            {"_id": 0, "vehicle_no": 1, "registration_no": 1, "number": 1})
        if not v: raise HTTPException(404, "Vehicle not found")
        vehicle_no = v.get("vehicle_no") or v.get("registration_no") or v.get("number")

    # Build the $set dict — only include fields the caller actually
    # supplied so ops can bulk-set vehicle without wiping staff.
    set_doc = {"updated_at": now_iso()}
    if body.responsible_field_staff_id is not None:
        set_doc["responsible_field_staff_id"] = body.responsible_field_staff_id
        set_doc["responsible_field_staff_name"] = field_name
    if body.responsible_office_staff_id is not None:
        set_doc["responsible_office_staff_id"] = body.responsible_office_staff_id
        set_doc["responsible_office_staff_name"] = office_name
    if body.assigned_vehicle_id is not None:
        set_doc["assigned_vehicle_id"] = body.assigned_vehicle_id
        set_doc["assigned_vehicle_no"] = vehicle_no
    if body.service_days:
        set_doc["service_days"] = body.service_days

    # Snapshot BEFORE, write, then log.
    befores = {}
    async for c in db.customers.find(
        {"tenant_id": tid, "id": {"$in": body.customer_ids}},
        {"_id": 0, "id": 1, "responsible_field_staff_id": 1,
          "responsible_field_staff_name": 1,
          "responsible_office_staff_id": 1,
          "responsible_office_staff_name": 1,
          "assigned_vehicle_id": 1, "assigned_vehicle_no": 1,
          "service_days": 1},
    ):
        befores[c["id"]] = await _snapshot_customer(c)
    result = await db.customers.update_many(
        {"tenant_id": tid, "id": {"$in": body.customer_ids}},
        {"$set": set_doc},
    )
    # History rows (fire-and-forget style — one per customer).
    after = {
        "field_staff_id": body.responsible_field_staff_id,
        "field_staff_name": field_name,
        "office_staff_id": body.responsible_office_staff_id,
        "office_staff_name": office_name,
        "vehicle_id": body.assigned_vehicle_id,
        "vehicle_no": vehicle_no,
        "service_days": body.service_days,
    }
    for cid, before in befores.items():
        await _log_history(tid, cid, user, "bulk_assign", before, after,
                             reason=body.reason)
    return {"updated": result.modified_count, "customer_count": len(body.customer_ids)}


# ─── Matrix / filter list ────────────────────────────────────────
@router.get("/operations/assignments/matrix")
async def matrix(
    district_id: Optional[str] = None,
    lsgd_id: Optional[str] = None,
    ward_id: Optional[str] = None,
    health_zone_id: Optional[str] = None,
    field_staff_id: Optional[str] = None,
    office_staff_id: Optional[str] = None,
    vehicle_id: Optional[str] = None,
    day: Optional[str] = None,
    unassigned: bool = False,
    q: Optional[str] = None,
    limit: int = 5000,
    user: dict = Depends(require_roles(*OPS_ROLES)),
):
    tid = user["tenant_id"]
    # Iter 175 — cap raised from 500 → 5000 (max 20 000) so the
    # Assign-Staff module shows every registered customer instead of
    # silently truncating. `q` search / district / LSGD / ward filters
    # already keep result sets modest.
    limit = min(max(int(limit), 1), 20000)
    query: dict = {"tenant_id": tid}
    if district_id:      query["district_id"] = district_id
    if lsgd_id:          query["lsgd_id"] = lsgd_id
    if ward_id:          query["ward_id"] = ward_id
    if health_zone_id:   query["health_zone_id"] = health_zone_id
    if field_staff_id:   query["responsible_field_staff_id"] = field_staff_id
    if office_staff_id:  query["responsible_office_staff_id"] = office_staff_id
    if vehicle_id:       query["assigned_vehicle_id"] = vehicle_id
    if day:              query["service_days"] = day
    if unassigned:
        query["$or"] = [
            {"responsible_field_staff_id": {"$in": [None, ""]}},
            {"responsible_field_staff_id": {"$exists": False}},
        ]
    if q and q.strip():
        # Iter 167 — customer search across name / phone / code. Uses a
        # case-insensitive regex prefix so typing 3 chars is fast.
        import re
        rx = re.compile(re.escape(q.strip()), re.IGNORECASE)
        query["$and"] = query.get("$and", []) + [{"$or": [
            {"name": rx}, {"phone": rx},
            {"customer_code": rx}, {"code": rx},
        ]}]
    rows = await db.customers.find(
        query,
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1,
          "priority_tier": 1, "district_id": 1, "lsgd_id": 1, "ward_id": 1,
          "health_zone_id": 1, "responsible_field_staff_id": 1,
          "responsible_field_staff_name": 1, "responsible_office_staff_id": 1,
          "responsible_office_staff_name": 1, "assigned_vehicle_id": 1,
          "assigned_vehicle_no": 1, "service_days": 1, "location": 1,
          "last_location": 1, "lat": 1, "lng": 1,
          # Iter 180 — extra fields for the Customer Roster tab so the
          # roster can render GPS status, package + service status in
          # one round-trip.
          "latitude": 1, "longitude": 1, "package_id": 1,
          "package_name": 1, "status": 1, "address": 1},
    ).limit(limit).to_list(limit)
    # Iter 180.1 — resolve package_name for rows that only carry package_id
    # (676 customers had id but no cached name).
    missing = {r.get("package_id") for r in rows
                if r.get("package_id") and not r.get("package_name")}
    if missing:
        pkgs = await db.packages.find(
            {"tenant_id": tid, "id": {"$in": list(missing)}},
            {"_id": 0, "id": 1, "name": 1},
        ).to_list(len(missing))
        pkg_map = {p["id"]: p.get("name") for p in pkgs}
        for r in rows:
            if r.get("package_id") and not r.get("package_name"):
                r["package_name"] = pkg_map.get(r["package_id"])
    return {"count": len(rows), "customers": rows, "limit": limit}


# ── Iter 180 · Customer Roster quick-edit + export ─────────────────
class QuickEditIn(BaseModel):
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    package_id: Optional[str] = None
    status: Optional[str] = None  # 'active' | 'inactive'


@router.patch("/operations/assignments/customers/{cid}/quick-edit")
async def customer_quick_edit(cid: str, body: QuickEditIn,
                                user: dict = Depends(require_roles(*OPS_ROLES))):
    tid = user["tenant_id"]
    cust = await db.customers.find_one({"id": cid, "tenant_id": tid},
                                          {"_id": 0, "id": 1, "name": 1})
    if not cust: raise HTTPException(404, "Customer not found")
    upd: dict = {}
    if body.latitude is not None and body.longitude is not None:
        if not (-90 <= body.latitude <= 90) or not (-180 <= body.longitude <= 180):
            raise HTTPException(422, "Invalid latitude / longitude")
        upd["latitude"] = float(body.latitude)
        upd["longitude"] = float(body.longitude)
        upd["location_source"] = "operations_quick_edit"
        upd["location_verified_at"] = now_iso()
    if body.package_id is not None:
        pkg = await db.packages.find_one(
            {"id": body.package_id, "tenant_id": tid},
            {"_id": 0, "id": 1, "name": 1}) if body.package_id else None
        if body.package_id and not pkg:
            raise HTTPException(404, "Package not found")
        upd["package_id"] = body.package_id or None
        upd["package_name"] = (pkg or {}).get("name") if pkg else None
    if body.status is not None:
        if body.status not in ("active", "inactive"):
            raise HTTPException(422, "status must be 'active' or 'inactive'")
        upd["status"] = body.status
    if not upd:
        raise HTTPException(400, "Nothing to update")
    upd["updated_at"] = now_iso()
    await db.customers.update_one({"id": cid, "tenant_id": tid}, {"$set": upd})
    await audit(tid, user["id"], "assignments.quick_edit", cid,
                meta={"fields": list(upd.keys())})
    return {"ok": True, "updated": upd}


@router.get("/operations/assignments/roster/export")
async def roster_export(
    fmt: str = "csv",
    field_staff_id: Optional[str] = None,
    office_staff_id: Optional[str] = None,
    day: Optional[str] = None,
    status: Optional[str] = None,
    user: dict = Depends(require_roles(*OPS_ROLES)),
):
    """Iter 180 — Customer Roster export. `fmt=csv|pdf`. Filters mirror
    the on-screen roster so the download always matches the view."""
    from fastapi.responses import Response, StreamingResponse
    tid = user["tenant_id"]
    query: dict = {"tenant_id": tid, "status": {"$ne": "deleted"}}
    if field_staff_id: query["responsible_field_staff_id"] = field_staff_id
    if office_staff_id: query["responsible_office_staff_id"] = office_staff_id
    if day and day.lower() in DAYS: query["service_days"] = day.lower()
    # Iter 180.2 — align with roster UI: status=active means "not inactive"
    # (matches the client-side filter which shows every non-inactive row).
    if status == "active":
        query["status"] = {"$nin": ["inactive", "deleted"]}
    elif status == "inactive":
        query["status"] = "inactive"
    rows = await db.customers.find(query, {
        "_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1,
        "responsible_field_staff_name": 1, "responsible_office_staff_name": 1,
        "package_id": 1, "package_name": 1, "service_days": 1, "status": 1,
        "latitude": 1, "longitude": 1, "address": 1,
    }).limit(20000).to_list(20000)
    # Resolve package_name where only package_id is stored.
    missing = {r.get("package_id") for r in rows
                if r.get("package_id") and not r.get("package_name")}
    if missing:
        pkgs = await db.packages.find(
            {"tenant_id": tid, "id": {"$in": list(missing)}},
            {"_id": 0, "id": 1, "name": 1},
        ).to_list(len(missing))
        pkg_map = {p["id"]: p.get("name") for p in pkgs}
        for r in rows:
            if r.get("package_id") and not r.get("package_name"):
                r["package_name"] = pkg_map.get(r["package_id"])
    if fmt == "pdf":
        import io as _io
        from reportlab.pdfgen import canvas as _canvas
        from reportlab.lib.pagesizes import A4 as _A4
        from reportlab.lib.units import cm as _cm
        buf = _io.BytesIO(); c = _canvas.Canvas(buf, pagesize=_A4)
        W, H = _A4
        c.setFillColorRGB(0.89, 0.13, 0.13); c.rect(0, 0, 0.35 * _cm, H, fill=1, stroke=0)
        c.setFillColorRGB(0, 0, 0); c.setFont("Helvetica-Bold", 16)
        c.drawString(1.6 * _cm, H - 1.6 * _cm, "Customer Roster")
        c.setFont("Helvetica", 8); c.setFillColorRGB(0.4, 0.4, 0.4)
        c.drawString(1.6 * _cm, H - 2.1 * _cm,
                      f"{len(rows)} customer(s) · {now_iso()[:19]}")
        y = H - 2.9 * _cm
        c.setFont("Helvetica-Bold", 8)
        headers = ["Code", "Name", "Phone", "Field Staff", "Package", "Days", "GPS", "Status"]
        xs = [1.6, 3.4, 7.4, 9.7, 12.5, 15.5, 17.4, 19.0]
        for x, h in zip(xs, headers):
            c.drawString(x * _cm, y, h)
        y -= 0.35 * _cm
        c.setFont("Helvetica", 7)
        for r in rows:
            if y < 1.5 * _cm:
                c.showPage(); y = H - 1.5 * _cm; c.setFont("Helvetica", 7)
            gps = "OK" if (r.get("latitude") and r.get("longitude") and abs(r["latitude"]) > 0.1) else "—"
            row = [
                (r.get("customer_code") or "")[:8],
                (r.get("name") or "")[:22],
                (r.get("phone") or "")[:12],
                (r.get("responsible_field_staff_name") or "")[:16],
                (r.get("package_name") or "")[:18],
                ",".join((r.get("service_days") or [])[:3])[:14],
                gps, (r.get("status") or "active")[:8],
            ]
            for x, v in zip(xs, row): c.drawString(x * _cm, y, str(v))
            y -= 0.32 * _cm
        c.showPage(); c.save()
        return Response(content=buf.getvalue(), media_type="application/pdf",
                         headers={"Content-Disposition": 'attachment; filename="customer-roster.pdf"'})
    # CSV
    import csv as _csv
    from io import StringIO as _SIO
    out = _SIO(); w = _csv.writer(out)
    w.writerow(["Customer Code", "Name", "Phone", "Field Staff", "Office Staff",
                 "Package", "Service Days", "Latitude", "Longitude", "GPS OK",
                 "Address", "Status"])
    for r in rows:
        gps_ok = bool(r.get("latitude") and r.get("longitude") and abs(r["latitude"]) > 0.1)
        w.writerow([
            r.get("customer_code", ""), r.get("name", ""), r.get("phone", ""),
            r.get("responsible_field_staff_name", ""),
            r.get("responsible_office_staff_name", ""),
            r.get("package_name", ""),
            "|".join(r.get("service_days") or []),
            r.get("latitude", ""), r.get("longitude", ""),
            "yes" if gps_ok else "no",
            r.get("address", ""), r.get("status", "active"),
        ])
    return Response(content=out.getvalue(), media_type="text/csv",
                     headers={"Content-Disposition": 'attachment; filename="customer-roster.csv"'})


# ─── Summary counts ──────────────────────────────────────────────
@router.get("/operations/assignments/summary")
async def summary(user: dict = Depends(require_roles(*OPS_ROLES))):
    tid = user["tenant_id"]
    per_field: dict = {}
    per_office: dict = {}
    per_vehicle: dict = {}
    per_day: dict = {d: 0 for d in DAYS}
    unassigned = 0
    async for row in db.customers.find(
        {"tenant_id": tid},
        {"_id": 0, "responsible_field_staff_id": 1,
          "responsible_field_staff_name": 1,
          "responsible_office_staff_id": 1,
          "responsible_office_staff_name": 1,
          "assigned_vehicle_id": 1, "assigned_vehicle_no": 1,
          "service_days": 1},
    ):
        fsid = row.get("responsible_field_staff_id")
        if fsid:
            e = per_field.setdefault(fsid, {"id": fsid, "name": row.get("responsible_field_staff_name") or fsid, "count": 0})
            e["count"] += 1
        else:
            unassigned += 1
        osid = row.get("responsible_office_staff_id")
        if osid:
            e = per_office.setdefault(osid, {"id": osid, "name": row.get("responsible_office_staff_name") or osid, "count": 0})
            e["count"] += 1
        vid = row.get("assigned_vehicle_id")
        if vid:
            e = per_vehicle.setdefault(vid, {"id": vid, "no": row.get("assigned_vehicle_no") or vid, "count": 0})
            e["count"] += 1
        for d in (row.get("service_days") or []):
            if d in per_day:
                per_day[d] += 1
    return {
        "per_field_staff": sorted(per_field.values(), key=lambda x: -x["count"]),
        "per_office_staff": sorted(per_office.values(), key=lambda x: -x["count"]),
        "per_vehicle": sorted(per_vehicle.values(), key=lambda x: -x["count"]),
        "per_day": [{"day": d, "count": per_day[d]} for d in DAYS],
        "unassigned": unassigned,
    }


# ─── Effective assignment (with temp override) ───────────────────
@router.get("/operations/assignments/effective/{cid}")
async def effective_assignment(
    cid: str,
    date: Optional[str] = None,
    user: dict = Depends(require_roles(*OPS_ROLES)),
):
    tid = user["tenant_id"]
    cust = await db.customers.find_one(
        {"id": cid, "tenant_id": tid}, {"_id": 0})
    if not cust:
        raise HTTPException(404, "Customer not found")
    target = date or datetime.now(timezone.utc).date().isoformat()
    # Look for an active temp override for this date
    temp = await db.customer_assignments_temp.find_one({
        "tenant_id": tid, "customer_id": cid,
        "apply_date": target, "status": "active",
    }, {"_id": 0})
    permanent = {
        "field_staff_id": cust.get("responsible_field_staff_id"),
        "field_staff_name": cust.get("responsible_field_staff_name"),
        "office_staff_id": cust.get("responsible_office_staff_id"),
        "office_staff_name": cust.get("responsible_office_staff_name"),
    }
    if temp:
        return {
            "customer_id": cid, "date": target,
            "permanent": permanent,
            "override": {
                "field_staff_id": temp.get("field_staff_id") or permanent["field_staff_id"],
                "field_staff_name": temp.get("field_staff_name") or permanent["field_staff_name"],
                "office_staff_id": temp.get("office_staff_id") or permanent["office_staff_id"],
                "office_staff_name": temp.get("office_staff_name") or permanent["office_staff_name"],
                "reason": temp.get("reason"),
                "service_request_id": temp.get("service_request_id"),
            },
            "effective_kind": "temporary",
        }
    return {
        "customer_id": cid, "date": target,
        "permanent": permanent,
        "override": None,
        "effective_kind": "permanent",
    }


# ─── Reassign (temp / permanent) ─────────────────────────────────
@router.post("/operations/assignments/reassign")
async def reassign(body: ReassignIn,
                     user: dict = Depends(require_roles(*OPS_ROLES))):
    tid = user["tenant_id"]
    cust = await db.customers.find_one(
        {"id": body.customer_id, "tenant_id": tid}, {"_id": 0})
    if not cust:
        raise HTTPException(404, "Customer not found")
    if not body.responsible_field_staff_id and not body.responsible_office_staff_id:
        raise HTTPException(422, "At least one of field/office staff must change")
    # Resolve names
    fname = oname = None
    if body.responsible_field_staff_id:
        s = await db.field_staff.find_one(
            {"id": body.responsible_field_staff_id, "tenant_id": tid},
            {"_id": 0, "name": 1})
        if not s: raise HTTPException(404, "Field staff not found")
        fname = s.get("name")
    if body.responsible_office_staff_id:
        s = await db.users.find_one(
            {"id": body.responsible_office_staff_id, "tenant_id": tid},
            {"_id": 0, "name": 1, "email": 1})
        if not s: raise HTTPException(404, "Office staff not found")
        oname = s.get("name") or s.get("email")
    before = await _snapshot_customer(cust)
    if body.kind == "temporary":
        if not body.apply_date:
            raise HTTPException(422, "apply_date required for temporary reassignment")
        doc = {
            "id": new_id(), "tenant_id": tid, "customer_id": body.customer_id,
            "apply_date": body.apply_date, "status": "active",
            "field_staff_id": body.responsible_field_staff_id,
            "field_staff_name": fname,
            "office_staff_id": body.responsible_office_staff_id,
            "office_staff_name": oname,
            "service_request_id": body.service_request_id,
            "reason": body.reason,
            "created_by": user["id"], "created_by_name": user.get("name") or user.get("email"),
            "created_at": now_iso(),
        }
        await db.customer_assignments_temp.insert_one(doc)
        await _log_history(tid, body.customer_id, user, "temporary",
                             before, {
                                 "field_staff_id": doc["field_staff_id"],
                                 "field_staff_name": doc["field_staff_name"],
                                 "office_staff_id": doc["office_staff_id"],
                                 "office_staff_name": doc["office_staff_name"],
                             },
                             reason=body.reason,
                             sr_id=body.service_request_id,
                             apply_date=body.apply_date)
        return {"ok": True, "kind": "temporary", "id": doc["id"]}
    # Permanent
    set_doc = {"updated_at": now_iso()}
    if body.responsible_field_staff_id:
        set_doc["responsible_field_staff_id"] = body.responsible_field_staff_id
        set_doc["responsible_field_staff_name"] = fname
    if body.responsible_office_staff_id:
        set_doc["responsible_office_staff_id"] = body.responsible_office_staff_id
        set_doc["responsible_office_staff_name"] = oname
    await db.customers.update_one(
        {"id": body.customer_id, "tenant_id": tid}, {"$set": set_doc})
    after = {
        "field_staff_id": set_doc.get("responsible_field_staff_id") or before["field_staff_id"],
        "field_staff_name": set_doc.get("responsible_field_staff_name") or before["field_staff_name"],
        "office_staff_id": set_doc.get("responsible_office_staff_id") or before["office_staff_id"],
        "office_staff_name": set_doc.get("responsible_office_staff_name") or before["office_staff_name"],
        "vehicle_id": before["vehicle_id"], "vehicle_no": before["vehicle_no"],
        "service_days": before["service_days"],
    }
    await _log_history(tid, body.customer_id, user, "permanent", before, after,
                         reason=body.reason)
    return {"ok": True, "kind": "permanent"}


# ─── Assignment history ──────────────────────────────────────────
@router.get("/operations/assignments/history/{cid}")
async def history(cid: str,
                    user: dict = Depends(require_roles(*OPS_ROLES))):
    tid = user["tenant_id"]
    rows = await db.assignment_history.find(
        {"tenant_id": tid, "customer_id": cid},
        {"_id": 0},
    ).sort("ts", -1).limit(200).to_list(200)
    return {"count": len(rows), "history": rows}


# ─── Route builder: optimize + create tasks ──────────────────────
def _cust_coords(c: dict):
    ll = c.get("last_location") or c.get("location") or {}
    lat = ll.get("lat") or ll.get("latitude") or c.get("lat")
    lng = ll.get("lng") or ll.get("longitude") or c.get("lng")
    try:
        return float(lat), float(lng)
    except (TypeError, ValueError):
        return None


@router.post("/operations/assignments/build-route")
async def build_route(body: BuildRouteIn,
                        user: dict = Depends(require_roles(*OPS_ROLES))):
    """Build an optimized daily route from the picked customers,
    create field-staff tasks in the correct sequence."""
    tid = user["tenant_id"]
    # Iter 167 — the task/SR insertion block below runs only when
    # `field_staff_id` is set. Fail loudly instead of silently ignoring
    # `create_service_requests=true` so the operator knows nothing was
    # actually created.
    if body.create_service_requests and not body.field_staff_id:
        raise HTTPException(
            422,
            "Pick a field staff before creating SRs — SRs are tied to the assigned agent.",
        )
    custs = await db.customers.find(
        {"tenant_id": tid, "id": {"$in": body.customer_ids}},
        {"_id": 0},
    ).to_list(500)
    if not custs:
        raise HTTPException(404, "No customers found")
    # Nearest-neighbour sequence anchored at (in this order):
    #   1. explicit start_lat/start_lng from the caller (godown pin,
    #      browser GPS, or manual lat/lng),
    #   2. the field-staff's last known GPS ping,
    #   3. the first customer.
    start = None
    if body.start_lat is not None and body.start_lng is not None:
        try:
            start = (float(body.start_lat), float(body.start_lng))
        except Exception:
            start = None
    if start is None and body.field_staff_id:
        tr = await db.staff_tracking.find_one(
            {"tenant_id": tid, "staff_id": body.field_staff_id},
            {"_id": 0, "latitude": 1, "longitude": 1})
        if tr:
            try: start = (float(tr["latitude"]), float(tr["longitude"]))
            except Exception: pass
    if start is None:
        c0 = _cust_coords(custs[0])
        start = c0 or (0, 0)
    remaining = list(custs)
    ordered = []
    cur = start
    while remaining:
        best_i, best_d = None, None
        for i, c in enumerate(remaining):
            co = _cust_coords(c)
            if not co:
                continue
            d = haversine_km(cur[0], cur[1], co[0], co[1])
            if best_d is None or d < best_d:
                best_d, best_i = d, i
        if best_i is None:
            # No coords for any remaining — append as-is at end
            ordered.extend(remaining)
            break
        picked = remaining.pop(best_i)
        ordered.append(picked)
        pc = _cust_coords(picked)
        if pc: cur = pc
    # Total road km via chained road_route pairs — one call per hop.
    # Iter 166 — surface `total_traffic_min` when the provider (Google)
    # returns a live-traffic ETA; falls back gracefully to free-flow
    # `total_min` when OSRM is in use.
    total_km = None; total_min = None; total_traffic_min = None
    route_source = None
    if len(ordered) >= 2 and start != (0, 0):
        try:
            total_km = 0.0; total_min = 0.0; total_traffic_min = 0.0
            any_traffic = False
            first = _cust_coords(ordered[0]) or start
            r0 = await road_route(start[0], start[1], first[0], first[1])
            total_km += r0["distance_km"]; total_min += r0["duration_min"]
            if r0.get("duration_traffic_min") is not None:
                total_traffic_min += r0["duration_traffic_min"]; any_traffic = True
            route_source = r0.get("source")
            prev = first
            for nxt in ordered[1:]:
                nc = _cust_coords(nxt)
                if not nc: continue
                rn = await road_route(prev[0], prev[1], nc[0], nc[1])
                total_km += rn["distance_km"]; total_min += rn["duration_min"]
                if rn.get("duration_traffic_min") is not None:
                    total_traffic_min += rn["duration_traffic_min"]; any_traffic = True
                prev = nc
            total_km = round(total_km, 2)
            total_min = round(total_min, 1)
            total_traffic_min = round(total_traffic_min, 1) if any_traffic else None
        except Exception:
            total_km = total_min = total_traffic_min = None
    # Iter 168 · CRITICAL FIX — the field-staff app reads `db.tasks`
    # with `assigned_staff_id`, not `db.field_staff_tasks` with
    # `staff_id`. Previously route-builder tasks landed in an orphan
    # collection and never surfaced on the agent's phone. We now
    # upsert into `db.tasks` with the canonical shape used by
    # /service-requests → task creation so /staff-app/tasks picks
    # them up automatically.
    created = 0
    srs_created = 0
    skipped_reasons: list = []   # Iter 191 · duplicate-task skip log
    field_staff_name = None
    vehicle_no = None
    if body.vehicle_id:
        _veh = await db.vehicles.find_one(
            {"id": body.vehicle_id, "tenant_id": tid},
            {"_id": 0, "vehicle_no": 1, "registration_no": 1, "number": 1}) or {}
        vehicle_no = _veh.get("vehicle_no") or _veh.get("registration_no") or _veh.get("number")
    if body.field_staff_id:
        _fs = await db.field_staff.find_one(
            {"id": body.field_staff_id, "tenant_id": tid},
            {"_id": 0, "name": 1}) or {}
        field_staff_name = _fs.get("name")
        for seq, c in enumerate(ordered, 1):
            # Iter 169 · IDEMPOTENT SR: look up an existing
            # assignment_route SR for this (customer, date). Re-pushing
            # the same route must NOT create a duplicate.
            sr_id = None
            sr_request_no = None
            existing_sr = None
            if body.create_service_requests:
                existing_sr = await db.service_requests.find_one(
                    {"tenant_id": tid, "customer_id": c["id"],
                     "scheduled_date": body.date,
                     "source": "assignment_route",
                     "status": {"$nin": ["COMPLETED", "CANCELLED", "REJECTED", "DELETED"]}},
                    {"_id": 0, "id": 1, "request_no": 1},
                )
                if existing_sr:
                    sr_id = existing_sr["id"]
                    sr_request_no = existing_sr.get("request_no")
                    # Refresh the mutable fields so re-push picks up
                    # new staff/vehicle/priority.
                    await db.service_requests.update_one(
                        {"id": sr_id, "tenant_id": tid},
                        {"$set": {
                            "assigned_staff_id": body.field_staff_id,
                            "assigned_staff_name": field_staff_name,
                            "assigned_vehicle_id": body.vehicle_id,
                            "status": "SCHEDULED",
                            "updated_at": now_iso(),
                        }},
                    )
                else:
                    sr_doc = {
                        "id": new_id(), "tenant_id": tid,
                        "customer_id": c["id"],
                        "customer_name": c.get("name"),
                        "customer_phone": c.get("phone"),
                        "service_category": body.sr_category or "route_visit",
                        "priority": "NORMAL",
                        "status": "SCHEDULED",
                        "source": "assignment_route",
                        "preferred_date": body.date,
                        "scheduled_date": body.date,
                        "assigned_staff_id": body.field_staff_id,
                        "assigned_staff_name": field_staff_name,
                        "assigned_vehicle_id": body.vehicle_id,
                        "latitude": (c.get("last_location") or c.get("location") or {}).get("lat") or c.get("latitude"),
                        "longitude": (c.get("last_location") or c.get("location") or {}).get("lng") or c.get("longitude"),
                        "ward_id": c.get("ward_id"),
                        "zone_id": c.get("health_zone_id"),
                        "created_by": user["id"],
                        "created_by_name": user.get("name") or user.get("email"),
                        "created_at": now_iso(),
                        "updated_at": now_iso(),
                    }
                    # Simple sequential request_no per tenant.
                    seq_count = await db.service_requests.count_documents(
                        {"tenant_id": tid})
                    sr_doc["request_no"] = f"SR-RT-{seq_count + 1:06d}"
                    sr_request_no = sr_doc["request_no"]
                    await db.service_requests.insert_one(sr_doc)
                    sr_id = sr_doc["id"]
                    srs_created += 1

            # Canonical task shape used by /staff-app/tasks. Key fields
            # that MUST match: collection = tasks, assigned_staff_id,
            # date, status, latitude/longitude for nav_url, vehicle_no.
            # Iter 191 — extra guard: skip creating a NEW task if this
            # customer already has an OPEN task for the same (date,
            # package_id) via ANY source (route push, manual SR,
            # customer app). Idempotent re-push still refreshes the
            # existing route task, but we never fan out two tasks for
            # the same package on the same day.
            same_pkg_task = await db.tasks.find_one({
                "tenant_id": tid, "customer_id": c["id"], "date": body.date,
                "package_id": (existing_sr or {}).get("package_id") or c.get("package_id"),
                "status": {"$nin": ["completed", "cancelled", "missed"]},
                "source": {"$ne": "assignment_route"},
            }, {"_id": 0, "id": 1, "assigned_staff_name": 1})
            if same_pkg_task:
                skipped_reasons.append({
                    "customer_id": c["id"],
                    "customer_name": c.get("name"),
                    "reason": "duplicate_task_same_package",
                    "existing_task_id": same_pkg_task["id"],
                    "existing_assigned": same_pkg_task.get("assigned_staff_name"),
                })
                continue
            cust_coords = _cust_coords(c) or (None, None)
            existing = await db.tasks.find_one({
                "tenant_id": tid, "assigned_staff_id": body.field_staff_id,
                "customer_id": c["id"], "date": body.date,
                "source": "assignment_route",
            }, {"_id": 0, "id": 1})
            task_doc = {
                "tenant_id": tid,
                "assigned_staff_id": body.field_staff_id,
                "assigned_vehicle_id": body.vehicle_id,
                "vehicle_no": vehicle_no,
                "customer_id": c["id"],
                "customer_name": c.get("name"),
                "customer_phone": c.get("phone"),
                "latitude": cust_coords[0], "longitude": cust_coords[1],
                "ward_id": c.get("ward_id"),
                "zone_id": c.get("health_zone_id"),
                "date": body.date, "sequence": seq,
                "status": "pending",
                "source": "assignment_route",
                "service_request_id": sr_id,
                "service_request_no": sr_request_no,
                "priority": "NORMAL",
                "day_of_week": body.day_of_week,
                "route_start_lat": start[0] if start != (0, 0) else None,
                "route_start_lng": start[1] if start != (0, 0) else None,
                "route_start_label": body.start_label,
                "updated_at": now_iso(),
            }
            if existing:
                await db.tasks.update_one(
                    {"id": existing["id"]}, {"$set": task_doc})
                task_id_final = existing["id"]
            else:
                task_doc["id"] = new_id()
                task_doc["created_at"] = now_iso()
                await db.tasks.insert_one(task_doc)
                created += 1
                task_id_final = task_doc["id"]
            # Always back-link the SR to the (new or updated) task so
            # /me/service-requests can render the assigned agent context.
            if sr_id:
                await db.service_requests.update_one(
                    {"id": sr_id, "tenant_id": tid},
                    {"$set": {"task_id": task_id_final}})
    return {
        "ok": True, "ordered_customer_ids": [c["id"] for c in ordered],
        "sequence_count": len(ordered),
        "total_km": total_km,
        "total_min": total_min,
        "total_traffic_min": total_traffic_min,
        "route_source": route_source,
        "tasks_created": created,
        "srs_created": srs_created,
        # Iter 191 · customers that were skipped because a same-package
        # task already existed for the same date via another source.
        "skipped_duplicates": skipped_reasons,
    }


# ─── Iter 191 · Daily duty roster ─────────────────────────────────
@router.get("/operations/assignments/duty-roster")
async def duty_roster(
    date: Optional[str] = None,
    user: dict = Depends(require_roles(*OPS_ROLES)),
):
    """List every field staff and the customers pushed to them for the
    given day. Powers the 'Assigned Daily Duty Roster' tab under
    Operations · Assign Field & Office Staff."""
    tid = user["tenant_id"]
    day = date or datetime.now(timezone.utc).date().isoformat()

    tasks = await db.tasks.find(
        {"tenant_id": tid, "date": day,
          "status": {"$nin": ["cancelled"]},
          "assigned_staff_id": {"$ne": None}},
        {"_id": 0, "id": 1, "assigned_staff_id": 1, "customer_id": 1,
          "customer_name": 1, "customer_phone": 1, "service_request_id": 1,
          # Iter 191.1 — task writers use `service_request_no`, `priority`,
          # `vehicle_no`. Kept the sr_* projection as a defensive fallback.
          "service_request_no": 1, "sr_request_no": 1,
          "priority": 1, "sr_priority": 1,
          "vehicle_no": 1, "assigned_vehicle_no": 1,
          "package_name": 1, "package_id": 1, "sequence": 1,
          "status": 1, "start_time": 1, "end_time": 1, "source": 1,
          "assigned_vehicle_id": 1, "skip_reason": 1},
    ).sort([("assigned_staff_id", 1), ("sequence", 1)]).to_list(5000)

    if not tasks:
        return {"date": day, "count": 0, "field_staff": []}

    staff_ids = list({t["assigned_staff_id"] for t in tasks})
    staff_map = {
        s["id"]: s
        for s in await db.field_staff.find(
            {"tenant_id": tid, "id": {"$in": staff_ids}},
            {"_id": 0, "id": 1, "name": 1, "phone": 1, "code": 1},
        ).to_list(1000)
    }

    # Iter 191.1 — join customers for missing name/phone/package
    # (many task rows are not denormalised).
    cust_ids = list({t["customer_id"] for t in tasks if t.get("customer_id")})
    cust_map = {
        c["id"]: c
        for c in await db.customers.find(
            {"tenant_id": tid, "id": {"$in": cust_ids}},
            {"_id": 0, "id": 1, "name": 1, "phone": 1,
              "package_id": 1, "package_name": 1},
        ).to_list(len(cust_ids) or 1)
    }
    # Also pick up SR-side package on tasks that only carry
    # service_request_id (used by staff-app manual SRs).
    sr_ids = list({t["service_request_id"] for t in tasks
                    if t.get("service_request_id")
                    and not t.get("package_name")})
    sr_map = {}
    if sr_ids:
        sr_map = {
            s["id"]: s
            for s in await db.service_requests.find(
                {"tenant_id": tid, "id": {"$in": sr_ids}},
                {"_id": 0, "id": 1, "package_id": 1, "package_name": 1,
                  "request_no": 1, "priority": 1},
            ).to_list(len(sr_ids))
        }

    groups: dict = {}
    for t in tasks:
        sid = t["assigned_staff_id"]
        s = staff_map.get(sid) or {}
        g = groups.setdefault(sid, {
            "field_staff_id": sid,
            "field_staff_name": s.get("name") or "—",
            "field_staff_phone": s.get("phone"),
            "field_staff_code": s.get("code"),
            "tasks": [],
            "counts": {"pending": 0, "in_progress": 0, "completed": 0,
                        "missed": 0, "skipped": 0},
        })
        cust = cust_map.get(t.get("customer_id")) or {}
        sr = sr_map.get(t.get("service_request_id")) or {}
        g["tasks"].append({
            "task_id": t["id"],
            "customer_id": t.get("customer_id"),
            "customer_name": t.get("customer_name") or cust.get("name") or "—",
            "customer_phone": t.get("customer_phone") or cust.get("phone"),
            "sr_id": t.get("service_request_id"),
            # Task writers use `service_request_no` / `priority`; older
            # tasks may carry `sr_request_no` / `sr_priority`.
            "sr_request_no": t.get("service_request_no") or t.get("sr_request_no")
                              or sr.get("request_no"),
            "sr_priority": t.get("priority") or t.get("sr_priority")
                             or sr.get("priority"),
            "package_id": t.get("package_id") or sr.get("package_id") or cust.get("package_id"),
            "package_name": t.get("package_name") or sr.get("package_name") or cust.get("package_name"),
            "sequence": t.get("sequence"),
            "status": t.get("status") or "pending",
            "start_time": t.get("start_time"),
            "end_time": t.get("end_time"),
            "source": t.get("source"),
            "vehicle_no": t.get("vehicle_no") or t.get("assigned_vehicle_no"),
            "skip_reason": t.get("skip_reason"),
        })
        g["counts"][t.get("status") or "pending"] = \
            g["counts"].get(t.get("status") or "pending", 0) + 1
    field_staff = sorted(groups.values(),
                          key=lambda g: g["field_staff_name"].lower())
    total_tasks = sum(len(g["tasks"]) for g in field_staff)
    return {
        "date": day,
        "count": total_tasks,
        "field_staff": field_staff,
    }


# ─── Iter 192 · Duty roster export (CSV / PDF) ────────────────────
@router.get("/operations/assignments/duty-roster/export")
async def duty_roster_export(
    date: Optional[str] = None,
    fmt: str = "csv",
    user: dict = Depends(require_roles(*OPS_ROLES)),
):
    """Same data as the roster tab, flattened for a per-staff print-out."""
    import csv as _csv
    import io as _io
    from fastapi.responses import StreamingResponse
    payload = await duty_roster(date=date, user=user)
    day = payload["date"]
    header = ["#", "Field staff", "Customer", "Phone", "Package",
               "SR no", "Priority", "Status", "Start", "End", "Source"]

    def _rows():
        for g in payload["field_staff"]:
            for t in g["tasks"]:
                yield [
                    t.get("sequence") or "",
                    g["field_staff_name"], t["customer_name"],
                    t.get("customer_phone") or "",
                    t.get("package_name") or "",
                    t.get("sr_request_no") or "",
                    t.get("sr_priority") or "",
                    t.get("status"),
                    t.get("start_time") or "", t.get("end_time") or "",
                    (t.get("source") or "").replace("_", " "),
                ]

    if fmt == "pdf":
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.platypus import (
            SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, PageBreak,
        )
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet
        buf = _io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=landscape(A4),
                                 leftMargin=18, rightMargin=18,
                                 topMargin=18, bottomMargin=18)
        styles = getSampleStyleSheet()
        story: list = []
        for i, g in enumerate(payload["field_staff"]):
            if i:
                story.append(PageBreak())
            story.append(Paragraph(f"<b>Duty roster · {day}</b>", styles["Title"]))
            story.append(Paragraph(
                f"<b>{g['field_staff_name']}</b>"
                + (f" · {g['field_staff_code']}" if g.get("field_staff_code") else "")
                + (f" · {g['field_staff_phone']}" if g.get("field_staff_phone") else "")
                + f" — {len(g['tasks'])} customer(s)",
                styles["Normal"],
            ))
            story.append(Spacer(1, 6))
            data = [header[:1] + header[2:]]  # drop 'Field staff' col — same all rows
            for t in g["tasks"]:
                data.append([
                    t.get("sequence") or "",
                    t["customer_name"], t.get("customer_phone") or "",
                    t.get("package_name") or "",
                    t.get("sr_request_no") or "", t.get("sr_priority") or "",
                    t.get("status"),
                    t.get("start_time") or "", t.get("end_time") or "",
                    (t.get("source") or "").replace("_", " "),
                ])
            data = [[(str(c)[:32] + "…") if len(str(c)) > 32 else c for c in r]
                     for r in data]
            tbl = Table(data, repeatRows=1)
            tbl.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2D5A27")),
                ("TEXTCOLOR",  (0, 0), (-1, 0), colors.white),
                ("FONTSIZE",   (0, 0), (-1, -1), 7),
                ("GRID",       (0, 0), (-1, -1), 0.25, colors.HexColor("#CCCCCC")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1),
                  [colors.white, colors.HexColor("#F7F6F2")]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]))
            story.append(tbl)
        if not payload["field_staff"]:
            story = [Paragraph(f"No customers pushed for {day}.", styles["Normal"])]
        doc.build(story)
        buf.seek(0)
        return StreamingResponse(
            buf, media_type="application/pdf",
            headers={"Content-Disposition":
                       f'attachment; filename="duty-roster-{day}.pdf"'},
        )

    # CSV
    out = _io.StringIO()
    w = _csv.writer(out)
    w.writerow(header)
    for r in _rows():
        w.writerow(r)
    return StreamingResponse(
        _io.BytesIO(out.getvalue().encode()), media_type="text/csv",
        headers={"Content-Disposition":
                   f'attachment; filename="duty-roster-{day}.csv"'},
    )


class DutyReassignIn(BaseModel):
    task_id: str
    to_staff_id: str


@router.post("/operations/assignments/duty-roster/reassign")
async def duty_roster_reassign(
    body: DutyReassignIn,
    user: dict = Depends(require_roles(*OPS_ROLES)),
):
    """Reassign a single pushed task to a different field staff.
    Also updates the linked SR (if any) so the customer app / SR
    inbox reflect the new owner."""
    tid = user["tenant_id"]
    t = await db.tasks.find_one(
        {"id": body.task_id, "tenant_id": tid}, {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t.get("status") in ("completed", "cancelled", "missed"):
        raise HTTPException(400, f"Cannot reassign task in '{t.get('status')}'")
    new_staff = await db.field_staff.find_one(
        {"id": body.to_staff_id, "tenant_id": tid},
        {"_id": 0, "id": 1, "name": 1},
    )
    if not new_staff:
        raise HTTPException(400, "Target field staff not found")
    if t.get("assigned_staff_id") == new_staff["id"]:
        return {"ok": True, "unchanged": True}
    # Iter 192 — block if target already owns a task for same customer
    # on same date (dup guard consistent with build-route).
    same_day = await db.tasks.find_one({
        "tenant_id": tid, "date": t.get("date"),
        "customer_id": t.get("customer_id"),
        "assigned_staff_id": new_staff["id"],
        "status": {"$nin": ["completed", "cancelled", "missed"]},
        "id": {"$ne": body.task_id},
    }, {"_id": 0, "id": 1})
    if same_day:
        raise HTTPException(
            409, f"{new_staff['name']} already has this customer on "
                  f"{t.get('date')}. Reassign the other task first.")
    prev_staff_id = t.get("assigned_staff_id")
    await db.tasks.update_one(
        {"id": body.task_id, "tenant_id": tid},
        {"$set": {"assigned_staff_id": new_staff["id"],
                    "assigned_staff_name": new_staff["name"],
                    "updated_at": now_iso(),
                    "reassigned_at": now_iso(),
                    "reassigned_by": user["id"],
                    "reassigned_from": prev_staff_id}},
    )
    if t.get("service_request_id"):
        await db.service_requests.update_one(
            {"id": t["service_request_id"], "tenant_id": tid},
            {"$set": {"assigned_staff_id": new_staff["id"],
                       "assigned_staff_name": new_staff["name"],
                       "updated_at": now_iso()}},
        )
    await audit(tid, user["id"], "assignments.duty_roster.reassign",
                 body.task_id)
    return {"ok": True, "task_id": body.task_id,
             "new_staff_id": new_staff["id"],
             "new_staff_name": new_staff["name"]}


@router.get("/operations/skip-analytics")
async def skip_analytics(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    user: dict = Depends(require_roles(*OPS_ROLES)),
):
    """Weekly (or arbitrary window) skip-reason analytics for ops."""
    tid = user["tenant_id"]
    today = datetime.now(timezone.utc).date()
    if not date_to:
        date_to = today.isoformat()
    if not date_from:
        date_from = (today - timedelta(days=6)).isoformat()

    q = {"tenant_id": tid, "skip_reason": {"$exists": True, "$ne": None},
          "date": {"$gte": date_from, "$lte": date_to}}

    # Aggregate reason totals + repeat customers.
    tasks = await db.tasks.find(q, {
        "_id": 0, "id": 1, "date": 1, "skip_reason": 1, "skip_notes": 1,
        "customer_id": 1, "customer_name": 1, "assigned_staff_id": 1,
        "assigned_staff_name": 1, "skipped_at": 1,
    }).sort([("date", -1), ("skipped_at", -1)]).to_list(10000)

    by_reason: dict = {}
    by_customer: dict = {}
    by_staff: dict = {}
    for t in tasks:
        r = t.get("skip_reason") or "unknown"
        by_reason[r] = by_reason.get(r, 0) + 1
        cid = t.get("customer_id")
        if cid:
            g = by_customer.setdefault(cid, {
                "customer_id": cid, "customer_name": t.get("customer_name") or "—",
                "count": 0, "reasons": {}, "last_skipped_at": t.get("skipped_at"),
            })
            g["count"] += 1
            g["reasons"][r] = g["reasons"].get(r, 0) + 1
        sid = t.get("assigned_staff_id")
        if sid:
            g = by_staff.setdefault(sid, {
                "field_staff_id": sid,
                "field_staff_name": t.get("assigned_staff_name") or "—",
                "count": 0,
            })
            g["count"] += 1

    repeat_customers = sorted(
        [c for c in by_customer.values() if c["count"] >= 2],
        key=lambda c: c["count"], reverse=True,
    )[:50]
    top_staff = sorted(by_staff.values(),
                        key=lambda s: s["count"], reverse=True)[:20]
    reasons = [{"reason": k, "count": v}
                for k, v in sorted(by_reason.items(),
                                    key=lambda x: x[1], reverse=True)]

    return {
        "date_from": date_from, "date_to": date_to,
        "total_skips": len(tasks),
        "reasons": reasons,
        "repeat_customers": repeat_customers,
        "top_staff": top_staff,
    }


# ─── Daily 00:05 sweep — expire temp overrides ────────────────────
async def _expire_temp_assignments_loop():
    """Runs at boot, then every 6h. Marks temp overrides whose
    apply_date < today as expired."""
    while True:
        try:
            today = datetime.now(timezone.utc).date().isoformat()
            r = await db.customer_assignments_temp.update_many(
                {"status": "active", "apply_date": {"$lt": today}},
                {"$set": {"status": "expired",
                            "expired_at": now_iso()}},
            )
            if r.modified_count:
                log.info("Expired %d temp assignments (< %s)",
                            r.modified_count, today)
        except Exception as e:  # noqa: BLE001
            log.exception("temp-expiry loop: %s", e)
        await asyncio.sleep(6 * 3600)


def start_expiry_loop():
    asyncio.create_task(_expire_temp_assignments_loop())



# ══════════════════════════════════════════════════════════════════
# Iter 220h — Office staff · My Responsible Customers
# ══════════════════════════════════════════════════════════════════
DAY_TO_WEEKDAY = {"mon": 0, "tue": 1, "wed": 2, "thu": 3,
                   "fri": 4, "sat": 5, "sun": 6}


@router.get("/operations/assignments/my-responsible-customers")
async def my_responsible_customers(
    office_staff_id: Optional[str] = None,      # admin can pick any office staff
    q: Optional[str] = None,                    # search by name / phone / code
    lsgd_id: Optional[str] = None,
    day: Optional[str] = None,                  # 'mon' | 'tue' | ...
    sort: str = "-last_sr_at",                  # '-last_sr_at', 'name', '-wallet_balance', '-created_at', '-customer_created_at'
    user: dict = Depends(require_roles(*OPS_ROLES, ROLE_OFFICE, ROLE_OFFICE_NEW)),
):
    """Iter 220h — every customer whose Fixed Responsibility office
    staff is the caller (or the given `office_staff_id`). Rolls up:
      • last SR status + date (with created-by breakdown)
      • counts of SRs opened by the customer vs by an office user
      • pending dues (`invoices` where status != PAID/CANCELLED)
      • current wallet balance + low-balance flag (< ₹1000)
      • filterable by LSGD + assigned service day + free-text search
    Powers the new "My Responsible Customers" tab under Operations →
    Assign Field & Office Staff."""
    tid = user["tenant_id"]
    # Office staff can only see their own list; ops roles can filter to
    # any office user.
    target_id = office_staff_id or user["id"]
    if user["role"] in (ROLE_OFFICE, ROLE_OFFICE_NEW) and office_staff_id and office_staff_id != user["id"]:
        raise HTTPException(403, "Office staff can only view their own customers")

    match: dict = {
        "tenant_id": tid,
        "responsible_office_staff_id": target_id,
    }
    if lsgd_id:
        match["lsgd_id"] = lsgd_id
    if day:
        # service_days is a list — Mongo naturally $eq scans lists.
        match["service_days"] = day.lower()
    if q:
        ql = q.strip()
        rex = {"$regex": re.escape(ql), "$options": "i"}
        match["$or"] = [{"name": rex}, {"phone": rex},
                        {"customer_code": rex}, {"alternate_phone": rex}]

    customers = await db.customers.find(
        match,
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "alternate_phone": 1,
         "customer_code": 1, "customer_type": 1, "status": 1,
         "state_id": 1, "district_id": 1, "lsgd_id": 1, "ward_id": 1,
         "zone_id": 1, "service_days": 1, "created_at": 1,
         "wallet_balance": 1, "responsible_field_staff_id": 1,
         "responsible_field_staff_name": 1},
    ).sort("name", 1).to_list(5000)

    cust_ids = [c["id"] for c in customers]
    if not cust_ids:
        return {"office_staff_id": target_id, "count": 0, "rows": []}

    # SR roll-up per customer — one aggregate pass is enough.
    sr_pipeline = [
        {"$match": {"tenant_id": tid, "customer_id": {"$in": cust_ids}}},
        {"$group": {
            "_id": "$customer_id",
            "total": {"$sum": 1},
            "by_customer": {"$sum": {"$cond": [
                {"$eq": ["$created_via", "customer"]}, 1, 0,
            ]}},
            "by_office": {"$sum": {"$cond": [
                {"$eq": ["$created_via", "customer"]}, 0, 1,
            ]}},
            "last": {"$last": {
                "id": "$id", "status": "$status",
                "request_no": "$request_no",
                "created_at": "$created_at",
                "scheduled_date": "$scheduled_date",
                "created_via": "$created_via",
            }},
            # Iter 220i — Red-blink source: any SCHEDULED/APPROVED/
            # IN_PROGRESS SR whose scheduled_date is in the past.
            # The 2 PM cutoff on the current day is applied below in
            # Python because Mongo can't compare a YYYY-MM-DD string
            # against `datetime.now()` cheaply.
            "pending_scheduled": {"$push": {
                "$cond": [
                    {"$and": [
                        {"$in": ["$status", ["SCHEDULED", "APPROVED", "IN_PROGRESS"]]},
                        {"$ne": ["$scheduled_date", None]},
                    ]},
                    {"id": "$id", "status": "$status",
                     "scheduled_date": "$scheduled_date"},
                    "$$REMOVE",
                ],
            }},
        }},
    ]
    sr_stats = {}
    async for row in db.service_requests.aggregate(sr_pipeline):
        sr_stats[row["_id"]] = row

    # Dues: unpaid invoice totals per customer.
    inv_pipeline = [
        {"$match": {"tenant_id": tid, "customer_id": {"$in": cust_ids},
                     "status": {"$nin": ["PAID", "CANCELLED", "REFUNDED"]}}},
        {"$group": {"_id": "$customer_id",
                     "due_total": {"$sum": {"$ifNull": ["$balance_due", "$total_amount"]}},
                     "due_count": {"$sum": 1},
                     "oldest_due": {"$min": {"$ifNull": ["$due_date", "$created_at"]}}}},
    ]
    dues = {}
    async for row in db.invoices.aggregate(inv_pipeline):
        dues[row["_id"]] = row

    today = datetime.now(timezone.utc).date()
    now_local = datetime.now(timezone.utc)
    # 2 PM IST ≈ 08:30 UTC; use a simple UTC cutoff so the rule "not
    # completed before the scheduled date's 2 PM" is deterministic.
    TWO_PM_UTC_HOUR = 8   # 8:30 UTC = 14:00 IST
    THIRTEEN_DAYS_AGO = (now_local - timedelta(days=13)).isoformat()
    rows = []
    for c in customers:
        cid = c["id"]
        stats = sr_stats.get(cid) or {}
        last = stats.get("last") or {}
        due = dues.get(cid) or {}
        wallet = float(c.get("wallet_balance") or 0)
        due_days = None
        if due.get("oldest_due"):
            try:
                d = str(due["oldest_due"])[:10]
                due_days = (today - datetime.strptime(d, "%Y-%m-%d").date()).days
                if due_days < 0:
                    due_days = 0
            except Exception:
                due_days = None

        # Iter 220i — red-blink: any pending SR whose scheduled_date is
        # in the past, OR is today AND the clock already passed 2 PM IST.
        overdue_hit = None
        for p in stats.get("pending_scheduled") or []:
            sd_str = str(p.get("scheduled_date") or "")[:10]
            try:
                sd = datetime.strptime(sd_str, "%Y-%m-%d").date()
            except Exception:
                continue
            past_day = sd < today
            same_day_after_cutoff = (sd == today and (
                now_local.hour > TWO_PM_UTC_HOUR
                or (now_local.hour == TWO_PM_UTC_HOUR and now_local.minute >= 30)
            ))
            if past_day or same_day_after_cutoff:
                overdue_hit = {"id": p["id"], "status": p["status"],
                                "scheduled_date": sd_str}
                break

        # Iter 220i — green-blink: no SR created in the last 13 days.
        last_created = last.get("created_at") if last else None
        no_recent_sr = bool(cid) and (
            not last_created or str(last_created) < THIRTEEN_DAYS_AGO
        )

        rows.append({
            "customer_id": cid,
            "name": c.get("name"),
            "phone": c.get("phone"),
            "customer_code": c.get("customer_code"),
            "customer_type": c.get("customer_type"),
            "status": c.get("status"),
            "lsgd_id": c.get("lsgd_id"),
            "ward_id": c.get("ward_id"),
            "zone_id": c.get("zone_id"),
            "service_days": c.get("service_days") or [],
            "customer_created_at": c.get("created_at"),
            "responsible_field_staff_name": c.get("responsible_field_staff_name"),

            "wallet_balance": wallet,
            "wallet_low": wallet < 1000,

            "sr_total": stats.get("total") or 0,
            "sr_by_customer": stats.get("by_customer") or 0,
            "sr_by_office": stats.get("by_office") or 0,
            "last_sr_id": last.get("id"),
            "last_sr_no": last.get("request_no"),
            "last_sr_status": last.get("status"),
            "last_sr_at": last.get("created_at"),
            "last_sr_created_via": last.get("created_via"),

            "due_total": float(due.get("due_total") or 0),
            "due_count": int(due.get("due_count") or 0),
            "due_days": due_days,
            "bill_pending": bool(due.get("due_count")),

            # Iter 220i — attention flags for the UI blinkers
            "sr_overdue_red": bool(overdue_hit),
            "sr_overdue_info": overdue_hit,
            "no_recent_sr_green": no_recent_sr,
            "days_since_last_sr": (
                (today - datetime.fromisoformat(
                    last_created.replace("Z", "+00:00")
                ).date()).days
                if last_created else None
            ),
        })

    key = sort.lstrip("-")
    reverse = sort.startswith("-")
    def sort_key(r):
        v = r.get(key)
        if v is None:
            return "" if isinstance(key, str) else 0
        return v
    rows.sort(key=sort_key, reverse=reverse)

    return {"office_staff_id": target_id, "count": len(rows), "rows": rows}
