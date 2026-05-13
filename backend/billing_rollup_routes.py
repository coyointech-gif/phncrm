"""Phase 6 — Unified billing & CRM rollup.

Aggregates revenue across the full Rescigo ecosystem so finance/admin teams
can see a single P&L view spanning:

    1. Waste invoices       (collection: invoices)
    2. Commerce sales       (collection: partner_orders, item.type == 'sale')
    3. Equipment rentals    (collection: partner_orders, item.type == 'rental')
    4. Doctor consultations (collection: health_bookings, type == 'doctor')
    5. Lab tests            (collection: health_bookings, type == 'lab')
    6. Ambulance            (collection: health_bookings, type == 'ambulance')
    7. Platform commission  (computed: partner-side revenue × commission_pct)

Each section is exposed as JSON and as a CSV export so finance can drop
the numbers into their own spreadsheets.

All endpoints require admin+ role and are tenant-scoped. Date filtering
is by `created_at` ISO string (we store dates as strings everywhere, so
range queries are lexicographic — works because every date is in the same
+00:00 ISO format).

`collected` vs `booked` rules:
    • Waste invoice: collected = payment_status in {paid, partially_paid};
                     booked = total
    • Partner order: collected = payment_status == 'paid' OR (cod and status=='delivered');
                     booked = total
    • Health bookings: collected = status == 'completed';
                     booked = amount (only when status != 'cancelled' / 'no_show')
"""
import csv
import io
import logging
from collections import defaultdict
from datetime import datetime, timezone, timedelta, date as date_cls
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from core import db, require_roles

logger = logging.getLogger("billing_rollup")

router = APIRouter(prefix="/admin/finance/rollup", tags=["finance-rollup"])
ADMIN_DEP = require_roles("superadmin", "admin", "manager", "office_staff", "office")


SOURCES = [
    "waste_invoice", "commerce_sale", "commerce_rental",
    "health_doctor", "health_lab", "health_ambulance",
    "platform_commission",
]

SOURCE_LABELS = {
    "waste_invoice":       "Waste collection",
    "commerce_sale":       "Retail / Pharmacy",
    "commerce_rental":     "Equipment rentals",
    "health_doctor":       "Doctor consultations",
    "health_lab":          "Lab tests",
    "health_ambulance":    "Ambulance",
    "platform_commission": "Platform commission",
}


# ============================================================
# Date helpers
# ============================================================
def _default_window():
    """Default: last 30 days inclusive."""
    today = datetime.now(timezone.utc).date()
    return (today - timedelta(days=29)).isoformat(), today.isoformat()


def _parse_range(from_: Optional[str], to_: Optional[str]) -> tuple[str, str, str, str]:
    """Returns (from_iso, to_iso, from_d, to_d).
    `from_d`/`to_d` are bare YYYY-MM-DD strings used for $regex day matching."""
    f_d, t_d = from_, to_
    if not f_d or not t_d:
        df, dt = _default_window()
        f_d = f_d or df
        t_d = t_d or dt
    try:
        date_cls.fromisoformat(f_d)
        date_cls.fromisoformat(t_d)
    except Exception:
        raise HTTPException(400, "from/to must be YYYY-MM-DD")
    # `created_at` is "YYYY-MM-DDTHH:MM:SS+00:00" so lex range works.
    f_iso = f"{f_d}T00:00:00+00:00"
    # Exclusive upper bound = start of next day
    t_plus = (date_cls.fromisoformat(t_d) + timedelta(days=1)).isoformat()
    t_iso = f"{t_plus}T00:00:00+00:00"
    return f_iso, t_iso, f_d, t_d


def _prev_window(f_d: str, t_d: str) -> tuple[str, str]:
    """Returns the equally-long window immediately before."""
    f = date_cls.fromisoformat(f_d)
    t = date_cls.fromisoformat(t_d)
    span = (t - f).days + 1
    pt = f - timedelta(days=1)
    pf = pt - timedelta(days=span - 1)
    return pf.isoformat(), pt.isoformat()


def _pct_change(curr: float, prev: float) -> Optional[float]:
    if prev == 0:
        return None if curr == 0 else 100.0
    return round((curr - prev) / prev * 100, 1)


# ============================================================
# Per-source pullers
# ============================================================
async def _waste_rows(tenant_id: str, f_iso: str, t_iso: str) -> list[dict]:
    cur = db.invoices.find({
        "tenant_id": tenant_id,
        "created_at": {"$gte": f_iso, "$lt": t_iso},
    }, {"_id": 0, "id": 1, "invoice_no": 1, "total": 1, "payment_status": 1,
         "customer_id": 1, "customer": 1, "created_at": 1}).sort("created_at", 1)
    rows = []
    async for r in cur:
        cust = r.get("customer") or {}
        rows.append({
            "source": "waste_invoice",
            "ref_id": r.get("id"),
            "ref_no": r.get("invoice_no") or "—",
            "customer_id": r.get("customer_id") or cust.get("id"),
            "customer_name": cust.get("name"),
            "partner_id": None,
            "partner_name": None,
            "amount_booked": float(r.get("total") or 0),
            "amount_collected": float(r.get("total") or 0) if r.get("payment_status") in {"paid", "partially_paid"} else 0.0,
            "status": r.get("payment_status") or "unpaid",
            "date": (r.get("created_at") or "")[:10],
        })
    return rows


async def _commerce_rows(tenant_id: str, f_iso: str, t_iso: str) -> list[dict]:
    cur = db.partner_orders.find({
        "tenant_id": tenant_id,
        "created_at": {"$gte": f_iso, "$lt": t_iso},
    }, {"_id": 0}).sort("created_at", 1)
    rows = []
    async for r in cur:
        # Split sale vs rental by item composition. We split the order's
        # total proportionally so the rollup never double-counts.
        items = r.get("items") or []
        sale_total = sum(float(i.get("line_total") or 0) for i in items if i.get("type") == "sale")
        rental_total = sum(float(i.get("line_total") or 0) for i in items if i.get("type") == "rental")
        sub_total = sale_total + rental_total
        order_total = float(r.get("total") or 0)
        # If totals diverge (deposits, GST, delivery fees), allocate the
        # delta proportionally
        if sub_total > 0:
            sale_amt = order_total * (sale_total / sub_total)
            rental_amt = order_total * (rental_total / sub_total)
        else:
            sale_amt = order_total
            rental_amt = 0.0
        collected = (
            r.get("payment_status") == "paid"
            or (r.get("payment_method") == "cod" and r.get("status") == "delivered")
        )
        common = {
            "ref_id": r["id"],
            "ref_no": r.get("order_no", "—"),
            "customer_id": r.get("customer_id"),
            "customer_name": r.get("customer_name"),
            "partner_id": r.get("partner_id"),
            "partner_name": r.get("partner_name"),
            "status": r.get("status"),
            "date": (r.get("created_at") or "")[:10],
        }
        if sale_amt > 0:
            rows.append({**common, "source": "commerce_sale",
                          "amount_booked": round(sale_amt, 2),
                          "amount_collected": round(sale_amt, 2) if collected else 0.0})
        if rental_amt > 0:
            rows.append({**common, "source": "commerce_rental",
                          "amount_booked": round(rental_amt, 2),
                          "amount_collected": round(rental_amt, 2) if collected else 0.0})
    return rows


async def _health_rows(tenant_id: str, f_iso: str, t_iso: str) -> list[dict]:
    cur = db.health_bookings.find({
        "tenant_id": tenant_id,
        "created_at": {"$gte": f_iso, "$lt": t_iso},
    }, {"_id": 0}).sort("created_at", 1)
    rows = []
    async for r in cur:
        status = r.get("status", "")
        amount = float(r.get("amount") or 0)
        # cancelled/no_show contribute 0 to booked AND collected
        if status in {"cancelled", "no_show"}:
            booked = 0.0
        else:
            booked = amount
        collected = amount if status == "completed" else 0.0
        sub = r.get("type")    # doctor / lab / ambulance
        rows.append({
            "source": f"health_{sub}",
            "ref_id": r["id"],
            "ref_no": r.get("no", "—"),
            "customer_id": r.get("customer_id"),
            "customer_name": (r.get("details") or {}).get("patient_name"),
            "partner_id": r.get("partner_id"),
            "partner_name": r.get("partner_name"),
            "amount_booked": booked,
            "amount_collected": collected,
            "status": status,
            "date": (r.get("created_at") or "")[:10],
        })
    return rows


async def _commission_rows(tenant_id: str, partner_rows: list[dict]) -> list[dict]:
    """Compute per-partner commission rows from already-fetched partner-side
    revenue (commerce + health). Looks up commission_pct on the partner doc."""
    # Index commission rates
    partner_ids = list({r["partner_id"] for r in partner_rows if r.get("partner_id")})
    rates: dict = {}
    if partner_ids:
        async for p in db.service_partners.find(
            {"tenant_id": tenant_id, "id": {"$in": partner_ids}},
            {"_id": 0, "id": 1, "name": 1, "commission_pct": 1},
        ):
            rates[p["id"]] = (p.get("commission_pct", 0), p["name"])
    out = []
    for r in partner_rows:
        pid = r.get("partner_id")
        if not pid or pid not in rates:
            continue
        pct, pname = rates[pid]
        if pct <= 0:
            continue
        out.append({
            "source": "platform_commission",
            "ref_id": r["ref_id"],
            "ref_no": r.get("ref_no"),
            "customer_id": r.get("customer_id"),
            "customer_name": r.get("customer_name"),
            "partner_id": pid,
            "partner_name": pname,
            "amount_booked": round(r["amount_booked"] * pct / 100, 2),
            "amount_collected": round(r["amount_collected"] * pct / 100, 2),
            "status": r.get("status"),
            "date": r.get("date"),
        })
    return out


async def _all_rows(tenant_id: str, f_iso: str, t_iso: str) -> list[dict]:
    waste = await _waste_rows(tenant_id, f_iso, t_iso)
    comm = await _commerce_rows(tenant_id, f_iso, t_iso)
    health = await _health_rows(tenant_id, f_iso, t_iso)
    # Commission earned only on partner-side rows (commerce + health)
    commission = await _commission_rows(tenant_id, comm + health)
    return waste + comm + health + commission


# ============================================================
# Endpoints
# ============================================================
@router.get("/summary")
async def rollup_summary(
    from_: Optional[str] = Query(None, alias="from"),
    to_: Optional[str] = Query(None, alias="to"),
    user: dict = Depends(ADMIN_DEP),
):
    f_iso, t_iso, f_d, t_d = _parse_range(from_, to_)
    rows = await _all_rows(user["tenant_id"], f_iso, t_iso)
    # Build per-source rollup
    by_src_b: dict = defaultdict(float)
    by_src_c: dict = defaultdict(float)
    counts: dict = defaultdict(int)
    for r in rows:
        by_src_b[r["source"]] += r["amount_booked"]
        by_src_c[r["source"]] += r["amount_collected"]
        counts[r["source"]] += 1
    by_source = []
    for s in SOURCES:
        by_source.append({
            "source": s,
            "label": SOURCE_LABELS[s],
            "booked": round(by_src_b.get(s, 0), 2),
            "collected": round(by_src_c.get(s, 0), 2),
            "count": counts.get(s, 0),
        })
    grand_b = round(sum(by_src_b.values()), 2)
    grand_c = round(sum(by_src_c.values()), 2)

    # Previous-period comparison
    pf, pt = _prev_window(f_d, t_d)
    pf_iso, pt_iso, _, _ = _parse_range(pf, pt)
    prev_rows = await _all_rows(user["tenant_id"], pf_iso, pt_iso)
    prev_b = sum(r["amount_booked"] for r in prev_rows)
    prev_c = sum(r["amount_collected"] for r in prev_rows)

    # Unique customers + repeat metric (current window)
    cust_orders: dict = defaultdict(int)
    for r in rows:
        cid = r.get("customer_id")
        if cid:
            cust_orders[cid] += 1
    unique_customers = len(cust_orders)
    repeat_customers = sum(1 for v in cust_orders.values() if v > 1)

    return {
        "window": {"from": f_d, "to": t_d},
        "prev_window": {"from": pf, "to": pt},
        "by_source": by_source,
        "totals": {
            "booked": grand_b,
            "collected": grand_c,
            "outstanding": round(grand_b - grand_c, 2),
            "booked_prev": round(prev_b, 2),
            "collected_prev": round(prev_c, 2),
            "booked_pct_change": _pct_change(grand_b, prev_b),
            "collected_pct_change": _pct_change(grand_c, prev_c),
        },
        "customers": {
            "unique": unique_customers,
            "repeat": repeat_customers,
            "repeat_rate_pct": round(repeat_customers / unique_customers * 100, 1) if unique_customers else 0.0,
        },
    }


@router.get("/customer-clv")
async def customer_clv(
    from_: Optional[str] = Query(None, alias="from"),
    to_: Optional[str] = Query(None, alias="to"),
    limit: int = 50,
    user: dict = Depends(ADMIN_DEP),
):
    """Top customers by lifetime value in window.
    `lifetime` here = booked across waste + commerce + health for the window.
    """
    f_iso, t_iso, f_d, t_d = _parse_range(from_, to_)
    rows = await _all_rows(user["tenant_id"], f_iso, t_iso)
    by_cust: dict = defaultdict(lambda: {
        "customer_id": None, "name": None, "phone": None,
        "orders": 0, "booked": 0.0, "collected": 0.0,
        "last_activity": "",
        "sources": set(),
    })
    for r in rows:
        cid = r.get("customer_id")
        # Skip commission rows from CLV (already attributed to source row)
        if r["source"] == "platform_commission":
            continue
        if not cid:
            continue
        c = by_cust[cid]
        c["customer_id"] = cid
        if not c["name"] and r.get("customer_name"):
            c["name"] = r["customer_name"]
        c["orders"] += 1
        c["booked"] += r["amount_booked"]
        c["collected"] += r["amount_collected"]
        if r.get("date") > c["last_activity"]:
            c["last_activity"] = r["date"]
        c["sources"].add(r["source"])

    # Hydrate customer phone/name
    cust_ids = list(by_cust.keys())
    if cust_ids:
        async for cust in db.customers.find(
            {"id": {"$in": cust_ids}},
            {"_id": 0, "id": 1, "name": 1, "phone": 1},
        ):
            if cust["id"] in by_cust:
                by_cust[cust["id"]]["phone"] = cust.get("phone")
                if not by_cust[cust["id"]]["name"]:
                    by_cust[cust["id"]]["name"] = cust.get("name")

    rows_out = []
    for c in by_cust.values():
        c["booked"] = round(c["booked"], 2)
        c["collected"] = round(c["collected"], 2)
        c["sources"] = sorted(c["sources"])
        rows_out.append(c)
    rows_out.sort(key=lambda x: x["booked"], reverse=True)
    return {"window": {"from": f_d, "to": t_d},
             "customers": rows_out[:limit],
             "total": len(rows_out)}


@router.get("/partner-performance")
async def partner_performance(
    from_: Optional[str] = Query(None, alias="from"),
    to_: Optional[str] = Query(None, alias="to"),
    limit: int = 100,
    user: dict = Depends(ADMIN_DEP),
):
    f_iso, t_iso, f_d, t_d = _parse_range(from_, to_)
    rows = await _all_rows(user["tenant_id"], f_iso, t_iso)
    # Group commerce + health revenue (excluding waste, which has no partner)
    by_partner: dict = defaultdict(lambda: {
        "partner_id": None, "name": None, "category": None, "subcategory": None,
        "orders": 0, "completed": 0, "cancelled": 0,
        "revenue_booked": 0.0, "revenue_collected": 0.0,
        "commission_booked": 0.0, "commission_collected": 0.0,
        "customers": set(),
        "sources": set(),
    })
    for r in rows:
        pid = r.get("partner_id")
        if not pid:
            continue
        if r["source"] == "platform_commission":
            by_partner[pid]["commission_booked"] += r["amount_booked"]
            by_partner[pid]["commission_collected"] += r["amount_collected"]
            continue
        p = by_partner[pid]
        p["partner_id"] = pid
        p["name"] = p["name"] or r.get("partner_name")
        p["orders"] += 1
        if r.get("status") in {"completed", "delivered"}:
            p["completed"] += 1
        if r.get("status") in {"cancelled", "no_show"}:
            p["cancelled"] += 1
        p["revenue_booked"] += r["amount_booked"]
        p["revenue_collected"] += r["amount_collected"]
        if r.get("customer_id"):
            p["customers"].add(r["customer_id"])
        p["sources"].add(r["source"])

    # Hydrate category info
    pids = list(by_partner.keys())
    if pids:
        async for sp in db.service_partners.find(
            {"id": {"$in": pids}},
            {"_id": 0, "id": 1, "category": 1, "subcategory": 1, "commission_pct": 1, "name": 1},
        ):
            if sp["id"] in by_partner:
                by_partner[sp["id"]]["category"] = sp.get("category")
                by_partner[sp["id"]]["subcategory"] = sp.get("subcategory")
                by_partner[sp["id"]]["commission_pct"] = sp.get("commission_pct")
                if not by_partner[sp["id"]]["name"]:
                    by_partner[sp["id"]]["name"] = sp.get("name")

    out = []
    for p in by_partner.values():
        aov = round(p["revenue_booked"] / p["orders"], 2) if p["orders"] else 0
        comp = round(p["completed"] / p["orders"] * 100, 1) if p["orders"] else 0
        out.append({
            **p,
            "revenue_booked": round(p["revenue_booked"], 2),
            "revenue_collected": round(p["revenue_collected"], 2),
            "commission_booked": round(p["commission_booked"], 2),
            "commission_collected": round(p["commission_collected"], 2),
            "unique_customers": len(p["customers"]),
            "aov": aov,
            "completion_rate_pct": comp,
            "customers": None,        # don't leak ids
            "sources": sorted(p["sources"]),
        })
    out.sort(key=lambda x: x["revenue_booked"], reverse=True)
    return {"window": {"from": f_d, "to": t_d},
             "partners": out[:limit],
             "total": len(out)}


@router.get("/timeseries")
async def timeseries(
    from_: Optional[str] = Query(None, alias="from"),
    to_: Optional[str] = Query(None, alias="to"),
    granularity: str = "day",
    user: dict = Depends(ADMIN_DEP),
):
    if granularity not in {"day", "month"}:
        raise HTTPException(400, "granularity must be 'day' or 'month'")
    f_iso, t_iso, f_d, t_d = _parse_range(from_, to_)
    rows = await _all_rows(user["tenant_id"], f_iso, t_iso)
    bucket: dict = defaultdict(lambda: {s: 0.0 for s in SOURCES})
    for r in rows:
        d = r.get("date", "")
        key = d if granularity == "day" else d[:7]   # YYYY-MM
        if not key:
            continue
        bucket[key][r["source"]] += r["amount_booked"]
    series = []
    for key in sorted(bucket.keys()):
        row = {"date": key, "total": 0.0}
        for s in SOURCES:
            v = round(bucket[key][s], 2)
            row[s] = v
            row["total"] += v
        row["total"] = round(row["total"], 2)
        series.append(row)
    return {"window": {"from": f_d, "to": t_d},
             "granularity": granularity,
             "series": series,
             "sources": [{"key": s, "label": SOURCE_LABELS[s]} for s in SOURCES]}


# ============================================================
# CSV exports
# ============================================================
def _csv_response(rows: list[dict], headers: list[str], filename: str) -> StreamingResponse:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=headers, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        # Stringify list/None for CSV
        clean = {}
        for k in headers:
            v = r.get(k)
            if isinstance(v, list):
                v = ", ".join(map(str, v))
            elif v is None:
                v = ""
            clean[k] = v
        w.writerow(clean)
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/export/revenue.csv")
async def export_revenue_csv(
    from_: Optional[str] = Query(None, alias="from"),
    to_: Optional[str] = Query(None, alias="to"),
    source: Optional[str] = None,
    user: dict = Depends(ADMIN_DEP),
):
    f_iso, t_iso, f_d, t_d = _parse_range(from_, to_)
    rows = await _all_rows(user["tenant_id"], f_iso, t_iso)
    if source:
        rows = [r for r in rows if r["source"] == source]
    rows.sort(key=lambda x: x.get("date", ""), reverse=True)
    return _csv_response(
        rows,
        headers=["date", "source", "ref_no", "customer_name", "partner_name",
                  "status", "amount_booked", "amount_collected"],
        filename=f"rescigo-revenue-{f_d}-to-{t_d}.csv",
    )


@router.get("/export/customer-clv.csv")
async def export_customer_clv_csv(
    from_: Optional[str] = Query(None, alias="from"),
    to_: Optional[str] = Query(None, alias="to"),
    user: dict = Depends(ADMIN_DEP),
):
    f_iso, t_iso, f_d, t_d = _parse_range(from_, to_)
    data = await customer_clv(from_=from_, to_=to_, limit=10000, user=user)
    return _csv_response(
        data["customers"],
        headers=["customer_id", "name", "phone", "orders", "booked",
                  "collected", "last_activity", "sources"],
        filename=f"rescigo-customer-clv-{f_d}-to-{t_d}.csv",
    )


@router.get("/export/partner-performance.csv")
async def export_partner_csv(
    from_: Optional[str] = Query(None, alias="from"),
    to_: Optional[str] = Query(None, alias="to"),
    user: dict = Depends(ADMIN_DEP),
):
    f_iso, t_iso, f_d, t_d = _parse_range(from_, to_)
    data = await partner_performance(from_=from_, to_=to_, limit=10000, user=user)
    return _csv_response(
        data["partners"],
        headers=["partner_id", "name", "category", "subcategory",
                  "orders", "completed", "cancelled", "completion_rate_pct",
                  "unique_customers", "aov",
                  "revenue_booked", "revenue_collected",
                  "commission_booked", "commission_collected",
                  "sources"],
        filename=f"rescigo-partner-perf-{f_d}-to-{t_d}.csv",
    )
