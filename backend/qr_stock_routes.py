"""QR bag stock: allocate packets of bags to retailers (biohazard stores), field staff or
delivery partners; field staff sell packets to customers (challan + invoice + payment link)."""
from __future__ import annotations

import asyncio
import logging
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import (db, audit, new_id, now_iso, require_roles, get_current_staff,
                  ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW)
from qr_routes import _next_challan_no, _new_delivery_pin

router = APIRouter(tags=["qr-stock"])
log = logging.getLogger(__name__)
ADMIN = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW)
Kind = Literal["retailer", "field_staff", "delivery"]


async def _holders(tid: str, kind: str) -> list:
    if kind == "retailer":
        cur = db.service_partners.find({"tenant_id": tid, "subcategory": "biohazard_store", "is_active": {"$ne": False}},
                                       {"_id": 0, "id": 1, "name": 1, "business_name": 1, "phone": 1})
        return [{"id": p["id"], "name": p.get("business_name") or p.get("name"), "phone": p.get("phone")} async for p in cur]
    if kind == "field_staff":
        cur = db.field_staff.find({"tenant_id": tid, "deleted_at": {"$in": [None, ""]},
                                   "status": {"$nin": ["inactive", "terminated", "suspended"]}},
                                  {"_id": 0, "id": 1, "name": 1, "phone": 1})
        return [{"id": f["id"], "name": f.get("name"), "phone": f.get("phone")} async for f in cur]
    out = [{"id": g["id"], "name": g.get("name"), "phone": g.get("phone")} async for g in db.gig_partners.find(
        {"tenant_id": tid, "status": {"$nin": ["inactive", "blocked", "rejected"]}}, {"_id": 0, "id": 1, "name": 1, "phone": 1})]
    out += [{"id": d["id"], "name": d.get("name"), "phone": d.get("phone")} async for d in db.partner_delivery_staff.find(
        {"tenant_id": tid, "is_active": {"$ne": False}}, {"_id": 0, "id": 1, "name": 1, "phone": 1})]
    return out


@router.get("/qr-stock/holders")
async def list_holders(kind: Kind, user: dict = Depends(ADMIN)):
    rows = await _holders(user["tenant_id"], kind)
    return sorted(rows, key=lambda r: (r.get("name") or "").lower())


@router.get("/qr-stock/batch-availability")
async def batch_availability(user: dict = Depends(ADMIN)):
    tid = user["tenant_id"]
    avail = {r["_id"]: r for r in await db.qr_bags.aggregate([
        {"$match": {"tenant_id": tid, "status": "generated"}},
        {"$group": {"_id": "$batch_id", "available": {"$sum": 1}, "first": {"$min": "$qr_code"}}},
    ]).to_list(2000)}
    batches = await db.qr_batches.find({"tenant_id": tid}, {"_id": 0}).sort("created_at", -1).to_list(500)
    return [{"id": b["id"], "label": b.get("label"), "waste_category": b.get("waste_category"),
             "colour_code": b.get("colour_code"), "price_per_bag": b.get("price_per_bag") or 0,
             "stock_only": bool(b.get("stock_only")),
             "first_code": b.get("first_code"), "last_code": b.get("last_code"),
             "available": (avail.get(b["id"]) or {}).get("available", 0),
             "next_code": (avail.get(b["id"]) or {}).get("first")} for b in batches]


class AllocateIn(BaseModel):
    holder_kind: Kind
    holder_id: str
    batch_id: str
    count: int = Field(ge=1, le=5000)
    pack_size: Literal[10, 20, 50]


async def _next_packet_no(tid: str) -> int:
    r = await db.counters.find_one_and_update({"_id": f"qr_packet:{tid}"}, {"$inc": {"seq": 1}},
                                              upsert=True, return_document=True)
    return r["seq"]


@router.post("/qr-stock/allocate")
async def allocate(body: AllocateIn, user: dict = Depends(ADMIN)):
    tid = user["tenant_id"]
    holder = next((h for h in await _holders(tid, body.holder_kind) if h["id"] == body.holder_id), None)
    if not holder:
        raise HTTPException(404, "Selected retailer / staff / partner not found")
    batch = await db.qr_batches.find_one({"id": body.batch_id, "tenant_id": tid}, {"_id": 0})
    if not batch:
        raise HTTPException(404, "Batch not found")
    if not batch.get("stock_only"):
        raise HTTPException(400, "Only 'Stock only' batches can be allotted. Mark this batch as Stock only in Batches first.")
    bags = await db.qr_bags.find({"tenant_id": tid, "batch_id": body.batch_id, "status": "generated"},
                                 {"_id": 0, "id": 1, "qr_code": 1, "seq": 1}).sort("seq", 1).to_list(body.count)
    if len(bags) < body.count:
        raise HTTPException(400, f"Only {len(bags)} unassigned bags left in this batch")
    now = now_iso()
    packets = []
    for i in range(0, len(bags), body.pack_size):
        chunk = bags[i:i + body.pack_size]
        n = await _next_packet_no(tid)
        pk = {"id": new_id(), "tenant_id": tid, "packet_no": f"PK-{n:06d}",
              "holder_kind": body.holder_kind, "holder_id": holder["id"], "holder_name": holder.get("name"),
              "batch_id": body.batch_id, "waste_category": batch.get("waste_category"),
              "colour_code": batch.get("colour_code"), "price_per_bag": float(batch.get("price_per_bag") or 0),
              "bag_ids": [b["id"] for b in chunk], "first_code": chunk[0]["qr_code"], "last_code": chunk[-1]["qr_code"],
              "count": len(chunk), "status": "in_stock", "created_at": now, "created_by": user["id"]}
        res = await db.qr_bags.update_many(
            {"tenant_id": tid, "id": {"$in": pk["bag_ids"]}, "status": "generated"},
            {"$set": {"status": "stocked", "packet_id": pk["id"], "holder_kind": body.holder_kind,
                      "holder_id": holder["id"], "stocked_at": now}})
        if res.modified_count != len(chunk):
            done = [p["id"] for p in packets] + [pk["id"]]
            await db.qr_bags.update_many({"tenant_id": tid, "packet_id": {"$in": done}, "status": "stocked"},
                                         {"$set": {"status": "generated"},
                                          "$unset": {"packet_id": "", "holder_kind": "", "holder_id": "", "stocked_at": ""}})
            await db.qr_packets.delete_many({"tenant_id": tid, "id": {"$in": done}})
            raise HTTPException(409, "Some bags were taken by another assignment — nothing was allocated, please retry")
        await db.qr_packets.insert_one(pk)
        pk.pop("_id", None)
        pk.pop("bag_ids", None)
        packets.append(pk)
    await audit(tid, user["id"], "qr.stock.allocate", holder["id"],
                meta={"kind": body.holder_kind, "batch_id": body.batch_id, "count": body.count,
                      "pack_size": body.pack_size, "packets": len(packets)})
    return {"holder": holder, "packets": packets, "count": body.count}


@router.get("/qr-stock/packets")
async def list_packets(holder_kind: Optional[Kind] = None, holder_id: Optional[str] = None,
                       status: Optional[str] = None, user: dict = Depends(ADMIN)):
    q: dict = {"tenant_id": user["tenant_id"]}
    for k, v in (("holder_kind", holder_kind), ("holder_id", holder_id), ("status", status)):
        if v:
            q[k] = v
    return await db.qr_packets.find(q, {"_id": 0, "bag_ids": 0}).sort("created_at", -1).to_list(2000)


class ReturnIn(BaseModel):
    packet_ids: List[str] = Field(min_length=1, max_length=500)
    reason: str = Field(min_length=2, max_length=300)


@router.post("/qr-stock/packets/return")
async def return_packets(body: ReturnIn, user: dict = Depends(ADMIN)):
    """Take unsold packets back from the holder; their bags go back to free stock."""
    tid = user["tenant_id"]
    ids = list(dict.fromkeys(body.packet_ids))
    pks = await db.qr_packets.find({"tenant_id": tid, "id": {"$in": ids}},
                                   {"_id": 0, "id": 1, "packet_no": 1, "status": 1, "bag_ids": 1,
                                    "holder_name": 1, "count": 1}).to_list(500)
    now = now_iso()
    returned, skipped, bags_back = [], [], 0
    for pk in pks:
        claim = await db.qr_packets.update_one(
            {"id": pk["id"], "tenant_id": tid, "status": "in_stock"},
            {"$set": {"status": "returned", "returned_at": now, "returned_by": user.get("name") or user["id"],
                      "return_reason": body.reason.strip()}})
        if not claim.modified_count:
            skipped.append(f"{pk['packet_no']} ({pk.get('status')})")
            continue
        res = await db.qr_bags.update_many(
            {"tenant_id": tid, "id": {"$in": pk.get("bag_ids") or []}, "packet_id": pk["id"], "status": "stocked"},
            {"$set": {"status": "generated", "returned_from_packet": pk["packet_no"], "returned_at": now},
             "$unset": {"packet_id": "", "holder_kind": "", "holder_id": "", "stocked_at": ""}})
        bags_back += res.modified_count
        returned.append(pk["packet_no"])
    await audit(tid, user["id"], "qr.stock.return", ",".join(returned)[:200],
                meta={"packets": returned, "skipped": skipped, "bags": bags_back, "reason": body.reason})
    return {"returned": returned, "bags_returned": bags_back, "skipped": skipped,
            "not_found": len(ids) - len(pks)}


# ---------------- field staff Store ----------------
@router.get("/staff-app/store/packets")
async def my_packets(staff: dict = Depends(get_current_staff)):
    from qr_billing import batch_gst
    rows = await db.qr_packets.find(
        {"tenant_id": staff["tenant_id"], "holder_kind": "field_staff", "holder_id": staff["id"], "status": "in_stock"},
        {"_id": 0, "bag_ids": 0}).sort("first_code", 1).to_list(1000)
    bmap = {b["id"]: b async for b in db.qr_batches.find(
        {"tenant_id": staff["tenant_id"], "id": {"$in": list({r.get("batch_id") for r in rows})}},
        {"_id": 0, "id": 1, "gst_rate": 1, "gst_inclusive": 1})}
    for r in rows:
        r["gst_rate"], r["gst_inclusive"] = batch_gst(bmap.get(r.get("batch_id")) or {})
    return rows


async def _holder_summary(tid: str, match: dict) -> list:
    rows = await db.qr_packets.aggregate([
        {"$match": {"tenant_id": tid, **match}},
        {"$group": {"_id": {"h": "$holder_id", "s": "$status"}, "holder_name": {"$first": "$holder_name"},
                    "holder_kind": {"$first": "$holder_kind"}, "packets": {"$sum": 1}, "bags": {"$sum": "$count"}}},
    ]).to_list(2000)
    out: dict = {}
    for r in rows:
        h = out.setdefault(r["_id"]["h"], {"holder_id": r["_id"]["h"], "holder_name": r["holder_name"],
                                            "holder_kind": r["holder_kind"], "in_stock_packets": 0,
                                            "in_stock_bags": 0, "sold_packets": 0, "sold_bags": 0,
                                            "returned_packets": 0, "returned_bags": 0})
        key = {"in_stock": "in_stock", "sold": "sold", "returned": "returned"}.get(r["_id"]["s"])
        if key:
            h[f"{key}_packets"] += r["packets"]
            h[f"{key}_bags"] += r["bags"]
    return sorted(out.values(), key=lambda x: x["holder_name"] or "")


@router.get("/staff-app/store/summary")
async def my_store_summary(staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    rows = await _holder_summary(tid, {"holder_kind": "field_staff", "holder_id": staff["id"]})
    recent = await db.delivery_challans.find(
        {"tenant_id": tid, "source": "field_store", "assigned_staff_id": staff["id"]},
        {"_id": 0, "challan_no": 1, "customer_name": 1, "count": 1, "ranges": 1, "total_cost": 1,
         "invoice_no": 1, "created_at": 1}).sort("created_at", -1).limit(10).to_list(10)
    empty = {"in_stock_packets": 0, "in_stock_bags": 0, "sold_packets": 0, "sold_bags": 0,
             "returned_packets": 0, "returned_bags": 0}
    return {**(rows[0] if rows else empty), "recent_sales": recent}


@router.get("/qr-stock/holder-summary")
async def holder_summary(user: dict = Depends(ADMIN)):
    return await _holder_summary(user["tenant_id"], {})


@router.get("/staff-app/store/resolve")
async def resolve_code(code: str, staff: dict = Depends(get_current_staff)):
    """Scanned bag QR → the packet it belongs to (must be in this staff member's stock)."""
    bag = await db.qr_bags.find_one({"tenant_id": staff["tenant_id"], "qr_code": code.strip().upper()},
                                    {"_id": 0, "packet_id": 1, "status": 1})
    pk = bag and bag.get("packet_id") and await db.qr_packets.find_one(
        {"id": bag["packet_id"], "tenant_id": staff["tenant_id"]}, {"_id": 0, "bag_ids": 0})
    if not pk or pk.get("holder_id") != staff["id"] or pk.get("status") != "in_stock":
        raise HTTPException(404, "This bag is not part of a packet in your stock")
    return pk


class SellIn(BaseModel):
    customer_id: str
    packet_ids: List[str] = Field(min_length=1, max_length=50)


def _payment_link(cost: float, desc: str, inv: dict, cust: dict, challan_no: str) -> Optional[dict]:
    from payment_providers import _rzp_client
    rzp = _rzp_client()
    if rzp is None or cost <= 0:
        return None
    return rzp.payment_link.create({
        "amount": int(round(cost * 100)), "currency": "INR", "accept_partial": False,
        "description": desc[:255], "reference_id": inv["invoice_no"],
        "customer": {"name": cust.get("name") or "", "contact": cust.get("phone") or "", "email": cust.get("email") or ""},
        "notify": {"sms": bool(cust.get("phone")), "email": bool(cust.get("email"))},
        "notes": {"invoice_id": inv["id"], "challan_no": challan_no, "kind": "qr_store_sale"},
    })


@router.post("/staff-app/store/sell")
async def sell(body: SellIn, staff: dict = Depends(get_current_staff)):
    tid = staff["tenant_id"]
    cust = await db.customers.find_one({"id": body.customer_id, "tenant_id": tid},
                                       {"_id": 0, "id": 1, "name": 1, "phone": 1, "email": 1, "address": 1,
                                        "customer_code": 1, "lsgd_id": 1})
    if not cust:
        raise HTTPException(404, "Customer not found")
    pks = await db.qr_packets.find({"tenant_id": tid, "id": {"$in": body.packet_ids}, "holder_id": staff["id"],
                                    "status": "in_stock"}, {"_id": 0}).to_list(len(body.packet_ids))
    if len(pks) != len(set(body.packet_ids)):
        raise HTTPException(400, "Some packets are no longer in your stock — refresh and try again")
    pks.sort(key=lambda p: p["first_code"])
    now = now_iso()
    bag_ids = [b for p in pks for b in p["bag_ids"]]
    count = len(bag_ids)
    cost = round(sum(p["count"] * p["price_per_bag"] for p in pks), 2)
    ranges = ", ".join(f"{p['first_code']}→{p['last_code']}" for p in pks)
    claimed = []
    for p in pks:
        r = await db.qr_packets.update_one({"tenant_id": tid, "id": p["id"], "status": "in_stock"},
                                           {"$set": {"status": "sold", "sold_at": now, "customer_id": cust["id"],
                                                     "customer_name": cust.get("name")}})
        if not r.modified_count:
            if claimed:
                await db.qr_packets.update_many({"id": {"$in": claimed}}, {"$set": {"status": "in_stock"},
                                                                         "$unset": {"sold_at": "", "customer_id": "", "customer_name": ""}})
            raise HTTPException(409, "Some packets were sold in parallel — please refresh")
        claimed.append(p["id"])
    await db.qr_bags.update_many({"tenant_id": tid, "id": {"$in": bag_ids}},
                                 {"$set": {"status": "delivered", "customer_id": cust["id"], "assigned_at": now,
                                           "assigned_by": staff["id"], "delivered_at": now}})
    challan_no = await _next_challan_no(tid)
    challan = {"id": new_id(), "tenant_id": tid, "challan_no": challan_no, "customer_id": cust["id"],
               "customer_name": cust.get("name"), "customer_phone": cust.get("phone"),
               "customer_address": cust.get("address"), "bag_ids": bag_ids,
               "first_code": pks[0]["first_code"], "last_code": pks[-1]["last_code"], "ranges": ranges,
               "packet_ids": [p["id"] for p in pks], "packet_count": len(pks), "count": count,
               "waste_category": pks[0].get("waste_category"), "colour_code": pks[0].get("colour_code"),
               "price_per_bag": pks[0]["price_per_bag"], "total_cost": cost, "delivery_date": now[:10],
               "assigned_staff_id": staff["id"], "status": "delivered", "delivered_at": now,
               "delivery_pin": _new_delivery_pin(), "pin_wrong_attempts": 0, "source": "field_store",
               "created_at": now, "created_by": staff["id"]}
    await db.delivery_challans.insert_one(challan)
    from qr_billing import next_qrg_no, batch_gst, gst_split, bill_item
    bmap = {b["id"]: b async for b in db.qr_batches.find(
        {"tenant_id": tid, "id": {"$in": list({p.get("batch_id") for p in pks})}}, {"_id": 0})}
    items, taxable, gst_amt, cost = [], 0.0, 0.0, 0.0
    for p in pks:
        b = bmap.get(p.get("batch_id")) or {"waste_category": p.get("waste_category"),
                                             "colour_code": p.get("colour_code"), "price_per_bag": p["price_per_bag"]}
        b = {**b, "price_per_bag": p["price_per_bag"]}
        sp = gst_split(p["price_per_bag"], p["count"], *batch_gst(b))
        items.append(bill_item(b, f"{p['first_code']} → {p['last_code']}", p["count"], sp, challan_no))
        taxable += sp["taxable"]; gst_amt += sp["gst_amount"]; cost += sp["total"]
    taxable, gst_amt, cost = round(taxable, 2), round(gst_amt, 2), round(cost, 2)
    await db.delivery_challans.update_one({"id": challan["id"]}, {"$set": {
        "total_cost": cost, "taxable_value": taxable, "gst_amount": gst_amt}})
    inv = {"id": new_id(), "tenant_id": tid, "invoice_no": await next_qrg_no(tid),
           "customer_id": cust["id"], "customer": {k: cust.get(k) for k in ("id", "name", "phone", "email", "address",
                                                                              "customer_code", "lsgd_id")},
           "items": items, "subtotal": taxable, "gst_rate": items[0]["gst_rate"], "gst_amount": gst_amt,
           "gst_breakdown": [{"label": it["label"], "base": it["taxable_value"], "gst_percent": it["gst_rate"],
                              "mode": "inclusive" if it["price_includes_gst"] else "exclusive",
                              "gst": it["gst_amount"]} for it in items if it["gst_rate"]],
           "total": cost, "balance_due": cost, "price_includes_gst": items[0]["price_includes_gst"],
           "bill_kind": "qr_bag", "number_series": "QRG", "delivery_date": now[:10],
           "date": now[:10], "due_date": now[:10], "status": "issued", "payment_status": "unpaid",
           "source": "qr_store_sale", "challan_id": challan["id"], "challan_no": challan_no,
           "bag_ids": bag_ids, "field_staff_id": staff["id"], "field_staff_name": staff.get("name"),
           "created_at": now, "created_by": staff["id"], "created_by_name": staff.get("name")}
    link = f"/me/invoices/{inv['id']}/pay"
    try:
        pl = await asyncio.wait_for(asyncio.to_thread(_payment_link, cost, inv["items"][0]["description"], inv, cust,
                                                      challan_no), timeout=15)
        if pl:
            link = pl.get("short_url") or link
            inv["rzp_payment_link_id"] = pl.get("id")
    except Exception as e:  # noqa: BLE001
        log.warning("store sale payment link failed: %s", e)
    inv["payment_link_url"] = link
    await db.invoices.insert_one(inv)
    await db.delivery_challans.update_one({"id": challan["id"]}, {"$set": {
        "invoice_id": inv["id"], "invoice_no": inv["invoice_no"], "payment_link_url": link}})
    await audit(tid, staff["id"], "qr.store.sell", cust["id"],
                meta={"packets": len(pks), "bags": count, "cost": cost, "challan_no": challan_no})
    return {"challan_id": challan["id"], "challan_no": challan_no, "invoice_id": inv["id"],
            "invoice_no": inv["invoice_no"], "payment_link_url": link, "total": cost, "bags": count,
            "packets": len(pks), "ranges": ranges, "customer_name": cust.get("name")}
