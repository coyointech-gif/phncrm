"""Iter 267 · AI Service Analytics — Customer 360° intelligence (read-only reporting)."""
import asyncio
import io
import json
import logging
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from core import SafeCsvWriter, audit, db, get_current_customer, new_id, now_iso, require_roles

log = logging.getLogger(__name__)
router = APIRouter(tags=["customer-ai-analytics"])
VIEWERS = require_roles("superadmin", "admin", "manager")
TRACKING_COLL = "customer_app_events"


def _d(s) -> Optional[date]:
    if not s:
        return None
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


async def _scoped_customer(cid: str, user: dict) -> dict:
    c = await db.customers.find_one({"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Customer not found")
    if user["role"] == "manager":
        # empty / missing list = All for that level; customer must match every level that is set
        dims = {"state_id": user.get("scope_state_ids"), "district_id": user.get("scope_district_ids"),
                "lsgd_id": user.get("scope_lsgd_ids"), "zone_id": user.get("scope_zone_ids")}
        if not any(k.startswith("scope_") for k in user):  # legacy single fields
            dims["zone_id"] = [user["zone_id"]] if user.get("zone_id") else None
            dims["district_id"] = [user["district_id"]] if user.get("district_id") else None
        for field, allowed in dims.items():
            if allowed and c.get(field) not in allowed:
                raise HTTPException(403, "This customer is outside your assigned area")
    return c


_IDX_DONE = False


async def _ensure_indexes():
    global _IDX_DONE
    if _IDX_DONE:
        return
    for coll in ("service_requests", "tasks", "invoices", "health_bookings", "partner_orders", "qr_bags",
                 "tickets", "customer_wallet_txns", "chat_conversations", "customer_ai_actions"):
        await db[coll].create_index([("tenant_id", 1), ("customer_id", 1)])
    await db[TRACKING_COLL].create_index([("tenant_id", 1), ("customer_id", 1), ("at", -1)])
    await db.customer_ai_summaries.create_index([("tenant_id", 1), ("customer_id", 1), ("period", 1)])
    _IDX_DONE = True


def _period(period: str, d_from: Optional[str], d_to: Optional[str]):
    today = date.today()
    if period == "custom":
        if not _d(d_from):
            raise HTTPException(400, "Custom period needs a valid start date")
        return _d(d_from), _d(d_to) or today
    days = {"30d": 30, "90d": 90, "1y": 365}.get(period)
    return (today - timedelta(days=days) if days else None), today


def _in(dt: Optional[date], lo, hi) -> bool:
    return dt is not None and (lo is None or dt >= lo) and (hi is None or dt <= hi)


async def _collect(c: dict, lo, hi) -> dict:
    tid, cid = c["tenant_id"], c["id"]
    q = {"tenant_id": tid, "customer_id": cid}
    since = str(lo) if lo else (datetime.now(timezone.utc) - timedelta(days=365)).isoformat()
    ev_pipe = [{"$match": {**q, "at": {"$gte": since}}},
               {"$group": {"_id": {"screen": "$screen", "type": "$type", "day": {"$substrCP": ["$at", 0, 10]}},
                           "n": {"$sum": 1}, "ms": {"$sum": {"$ifNull": ["$duration_ms", 0]}}, "first": {"$min": "$at"}, "last": {"$max": "$at"}}}]
    (srs, tasks, invs, hb, orders, bags, tickets, wallet, chats, ev_groups) = await asyncio.gather(
        db.service_requests.find({**q, "status": {"$ne": "DELETED"}}, {"_id": 0, "items": 0, "activity_log": 0, "photos": 0})
          .sort("created_at", -1).to_list(1500),
        db.tasks.find(q, {"_id": 0, "photos": 0, "activity_log": 0}).sort("created_at", -1).to_list(1500),
        db.invoices.find(q, {"_id": 0, "items": 0, "pre_edit_items": 0, "pdf": 0}).sort("created_at", -1).to_list(1500),
        db.health_bookings.find(q, {"_id": 0, "result": 0, "results": 0, "report": 0, "prescription": 0,
                                    "clinical_notes": 0, "notes": 0}).sort("created_at", -1).to_list(1000),
        db.partner_orders.find(q, {"_id": 0}).sort("created_at", -1).to_list(1000),
        db.qr_bags.find(q, {"_id": 0, "created_at": 1, "scanned_at": 1, "waste_type": 1, "color": 1, "weight_kg": 1})
          .sort("created_at", -1).to_list(2000),
        db.tickets.find(q, {"_id": 0, "activity_log": 0}).sort("created_at", -1).to_list(1000),
        db.customer_wallet_txns.find(q, {"_id": 0, "created_at": 1, "amount": 1, "kind": 1, "type": 1, "direction": 1})
          .sort("created_at", -1).to_list(2000),
        db.chat_conversations.count_documents(q),
        db[TRACKING_COLL].aggregate(ev_pipe).to_list(5000))
    today = date.today()
    sr_by_id = {s["id"]: s for s in srs}
    task_sr = {t.get("service_request_id") or t.get("sr_id") for t in tasks}
    rows = []
    for s in srs:
        sched = _d(s.get("scheduled_date") or s.get("preferred_date"))
        done = _d(s.get("completed_at"))
        st = s.get("status")
        label = ("verified" if st == "COMPLETED" else "cancelled" if st in ("CANCELLED", "REJECTED")
                 else "missed" if sched and sched < today else "scheduled")
        rows.append({"source": "service_request", "ref": s.get("request_no") or s["id"][:8], "id": s["id"],
                     "module": "hygiene", "date": str(sched or _d(s.get("created_at")) or ""),
                     "label": label, "status": st, "scheduled": str(sched or ""), "completed": str(done or ""),
                     "delay_days": (done - sched).days if done and sched else ((today - sched).days if label == "missed" else None),
                     "staff_assigned": s.get("assigned_staff_name") or s.get("assigned_staff_id"),
                     "amount": s.get("total") or s.get("paid_upfront") or 0,
                     "rescheduled": bool(s.get("rescheduled_from") or s.get("reschedule_count"))})
    for t in tasks:
        if (t.get("service_request_id") or t.get("sr_id")) in sr_by_id:
            continue
        sched, st = _d(t.get("date")), t.get("status")
        rows.append({"source": "task", "ref": f"Task {t.get('sequence') or ''}-{t['id'][:4]}".replace(" -", " "), "id": t["id"], "module": "hygiene",
                     "date": str(sched or ""), "label": "verified" if st == "completed" else "missed" if st == "missed" or (sched and sched < today and st != "completed") else "scheduled",
                     "status": st, "scheduled": str(sched or ""), "completed": str(_d(t.get("completed_at")) or ""),
                     "delay_days": None, "staff_assigned": t.get("assigned_staff_name") or t.get("assigned_staff_id"),
                     "amount": 0, "rescheduled": False})
    linked = {i.get(k) for i in invs for k in ("service_request_id", "source_sr_id", "prepaid_sr_id")} - {None}
    for i in invs:
        if i.get("payment_status") in ("draft", "cancelled", "void"):
            continue
        if any(i.get(k) in sr_by_id for k in ("service_request_id", "source_sr_id", "prepaid_sr_id")):
            continue
        rows.append({"source": "invoice", "ref": i.get("invoice_no"), "id": i["id"], "module": "hygiene",
                     "date": str(_d(i.get("date") or i.get("created_at")) or ""), "label": "billed_only",
                     "status": i.get("payment_status"), "scheduled": "", "completed": "", "delay_days": None,
                     "staff_assigned": i.get("created_by_name"), "amount": i.get("total") or 0, "rescheduled": False})
    for b in hb:
        st = (b.get("status") or "").lower()
        rows.append({"source": "health_booking", "ref": b.get("booking_no") or b["id"][:8], "id": b["id"],
                     "module": f"health:{b.get('type') or 'service'}", "date": str(_d(b.get("slot_date") or b.get("date") or b.get("created_at")) or ""),
                     "label": "verified" if st in ("completed", "done") else "cancelled" if "cancel" in st else "scheduled",
                     "status": b.get("status"), "scheduled": "", "completed": "", "delay_days": None,
                     "staff_assigned": b.get("partner_name") or b.get("doctor_name"), "amount": b.get("amount") or 0,
                     "service_name": b.get("specialty") or b.get("test_names") or b.get("service_name"), "rescheduled": False})
    for o in orders:
        st = (o.get("status") or "").lower()
        rows.append({"source": "order", "ref": o.get("order_no") or o["id"][:8], "id": o["id"], "module": "health:order",
                     "date": str(_d(o.get("created_at")) or ""), "label": "verified" if st in ("delivered", "completed") else "cancelled" if "cancel" in st else "scheduled",
                     "status": o.get("status"), "scheduled": "", "completed": "", "delay_days": None,
                     "staff_assigned": o.get("partner_name"), "amount": o.get("grand_total") or o.get("total") or 0, "rescheduled": False})
    sids = {r["staff_assigned"] for r in rows if r.get("staff_assigned")}
    if sids:
        names = {s["id"]: s.get("name") for s in await db.field_staff.find({"tenant_id": tid, "id": {"$in": list(sids)}},
                                                                     {"_id": 0, "id": 1, "name": 1}).to_list(500)}
        for x in srs + tasks:
            if x.get("assigned_staff_id") and x.get("assigned_staff_name"):
                names.setdefault(x["assigned_staff_id"], x["assigned_staff_name"])
        for r in rows:
            v = r.get("staff_assigned")
            if v in names and names[v]:
                r["staff_assigned"] = names[v]
            elif v and len(v) == 36 and v.count("-") == 4:
                r["staff_assigned"] = "Former staff"
    rows = [r for r in rows if lo is None or _in(_d(r["date"]), lo, hi) or r["label"] == "scheduled" and _d(r["date"]) and _d(r["date"]) >= today]
    rows.sort(key=lambda r: r["date"], reverse=True)
    pkg = await db.packages.find_one({"id": c["package_id"], "tenant_id": tid}, {"_id": 0, "name": 1}) if c.get("package_id") else None
    return {"rows": rows, "package_name": (pkg or {}).get("name"), "srs": srs, "invs": [i for i in invs if lo is None or _in(_d(i.get("date") or i.get("created_at")), lo, hi)],
            "all_invs": invs, "bags": bags, "tickets": tickets, "wallet": wallet, "chats": chats, "ev_groups": ev_groups,
            "hb": hb, "orders": orders, "linked": linked, "task_sr": task_sr}


def _quality(have: int, expected_fields: list, missing: list) -> dict:
    score = 100 if have and not missing else 60 if have else 0
    return {"score": score, "records": have, "missing": missing, "sources": expected_fields}


def _analytics(c: dict, data: dict, lo, hi) -> dict:
    today = date.today()
    rows = data["rows"]
    done_rows = [r for r in rows if r["label"] in ("verified", "billed_only")]
    dates = sorted({_d(r["date"]) for r in done_rows if _d(r["date"])})
    gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
    delays = [r["delay_days"] for r in rows if r["delay_days"] is not None and r["label"] in ("verified", "missed")]
    sched_rows = [r for r in rows if r["scheduled"] and r["label"] in ("verified", "missed")]
    on_time = [r for r in sched_rows if r["label"] == "verified" and (r["delay_days"] or 0) <= 0]
    per_month = Counter(r["date"][:7] for r in done_rows)
    per_module = Counter(r["module"] for r in done_rows)
    labels = Counter(r["label"] for r in rows)
    last_service = max((_d(r["date"]) for r in done_rows if r["label"] == "verified"), default=None)
    last_invoice = max((_d(i.get("date") or i.get("created_at")) for i in data["all_invs"]), default=None)
    avg_gap = round(sum(gaps) / len(gaps), 1) if gaps else None
    # Spending
    invs = [i for i in data["invs"] if i.get("payment_status") not in ("draft", "cancelled", "void")]
    spend_month = defaultdict(float)
    for i in invs:
        spend_month[str(_d(i.get("date") or i.get("created_at")))[:7]] += float(i.get("total") or 0)
    ageing = {"0-30": 0.0, "31-60": 0.0, "61-90": 0.0, "90+": 0.0}
    for i in data["all_invs"]:
        if i.get("payment_status") in ("paid", "draft", "cancelled", "void"):
            continue
        bal = float(i["balance_due"]) if i.get("balance_due") is not None else float(i.get("total") or 0)
        age = (today - (_d(i.get("date") or i.get("created_at")) or today)).days
        ageing["0-30" if age <= 30 else "31-60" if age <= 60 else "61-90" if age <= 90 else "90+"] += bal
    w = [t for t in data["wallet"] if lo is None or _in(_d(t.get("created_at")), lo, hi)]
    wk = defaultdict(float)
    for t in w:
        wk[t.get("kind") or "other"] += float(t.get("amount") or 0)
    by_method = Counter()
    for i in invs:
        if i.get("payment_status") == "paid":
            by_method[i.get("payment_method") or i.get("paid_via") or "unknown"] += float(i.get("total") or 0)
    lifetime = sum(float(i.get("total") or 0) for i in invs)
    # Staff
    staff = Counter(r["staff_assigned"] for r in rows if r["staff_assigned"] and r["source"] in ("service_request", "task"))
    # Tickets
    tk = [t for t in data["tickets"] if lo is None or _in(_d(t.get("created_at")), lo, hi)]
    open_t = [t for t in tk if (t.get("status") or "").lower() not in ("closed", "resolved")]
    res_h = [(datetime.fromisoformat(t["resolved_at"]) - datetime.fromisoformat(t["created_at"])).total_seconds() / 3600
             for t in tk if t.get("resolved_at") and t.get("created_at")]
    themes = Counter((t.get("ai_tag") or (t.get("tags") or ["general"])[0] if t.get("tags") else t.get("ai_tag") or "general") for t in tk)
    # Hygiene
    bags = [b for b in data["bags"] if lo is None or _in(_d(b.get("created_at") or b.get("scanned_at")), lo, hi)]
    by_waste = defaultdict(float)
    for b in bags:
        by_waste[b.get("waste_type") or b.get("color") or "unknown"] += float(b.get("weight_kg") or 0)
    # Engagement
    eg = data["ev_groups"]
    ev_total = sum(g["n"] for g in eg)
    first_ev = min((g["first"] for g in eg if g.get("first")), default=None)
    screens = Counter()
    time_on = defaultdict(float)
    for g in eg:
        if g["_id"].get("type") == "screen":
            screens[g["_id"].get("screen")] += g["n"]
        if g.get("ms"):
            time_on[g["_id"].get("screen")] += g["ms"] / 60000
    active_days = len({g["_id"].get("day") for g in eg})
    # Upcoming + predicted
    upcoming = [r for r in rows if r["label"] == "scheduled" and _d(r["date"]) and _d(r["date"]) >= today]
    predicted = str(last_service + timedelta(days=round(avg_gap))) if last_service and avg_gap else None
    # Health score
    days_since = (today - last_service).days if last_service else None
    score = 100
    score -= min(30, (days_since or 60) // 2) if (days_since or 999) > (avg_gap or 30) else 0
    score -= min(20, labels.get("missed", 0) * 5)
    score -= 15 if sum(ageing.values()) > 0 else 0
    score -= min(20, len(open_t) * 10)
    score -= 0 if active_days else 5
    score = max(0, int(score))
    status = "happy" if score >= 75 else "watch" if score >= 50 else "at_risk"
    return {
        "customer": {"id": c["id"], "name": c.get("name"), "code": c.get("customer_code"), "since": c.get("created_at")},
        "period": {"from": str(lo) if lo else None, "to": str(hi)},
        "generated_at": now_iso(),
        "health": {"score": score, "status": status,
                   "formula": "100 − recency penalty (if gap > usual) − 5/missed (max 20) − 15 if dues − 10/open ticket (max 20) − 5 if no app activity"},
        "service": {"total": len(done_rows), "labels": dict(labels), "per_month": dict(sorted(per_month.items())),
                    "per_module": dict(per_module), "last_service": str(last_service or ""),
                    "last_invoice": str(last_invoice or ""), "days_since_service": days_since,
                    "days_since_invoice": (today - last_invoice).days if last_invoice else None,
                    "avg_gap_days": avg_gap, "avg_delay_days": round(sum(delays) / len(delays), 1) if delays else None,
                    "max_delay_days": max(delays) if delays else None,
                    "on_time_pct": round(100 * len(on_time) / len(sched_rows)) if sched_rows else None,
                    "cancel_rate_pct": round(100 * labels.get("cancelled", 0) / len(rows)) if rows else None,
                    "reschedule_rate_pct": round(100 * sum(r["rescheduled"] for r in rows) / len(rows)) if rows else None,
                    "quality": _quality(len(rows), ["service_requests", "tasks", "invoices", "health_bookings", "partner_orders"],
                                        ["no completion proof on billed-only invoices"] if labels.get("billed_only") else [])},
        "hygiene": {"bags_scanned": len(bags), "weight_by_type": {k: round(v, 2) for k, v in by_waste.items()},
                    "package": c.get("package_name") or data.get("package_name") or "—", "service_days": c.get("service_days"),
                    "missed": labels.get("missed", 0),
                    "flags": (["Long gap since last collection"] if days_since and avg_gap and days_since > 2 * avg_gap else []),
                    "quality": _quality(len(bags), ["qr_bags"], [] if bags else ["no QR bag scans recorded"])},
        "health_services": {"bookings": Counter((b.get("type") or "service") for b in data["hb"]),
                            "orders": len(data["orders"]),
                            "items": [r for r in rows if r["module"].startswith("health")][:50],
                            "quality": _quality(len(data["hb"]) + len(data["orders"]), ["health_bookings", "partner_orders"],
                                                ["clinical data intentionally excluded"])},
        "spending": {"lifetime": round(lifetime, 2), "per_month": {k: round(v, 2) for k, v in sorted(spend_month.items())},
                     "avg_invoice": round(lifetime / len(invs), 2) if invs else 0, "invoices": len(invs),
                     "outstanding": round(sum(ageing.values()), 2), "ageing": {k: round(v, 2) for k, v in ageing.items()},
                     "by_method": {k: round(v, 2) for k, v in by_method.items()},
                     "wallet": {k: round(v, 2) for k, v in wk.items()}, "wallet_balance": c.get("wallet_balance") or 0,
                     "discounts": round(sum(float(i.get("discount_amount") or 0) for i in invs), 2),
                     "prepaid": round(sum(float(i.get("prepaid_amount") or 0) for i in invs), 2),
                     "note": "Wallet top-ups are shown separately and not added to invoice spend, so nothing is counted twice.",
                     "quality": _quality(len(invs), ["invoices", "customer_wallet_txns"], [])},
        "staff": {"visits_by_staff": dict(staff.most_common(10)),
                  "quality": _quality(sum(staff.values()), ["service_requests", "tasks"], [] if staff else ["no staff assignments recorded"])},
        "tickets": {"total": len(tk), "open": len(open_t), "closed": len(tk) - len(open_t), "chats": data["chats"],
                    "avg_resolution_hours": round(sum(res_h) / len(res_h), 1) if res_h else None,
                    "themes": dict(themes.most_common(6)),
                    "items": [{"ref": t.get("ticket_no"), "id": t["id"], "status": t.get("status"), "date": str(_d(t.get("created_at")) or ""),
                               "issue": (t.get("issue") or "")[:120]} for t in tk[:50]],
                    "quality": _quality(len(tk), ["tickets", "chat_conversations"], [])},
        "engagement": {"active_days": active_days, "last_opened": max((g["last"] for g in eg if g.get("last")), default=None),
                       "top_screens": dict(screens.most_common(8)), "minutes_by_screen": {k: round(v, 1) for k, v in sorted(time_on.items(), key=lambda x: -x[1])[:8]},
                       "tracked_since": first_ev, "note": f"Not tracked before {(first_ev or now_iso())[:10]}",
                       "quality": _quality(ev_total, ["customer_app_events"], ["app usage only recorded from launch of tracking"])},
        "upcoming": {"confirmed": upcoming[:10], "predicted_next": predicted,
                     "predicted_note": "Predicted from the average gap between past services — not a booking."},
        "records": rows,
    }


@router.get("/customers/{cid}/ai-analytics")
async def get_analytics(cid: str, period: str = "90d", date_from: Optional[str] = None, date_to: Optional[str] = None,
                        user: dict = Depends(VIEWERS)):
    c = await _scoped_customer(cid, user)
    lo, hi = _period(period, date_from, date_to)
    key = (user["tenant_id"], cid, str(lo), str(hi))
    hit = _CACHE.get(key)
    if hit and time.monotonic() - hit[0] < _CACHE_TTL:
        out = hit[1]
    else:
        out = await asyncio.to_thread(_analytics, c, await _collect(c, lo, hi), lo, hi)
        if len(_CACHE) > 300:
            _CACHE.clear()
        _CACHE[key] = (time.monotonic(), out)
    await audit(user["tenant_id"], user["id"], "customer.ai_analytics.view", cid, meta={"period": period})
    return out


_CACHE: dict = {}
_CACHE_TTL = 300


_SYS = ("You are a customer-success analyst for Rescigo Health (biomedical waste + health services, Kerala). "
        "Given JSON metrics for ONE customer, return strict JSON: {\"overview\": str (2-3 sentences), "
        "\"wins\": [{\"text\": str, \"evidence\": [ref]}], \"problems\": [{\"text\": str, \"evidence\": [ref]}], "
        "\"actions\": [{\"text\": str, \"evidence\": [ref]}] (3-5 items, how to make the customer happy)}. "
        "Only use facts present in the data; cite record refs (e.g. SR numbers, invoice numbers) from 'records' as evidence. "
        "Never mention phone numbers, addresses or clinical details. No markdown.")


def _ai_input(a: dict) -> dict:
    keep = {k: a[k] for k in ("health", "service", "hygiene", "spending", "staff", "upcoming") if k in a}
    keep["tickets"] = {k: v for k, v in a["tickets"].items() if k != "items"}
    keep["records"] = [{k: r.get(k) for k in ("ref", "module", "date", "label", "status", "delay_days")} for r in a["records"][:40]]
    return keep


@router.post("/customers/{cid}/ai-analytics/summary")
async def ai_summary(cid: str, refresh: bool = False, period: str = "90d", date_from: Optional[str] = None,
                     date_to: Optional[str] = None, user: dict = Depends(VIEWERS)):
    c = await _scoped_customer(cid, user)
    pkey = f"custom:{date_from}:{date_to}" if period == "custom" else period
    key = {"tenant_id": user["tenant_id"], "customer_id": cid, "period": pkey}
    cached = await db.customer_ai_summaries.find_one(key, {"_id": 0})
    if cached and not refresh and cached.get("expires_at", "") > now_iso():
        return {**cached["summary"], "cached": True, "generated_at": cached["generated_at"]}
    lo, hi = _period(period, date_from, date_to)
    a = await asyncio.to_thread(_analytics, c, await _collect(c, lo, hi), lo, hi)
    from chat_assist_routes import _llm
    raw = await _llm(_SYS, json.dumps(_ai_input(a), default=str)[:14000])
    if not raw:
        return {"unavailable": True, "message": "AI summary is unavailable right now — the numbers below are still accurate."}
    try:
        txt = raw[raw.index("{"): raw.rindex("}") + 1]
        summary = json.loads(txt)
    except ValueError:
        return {"unavailable": True, "message": "AI returned an unreadable summary — try Refresh."}
    refs = {r["ref"]: r for r in a["records"]}
    for sect in ("wins", "problems", "actions"):
        for it in summary.get(sect) or []:
            it["evidence"] = [{"ref": e, "id": refs[e]["id"], "source": refs[e]["source"]} for e in it.get("evidence") or [] if e in refs]
    gen = now_iso()
    await db.customer_ai_summaries.update_one(key, {"$set": {**key, "summary": summary, "generated_at": gen,
        "expires_at": (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat()}}, upsert=True)
    # replace untouched open recommendations; keep ones staff acted on
    for it in summary.get("actions") or []:
        it["text"] = str(it.get("text") or "")[:300]
    new_texts = [it["text"] for it in summary.get("actions") or [] if it["text"]]
    await db.customer_ai_actions.delete_many({"tenant_id": user["tenant_id"], "customer_id": cid, "status": "open",
                                              "history": {"$size": 0}, "text": {"$nin": new_texts}})
    for t in new_texts:
        await db.customer_ai_actions.update_one(
            {"tenant_id": user["tenant_id"], "customer_id": cid, "text": t},
            {"$setOnInsert": {"id": new_id(), "status": "open", "created_at": gen, "history": []}}, upsert=True)
    await audit(user["tenant_id"], user["id"], "customer.ai_analytics.summary", cid, meta={"refresh": refresh})
    return {**summary, "cached": False, "generated_at": gen}


class ActionPatch(BaseModel):
    status: Optional[str] = Field(default=None, pattern="^(open|done|dismissed)$")
    note: Optional[str] = Field(default=None, max_length=500)
    assigned_to: Optional[str] = None


@router.get("/customers/{cid}/ai-analytics/actions")
async def list_actions(cid: str, user: dict = Depends(VIEWERS)):
    await _scoped_customer(cid, user)
    return await db.customer_ai_actions.find({"tenant_id": user["tenant_id"], "customer_id": cid}, {"_id": 0}) \
        .sort("created_at", -1).to_list(100)


@router.get("/customers/{cid}/ai-analytics/assignees")
async def list_assignees(cid: str, user: dict = Depends(VIEWERS)):
    await _scoped_customer(cid, user)
    return await db.users.find({"tenant_id": user["tenant_id"], "role": {"$in": ["superadmin", "admin", "manager"]},
                                "deleted_at": None, "status": {"$ne": "inactive"}}, {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1}).to_list(200)


@router.patch("/customers/{cid}/ai-analytics/actions/{aid}")
async def patch_action(cid: str, aid: str, body: ActionPatch, user: dict = Depends(VIEWERS)):
    await _scoped_customer(cid, user)
    upd = {k: v for k, v in body.model_dump().items() if v is not None}
    if body.assigned_to:
        u = await db.users.find_one({"id": body.assigned_to, "tenant_id": user["tenant_id"], "deleted_at": None,
                                     "status": {"$ne": "inactive"},
                                     "role": {"$in": ["superadmin", "admin", "manager"]}}, {"_id": 0, "name": 1, "email": 1})
        if not u:
            raise HTTPException(400, "Assignee must be a Superadmin, Admin or Manager")
        upd["assigned_to_name"] = u.get("name") or u.get("email")
    hist = {**upd, "by": user.get("name") or user.get("email"), "at": now_iso()}
    r = await db.customer_ai_actions.find_one_and_update(
        {"id": aid, "tenant_id": user["tenant_id"], "customer_id": cid},
        {"$set": {**upd, "updated_at": now_iso()}, "$push": {"history": hist}}, return_document=True, projection={"_id": 0})
    if not r:
        raise HTTPException(404, "Action not found")
    await audit(user["tenant_id"], user["id"], "customer.ai_action.update", cid, meta={"action_id": aid, **upd})
    return r


@router.get("/customers/{cid}/ai-analytics/export.csv")
async def export_csv(cid: str, period: str = "90d", date_from: Optional[str] = None, date_to: Optional[str] = None,
                     user: dict = Depends(VIEWERS)):
    c = await _scoped_customer(cid, user)
    lo, hi = _period(period, date_from, date_to)
    a = await asyncio.to_thread(_analytics, c, await _collect(c, lo, hi), lo, hi)
    buf = io.StringIO()
    w = SafeCsvWriter(buf)
    w.writerow([f"Rescigo AI Service Analytics · {c.get('name')} ({c.get('customer_code')}) · period {a['period']['from'] or 'lifetime'} to {a['period']['to']} · generated {a['generated_at']}"])
    w.writerow(["Labels: verified = proof of completion; billed_only = invoice without service request; health rows carry service names only"])
    w.writerow(["Sources: service_requests, tasks, invoices, health_bookings, partner_orders, qr_bags, tickets, wallet, app events. Excluded: clinical results, prescriptions, notes, phone numbers, addresses."])
    w.writerow(["Delay = days from scheduled date to completion; on-time = completed on/before scheduled date; predicted next = last service + average gap (not a booking)."])
    w.writerow([f"Health score {a['health']['score']}/100 ({a['health']['status']}) · {a['health']['formula']}"])
    w.writerow([])
    w.writerow(["section", "metric", "value"])
    for sect in ("service", "hygiene", "spending", "staff", "tickets", "engagement", "upcoming"):
        for k, v in a[sect].items():
            if k in ("quality", "items", "confirmed"):
                continue
            w.writerow([sect, k, json.dumps(v, default=str) if isinstance(v, (dict, list)) else v])
    w.writerow([])
    cols = ["date", "source", "ref", "module", "label", "status", "scheduled", "completed", "delay_days", "staff_assigned", "amount", "service_name"]
    w.writerow(cols)
    for r in a["records"]:
        w.writerow([r.get(k, "") for k in cols])
    await audit(user["tenant_id"], user["id"], "customer.ai_analytics.export", cid, meta={"format": "csv", "period": period})
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="ai-analytics_{c.get("customer_code") or cid}.csv"'})


@router.post("/customers/{cid}/ai-analytics/export-log")
async def export_log(cid: str, user: dict = Depends(VIEWERS)):
    await _scoped_customer(cid, user)
    await audit(user["tenant_id"], user["id"], "customer.ai_analytics.export", cid, meta={"format": "pdf"})
    return {"ok": True}


class AppEvent(BaseModel):
    type: str = Field(default="screen", pattern="^(screen|action)$")
    screen: str = Field(max_length=120)
    duration_ms: Optional[int] = Field(default=None, ge=0, le=3_600_000)


@router.post("/me/app-events")
async def record_event(body: AppEvent, request: Request, cust: dict = Depends(get_current_customer)):
    await db[TRACKING_COLL].insert_one({"tenant_id": cust["tenant_id"], "customer_id": cust["id"],
                                        **body.model_dump(), "at": now_iso()})
    return {"ok": True}
