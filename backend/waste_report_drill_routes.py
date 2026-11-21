"""Waste Reports: filter options + click-through list of billed customers per waste type."""
from __future__ import annotations

from collections import defaultdict
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from core import db, get_current_user
from pricing_routes import _date_bounds, waste_filters, waste_inv_match, waste_scope_match

router = APIRouter(tags=["waste-report"])


@router.get("/waste-types/report/filter-options")
async def waste_filter_options(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    locs = await db.locations.find({"tenant_id": tid, "type": {"$in": ["state", "district", "lsgd", "ward"]}},
                                   {"_id": 0, "id": 1, "name": 1, "type": 1, "parent_id": 1, "ward_no": 1}).to_list(20000)
    out = {k: [] for k in ("states", "districts", "lsgds", "wards")}
    for loc in sorted(locs, key=lambda x: (x.get("name") or "").lower()):
        name = loc.get("name") or "—"
        if loc["type"] == "ward" and loc.get("ward_no"):
            name = f"{loc['ward_no']} · {name}"
        out[loc["type"] + "s"].append({"id": loc["id"], "name": name, "parent_id": loc.get("parent_id")})
    out["zones"] = [{"id": z["id"], "name": z.get("name"), "parent_id": z.get("lsgd_id")} async for z in
                    db.health_zones.find({"tenant_id": tid}, {"_id": 0, "id": 1, "name": 1, "lsgd_id": 1}).sort("name", 1)]
    staff = {f["id"]: f.get("name") or "—" async for f in
             db.field_staff.find({"tenant_id": tid, "deleted_at": {"$in": [None, ""]}}, {"_id": 0, "id": 1, "name": 1})}
    extra: dict = {}
    async for g in db.invoices.aggregate([
        {"$match": {"tenant_id": tid, "items": {"$elemMatch": {"waste_type_id": {"$nin": [None, ""]}}}}},
        {"$group": {"_id": {"id": "$field_staff_id", "n": {"$cond": [
            {"$gt": [{"$strLenCP": {"$ifNull": ["$field_staff_name", ""]}}, 0]},
            "$field_staff_name", {"$ifNull": ["$service_assigned_staff_name", ""]}]}}}},
    ]):
        fid, nm = g["_id"].get("id"), (g["_id"].get("n") or "").strip()
        if fid and fid not in staff:
            staff[fid] = nm or "Removed staff"
        elif not fid:
            extra["__none__" if not nm else f"name:{nm}"] = nm or "Not recorded"
    out["field_staff"] = sorted([{"id": k, "name": v} for k, v in {**staff, **extra}.items()],
                                key=lambda x: (x["id"] == "__none__", x["name"].lower()))
    return out


def _pay_status(paid: int, n: int) -> str:
    if paid == n:
        return "Paid"
    return "Unpaid" if paid == 0 else f"Part paid ({paid}/{n})"


@router.get("/waste-types/report/customers")
async def waste_report_customers(waste_type_id: str, txn: str = "all", period: str = "monthly",
                                 from_: Optional[str] = None, to: Optional[str] = None,
                                 flt: dict = Depends(waste_filters), user: dict = Depends(get_current_user)):
    """One row per customer billed for this waste type in the period (same filters as the report)."""
    if txn not in ("all", "charge", "pay"):
        raise HTTPException(400, "invalid txn")
    tid = user["tenant_id"]
    f, t = _date_bounds(period, from_, to)
    item_m: dict = {"items.waste_type_id": waste_type_id}
    if txn == "pay":
        item_m["items.transaction_type"] = "PAY"
    elif txn == "charge":
        item_m["items.transaction_type"] = {"$ne": "PAY"}
    pipe = waste_inv_match(tid, f, t, flt["date_basis"], await waste_scope_match(tid, flt)) + [
        {"$match": {"items.waste_type_id": waste_type_id}},
        {"$project": {"_id": 0, "id": 1, "invoice_no": 1, "customer_id": 1, "customer_name": 1, "_day": 1,
                      "total": 1, "balance_due": 1, "payment_status": 1, "field_staff_name": 1,
                      "service_assigned_staff_name": 1, "created_by_name": 1, "items": 1}},
        {"$unwind": "$items"},
        {"$match": item_m},
    ]
    lines = await db.invoices.aggregate(pipe).to_list(50000)
    wt = await db.waste_types.find_one({"id": waste_type_id, "tenant_id": tid}, {"_id": 0, "waste_name": 1}) or {}

    acc: dict = {}
    for ln in lines:
        it = ln["items"]
        cid = ln.get("customer_id") or f"walkin:{ln.get('customer_name') or '—'}"
        a = acc.setdefault(cid, {"customer_id": ln.get("customer_id"), "customer_name": ln.get("customer_name"),
                                 "qty_kg": 0.0, "amount": 0.0, "bills": {}, "field_staff": set(), "billed_by": set()})
        a["qty_kg"] += float(it.get("qty_kg") or 0)
        a["amount"] += abs(float(it.get("amount") or 0))
        a["bills"][ln["id"]] = ln
        fs = ln.get("field_staff_name") or ln.get("service_assigned_staff_name")
        if fs:
            a["field_staff"].add(fs)
        if ln.get("created_by_name"):
            a["billed_by"].add(ln["created_by_name"])

    cids = [a["customer_id"] for a in acc.values() if a["customer_id"]]
    cust = {c["id"]: c async for c in db.customers.find(
        {"tenant_id": tid, "id": {"$in": cids}},
        {"_id": 0, "id": 1, "name": 1, "customer_code": 1, "phone": 1, "lsgd_id": 1, "ward_id": 1,
         "zone_id": 1, "address": 1, "house_name": 1, "landmark": 1})}
    loc_ids = {x for c in cust.values() for x in (c.get("lsgd_id"), c.get("ward_id")) if x}
    locs = {loc["id"]: loc async for loc in db.locations.find({"tenant_id": tid, "id": {"$in": list(loc_ids)}},
                                                      {"_id": 0, "id": 1, "name": 1, "ward_no": 1})}
    ward_ids = [c.get("ward_id") for c in cust.values() if c.get("ward_id")]
    ward_zone = {w["ward_id"]: w["zone_id"] async for w in db.health_zone_wards.find(
        {"tenant_id": tid, "ward_id": {"$in": ward_ids}}, {"_id": 0, "ward_id": 1, "zone_id": 1})}
    zone_ids = set(ward_zone.values()) | {c["zone_id"] for c in cust.values() if c.get("zone_id")}
    zones = {z["id"]: z.get("name") async for z in db.health_zones.find(
        {"tenant_id": tid, "id": {"$in": list(zone_ids)}}, {"_id": 0, "id": 1, "name": 1})}

    rows, tot = [], defaultdict(float)
    for a in acc.values():
        c = cust.get(a["customer_id"]) or {}
        ward = locs.get(c.get("ward_id")) or {}
        bills = list(a["bills"].values())
        paid = sum(1 for b in bills if b.get("payment_status") == "paid")
        bill_amt = sum(float(b.get("total") or 0) for b in bills)
        due = sum(float(b.get("balance_due") if b.get("balance_due") is not None
                        else (0 if b.get("payment_status") == "paid" else b.get("total") or 0)) for b in bills)
        qty = round(a["qty_kg"], 2)
        rows.append({
            "customer_id": a["customer_id"], "customer_name": c.get("name") or a["customer_name"] or "Walk-in",
            "customer_code": c.get("customer_code"), "phone": c.get("phone"),
            "address": c.get("address") or ", ".join(x for x in (c.get("house_name"), c.get("landmark")) if x),
            "lsgd": (locs.get(c.get("lsgd_id")) or {}).get("name"),
            "ward": (f"{ward.get('ward_no')} · " if ward.get("ward_no") else "") + (ward.get("name") or "") or None,
            "health_zone": zones.get(ward_zone.get(c.get("ward_id")) or c.get("zone_id")),
            "field_staff": ", ".join(sorted(a["field_staff"])) or "Not recorded",
            "billed_by": ", ".join(sorted(a["billed_by"])) or "Not recorded",
            "invoice_count": len(bills),
            "invoice_nos": ", ".join(sorted(b.get("invoice_no") or "" for b in bills)),
            "dates": ", ".join(sorted({b.get("_day") for b in bills if b.get("_day")})),
            "qty_kg": qty, "rate": round(a["amount"] / qty, 2) if qty else 0, "amount": round(a["amount"], 2),
            "bill_amount": round(bill_amt, 2), "balance_due": round(due, 2),
            "payment_status": _pay_status(paid, len(bills)),
        })
        for k in ("qty_kg", "amount", "bill_amount", "balance_due"):
            tot[k] += rows[-1][k]
        tot["invoice_count"] += len(bills)
    rows.sort(key=lambda r: (r["lsgd"] or "~", r["ward"] or "~", -r["qty_kg"]))
    totals = {k: round(v, 2) for k, v in tot.items()}
    totals["invoice_count"] = int(tot["invoice_count"])
    totals["customers"] = len(rows)
    totals["rate"] = round(totals.get("amount", 0) / totals["qty_kg"], 2) if totals.get("qty_kg") else 0
    return {"waste_type_id": waste_type_id, "waste_name": wt.get("waste_name") or "", "txn": txn,
            "from": f, "to": t, "date_basis": flt["date_basis"], "rows": rows, "totals": totals}
