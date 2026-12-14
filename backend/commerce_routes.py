"""Phase 3 — Multi-vendor commerce + rental engine.

Partner-managed product catalog + customer ordering. Hangs off the
`service_partners` foundation from Phase 1 and the `/me/partners`
discovery from Phase 2.

Two collections:
  • partner_products  — SKU catalog per partner (sale OR rental SKUs)
  • partner_orders    — customer orders against a single partner

Payment: this v1 ships cash-on-delivery only. Razorpay hooks land in 3.1
once the live key is wired (same flow already used for waste invoices).
"""
import logging
import re
from datetime import datetime, timezone
from typing import Literal, Optional, List

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, audit, get_current_customer
from service_partners_routes import get_current_partner
from payment_providers import get_provider

logger = logging.getLogger("commerce")

# Two router blocks: partner self-serve + customer-facing
partner_router = APIRouter(prefix="/service-partners/me",
                            tags=["commerce-partner"])
customer_router = APIRouter(prefix="/me", tags=["commerce-customer"])


PRODUCT_TYPES = {"sale", "rental"}
ORDER_STATUSES = ["placed", "confirmed", "in_progress", "delivered",
                  "cancelled"]
RENTAL_STATUSES = ["placed", "confirmed", "issued", "returned",
                   "cancelled", "damaged"]


# ============================================================
# Models
# ============================================================
class ProductIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=160)
    description: Optional[str] = None
    sku: Optional[str] = None
    type: str = "sale"                    # sale | rental
    unit: str = "unit"                    # piece, pack, day, hour
    image_url: Optional[str] = None
    product_category: Optional[Literal["", "prescription", "otc", "baby_care", "personal_care", "wellness", "other"]] = None
    pack_info: Optional[str] = Field(default=None, max_length=60)
    # Pricing — interpret per `type`
    price: Optional[float] = None         # sale: per-unit
    daily_rate: Optional[float] = None    # rental: per-day
    weekly_rate: Optional[float] = None
    monthly_rate: Optional[float] = None
    deposit: Optional[float] = None       # rental refundable deposit
    stock: Optional[int] = None           # null = unlimited
    is_active: bool = True


class ProductUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    sku: Optional[str] = None
    unit: Optional[str] = None
    image_url: Optional[str] = None
    product_category: Optional[Literal["", "prescription", "otc", "baby_care", "personal_care", "wellness", "other"]] = None
    pack_info: Optional[str] = Field(default=None, max_length=60)
    price: Optional[float] = None
    daily_rate: Optional[float] = None
    weekly_rate: Optional[float] = None
    monthly_rate: Optional[float] = None
    deposit: Optional[float] = None
    stock: Optional[int] = None
    is_active: Optional[bool] = None


class OrderItemIn(BaseModel):
    product_id: str
    qty: int = Field(default=1, ge=1, le=200)
    # Rental-only knobs
    rental_days: Optional[int] = Field(default=None, ge=1, le=365)


class OrderIn(BaseModel):
    partner_id: str
    items: List[OrderItemIn]
    delivery_address: str = Field(..., min_length=4)
    delivery_phone: Optional[str] = None
    customer_notes: Optional[str] = None
    payment_method: str = "cod"           # cod | online
    prescription_id: Optional[str] = None  # uploaded Rx attached to this order


class StatusIn(BaseModel):
    status: str
    note: Optional[str] = None


class PayVerifyIn(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


# ============================================================
# Helpers
# ============================================================
async def _release_rx(order_id: str, why: str):
    """An order with an attached prescription was cancelled: give the Rx back to the customer."""
    await db.prescriptions.update_one({"order_id": order_id, "status": "ordered"}, {
        "$set": {"status": "submitted", "order_id": None, "order_no": None, "updated_at": now_iso()},
        "$push": {"history": {"status": "submitted", "at": now_iso(), "by": "system", "note": why}}})


async def _next_order_no(tenant_id: str) -> str:
    """Sequence per tenant per year, format RSG-ORD-YYYY-XXXXXX."""
    yr = datetime.now(timezone.utc).year
    key = f"order_no_{tenant_id}_{yr}"
    doc = await db.counters.find_one_and_update(
        {"_id": key},
        {"$inc": {"n": 1}},
        upsert=True, return_document=True,
    )
    n = (doc or {}).get("n", 1)
    return f"RSG-ORD-{yr}-{n:06d}"


def _price_line(prod: dict, item: OrderItemIn) -> tuple[float, dict]:
    """Returns (line_total, snapshot). Snapshot is embedded in the order so
    later edits to the SKU don't rewrite historical orders."""
    snap = {
        "product_id": prod["id"], "name": prod["name"],
        "type": prod["type"], "unit": prod.get("unit"),
        "qty": item.qty,
    }
    if prod["type"] == "sale":
        price = float(prod.get("price") or 0)
        snap["unit_price"] = price
        line = price * item.qty
        snap["line_total"] = line
        return line, snap
    # Rental — needs day count
    days = item.rental_days or 1
    snap["rental_days"] = days
    # Prefer monthly → weekly → daily slabs when applicable
    if days >= 30 and prod.get("monthly_rate"):
        rate = float(prod["monthly_rate"])
        slabs = days // 30
        rem = days - (slabs * 30)
        amt = (slabs * rate) + (rem * float(prod.get("daily_rate") or 0))
        snap["slab"] = "monthly"
        snap["rate_used"] = rate
    elif days >= 7 and prod.get("weekly_rate"):
        rate = float(prod["weekly_rate"])
        slabs = days // 7
        rem = days - (slabs * 7)
        amt = (slabs * rate) + (rem * float(prod.get("daily_rate") or 0))
        snap["slab"] = "weekly"
        snap["rate_used"] = rate
    else:
        rate = float(prod.get("daily_rate") or 0)
        amt = rate * days
        snap["slab"] = "daily"
        snap["rate_used"] = rate
    line = amt * item.qty
    snap["line_total"] = line
    snap["deposit_per_unit"] = float(prod.get("deposit") or 0)
    return line, snap


# ============================================================
# Partner side — catalog CRUD
# ============================================================
@partner_router.get("/products")
async def partner_list_products(ctx: dict = Depends(get_current_partner)):
    rows = await db.partner_products.find(
        {"partner_id": ctx["partner"]["id"]},
        {"_id": 0},
    ).sort("created_at", -1).to_list(2000)
    return {"products": rows}


@partner_router.post("/products")
async def partner_create_product(body: ProductIn,
                                   request: Request,
                                   ctx: dict = Depends(get_current_partner)):
    if body.type not in PRODUCT_TYPES:
        raise HTTPException(400, "type must be 'sale' or 'rental'")
    if body.type == "sale" and (body.price is None or body.price < 0):
        raise HTTPException(400, "sale products require a non-negative price")
    if body.type == "rental":
        rates = [body.daily_rate, body.weekly_rate, body.monthly_rate]
        if all(r is None for r in rates):
            raise HTTPException(400,
                "rental products need at least one of daily / weekly / monthly rates")
    pid = new_id()
    doc = {
        "id": pid,
        "partner_id": ctx["partner"]["id"],
        "tenant_id": ctx["partner"]["tenant_id"],
        "category": ctx["partner"]["category"],
        "subcategory": ctx["partner"].get("subcategory"),
        **body.model_dump(),
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    await db.partner_products.insert_one(doc)
    doc.pop("_id", None)
    await audit(ctx["partner"]["tenant_id"], ctx["user"]["id"],
                "partner_product.create", pid,
                meta={"name": body.name, "type": body.type})
    return doc


@partner_router.put("/products/{pid}")
async def partner_update_product(pid: str, body: ProductUpdate,
                                    ctx: dict = Depends(get_current_partner)):
    prod = await db.partner_products.find_one(
        {"id": pid, "partner_id": ctx["partner"]["id"]}, {"_id": 0},
    )
    if not prod:
        raise HTTPException(404, "Product not found")
    patch = {k: v for k, v in body.model_dump(exclude_unset=True).items()
              if v is not None}
    if not patch:
        return prod
    patch["updated_at"] = now_iso()
    await db.partner_products.update_one({"id": pid}, {"$set": patch})
    await audit(ctx["partner"]["tenant_id"], ctx["user"]["id"],
                "partner_product.update", pid,
                meta={"fields": list(patch.keys())})
    return await db.partner_products.find_one({"id": pid}, {"_id": 0})


@partner_router.delete("/products/{pid}")
async def partner_delete_product(pid: str,
                                    ctx: dict = Depends(get_current_partner)):
    res = await db.partner_products.delete_one(
        {"id": pid, "partner_id": ctx["partner"]["id"]},
    )
    if not res.deleted_count:
        raise HTTPException(404, "Product not found")
    await audit(ctx["partner"]["tenant_id"], ctx["user"]["id"],
                "partner_product.delete", pid)
    return {"ok": True}


@partner_router.get("/orders")
async def partner_list_orders(status: Optional[str] = None,
                                limit: int = 100,
                                ctx: dict = Depends(get_current_partner)):
    q = {"partner_id": ctx["partner"]["id"]}
    if status:
        q["status"] = status
    rows = await db.partner_orders.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(limit)
    # Group counters for the partner dashboard tile
    counts = {s: 0 for s in ORDER_STATUSES}
    for r in rows:
        counts[r.get("status", "placed")] = counts.get(r.get("status"), 0) + 1
    return {"orders": rows, "counts": counts}


@partner_router.get("/orders/{oid}")
async def partner_order_detail(oid: str,
                                  ctx: dict = Depends(get_current_partner)):
    o = await db.partner_orders.find_one(
        {"id": oid, "partner_id": ctx["partner"]["id"]}, {"_id": 0},
    )
    if not o:
        raise HTTPException(404, "Order not found")
    return o


@partner_router.put("/orders/{oid}/status")
async def partner_update_order_status(oid: str, body: StatusIn,
                                           ctx: dict = Depends(get_current_partner)):
    if body.status not in ORDER_STATUSES:
        raise HTTPException(400,
            f"status must be one of {ORDER_STATUSES}")
    o = await db.partner_orders.find_one(
        {"id": oid, "partner_id": ctx["partner"]["id"]}, {"_id": 0},
    )
    if not o:
        raise HTTPException(404, "Order not found")
    event = {
        "status": body.status, "at": now_iso(),
        "by": ctx["user"]["id"], "by_kind": "partner",
        "note": body.note,
    }
    await db.partner_orders.update_one(
        {"id": oid},
        {"$set": {"status": body.status, "updated_at": now_iso()},
          "$push": {"events": event}},
    )
    if body.status in ("cancelled", "rejected"):
        await _release_rx(oid, f"Order {body.status} by pharmacy")
        from mdb_stock import restore_order
        await restore_order(oid)
    # On confirm — auto-create a delivery_task so the partner can assign
    # a courier from the deliveries page immediately.
    if body.status == "confirmed":
        from delivery_routes import _ensure_task_for_order
        fresh = await db.partner_orders.find_one({"id": oid}, {"_id": 0})
        await _ensure_task_for_order(fresh)
    await audit(ctx["partner"]["tenant_id"], ctx["user"]["id"],
                "partner_order.status", oid,
                meta={"status": body.status, "note": body.note})
    return await db.partner_orders.find_one({"id": oid}, {"_id": 0})


# ============================================================
# Customer side — browse + order
# ============================================================
@customer_router.get("/shop/products")
async def cust_shop_products(subcategory: str = "", q: Optional[str] = None, limit: int = 12,
                             type: Optional[Literal["sale", "rental"]] = None,
                             cust: dict = Depends(get_current_customer)):
    """Products across all active partners of the given subcategories (comma list) for the shop pages."""
    subs = [x.strip() for x in subcategory.split(",") if x.strip()][:6]
    pq: dict = {"tenant_id": cust["tenant_id"], "is_active": True}
    if subs:
        pq["subcategory"] = {"$in": subs}
    partners = await db.service_partners.find(pq, {"_id": 0, "id": 1, "name": 1, "business_name": 1}).to_list(500)
    pmap = {p["id"]: p.get("business_name") or p.get("name") or "Partner" for p in partners}
    if not pmap:
        return {"products": []}
    fq: dict = {"partner_id": {"$in": list(pmap)}, "is_active": True}
    if type:
        fq["type"] = type
    if q and q.strip():
        rx = {"$regex": re.escape(q.strip()[:60]), "$options": "i"}
        fq["$or"] = [{"name": rx}, {"description": rx}, {"sku": rx}]
    rows = await db.partner_products.find(fq, {"_id": 0}).sort([("stock", -1), ("name", 1)]).to_list(max(1, min(limit, 60)))
    for r in rows:
        r["partner_name"] = pmap.get(r["partner_id"])
    return {"products": rows}


@customer_router.get("/partners/{pid}/products")
async def cust_list_partner_products(pid: str,
                                          cust: dict = Depends(get_current_customer)):
    # Must be an active partner in same tenant — re-checks for safety
    partner = await db.service_partners.find_one(
        {"id": pid, "tenant_id": cust["tenant_id"], "is_active": True},
        {"_id": 0, "id": 1},
    )
    if not partner:
        raise HTTPException(404, "Partner not found or unavailable")
    rows = await db.partner_products.find(
        {"partner_id": pid, "is_active": True},
        {"_id": 0},
    ).sort("type", 1).sort("name", 1).to_list(500)
    return {"products": rows}


@customer_router.post("/orders")
async def cust_place_order(body: OrderIn, request: Request,
                              cust: dict = Depends(get_current_customer)):
    partner = await db.service_partners.find_one(
        {"id": body.partner_id, "tenant_id": cust["tenant_id"],
          "is_active": True},
        {"_id": 0},
    )
    if not partner:
        raise HTTPException(404, "Partner not found or unavailable")
    if not body.items:
        raise HTTPException(400, "Order must include at least one item")
    if body.payment_method not in ("cod", "online"):
        raise HTTPException(400, "payment_method must be 'cod' or 'online'")
    # Build line items
    line_items, subtotal, deposit_total, has_rx_item = [], 0.0, 0.0, False
    for it in body.items:
        prod = await db.partner_products.find_one(
            {"id": it.product_id, "partner_id": body.partner_id,
              "is_active": True},
            {"_id": 0},
        )
        if not prod:
            raise HTTPException(404, f"Product {it.product_id} unavailable")
        if prod.get("mdb_medicine_id"):
            from mdb_stock import saleable_qty
            if await saleable_qty(body.partner_id, prod["mdb_medicine_id"]) < it.qty:
                raise HTTPException(409, f"{prod['name']} — not enough unexpired, unrecalled stock")
        if prod.get("stock") is not None and prod["stock"] < it.qty:
            raise HTTPException(409,
                f"{prod['name']} — only {prod['stock']} left in stock")
        has_rx_item = has_rx_item or prod.get("product_category") == "prescription"
        amt, snap = _price_line(prod, it)
        if prod["type"] == "rental":
            deposit_total += float(prod.get("deposit") or 0) * it.qty
        line_items.append(snap)
        subtotal += amt

    from prescription_routes import rx_settings
    rxs = await rx_settings(cust["tenant_id"])
    rx = None
    if body.prescription_id and rxs["enabled"]:
        rx = await db.prescriptions.find_one({"id": body.prescription_id, "customer_id": cust["id"],
                                              "status": {"$in": ["submitted", "reviewing", "quoted"]}}, {"_id": 0})
        if not rx:
            raise HTTPException(404, "That prescription is already used on another order or was cancelled — upload it again")
    if has_rx_item and rxs["enabled"] and rxs["required_for_rx_items"] and not rx:
        raise HTTPException(400, "This order has prescription medicines — please upload your prescription first")
    order_no = await _next_order_no(cust["tenant_id"])
    oid = new_id()
    total = subtotal + deposit_total
    order_doc = {
        "id": oid, "order_no": order_no,
        "tenant_id": cust["tenant_id"],
        "partner_id": body.partner_id,
        "partner_name": partner["name"],
        "partner_category": partner["category"],
        "partner_subcategory": partner["subcategory"],
        "customer_id": cust["id"],
        "customer_name": cust.get("name") or cust.get("phone"),
        "customer_phone": cust.get("phone"),
        "delivery_address": body.delivery_address,
        "delivery_phone": body.delivery_phone or cust.get("phone"),
        "customer_notes": body.customer_notes,
        "items": line_items,
        "subtotal": round(subtotal, 2),
        "deposit_total": round(deposit_total, 2),
        "total": round(total, 2),
        "payment_method": body.payment_method,
        "payment_status": "pending",
        "status": "placed",
        "events": [{
            "status": "placed", "at": now_iso(),
            "by": cust["id"], "by_kind": "customer",
            "note": "Order placed",
        }],
        "has_rental": any(li["type"] == "rental" for li in line_items),
        "prescription": rx and {"id": rx["id"], "rx_no": rx["rx_no"], "patient_name": rx["patient_name"],
                                "patient_age": rx.get("patient_age"), "doctor_name": rx["doctor_name"], "files": len(rx.get("files") or [])},
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    from care_routes import money_split
    order_doc["money"] = await money_split(cust["tenant_id"], partner, order_doc["total"])
    await db.partner_orders.insert_one(order_doc)
    order_doc.pop("_id", None)
    if rx:
        await db.prescriptions.update_one({"id": rx["id"]}, {
            "$set": {"status": "ordered", "mode": "order", "order_id": oid, "order_no": order_no,
                     "partner_id": body.partner_id, "partner_name": partner["name"], "updated_at": now_iso()},
            "$push": {"history": {"status": "ordered", "at": now_iso(), "by": "customer", "note": order_no}}})
    # Decrement stock for tracked SKUs
    for li in line_items:
        await db.partner_products.update_one(
            {"id": li["product_id"], "stock": {"$ne": None}},
            {"$inc": {"stock": -li["qty"]}},
        )
        mid = (await db.partner_products.find_one({"id": li["product_id"]}, {"mdb_medicine_id": 1}) or {}).get("mdb_medicine_id")
        if mid:
            from mdb_stock import consume_fefo
            await consume_fefo(body.partner_id, mid, li["qty"], oid)
    await audit(cust["tenant_id"], cust["id"], "partner_order.placed",
                oid, meta={"partner_id": body.partner_id,
                            "total": order_doc["total"],
                            "items": len(line_items)})
    return order_doc


@customer_router.get("/orders")
async def cust_list_orders(cust: dict = Depends(get_current_customer)):
    rows = await db.partner_orders.find(
        {"customer_id": cust["id"]},
        {"_id": 0},
    ).sort("created_at", -1).to_list(200)
    return {"orders": rows}


@customer_router.get("/orders/{oid}")
async def cust_order_detail(oid: str,
                                cust: dict = Depends(get_current_customer)):
    o = await db.partner_orders.find_one(
        {"id": oid, "customer_id": cust["id"]}, {"_id": 0},
    )
    if not o:
        raise HTTPException(404, "Order not found")
    return o


@customer_router.post("/orders/{oid}/cancel")
async def cust_cancel_order(oid: str,
                                cust: dict = Depends(get_current_customer)):
    o = await db.partner_orders.find_one(
        {"id": oid, "customer_id": cust["id"]}, {"_id": 0},
    )
    if not o:
        raise HTTPException(404, "Order not found")
    if o["status"] not in ("placed", "confirmed"):
        raise HTTPException(409,
            "Cannot cancel once order is in progress — please contact partner")
    await db.partner_orders.update_one(
        {"id": oid},
        {"$set": {"status": "cancelled", "updated_at": now_iso()},
          "$push": {"events": {
              "status": "cancelled", "at": now_iso(),
              "by": cust["id"], "by_kind": "customer",
              "note": "Cancelled by customer",
          }}},
    )
    await _release_rx(oid, "Order cancelled by customer")
    # Replenish stock — only on cancellations from a placed/confirmed state
    for li in o.get("items", []):
        await db.partner_products.update_one(
            {"id": li["product_id"], "stock": {"$ne": None}},
            {"$inc": {"stock": li["qty"]}},
        )
    from mdb_stock import restore_order
    await restore_order(oid)
    await audit(cust["tenant_id"], cust["id"],
                "partner_order.cancelled", oid)
    return await db.partner_orders.find_one({"id": oid}, {"_id": 0})


# ============================================================
# Online payment (Razorpay) — only fires for payment_method=online
# ============================================================
@customer_router.post("/orders/{oid}/checkout")
async def cust_create_payment_checkout(oid: str,
                                            cust: dict = Depends(get_current_customer)):
    """Create a Razorpay order for an already-placed partner order.

    Returns the data needed to launch Razorpay Standard Checkout on the
    React client:
       { key_id, order_id, amount, currency, name, description, prefill }
    """
    o = await db.partner_orders.find_one(
        {"id": oid, "customer_id": cust["id"]}, {"_id": 0},
    )
    if not o:
        raise HTTPException(404, "Order not found")
    if o.get("payment_status") == "paid":
        raise HTTPException(400, "Order is already paid")
    if o.get("status") == "cancelled":
        raise HTTPException(400, "Cannot pay for a cancelled order")
    provider = get_provider("razorpay")
    if not provider:
        raise HTTPException(500, "Razorpay provider not configured")
    rzp_order = await provider.create_order(
        amount=round(o["total"] * 100), currency="INR",
        meta={"order_id": o["id"], "order_no": o["order_no"],
               "customer_id": cust["id"],
               "partner_id": o["partner_id"]},
    )
    # Persist the provider order id on our record so the verify step can
    # cross-check it. Don't flip payment_status yet — that happens on verify.
    await db.partner_orders.update_one(
        {"id": oid},
        {"$set": {
            "rzp_order_id": rzp_order["order_id"],
            "payment_method": "online",
            "updated_at": now_iso(),
        }},
    )
    return {
        "key_id": rzp_order.get("key_id"),
        "order_id": rzp_order["order_id"],
        "amount": rzp_order["amount"],
        "currency": rzp_order["currency"],
        "demo": rzp_order.get("demo", False),
        "name": "Rescigo",
        "description": f"Order {o['order_no']} · {o['partner_name']}",
        "prefill": {
            "name": cust.get("name") or "",
            "contact": cust.get("phone") or "",
            "email": cust.get("email") or "",
        },
    }


@customer_router.post("/orders/{oid}/verify-payment")
async def cust_verify_payment(oid: str, body: PayVerifyIn, request: Request,
                                  cust: dict = Depends(get_current_customer)):
    """Verify the Razorpay signature returned by the client SDK and flip
    the order to paid + confirmed. Idempotent on already-paid orders.
    """
    o = await db.partner_orders.find_one(
        {"id": oid, "customer_id": cust["id"]}, {"_id": 0},
    )
    if not o:
        raise HTTPException(404, "Order not found")
    if o.get("payment_status") == "paid":
        return o
    if o.get("rzp_order_id") != body.razorpay_order_id:
        raise HTTPException(400, "Razorpay order id mismatch")
    provider = get_provider("razorpay")
    if not provider or not provider.verify_payment_signature(body.model_dump()):
        raise HTTPException(400, "Invalid signature — payment not verified")
    try:
        rzp_method = ((await provider.fetch_payment(body.razorpay_payment_id)) or {}).get("method")
    except Exception:  # noqa: BLE001
        rzp_method = None
    now = now_iso()
    await db.partner_orders.update_one(
        {"id": oid},
        {"$set": {
            "payment_status": "paid",
            "payment_method": "online",
            "payment_provider": "razorpay",
            "rzp_payment_id": body.razorpay_payment_id,
            "rzp_method": rzp_method,
            "paid_at": now,
            # An online-paid order auto-progresses to confirmed so the partner
            # acts on it without needing to manually click "Confirm" first.
            "status": "confirmed" if o["status"] == "placed" else o["status"],
            "updated_at": now,
        },
          "$push": {"events": {
              "status": "paid", "at": now,
              "by": cust["id"], "by_kind": "customer",
              "note": f"Razorpay payment {body.razorpay_payment_id}",
          }}},
    )
    await audit(cust["tenant_id"], cust["id"],
                "partner_order.paid", oid,
                meta={"rzp_payment_id": body.razorpay_payment_id,
                       "total": o["total"]})
    fresh_order = await db.partner_orders.find_one({"id": oid}, {"_id": 0})
    # Online-paid orders auto-confirmed → also auto-create delivery task
    if fresh_order["status"] == "confirmed":
        from delivery_routes import _ensure_task_for_order
        await _ensure_task_for_order(fresh_order)
    return fresh_order
