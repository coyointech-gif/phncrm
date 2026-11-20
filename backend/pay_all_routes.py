"""Public 'pay all dues' link per customer (QR on collection sheets) → one Razorpay order for all unpaid bills."""
from __future__ import annotations

import os
import secrets
from datetime import datetime, timezone

import razorpay
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core import audit, db, new_id, now_iso
from invoice_prepaid import payable
from payment_providers import rzp_call

router = APIRouter(tags=["pay-all-public"])


async def ensure_pay_tokens(tid: str, customer_ids: list[str]) -> dict:
    """Return {customer_id: token}; creates a long-lived random token per customer if missing."""
    have = {t["customer_id"]: t["token"] async for t in db.customer_pay_links.find(
        {"tenant_id": tid, "customer_id": {"$in": customer_ids}, "revoked": {"$ne": True}}, {"_id": 0})}
    new = [{"token": secrets.token_urlsafe(18), "tenant_id": tid, "customer_id": cid, "created_at": now_iso()}
           for cid in customer_ids if cid not in have]
    if new:
        await db.customer_pay_links.insert_many([dict(x) for x in new])
        have.update({x["customer_id"]: x["token"] for x in new})
    return have


async def _resolve(token: str):
    link = await db.customer_pay_links.find_one({"token": token, "revoked": {"$ne": True}}, {"_id": 0})
    if not link:
        raise HTTPException(404, "This payment link is not valid")
    tid, cid = link["tenant_id"], link["customer_id"]
    cust = await db.customers.find_one({"id": cid, "tenant_id": tid},
                                       {"_id": 0, "name": 1, "customer_code": 1, "phone": 1, "email": 1})
    invs = await db.invoices.find({"tenant_id": tid, "customer_id": cid, "payment_status": "unpaid"},
                                  {"_id": 0}).sort("date", 1).to_list(500)
    invs = [i for i in invs if payable(i) > 0.009]
    return tid, cid, cust or {}, invs


def _mask(p: str | None) -> str:
    p = p or ""
    return p[:2] + "*" * max(len(p) - 4, 0) + p[-2:] if len(p) > 4 else p


@router.get("/public/pay-all/{token}")
async def pay_all_info(token: str):
    tid, _, cust, invs = await _resolve(token)
    tenant = await db.tenants.find_one({"id": tid}, {"_id": 0, "name": 1}) or {}
    return {"tenant": tenant.get("name") or "Rescigo Health", "customer_name": cust.get("name"),
            "customer_code": cust.get("customer_code"), "phone": _mask(cust.get("phone")),
            "bills": [{"invoice_no": i["invoice_no"], "date": i.get("date"), "service_date": i.get("service_date"),
                       "total": round(float(i.get("total") or 0), 2), "due": round(payable(i), 2)} for i in invs],
            "total_due": round(sum(payable(i) for i in invs), 2)}


class PayAllIn(BaseModel):
    token: str


@router.post("/payments/razorpay/public-pay-all-order")
async def public_pay_all_order(body: PayAllIn):
    from payment_routes import _client
    tid, cid, cust, invs = await _resolve(body.token)
    if not invs:
        raise HTTPException(400, "No unpaid bills")
    total = round(sum(payable(i) for i in invs), 2)
    amount_paise = int(round(total * 100))
    notes = {"tenant_id": tid, "customer_id": cid, "customer_name": (cust.get("name") or "")[:80],
             "bundle": "true", "invoice_count": str(len(invs)), "source": "pay_all_link"}
    try:
        order = await rzp_call(_client().order.create, {
            "amount": amount_paise, "currency": "INR", "payment_capture": 1, "notes": notes,
            "receipt": f"PAYALL-{cid[:8]}-{int(datetime.now(timezone.utc).timestamp())}"[:40]})
    except razorpay.errors.BadRequestError as e:
        raise HTTPException(400, f"Razorpay rejected the order: {e}")
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Razorpay unavailable: {e}")
    ids = [i["id"] for i in invs]
    await db.payments.insert_one({
        "id": new_id(), "tenant_id": tid, "invoice_id": ids[0], "invoice_ids": ids, "invoice_no": "BUNDLE",
        "customer_id": cid, "customer_name": cust.get("name"), "customer_phone": cust.get("phone"),
        "razorpay_order_id": order["id"], "razorpay_payment_id": None, "razorpay_signature": None,
        "amount": total, "amount_paise": amount_paise, "currency": "INR", "status": "created", "kind": "bundle",
        "source": "pay_all_link", "mode": os.environ.get("RAZORPAY_MODE", "test"),
        "events": [{"event": "bundle.order.created", "at": now_iso(), "count": len(ids), "via": "pay_all_link"}],
        "created_at": now_iso(), "updated_at": now_iso()})
    await audit(tid, "public", "razorpay.pay_all_link.create", cid, meta={"order_id": order["id"], "amount": total})
    return {"order_id": order["id"], "amount": amount_paise, "currency": "INR",
            "key_id": os.environ.get("RAZORPAY_KEY_ID", ""), "invoice_no": f"{len(ids)} bills",
            "prefill": {"name": cust.get("name") or "", "email": cust.get("email") or "", "contact": cust.get("phone") or ""},
            "notes": notes}
