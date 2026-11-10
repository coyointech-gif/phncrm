"""Management reports · data context + finance / service / waste modules.

Finance figures reuse Invoice Analytics (`_dataset`, `_filtered`, `_aggregate`) and waste
billing reuses Waste Reports (`_build_waste_report`) so the definitions never diverge.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta

from core import db
from invoice_analytics_routes import F, _aggregate, _dataset, _filtered
from mgmt_report_core import kpi, module, section, snap, table, ts, ist_day
from pricing_routes import _build_waste_report

CLOSED = {"COMPLETED", "CANCELLED", "DELETED", "REJECTED"}
SR_FIELDS = ["id", "request_no", "customer_id", "customer_code", "status", "service_category", "service_type", "priority",
             "created_at", "completed_at", "field_completed_at", "cancelled_at", "deleted_at", "updated_at", "scheduled_date",
             "assigned_staff_id", "assigned_staff_name", "field_completed_by_staff_id", "zone_id", "ward_id", "invoice_id",
             "draft_invoice_id", "completion_due_at", "events.type", "events.ts"]
INV_FIELDS = ["id", "invoice_no", "customer_id", "service_request_id", "date", "created_at", "total", "gst_amount",
              "items", "payment_status", "balance_due", "status"]


class Ctx:
    def __init__(self, tid, P, now, base_url):
        self.tid, self.P, self.now, self.base_url = tid, P, now, base_url.rstrip("/")
        self.warnings: list = []

    def link(self, path):
        return f"{self.base_url}{path}"


async def load_ctx(tid, P, now, base_url) -> Ctx:
    c = Ctx(tid, P, now, base_url)
    c.ds = await _dataset(tid)
    c.fd = _filtered(c.ds, F())
    c.srs = await db.service_requests.find({"tenant_id": tid}, {"_id": 0, **dict.fromkeys(SR_FIELDS, 1)}).to_list(500000)
    for s in c.srs:
        s["_closed"] = _closed_ts(s)
        if s.get("status") in CLOSED and not s["_closed"]:
            s["_closed_guess"] = True
            s["_closed"] = ts(s.get("updated_at") or s.get("created_at"))
        s["_created"] = ts(s.get("created_at"))
    c.invoices = await db.invoices.find({"tenant_id": tid, "payment_status": {"$ne": "draft"}, "status": {"$ne": "draft"}},
                                        {"_id": 0, **dict.fromkeys(INV_FIELDS, 1)}).to_list(500000)
    for i in c.invoices:
        d = i.get("date") or i.get("created_at")
        i["_day"] = ist_day(d) if d and "T" in str(d) else (str(d)[:10] if d else None)
    c.custs = {x["id"]: x async for x in db.customers.find({"tenant_id": tid}, {
        "_id": 0, "id": 1, "customer_code": 1, "status": 1, "created_at": 1, "package_id": 1, "ward_id": 1, "ward_no": 1,
        "zone_id": 1, "lsgd_name": 1, "deleted_at": 1})}
    c.zones = {z["id"]: z.get("name") async for z in db.health_zones.find({"tenant_id": tid}, {"_id": 0, "id": 1, "name": 1})}
    return c


def _closed_ts(s):
    st = s.get("status")
    if st == "COMPLETED":
        return ts(s.get("completed_at") or s.get("field_completed_at"))
    if st == "CANCELLED":
        return ts(s.get("cancelled_at"))
    if st == "DELETED":
        return ts(s.get("deleted_at"))
    if st == "REJECTED":
        return ts(s.get("updated_at"))
    return None


def pending_at(c, t):
    return [s for s in c.srs if s["_created"] and s["_created"] < t and not (s["_closed"] and s["_closed"] < t)]


def open_now(c):
    return [s for s in c.srs if s.get("status") not in CLOSED]


def code(c, cid):
    return (c.custs.get(cid) or {}).get("customer_code") or (cid or "")[:8]


# ───────────────────────── Finance ─────────────────────────
@module("finance", "Financial performance")
async def finance(c: Ctx):
    P = c.P
    agg = {k: _aggregate(c.fd, p.lo, p.hi, "day")[1] for k, p in P.items()}
    A = lambda m: (lambda p: agg[p.key][m])  # noqa: E731
    raw = {i["id"]: i for i in c.invoices}
    inv = lambda p: [i for i in c.fd["invoices"] if p.has_day(i["date"])]  # noqa: E731
    lines = lambda p: [(i, it) for i in inv(p) for it in (raw.get(i["id"], {}).get("items") or [])]  # noqa: E731
    partial = lambda i: (not i["paid"]) and 0 < i["due"] < i["amount"]  # noqa: E731
    pkg_only = lambda r: any(it.get("package_id") for it in r.get("items") or []) and not any(  # noqa: E731
        float(it.get("amount") or 0) > 0 and not it.get("package_id") for it in r.get("items") or [])
    k = [
        kpi("inv_count", "Invoices (eligible)", "count", A("inv_generated"), P),
        kpi("inv_amount", "Invoice revenue", "inr", A("inv_generated_amt"), P),
        kpi("collected", "Payments collected", "inr", A("collected"), P),
        kpi("health_collected", "  of which healthcare", "inr", A("health_collected"), P),
        kpi("refunded", "Refunds", "inr", A("refunded"), P, "down"),
        kpi("inv_paid", "Paid invoices", "count", lambda p: sum(1 for i in inv(p) if i["paid"]), P),
        kpi("inv_unpaid", "Unpaid invoices", "count", lambda p: sum(1 for i in inv(p) if not i["paid"] and not partial(i)), P, "down"),
        kpi("inv_partial", "Partially paid invoices", "count", lambda p: sum(1 for i in inv(p) if partial(i)), P, "down"),
        kpi("gst", "GST on invoices", "inr", lambda p: sum(float(raw.get(i["id"], {}).get("gst_amount") or 0) for i in inv(p)), P),
        kpi("discounts", "Discounts", "inr", lambda p: sum(-float(it.get("amount") or 0) for _, it in lines(p)
                                                          if float(it.get("amount") or 0) < 0), P, "down"),
        kpi("pkg_only", "Package-only invoices", "count", lambda p: sum(1 for i in inv(p) if pkg_only(raw.get(i["id"], {}))), P),
        kpi("inv_no_sr", "Invoices without SR", "count", lambda p: sum(1 for i in inv(p) if not i.get("sr_id")), P, "down"),
    ]
    out_inv = sum(i["due"] for i in c.fd["invoices"] if not i["paid"])
    out_h = sum(h["amount"] for h in c.fd["health"] if h["pay"]["state"] == "unpaid")
    k.append(snap("outstanding", "Outstanding receivables (now)", "inr", out_inv + out_h))
    wallet = await db.customer_wallet_txns.find({"tenant_id": c.tid}, {"_id": 0, "kind": 1, "amount": 1, "created_at": 1, "status": 1}).to_list(200000)
    k.append(kpi("wallet_in", "Wallet recharges", "inr", lambda p: sum(float(w.get("amount") or 0) for w in wallet
                                                                     if p.has_ts(w.get("created_at")) and "recharge" in (w.get("kind") or "")), P))
    k.append(kpi("wallet_out", "Wallet debits", "inr", lambda p: sum(abs(float(w.get("amount") or 0)) for w in wallet
                                                                   if p.has_ts(w.get("created_at")) and "debit" in (w.get("kind") or "")), P))
    orders = await db.partner_orders.find({"tenant_id": c.tid}, {"_id": 0, "deposit_total": 1, "created_at": 1, "status": 1}).to_list(100000)
    k.append(kpi("deposits", "Caution deposits taken", "inr", lambda p: sum(float(o.get("deposit_total") or 0) for o in orders
                                                                          if p.has_ts(o.get("created_at")) and o.get("status") != "cancelled"), P))
    day, mtd = c.P["day"], c.P["mtd"]
    by_cat = defaultdict(lambda: [0, 0.0, 0, 0.0])
    for i in c.fd["invoices"]:
        for j, p in ((0, day), (2, mtd)):
            if p.has_day(i["date"]):
                by_cat[i.get("category") or "Uncategorised"][j] += 1
                by_cat[i.get("category") or "Uncategorised"][j + 1] += i["amount"]
    no_inv = [s for s in c.srs if s.get("status") == "COMPLETED" and mtd.has_ts(s["_closed"])
              and not s.get("invoice_id") and not s.get("draft_invoice_id")]
    groups = defaultdict(list)
    sr_groups = defaultdict(list)
    for i in c.invoices:
        if mtd.has_day(i["_day"]):
            groups[(i.get("customer_id"), i["_day"], float(i.get("total") or 0))].append(i)
            if i.get("service_request_id"):
                sr_groups[i["service_request_id"]].append(i)
    dups = [g for key, g in groups.items() if len(g) > 1 and key[2] > 0] + [g for g in sr_groups.values() if len(g) > 1]
    pays = await db.payments.find({"tenant_id": c.tid}, {"_id": 0, "status": 1, "created_at": 1, "amount": 1, "invoice_no": 1}).to_list(200000)
    stale = c.now - timedelta(hours=1)
    failed = lambda p: [x for x in pays if p.has_ts(x.get("created_at")) and (  # noqa: E731
        x.get("status") in ("failed", "orphan") or (x.get("status") == "created" and ts(x["created_at"]) < stale))]
    k.append(kpi("sr_no_invoice", "Completed SRs without invoice", "count",
                 lambda p: sum(1 for s in c.srs if s.get("status") == "COMPLETED" and p.has_ts(s["_closed"])
                               and not s.get("invoice_id") and not s.get("draft_invoice_id")), P, "down"))
    k.append(kpi("pay_failed", "Failed / abandoned payments", "count", lambda p: len(failed(p)), P, "down"))
    k.append(snap("dup_invoices", "Possible duplicate invoice groups (MTD)", "count", len(dups)))
    c.shared = getattr(c, "shared", {})
    c.shared.update(dups=len(dups), sr_no_invoice=len(no_inv), pay_failed_day=len(failed(day)), outstanding=out_inv + out_h)
    return section("finance", "Financial performance", k, [
        table("Revenue by service category", ["Category", "Invoices (period)", "Amount (period)", "Invoices (MTD)", "Amount (MTD)"],
              [[cat, v[0], round(v[1], 2), v[2], round(v[3], 2)] for cat, v in sorted(by_cat.items(), key=lambda x: -x[1][3])]),
        table("Completed SRs without invoice (MTD)", ["SR", "Customer", "Completed", "Link"],
              [[s.get("request_no"), code(c, s.get("customer_id")), ist_day(s["_closed"]), c.link(f"/operations/service-requests/{s['id']}")]
               for s in sorted(no_inv, key=lambda s: s["_closed"])]),
        table("Possible duplicate invoices (MTD)", ["Invoices", "Customer", "Invoice date", "Amount"],
              [[", ".join(x.get("invoice_no") or "" for x in g), code(c, g[0].get("customer_id")), g[0]["_day"],
                float(g[0].get("total") or 0)] for g in dups]),
    ], notes=["Invoice revenue (by invoice date) and payments collected (by paid date) are different measures.",
              "Caution deposits and wallet recharges are not revenue."],
        unavailable=["Credit notes are not recorded in the system."])


# ───────────────────────── Service requests ─────────────────────────
@module("service_ops", "Service operations")
async def service_ops(c: Ctx):
    P = c.P
    ev = lambda p, types: sum(1 for s in c.srs if any(e.get("type") in types and p.has_ts(e.get("ts")) for e in s.get("events") or []))  # noqa: E731
    created = lambda p: [s for s in c.srs if p.has_ts(s.get("created_at"))]  # noqa: E731
    done = lambda p: [s for s in c.srs if s.get("status") == "COMPLETED" and p.has_ts(s["_closed"])]  # noqa: E731
    resched = await db.sr_reschedule_history.find({"tenant_id": c.tid}, {"_id": 0, "service_request_id": 1, "created_at": 1}).to_list(200000)

    def avg_hours(p):
        h = [(s["_closed"] - s["_created"]).total_seconds() / 3600 for s in done(p) if s["_created"]]
        return round(sum(h) / len(h), 1) if h else None

    def sla(p):
        d = [s for s in done(p) if ts(s.get("completion_due_at"))]
        return round(100 * sum(1 for s in d if s["_closed"] <= ts(s["completion_due_at"])) / len(d), 1) if d else None

    rate = lambda p: round(100 * len(done(p)) / len(created(p)), 1) if created(p) else None  # noqa: E731
    on = open_now(c)
    today = c.now.date().isoformat()
    unassigned = sum(1 for s in on if not s.get("assigned_staff_id"))
    overdue = [s for s in on if (s.get("scheduled_date") or "9999")[:10] < today or (ts(s.get("completion_due_at")) and ts(s["completion_due_at"]) < c.now)]
    health = c.fd["health"]
    k = [
        kpi("sr_opening", "Opening pending SRs", "count", lambda p: len(pending_at(c, p.start)), P, "down"),
        kpi("sr_created", "SRs created", "count", lambda p: len(created(p)), P),
        kpi("sr_assigned", "SRs assigned / reassigned", "count", lambda p: ev(p, {"scheduled", "assigned", "reassigned", "accepted_by_agent"}), P),
        kpi("sr_completed", "SRs completed", "count", lambda p: len(done(p)), P),
        kpi("sr_cancelled", "SRs cancelled", "count", lambda p: sum(1 for s in c.srs if s.get("status") == "CANCELLED" and p.has_ts(s["_closed"])), P, "down"),
        kpi("sr_deleted", "SRs deleted", "count", lambda p: sum(1 for s in c.srs if s.get("status") == "DELETED" and p.has_ts(s["_closed"])), P, "down"),
        kpi("sr_reopened", "SRs reopened", "count", lambda p: ev(p, {"reopened", "reopen"}), P, "down"),
        kpi("sr_rescheduled", "SRs rescheduled", "count", lambda p: sum(1 for r in resched if p.has_ts(r.get("created_at"))), P, "down"),
        kpi("sr_closing", "Closing pending SRs", "count", lambda p: len(pending_at(c, p.end)), P, "down"),
        kpi("sr_rate", "Completion rate %", "pct", rate, P),
        kpi("sr_avg_hours", "Avg completion time (h)", "hours", avg_hours, P, "down"),
        kpi("sr_sla", "SLA compliance %", "pct", sla, P),
        kpi("hc_created", "Healthcare requests created", "count", lambda p: sum(1 for h in health if p.has_day(h["created"])), P),
        kpi("hc_completed", "Healthcare requests completed", "count", lambda p: sum(1 for h in health if p.has_day(h["completed"])), P),
        snap("sr_open_now", "Open SRs (now)", "count", len(on)),
        snap("sr_overdue", "Overdue SRs (now)", "count", len(overdue)),
        snap("sr_unassigned", "Unassigned open SRs (now)", "count", unassigned),
        snap("sr_today", "SRs scheduled today", "count", sum(1 for s in on if (s.get("scheduled_date") or "")[:10] == today)),
    ]
    warn = []
    for key in ("day", "mtd"):
        p = P[key]
        o, cr, cl = len(pending_at(c, p.start)), len(created(p)), len(pending_at(c, p.end))
        closed = sum(1 for s in c.srs if p.has_ts(s["_closed"]) and s["_created"] and s["_created"] < p.end)
        if o + cr - closed != cl:
            warn.append(f"{key}: opening {o} + created {cr} − closed {closed} ≠ closing {cl}")
    guessed = sum(1 for s in c.srs if s.get("_closed_guess"))
    if guessed:
        warn.append(f"{guessed} closed SRs have no completion/cancel timestamp — last-update time used.")
    ia_created = _aggregate(c.fd, P["day"].lo, P["day"].hi, "day")[1]["sr_created"]
    ours = sum(1 for s in created(P["day"]) if s.get("status") not in {"CANCELLED", "DELETED", "REJECTED"})
    if abs(ia_created - ours) > 0:
        warn.append(f"SR created (excl. cancelled) {ours} vs Invoice Analytics {int(ia_created)} for the day.")
    day = P["day"]

    def grp(keyf, label):
        g = defaultdict(lambda: [0, 0, 0])
        for s in created(day):
            g[keyf(s)][0] += 1
        for s in done(day):
            g[keyf(s)][1] += 1
        for s in on:
            g[keyf(s)][2] += 1
        return table(f"SRs by {label}", [label.title(), "Created", "Completed", "Open now"],
                     [[n, *v] for n, v in sorted(g.items(), key=lambda x: -sum(x[1]))])
    cust_open = Counter(s.get("customer_id") for s in on)
    c.shared = getattr(c, "shared", {})
    c.shared.update(overdue=len(overdue), unassigned=unassigned, sr_warn=len(warn))
    return section("service_ops", "Service operations", k, [
        grp(lambda s: s.get("service_category") or "—", "category"),
        grp(lambda s: s.get("service_type") or "—", "service type"),
        grp(lambda s: c.zones.get(s.get("zone_id")) or "No zone", "zone"),
        grp(lambda s: s.get("assigned_staff_name") or "Unassigned", "staff"),
        table("Open SRs by status (now)", ["Status", "Count"], Counter(s.get("status") for s in on).most_common()),
        table("Customers with several open SRs", ["Customer", "Open SRs", "Link"],
              [[code(c, cid), n, c.link(f"/customers/{cid}")] for cid, n in cust_open.most_common() if n > 1 and cid]),
        table("Oldest overdue SRs", ["SR", "Customer", "Scheduled", "Staff", "Link"],
              [[s.get("request_no"), code(c, s.get("customer_id")), (s.get("scheduled_date") or "")[:10], s.get("assigned_staff_name") or "Unassigned",
                c.link(f"/operations/service-requests/{s['id']}")] for s in sorted(overdue, key=lambda s: s.get("scheduled_date") or "")]),
    ], warnings=warn, notes=["Hygiene = waste SRs; healthcare = health service requests + partner bookings."])


# ───────────────────────── Waste ─────────────────────────
@module("waste", "Waste collection")
async def waste(c: Ctx):
    P = c.P
    cust = await db.qr_chain_of_custody.find({"tenant_id": c.tid}, {"_id": 0, "event": 1, "weight_kg": 1, "waste_type_id": 1,
                                                                    "customer_id": 1, "actor_name": 1, "timestamp": 1}).to_list(500000)
    att = await db.attendance.find({"tenant_id": c.tid}, {"_id": 0, "date": 1, "staff_name": 1, "vehicle_id": 1, "total_kg": 1, "bags_collected": 1}).to_list(200000)
    bags = await db.bag_requests.find({"tenant_id": c.tid}, {"_id": 0, "waste_category": 1, "quantity": 1, "total_amount": 1,
                                                             "payment_status": 1, "status": 1, "created_at": 1}).to_list(100000)
    wt = {w["id"]: w.get("waste_name") async for w in db.waste_types.find({"tenant_id": c.tid}, {"_id": 0, "id": 1, "waste_name": 1})}
    veh = {v["id"]: v.get("vehicle_no") async for v in db.vehicles.find({"tenant_id": c.tid}, {"_id": 0, "id": 1, "vehicle_no": 1})}
    wr = {k: await _build_waste_report(c.tid, "custom", p.lo, p.hi) for k, p in P.items()}
    raw = lambda p: [i for i in c.invoices if p.has_day(i["_day"])]  # noqa: E731
    wline = lambda p, f: sum(float(it.get("qty_kg") or 0) for i in raw(p) for it in i.get("items") or []  # noqa: E731
                             if it.get("waste_type_id") and f(float(it.get("amount") or 0)))
    pkg_fee = lambda p: sum(float(it.get("amount") or 0) for i in raw(p) for it in i.get("items") or [] if it.get("package_id"))  # noqa: E731
    ev_kg = lambda p, e: sum(float(x.get("weight_kg") or 0) for x in cust if x.get("event") == e and p.has_ts(x.get("timestamp")))  # noqa: E731
    done = lambda p: sum(1 for s in c.srs if s.get("status") == "COMPLETED" and p.has_ts(s["_closed"]))  # noqa: E731
    today = c.now.date().isoformat()
    missed = lambda p: sum(1 for s in c.srs if p.has_day(s.get("scheduled_date")) and (s.get("scheduled_date") or "")[:10] < today  # noqa: E731
                           and (s.get("status") not in CLOSED or s.get("status") == "CANCELLED"))
    k = [
        kpi("w_sr_created", "Collection SRs created", "count", lambda p: sum(1 for s in c.srs if p.has_ts(s.get("created_at"))), P),
        kpi("w_pickups", "Successful pickups", "count", done, P),
        kpi("w_missed", "Missed pickups", "count", missed, P, "down"),
        kpi("w_kg_verified", "Waste weighed (custody records)", "kg", lambda p: ev_kg(p, "collected"), P),
        kpi("w_kg_attendance", "Waste reported by staff (attendance)", "kg",
            lambda p: sum(float(a.get("total_kg") or 0) for a in att if p.has_day(a.get("date"))), P),
        kpi("w_kg_transported", "Transported", "kg", lambda p: ev_kg(p, "transported"), P),
        kpi("w_kg_disposed", "Disposal confirmed", "kg", lambda p: ev_kg(p, "disposed"), P),
        kpi("w_kg_billed", "Billed waste (invoice lines)", "kg", lambda p: wr[p.key]["totals"].get("billed_kg", 0.0), P),
        kpi("w_kg_covered", "  package-covered (₹0 lines)", "kg", lambda p: wline(p, lambda a: a == 0), P),
        kpi("w_kg_extra", "  additional billable", "kg", lambda p: wline(p, lambda a: a > 0), P),
        kpi("w_rev", "Waste charges (per-kg lines)", "inr", lambda p: wr[p.key]["totals"].get("revenue", 0.0), P),
        kpi("w_pkg_fees", "Package fees", "inr", pkg_fee, P),
        kpi("w_inv_value", "Total value of related invoices", "inr", lambda p: wr[p.key]["totals"].get("invoiced_amount", 0.0), P),
        kpi("w_bags", "Bags & consumables sold", "count", lambda p: sum(int(b.get("quantity") or 0) for b in bags
                                                                       if p.has_ts(b.get("created_at")) and b.get("status") != "cancelled"), P),
        kpi("w_bag_rev", "Bag sales value", "inr", lambda p: sum(float(b.get("total_amount") or 0) for b in bags
                                                                if p.has_ts(b.get("created_at")) and b.get("payment_status") == "paid"), P),
    ]
    day = P["day"]
    by_type, by_ward = defaultdict(float), defaultdict(float)
    for x in cust:
        if x.get("event") == "collected" and day.has_ts(x.get("timestamp")):
            by_type[wt.get(x.get("waste_type_id")) or "Unspecified"] += float(x.get("weight_kg") or 0)
            cu = c.custs.get(x.get("customer_id")) or {}
            by_ward[(cu.get("lsgd_name") or "—") + (f" · ward {cu['ward_no']}" if cu.get("ward_no") else "")] += float(x.get("weight_kg") or 0)
    st, vh = defaultdict(lambda: [0.0, 0]), defaultdict(lambda: [0.0, 0])
    for a in att:
        if day.has_day(a.get("date")):
            st[a.get("staff_name") or "—"][0] += float(a.get("total_kg") or 0)
            st[a.get("staff_name") or "—"][1] += int(a.get("bags_collected") or 0)
            vh[veh.get(a.get("vehicle_id")) or "No vehicle"][0] += float(a.get("total_kg") or 0)
            vh[veh.get(a.get("vehicle_id")) or "No vehicle"][1] += 1
    warn = []
    incomplete = sum(1 for x in cust if x.get("event") == "collected" and day.has_ts(x.get("timestamp")) and not x.get("weight_kg"))
    if incomplete:
        warn.append(f"{incomplete} collection records in the period have no weight.")
    c.shared = getattr(c, "shared", {})
    c.shared.update(incomplete_collections=incomplete, missed_day=missed(day))
    return section("waste", "Waste collection", k, [
        table("Weighed waste by category (period)", ["Waste type", "kg"], [[n, round(v, 2)] for n, v in sorted(by_type.items(), key=lambda x: -x[1])]),
        table("Billed waste by type (Waste Reports, period)", ["Waste type", "Billed kg", "Waste charges", "Invoices"],
              [[r.get("waste_name"), r.get("billed_kg"), r.get("revenue"), r.get("invoice_count")] for r in wr["day"].get("rows", []) if r.get("billed_kg")]),
        table("Staff-wise collection (attendance)", ["Staff", "kg", "Bags"], [[n, round(v[0], 2), v[1]] for n, v in sorted(st.items(), key=lambda x: -x[1][0])]),
        table("Vehicle-wise collection", ["Vehicle", "kg", "Shifts"], [[n, round(v[0], 2), v[1]] for n, v in sorted(vh.items(), key=lambda x: -x[1][0])]),
        table("Ward-wise weighed waste", ["Ward", "kg"], [[n, round(v, 2)] for n, v in sorted(by_ward.items(), key=lambda x: -x[1])]),
    ], warnings=warn, notes=["Operational weight comes from weighing / custody and attendance records; billed kg comes from invoices.",
                             "Waste charges are only per-kg lines — never the same as total invoice revenue."])
