"""Iter 254 · Finance → Invoice Analytics.

One in-memory dataset per request (SRs, invoices, HSRs, health bookings),
normalised into records, then filtered, bucketed (day/week/month, IST)
and aggregated for cards, charts, period table, customer analysis,
customer statements and CSV exports.
"""
from __future__ import annotations

import asyncio
import time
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


_DS_TTL = 30
_DS_CACHE: dict = {}
_DS_LOCKS: dict = {}


async def _dataset(tid: str) -> dict:
    """Tenant-wide dataset, cached 30s and shared by concurrent requests (read-only)."""
    hit = _DS_CACHE.get(tid)
    if hit and time.monotonic() - hit[0] < _DS_TTL:
        return hit[1]
    async with _DS_LOCKS.setdefault(tid, asyncio.Lock()):
        hit = _DS_CACHE.get(tid)
        if hit and time.monotonic() - hit[0] < _DS_TTL:
            return hit[1]
        ds = await _load_dataset(tid)
        _DS_CACHE[tid] = (time.monotonic(), ds)
        return ds


async def _load_dataset(tid: str) -> dict:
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
         "paid_txn_id": 1, "prepaid_amount": 1, "balance_due": 1, "payment_source": 1,
         "service_date": 1, "service_completed_at": 1}).to_list(200000)
    inv_rows = []
    for i in invs:
        paid = i.get("payment_status") == "paid"
        inv_rows.append({
            "kind": "invoice", "id": i["id"], "no": i.get("invoice_no"), "customer_id": i.get("customer_id"),
            "sr_id": i.get("service_request_id"), "category": sr_cat.get(i.get("service_request_id")),
            "date": _d(i.get("date") or i.get("created_at")), "amount": float(i.get("total") or 0),
            "service_date": _d(i.get("service_date") or i.get("service_completed_at")),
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
           "health_collected", "refunded", "bills_paid", "bills_paid_amt", "bills_unpaid", "bills_unpaid_amt"]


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
            if i["paid"]:
                r["bills_paid"] += 1
                r["bills_paid_amt"] += i["amount"]
            else:
                r["outstanding"] += i["due"]
                r["bills_unpaid"] += 1
                r["bills_unpaid_amt"] += i["amount"]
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


async def _ctx(user, from_date, to_date, source, category, sr_status, pay_state, pay_source, q,
               date_basis="invoice"):
    lo, hi, plo, phi = _range(from_date, to_date)
    ds = await _dataset(user["tenant_id"])
    f = F(source, category, sr_status, pay_state, pay_source, _cust_ids(ds, q))
    fd = _filtered(ds, f)
    if date_basis == "service":  # bill invoices on their service date (matches Invoices page "Service date" filter)
        fd["invoices"] = [{**i, "date": i["service_date"]} for i in fd["invoices"]]
    return ds, fd, lo, hi, plo, phi


def _common(from_date: str = Query(...), to_date: str = Query(...), source: Source = "all",
            category: Optional[str] = None, sr_status: Optional[str] = None,
            pay_state: Optional[Literal["prepaid", "paid", "unpaid", "refunded"]] = None,
            pay_source: Optional[Literal["wallet", "razorpay", "upi", "cash", "card", "bank_transfer", "manual"]] = None,
            q: Optional[str] = None, date_basis: Literal["invoice", "service"] = "invoice"):
    return dict(from_date=from_date, to_date=to_date, source=source, category=category,
                sr_status=sr_status, pay_state=pay_state, pay_source=pay_source, q=q, date_basis=date_basis)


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
                    "phone": c.get("phone"), "wallet_balance": round(float(c.get("wallet_balance") or 0), 2),
                    **{k: (round(v, 2) if isinstance(v, float) else v) for k, v in a.items()}})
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


# ───────────── Staff-wise billing (customer list + staff summary) ─────────────
GroupBy = Literal["bill_field_staff", "bill_creator", "resp_field_staff", "resp_office_staff"]


async def _staff_billing(user, p, created_by_id, field_staff_id, resp_office_id, resp_field_id, min_due, due_only, group_by,
                         only_staff: Optional[str] = None):
    ds, fd, lo, hi, _, _ = await _ctx(user, **p)
    tid = user["tenant_id"]
    invs = [i for i in fd["invoices"] if i["date"] and lo <= i["date"] <= hi]
    meta = {m["id"]: m for m in await db.invoices.find(
        {"tenant_id": tid, "id": {"$in": [i["id"] for i in invs]}},
        {"_id": 0, "id": 1, "created_by_id": 1, "created_by": 1, "created_by_name": 1, "created_by_role": 1,
         "field_staff_id": 1, "field_staff_name": 1, "service_assigned_staff_name": 1}).to_list(200000)}
    cust = {c["id"]: c for c in await db.customers.find(
        {"tenant_id": tid, "id": {"$in": list({i["customer_id"] for i in invs if i["customer_id"]})}},
        {"_id": 0, "id": 1, "name": 1, "customer_code": 1, "phone": 1, "responsible_office_staff_id": 1,
         "responsible_office_staff_name": 1, "responsible_field_staff_id": 1, "responsible_field_staff_name": 1}).to_list(200000)}
    rows, opts = [], {"bill_creator": {}, "bill_field_staff": {}, "resp_office_staff": {}, "resp_field_staff": {}}
    for i in invs:
        m, c = meta.get(i["id"], {}), cust.get(i["customer_id"]) or {}
        r = {"inv": i, "c": c,
             "creator_id": m.get("created_by_id") or m.get("created_by"), "creator": m.get("created_by_name") or "Not recorded",
             "creator_role": m.get("created_by_role") or "", "fs_id": m.get("field_staff_id"),
             "fs": m.get("field_staff_name") or m.get("service_assigned_staff_name") or "Not recorded",
             "ro_id": c.get("responsible_office_staff_id"), "ro": c.get("responsible_office_staff_name") or "Not assigned",
             "rf_id": c.get("responsible_field_staff_id"), "rf": c.get("responsible_field_staff_name") or "Not assigned"}
        for k, (ik, nk) in {"bill_creator": ("creator_id", "creator"), "bill_field_staff": ("fs_id", "fs"),
                            "resp_office_staff": ("ro_id", "ro"), "resp_field_staff": ("rf_id", "rf")}.items():
            if r[ik]:
                opts[k][r[ik]] = r[nk]
        if (created_by_id and r["creator_id"] != created_by_id) or (field_staff_id and r["fs_id"] != field_staff_id) \
                or (resp_office_id and r["ro_id"] != resp_office_id) or (resp_field_id and r["rf_id"] != resp_field_id):
            continue
        rows.append(r)
    key, kid = {"bill_field_staff": ("fs", "fs_id"), "bill_creator": ("creator", "creator_id"),
                "resp_field_staff": ("rf", "rf_id"), "resp_office_staff": ("ro", "ro_id")}[group_by]
    if only_staff is not None:
        return [r for r in rows if only_staff == "__all__" or (r[kid] or r[key]) == only_staff], lo, hi
    acc = {}
    for r in rows:
        i, cid = r["inv"], r["inv"]["customer_id"] or "—"
        a = acc.setdefault(cid, {"customer_id": cid, "customer_code": r["c"].get("customer_code"),
                                 "customer_name": r["c"].get("name") or ("No customer linked" if cid == "—" else "Customer not found"),
                                 "phone": r["c"].get("phone"), "resp_office_staff": r["ro"], "resp_field_staff": r["rf"],
                                 "bill_creators": set(), "bill_field_staff": set(), "invoices": 0, "billed": 0.0, "collected": 0.0, "due": 0.0})
        a["bill_creators"].add(r["creator"])
        a["bill_field_staff"].add(r["fs"])
        a["invoices"] += 1
        a["billed"] += i["amount"]
        d = 0.0 if i["paid"] else i["due"]
        a["due"] += d
        a["collected"] += i["amount"] - d
    custs = []
    for a in acc.values():
        if (due_only and a["due"] <= 0) or (min_due and a["due"] < min_due):
            continue
        custs.append({**a, "bill_creators": ", ".join(sorted(a["bill_creators"])), "bill_field_staff": ", ".join(sorted(a["bill_field_staff"])),
                      **{k: round(a[k], 2) for k in ("billed", "collected", "due")}})
    keep = {c["customer_id"] for c in custs}
    st = {}
    for r in rows:
        if (r["inv"]["customer_id"] or "—") not in keep:
            continue
        i = r["inv"]
        s = st.setdefault(r[kid] or r[key], {"staff": r[key], "staff_key": r[kid] or r[key], "role": r["creator_role"] if key == "creator" else "", "customers": set(),
                                   "invoices": 0, "billed": 0.0, "collected": 0.0, "due": 0.0})
        d = 0.0 if i["paid"] else i["due"]
        s["customers"].add(i["customer_id"])
        s["invoices"] += 1
        s["billed"] += i["amount"]
        s["due"] += d
        s["collected"] += i["amount"] - d
    staff = [{**s, "customers": len(s["customers"]), **{k: round(s[k], 2) for k in ("billed", "collected", "due")},
              "collection_pct": round(100 * s["collected"] / s["billed"], 1) if s["billed"] else 0.0} for s in st.values()]
    staff.sort(key=lambda s: -s["billed"])
    custs.sort(key=lambda c: -c["due"])
    tot = {k: round(sum(c[k] for c in custs), 2) for k in ("billed", "collected", "due")}
    tot.update(customers=len(custs), invoices=sum(c["invoices"] for c in custs),
               collection_pct=round(100 * tot["collected"] / tot["billed"], 1) if tot["billed"] else 0.0)
    return {"from_date": lo, "to_date": hi, "group_by": group_by, "customers": custs, "staff": staff, "totals": tot,
            "options": {k: sorted([{"id": i, "name": n} for i, n in v.items()], key=lambda x: (x["name"] or "").lower()) for k, v in opts.items()}}


def _sb_params(created_by_id: Optional[str] = None, field_staff_id: Optional[str] = None, resp_office_id: Optional[str] = None,
               resp_field_id: Optional[str] = None, min_due: float = 0, due_only: bool = False,
               group_by: GroupBy = "bill_field_staff"):
    return dict(created_by_id=created_by_id, field_staff_id=field_staff_id, resp_office_id=resp_office_id,
                resp_field_id=resp_field_id, min_due=min_due, due_only=due_only, group_by=group_by)


@router.get("/staff-billing")
async def staff_billing(p: dict = Depends(_common), s: dict = Depends(_sb_params), user: dict = Depends(ROLES)):
    return await _staff_billing(user, p, **s)


@router.get("/staff-billing/{kind}.csv")
async def staff_billing_csv(kind: Literal["customers", "staff"], p: dict = Depends(_common), s: dict = Depends(_sb_params),
                            user: dict = Depends(ROLES)):
    d = await _staff_billing(user, p, **s)
    if kind == "customers":
        header = ["Customer code", "Customer", "Phone", "Responsible office staff", "Responsible field staff", "Bill created by",
                  "Field staff on bill", "Invoices", "Billed", "Collected", "Due"]
        data = [[c["customer_code"], c["customer_name"], c["phone"], c["resp_office_staff"], c["resp_field_staff"], c["bill_creators"],
                 c["bill_field_staff"], c["invoices"], c["billed"], c["collected"], c["due"]] for c in d["customers"]]
        t = d["totals"]
        data.append(["TOTAL", f"{t['customers']} customers", "", "", "", "", "", t["invoices"], t["billed"], t["collected"], t["due"]])
    else:
        header = ["Staff", "Role", "Customers", "Invoices", "Billed", "Collected", "Due", "Collection %"]
        data = [[x["staff"], x["role"], x["customers"], x["invoices"], x["billed"], x["collected"], x["due"], x["collection_pct"]] for x in d["staff"]]
        t = d["totals"]
        data.append(["TOTAL", "", t["customers"], t["invoices"], t["billed"], t["collected"], t["due"], t["collection_pct"]])
    return csv_response(f"staff-billing_{kind}_{s['group_by']}_{d['from_date']}_to_{d['to_date']}.csv", header, data)


@router.get("/staff-billing/dues")
async def staff_dues(staff_key: str, p: dict = Depends(_common), s: dict = Depends(_sb_params),
                     user: dict = Depends(ROLES)):
    """Collection sheet: unpaid bills of one staff row, grouped by customer with contact + location."""
    rows, lo, hi = await _staff_billing(user, p, **s, only_staff=staff_key)
    tid = user["tenant_id"]
    unpaid = [r for r in rows if not r["inv"]["paid"] and r["inv"]["due"] > 0.009]
    if s.get("min_due") or s.get("due_only"):  # same customer-level filter as the staff table
        keep = {c["customer_id"] for c in (await _staff_billing(user, p, **s))["customers"]}
        unpaid = [r for r in unpaid if (r["inv"]["customer_id"] or "—") in keep]
    cids = list({r["inv"]["customer_id"] for r in unpaid if r["inv"]["customer_id"]})
    cust = {c["id"]: c for c in await db.customers.find(
        {"tenant_id": tid, "id": {"$in": cids}},
        {"_id": 0, "id": 1, "name": 1, "customer_code": 1, "phone": 1, "alt_phone": 1, "address": 1, "landmark": 1,
         "house_name": 1,
         "latitude": 1, "longitude": 1, "lsgd_id": 1, "ward_id": 1, "wallet_balance": 1}).to_list(len(cids) + 1)}
    loc_ids = list({x for c in cust.values() for x in (c.get("lsgd_id"), c.get("ward_id")) if x})
    locs = {x["id"]: x.get("name") for x in await db.locations.find(
        {"tenant_id": tid, "id": {"$in": loc_ids}}, {"_id": 0, "id": 1, "name": 1}).to_list(len(loc_ids) + 1)}
    nos = {m["id"]: m for m in await db.invoices.find(
        {"tenant_id": tid, "id": {"$in": [r["inv"]["id"] for r in unpaid]}},
        {"_id": 0, "id": 1, "ebill_url": 1, "invoice_no": 1}).to_list(len(unpaid) + 1)}
    acc: dict = {}
    for r in unpaid:
        i = r["inv"]
        cid = i["customer_id"] or "—"
        c = cust.get(cid) or {}
        a = acc.setdefault(cid, {
            "customer_id": cid, "customer_code": c.get("customer_code"), "name": c.get("name") or "No customer linked",
            "phone": c.get("phone"), "alt_phone": c.get("alt_phone"),
            "address": c.get("address") or c.get("house_name") or None,
            "landmark": c.get("landmark"), "lsgd": locs.get(c.get("lsgd_id")) or "", "ward": locs.get(c.get("ward_id")) or "",
            "lat": c.get("latitude") or None, "lng": c.get("longitude") or None,
            "wallet_balance": round(float(c.get("wallet_balance") or 0), 2), "due": 0.0, "bills": []})
        m = nos.get(i["id"]) or {}
        a["bills"].append({"id": i["id"], "invoice_no": i["no"], "date": i["date"], "service_date": i["service_date"],
                           "field_staff": r["fs"],
                           "total": round(i["amount"], 2), "due": round(i["due"], 2), "ebill_url": m.get("ebill_url")})
        a["due"] += i["due"]
    custs = []
    for a in acc.values():
        a["due"] = round(a["due"], 2)
        a["bills"].sort(key=lambda b: b["date"] or "")
        a["oldest"] = a["bills"][0]["date"] if a["bills"] else None
        a["service_dates"] = sorted({b["service_date"] for b in a["bills"] if b["service_date"]})
        a["field_staff_names"] = sorted({b["field_staff"] for b in a["bills"] if b["field_staff"] and b["field_staff"] != "Not recorded"})
        custs.append(a)
    from pay_all_routes import ensure_pay_tokens
    toks = await ensure_pay_tokens(tid, [a["customer_id"] for a in custs if a["customer_id"] != "—"])
    for a in custs:
        a["pay_token"] = toks.get(a["customer_id"])
    custs.sort(key=lambda c: (c["lsgd"].lower(), c["ward"].lower(), -c["due"]))
    staff_name = "All staff" if staff_key == "__all__" else rows[0][{"bill_field_staff": "fs", "bill_creator": "creator", "resp_field_staff": "rf",
                          "resp_office_staff": "ro"}[s["group_by"]]] if rows else staff_key
    return {"from_date": lo, "to_date": hi, "staff": staff_name, "group_by": s["group_by"], "customers": custs,
            "totals": {"customers": len(custs), "bills": sum(len(c["bills"]) for c in custs),
                       "due": round(sum(c["due"] for c in custs), 2),
                       "wallet": round(sum(c["wallet_balance"] for c in custs), 2)}}
