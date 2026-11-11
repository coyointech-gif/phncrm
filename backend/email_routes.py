"""Email API routes — admin listing, test send, invoice send, public webhook.

Public surface:
- GET  /api/emails                      (admin)  — list with filters
- GET  /api/emails/{id}                 (admin)  — detail
- POST /api/emails/test                 (admin)  — send a test email
- POST /api/emails/webhook              (no-auth, Svix-verified) — Resend events
- POST /api/finance/invoices/{iid}/email (admin) — send/resend invoice to customer

The webhook is signed by Resend using Svix (https://resend.com/docs/dashboard/webhooks/introduction).
We verify with the `svix` Python package — same crypto Resend uses.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr

from core import (
    db, audit, now_iso,
    get_current_user, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW,
)
from email_service import (
    send_email, render_invoice_html, render_login_credentials_html,
)

logger = logging.getLogger("email_routes")

router = APIRouter(tags=["emails"])


# --------------------------- Admin: list / detail ---------------------------
@router.get("/emails")
async def list_emails(
    template_kind: Optional[str] = None,
    status: Optional[str] = None,
    related_id: Optional[str] = None,
    limit: int = 200,
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW)),
):
    q: dict = {"tenant_id": user["tenant_id"]}
    if template_kind:
        q["template_kind"] = template_kind
    if status:
        q["status"] = status
    if related_id:
        q["related_id"] = related_id
    rows = await db.emails.find(q, {"_id": 0}).sort("created_at", -1).to_list(limit)
    return rows


@router.get("/emails/{eid}")
async def get_email(
    eid: str,
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW)),
):
    e = await db.emails.find_one(
        {"id": eid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not e:
        raise HTTPException(404, "Email not found")
    return e


# --------------------------- Admin: test send ---------------------------
class TestSendIn(BaseModel):
    to: EmailStr
    subject: str = "Rescigo Health — test email"
    message: str = "This is a test email from your Resend integration."


@router.post("/emails/test")
async def test_send(
    body: TestSendIn,
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN)),
):
    html = (
        f"<div style='font-family:sans-serif;padding:24px;'>"
        f"<h2 style='color:#2D5A27;margin:0 0 8px 0;'>{body.subject}</h2>"
        f"<p style='color:#5C5A55;'>{body.message}</p>"
        f"<p style='color:#8A8780;font-size:12px;margin-top:24px;'>Sent by {user.get('name') or user['email']}</p>"
        f"</div>"
    )
    rec = await send_email(
        to=body.to, subject=body.subject, html=html,
        template_kind="test", tenant_id=user["tenant_id"],
        actor=user["id"], actor_name=user.get("name") or user["email"],
    )
    if rec["status"] == "failed":
        raise HTTPException(502, f"Send failed: {rec.get('error')}")
    return {"id": rec["id"], "message_id": rec.get("message_id"),
            "status": rec["status"]}


# --------------------------- Admin: send invoice ---------------------------
@router.post("/finance/invoices/{iid}/email")
async def email_invoice(
    iid: str,
    request: Request,
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW)),
):
    from finance_routes import _public_base_url_for_tenant, _build_ebill_url, _get_settings
    from pdf_service import generate_invoice_pdf, fmt_dmy

    tid = user["tenant_id"]
    inv = await db.invoices.find_one({"id": iid, "tenant_id": tid}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    customer = inv.get("customer") or {}
    to_email = (customer.get("email") or "").strip()
    if not to_email:
        raise HTTPException(400, "Customer has no email on file")

    base = await _public_base_url_for_tenant(request, tid)
    ebill_url = _build_ebill_url(base, inv["invoice_no"])
    tenant = await db.tenants.find_one({"id": tid}, {"_id": 0}) or {}
    settings = await _get_settings(tid)

    # Generate PDF attachment
    try:
        pdf_bytes = generate_invoice_pdf(inv, tenant, customer, ebill_url, settings=settings)
    except Exception as e:  # noqa: BLE001
        logger.exception("Invoice PDF generation failed: %s", e)
        pdf_bytes = None

    brand_name = tenant.get("name") or "Rescigo Health"

    html = render_invoice_html(
        customer_name=customer.get("name") or "Customer",
        invoice_no=inv["invoice_no"],
        invoice_date=fmt_dmy(inv.get("date")) if inv.get("date") else "",
        total=float(inv.get("total") or 0),
        ebill_url=ebill_url,
        brand_name=brand_name,
        items=inv.get("items"),
        is_paid=(inv.get("payment_status") == "paid"),
    )
    subject = (
        f"[{brand_name}] Invoice {inv['invoice_no']} — Paid · ₹{float(inv.get('total') or 0):.2f}"
        if inv.get("payment_status") == "paid"
        else f"[{brand_name}] Invoice {inv['invoice_no']} — ₹{float(inv.get('total') or 0):.2f} due"
    )
    attachments = []
    if pdf_bytes:
        attachments.append({"filename": f"{inv['invoice_no']}.pdf", "content_bytes": pdf_bytes})

    rec = await send_email(
        to=to_email, subject=subject, html=html,
        template_kind="invoice", tenant_id=tid,
        related_id=inv["id"], related_kind="invoice",
        attachments=attachments,
        actor=user["id"], actor_name=user.get("name") or user["email"],
        tags=[{"name": "kind", "value": "invoice"},
              {"name": "invoice_no", "value": inv["invoice_no"]}],
    )
    if rec["status"] == "failed":
        raise HTTPException(502, f"Send failed: {rec.get('error')}")
    # Stamp invoice with last-email metadata so admin UI can reflect it
    await db.invoices.update_one(
        {"id": iid, "tenant_id": tid},
        {"$set": {
            "email_last_sent_at": rec["created_at"],
            "email_last_to": to_email,
            "email_last_message_id": rec.get("message_id"),
        }, "$inc": {"email_count": 1}},
    )
    await audit(tid, user["id"], "invoice.email", inv["invoice_no"],
                meta={"to": to_email, "message_id": rec.get("message_id")})
    return {"id": rec["id"], "message_id": rec.get("message_id"),
            "status": rec["status"], "to": to_email}


# --------------------------- Public webhook (Resend → Svix) ---------------------------
@router.post("/emails/webhook")
async def resend_webhook(request: Request):
    """Resend POSTs every email lifecycle event here.
    Verified with Svix using `RESEND_WEBHOOK_SECRET`. If unconfigured,
    silently accepts (so testing doesn't fail) but persists the event.
    """
    body_bytes = await request.body()
    secret = os.environ.get("RESEND_WEBHOOK_SECRET", "").strip()
    payload: dict = {}

    if secret:
        try:
            from svix.webhooks import Webhook, WebhookVerificationError
            wh = Webhook(secret)
            headers = {
                "svix-id": request.headers.get("svix-id", ""),
                "svix-timestamp": request.headers.get("svix-timestamp", ""),
                "svix-signature": request.headers.get("svix-signature", ""),
            }
            try:
                payload = wh.verify(body_bytes, headers)
            except WebhookVerificationError as e:
                # Don't reveal mismatch reason; record + return 400
                await db.audit.insert_one({
                    "tenant_id": "*", "actor": "resend",
                    "action": "email.webhook.bad_sig",
                    "meta": {"err": str(e)[:200]}, "timestamp": now_iso(),
                })
                raise HTTPException(400, "bad signature")
        except ImportError:
            logger.warning("svix not installed — skipping signature verification")
            payload = json.loads(body_bytes or b"{}")
    else:
        # No secret yet — accept but log.
        try:
            payload = json.loads(body_bytes or b"{}")
        except Exception:
            payload = {}

    event_type = payload.get("type") or payload.get("event") or ""
    data = payload.get("data") or {}
    message_id = (data.get("email_id") or data.get("id")
                  or data.get("message_id"))
    headers_in = data.get("headers") or []
    rescigo_email_id = None
    rescigo_template = None
    if isinstance(headers_in, list):
        for h in headers_in:
            n = (h.get("name") or "").lower()
            if n == "x-rescigo-email-id":
                rescigo_email_id = h.get("value")
            elif n == "x-rescigo-template":
                rescigo_template = h.get("value")

    # Find the matching record by message_id (preferred) or by our header id
    q = None
    if message_id:
        q = {"message_id": message_id}
    elif rescigo_email_id:
        q = {"id": rescigo_email_id}
    rec = await db.emails.find_one(q, {"_id": 0}) if q else None

    short_kind = (event_type.split(".")[-1] if event_type else "") or "unknown"
    status_map = {
        "delivered": "delivered",
        "delivery_delayed": "delayed",
        "bounced": "bounced",
        "complained": "complained",
        "opened": "opened",
        "clicked": "clicked",
        "sent": "sent",
        "failed": "failed",
    }
    new_status = status_map.get(short_kind)

    event_doc = {
        "event": event_type,
        "at": now_iso(),
        "message_id": message_id,
        "raw": {
            "to": data.get("to"),
            "subject": data.get("subject"),
            "from": data.get("from"),
            "click_url": data.get("click", {}).get("link") if isinstance(data.get("click"), dict) else None,
            "bounce_type": data.get("bounce", {}).get("type") if isinstance(data.get("bounce"), dict) else None,
        },
    }

    if rec:
        update: dict = {"$push": {"events": event_doc},
                        "$set": {"updated_at": now_iso()}}
        # Only advance status forward; don't overwrite 'failed' or terminal states with 'opened'
        if new_status and new_status not in ("opened", "clicked"):
            update["$set"]["status"] = new_status
        # Track first opened/clicked timestamps for analytics
        if short_kind == "opened" and not rec.get("first_opened_at"):
            update["$set"]["first_opened_at"] = now_iso()
        if short_kind == "clicked" and not rec.get("first_clicked_at"):
            update["$set"]["first_clicked_at"] = now_iso()
        await db.emails.update_one({"id": rec["id"]}, update)
    else:
        # Orphan webhook (email not in our DB — maybe sent from another system).
        # Persist for forensics so we don't lose data.
        await db.emails.insert_one({
            "id": rescigo_email_id or message_id or f"orphan_{now_iso()}",
            "tenant_id": "*",
            "template_kind": rescigo_template or "orphan",
            "status": new_status or "orphan",
            "message_id": message_id,
            "to": [data.get("to")] if isinstance(data.get("to"), str) else (data.get("to") or []),
            "subject": data.get("subject"),
            "events": [event_doc],
            "orphan": True,
            "created_at": now_iso(),
            "updated_at": now_iso(),
        })

    return {"received": True, "event": event_type, "matched": rec is not None}
