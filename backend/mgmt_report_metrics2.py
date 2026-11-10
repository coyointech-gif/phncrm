"""Management reports · healthcare / customers / support / staff / subscriptions & system modules."""
from __future__ import annotations

import asyncio
from collections import Counter, defaultdict
from datetime import timedelta, timezone

from core import db
from mgmt_report_core import kpi, module, section, snap, table, ts, ist_day
from mgmt_report_metrics import Ctx, code, open_now
from service_due_routes import _base as due_base, _shape as due_shape

DONE = {"completed", "delivered", "checked_out", "closed", "done"}
DEAD = {"cancelled", "rejected", "no_show"}
CONFIRMED = {"confirmed", "dispatched", "assigned", "scheduled", "triaged", "checked_in", "en_route_hospital",
             "accepted", "out_for_delivery", "en_route", "on_scene"}
HC_CATS = ["Pharmacy & medicine orders", "Lab test bookings", "Ambulance", "Home nursing", "Medical equipment rental",
           "Medical equipment sales", "Doctor consultations", "Other healthcare"]


def _cat(text: str) -> str:
    t = (text or "").lower()
    for kw, cat in (("ambul", "Ambulance"), ("nurs", "Home nursing"), ("lab", "Lab test bookings"),
                    ("consult", "Doctor consultations"), ("doctor", "Doctor consultations"), ("gp ", "Doctor consultations"),
                    ("pharm", "Pharmacy & medicine orders"), ("medicine", "Pharmacy & medicine orders")):
        if kw in t + " ":
            return cat
    return "Other healthcare"


def _rec(cat, d, created, status, done_at, amount):
    st = (status or "").lower()
    return {"cat": cat, "created": created, "st": "completed" if st in DONE else "cancelled" if st in DEAD
            else "confirmed" if st in CONFIRMED else "pending", "done_at": done_at if st in DONE else None,
            "dead_at": (d.get("cancelled_at") or d.get("updated_at")) if st in DEAD else None, "amount": float(amount or 0)}


@module("healthcare", "Healthcare services")
async def healthcare(c: Ctx):
    t = c.tid
    recs = []
    async for h in db.health_service_requests.find({"tenant_id": t}, {"_id": 0, "history": 0}):
        recs.append(_rec(_cat(f"{h.get('service_name')} {h.get('service_code')}"), h, h.get("created_at"), h.get("status"),
                         h.get("completed_at") or h.get("updated_at"), (h.get("payment") or {}).get("amount")))
    async for b in db.health_bookings.find({"tenant_id": t}, {"_id": 0, "timeline": 0, "details": 0}):
        recs.append(_rec({"ambulance": "Ambulance", "doctor": "Doctor consultations", "lab": "Lab test bookings"}.get(b.get("type"), _cat(b.get("type"))),
                         b, b.get("created_at"), b.get("status"), b.get("updated_at"), b.get("amount")))
    async for m in db.ambulance_missions.find({"tenant_id": t}, {"_id": 0, "history": 0}):
        recs.append(_rec("Ambulance", m, m.get("created_at"), m.get("status"), m.get("completed_at") or m.get("updated_at"), m.get("fare")))
    async for v in db.nurse_visits.find({"tenant_id": t}, {"_id": 0}):
        recs.append(_rec("Home nursing", v, v.get("created_at"), v.get("status"), v.get("completed_at"), v.get("amount")))
    async for o in db.op_bookings.find({"tenant_id": t}, {"_id": 0}):
        recs.append(_rec("Doctor consultations", o, o.get("booked_at") or o.get("created_at"), o.get("status"),
                         o.get("checked_out_at") or o.get("checked_in_at"), o.get("fee")))
    async for o in db.partner_orders.find({"tenant_id": t}, {"_id": 0, "items": 0, "events": 0}):
        sub = f"{o.get('partner_category')} {o.get('partner_subcategory')}".lower()
        cat = ("Medical equipment rental" if o.get("has_rental") else "Medical equipment sales" if "equip" in sub
               else "Pharmacy & medicine orders" if ("pharm" in sub or "medic" in sub) else "Other healthcare")
        recs.append(_rec(cat, o, o.get("created_at"), o.get("status"), o.get("updated_at"), o.get("total")))
    P = c.P
    rows, unavailable = [], []
    for cat in HC_CATS:
        r = [x for x in recs if x["cat"] == cat]
        if not r:
            unavailable.append(f"{cat}: no records — not an active business line yet.")
            continue
        for pk in ("day", "mtd"):
            p = P[pk]
            made = [x for x in r if p.has_ts(x["created"])]
            rows.append([cat, "Period" if pk == "day" else "MTD", len(made), sum(1 for x in made if x["st"] == "confirmed"),
                         sum(1 for x in r if p.has_ts(x["done_at"])), sum(1 for x in r if p.has_ts(x["dead_at"])),
                         round(sum(x["amount"] for x in made if x["st"] != "cancelled"), 2)])
        rows[-1].append(sum(1 for x in r if x["st"] in ("pending", "confirmed")))
        rows[-2].append("")
    live = lambda p: [x for x in recs if p.has_ts(x["created"])]  # noqa: E731
    k = [kpi("hc_new", "Healthcare requests created", "count", lambda p: len(live(p)), P),
         kpi("hc_done", "Healthcare requests completed", "count", lambda p: sum(1 for x in recs if p.has_ts(x["done_at"])), P),
         kpi("hc_value", "Healthcare booking value", "inr", lambda p: sum(x["amount"] for x in live(p) if x["st"] != "cancelled"), P),
         snap("hc_pending", "Healthcare actions outstanding (now)", "count", sum(1 for x in recs if x["st"] in ("pending", "confirmed")))]
    return section("healthcare", "Healthcare services", k, [
        table("By healthcare category", ["Category", "Span", "Created", "Confirmed", "Completed", "Cancelled", "Value", "Outstanding now"], rows, 30)],
        unavailable=unavailable, notes=["Booking value is the quoted amount of non-cancelled bookings, not cash received."])


@module("customers", "Customer intelligence")
async def customers(c: Ctx):
    P = c.P
    paid = defaultdict(list)
    for p in c.fd["payments"]:
        if p.get("customer_id") and p.get("on") and not p.get("refunded"):
            paid[p["customer_id"]].append(p["on"])
    first_paid = {cid: min(v) for cid, v in paid.items()}
    inv_days = defaultdict(list)
    for i in c.fd["invoices"]:
        if i.get("customer_id") and i["date"]:
            inv_days[i["customer_id"]].append(i["date"])
    act = defaultdict(list)
    for s in c.srs:
        if s.get("status") == "COMPLETED" and s["_closed"]:
            act[s.get("customer_id")].append(ist_day(s["_closed"]))
    for cid, ds in inv_days.items():
        act[cid] += ds

    def repeat(p):
        return sum(1 for cid, ds in inv_days.items() if any(p.has_day(d) for d in ds) and any(d < p.lo for d in ds))

    def reactivated(p):
        gap = (p.start - timedelta(days=60)).date().isoformat()
        return sum(1 for cid, ds in act.items() if any(p.has_day(d) for d in ds)
                   and not any(gap <= d < p.lo for d in ds) and any(d < gap for d in ds))
    live = [x for x in c.custs.values() if not x.get("deleted_at")]
    rows = await due_base(c.tid)
    today = c.now.date()
    due = await asyncio.to_thread(due_shape, rows, today, "due", 0, 3, None, None, None, None, None, "any", "overdue_desc")
    missed = await asyncio.to_thread(due_shape, rows, today, "missed", 0, 3, None, None, None, None, None, "any", "missed_desc")
    overdue = [r for r in due if (r.get("overdue_days") or 0) > 0]
    open_t = await db.tickets.distinct("customer_id", {"tenant_id": c.tid, "status": {"$ne": "closed"}})
    owe = defaultdict(float)
    for i in c.fd["invoices"]:
        if not i["paid"] and i["due"] > 0 and i.get("customer_id"):
            owe[i["customer_id"]] += i["due"]
    pkg_last = {}
    for i in c.invoices:
        if any(it.get("package_id") for it in i.get("items") or []) and i["_day"]:
            pkg_last[i.get("customer_id")] = max(pkg_last.get(i.get("customer_id"), ""), i["_day"])
    soon = (today + timedelta(days=7)).isoformat()
    renew = [cid for cid, d in pkg_last.items() if (c.custs.get(cid) or {}).get("package_id")
             and (ts(d + "T00:00:00+05:30") + timedelta(days=30)).date().isoformat() <= soon]
    k = [kpi("cu_new", "New registrations", "count", lambda p: sum(1 for x in live if p.has_ts(x.get("created_at"))), P),
         kpi("cu_first_pay", "First-time paying customers", "count", lambda p: sum(1 for d in first_paid.values() if p.has_day(d)), P),
         kpi("cu_repeat", "Repeat invoiced customers", "count", repeat, P),
         kpi("cu_reactivated", "Reactivated (no activity 60+ days before)", "count", reactivated, P),
         snap("cu_active", "Active customers (now)", "count", sum(1 for x in live if x.get("status") in ("active", "approved")), "up"),
         snap("cu_inactive", "Inactive customers (now)", "count", sum(1 for x in live if x.get("status") == "inactive")),
         snap("cu_overdue", "Customers with overdue service", "count", len(overdue)),
         snap("cu_missed", "Customers with a missed visit", "count", len(missed)),
         snap("cu_complaints", "Customers with unresolved complaints", "count", len([x for x in open_t if x])),
         snap("cu_renewals", "Package renewals due within 7 days", "count", len(renew)),
         snap("cu_dues", "Customers with outstanding dues", "count", len(owe))]
    c.shared = getattr(c, "shared", {})
    c.shared.update(cust_overdue=len(overdue), cust_missed=len(missed), renewals=len(renew))
    return section("customers", "Customer intelligence", k, [
        table("Most overdue services", ["Customer", "Zone", "Last service", "Days overdue", "Open SR", "Link"],
              [[r.get("customer_code"), r.get("zone_name") or "—", r.get("last_service") or "Never", r["overdue_days"],
                (r.get("open_sr") or {}).get("no") or "None", c.link(f"/customers/{r['id']}")] for r in overdue]),
        table("Missed visits", ["Customer", "SR", "Scheduled", "Days late", "Link"],
              [[r.get("customer_code"), r["missed_sr"].get("no"), str(r["missed_sr"].get("sched"))[:10], r.get("missed_days"),
                c.link(f"/customers/{r['id']}")] for r in missed]),
        table("Largest outstanding dues", ["Customer", "Due", "Link"],
              [[code(c, cid), round(v, 2), c.link(f"/customers/{cid}")] for cid, v in sorted(owe.items(), key=lambda x: -x[1])]),
    ], notes=["Customer codes only — no phone numbers or addresses are included in reports."])


@module("support", "Support, chat & calls")
async def support(c: Ctx):
    P, t = c.P, c.tid
    tk = await db.tickets.find({"tenant_id": t}, {"_id": 0, "ticket_no": 1, "status": 1, "priority": 1, "created_at": 1, "closed_at": 1,
                                                  "tags": 1, "ai_tag": 1, "assigned_to_names": 1, "activity_log.kind": 1, "activity_log.at": 1,
                                                  "customer_id": 1}).to_list(200000)
    open_t = [x for x in tk if x.get("status") != "closed"]
    over = [x for x in open_t if ts(x.get("created_at")) and ts(x["created_at"]) < c.now - timedelta(hours=48)]

    def res_h(p):
        h = [(ts(x["closed_at"]) - ts(x["created_at"])).total_seconds() / 3600 for x in tk if p.has_ts(x.get("closed_at")) and ts(x.get("created_at"))]
        return round(sum(h) / len(h), 1) if h else None
    reopen = lambda p: sum(1 for x in tk for a in x.get("activity_log") or [] if "reopen" in (a.get("kind") or "") and p.has_ts(a.get("at")))  # noqa: E731
    since = c.P["mtd_prev"].start.astimezone(timezone.utc).isoformat()
    msgs = await db.chat_messages.find({"tenant_id": t, "created_at": {"$gte": since}}, {"_id": 0, "conversation_id": 1, "sender": 1, "created_at": 1}).to_list(500000)
    convs = await db.chat_conversations.find({"tenant_id": t}, {"_id": 0, "id": 1, "status": 1, "unread_count_staff": 1, "last_message_at": 1, "customer_id": 1}).to_list(200000)
    by_conv = defaultdict(list)
    for m in sorted(msgs, key=lambda m: m.get("created_at") or ""):
        by_conv[m.get("conversation_id")].append(m)
    last = {x["_id"]: x for x in await db.chat_messages.aggregate([
        {"$match": {"tenant_id": t, "sender": {"$in": ["customer", "staff", "bot"]}}}, {"$sort": {"created_at": -1}},
        {"$group": {"_id": "$conversation_id", "sender": {"$first": "$sender"}, "at": {"$first": "$created_at"}}}]).to_list(200000)}
    open_c = [x for x in convs if x.get("status") != "closed"]
    unans = [(x, last[x["id"]]["at"]) for x in open_c if (last.get(x["id"]) or {}).get("sender") == "customer"]
    oldest = min((ts(a) for _, a in unans if ts(a)), default=None)
    first = {cid: ms[0]["created_at"] for cid, ms in by_conv.items()}

    def frt(p):
        out = []
        for cid, ms in by_conv.items():
            cm = next((m for m in ms if m["sender"] == "customer" and p.has_ts(m["created_at"])), None)
            sm = next((m for m in ms if cm and m["sender"] == "staff" and m["created_at"] > cm["created_at"]), None)
            if cm and sm:
                out.append((ts(sm["created_at"]) - ts(cm["created_at"])).total_seconds() / 60)
        return round(sum(out) / len(out), 1) if out else None
    calls = await db.phone_calls.find({"tenant_id": t}, {"_id": 0, "type": 1, "started_at": 1, "created_at": 1}).to_list(200000)
    call = lambda ty: (lambda p: sum(1 for x in calls if x.get("type") == ty and p.has_ts(x.get("started_at") or x.get("created_at"))))  # noqa: E731
    k = [kpi("tk_new", "New tickets", "count", lambda p: sum(1 for x in tk if p.has_ts(x.get("created_at"))), P, "down"),
         kpi("tk_resolved", "Resolved tickets", "count", lambda p: sum(1 for x in tk if p.has_ts(x.get("closed_at"))), P),
         kpi("tk_reopened", "Reopened tickets", "count", reopen, P, "down"),
         kpi("tk_res_h", "Avg resolution time (h)", "hours", res_h, P, "down"),
         snap("tk_open", "Open tickets (now)", "count", len(open_t)),
         snap("tk_overdue", "Tickets open 48h+ (now)", "count", len(over)),
         kpi("ch_new", "New chat conversations", "count", lambda p: sum(1 for a in first.values() if p.has_ts(a)), P),
         kpi("ch_msgs", "Customer messages received", "count", lambda p: sum(1 for m in msgs if m["sender"] == "customer" and p.has_ts(m["created_at"])), P),
         kpi("ch_frt", "Avg first staff response (min)", "minutes", frt, P, "down"),
         snap("ch_unread_msgs", "Unread messages (now)", "count", sum(int(x.get("unread_count_staff") or 0) for x in open_c)),
         snap("ch_unread_convs", "Unread conversations (now)", "count", sum(1 for x in open_c if (x.get("unread_count_staff") or 0) > 0)),
         snap("ch_unanswered", "Unanswered conversations (now)", "count", len(unans)),
         snap("ch_oldest_h", "Oldest unanswered chat (hours)", "hours", round((c.now - oldest).total_seconds() / 3600, 1) if oldest else 0)]
    if calls:
        k += [kpi("call_in", "Incoming calls", "count", call("incoming"), P), kpi("call_out", "Outgoing calls", "count", call("outgoing"), P),
              kpi("call_missed", "Missed calls", "count", call("missed"), P, "down")]
    cats = Counter((x.get("ai_tag") or (x.get("tags") or ["Untagged"])[0]) for x in tk if P["mtd"].has_ts(x.get("created_at")))
    pr = {"urgent": 0, "high": 1, "medium": 2, "low": 3}
    acts = sorted(open_t, key=lambda x: (pr.get((x.get("priority") or "medium").lower(), 2), x.get("created_at") or ""))
    c.shared = getattr(c, "shared", {})
    c.shared.update(tk_overdue=len(over), ch_unanswered=len(unans), ch_oldest_h=k[12]["now"])
    return section("support", "Support, chat & calls", k, [
        table("Tickets by complaint category (MTD)", ["Category", "Tickets"], cats.most_common()),
        table("Priority ticket actions", ["Ticket", "Priority", "Age (h)", "Responsible", "Link"],
              [[x.get("ticket_no"), x.get("priority"), round((c.now - ts(x["created_at"])).total_seconds() / 3600, 1) if ts(x.get("created_at")) else "",
                ", ".join(x.get("assigned_to_names") or []) or "Support desk (unassigned)", c.link("/crm/tickets")] for x in acts]),
        table("Unanswered chats", ["Customer", "Waiting (h)", "Link"],
              [[code(c, x.get("customer_id")), round((c.now - ts(a)).total_seconds() / 3600, 1) if ts(a) else "", c.link("/crm/chats")]
               for x, a in sorted(unans, key=lambda y: y[1] or "")]),
    ], unavailable=[] if calls else ["Call records are not integrated yet."])


@module("staff", "Staff & field operations")
async def staff(c: Ctx):
    P, t = c.P, c.tid
    fs = await db.field_staff.find({"tenant_id": t, "is_test": {"$ne": True}}, {"_id": 0, "id": 1, "name": 1, "status": 1}).to_list(5000)
    active = [s for s in fs if (s.get("status") or "active") == "active"]
    att = await db.attendance.find({"tenant_id": t}, {"_id": 0, "date": 1, "staff_id": 1}).to_list(200000)
    vehicles = await db.vehicles.find({"tenant_id": t}, {"_id": 0, "id": 1, "status": 1}).to_list(5000)
    att_v = await db.attendance.find({"tenant_id": t}, {"_id": 0, "date": 1, "vehicle_id": 1}).to_list(200000)
    day = P["day"]
    present = {a.get("staff_id") for a in att if day.has_day(a.get("date"))}
    sched = {s.get("assigned_staff_id") for s in c.srs if day.has_day(s.get("scheduled_date")) and s.get("assigned_staff_id")}
    done = lambda p, sid=None: [s for s in c.srs if s.get("status") == "COMPLETED" and p.has_ts(s["_closed"])  # noqa: E731
                                and (sid is None or sid in (s.get("assigned_staff_id"), s.get("field_completed_by_staff_id")))]
    per = []
    on = open_now(c)
    for s in active:
        sid = s["id"]
        per.append([s.get("name"), sum(1 for x in c.srs if x.get("assigned_staff_id") == sid and day.has_day(x.get("scheduled_date"))),
                    len(done(day, sid)), len(done(P["mtd"], sid)), sum(1 for x in on if x.get("assigned_staff_id") == sid),
                    "Present" if sid in present else "Not marked"])
    resched = Counter(r.get("service_request_id") for r in await db.sr_reschedule_history.find(
        {"tenant_id": t}, {"_id": 0, "service_request_id": 1}).to_list(200000))
    open_ids = {s["id"]: s for s in on}
    rep = [(open_ids[sid], n) for sid, n in resched.items() if n >= 2 and sid in open_ids]
    used = {a.get("vehicle_id") for a in att_v if day.has_day(a.get("date")) and a.get("vehicle_id")}
    def avg(p):
        n = len({a.get("staff_id") for a in att if p.has_day(a.get("date"))})
        return round(len(done(p)) / n, 1) if n else None
    k = [snap("st_active", "Active field staff", "count", len(active), "up"),
         snap("st_scheduled", "Staff with SRs scheduled (period day)", "count", len(sched), "up"),
         snap("st_present", "Present (attendance)", "count", len(present), "up"),
         snap("st_absent", "Not marked present", "count", max(0, len(active) - len(present))),
         kpi("st_avg_pickups", "Avg pickups per present field employee", "count", avg, P),
         snap("st_vehicles", "Vehicles used / available", "text", f"{len(used)} / {sum(1 for v in vehicles if v.get('status') != 'inactive')}", "up"),
         snap("st_repeat_delay", "Open SRs rescheduled 2+ times", "count", len(rep))]
    return section("staff", "Staff & field operations", k, [
        table("Per employee", ["Staff", "Scheduled (day)", "Completed (period)", "Completed (MTD)", "Pending now", "Attendance"],
              sorted(per, key=lambda r: -r[2]), 40),
        table("Repeatedly delayed services", ["SR", "Customer", "Reschedules", "Staff", "Link"],
              [[s.get("request_no"), code(c, s.get("customer_id")), n, s.get("assigned_staff_name") or "Unassigned",
                c.link(f"/operations/service-requests/{s['id']}")] for s, n in sorted(rep, key=lambda x: -x[1])]),
    ], unavailable=["Leave records are not tracked — 'not marked present' includes leave and absence.",
                    "Pickup targets and trainee vs confirmed status are not configured in HR — target vs actual not available."],
        notes=["Evening attendance is provisional — staff may still mark in."])


@module("system", "Subscriptions, inventory & system health")
async def system(c: Ctx):
    P, t = c.P, c.tid
    live = [x for x in c.custs.values() if not x.get("deleted_at")]
    pkg_inv = lambda p: [i for i in c.invoices if p.has_day(i["_day"]) and any(it.get("package_id") for it in i.get("items") or [])]  # noqa: E731
    quota = lambda p, f: sum(float(it.get(f) or 0) for i in c.invoices if p.has_day(i["_day"])  # noqa: E731
                             for it in i.get("items") or [] if it.get("package_quota_summary"))
    prods = await db.products.find({"tenant_id": t}, {"_id": 0, "name": 1, "stock": 1}).to_list(5000)
    low = [p for p in prods if p.get("stock") is not None and float(p["stock"]) <= 10]
    emails = await db.emails.find({"tenant_id": t}, {"_id": 0, "status": 1, "created_at": 1, "template_kind": 1}).to_list(500000)
    outb = await db.outbound_messages.find({}, {"_id": 0, "status": 1, "at": 1}).to_list(200000)
    bio = await db.bag_requests.find({"tenant_id": t}, {"_id": 0, "waste_category": 1, "quantity": 1, "created_at": 1, "status": 1}).to_list(100000)
    sh = getattr(c, "shared", {})
    stuck = sum(1 for m in outb if m.get("status") == "queued" and ts(m.get("at")) and ts(m["at"]) < c.now - timedelta(days=1))
    k = [snap("sub_active", "Active package subscriptions", "count", sum(1 for x in live if x.get("package_id") and x.get("status") in ("active", "approved")), "up"),
         snap("sub_expiring", "Renewals due within 7 days", "count", sh.get("renewals", 0)),
         kpi("sub_renewed", "Package invoices (renewals)", "count", lambda p: len(pkg_inv(p)), P),
         kpi("sub_allowed", "Package quota allowed", "kg", lambda p: quota(p, "allowed_kg"), P),
         kpi("sub_used", "Package quota used", "kg", lambda p: quota(p, "collected_kg"), P),
         kpi("sub_extra", "Collected above quota", "kg", lambda p: quota(p, "extra_kg"), P),
         kpi("bio_bags", "Biohazard / bag requests (bags)", "count", lambda p: sum(int(b.get("quantity") or 0) for b in bio
                                                                                if p.has_ts(b.get("created_at")) and b.get("status") != "cancelled"), P),
         snap("inv_low", "Low-stock items (≤10)", "count", len(low)),
         kpi("mail_failed", "Failed emails", "count", lambda p: sum(1 for e in emails if e.get("status") == "failed" and p.has_ts(e.get("created_at"))), P, "down"),
         snap("notif_stuck", "Notifications queued 24h+", "count", stuck),
         snap("pay_failed", "Failed payment events (period)", "count", sh.get("pay_failed_day", 0)),
         snap("dup_inv", "Possible duplicate invoices (MTD)", "count", sh.get("dups", 0)),
         snap("incomplete", "Collection records without weight", "count", sh.get("incomplete_collections", 0)),
         snap("recon", "Reconciliation warnings", "count", len(c.warnings))]
    c.shared = sh
    sh.update(low_stock=len(low), notif_stuck=stuck)
    return section("system", "Subscriptions, inventory & system health", k, [
        table("Low-stock items", ["Item", "Stock"], [[p.get("name"), p.get("stock")] for p in sorted(low, key=lambda p: float(p["stock"]))]),
        table("Bag requests by category (MTD)", ["Category", "Bags"], sum((Counter({b.get("waste_category") or "—": int(b.get("quantity") or 0)})
              for b in bio if P["mtd"].has_ts(b.get("created_at")) and b.get("status") != "cancelled"), Counter()).most_common()),
    ], notes=["Remaining entitlement = quota allowed − quota used on package invoices in the period."])


def alerts(c: Ctx) -> list:
    """Critical operational alerts from verified figures (thresholds are fixed and documented)."""
    sh, a = getattr(c, "shared", {}), []
    rules = [("overdue", "Overdue SRs", "service_ops"), ("unassigned", "Open SRs without staff", "service_ops"),
             ("missed_day", "Missed pickups in the period", "waste"), ("sr_no_invoice", "Completed SRs without invoice (MTD)", "finance"),
             ("dups", "Possible duplicate invoice groups (MTD)", "finance"), ("pay_failed_day", "Failed / abandoned payments", "finance"),
             ("tk_overdue", "Tickets open 48h+", "support"), ("ch_unanswered", "Unanswered customer chats", "support"),
             ("low_stock", "Low-stock items", "system"), ("notif_stuck", "Notifications stuck 24h+", "system"),
             ("incomplete_collections", "Collection records without weight", "waste")]
    for key, label, sec in rules:
        v = sh.get(key) or 0
        if v:
            a.append({"metric": key, "label": label, "value": v, "section": sec})
    if c.warnings:
        a.append({"metric": "recon", "label": "Reconciliation warnings", "value": len(c.warnings), "section": "system"})
    return a
