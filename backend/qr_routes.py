"""Module 9: QR Bag & Inventory — full rebuild per Iter 44 spec.

Sub-modules covered by this single file:
  • Generate QR Batch    POST /api/qr-batches
  • Batch List           GET  /api/qr-batches
  • Batch Detail         GET  /api/qr-batches/{batch_id}
  • Customer Assign      POST /api/qr-bags/assign-range
  • Bag Requests         GET/POST /api/bag-requests
  • Customer requests    POST /api/me/bag-requests   (in me_service_requests_routes)
  • Delivery Challan     POST /api/delivery-challans  · GET  /api/delivery-challans
  • Challan PDF          GET  /api/delivery-challans/{id}/pdf
  • Challan WhatsApp     POST /api/delivery-challans/{id}/whatsapp
  • Print Center PDF     GET  /api/qr-batches/{id}/print.pdf?paper=A3|A4|sticker
  • Collection Scan      POST /api/qr-bags/scan-collected
  • Inventory Status     GET  /api/qr-inventory

QR Code format: `RB000001` etc. — sequential, NO hyphens, zero-padded to 6
digits with the prefix `RB`. Each batch defines a custom `start_number`.

Lifecycle states:
  • generated  — batch created, not yet allocated
  • assigned   — allocated to a customer (still with admin)
  • delivered  — handed over to customer (post-challan)
  • collected  — picked up by field staff (deducts customer balance)
  • missing    — assigned/delivered but past expected return window
"""
from __future__ import annotations

import io
import urllib.parse
from typing import Literal, Optional, List

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.responses import StreamingResponse

from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_COORDINATOR,
)

router = APIRouter(tags=["qr"])

LIFECYCLE = ["generated", "assigned", "delivered", "collected", "missing"]
DEFAULT_PREFIX = "RB"
QR_PAD = 6


def _qr_code(prefix: str, seq: int) -> str:
    """`('BMW', 123)` → `BMW000123` — per-spec format, no hyphens."""
    return f"{prefix}{seq:0{QR_PAD}d}"


def _seq_from_code(code: str, prefix: str = DEFAULT_PREFIX) -> int:
    """Strip prefix + leading zeros to recover the integer sequence."""
    body = code[len(prefix):] if code.startswith(prefix) else code
    return int(body.lstrip("0") or "0")


# Bag colour rules — Central Pollution Control Board colour coding.
# BMW → Yellow (anatomical, soiled), Red (contaminated recyclables),
#        Blue (glass/metal), White (sharps).
# General → Black (mixed/dry), Grey (recyclable dry).
BMW_COLOURS = ["yellow", "blue", "red", "white"]
GENERAL_COLOURS = ["black", "grey"]
WASTE_CATEGORY_ALIASES = {
    "bmw": "BMW", "biomedical": "BMW", "biomedical waste": "BMW",
    "general": "GENERAL", "general waste": "GENERAL", "msw": "GENERAL",
}


def _canonical_waste_category(v: str) -> str:
    key = (v or "").strip().lower()
    return WASTE_CATEGORY_ALIASES.get(key, v.upper().strip() if v else "")


def _allowed_colours(cat: str) -> List[str]:
    if cat == "BMW":
        return BMW_COLOURS
    if cat == "GENERAL":
        return GENERAL_COLOURS
    return []


# ---------- Pydantic ----------
class QrBatchIn(BaseModel):
    waste_category: str
    colour_code: Optional[str] = None
    prefix: str = Field(default=DEFAULT_PREFIX, min_length=1, max_length=8)
    start_number: int = Field(ge=1, le=999_999)
    count: int = Field(ge=1, le=10_000)
    price_per_bag: float = Field(ge=0)
    batch_label: Optional[str] = None
    stock_only: bool = False
    gst_rate: Literal[0, 5, 12, 18] = 18
    gst_inclusive: bool = True
    cost_per_bag: float = Field(default=0, ge=0)


class AssignRangeIn(BaseModel):
    customer_id: str
    batch_id: str
    start_number: int = Field(ge=1)
    count: int = Field(ge=1)
    # Iter 58 — when the admin assigns bags to fulfil an existing
    # bag_request, this back-links the two so the request auto-flips
    # to `fulfilled` and the customer sees a QR range in their app.
    source_bag_request_id: Optional[str] = None


class BagRequestIn(BaseModel):
    waste_category: str
    quantity: int = Field(ge=1, le=500)
    notes: Optional[str] = None


class BagRequestActionIn(BaseModel):
    action: str  # approve | reject
    note: Optional[str] = None


class DeliveryChallanIn(BaseModel):
    customer_id: str
    bag_ids: List[str] = Field(default_factory=list)
    delivery_date: str  # YYYY-MM-DD
    assigned_staff_id: Optional[str] = None
    notes: Optional[str] = None


class ChallanWhatsAppIn(BaseModel):
    mode: str = "manual"  # manual | api
    message: Optional[str] = None


class ScanCollectIn(BaseModel):
    qr_code: str
    weight_kg: Optional[float] = None
    staff_id: Optional[str] = None


class ChallanUpdateIn(BaseModel):
    """Patch a challan's logistics fields (staff + date + notes)."""
    delivery_date: Optional[str] = None
    assigned_staff_id: Optional[str] = None
    notes: Optional[str] = None


def _clean_prefix(p: str) -> str:
    """Uppercase, strip non-alphanumeric. Falls back to DEFAULT_PREFIX if empty."""
    out = "".join(ch for ch in (p or "").upper() if ch.isalnum())
    return out or DEFAULT_PREFIX


# ---------- Helpers ----------
async def _next_challan_no(tid: str) -> str:
    res = await db.counters.find_one_and_update(
        {"id": "delivery_challan_no", "tenant_id": tid},
        {"$inc": {"value": 1}},
        upsert=True, return_document=True,
        projection={"_id": 0, "value": 1},
    )
    n = (res or {}).get("value") or 1
    return f"DC-{n:06d}"


async def _next_bag_request_no(tid: str) -> str:
    """Iter 67 — public request number for customer bag requests, in the
    same style as SR-###### and DC-######."""
    res = await db.counters.find_one_and_update(
        {"id": "bag_request_no", "tenant_id": tid},
        {"$inc": {"value": 1}},
        upsert=True, return_document=True,
        projection={"_id": 0, "value": 1},
    )
    n = (res or {}).get("value") or 1
    return f"BR-{n:06d}"


def _new_delivery_pin() -> str:
    """Iter 67 — 6-digit numeric delivery PIN. Uses `secrets` for
    unpredictability. Leading zero preserved via zero-pad string."""
    import secrets
    return f"{secrets.randbelow(1_000_000):06d}"


# ---------- 1. GENERATE QR BATCH ----------
@router.post("/qr-batches")
async def create_qr_batch(body: QrBatchIn, user: dict = Depends(require_roles(
        ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    """Create a new QR batch with sequential `<prefix>######` codes from
    `start_number`. Hard-fails if any of the new codes collide with an
    existing one in the tenant."""
    tid = user["tenant_id"]
    # Iter 56 — canonicalise category to BMW/GENERAL and enforce the
    # colour-code palette per CPCB waste-segregation rules.
    category = _canonical_waste_category(body.waste_category)
    if category not in ("BMW", "GENERAL"):
        raise HTTPException(400, "waste_category must be 'BMW' or 'GENERAL'")
    allowed = _allowed_colours(category)
    colour = (body.colour_code or "").strip().lower()
    if colour not in allowed:
        raise HTTPException(
            400, f"colour_code for {category} must be one of {allowed}",
        )
    prefix = _clean_prefix(body.prefix)
    end_number = body.start_number + body.count - 1
    codes = [_qr_code(prefix, n) for n in range(body.start_number, end_number + 1)]
    clash = await db.qr_bags.find_one(
        {"tenant_id": tid, "qr_code": {"$in": codes}}, {"_id": 0, "qr_code": 1},
    )
    if clash:
        raise HTTPException(400, f"QR code {clash['qr_code']} already exists. "
                                 f"Pick a different start_number or prefix.")
    batch_id = new_id()
    batch = {
        "id": batch_id, "tenant_id": tid,
        "label": body.batch_label or f"Batch {batch_id[:6].upper()}",
        "waste_category": category,
        "colour_code": colour,
        "prefix": prefix,
        "start_number": body.start_number,
        "end_number": end_number,
        "count": body.count,
        "price_per_bag": float(body.price_per_bag),
        "first_code": codes[0], "last_code": codes[-1],
        "stock_only": body.stock_only,
        "gst_rate": float(body.gst_rate), "gst_inclusive": body.gst_inclusive,
        "cost_per_bag": float(body.cost_per_bag),
        "created_at": now_iso(), "created_by": user["id"],
    }
    await db.qr_batches.insert_one(batch)
    batch.pop("_id", None)
    if body.cost_per_bag > 0:
        from qr_billing import sync_batch_expense
        await sync_batch_expense(tid, batch, user)
    docs = [{
        "id": new_id(), "tenant_id": tid,
        "qr_code": code,
        "seq": _seq_from_code(code, prefix),
        "batch_id": batch_id,
        "prefix": prefix,
        "waste_category": category,
        "colour_code": colour,
        "price_per_bag": float(body.price_per_bag),
        "status": "generated",
        "customer_id": None,
        "created_at": now_iso(),
    } for code in codes]
    await db.qr_bags.insert_many(docs)
    await audit(tid, user["id"], "qr.batch.create", batch_id,
                meta={"count": body.count, "category": category,
                       "colour": colour, "prefix": prefix})
    return {"id": batch_id, "label": batch["label"], "prefix": prefix,
            "colour_code": colour, "waste_category": category,
            "first_code": codes[0], "last_code": codes[-1],
            "count": body.count}


@router.get("/qr")
async def list_qr_bags(status: Optional[str] = None,
                         customer_id: Optional[str] = None,
                         batch_id: Optional[str] = None,
                         limit: int = 200,
                         user: dict = Depends(get_current_user)):
    """List QR bags filtered by status / customer / batch — used by the
    Challan picker and tracking screens."""
    tid = user["tenant_id"]
    q: dict = {"tenant_id": tid}
    if status:
        q["status"] = status
    if customer_id:
        q["customer_id"] = customer_id
    if batch_id:
        q["batch_id"] = batch_id
    return await db.qr_bags.find(q, {"_id": 0}).sort("seq", 1).to_list(min(limit, 5000))


@router.get("/qr-batches")
async def list_batches(user: dict = Depends(get_current_user)):
    """List batches with status counts via aggregation."""
    tid = user["tenant_id"]
    batches = await db.qr_batches.find(
        {"tenant_id": tid}, {"_id": 0},
    ).sort("created_at", -1).to_list(500)
    if not batches:
        return []
    pipeline = [
        {"$match": {"tenant_id": tid}},
        {"$group": {"_id": {"batch_id": "$batch_id", "status": "$status"},
                    "count": {"$sum": 1}}},
    ]
    rows = await db.qr_bags.aggregate(pipeline).to_list(5000)
    by_batch: dict = {}
    for r in rows:
        gid = r.get("_id") or {}
        # Defensive: some legacy qr_bags may be missing batch_id / status.
        # `$group` produces the key as null when the source field is absent,
        # but older seed data occasionally omits the key entirely.
        b = gid.get("batch_id") if isinstance(gid, dict) else None
        s = gid.get("status") if isinstance(gid, dict) else None
        if not b or not s:
            continue
        by_batch.setdefault(b, {})[s] = r["count"]
    for b in batches:
        b["status_counts"] = by_batch.get(b["id"], {})
        b["available"] = b["status_counts"].get("generated", 0)
        # Find next free seq inside this batch (lowest `generated` bag).
        nxt = await db.qr_bags.find_one(
            {"tenant_id": tid, "batch_id": b["id"], "status": "generated"},
            {"_id": 0, "seq": 1, "qr_code": 1},
            sort=[("seq", 1)],
        )
        b["next_available_start"] = (nxt or {}).get("seq")
        b["next_available_code"] = (nxt or {}).get("qr_code")
    return batches


@router.get("/qr-batches/{batch_id}")
async def batch_detail(batch_id: str, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    b = await db.qr_batches.find_one({"id": batch_id, "tenant_id": tid}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Batch not found")
    bags = await db.qr_bags.find(
        {"batch_id": batch_id, "tenant_id": tid},
        {"_id": 0},
    ).sort("seq", 1).to_list(15000)
    return {"batch": b, "bags": bags}


# ---------- 1b. BULK DELETE (Iter 209) ----------
# Superadmin-only. Only batches whose bags are ALL still in `generated`
# state are eligible — anything already assigned / delivered / collected
# is protected because deleting it would strand the customer's balance
# and the field-staff scan history.
class BatchBulkDeleteIn(BaseModel):
    batch_ids: List[str] = Field(min_length=1, max_length=200)


@router.post("/qr-batches/bulk-delete")
async def bulk_delete_batches(
    body: BatchBulkDeleteIn,
    user: dict = Depends(require_roles(ROLE_SUPERADMIN)),
):
    """Delete one or more non-active QR batches (superadmin only).

    A batch is "non-active" iff every bag in it is still in the
    `generated` lifecycle state — i.e. no bag has ever been assigned,
    delivered, collected or gone missing. This guarantees no customer
    balance, no challan and no scan history reference the batch when we
    drop it.

    Returns per-batch outcome so the UI can show which ones were
    protected (`skipped`) vs actually dropped (`deleted`).
    """
    tid = user["tenant_id"]
    ids = list({(bid or "").strip() for bid in body.batch_ids if bid})
    if not ids:
        raise HTTPException(400, "batch_ids is required")

    batches = await db.qr_batches.find(
        {"tenant_id": tid, "id": {"$in": ids}}, {"_id": 0},
    ).to_list(len(ids) + 1)
    by_id = {b["id"]: b for b in batches}

    deleted: list[dict] = []
    skipped: list[dict] = []
    for bid in ids:
        b = by_id.get(bid)
        if not b:
            skipped.append({"batch_id": bid, "reason": "not_found"})
            continue
        # Count non-`generated` bags. Any hit → batch is "active".
        active = await db.qr_bags.count_documents({
            "tenant_id": tid, "batch_id": bid,
            "status": {"$ne": "generated"},
        })
        if active > 0:
            skipped.append({"batch_id": bid, "label": b.get("label"),
                             "reason": "active_bags",
                             "active_count": active})
            continue
        # Safe to delete — drop the bags first, then the batch header.
        await db.qr_bags.delete_many({"tenant_id": tid, "batch_id": bid})
        await db.qr_batches.delete_one({"tenant_id": tid, "id": bid})
        from qr_billing import sync_batch_expense
        await sync_batch_expense(tid, {"id": bid, "cost_per_bag": 0}, user)
        deleted.append({"batch_id": bid, "label": b.get("label"),
                         "count": b.get("count")})

    await audit(tid, user["id"], "qr.batches.bulk_delete", None, meta={
        "requested": len(ids),
        "deleted": len(deleted),
        "skipped": len(skipped),
    })
    return {"deleted": deleted, "skipped": skipped,
            "deleted_count": len(deleted), "skipped_count": len(skipped)}


# ---------- 2. CUSTOMER ASSIGN (RANGE) ----------
@router.post("/qr-bags/assign-range")
async def assign_range(body: AssignRangeIn, user: dict = Depends(require_roles(
        ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE))):
    """Assign a contiguous range of `count` QR codes from `batch_id` starting at
    `start_number` to a customer. Codes must currently be in the `generated`
    state. Returns assigned bag ids + total cost."""
    tid = user["tenant_id"]
    batch = await db.qr_batches.find_one({"id": body.batch_id, "tenant_id": tid}, {"_id": 0})
    if not batch:
        raise HTTPException(404, "Batch not found")
    if batch.get("stock_only"):
        raise HTTPException(400, "This batch is reserved for retailer / partner / field staff stock. "
                                 "Use Assign Stock; customers get these bags through a stock sale.")
    cust = await db.customers.find_one(
        {"id": body.customer_id, "tenant_id": tid},
        {"_id": 0, "name": 1, "phone": 1, "id": 1, "address": 1,
          "email": 1, "customer_code": 1, "lsgd_id": 1},
    )
    if not cust:
        raise HTTPException(404, "Customer not found")
    end_num = body.start_number + body.count - 1
    if (body.start_number < batch["start_number"]
            or end_num > batch["end_number"]):
        raise HTTPException(400, f"Range must lie within "
                                 f"{batch['start_number']}-{batch['end_number']}")
    prefix = batch.get("prefix") or DEFAULT_PREFIX
    codes = [_qr_code(prefix, n) for n in range(body.start_number, end_num + 1)]
    bags = await db.qr_bags.find(
        {"tenant_id": tid, "qr_code": {"$in": codes}}, {"_id": 0},
    ).to_list(len(codes))
    not_avail = [b for b in bags if b["status"] != "generated"]
    if not_avail:
        raise HTTPException(400,
            f"{len(not_avail)} bag(s) in this range are not available "
            f"(first: {not_avail[0]['qr_code']} → {not_avail[0]['status']}).")
    bag_ids = [b["id"] for b in bags]
    now = now_iso()
    await db.qr_bags.update_many(
        {"id": {"$in": bag_ids}, "tenant_id": tid},
        {"$set": {"status": "assigned", "customer_id": body.customer_id,
                   "assigned_at": now, "assigned_by": user["id"]}},
    )
    cost = round(body.count * float(batch.get("price_per_bag") or 0), 2)
    bags.sort(key=lambda b: b["seq"])

    # ---- Auto-generate a delivery challan for this assignment ----
    challan_no = await _next_challan_no(tid)
    # Iter 67 — inherit the delivery PIN from the source bag request
    # (customer created it). Fallback: mint a fresh PIN.
    delivery_pin = None
    if body.source_bag_request_id:
        src = await db.bag_requests.find_one(
            {"id": body.source_bag_request_id, "tenant_id": tid},
            {"_id": 0, "delivery_pin": 1},
        )
        delivery_pin = (src or {}).get("delivery_pin")
    if not delivery_pin:
        delivery_pin = _new_delivery_pin()
    draft = {
        "id": new_id(), "tenant_id": tid,
        "challan_no": challan_no,
        "customer_id": body.customer_id,
        "customer_name": cust.get("name"),
        "customer_phone": cust.get("phone"),
        "customer_address": cust.get("address"),
        "bag_ids": bag_ids,
        "first_code": bags[0]["qr_code"],
        "last_code": bags[-1]["qr_code"],
        "count": body.count,
        "waste_category": batch.get("waste_category"),
        "colour_code": batch.get("colour_code"),
        "price_per_bag": float(batch.get("price_per_bag") or 0),
        "total_cost": cost,
        "delivery_date": None,
        "assigned_staff_id": None,
        "notes": None,
        # Iter 67 — flow: assigned → out_for_delivery → delivered
        "status": "assigned",
        "delivery_pin": delivery_pin,
        "pin_wrong_attempts": 0,
        "auto_generated": True,
        "created_at": now,
        "created_by": user["id"],
    }
    await db.delivery_challans.insert_one(draft)
    draft.pop("_id", None)

    # ── Iter 56 — auto-create a due-on-delivery invoice + payment link ──
    # Every assign-range now spawns a customer-facing invoice for the
    # bag cost. The invoice is `issued`+`unpaid`, `due_on_delivery=True`
    # (the due_date is set later, when the challan flips to `delivered`).
    # A Razorpay payment_link is created when the tenant has keys wired;
    # otherwise we store an internal short-URL that resolves via the
    # existing customer /me invoice-pay flow.
    from qr_billing import next_qrg_no, batch_gst, gst_split, bill_item, bill_totals
    invoice_no = await next_qrg_no(tid)
    _rate, _inc = batch_gst(batch)
    split = gst_split(float(batch.get("price_per_bag") or 0), body.count, _rate, _inc)
    cost = split["total"]
    line_desc = (
        f"QR-coded bag delivery · {batch.get('waste_category')} · "
        f"{(batch.get('colour_code') or '').upper()} · "
        f"{codes[0]} → {codes[-1]}"
    )
    invoice = {
        "id": new_id(), "tenant_id": tid, "invoice_no": invoice_no,
        "customer_id": body.customer_id,
        "customer": {
            "id": cust["id"], "name": cust.get("name"),
            "phone": cust.get("phone", ""), "email": cust.get("email", ""),
            "address": cust.get("address", ""),
            "customer_code": cust.get("customer_code"),
            "lsgd_id": cust.get("lsgd_id"),
        },
        "items": [bill_item(batch, f"{codes[0]} → {codes[-1]}", body.count, split, challan_no)],
        **bill_totals(split),
        "batch_label": batch.get("label"), "waste_category": batch.get("waste_category"),
        "colour_code": batch.get("colour_code"), "delivery_date": None,
        "date": now[:10], "due_date": None, "due_on_delivery": True,
        "status": "issued", "payment_status": "unpaid",
        "source": "qr_assign_range",
        "challan_id": draft["id"], "challan_no": challan_no,
        "batch_id": body.batch_id,
        "bag_ids": bag_ids, "first_code": codes[0], "last_code": codes[-1],
        "created_at": now, "created_by": user["id"],
    }
    # Optional Razorpay payment_link via existing provider abstraction.
    payment_link_url = f"/me/invoices/{invoice['id']}/pay"
    try:
        from payment_providers import _rzp_client
        rzp = _rzp_client()
        if rzp is not None and cost > 0:
            import asyncio as _aio
            plink = await _aio.wait_for(_aio.to_thread(rzp.payment_link.create, {
                "amount": int(round(cost * 100)), "currency": "INR",
                "accept_partial": False,
                "description": line_desc[:255],
                "reference_id": invoice["invoice_no"],
                "customer": {"name": cust.get("name") or "",
                              "contact": cust.get("phone") or "",
                              "email": cust.get("email") or ""},
                "notify": {"sms": bool(cust.get("phone")),
                            "email": bool(cust.get("email"))},
                "reminder_enable": True,
                "notes": {"invoice_id": invoice["id"],
                           "challan_no": challan_no,
                           "kind": "qr_assign_range"},
            }), timeout=15)
            payment_link_url = plink.get("short_url") or payment_link_url
            invoice["rzp_payment_link_id"] = plink.get("id")
    except Exception as e:  # noqa: BLE001 — never break the assignment
        import logging
        logging.getLogger(__name__).warning("rzp payment_link failed: %s", e)
    invoice["payment_link_url"] = payment_link_url

    await db.invoices.insert_one(invoice)
    await db.delivery_challans.update_one(
        {"id": draft["id"]},
        {"$set": {"invoice_id": invoice["id"],
                   "invoice_no": invoice["invoice_no"],
                   "payment_link_url": payment_link_url,
                   "total_cost": split["total"], "taxable_value": split["taxable"],
                   "gst_rate": split["gst_rate"], "gst_amount": split["gst_amount"],
                   "price_includes_gst": split["gst_inclusive"], "batch_label": batch.get("label")}},
    )

    # Iter 58 — if this assign fulfils an existing customer bag request,
    # close that loop so the customer app shows the fulfilled QR range
    # and the admin queue removes it from pending.
    if body.source_bag_request_id:
        await db.bag_requests.update_one(
            {"id": body.source_bag_request_id, "tenant_id": tid},
            {"$set": {
                "status": "fulfilled",
                "fulfilled_at": now,
                "fulfilled_by": user["id"],
                "assigned_batch_id": body.batch_id,
                "assigned_first_code": codes[0],
                "assigned_last_code": codes[-1],
                "assigned_count": body.count,
                "assigned_invoice_id": invoice["id"],
                "assigned_invoice_no": invoice["invoice_no"],
                "assigned_challan_id": draft["id"],
                "assigned_challan_no": challan_no,
                "assigned_payment_link_url": payment_link_url,
            }},
        )

    await audit(tid, user["id"], "qr.bags.assign-range", body.customer_id,
                meta={"batch_id": body.batch_id, "count": body.count,
                       "start": codes[0], "end": codes[-1], "cost": cost,
                       "challan_no": challan_no,
                       "invoice_no": invoice["invoice_no"]})
    return {"assigned_count": body.count,
            "first_code": codes[0], "last_code": codes[-1],
            "bag_ids": bag_ids, "total_cost": cost,
            "customer_name": cust.get("name"),
            "challan_id": draft["id"],
            "challan_no": challan_no,
            "invoice_id": invoice["id"],
            "invoice_no": invoice["invoice_no"],
            "payment_link_url": payment_link_url}


# ---------- 3. BAG REQUESTS ----------
@router.get("/bag-requests")
async def list_bag_requests(status: Optional[str] = None,
                              user: dict = Depends(get_current_user)):
    """Admin / inventory staff view — all bag requests for the tenant."""
    tid = user["tenant_id"]
    q: dict = {"tenant_id": tid}
    if status:
        q["status"] = status
    q.setdefault("status", {"$nin": ["awaiting_payment", "payment_failed"]})
    rows = await db.bag_requests.find(q, {"_id": 0}).sort("created_at", -1).to_list(500)
    # Enrich with customer name + phone
    cids = list({r["customer_id"] for r in rows if r.get("customer_id")})
    by_cid: dict = {}
    if cids:
        async for c in db.customers.find(
            {"tenant_id": tid, "id": {"$in": cids}},
            {"_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1},
        ):
            by_cid[c["id"]] = c
    for r in rows:
        c = by_cid.get(r.get("customer_id"))
        r["customer_name"] = c.get("name") if c else None
        r["customer_code"] = c.get("customer_code") if c else None
        r["customer_phone"] = c.get("phone") if c else None
    return rows


@router.post("/bag-requests/{rid}/action")
async def act_on_request(rid: str, body: BagRequestActionIn,
                           user: dict = Depends(require_roles(
                               ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE))):
    if body.action not in ("approve", "reject"):
        raise HTTPException(400, "action must be approve|reject")
    tid = user["tenant_id"]
    target = "approved" if body.action == "approve" else "rejected"
    res = await db.bag_requests.update_one(
        {"id": rid, "tenant_id": tid, "status": "pending"},
        {"$set": {"status": target, "actioned_at": now_iso(),
                   "actioned_by": user["id"], "action_note": body.note}},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Pending request not found")
    await audit(tid, user["id"], f"qr.request.{body.action}", rid,
                meta={"note": body.note})
    return {"success": True, "status": target}


# ---------- 4. DELIVERY CHALLAN ----------
@router.post("/delivery-challans")
async def create_challan(body: DeliveryChallanIn,
                           user: dict = Depends(require_roles(
                               ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE))):
    """Generate a delivery challan for a set of assigned bags. Marks the bags
    as `delivered` and stamps `delivered_at`. Separate from invoices/billing."""
    tid = user["tenant_id"]
    if not body.bag_ids:
        raise HTTPException(400, "At least one bag is required")
    bags = await db.qr_bags.find(
        {"tenant_id": tid, "id": {"$in": body.bag_ids},
          "customer_id": body.customer_id, "status": "assigned"},
        {"_id": 0},
    ).to_list(len(body.bag_ids))
    if len(bags) != len(body.bag_ids):
        raise HTTPException(400,
            f"{len(body.bag_ids) - len(bags)} bag(s) are not in 'assigned' "
            "state for this customer.")
    cust = await db.customers.find_one(
        {"id": body.customer_id, "tenant_id": tid}, {"_id": 0},
    )
    if not cust:
        raise HTTPException(404, "Customer not found")
    bags.sort(key=lambda b: b["seq"])
    price = float(bags[0].get("price_per_bag") or 0)
    total_cost = round(price * len(bags), 2)
    challan_no = await _next_challan_no(tid)
    challan = {
        "id": new_id(), "tenant_id": tid,
        "challan_no": challan_no,
        "customer_id": body.customer_id,
        "customer_name": cust.get("name"),
        "customer_phone": cust.get("phone"),
        "customer_address": cust.get("address"),
        "bag_ids": [b["id"] for b in bags],
        "first_code": bags[0]["qr_code"],
        "last_code": bags[-1]["qr_code"],
        "count": len(bags),
        "waste_category": bags[0].get("waste_category"),
        "price_per_bag": price,
        "total_cost": total_cost,
        "delivery_date": body.delivery_date,
        "assigned_staff_id": body.assigned_staff_id,
        "notes": body.notes,
        "status": "delivered",
        "created_at": now_iso(),
        "created_by": user["id"],
    }
    await db.delivery_challans.insert_one(challan)
    challan.pop("_id", None)
    now = now_iso()
    await db.qr_bags.update_many(
        {"id": {"$in": challan["bag_ids"]}, "tenant_id": tid},
        {"$set": {"status": "delivered", "delivered_at": now,
                   "challan_id": challan["id"]}},
    )
    await audit(tid, user["id"], "qr.challan.create", challan_no,
                meta={"customer_id": body.customer_id, "count": len(bags)})
    challan.pop("bag_ids", None)
    return challan


@router.get("/delivery-challans")
async def list_challans(customer_id: Optional[str] = None,
                          user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    q: dict = {"tenant_id": tid}
    if customer_id:
        q["customer_id"] = customer_id
    return await db.delivery_challans.find(
        q, {"_id": 0, "bag_ids": 0},
    ).sort("created_at", -1).to_list(500)


@router.get("/delivery-challans/{cid}/pdf")
async def challan_pdf(cid: str, user: dict = Depends(get_current_user)):
    """Render an A4 delivery challan PDF — modern layout, includes
    company logo, all customer + payment + assignment fields, dual
    signature blocks, and the customer QR-bag acknowledgement clause."""
    import os
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import cm
    from reportlab.lib.colors import HexColor, white, black
    from reportlab.lib.utils import ImageReader

    tid = user["tenant_id"]
    ch = await db.delivery_challans.find_one(
        {"id": cid, "tenant_id": tid}, {"_id": 0},
    )
    if not ch:
        raise HTTPException(404, "Challan not found")
    tenant = await db.tenants.find_one({"id": tid}, {"_id": 0}) or {}

    # Field staff — fetch from field_staff collection (not users!).
    staff_doc = None
    if ch.get("assigned_staff_id"):
        staff_doc = await db.field_staff.find_one(
            {"id": ch["assigned_staff_id"], "tenant_id": tid},
            {"_id": 0, "name": 1, "phone": 1, "staff_code": 1},
        )
    # Assigner name — the office user who created this challan.
    assigner_doc = None
    if ch.get("created_by"):
        assigner_doc = await db.users.find_one(
            {"id": ch["created_by"], "tenant_id": tid},
            {"_id": 0, "name": 1, "email": 1},
        )
    # Linked invoice for payment status / amount to collect
    invoice_doc = None
    if ch.get("invoice_id"):
        invoice_doc = await db.invoices.find_one(
            {"id": ch["invoice_id"], "tenant_id": tid},
            {"_id": 0, "invoice_no": 1, "payment_status": 1, "total": 1,
              "payment_link_url": 1, "due_on_delivery": 1},
        )

    # ── Brand palette ──
    # Iter 60 — header background is now a *tint* of the bag colour
    # (yellow → soft yellow, blue → soft blue, etc.) instead of the
    # brand green. Multi-colour or unknown → soft grey.
    HEADER_TINTS = {
        "yellow": HexColor("#FFF7D6"),
        "blue":   HexColor("#DDE9F6"),
        "red":    HexColor("#F9DAD4"),
        "white":  HexColor("#F5F5F5"),
        "black":  HexColor("#E6E6E6"),  # printable light grey
        "grey":   HexColor("#EDEDED"),
    }
    PRIMARY = HexColor("#2D5A27")      # for accents/section titles
    ACCENT = HexColor("#F5C518")       # BMW yellow
    MUTED = HexColor("#5C5A55")
    LINE = HexColor("#E5E2D9")
    SOFT_BG = HexColor("#F7F6F2")
    OK_GREEN = HexColor("#1B5E20")
    WARN = HexColor("#7A5A11")

    # ── Colour swatch for the bag colour_code ──
    swatch_map = {
        "yellow": HexColor("#F5C518"), "blue": HexColor("#1E5FA0"),
        "red": HexColor("#C0392B"), "white": HexColor("#F4F4F4"),
        "black": HexColor("#1A1A1A"), "grey": HexColor("#7A7A7A"),
    }
    bag_colour = (ch.get("colour_code") or "").lower()
    swatch = swatch_map.get(bag_colour)
    header_bg = HEADER_TINTS.get(bag_colour, HexColor("#EDEDED"))
    # Text on top of the tinted header — dark for readability.
    header_fg = HexColor("#1A2D18")

    def _mask_email(e: Optional[str]) -> str:
        """Redact PII — reveal only the last 4 chars of the local part."""
        if not e or "@" not in e:
            return "—"
        local, _, dom = e.partition("@")
        keep = local[-4:] if len(local) >= 4 else local
        return f"{'*' * max(len(local) - 4, 4)}{keep}@{dom}"

    buf = io.BytesIO()
    W, H = A4
    c = canvas.Canvas(buf, pagesize=A4)

    # ── Top header band (bag-colour tinted) with logo + brand ──
    c.setFillColor(header_bg)
    c.rect(0, H - 2.8 * cm, W, 2.8 * cm, fill=1, stroke=0)
    # Logo — always the dark green Rescigo logo since we now sit on a
    # light tinted background.
    logo_path = "/app/frontend/public/brand/rescigo-logo.png"
    try:
        if os.path.exists(logo_path):
            c.drawImage(ImageReader(logo_path),
                          1.4 * cm, H - 2.35 * cm,
                          width=3.6 * cm, height=1.6 * cm,
                          preserveAspectRatio=True, mask="auto")
        else:
            c.setFillColor(header_fg); c.setFont("Helvetica-Bold", 18)
            c.drawString(1.4 * cm, H - 1.7 * cm, "RESCIGO HEALTH")
    except Exception:
        c.setFillColor(header_fg); c.setFont("Helvetica-Bold", 18)
        c.drawString(1.4 * cm, H - 1.7 * cm, "RESCIGO HEALTH")
    # Right-side title
    c.setFillColor(header_fg)
    c.setFont("Helvetica-Bold", 18)
    c.drawRightString(W - 1.4 * cm, H - 1.55 * cm, "DELIVERY CHALLAN")
    c.setFont("Helvetica", 9)
    c.drawRightString(W - 1.4 * cm, H - 2.15 * cm,
                       tenant.get("name") or "Rescigo Health · Sustainable waste management")

    # ── Challan meta strip ──
    y = H - 3.6 * cm
    c.setFillColor(black)
    c.setFont("Helvetica", 8)
    c.setFillColor(MUTED)
    c.drawString(1.4 * cm, y, "CHALLAN NO")
    c.drawString(6.2 * cm, y, "DATE ISSUED")
    c.drawString(10.9 * cm, y, "DELIVERY DATE")
    c.drawString(15.6 * cm, y, "STATUS")
    c.setFillColor(black); c.setFont("Helvetica-Bold", 11)
    c.drawString(1.4 * cm, y - 0.55 * cm, ch.get("challan_no") or "—")
    created_iso = ch.get("created_at") or ""
    created_dmy = _fmt_dmy(created_iso)
    c.setFont("Helvetica", 10)
    c.drawString(6.2 * cm, y - 0.55 * cm, created_dmy)
    c.drawString(10.9 * cm, y - 0.55 * cm,
                  _fmt_dmy(ch.get("delivery_date") or "") or "—")
    status_txt = (ch.get("status") or "draft").upper()
    status_col = OK_GREEN if ch.get("status") == "delivered" else WARN
    c.setFillColor(status_col); c.setFont("Helvetica-Bold", 10)
    c.drawString(15.6 * cm, y - 0.55 * cm, status_txt)
    c.setFillColor(black)
    y -= 1.4 * cm

    # ── Two-column: Customer  ·  Payment ──
    box_top = y
    box_h = 4.2 * cm
    col_w = (W - 3 * cm) / 2 - 0.2 * cm
    # left box (customer)
    c.setFillColor(SOFT_BG)
    c.roundRect(1.4 * cm, box_top - box_h, col_w, box_h, 4,
                 fill=1, stroke=0)
    c.setFillColor(PRIMARY); c.setFont("Helvetica-Bold", 8)
    c.drawString(1.7 * cm, box_top - 0.5 * cm, "BILL TO / CUSTOMER")
    c.setFillColor(black); c.setFont("Helvetica-Bold", 11)
    c.drawString(1.7 * cm, box_top - 1.1 * cm, ch.get("customer_name") or "—")
    c.setFont("Helvetica", 9); c.setFillColor(MUTED)
    c.drawString(1.7 * cm, box_top - 1.6 * cm,
                  f"Phone: {ch.get('customer_phone') or '—'}")
    # Wrap the address into up to 4 lines
    addr = ch.get("customer_address") or "—"
    addr_lines: List[str] = []
    cur = ""
    for tok in addr.split():
        cand = (cur + " " + tok).strip()
        if len(cand) > 55 and cur:
            addr_lines.append(cur); cur = tok
        else:
            cur = cand
    if cur:
        addr_lines.append(cur)
    for i, ln in enumerate(addr_lines[:4]):
        c.drawString(1.7 * cm, box_top - (2.1 + 0.42 * i) * cm, ln)

    # right box (payment)
    rx = 1.4 * cm + col_w + 0.4 * cm
    c.setFillColor(SOFT_BG)
    c.roundRect(rx, box_top - box_h, col_w, box_h, 4, fill=1, stroke=0)
    c.setFillColor(PRIMARY); c.setFont("Helvetica-Bold", 8)
    c.drawString(rx + 0.3 * cm, box_top - 0.5 * cm, "PAYMENT")
    total = float((invoice_doc or {}).get("total")
                    or ch.get("total_cost") or 0)
    pstatus = ((invoice_doc or {}).get("payment_status") or "unpaid").upper()
    c.setFillColor(black); c.setFont("Helvetica-Bold", 16)
    c.drawString(rx + 0.3 * cm, box_top - 1.35 * cm, f"Rs. {total:,.2f}")
    c.setFont("Helvetica", 8); c.setFillColor(MUTED)
    c.drawString(rx + 0.3 * cm, box_top - 1.75 * cm, "Amount to be collected")
    # Payment status chip
    chip_x = rx + 0.3 * cm; chip_y = box_top - 2.6 * cm
    chip_bg = OK_GREEN if pstatus == "PAID" else WARN
    c.setFillColor(chip_bg)
    c.roundRect(chip_x, chip_y - 0.05 * cm, 2.1 * cm, 0.55 * cm, 3,
                 fill=1, stroke=0)
    c.setFillColor(white); c.setFont("Helvetica-Bold", 8)
    c.drawCentredString(chip_x + 1.05 * cm, chip_y + 0.12 * cm, pstatus)
    if (invoice_doc or {}).get("invoice_no"):
        c.setFillColor(MUTED); c.setFont("Helvetica", 8)
        c.drawString(rx + 0.3 * cm, box_top - 3.4 * cm,
                      f"Invoice: {invoice_doc['invoice_no']}")
    if (invoice_doc or {}).get("due_on_delivery"):
        c.setFillColor(WARN); c.setFont("Helvetica-Oblique", 8)
        c.drawString(rx + 0.3 * cm, box_top - 3.8 * cm,
                      "Due on delivery")
    c.setFillColor(black)

    # ── Bag details table ──
    y = box_top - box_h - 0.8 * cm
    c.setFillColor(PRIMARY); c.setFont("Helvetica-Bold", 8)
    c.drawString(1.4 * cm, y, "BAG DETAILS")
    y -= 0.35 * cm
    c.setStrokeColor(LINE); c.setLineWidth(0.4)
    c.line(1.4 * cm, y, W - 1.4 * cm, y)
    y -= 0.55 * cm

    kvs = [
        ("Waste category",
         (ch.get("waste_category") or "—").upper()),
        ("Colour code",
         (ch.get("colour_code") or "—").upper()),
        ("QR range",
         ch.get("ranges") or f"{ch.get('first_code','—')}   →   {ch.get('last_code','—')}"),
        ("Total bags", str(ch.get("count") or 0)),
        ("Rate per bag", f"Rs. {float(ch.get('price_per_bag') or 0):.2f}"),
    ]
    for label, val in kvs:
        c.setFillColor(MUTED); c.setFont("Helvetica", 8)
        c.drawString(1.4 * cm, y, label.upper())
        c.setFillColor(black); c.setFont("Helvetica-Bold", 10)
        c.drawString(5.6 * cm, y, val)
        # Colour swatch inline with the colour_code row.
        if label == "Colour code" and swatch is not None:
            c.setFillColor(swatch)
            c.circle(9.4 * cm, y + 0.10 * cm, 0.22 * cm, fill=1, stroke=0)
            c.setStrokeColor(HexColor("#00000030"))
            c.circle(9.4 * cm, y + 0.10 * cm, 0.22 * cm, fill=0, stroke=1)
            c.setFillColor(black)
        y -= 0.55 * cm

    # ── Assignment block (two cols: Assigned by / Assigned to) ──
    y -= 0.4 * cm
    c.setFillColor(PRIMARY); c.setFont("Helvetica-Bold", 8)
    c.drawString(1.4 * cm, y, "ASSIGNMENT")
    y -= 0.35 * cm
    c.line(1.4 * cm, y, W - 1.4 * cm, y); y -= 0.55 * cm
    ab_y = y
    c.setFillColor(MUTED); c.setFont("Helvetica", 8)
    c.drawString(1.4 * cm, ab_y, "ASSIGNED BY (OFFICE STAFF)")
    c.drawString(11 * cm, ab_y, "ASSIGNED TO (FIELD STAFF)")
    c.setFillColor(black); c.setFont("Helvetica-Bold", 10)
    c.drawString(1.4 * cm, ab_y - 0.45 * cm,
                  (assigner_doc or {}).get("name") or "—")
    c.drawString(11 * cm, ab_y - 0.45 * cm,
                  (staff_doc or {}).get("name") or "—")
    c.setFillColor(MUTED); c.setFont("Helvetica", 8)
    c.drawString(1.4 * cm, ab_y - 0.85 * cm,
                  _mask_email((assigner_doc or {}).get("email")))
    st_meta = ""
    if staff_doc:
        st_meta = " · ".join(x for x in [staff_doc.get("staff_code"),
                                            staff_doc.get("phone")] if x)
    c.drawString(11 * cm, ab_y - 0.85 * cm, st_meta or "—")
    c.setFillColor(MUTED); c.setFont("Helvetica-Oblique", 8)
    c.drawString(1.4 * cm, ab_y - 1.3 * cm,
                  f"Assigned on: {created_dmy}")
    c.setFillColor(black)
    y = ab_y - 1.75 * cm

    # ── Signature blocks ──
    y -= 0.4 * cm
    c.setFillColor(PRIMARY); c.setFont("Helvetica-Bold", 8)
    c.drawString(1.4 * cm, y, "SIGNATURES")
    y -= 0.35 * cm
    c.line(1.4 * cm, y, W - 1.4 * cm, y); y -= 1.5 * cm
    # Two signature slots side by side
    for x0, label in ((1.4 * cm, "OFFICE STAFF SIGNATURE"),
                        (11 * cm, "FIELD STAFF SIGNATURE (PHONE)")):
        c.setStrokeColor(HexColor("#00000060"))
        c.line(x0, y + 0.05 * cm, x0 + 7.8 * cm, y + 0.05 * cm)
        c.setFillColor(MUTED); c.setFont("Helvetica", 7)
        c.drawString(x0, y - 0.35 * cm, label)
    # Pre-fill hints (name only above line)
    c.setFillColor(HexColor("#00000090"))
    c.setFont("Helvetica-Oblique", 8)
    c.drawString(1.4 * cm, y + 0.25 * cm,
                  (assigner_doc or {}).get("name") or "")
    field_hint = ""
    if staff_doc:
        field_hint = f"{staff_doc.get('name','')}  ·  {staff_doc.get('phone','')}"
    c.drawString(11 * cm, y + 0.25 * cm, field_hint)
    c.setFillColor(black)
    y -= 0.5 * cm

    # ── Customer Acknowledgement paragraph + signature slot ──
    y -= 0.4 * cm
    c.setFillColor(PRIMARY); c.setFont("Helvetica-Bold", 8)
    c.drawString(1.4 * cm, y, "CUSTOMER ACKNOWLEDGEMENT")
    y -= 0.35 * cm
    c.line(1.4 * cm, y, W - 1.4 * cm, y); y -= 0.4 * cm
    ack_lines = [
        "I acknowledge receipt of the above QR-coded waste collection bags in good condition. I understand that",
        "these bags are assigned exclusively to my customer account and remain my responsibility until officially",
        "collected and scanned by an authorized Rescigo Health representative. I agree not to transfer, exchange,",
        "misuse, or tamper with the QR-coded bags. Any loss, damage, unauthorized use, or handover to any indi-",
        "vidual or agency before official collection is solely my responsibility and may result in suspension of ser-",
        "vices or other action in accordance with Rescigo Health's Terms & Conditions. I confirm that I have read,",
        "understood, and accepted the applicable Terms of Service.",
    ]
    c.setFillColor(HexColor("#2A2A2A")); c.setFont("Helvetica", 7.7)
    for ln in ack_lines:
        c.drawString(1.4 * cm, y, ln); y -= 0.32 * cm
    y -= 0.15 * cm

    # Collected by signature line + relationship dropdown text
    c.setFillColor(MUTED); c.setFont("Helvetica", 7)
    c.drawString(1.4 * cm, y, "COLLECTED BY (SIGNATURE) — Customer / Family / Security / Caretaker")
    y -= 0.7 * cm
    c.setStrokeColor(HexColor("#00000060"))
    c.line(1.4 * cm, y, 11 * cm, y)
    c.setFillColor(MUTED); c.setFont("Helvetica", 7)
    c.drawString(1.4 * cm, y - 0.35 * cm, "Signature")
    # Right side: role checkboxes
    role_x = 12 * cm
    c.drawString(role_x, y, "☐ Customer   ☐ Family   ☐ Security   ☐ Caretaker")
    y -= 0.95 * cm

    # Name / Phone / Date row
    c.setStrokeColor(HexColor("#00000060"))
    for x0, label in ((1.4 * cm, "Name"),
                        (8.4 * cm, "Phone number"),
                        (15 * cm, "Date")):
        c.line(x0, y, x0 + 5.4 * cm if label != "Date" else x0 + 4.6 * cm, y)
        c.setFillColor(MUTED); c.setFont("Helvetica", 7)
        c.drawString(x0, y - 0.35 * cm, label)
        c.setFillColor(black)

    # ── Footer band ──
    c.setFillColor(SOFT_BG)
    c.rect(0, 0, W, 1.1 * cm, fill=1, stroke=0)
    c.setFillColor(MUTED); c.setFont("Helvetica", 7)
    c.drawString(1.4 * cm, 0.4 * cm,
                  "This is a system-generated delivery challan. "
                  "For questions contact " + (tenant.get("email") or "support@rescigo.in"))
    c.drawRightString(W - 1.4 * cm, 0.4 * cm,
                       f"Challan {ch.get('challan_no','—')}  ·  Generated {created_dmy}")

    c.showPage()
    c.save()
    buf.seek(0)
    return StreamingResponse(
        buf, media_type="application/pdf",
        headers={"Content-Disposition":
                  f'attachment; filename="{ch["challan_no"]}.pdf"'},
    )


def _fmt_dmy(iso: str) -> str:
    """YYYY-MM-DD[Tetc] → DD-MM-YYYY. Returns '—' on parse failure."""
    if not iso:
        return "—"
    try:
        s = iso[:10]
        y, m, d = s.split("-")
        return f"{d}-{m}-{y}"
    except Exception:
        return iso[:10] or "—"


def _fmt_dmy_hm(iso: str) -> str:
    """YYYY-MM-DDTHH:MM:...  → DD-MM-YYYY HH:MM.  Best-effort — returns
    the raw string on parse failure so operators still see something."""
    if not iso:
        return "—"
    try:
        d = iso[:10]; t = iso[11:16]
        y, mm, dd = d.split("-")
        return f"{dd}-{mm}-{y} {t}"
    except Exception:
        return iso[:16] or "—"


@router.get("/delivery-challans/{cid}/delivery-report")
async def challan_delivery_report(cid: str,
                                    user: dict = Depends(get_current_user)):
    """Iter 71 — full delivery report PDF for a *delivered* challan.
    Includes everything on the challan **plus** the two GPS points
    captured at handover (customer address on file vs the field-staff's
    live coordinates), the drift distance between them, and a Google
    Maps directions URL that operators can share with a courier for
    dispute resolution or reconciliation.
    """
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import cm
    from reportlab.lib.colors import HexColor
    import io, math

    tid = user["tenant_id"]
    ch = await db.delivery_challans.find_one(
        {"id": cid, "tenant_id": tid}, {"_id": 0},
    )
    if not ch:
        raise HTTPException(404, "Challan not found")
    if ch.get("status") != "delivered":
        raise HTTPException(
            400,
            f"Delivery report is only available for delivered challans "
            f"(current status: {ch.get('status')}).",
        )
    tenant = await db.tenants.find_one({"id": tid}, {"_id": 0}) or {}
    conf = ch.get("delivery_confirmation") or {}

    # Staff details
    staff_doc = None
    if ch.get("assigned_staff_id"):
        staff_doc = await db.field_staff.find_one(
            {"id": ch["assigned_staff_id"], "tenant_id": tid},
            {"_id": 0, "name": 1, "phone": 1, "staff_code": 1},
        )
    # Customer coords
    cust_doc = None
    if ch.get("customer_id"):
        cust_doc = await db.customers.find_one(
            {"id": ch["customer_id"], "tenant_id": tid},
            {"_id": 0, "name": 1, "phone": 1, "address": 1, "landmark": 1,
              "latitude": 1, "longitude": 1, "customer_code": 1, "email": 1},
        )

    cust_lat = (cust_doc or {}).get("latitude")
    cust_lng = (cust_doc or {}).get("longitude")
    del_lat = conf.get("latitude")
    del_lng = conf.get("longitude")

    # Haversine drift (m) — small helper, no external dep.
    drift_m = None
    if all(v is not None for v in (cust_lat, cust_lng, del_lat, del_lng)):
        try:
            R = 6_371_000.0
            phi1 = math.radians(float(cust_lat))
            phi2 = math.radians(float(del_lat))
            dphi = math.radians(float(del_lat) - float(cust_lat))
            dlam = math.radians(float(del_lng) - float(cust_lng))
            a = (math.sin(dphi / 2) ** 2
                  + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2)
            drift_m = int(2 * R * math.asin(math.sqrt(a)))
        except (TypeError, ValueError):
            drift_m = None

    # Directions URL — customer → delivery point (falls back to plain
    # place URL if only one side has coords).
    directions_url = None
    place_url_cust = None
    place_url_del = None
    if cust_lat and cust_lng and del_lat and del_lng:
        directions_url = (
            "https://www.google.com/maps/dir/?api=1"
            f"&origin={cust_lat},{cust_lng}&destination={del_lat},{del_lng}"
            "&travelmode=driving"
        )
    if cust_lat and cust_lng:
        place_url_cust = f"https://www.google.com/maps?q={cust_lat},{cust_lng}"
    if del_lat and del_lng:
        place_url_del = f"https://www.google.com/maps?q={del_lat},{del_lng}"

    # ---- PDF layout ----
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    W, H = A4
    PRIMARY = HexColor("#2D5A27")
    OK_GREEN = HexColor("#1B5E20")
    MUTED = HexColor("#5C5A55")
    LINE = HexColor("#E5E2D9")
    SOFT = HexColor("#F7F6F2")
    BLUE = HexColor("#0D47A1")

    y = H - 1.6 * cm
    # Header
    c.setFillColor(PRIMARY)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(1.6 * cm, y, "Delivery Report")
    c.setFont("Helvetica", 9)
    c.setFillColor(MUTED)
    c.drawRightString(W - 1.6 * cm, y + 4,
                       f"Challan {ch.get('challan_no', '—')}")
    y -= 0.55 * cm
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 9)
    c.drawString(1.6 * cm, y,
                  f"{tenant.get('name', 'Rescigo')} · Chain-of-Custody Handover Record")
    y -= 0.35 * cm
    c.setStrokeColor(LINE); c.setLineWidth(0.6)
    c.line(1.6 * cm, y, W - 1.6 * cm, y)
    y -= 0.55 * cm

    def row(label, value, y_pos, label_w=4.5 * cm):
        c.setFillColor(MUTED); c.setFont("Helvetica", 8.5)
        c.drawString(1.6 * cm, y_pos, label.upper())
        c.setFillColor(HexColor("#1A1A1A")); c.setFont("Helvetica", 10)
        c.drawString(1.6 * cm + label_w, y_pos, str(value or "—"))
        return y_pos - 0.5 * cm

    def section(title, y_pos, tint=SOFT, colour=PRIMARY):
        c.setFillColor(tint)
        c.rect(1.6 * cm, y_pos - 0.05 * cm, W - 3.2 * cm, 0.55 * cm, fill=1, stroke=0)
        c.setFillColor(colour); c.setFont("Helvetica-Bold", 10)
        c.drawString(1.8 * cm, y_pos + 0.12 * cm, title)
        return y_pos - 0.75 * cm

    # ── 1. Challan block ──
    y = section("Challan Details", y)
    y = row("Challan no.", ch.get("challan_no"), y)
    y = row("Waste category", ch.get("waste_category"), y)
    y = row("Colour code", (ch.get("colour_code") or "—").upper(), y)
    y = row("Bag range", f"{ch.get('first_code','—')} → {ch.get('last_code','—')}", y)
    y = row("Bag count", ch.get("count"), y)
    y = row("Total value", f"₹{float(ch.get('total_cost') or 0):.2f}", y)

    y -= 0.15 * cm
    # ── 2. Customer block ──
    y = section("Customer", y)
    y = row("Name", (cust_doc or {}).get("name") or ch.get("customer_name"), y)
    y = row("Customer code", (cust_doc or {}).get("customer_code"), y)
    y = row("Phone", (cust_doc or {}).get("phone") or ch.get("customer_phone"), y)
    if (cust_doc or {}).get("address") or ch.get("customer_address"):
        addr = (cust_doc or {}).get("address") or ch.get("customer_address")
        y = row("Address", addr[:80] + ("…" if len(addr or "") > 80 else ""), y)
    if (cust_doc or {}).get("landmark"):
        y = row("Landmark", cust_doc["landmark"], y)

    y -= 0.15 * cm
    # ── 3. Delivered by ──
    y = section("Delivered By", y, colour=OK_GREEN)
    y = row("Field staff", (staff_doc or {}).get("name"), y)
    y = row("Staff code", (staff_doc or {}).get("staff_code"), y)
    y = row("Staff phone", (staff_doc or {}).get("phone"), y)
    y = row("Delivered at", _fmt_dmy_hm(ch.get("delivered_at")), y)

    y -= 0.15 * cm
    # ── 4. Handover ──
    y = section("Handover", y)
    y = row("Signed by (name)", conf.get("signed_by_name"), y)
    y = row("Relation", conf.get("signed_by_relation"), y)
    y = row("Signer phone", conf.get("signed_by_phone"), y)
    y = row("Delivery PIN", "verified ✓" if ch.get("pin_verified_at") else "—", y)
    if conf.get("notes"):
        y = row("Notes", conf["notes"][:90], y)

    y -= 0.15 * cm
    # ── 5. GPS trail ──
    y = section("GPS Trail", y, colour=BLUE)
    y = row("Customer location",
              f"{cust_lat}, {cust_lng}" if cust_lat and cust_lng else "not on file", y)
    y = row("Delivery location",
              f"{del_lat}, {del_lng}" if del_lat and del_lng else "not captured", y)
    y = row("Drift", f"{drift_m} m from address on file" if drift_m is not None
              else "n/a", y)
    if conf.get("accuracy"):
        y = row("GPS accuracy", f"±{conf['accuracy']} m", y)

    # Links block — draw as blue-underline hyperlinks
    if directions_url or place_url_cust or place_url_del:
        y -= 0.15 * cm
        y = section("Map Links", y, colour=BLUE)
        c.setFont("Helvetica", 9); c.setFillColor(BLUE)
        for lbl, url in [
            ("Directions (customer → delivery)", directions_url),
            ("Customer pin", place_url_cust),
            ("Delivery pin", place_url_del),
        ]:
            if not url:
                continue
            c.setFillColor(MUTED)
            c.drawString(1.6 * cm, y, lbl.upper())
            c.setFillColor(BLUE)
            # Break URLs at word boundaries; keep single line for short-ish
            c.drawString(1.6 * cm + 5.5 * cm, y, url[:70] + ("…" if len(url) > 70 else ""))
            c.linkURL(url, (1.6 * cm + 5.5 * cm, y - 0.12 * cm,
                             W - 1.6 * cm, y + 0.32 * cm), relative=0)
            y -= 0.5 * cm

    # Footer
    c.setFillColor(MUTED); c.setFont("Helvetica", 7.5)
    c.drawString(1.6 * cm, 0.9 * cm,
                  "System-generated delivery report. Chain-of-custody per CPCB BMW Rules 2016 & Solid Waste Management Rules 2016.")
    c.drawRightString(W - 1.6 * cm, 0.9 * cm,
                       f"Generated {_fmt_dmy_hm(now_iso())}")

    c.showPage(); c.save()
    buf.seek(0)
    return StreamingResponse(
        buf, media_type="application/pdf",
        headers={"Content-Disposition":
                  f'inline; filename="{ch["challan_no"]}-delivery-report.pdf"'},
    )


@router.patch("/delivery-challans/{cid}")
async def update_challan(cid: str, body: ChallanUpdateIn,
                          user: dict = Depends(require_roles(
                              ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE))):
    """Patch staff / delivery_date / notes on a challan. When BOTH staff and
    date are present, transitions a `draft` challan to `delivered` and stamps
    the underlying bags as delivered too."""
    tid = user["tenant_id"]
    ch = await db.delivery_challans.find_one(
        {"id": cid, "tenant_id": tid}, {"_id": 0},
    )
    if not ch:
        raise HTTPException(404, "Challan not found")
    update = {k: v for k, v in body.model_dump(exclude_unset=True).items()
                if v is not None}
    if not update:
        return ch
    will_have_date = update.get("delivery_date") or ch.get("delivery_date")
    will_have_staff = update.get("assigned_staff_id") or ch.get("assigned_staff_id")
    # Iter 67 — new flow: `assigned` (bags in challan, awaiting staff)
    # → `out_for_delivery` (staff + date assigned)
    # → `delivered` (field-staff completes handover with PIN).
    # Legacy `draft` docs get pulled onto the new path too.
    transition = (
        ch.get("status") in ("draft", "assigned")
        and will_have_date and will_have_staff
    )
    if transition:
        update["status"] = "out_for_delivery"
        update["assigned_at"] = now_iso()
    await db.delivery_challans.update_one(
        {"id": cid, "tenant_id": tid}, {"$set": update},
    )
    if transition and ch.get("bag_ids"):
        # Mark the underlying bags as ready-for-delivery. They only flip
        # to `delivered` when the field staff marks the challan as
        # delivered.
        await db.qr_bags.update_many(
            {"id": {"$in": ch["bag_ids"]}, "tenant_id": tid,
              "status": {"$in": ["assigned", "generated"]}},
            {"$set": {"challan_id": cid,
                        "delivery_assigned_at": update["assigned_at"]}},
        )
    await audit(tid, user["id"], "qr.challan.update", ch["challan_no"],
                meta=update)
    refreshed = await db.delivery_challans.find_one(
        {"id": cid, "tenant_id": tid}, {"_id": 0, "bag_ids": 0},
    )
    return refreshed


class ChallanBulkAssignIn(BaseModel):
    challan_ids: List[str] = Field(min_length=1, max_length=200)
    assignee_kind: Literal["field_staff", "delivery_partner"]
    assignee_id: str
    delivery_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


@router.post("/delivery-challans/bulk-assign")
async def bulk_assign_challans(body: ChallanBulkAssignIn, user: dict = Depends(require_roles(
        ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE))):
    """Assign many challans to one field staff or delivery partner with a delivery date."""
    tid = user["tenant_id"]
    from qr_stock_routes import _holders
    kind = "field_staff" if body.assignee_kind == "field_staff" else "delivery"
    who = next((h for h in await _holders(tid, kind) if h["id"] == body.assignee_id), None)
    if not who:
        raise HTTPException(404, "Assignee not found")
    chs = await db.delivery_challans.find(
        {"tenant_id": tid, "id": {"$in": body.challan_ids}},
        {"_id": 0, "id": 1, "challan_no": 1, "status": 1, "bag_ids": 1}).to_list(200)
    now = now_iso()
    done, skipped = [], []
    for ch in chs:
        if ch.get("status") in ("delivered", "cancelled", "rejected"):
            skipped.append(ch["challan_no"])
            continue
        upd = {"delivery_date": body.delivery_date, "assigned_at": now,
               "assignee_kind": body.assignee_kind, "assignee_name": who.get("name")}
        if body.assignee_kind == "field_staff":
            upd |= {"assigned_staff_id": who["id"], "delivery_partner_id": None}
        else:
            upd |= {"delivery_partner_id": who["id"], "assigned_staff_id": None}
        if ch.get("status") in ("draft", "assigned", "out_for_delivery", None):
            upd["status"] = "out_for_delivery"
        await db.delivery_challans.update_one({"id": ch["id"], "tenant_id": tid}, {"$set": upd})
        if ch.get("bag_ids"):
            await db.qr_bags.update_many(
                {"id": {"$in": ch["bag_ids"]}, "tenant_id": tid, "status": {"$in": ["assigned", "generated"]}},
                {"$set": {"challan_id": ch["id"], "delivery_assigned_at": now}})
        done.append(ch["challan_no"])
    await audit(tid, user["id"], "qr.challan.bulk_assign", who.get("name") or who["id"],
                meta={"kind": body.assignee_kind, "challans": done, "skipped": skipped})
    return {"assigned": len(done), "skipped_delivered": skipped,
            "not_found": len(body.challan_ids) - len(chs), "assignee_name": who.get("name")}


class ChallanManualDeliverIn(BaseModel):
    challan_ids: List[str] = Field(min_length=1, max_length=200)
    delivery_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    delivered_by_kind: Literal["field_staff", "delivery_partner"]
    delivered_by_id: str
    note: str = Field(min_length=3, max_length=300)


@router.post("/delivery-challans/bulk-mark-delivered")
async def bulk_mark_delivered(body: ChallanManualDeliverIn, user: dict = Depends(require_roles(
        ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE))):
    """Office override for challans delivered without the app (no PIN)."""
    tid = user["tenant_id"]
    from qr_stock_routes import _holders
    kind = "field_staff" if body.delivered_by_kind == "field_staff" else "delivery"
    who = next((h for h in await _holders(tid, kind) if h["id"] == body.delivered_by_id), None)
    if not who:
        raise HTTPException(404, "Delivered-by person not found")
    chs = await db.delivery_challans.find(
        {"tenant_id": tid, "id": {"$in": list(dict.fromkeys(body.challan_ids))}},
        {"_id": 0, "id": 1, "challan_no": 1, "status": 1, "bag_ids": 1, "invoice_id": 1}).to_list(200)
    now = now_iso()
    done, skipped = [], []
    manual = {"by_user_id": user["id"], "by_user_name": user.get("name") or user.get("email"),
              "delivered_by_kind": body.delivered_by_kind, "delivered_by_id": who["id"],
              "delivered_by_name": who.get("name"), "delivery_date": body.delivery_date,
              "note": body.note.strip(), "at": now}
    for ch in chs:
        res = await db.delivery_challans.update_one(
            {"id": ch["id"], "tenant_id": tid, "status": {"$nin": ["delivered", "cancelled", "rejected"]}},
            {"$set": {"status": "delivered", "delivered_at": now, "delivered_by": who["id"],
                      "delivery_date": body.delivery_date, "manual_delivery": manual,
                      "delivery_confirmation": {"manual": True, "notes": body.note.strip()}},
             "$push": {"history": {"event": "manual_delivered", **manual}}})
        if not res.modified_count:
            skipped.append(f"{ch['challan_no']} ({ch.get('status')})")
            continue
        if ch.get("bag_ids"):
            await db.qr_bags.update_many(
                {"id": {"$in": ch["bag_ids"]}, "tenant_id": tid, "status": {"$in": ["assigned", "generated"]}},
                {"$set": {"status": "delivered", "delivered_at": now, "challan_id": ch["id"]}})
        if ch.get("invoice_id"):
            await db.invoices.update_one({"id": ch["invoice_id"], "tenant_id": tid}, {"$set": {
                "due_date": body.delivery_date, "due_delivered_at": now, "delivery_date": body.delivery_date}})
        done.append(ch["challan_no"])
    await audit(tid, user["id"], "qr.challan.manual_deliver", ",".join(done)[:200],
                meta={**manual, "challans": done, "skipped": skipped})
    return {"delivered": done, "skipped": skipped}


class QrSettingsIn(BaseModel):
    require_prepaid_bag_request: bool


async def qr_settings(tid: str) -> dict:
    d = await db.qr_settings.find_one({"tenant_id": tid}, {"_id": 0}) or {}
    return {"require_prepaid_bag_request": d.get("require_prepaid_bag_request", True)}


@router.get("/qr-settings")
async def get_qr_settings(user: dict = Depends(get_current_user)):
    return await qr_settings(user["tenant_id"])


@router.put("/qr-settings")
async def put_qr_settings(body: QrSettingsIn, user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    await db.qr_settings.update_one({"tenant_id": user["tenant_id"]}, {"$set": {
        **body.model_dump(), "updated_at": now_iso(), "updated_by": user["id"]}}, upsert=True)
    await audit(user["tenant_id"], user["id"], "qr.settings", "update", meta=body.model_dump())
    return await qr_settings(user["tenant_id"])


class BatchFinanceIn(BaseModel):
    gst_rate: Literal[0, 5, 12, 18]
    gst_inclusive: bool
    cost_per_bag: float = Field(ge=0, le=100000)


@router.patch("/qr-batches/{batch_id}/finance")
async def set_batch_finance(batch_id: str, body: BatchFinanceIn, user: dict = Depends(require_roles(
        ROLE_SUPERADMIN, ROLE_ADMIN))):
    """Edit GST % / inclusive and purchase cost; cost syncs one Expenses entry."""
    tid = user["tenant_id"]
    b = await db.qr_batches.find_one_and_update(
        {"id": batch_id, "tenant_id": tid},
        {"$set": {"gst_rate": float(body.gst_rate), "gst_inclusive": body.gst_inclusive,
                  "cost_per_bag": float(body.cost_per_bag), "finance_updated_at": now_iso()}},
        projection={"_id": 0}, return_document=True)
    if not b:
        raise HTTPException(404, "Batch not found")
    from qr_billing import sync_batch_expense
    await sync_batch_expense(tid, b, user)
    await audit(tid, user["id"], "qr.batch.finance", batch_id, meta=body.model_dump())
    return b


class BatchChannelIn(BaseModel):
    stock_only: bool


@router.patch("/qr-batches/{batch_id}/channel")
async def set_batch_channel(batch_id: str, body: BatchChannelIn, user: dict = Depends(require_roles(
        ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    tid = user["tenant_id"]
    r = await db.qr_batches.update_one({"id": batch_id, "tenant_id": tid}, {"$set": {"stock_only": body.stock_only}})
    if not r.matched_count:
        raise HTTPException(404, "Batch not found")
    await audit(tid, user["id"], "qr.batch.channel", batch_id, meta={"stock_only": body.stock_only})
    return {"id": batch_id, "stock_only": body.stock_only}


class ChallanDeliverIn(BaseModel):
    """Payload for the `Mark Delivered` action."""
    signed_by_name: Optional[str] = None
    signed_by_phone: Optional[str] = None
    signed_by_relation: Optional[str] = None  # customer|family|security|caretaker
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    notes: Optional[str] = None
    # Iter 67 — required 6-digit delivery PIN (customer-facing).
    # Field-staff enters it in the "Start delivery" flow; admin-side
    # deliver requests (office overriding) can leave it None if the
    # challan has no PIN persisted (legacy docs).
    delivery_pin: Optional[str] = None


@router.post("/delivery-challans/{cid}/deliver")
async def deliver_challan(cid: str, body: ChallanDeliverIn,
                            user: dict = Depends(get_current_user)):
    """Iter 67 — field-staff / office confirmation that bags were
    physically handed over to the customer. Requires the 6-digit
    delivery PIN (shared with the customer at request time) unless
    the challan is a legacy doc without a PIN. Flips
    `out_for_delivery` (or legacy `assigned`) → `delivered`, stamps
    bags as delivered, and sets the linked invoice's `due_date`
    (due-on-delivery model)."""
    tid = user["tenant_id"]
    ch = await db.delivery_challans.find_one(
        {"id": cid, "tenant_id": tid}, {"_id": 0},
    )
    if not ch:
        raise HTTPException(404, "Challan not found")
    if ch.get("status") == "delivered":
        return {"success": True, "already": True}
    if ch.get("status") not in ("assigned", "out_for_delivery"):
        raise HTTPException(
            400,
            f"Challan must be `out_for_delivery` to mark delivered "
            f"(current: {ch.get('status')})",
        )
    # PIN gate — enforced when the challan carries a PIN.
    expected_pin = (ch.get("delivery_pin") or "").strip()
    supplied_pin = (body.delivery_pin or "").strip()
    if expected_pin:
        if not supplied_pin:
            raise HTTPException(400, "Delivery PIN is required to complete this delivery.")
        if supplied_pin != expected_pin:
            await db.delivery_challans.update_one(
                {"id": cid, "tenant_id": tid},
                {"$inc": {"pin_wrong_attempts": 1}},
            )
            attempts = (ch.get("pin_wrong_attempts") or 0) + 1
            raise HTTPException(
                403,
                f"Incorrect delivery PIN. Attempt {attempts}. Ask the "
                f"customer to share their PIN, or contact office to "
                f"regenerate it.",
            )
    now = now_iso()
    delivery_meta = {k: v for k, v in body.model_dump(exclude_unset=True).items()
                       if v is not None and k != "delivery_pin"}
    await db.delivery_challans.update_one(
        {"id": cid, "tenant_id": tid},
        {"$set": {"status": "delivered",
                    "delivered_at": now,
                    "delivered_by": user["id"],
                    "delivery_confirmation": delivery_meta,
                    "pin_verified_at": now if expected_pin else None}},
    )
    if ch.get("bag_ids"):
        await db.qr_bags.update_many(
            {"id": {"$in": ch["bag_ids"]}, "tenant_id": tid,
              "status": {"$in": ["assigned", "generated"]}},
            {"$set": {"status": "delivered", "delivered_at": now,
                        "challan_id": cid}},
        )
    if ch.get("invoice_id"):
        await db.invoices.update_one(
            {"id": ch["invoice_id"], "tenant_id": tid},
            {"$set": {"due_date": ch.get("delivery_date") or now[:10],
                        "due_delivered_at": now, "delivery_date": now[:10]}},
        )
    await audit(tid, user["id"], "qr.challan.deliver", ch["challan_no"],
                meta=delivery_meta)
    return {"success": True, "status": "delivered", "delivered_at": now}


class ChallanRegeneratePinOut(BaseModel):
    """Response for the PIN regeneration endpoint."""
    delivery_pin: str
    regenerated_at: str


@router.post("/delivery-challans/{cid}/regenerate-pin", response_model=ChallanRegeneratePinOut)
async def regenerate_challan_pin(cid: str,
                                    user: dict = Depends(require_roles(
                                        ROLE_SUPERADMIN, ROLE_ADMIN,
                                        ROLE_MANAGER, ROLE_OFFICE))):
    """Iter 67 — office override to mint a fresh 6-digit PIN when the
    customer has lost / forgotten theirs. Resets the wrong-attempt
    counter and cascades the new PIN to the source bag_request so the
    customer app shows the same value."""
    tid = user["tenant_id"]
    ch = await db.delivery_challans.find_one(
        {"id": cid, "tenant_id": tid},
        {"_id": 0, "id": 1, "challan_no": 1, "status": 1,
          "customer_id": 1, "waste_category": 1, "colour_code": 1},
    )
    if not ch:
        raise HTTPException(404, "Challan not found")
    if ch.get("status") == "delivered":
        raise HTTPException(400, "Challan already delivered — PIN not needed.")
    new_pin = _new_delivery_pin()
    now = now_iso()
    await db.delivery_challans.update_one(
        {"id": cid, "tenant_id": tid},
        {"$set": {"delivery_pin": new_pin,
                    "delivery_pin_regenerated_at": now,
                    "pin_wrong_attempts": 0}},
    )
    # Cascade to the source bag_request so the customer /me app shows
    # the new PIN too. Match by challan_no since that's the durable link.
    await db.bag_requests.update_one(
        {"tenant_id": tid, "assigned_challan_id": ch["id"]},
        {"$set": {"delivery_pin": new_pin,
                    "delivery_pin_generated_at": now}},
    )
    await audit(tid, user["id"], "qr.challan.regenerate_pin",
                ch["challan_no"], meta={"regenerated_at": now})
    return ChallanRegeneratePinOut(delivery_pin=new_pin, regenerated_at=now)


@router.post("/delivery-challans/{cid}/whatsapp")
async def challan_whatsapp(cid: str, body: ChallanWhatsAppIn,
                             user: dict = Depends(require_roles(
                                 ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    """Build the spec-template WhatsApp message and return wa.me URL."""
    tid = user["tenant_id"]
    ch = await db.delivery_challans.find_one(
        {"id": cid, "tenant_id": tid}, {"_id": 0},
    )
    if not ch:
        raise HTTPException(404, "Challan not found")
    phone = (ch.get("customer_phone") or "").lstrip("+").strip()
    if not phone:
        raise HTTPException(400, "Customer has no phone number")
    tenant = await db.tenants.find_one({"id": tid}, {"_id": 0}) or {}
    brand = ((tenant or {}).get("name") or "Rescigo Health").strip()
    msg = body.message or (
        f"Dear Customer,\n\n"
        f"Your biohazard bag distribution has been initiated.\n\n"
        f"Assigned Bags:\n{ch['count']} bags\n"
        f"QR Range:\n{ch['first_code']} to {ch['last_code']}\n\n"
        f"Delivery will begin shortly.\n\n"
        f"– {brand}"
    )
    url = f"https://wa.me/{phone}?text={urllib.parse.quote(msg)}"
    await db.delivery_challans.update_one(
        {"id": cid, "tenant_id": tid},
        {"$set": {"whatsapp_last_sent_at": now_iso(),
                   "whatsapp_last_mode": body.mode},
         "$inc": {"whatsapp_count": 1}},
    )
    await audit(tid, user["id"], f"qr.challan.whatsapp.{body.mode}",
                ch["challan_no"], meta={"phone": phone})
    return {"sent": True, "mode": body.mode, "url": url, "message": msg, "phone": phone}


# ---------- 5. PRINT CENTER ----------
@router.get("/qr-batches/{batch_id}/print.pdf")
async def print_batch_pdf(batch_id: str,
                            paper: str = "A4",
                            user: dict = Depends(get_current_user)):
    """Render a printable PDF of the batch's QR codes.

    paper:
      • A3       → 6 cols × 9 rows = 54 codes/page
      • A4       → 4 cols × 6 rows = 24 codes/page (default)
      • sticker  → 4 cols × 5 rows on a Letter sheet, larger codes
    """
    import qrcode
    from PIL import Image  # noqa: F401  (qrcode hard-imports it)
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A3, A4, LETTER
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    tid = user["tenant_id"]
    b = await db.qr_batches.find_one({"id": batch_id, "tenant_id": tid}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Batch not found")
    bags = await db.qr_bags.find(
        {"batch_id": batch_id, "tenant_id": tid},
        {"_id": 0, "qr_code": 1, "seq": 1},
    ).sort("seq", 1).to_list(15000)
    if not bags:
        raise HTTPException(400, "No QR codes in this batch")

    paper_l = paper.lower()
    if paper_l == "a3":
        size, cols, rows, cell = A3, 6, 9, 32 * mm
    elif paper_l == "sticker":
        size, cols, rows, cell = LETTER, 4, 5, 38 * mm
    else:
        size, cols, rows, cell = A4, 4, 6, 30 * mm
    page_w, page_h = size
    margin_x = (page_w - cols * cell) / 2
    margin_y_top = 16 * mm

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=size)
    per_page = cols * rows
    for page_idx in range(0, len(bags), per_page):
        page_bags = bags[page_idx: page_idx + per_page]
        c.setFillColor(colors.HexColor("#5C5A55"))
        c.setFont("Helvetica", 9)
        c.drawString(margin_x, page_h - 10 * mm,
                       f"{b['label']} · {b.get('waste_category', '')} · "
                       f"{b['first_code']}–{b['last_code']}")
        c.drawRightString(page_w - margin_x, page_h - 10 * mm,
                            f"Page {page_idx // per_page + 1} of "
                            f"{(len(bags) + per_page - 1) // per_page}")
        for i, bag in enumerate(page_bags):
            r, col = divmod(i, cols)
            x = margin_x + col * cell
            y = page_h - margin_y_top - (r + 1) * cell
            qr = qrcode.QRCode(box_size=10, border=1)
            qr.add_data(bag["qr_code"])
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white")
            png = io.BytesIO()
            img.save(png, format="PNG")
            png.seek(0)
            qr_size = cell - 6 * mm
            c.drawImage(ImageReader(png), x + 3 * mm, y + 6 * mm,
                          width=qr_size, height=qr_size, preserveAspectRatio=True)
            c.setFillColor(colors.black)
            c.setFont("Helvetica-Bold", 8)
            c.drawCentredString(x + cell / 2, y + 2 * mm, bag["qr_code"])
        c.showPage()
    c.save()
    buf.seek(0)
    fname = f"{b['label'].replace(' ', '_')}_{paper_l}.pdf"
    return StreamingResponse(
        buf, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


# ---------- 6. COLLECTION SCAN ----------
@router.post("/qr-bags/scan-collected")
async def scan_collected(body: ScanCollectIn,
                           user: dict = Depends(require_roles(
                               ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
                               ROLE_COORDINATOR, ROLE_OFFICE))):
    """Field staff scan endpoint — marks a delivered bag as `collected` and
    deducts from customer balance (computed implicitly via status filter)."""
    tid = user["tenant_id"]
    bag = await db.qr_bags.find_one(
        {"qr_code": body.qr_code, "tenant_id": tid}, {"_id": 0},
    )
    if not bag:
        raise HTTPException(404, "QR not found")
    if bag["status"] not in ("delivered", "assigned"):
        raise HTTPException(400, f"Cannot collect a bag in '{bag['status']}' state")
    update = {"status": "collected", "collected_at": now_iso(),
                "collected_by": body.staff_id or user["id"]}
    if body.weight_kg is not None:
        update["collected_weight_kg"] = body.weight_kg
    await db.qr_bags.update_one({"id": bag["id"], "tenant_id": tid}, {"$set": update})
    await audit(tid, user["id"], "qr.scan.collected", body.qr_code,
                meta={"weight_kg": body.weight_kg})
    return {"success": True, "qr_code": body.qr_code, "new_status": "collected"}


# ---------- 7. INVENTORY STATUS ----------
@router.get("/qr-inventory")
async def inventory(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    pipeline = [
        {"$match": {"tenant_id": tid}},
        {"$group": {"_id": "$status", "count": {"$sum": 1}}},
    ]
    rows = await db.qr_bags.aggregate(pipeline).to_list(20)
    by_status = {s: 0 for s in LIFECYCLE}
    for r in rows:
        by_status[r["_id"]] = r["count"]
    by_status["available"] = by_status.pop("generated")
    total = sum(by_status.values())
    return {"total": total, "by_status": by_status}


# ---------- 8. CUSTOMER BAG SUMMARY ----------
@router.get("/customers/{cid}/bag-summary")
async def customer_bag_summary(cid: str, user: dict = Depends(get_current_user)):
    """Per-customer bag stats for the Customer Profile overview card."""
    tid = user["tenant_id"]
    pipeline = [
        {"$match": {"tenant_id": tid, "customer_id": cid}},
        {"$group": {"_id": "$status", "count": {"$sum": 1}}},
    ]
    rows = await db.qr_bags.aggregate(pipeline).to_list(20)
    by_status = {s: 0 for s in LIFECYCLE}
    for r in rows:
        by_status[r["_id"]] = r["count"]
    assigned_now = by_status.get("assigned", 0) + by_status.get("delivered", 0)
    pending = await db.bag_requests.count_documents(
        {"tenant_id": tid, "customer_id": cid, "status": "pending"},
    )
    history = await db.delivery_challans.find(
        {"tenant_id": tid, "customer_id": cid},
        {"_id": 0, "challan_no": 1, "first_code": 1, "last_code": 1,
          "count": 1, "delivery_date": 1, "created_at": 1, "created_by": 1,
          "status": 1, "id": 1},
    ).sort("created_at", -1).to_list(500)
    return {
        "total_assigned": assigned_now + by_status.get("collected", 0),
        "current_balance": assigned_now,
        "total_collected": by_status.get("collected", 0),
        "pending_requests": pending,
        "by_status": by_status,
        "history": history,
    }


# ── Iter 66 — QR Bag & Inventory Audit Report ─────────────────────
@router.get("/qr-audit-report")
async def qr_audit_report(user: dict = Depends(get_current_user),
                            date_from: Optional[str] = None,
                            date_to: Optional[str] = None):
    """Tenant-wide QR bag audit report as structured JSON.

    Powers the Audit tab in QR Bag & Inventory + the PDF export.
    Aggregates batch counts, bag lifecycle, custody events, delivery /
    collection stats, financial exposure, and top-5 outstanding
    customers.
    """
    tid = user["tenant_id"]
    q_bag: dict = {"tenant_id": tid}
    if date_from:
        q_bag["created_at"] = {"$gte": f"{date_from}T00:00:00+00:00"}
    if date_to:
        q_bag.setdefault("created_at", {})["$lte"] = f"{date_to}T23:59:59+00:00"

    # Batch stats
    batch_rows = await db.qr_batches.aggregate([
        {"$match": {"tenant_id": tid}},
        {"$group": {"_id": {"cat": "$waste_category",
                              "colour": "$colour_code"},
                     "count": {"$sum": 1},
                     "cost": {"$sum": {"$multiply": [
                         "$total_bags", "$price_per_bag"]}},
                     "bags": {"$sum": "$total_bags"}}},
    ]).to_list(200)
    by_category: dict = {}
    for r in batch_rows:
        cat = (r["_id"].get("cat") or "UNKNOWN")
        entry = by_category.setdefault(cat, {"batches": 0, "bags": 0,
                                                "value": 0.0,
                                                "by_colour": {}})
        entry["batches"] += r["count"]
        entry["bags"] += r.get("bags") or 0
        entry["value"] += float(r.get("cost") or 0)
        c = (r["_id"].get("colour") or "unspecified")
        entry["by_colour"][c] = entry["by_colour"].get(c, 0) + (r.get("bags") or 0)

    # Bag lifecycle
    bag_rows = await db.qr_bags.aggregate([
        {"$match": {"tenant_id": tid}},
        {"$group": {"_id": "$status", "count": {"$sum": 1}}},
    ]).to_list(20)
    lifecycle = {r["_id"] or "unknown": r["count"] for r in bag_rows}

    # Custody events
    total_events = await db.qr_chain_of_custody.count_documents({"tenant_id": tid})
    manual_events = await db.qr_chain_of_custody.count_documents(
        {"tenant_id": tid, "manual": True})

    # Challan / delivery stats
    challans_by_status = {}
    async for r in db.delivery_challans.aggregate([
        {"$match": {"tenant_id": tid}},
        {"$group": {"_id": "$status", "count": {"$sum": 1},
                     "cost": {"$sum": "$total_cost"}}},
    ]):
        challans_by_status[r["_id"] or "unknown"] = {
            "count": r["count"], "value": float(r.get("cost") or 0)}

    # Financial exposure (bag-related invoices only)
    inv_rows = await db.invoices.aggregate([
        {"$match": {"tenant_id": tid, "source": "qr_assign_range"}},
        {"$group": {"_id": "$payment_status",
                     "count": {"$sum": 1},
                     "amount": {"$sum": "$total"}}},
    ]).to_list(20)
    finance = {r["_id"] or "unknown": {"count": r["count"],
                                          "amount": float(r["amount"])}
                 for r in inv_rows}

    # Top-5 customers with the most outstanding bags
    outstanding = await db.qr_bags.aggregate([
        {"$match": {"tenant_id": tid,
                     "status": {"$in": ["assigned", "delivered"]}}},
        {"$group": {"_id": "$customer_id", "n": {"$sum": 1}}},
        {"$sort": {"n": -1}}, {"$limit": 5},
    ]).to_list(5)
    top_hold = []
    for r in outstanding:
        if not r["_id"]:
            continue
        c = await db.customers.find_one({"id": r["_id"], "tenant_id": tid},
                                          {"_id": 0, "name": 1, "phone": 1,
                                            "customer_code": 1})
        if c:
            top_hold.append({"customer_id": r["_id"], **c, "bags_held": r["n"]})

    now = now_iso()
    return {
        "tenant_id": tid,
        "generated_at": now,
        "date_from": date_from, "date_to": date_to,
        "by_category": by_category,
        "bag_lifecycle": lifecycle,
        "custody": {"total_events": total_events,
                     "manual_events": manual_events,
                     "manual_pct": round(
                         (manual_events / total_events * 100) if total_events else 0, 2)},
        "challans_by_status": challans_by_status,
        "finance": finance,
        "top_holders": top_hold,
    }


@router.get("/qr-audit-report/pdf")
async def qr_audit_report_pdf(user: dict = Depends(get_current_user),
                                date_from: Optional[str] = None,
                                date_to: Optional[str] = None):
    """PDF export of the QR audit report — landscape A4, modern layout."""
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import cm
    from reportlab.lib.colors import HexColor, white, black
    import os as _os
    from reportlab.lib.utils import ImageReader

    data = await qr_audit_report(user=user, date_from=date_from,
                                    date_to=date_to)
    tenant = await db.tenants.find_one({"id": user["tenant_id"]},
                                          {"_id": 0}) or {}

    PRIMARY = HexColor("#2D5A27")
    MUTED = HexColor("#5C5A55")
    LINE = HexColor("#E5E2D9")
    SOFT = HexColor("#F7F6F2")

    buf = io.BytesIO()
    W, H = landscape(A4)
    c = canvas.Canvas(buf, pagesize=landscape(A4))
    logo = "/app/frontend/public/brand/rescigo-logo.png"

    # Header
    c.setFillColor(SOFT); c.rect(0, H - 2.4 * cm, W, 2.4 * cm, fill=1, stroke=0)
    if _os.path.exists(logo):
        c.drawImage(ImageReader(logo), 1.2 * cm, H - 2.0 * cm,
                     width=3.2 * cm, height=1.4 * cm,
                     preserveAspectRatio=True, mask="auto")
    c.setFillColor(PRIMARY); c.setFont("Helvetica-Bold", 18)
    c.drawRightString(W - 1.2 * cm, H - 1.35 * cm, "QR BAG & INVENTORY · AUDIT REPORT")
    c.setFont("Helvetica", 9); c.setFillColor(MUTED)
    c.drawRightString(W - 1.2 * cm, H - 1.85 * cm,
                       tenant.get("name") or "Rescigo Health")
    scope = "All time"
    if date_from or date_to:
        scope = f"{date_from or '…'}  →  {date_to or '…'}"
    c.setFont("Helvetica", 8)
    c.drawString(1.2 * cm, H - 2.2 * cm,
                  f"Generated: {_fmt_dmy(data['generated_at'])}  ·  Scope: {scope}")

    # Layout — 3 columns of stat blocks
    y = H - 3.4 * cm
    col_w = (W - 3.6 * cm) / 3

    def _card(x0, y0, title, rows):
        c.setFillColor(SOFT)
        c.roundRect(x0, y0 - 5.0 * cm, col_w, 5.0 * cm, 4, fill=1, stroke=0)
        c.setFillColor(PRIMARY); c.setFont("Helvetica-Bold", 8)
        c.drawString(x0 + 0.3 * cm, y0 - 0.5 * cm, title.upper())
        c.setFillColor(black); c.setFont("Helvetica", 9)
        yy = y0 - 1.15 * cm
        for k, v in rows[:10]:
            c.setFillColor(MUTED); c.setFont("Helvetica", 8)
            c.drawString(x0 + 0.3 * cm, yy, str(k)[:32])
            c.setFillColor(black); c.setFont("Helvetica-Bold", 9)
            c.drawRightString(x0 + col_w - 0.3 * cm, yy, str(v))
            yy -= 0.42 * cm

    # Card 1 — bag lifecycle
    life = data.get("bag_lifecycle") or {}
    _card(1.2 * cm, y, "Bag lifecycle",
           [(s.upper(), n) for s, n in life.items()])
    # Card 2 — challans by status
    challans = data.get("challans_by_status") or {}
    _card(1.2 * cm + col_w + 0.6 * cm, y, "Challans by status",
           [(s.upper(), f"{d['count']}  ·  Rs. {d['value']:,.0f}")
            for s, d in challans.items()])
    # Card 3 — finance
    fin = data.get("finance") or {}
    _card(1.2 * cm + 2 * (col_w + 0.6 * cm), y, "Finance (bag invoices)",
           [(s.upper(), f"{d['count']}  ·  Rs. {d['amount']:,.0f}")
            for s, d in fin.items()])

    # Second row — by-category matrix
    y2 = y - 5.8 * cm
    c.setFillColor(PRIMARY); c.setFont("Helvetica-Bold", 8)
    c.drawString(1.2 * cm, y2, "STOCK BY WASTE CATEGORY  ·  COLOUR CODING (CPCB)")
    y2 -= 0.35 * cm
    c.setStrokeColor(LINE); c.line(1.2 * cm, y2, W - 1.2 * cm, y2)
    y2 -= 0.55 * cm
    by_cat = data.get("by_category") or {}
    for cat, info in by_cat.items():
        c.setFillColor(black); c.setFont("Helvetica-Bold", 10)
        c.drawString(1.2 * cm, y2, cat)
        c.setFont("Helvetica", 8); c.setFillColor(MUTED)
        c.drawString(4 * cm, y2,
                      f"{info['batches']} batches · {info['bags']} bags · Rs. {info['value']:,.0f}")
        # Colour breakdown
        colours = info.get("by_colour") or {}
        xx = 14 * cm
        for col, n in list(colours.items())[:6]:
            c.setFillColor(_colour_hex(col))
            c.circle(xx, y2 + 0.1 * cm, 0.2 * cm, fill=1, stroke=0)
            c.setFillColor(black); c.setFont("Helvetica", 8)
            c.drawString(xx + 0.35 * cm, y2, f"{col} · {n}")
            xx += 3.2 * cm
        y2 -= 0.55 * cm

    # Custody KPI + top holders
    y3 = y2 - 0.8 * cm
    c.setFillColor(PRIMARY); c.setFont("Helvetica-Bold", 8)
    c.drawString(1.2 * cm, y3, "CUSTODY EVENTS")
    custody = data.get("custody") or {}
    c.setFillColor(black); c.setFont("Helvetica-Bold", 12)
    c.drawString(1.2 * cm, y3 - 0.6 * cm,
                  f"{custody.get('total_events', 0):,} events")
    c.setFont("Helvetica", 8); c.setFillColor(MUTED)
    c.drawString(1.2 * cm, y3 - 1.0 * cm,
                  f"Manual entries: {custody.get('manual_events', 0)} ({custody.get('manual_pct', 0)} %)")

    c.setFillColor(PRIMARY); c.setFont("Helvetica-Bold", 8)
    c.drawString(11 * cm, y3, "TOP CUSTOMERS HOLDING BAGS")
    yy = y3 - 0.5 * cm
    for h in data.get("top_holders", [])[:5]:
        c.setFillColor(black); c.setFont("Helvetica", 9)
        c.drawString(11 * cm, yy,
                      f"{h.get('name','—')}  ·  {h.get('customer_code','')}")
        c.setFont("Helvetica-Bold", 9); c.setFillColor(PRIMARY)
        c.drawRightString(W - 1.2 * cm, yy, f"{h['bags_held']} bags")
        yy -= 0.45 * cm

    # Footer
    c.setFillColor(SOFT); c.rect(0, 0, W, 0.9 * cm, fill=1, stroke=0)
    c.setFillColor(MUTED); c.setFont("Helvetica", 7)
    c.drawString(1.2 * cm, 0.3 * cm,
                  "System-generated audit report · Rescigo QR Bag & Inventory")
    c.drawRightString(W - 1.2 * cm, 0.3 * cm,
                       f"Generated {_fmt_dmy(data['generated_at'])}")

    c.showPage(); c.save(); buf.seek(0)
    return StreamingResponse(
        buf, media_type="application/pdf",
        headers={"Content-Disposition":
                  'attachment; filename="qr-audit-report.pdf"'},
    )


def _colour_hex(v: Optional[str]):
    from reportlab.lib.colors import HexColor
    return {
        "yellow": HexColor("#F5C518"), "blue": HexColor("#1E5FA0"),
        "red": HexColor("#C0392B"), "white": HexColor("#F4F4F4"),
        "black": HexColor("#1A1A1A"), "grey": HexColor("#7A7A7A"),
    }.get((v or "").lower(), HexColor("#B0B0B0"))
