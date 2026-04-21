"""Module 13: Analytics & Reports — aggregations + CSV export."""
import csv
import io
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from datetime import datetime, timezone, timedelta
from core import db, get_current_user, require_roles

router = APIRouter(tags=["analytics"])


async def _count(collection: str, tenant_id: str, extra: dict = None):
    q = {"tenant_id": tenant_id}
    if extra:
        q.update(extra)
    return await db[collection].count_documents(q)


@router.get("/analytics/overview")
async def overview(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    # totals
    customers = await _count("customers", tid)
    approved = await _count("customers", tid, {"status": "approved"})
    tasks_all = await _count("tasks", tid)
    completed = await _count("tasks", tid, {"status": "completed"})
    missed = await _count("tasks", tid, {"status": "missed"})
    # revenue
    rev_paid = await db.transactions.aggregate([
        {"$match": {"tenant_id": tid, "status": "paid"}},
        {"$group": {"_id": None, "amount": {"$sum": "$amount"}}},
    ]).to_list(1)
    # waste
    waste_total = await db.qr_bags.aggregate([
        {"$match": {"tenant_id": tid, "status": {"$in": ["received", "processed"]}}},
        {"$group": {"_id": None, "kg": {"$sum": "$received_weight_kg"}}},
    ]).to_list(1)

    completion = round(completed / tasks_all * 100, 1) if tasks_all else 0
    return {
        "customers": customers, "approved_customers": approved,
        "tasks_total": tasks_all, "tasks_completed": completed, "tasks_missed": missed,
        "completion_rate": completion,
        "revenue": rev_paid[0]["amount"] if rev_paid else 0,
        "waste_kg": round(waste_total[0]["kg"], 2) if waste_total else 0,
        "alerts_open": await _count("alerts", tid, {"status": "open"}),
        "leads_total": await _count("leads", tid),
        "leads_converted": await _count("leads", tid, {"status": "converted"}),
        "tickets_open": await _count("tickets", tid, {"status": {"$in": ["open", "in_progress"]}}),
    }


@router.get("/analytics/operations")
async def ops_analytics(days: int = 30, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
    pipeline = [
        {"$match": {"tenant_id": tid, "date": {"$gte": cutoff}}},
        {"$group": {"_id": {"date": "$date", "status": "$status"}, "count": {"$sum": 1}}},
        {"$sort": {"_id.date": 1}},
    ]
    rows = await db.tasks.aggregate(pipeline).to_list(5000)
    # reshape into date -> {status: count}
    by_date = {}
    for r in rows:
        d = r["_id"]["date"]
        by_date.setdefault(d, {"date": d, "completed": 0, "missed": 0, "pending": 0, "in_progress": 0})
        by_date[d][r["_id"]["status"]] = r["count"]
    return list(by_date.values())


@router.get("/analytics/staff")
async def staff_analytics(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    pipeline = [
        {"$match": {"tenant_id": tid, "assigned_staff_id": {"$ne": None}}},
        {"$group": {"_id": {"staff": "$assigned_staff_id", "status": "$status"}, "count": {"$sum": 1}}},
    ]
    rows = await db.tasks.aggregate(pipeline).to_list(2000)
    by_staff = {}
    for r in rows:
        s = r["_id"]["staff"]
        by_staff.setdefault(s, {"staff_id": s, "completed": 0, "missed": 0, "pending": 0, "in_progress": 0, "total": 0})
        by_staff[s][r["_id"]["status"]] = r["count"]
        by_staff[s]["total"] += r["count"]
    # attach names
    ids = list(by_staff.keys())
    names = await db.field_staff.find({"tenant_id": tid, "id": {"$in": ids}},
                                       {"_id": 0, "id": 1, "name": 1, "role": 1}).to_list(500)
    nmap = {n["id"]: n for n in names}
    out = []
    for sid, row in by_staff.items():
        n = nmap.get(sid)
        row["name"] = n["name"] if n else sid
        row["role"] = n["role"] if n else "?"
        row["efficiency"] = round(row["completed"] / row["total"] * 100, 1) if row["total"] else 0
        out.append(row)
    out.sort(key=lambda r: r["completed"], reverse=True)
    return out


@router.get("/analytics/customer")
async def customer_analytics(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    by_status = {}
    for s in ["approved", "pending", "rejected"]:
        by_status[s] = await _count("customers", tid, {"status": s})
    by_type = {}
    for t in ["residential", "commercial"]:
        by_type[t] = await _count("customers", tid, {"customer_type": t})
    # top customers by revenue (paid invoices)
    pipeline = [
        {"$match": {"tenant_id": tid, "payment_status": "paid", "customer_id": {"$ne": None}}},
        {"$group": {"_id": "$customer_id", "name": {"$first": "$customer.name"},
                    "revenue": {"$sum": "$total"}, "invoices": {"$sum": 1}}},
        {"$sort": {"revenue": -1}},
        {"$limit": 10},
    ]
    top = await db.invoices.aggregate(pipeline).to_list(10)
    return {
        "by_status": [{"name": k, "value": v} for k, v in by_status.items()],
        "by_type": [{"name": k, "value": v} for k, v in by_type.items()],
        "top_customers": [{"customer_id": r["_id"], "name": r.get("name"),
                            "revenue": round(r["revenue"], 2), "invoices": r["invoices"]}
                          for r in top],
    }


@router.get("/analytics/waste")
async def waste_analytics(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    # waste by waste_type (via qr_bags.waste_type_id + waste_types.co2_factor)
    pipeline = [
        {"$match": {"tenant_id": tid, "status": {"$in": ["received", "processed"]}}},
        {"$group": {"_id": "$waste_type_id", "kg": {"$sum": "$received_weight_kg"},
                    "bags": {"$sum": 1}}},
    ]
    rows = await db.qr_bags.aggregate(pipeline).to_list(200)
    wt_ids = [r["_id"] for r in rows if r["_id"]]
    wts = await db.waste_types.find({"tenant_id": tid, "id": {"$in": wt_ids}},
                                     {"_id": 0}).to_list(200)
    wmap = {w["id"]: w for w in wts}
    total_kg = 0.0
    total_co2 = 0.0
    breakdown = []
    for r in rows:
        wt = wmap.get(r["_id"])
        name = wt["waste_name"] if wt else "Unclassified"
        co2_factor = float(wt.get("co2_factor", 0)) if wt else 0
        kg = round(float(r["kg"]) if r["kg"] else 0, 2)
        co2 = round(kg * co2_factor, 2)
        total_kg += kg
        total_co2 += co2
        breakdown.append({"waste_name": name, "kg": kg, "bags": r["bags"], "co2_kg": co2})
    breakdown.sort(key=lambda x: x["kg"], reverse=True)
    return {"total_kg": round(total_kg, 2), "total_co2_kg": round(total_co2, 2),
            "breakdown": breakdown}


@router.get("/analytics/compliance")
async def compliance(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    total_tasks = await _count("tasks", tid)
    completed = await _count("tasks", tid, {"status": "completed"})
    missed = await _count("tasks", tid, {"status": "missed"})
    manual_scans = await _count("qr_bags", tid, {"manual_flag": True})
    total_scans = await _count("qr_bags", tid, {"status": {"$in": ["received", "processed"]}})
    mismatches = await _count("disposal_checkins", tid, {"mismatch": True})
    reconciled = await _count("disposal_checkins", tid, {"status": "reconciled"})
    fraud_alerts = await _count("alerts", tid, {"type": {"$regex": "^fraud\\."}})
    return {
        "service_compliance_pct": round(completed / total_tasks * 100, 1) if total_tasks else 100,
        "missed_task_pct": round(missed / total_tasks * 100, 1) if total_tasks else 0,
        "manual_scan_pct": round(manual_scans / total_scans * 100, 1) if total_scans else 0,
        "reconciliation_mismatch_pct": round(mismatches / reconciled * 100, 1) if reconciled else 0,
        "total_fraud_alerts": fraud_alerts,
    }


# ---------------- CSV Export ----------------
def _csv_response(rows, fieldnames, filename):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fieldnames, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]), media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/analytics/export")
async def export(report: str = Query("customers"),
                 user: dict = Depends(require_roles("superadmin", "admin", "manager"))):
    tid = user["tenant_id"]
    if report == "customers":
        rows = await db.customers.find({"tenant_id": tid}, {"_id": 0}).to_list(10000)
        fields = ["name", "phone", "email", "status", "customer_type",
                  "latitude", "longitude", "address", "created_at"]
        return _csv_response(rows, fields, "customers.csv")
    if report == "invoices":
        rows = await db.invoices.find({"tenant_id": tid}, {"_id": 0}).to_list(10000)
        flat = [{"invoice_no": r["invoice_no"], "date": r.get("date"),
                 "customer_name": r["customer"].get("name") if r.get("customer") else "",
                 "subtotal": r["subtotal"], "gst_amount": r["gst_amount"],
                 "total": r["total"], "payment_status": r["payment_status"]}
                for r in rows]
        return _csv_response(flat, list(flat[0].keys()) if flat else ["invoice_no"],
                             "invoices.csv")
    if report == "tasks":
        rows = await db.tasks.find({"tenant_id": tid}, {"_id": 0}).to_list(10000)
        fields = ["id", "customer_name", "date", "status", "assigned_staff_id",
                  "start_time", "end_time", "updated_at"]
        return _csv_response(rows, fields, "tasks.csv")
    return {"error": "unknown report"}
