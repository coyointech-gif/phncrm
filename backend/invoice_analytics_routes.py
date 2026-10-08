"""Iter 254 · Finance → Invoice Analytics.

One in-memory dataset per request (SRs, invoices, HSRs, health bookings),
normalised into records, then filtered, bucketed (day/week/month, IST)
and aggregated for cards, charts, period table, customer analysis,
customer statements and CSV exports.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from core import db, require_roles
from payment_summary import (IST, attach_sr_payments, csv_response, ist_date,
                             recorded_payment, _source)

router = APIRouter(prefix="/finance/invoice-analytics", tags=["invoice-analytics"])
ROLES = require_roles("superadmin", "admin", "manager", "finance", "accountant")
DEAD = {"CANCELLED", "REJECTED", "DELETED", "cancelled", "no_show"}
Group = Literal["day", "week", "month"]
Source = Literal["all", "sr", "hsr", "booking"]


def _d(v) -> Optional[str]:
    return ist_date(v) if v and "T" in str(v) else (str(v)[:10] if v else None)


async def _dataset(tid: str) -> dict:
    custs = {c["id"]: c async for c in db.customers.find(
        {"tenant_id": tid}, {"_id": 0, "id": 1, "name": 1, "customer_code": 1, "code": 1,
                             "phone": 1, "wallet_balance": 1})}
    by_phone = {c["phone"]: cid for cid, c in custs.items() if c.get("phone")}
    srs = await db.service_requests.find(
        {"tenant_id": tid, "status": {"$nin": list(DEAD)}, "deleted_at": {"$in": [None, ""]}},
        {"_id": 0, "id": 1, "request_no": 1, "customer_id": 1, "customer_name": 1, "service_category": 1,
         "status": 1, "created_at": 1, "completed_at": 1, "field_completed_at": 1, "quote_amount": 1,
         "paid_upfront": 1, "prepaid": 1, "payment_status": 1, "paid_at": 1, "payment_source": 1,
         "razorpay_payment_id": 1, "razorpay_order_amount_paise": 1, "prepaid_amount": 1, "invoice_id": 1,
         "draft_invoice_id": 1}).to_list(200000)
    await attach_sr_payments(tid, srs)
    sr_rows = [{"kind": "sr", "id": s["id"], "no": s.get("request_no"), "customer_id": s.get("customer_id"),
                "customer_name": s.get("customer_name"),
                "category": s.get("service_category"), "status": s.get("status"),
                "created": _d(s.get("created_at")),
                "completed": _d(s.get("completed_at") or s.get("field_completed_at")) if s.get("status") == "COMPLETED" else None,
                "pay": s["payment"]} for s in srs]
    sr_cat = {s["id"]: s["category"] for s in sr_rows}
    invs = await db.invoices.find(
        {"tenant_id": tid, "payment_status": {"$ne": "draft"}, "status": {"$ne": "draft"}},
        {"_id": 0, "id": 1, "invoice_no": 1, "customer_id": 1, "service_request_id": 1, "date": 1,
         "created_at": 1, "total": 1, "payment_status": 1, "paid_at": 1, "payment_method": 1,
         "razorpay_payment_id": 1, "upi_txn_id": 1, "payment_txn_no": 1, "wallet_txn_id": 1,
         "paid_txn_id": 1, "prepaid_amount": 1, "balance_due": 1, "payment_source": 1}).to_list(200000)
    inv_rows = []
    for i in invs:
        paid = i.get("payment_status") == "paid"
        inv_rows.append({
            "kind": "invoice", "id": i["id"], "no": i.get("invoice_no"), "customer_id": i.get("customer_id"),
            "sr_id": i.get("service_request_id"), "category": sr_cat.get(i.get("service_request_id")),
            "date": _d(i.get("date") or i.get("created_at")), "amount": float(i.get("total") or 0),
            "due": float(i["balance_due"]) if i.get("balance_due") is not None else float(i.get("total") or 0),
            "cash": (0.0 if (i.get("payment_method") == "prepaid" or i.get("payment_source") == "prepaid_pay_and_book")
                     and not i.get("prepaid_amount") else
                     max(float(i.get("total") or 0) - float(i.get("prepaid_amount") or 0), 0.0)),
            "paid": paid, "paid_on": _d(i.get("paid_at")) if paid else None, "paid_at": i.get("paid_at"),
            "source": _source(i.get("payment_method")) if paid else None,
            "payment_id": (i.get("razorpay_payment_id") or i.get("upi_txn_id") or i.get("payment_txn_no")
                           or i.get("wallet_txn_id") or i.get("paid_txn_id")) if paid else None})
    health = []
    async for h in db.health_service_requests.find({"tenant_id": tid}, {"_id": 0, "history": 0}):
        health.append(_health_row("hsr", h, h.get("hsr_no"), h.get("service_name"), by_phone,
                                  float((h.get("payment") or {}).get("amount") or 0)))
    async for b in db.health_bookings.find({"tenant_id": tid}, {"_id": 0, "timeline": 0}):
        health.append(_health_row("booking", b, b.get("no"), b.get("type"), by_phone, float(b.get("amount") or 0)))
    return {"custs": custs, "srs": sr_rows, "invoices": inv_rows, "health": health}


def _health_row(kind, h, no, category, by_phone, amount) -> dict:
    p = recorded_payment(h, amount)
    return {"kind": kind, "id": h["id"], "no": no, "category": category, "status": h.get("status"),
            "customer_id": h.get("customer_id") or by_phone.get(h.get("customer_phone")),
            "customer_name": h.get("customer_name") or (h.get("details") or {}).get("patient_name"),
            "created": _d(h.get("created_at")),
            "completed": _d(h.get("updated_at") or h.get("created_at")) if h.get("status") == "completed" else None,
            "amount": amount, "pay": p, "dead": h.get("status") in DEAD}


def _payments(ds: dict) -> list:
    out = []
    paid_inv_srs = set()  # prepaid SR payments are always counted; invoices count only the balance
    for i in ds["invoices"]:
        if i["paid"] and i["cash"] > 0:
            out.append({"kind": "invoice", "ref": i["no"], "customer_id": i["customer_id"], "category": i["category"],
                        "amount": i["cash"], "on": i["paid_on"], "paid_at": i["paid_at"], "source": i["source"],
                        "payment_id": i["payment_id"], "prepaid": False})
    for s in ds["srs"]:
        p = s["pay"]
        if p["state"] == "prepaid" and s["id"] not in paid_inv_srs:
            out.append({"kind": "sr", "ref": s["no"], "customer_id": s["customer_id"], "category": s["category"],
                        "amount": float(p.get("amount") or 0), "on": _d(p.get("paid_at")), "paid_at": p.get("paid_at"),
                        "source": p.get("source"), "payment_id": p.get("payment_id"), "prepaid": True})
    for h in ds["health"]:
        p = h["pay"]
        if p["state"] in ("paid", "refunded"):
            out.append({"kind": h["kind"], "ref": h["no"], "customer_id": h["customer_id"], "category": h["category"],
                        "amount": float(p.get("amount") or 0), "on": _d(p.get("paid_at")), "paid_at": p.get("paid_at"),
                        "source": p.get("source"), "payment_id": p.get("payment_id"),
                        "prepaid": bool(p.get("prepaid")), "refunded": p["state"] == "refunded"})
    return out


class F:
    def __init__(self, source="all", category=None, sr_status=None, pay_state=None, pay_source=None, cids=None):
        self.source, self.category, self.sr_status = source, category, sr_status
        self.pay_state, self.pay_source, self.cids = pay_state, pay_source, cids

    def kind_ok(self, kind):
        return self.source == "all" or (self.source == "sr" and kind in ("sr", "invoice")) or self.source == kind

    def ok(self, r, state=None, source=None):
        if not self.kind_ok(r["kind"]):
            return False
        if self.cids is not None and r.get("customer_id") not in self.cids:
            return False
        if self.category and (r.get("category") or "") != self.category:
            return False
        if self.sr_status and r["kind"] == "sr" and r.get("status") != self.sr_status:
            return False
        if self.pay_state and state is not None and state != self.pay_state:
            return False
        if self.pay_source and source is not None and source != self.pay_source:
            return False
        return True


def _inv_state(i):
    return "paid" if i["paid"] else "unpaid"


def _filtered(ds, f: F) -> dict:
    return {
        "srs": [s for s in ds["srs"] if f.ok(s, s["pay"]["state"], s["pay"].get("source") if s["pay"]["state"] != "unpaid" else None)],
        "invoices": [i for i in ds["invoices"] if f.ok(i, _inv_state(i), i["source"])],
        "health": [h for h in ds["health"] if not h["dead"] and f.ok(h, h["pay"]["state"], h["pay"].get("source"))],
        "payments": [p for p in _payments(ds) if f.ok(p, "refunded" if p.get("refunded") else ("prepaid" if p["prepaid"] else "paid"), p["source"])],
    }


def _bucket(d: str, group: str) -> str:
    if group == "month":
        return d[:7]
    if group == "week":
        x = date.fromisoformat(d)
        return (x - timedelta(days=x.weekday())).isoformat()
    return d


def _buckets(lo: str, hi: str, group: str) -> list:
    out, d, end = [], date.fromisoformat(lo), date.fromisoformat(hi)
    while d <= end:
        k = _bucket(d.isoformat(), group)
        if not out or out[-1] != k:
            out.append(k)
        d += timedelta(days=1)
    return out


METRICS = ["sr_created", "sr_completed", "inv_generated", "inv_generated_amt", "inv_paid", "inv_paid_amt",
           "collected", "prepaid", "outstanding", "billed", "health_created", "health_completed",
           "health_collected", "refunded"]


def _aggregate(fd: dict, lo: str, hi: str, group: str) -> tuple:
    rows = defaultdict(lambda: dict.fromkeys(METRICS, 0.0))
    inr = lambda d: d is not None and lo <= d <= hi  # noqa: E731
    days_to_pay = []
    for s in fd["srs"]:
        if inr(s["created"]):
            rows[_bucket(s["created"], group)]["sr_created"] += 1
        if inr(s["completed"]):
            rows[_bucket(s["completed"], group)]["sr_completed"] += 1
    for i in fd["invoices"]:
        if inr(i["date"]):
            r = rows[_bucket(i["date"], group)]
            r["inv_generated"] += 1
            r["inv_generated_amt"] += i["amount"]
            r["billed"] += i["amount"]
            if not i["paid"]:
                r["outstanding"] += i["due"]
        if i["paid"] and inr(i["paid_on"]):
            r = rows[_bucket(i["paid_on"], group)]
            r["inv_paid"] += 1
            r["inv_paid_amt"] += i["amount"]
            if i["date"]:
                days_to_pay.append((date.fromisoformat(i["paid_on"]) - date.fromisoformat(i["date"])).days)
    for h in fd["health"]:
        if inr(h["created"]):
            r = rows[_bucket(h["created"], group)]
            r["health_created"] += 1
            r["billed"] += h["amount"]
            if h["pay"]["state"] == "unpaid":
                r["outstanding"] += h["amount"]
        if inr(h["completed"]):
            rows[_bucket(h["completed"], group)]["health_completed"] += 1
    split = defaultdict(float)
    for p in fd["payments"]:
        if not inr(p["on"]):
            continue
        r = rows[_bucket(p["on"], group)]
        if p.get("refunded"):
            r["refunded"] += p["amount"]
            continue
        r["collected"] += p["amount"]
        split[p["source"] or "manual"] += p["amount"]
        if p["prepaid"]:
            r["prepaid"] += p["amount"]
        if p["kind"] in ("hsr", "booking"):
            r["health_collected"] += p["amount"]
    periods = [{"period": k, **{m: round(rows[k][m], 2) for m in METRICS}} for k in _buckets(lo, hi, group)]
    tot = {m: round(sum(p[m] for p in periods), 2) for m in METRICS}
    tot["completion_rate"] = round(100 * tot["sr_completed"] / tot["sr_created"], 1) if tot["sr_created"] else 0
    tot["avg_invoice"] = round(tot["inv_generated_amt"] / tot["inv_generated"], 2) if tot["inv_generated"] else 0
    tot["avg_days_to_pay"] = round(sum(days_to_pay) / len(days_to_pay), 1) if days_to_pay else None
    return periods, tot, [{"source": k, "amount": round(v, 2)} for k, v in sorted(split.items(), key=lambda x: -x[1])]


def _range(lo: str, hi: str) -> tuple:
    try:
        a, b = date.fromisoformat(lo), date.fromisoformat(hi)
    except ValueError:
        raise HTTPException(400, "Dates must be YYYY-MM-DD")
    if a > b:
        raise HTTPException(400, "from_date must be on or before to_date")
    if (b - a).days > 1100:
        raise HTTPException(400, "Range too large (max ~3 years)")
    n = (b - a).days + 1
    return lo, hi, (a - timedelta(days=n)).isoformat(), (a - timedelta(days=1)).isoformat()


def _cust_ids(ds, q: Optional[str]):
    if not q:
        return None
    ql = q.lower()
    return {cid for cid, c in ds["custs"].items()
            if ql in (c.get("name") or "").lower() or ql in (c.get("phone") or "")
            or ql in (c.get("customer_code") or c.get("code") or "").lower()}


async def _ctx(user, from_date, to_date, source, category, sr_status, pay_state, pay_source, q):
    lo, hi, plo, phi = _range(from_date, to_date)
    ds = await _dataset(user["tenant_id"])
    f = F(source, category, sr_status, pay_state, pay_source, _cust_ids(ds, q))
    return ds, _filtered(ds, f), lo, hi, plo, phi


def _common(from_date: str = Query(...), to_date: str = Query(...), source: Source = "all",
            category: Optional[str] = None, sr_status: Optional[str] = None,
            pay_state: Optional[Literal["prepaid", "paid", "unpaid", "refunded"]] = None,
            pay_source: Optional[Literal["wallet", "razorpay", "upi", "cash", "card", "bank_transfer", "manual"]] = None,
            q: Optional[str] = None):
    return dict(from_date=from_date, to_date=to_date, source=source, category=category,
                sr_status=sr_status, pay_state=pay_state, pay_source=pay_source, q=q)


@router.get("/overview")
async def overview(group: Group = "day", p: dict = Depends(_common), user: dict = Depends(ROLES)):
    ds, fd, lo, hi, plo, phi = await _ctx(user, **p)
    periods, tot, split = _aggregate(fd, lo, hi, group)
    _, prev, _ = _aggregate(fd, plo, phi, "month")
    cats = sorted({s["category"] for s in ds["srs"] if s["category"]})
    return {"from_date": lo, "to_date": hi, "prev_from": plo, "prev_to": phi, "group": group,
            "totals": tot, "previous": prev, "periods": periods, "source_split": split, "categories": cats}


def _customer_table(ds, fd, lo, hi) -> list:
    inr = lambda d: d is not None and lo <= d <= hi  # noqa: E731
    today = datetime.now(IST).date()
    acc = defaultdict(lambda: {"sr_created": 0, "sr_completed": 0, "inv_generated": 0, "inv_paid": 0,
                               "inv_unpaid": 0, "billed": 0.0, "paid": 0.0, "due": 0.0, "prepaid": 0.0,
                               "last_payment": None, "oldest_unpaid_days": None})

    def due(a, d, amt):
        a["due"] += amt
        age = (today - date.fromisoformat(d)).days
        a["oldest_unpaid_days"] = max(a["oldest_unpaid_days"] or 0, age)

    names = {}
    for s in fd["srs"] + fd["health"]:
        if s["customer_id"] and s.get("customer_name"):
            names.setdefault(s["customer_id"], s["customer_name"])
    for s in fd["srs"]:
        if s["customer_id"]:
            a = acc[s["customer_id"]]
            a["sr_created"] += inr(s["created"])
            a["sr_completed"] += inr(s["completed"])
    for i in fd["invoices"]:
        if i["customer_id"] and inr(i["date"]):
            a = acc[i["customer_id"]]
            a["inv_generated"] += 1
            a["billed"] += i["amount"]
            if i["paid"]:
                a["inv_paid"] += 1
            else:
                a["inv_unpaid"] += 1
                due(a, i["date"], i["due"])
    for h in fd["health"]:
        if h["customer_id"] and inr(h["created"]):
            a = acc[h["customer_id"]]
            a["billed"] += h["amount"]
            if h["pay"]["state"] == "unpaid" and h["amount"]:
                due(a, h["created"], h["amount"])
    for p in fd["payments"]:
        if p["customer_id"] and not p.get("refunded"):
            a = acc[p["customer_id"]]
            if inr(p["on"]):
                a["paid"] += p["amount"]
                a["prepaid"] += p["amount"] if p["prepaid"] else 0
            if p["on"] and (not a["last_payment"] or p["on"] > a["last_payment"]):
                a["last_payment"] = p["on"]
    out = []
    for cid, a in acc.items():
        c = ds["custs"].get(cid) or {}
        out.append({"customer_id": cid, "name": c.get("name") or names.get(cid) or "—", "code": c.get("customer_code") or c.get("code"),
                    "phone": c.get("phone"), **{k: (round(v, 2) if isinstance(v, float) else v) for k, v in a.items()}})
    return out


def _ageing(rows) -> list:
    buckets = [("0-30", 0, 30), ("31-60", 31, 60), ("61-90", 61, 90), ("90+", 91, 10 ** 6)]
    return [{"bucket": n, "customers": sum(1 for r in rows if r["due"] > 0 and lo <= (r["oldest_unpaid_days"] or 0) <= hi),
             "amount": round(sum(r["due"] for r in rows if r["due"] > 0 and lo <= (r["oldest_unpaid_days"] or 0) <= hi), 2)}
            for n, lo, hi in buckets]


@router.get("/customers")
async def customers(p: dict = Depends(_common), user: dict = Depends(ROLES)):
    ds, fd, lo, hi, _, _ = await _ctx(user, **p)
    rows = [r for r in _customer_table(ds, fd, lo, hi)
            if r["sr_created"] or r["sr_completed"] or r["inv_generated"] or r["billed"] or r["paid"]]
    top = lambda k: [r for r in sorted(rows, key=lambda r: -r[k]) if r[k] > 0][:10]  # noqa: E731
    active = {r["customer_id"] for r in rows}
    inactive = [{"customer_id": cid, "name": c.get("name") or "—", "code": c.get("customer_code") or c.get("code"),
                 "phone": c.get("phone")} for cid, c in ds["custs"].items()
                if cid not in active and (p["q"] is None or cid in (_cust_ids(ds, p["q"]) or set()))][:500]
    return {"customers": rows, "inactive": inactive,
            "leaderboards": {k: top(k) for k in ("sr_created", "sr_completed", "inv_generated", "paid", "due", "prepaid")},
            "split": {"fully_paid": sum(1 for r in rows if r["billed"] > 0 and r["due"] == 0),
                      "with_dues": sum(1 for r in rows if r["due"] > 0),
                      "total_due": round(sum(r["due"] for r in rows), 2)},
            "ageing": _ageing(rows)}


@router.get("/customers/{cid}/statement")
async def statement(cid: str, user: dict = Depends(ROLES)):
    ds = await _dataset(user["tenant_id"])
    srs = [s for s in ds["srs"] if s["customer_id"] == cid]
    c = ds["custs"].get(cid) or ({"name": srs[0].get("customer_name")} if srs else None)
    if not c:
        raise HTTPException(404, "Customer not found")
    invs = [i for i in ds["invoices"] if i["customer_id"] == cid]
    health = [h for h in ds["health"] if h["customer_id"] == cid]
    pays = [p for p in _payments(ds) if p["customer_id"] == cid]
    billed = sum(i["amount"] for i in invs) + sum(h["amount"] for h in health if not h["dead"])
    paid = sum(p["amount"] for p in pays if not p.get("refunded"))
    due = sum(i["due"] for i in invs if not i["paid"]) + sum(
        h["amount"] for h in health if not h["dead"] and h["pay"]["state"] == "unpaid")
    srt = lambda rows, k: sorted(rows, key=lambda r: r.get(k) or "", reverse=True)  # noqa: E731
    return {"customer": {"id": cid, "name": c.get("name"), "code": c.get("customer_code") or c.get("code"),
                         "phone": c.get("phone"), "wallet_balance": c.get("wallet_balance") or 0},
            "lifetime": {"billed": round(billed, 2), "paid": round(paid, 2), "due": round(due, 2)},
            "service_requests": srt(srs, "created"), "invoices": srt(invs, "date"),
            "payments": srt(pays, "on"), "health": srt(health, "created")}


EXPORTS = Literal["periods", "customers", "srs", "invoices", "payments", "health"]


@router.get("/export/{kind}.csv")
async def export_csv(kind: EXPORTS, group: Group = "day", p: dict = Depends(_common), user: dict = Depends(ROLES)):
    ds, fd, lo, hi, _, _ = await _ctx(user, **p)
    inr = lambda d: d is not None and lo <= d <= hi  # noqa: E731
    name = lambda cid: (ds["custs"].get(cid) or {}).get("name")  # noqa: E731
    if kind == "periods":
        periods, tot, _ = _aggregate(fd, lo, hi, group)
        header = ["Period", "SRs created", "SRs completed", "Invoices generated", "Invoices generated INR",
                  "Invoices paid", "Invoices paid INR", "Collected INR", "Prepaid INR", "Outstanding INR",
                  "Health bookings", "Health collected INR"]
        keys = ["sr_created", "sr_completed", "inv_generated", "inv_generated_amt", "inv_paid", "inv_paid_amt",
                "collected", "prepaid", "outstanding", "health_created", "health_collected"]
        data = [[r["period"], *[r[k] for k in keys]] for r in periods] + [["TOTAL", *[tot[k] for k in keys]]]
    elif kind == "customers":
        rows = _customer_table(ds, fd, lo, hi)
        header = ["Customer", "Code", "Phone", "SRs created", "SRs completed", "Invoices generated", "Invoices paid",
                  "Unpaid invoices", "Billed INR", "Paid INR", "Due INR", "Prepaid INR", "Last payment",
                  "Oldest unpaid (days)"]
        data = [[r["name"], r["code"], r["phone"], r["sr_created"], r["sr_completed"], r["inv_generated"],
                 r["inv_paid"], r["inv_unpaid"], r["billed"], r["paid"], r["due"], r["prepaid"], r["last_payment"],
                 r["oldest_unpaid_days"]] for r in sorted(rows, key=lambda r: -r["billed"])]
    elif kind == "srs":
        header = ["SR No", "Customer", "Category", "Status", "Created", "Completed", "Payment", "Amount INR",
                  "Paid at", "Payment ID", "Source"]
        data = [[s["no"], name(s["customer_id"]), s["category"], s["status"], s["created"], s["completed"],
                 s["pay"]["state"], s["pay"].get("amount"), s["pay"].get("paid_at"), s["pay"].get("payment_id"),
                 s["pay"].get("source")] for s in fd["srs"] if inr(s["created"]) or inr(s["completed"])]
    elif kind == "invoices":
        header = ["Invoice No", "Customer", "Category", "Date", "Amount INR", "Status", "Paid on", "Payment ID", "Source"]
        data = [[i["no"], name(i["customer_id"]), i["category"], i["date"], i["amount"],
                 "Paid" if i["paid"] else "Unpaid", i["paid_on"], i["payment_id"], i["source"]]
                for i in fd["invoices"] if inr(i["date"]) or inr(i["paid_on"])]
    elif kind == "payments":
        header = ["Type", "Reference", "Customer", "Amount INR", "Paid at", "Payment ID", "Source", "Prepaid", "Refunded"]
        data = [[p_["kind"], p_["ref"], name(p_["customer_id"]), p_["amount"], p_["paid_at"], p_["payment_id"],
                 p_["source"], "Yes" if p_["prepaid"] else "No", "Yes" if p_.get("refunded") else "No"]
                for p_ in sorted(fd["payments"], key=lambda x: x["on"] or "") if inr(p_["on"])]
    else:
        header = ["Type", "No", "Customer", "Category", "Status", "Created", "Amount INR", "Payment", "Paid at",
                  "Payment ID", "Source"]
        data = [[h["kind"], h["no"], name(h["customer_id"]) or h["customer_name"], h["category"], h["status"],
                 h["created"], h["amount"], h["pay"]["state"], h["pay"].get("paid_at"), h["pay"].get("payment_id"),
                 h["pay"].get("source")] for h in fd["health"] if inr(h["created"])]
    return csv_response(f"invoice-analytics_{kind}_{lo}_to_{hi}.csv", header, data)
