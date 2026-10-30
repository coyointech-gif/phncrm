"""Iter 189 — Operations Timing dashboard.

New tab under Operations that lists, for each completed task:
  - field staff name
  - customer name
  - items collected (waste categories)
  - number of bags
  - total weight (kg)
  - start_time / submit_time / duration
Filters: date, lsgd_id, health_zone_id, field_staff_id.
Exports: CSV, PDF.
"""
from __future__ import annotations
import csv
from core import SafeCsvWriter
import io
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from core import (
    db, require_roles, ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR,
)

router = APIRouter(tags=["operations-timing"])

REPORT_ROLES = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR)


async def _rows(
    tid: str,
    date_from: Optional[str],
    date_to: Optional[str],
    lsgd_id: Optional[str],
    health_zone_id: Optional[str],
    field_staff_id: Optional[str],
    limit: int,
) -> list[dict]:
    q: dict = {"tenant_id": tid, "status": "completed",
                "start_time": {"$exists": True, "$ne": None},
                "end_time":   {"$exists": True, "$ne": None}}
    if date_from and date_to:
        q["date"] = {"$gte": date_from, "$lte": date_to}
    elif date_from:
        q["date"] = {"$gte": date_from}
    elif date_to:
        q["date"] = {"$lte": date_to}
    if field_staff_id:
        q["assigned_staff_id"] = field_staff_id

    tasks = await db.tasks.find(
        q,
        {"_id": 0, "id": 1, "date": 1, "customer_id": 1,
          "assigned_staff_id": 1, "start_time": 1, "end_time": 1,
          "service_request_id": 1},
    ).sort([("date", -1), ("start_time", -1)]).limit(limit).to_list(limit)
    if not tasks:
        return []

    cust_ids = list({t.get("customer_id") for t in tasks if t.get("customer_id")})
    staff_ids = list({t.get("assigned_staff_id") for t in tasks if t.get("assigned_staff_id")})

    cust_q: dict = {"tenant_id": tid, "id": {"$in": cust_ids}}
    if lsgd_id:         cust_q["lsgd_id"] = lsgd_id
    if health_zone_id:  cust_q["health_zone_id"] = health_zone_id
    cust_map: dict = {}
    async for c in db.customers.find(cust_q, {
        "_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1,
        "lsgd_id": 1, "health_zone_id": 1,
    }):
        cust_map[c["id"]] = c

    # If LSGD / zone filter narrowed customers, drop the tasks that
    # don't match.
    if lsgd_id or health_zone_id:
        tasks = [t for t in tasks if t.get("customer_id") in cust_map]

    staff_map: dict = {
        s["id"]: s
        for s in await db.field_staff.find(
            {"tenant_id": tid, "id": {"$in": staff_ids}},
            {"_id": 0, "id": 1, "name": 1, "phone": 1, "code": 1},
        ).to_list(1000)
    }

    # Aggregate bags + weights per task.
    tids = [t["id"] for t in tasks]
    bag_agg: dict = {}
    async for row in db.qr_bags.aggregate([
        {"$match": {"tenant_id": tid, "task_id": {"$in": tids},
                    "status": {"$in": ["collected", "received", "processed"]}}},
        {"$group": {
            "_id": "$task_id",
            "count": {"$sum": 1},
            "weight_kg": {"$sum": "$collected_weight_kg"},
            "categories": {"$addToSet": "$waste_category"},
        }},
    ]):
        bag_agg[row["_id"]] = row

    # Include manual / non-QR waste weights persisted by the invoice.
    # The staff-app invoice writer stores each waste row inside
    # invoice.items[] as {label, qty_kg, waste_type_id, ...}. We sum
    # qty_kg for rows that actually reference a waste type (skips the
    # package_quota_summary / section headers).
    # Non-QR rows have no qr_code, so we count them as "extra lines"
    # separately from qr_bags to avoid double-counting.
    inv_agg: dict = {}
    async for inv in db.invoices.find(
        {"tenant_id": tid, "task_id": {"$in": tids}},
        {"_id": 0, "task_id": 1, "items": 1},
    ):
        add_kg = 0.0
        add_bags = 0
        for it in (inv.get("items") or []):
            qkg = it.get("qty_kg")
            if qkg is None:
                continue
            try:
                qkg = float(qkg)
            except (TypeError, ValueError):
                continue
            if qkg <= 0:
                continue
            if it.get("qr_code"):
                # Already counted by the qr_bags aggregation — skip.
                continue
            add_kg += qkg
            add_bags += 1
        if add_kg or add_bags:
            inv_agg[inv["task_id"]] = {"add_kg": add_kg, "add_bags": add_bags}

    out: list[dict] = []
    for t in tasks:
        cust = cust_map.get(t.get("customer_id")) or {}
        staff = staff_map.get(t.get("assigned_staff_id")) or {}
        bag = bag_agg.get(t["id"]) or {"count": 0, "weight_kg": 0.0, "categories": []}
        inv = inv_agg.get(t["id"]) or {"add_kg": 0.0, "add_bags": 0}
        # Iter 189.1 — merge non-QR invoice weights so manual/bulky
        # collections count in bags + total_weight.
        total_bags = int(bag.get("count", 0)) + int(inv.get("add_bags", 0))
        total_kg = float(bag.get("weight_kg") or 0) + float(inv.get("add_kg") or 0)
        # Duration
        try:
            s = datetime.fromisoformat(t["start_time"].replace("Z", "+00:00"))
            e = datetime.fromisoformat(t["end_time"].replace("Z", "+00:00"))
            duration_min = round((e - s).total_seconds() / 60.0, 1)
        except (ValueError, KeyError, AttributeError):
            duration_min = None
        cats = [c for c in (bag.get("categories") or []) if c]
        out.append({
            "task_id": t["id"],
            "date": t.get("date"),
            "customer_id": cust.get("id"),
            "customer_name": cust.get("name") or "—",
            "customer_code": cust.get("customer_code"),
            "customer_phone": cust.get("phone"),
            "lsgd_id": cust.get("lsgd_id"),
            "health_zone_id": cust.get("health_zone_id"),
            "field_staff_id": staff.get("id"),
            "field_staff_name": staff.get("name") or "—",
            "field_staff_code": staff.get("code"),
            "items_collected": ", ".join(sorted(cats)) if cats else "—",
            "bag_count": total_bags,
            "total_weight_kg": round(total_kg, 2),
            "start_time": t.get("start_time"),
            "submit_time": t.get("end_time"),
            "duration_min": duration_min,
        })
    return out


@router.get("/operations/timing")
async def operations_timing(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    lsgd_id: Optional[str] = None,
    health_zone_id: Optional[str] = None,
    field_staff_id: Optional[str] = None,
    limit: int = Query(2000, ge=1, le=20000),
    user: dict = Depends(require_roles(*REPORT_ROLES)),
):
    tid = user["tenant_id"]
    rows = await _rows(tid, date_from, date_to, lsgd_id, health_zone_id,
                        field_staff_id, limit)
    return {"count": len(rows), "rows": rows}


@router.get("/operations/timing/export")
async def operations_timing_export(
    fmt: str = "csv",
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    lsgd_id: Optional[str] = None,
    health_zone_id: Optional[str] = None,
    field_staff_id: Optional[str] = None,
    user: dict = Depends(require_roles(*REPORT_ROLES)),
):
    tid = user["tenant_id"]
    rows = await _rows(tid, date_from, date_to, lsgd_id, health_zone_id,
                        field_staff_id, 20000)
    header = ["Date", "Field staff", "Customer", "Customer code",
               "Items collected", "Bags", "Total kg",
               "Start time", "Submit time", "Duration (min)"]

    def _row(r):
        return [r["date"] or "", r["field_staff_name"], r["customer_name"],
                r.get("customer_code") or "", r["items_collected"],
                r["bag_count"], r["total_weight_kg"],
                r["start_time"] or "", r["submit_time"] or "",
                r["duration_min"] if r["duration_min"] is not None else ""]

    if fmt == "pdf":
        # ReportLab landscape table
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.platypus import (
            SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer,
        )
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet
        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=landscape(A4),
                                 leftMargin=18, rightMargin=18,
                                 topMargin=18, bottomMargin=18)
        styles = getSampleStyleSheet()
        story = [
            Paragraph("<b>Operations timing</b>", styles["Title"]),
            Paragraph(
                f"Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}"
                + (f" · {date_from} → {date_to}" if date_from and date_to else ""),
                styles["Normal"],
            ),
            Spacer(1, 8),
        ]
        data = [header] + [_row(r) for r in rows]
        # Compact by truncating long cells.
        data = [[(str(c)[:40] + "…") if len(str(c)) > 40 else c for c in r] for r in data]
        tbl = Table(data, repeatRows=1)
        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2D5A27")),
            ("TEXTCOLOR",  (0, 0), (-1, 0), colors.white),
            ("FONTSIZE",   (0, 0), (-1, -1), 7),
            ("GRID",       (0, 0), (-1, -1), 0.25, colors.HexColor("#CCCCCC")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1),
              [colors.white, colors.HexColor("#F7F6F2")]),
            ("VALIGN",     (0, 0), (-1, -1), "TOP"),
        ]))
        story.append(tbl)
        doc.build(story)
        buf.seek(0)
        return StreamingResponse(
            buf, media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="ops-timing.pdf"'},
        )

    # CSV default.
    out = io.StringIO()
    w = SafeCsvWriter(out)
    w.writerow(header)
    for r in rows:
        w.writerow(_row(r))
    return StreamingResponse(
        io.BytesIO(out.getvalue().encode()), media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="ops-timing.csv"'},
    )
