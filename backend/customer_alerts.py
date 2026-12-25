"""Customer alerts: one place that turns real record changes into customer notifications.

A watcher compares each booking / payment / wallet record with its last seen
snapshot, so every code path that changes a status (office, partner, staff app,
payment webhook) produces the same alert without per-endpoint hooks.
Alerts are stored first (bell + pop-up history), then pushed to the phone.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from pymongo import UpdateOne
from pymongo.errors import DuplicateKeyError

from core import db, new_id, now_iso

log = logging.getLogger("rescigo.alerts")

# key -> (category, title, body template, important, action label, next step)
EVENTS = {
    "request_submitted":   ("booking", "Request submitted", "Your service request {ref} has been successfully submitted.", False, "View booking", "We'll review it and confirm shortly."),
    "request_received":    ("booking", "Request received", "We have received your request {ref} and it is under review.", False, "View booking", "You'll hear from us once it's confirmed."),
    "partner_assigned":    ("partner", "Partner assigned", "A service partner{who} has been assigned to your request {ref}.", False, "View booking", "They'll contact you or arrive as scheduled."),
    "partner_accepted":    ("partner", "Request accepted", "Your service request {ref} has been accepted by the partner{who}.", False, "View booking", "Your service will go ahead as planned."),
    "partner_rejected":    ("partner", "Request not accepted", "Your service request {ref} could not be accepted. We are arranging the next steps.", True, "View details", "Our team will assign another partner or contact you."),
    "booking_confirmed":   ("booking", "Booking confirmed", "Your service booking {ref} is confirmed.", False, "View booking", "We'll share the schedule soon."),
    "schedule_proposed":   ("schedule", "Schedule proposed", "A service schedule has been proposed for {ref}{when}. Please review the details.", True, "Confirm schedule", "Please confirm or ask for another time."),
    "schedule_confirmed":  ("schedule", "Service scheduled", "Your service {ref} has been scheduled successfully{when}.", False, "View booking", "Please keep the items ready on the day."),
    "schedule_changed":    ("schedule", "Schedule updated", "Your service schedule for {ref} has been updated{to}.", True, "View booking", "Please check the new time."),
    "schedule_postponed":  ("schedule", "Service postponed", "Your service {ref} has been postponed{to}. Please check the revised schedule.", True, "View booking", "We'll come on the new date."),
    "service_rescheduled": ("schedule", "Service rescheduled", "Your service {ref} has been rescheduled successfully{to}.", True, "View booking", "We'll come on the new date."),
    "partner_on_the_way":  ("partner", "Partner on the way", "Your assigned service partner{who} is on the way for {ref}.", True, "Track", "Please keep the items ready."),
    "partner_arrived":     ("partner", "Partner arrived", "Your service partner{who} has arrived at the service location for {ref}.", True, "View booking", "Please meet them at the location."),
    "service_started":     ("booking", "Service started", "Your requested service {ref} has started.", False, "View booking", "We'll let you know once it's done."),
    "wc_update":           ("collection", "Collection update", "{n}", False, "View collection", ""),
    "membership_update":   ("account", "Happiness Club", "{n}", False, "View membership", ""),
    "service_completed":   ("booking", "Service completed", "Your service {ref} has been completed successfully.", False, "View booking", "Your invoice or receipt will follow if applicable."),
    "service_cancelled":   ("booking", "Cancelled", "{ref} has been cancelled.{why}", True, "View details", "You can book or order again any time."),
    "service_skipped":     ("booking", "Pickup missed", "We couldn't complete the visit for {ref} today.{why}", True, "View booking", "Our team will reschedule it."),
    "action_required":     ("booking", "Action required", "Please take the required action to proceed with your service {ref}.{why}", True, "View details", "Your service is on hold until you respond."),
    "order_dispatched":    ("booking", "Order on the way", "Your order {ref} is out for delivery.", True, "View order", "Please keep your phone nearby."),
    "order_delivered":     ("booking", "Order delivered", "Your order {ref} has been delivered.", False, "View order", "Thanks for ordering with Rescigo."),
    "payment_initiated":   ("payment", "Payment started", "Payment of {amt} has been initiated{for_ref}.", False, "View payment", "We'll confirm once it goes through."),
    "payment_successful":  ("payment", "Payment successful", "Payment of {amt} was successful{for_ref}.{txn}", False, "View payment", "No further action needed."),
    "payment_failed":      ("payment", "Payment failed", "Payment of {amt} failed{for_ref}.{txn}", True, "Make payment", "Please try again to avoid service delays."),
    "payment_pending":     ("payment", "Payment pending", "Payment of {amt} is pending{for_ref}.", True, "Make payment", "Please complete the payment."),
    "payment_verification":("payment", "Payment under verification", "We're verifying your payment of {amt}{for_ref}.{txn}", False, "View payment", "We'll confirm once our team checks it."),
    "refund_initiated":    ("payment", "Refund initiated", "A refund of {amt} has been initiated{for_ref}.", False, "View wallet", "It usually takes 5–7 working days."),
    "refund_processed":    ("payment", "Refund processed", "Your refund of {amt} has been processed successfully{for_ref}.{txn}", False, "View wallet", "No further action needed."),
    "refund_rejected":     ("payment", "Refund not approved", "Your refund request of {amt} was not approved.{why}", True, "View wallet", "Contact customer care if you have questions."),
    "wallet_credited":     ("wallet", "Wallet credited", "{amt} has been added to your wallet.{bal}", False, "View wallet", "You can use it for your next payment."),
    "wallet_debited":      ("wallet", "Wallet debited", "{amt} has been used from your wallet{for_ref}.{bal}", False, "View wallet", "No further action needed."),
    "invoice_generated":   ("invoice", "Invoice generated", "Invoice {ref} for {amt} has been generated.", False, "Make payment", "Please pay by the due date."),
    "receipt_generated":   ("invoice", "Receipt generated", "Invoice {ref} for {amt} is now paid. Your receipt is ready.", False, "View receipt", "No further action needed."),
    "additional_charges":  ("invoice", "Additional charges added", "Additional charges of {amt} were added to invoice {ref}.", True, "Make payment", "Please review and pay the updated amount."),
    "payment_due_reminder":("invoice", "Payment due", "Payment of {amt} for invoice {ref} is due.", True, "Make payment", "Please pay now to keep your service active."),
    "broadcast":           ("promo", "Rescigo", "{n}", False, "Open", ""),
    "outstanding_reminder":("invoice", "Outstanding payment", "You have {amt} outstanding across {n} invoice(s).", True, "Make payment", "Please clear your dues to avoid service interruption."),
}

SR_STATUS_EVENT = {"APPROVED": "booking_confirmed", "QUOTED": "action_required", "SCHEDULED": "schedule_confirmed",
                   "IN_PROGRESS": "service_started", "COMPLETED": "service_completed", "CANCELLED": "service_cancelled",
                   "REJECTED": "partner_rejected"}
GENERIC_STATUS_EVENT = {"triaged": "request_received", "acknowledged": "request_received", "under_review": "request_received",
                        "assigned": "partner_assigned", "accepted": "partner_accepted", "confirmed": "booking_confirmed",
                        "approved": "booking_confirmed", "rejected": "partner_rejected", "declined": "partner_rejected",
                        "scheduled": "schedule_confirmed", "proposed": "schedule_proposed",
                        "en_route": "partner_on_the_way", "on_the_way": "partner_on_the_way", "arrived": "partner_arrived",
                        "in_progress": "service_started", "started": "service_started",
                        "dispatched": "order_dispatched", "out_for_delivery": "order_dispatched", "delivered": "order_delivered",
                        "completed": "service_completed", "done": "service_completed", "cancelled": "service_cancelled",
                        "skipped": "service_skipped", "payment_pending": "payment_pending", "awaiting_payment": "payment_pending"}
GIG_EVENT = {"accepted": "partner_accepted", "arrived": "partner_arrived", "en_route": "partner_on_the_way",
             "on_the_way": "partner_on_the_way", "rejected": "partner_rejected"}
TASK_EVENT = {"in_progress": "partner_on_the_way", "skipped": "service_skipped"}


def _inr(v) -> str:
    try:
        return f"₹{float(v):,.2f}".replace(".00", "")
    except (TypeError, ValueError):
        return "the amount"


def _d(v) -> str:
    if not v:
        return ""
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")[:19] if "T" in str(v) else str(v)[:10]).strftime("%d %b %Y")
    except ValueError:
        return str(v)[:10]


def build_message(event: str, ctx: dict) -> dict:
    cat, title, body, important, action, nxt = EVENTS[event]
    fill = {
        "ref": ctx.get("ref_no") or "",
        "who": f" ({ctx['who']})" if ctx.get("who") else "",
        "when": f" for {ctx['when']}" if ctx.get("when") else "",
        "to": f" to {ctx['when']}" if ctx.get("when") else "",
        "why": f" Reason: {ctx['why']}." if ctx.get("why") else "",
        "amt": _inr(ctx.get("amount")),
        "for_ref": f" for {ctx['for_ref']}" if ctx.get("for_ref") else "",
        "txn": f" Ref: {ctx['txn_ref']}." if ctx.get("txn_ref") else "",
        "bal": f" New balance {_inr(ctx['balance'])}." if ctx.get("balance") is not None else "",
        "n": ctx.get("n") or "",
    }
    text = body.format(**fill).replace("  ", " ").replace(" .", ".")
    if ctx.get("custom_title"):
        title, text = ctx["custom_title"], ctx.get("custom_body") or text
        important = ctx.get("important", important)
    return {"category": cat, "title": title, "body": text, "important": important,
            "action_label": action, "next_step": nxt,
            "action_required": event in ("action_required", "schedule_proposed", "payment_failed",
                                         "payment_pending", "payment_due_reminder", "outstanding_reminder",
                                         "additional_charges")}


async def notify_customer(*, tenant_id: str, customer_id: str, event: str, dedupe_key: str,
                          link: str, ref_type: str, ref_id: Optional[str] = None, extra: Optional[dict] = None, **ctx) -> Optional[dict]:
    """Store one alert (skips duplicates) and push it to the customer's devices."""
    if not customer_id or event not in EVENTS:
        return None
    msg = build_message(event, ctx)
    doc = {"id": new_id(), "tenant_id": tenant_id, "customer_id": customer_id, "event": event,
           "ref_type": ref_type, "ref_id": ref_id, "ref_no": ctx.get("ref_no"), "amount": ctx.get("amount"),
           "txn_ref": ctx.get("txn_ref"), "status_text": ctx.get("status_text"), "link": link,
           "dedupe_key": dedupe_key, "created_at": now_iso(), "read_at": None, "popup_shown_at": None,
           "push": {"status": "pending", "attempts": 0}, **msg, **(extra or {})}
    try:
        await db.customer_alerts.insert_one(doc)
    except DuplicateKeyError:
        return None
    doc.pop("_id", None)
    asyncio.create_task(deliver_push(doc))
    return doc


# ─── Push delivery (Firebase when set up, else standard browser push) ───
async def push_settings() -> dict:
    s = await db.push_settings.find_one({"_id": "customer_alerts"}) or {}
    if not s.get("vapid_public"):
        from py_vapid import Vapid01
        from cryptography.hazmat.primitives import serialization
        v = Vapid01()
        v.generate_keys()
        pub = v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        s = {"_id": "customer_alerts", "provider": s.get("provider") or "auto",
             "vapid_public": base64.urlsafe_b64encode(pub).decode().rstrip("="),
             "vapid_private_pem": v.private_pem().decode(), "created_at": now_iso()}
        await db.push_settings.update_one({"_id": "customer_alerts"}, {"$setOnInsert": s}, upsert=True)
        s = await db.push_settings.find_one({"_id": "customer_alerts"})
    return s


def sa_project_id() -> str:
    """project_id of the Firebase service account in use ('' when none)."""
    import os
    raw = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON")
    try:
        if raw:
            return json.loads(raw).get("project_id", "")
        path = os.environ.get("FIREBASE_SERVICE_ACCOUNT")
        if path and os.path.exists(path):
            return json.load(open(path)).get("project_id", "")
    except (ValueError, OSError):
        return ""
    return ""


def android_push_ready() -> bool:
    return bool(sa_project_id())


def firebase_ready() -> bool:
    """Web (browser) Firebase push: web keys must belong to the same project as the service account."""
    import os
    pid = sa_project_id()
    return bool(pid and os.environ.get("FIREBASE_WEB_API_KEY") and os.environ.get("FIREBASE_WEB_APP_ID")
                and os.environ.get("FIREBASE_PROJECT_ID", pid) == pid)


async def push_mode() -> str:
    p = (await push_settings()).get("provider") or "auto"
    if p == "browser":
        return "browser"
    return "firebase" if firebase_ready() else "browser"


def _webpush_send(sub: dict, payload: dict, private_pem: str) -> str:
    from pywebpush import webpush, WebPushException
    try:
        webpush(subscription_info=sub, data=json.dumps(payload), vapid_private_key=private_pem,
                vapid_claims={"sub": "mailto:support@rescigo.in"}, ttl=86400, headers={"Urgency": "high"})
        return "ok"
    except WebPushException as e:
        code = getattr(e.response, "status_code", None)
        return "gone" if code in (404, 410) else f"error {code or e}"
    except Exception as e:  # noqa: BLE001
        return f"error {e}"


class _SkipPhone(Exception):
    pass


async def deliver_push(alert: dict) -> None:
    payload = {"title": alert["title"], "body": alert["body"], "url": alert["link"], "alert_id": alert["id"], "kind": "alert",
               **({"image": alert["image_url"]} if alert.get("image_url") else {})}
    sent, errors = 0, []
    from push_broadcast_routes import phone_push_allowed
    allowed = await phone_push_allowed(alert)
    try:
        if not allowed:
            raise _SkipPhone
        from fcm_push_routes import _fcm_send_async
        if android_push_ready():
            tq = {"customer_id": alert["customer_id"]} if firebase_ready() else {"customer_id": alert["customer_id"], "platform": "android"}
            async for t in db.fcm_tokens.find(tq, {"_id": 0, "token": 1}):
                ok = await _fcm_send_async(t["token"], alert["title"], alert["body"],
                                           {"open_url": alert["link"], "kind": "alert", "alert_id": alert["id"],
                                            **({"image": alert["image_url"]} if alert.get("image_url") else {}),
                                            **({"channel": "rescigo_promo"} if alert.get("event") == "broadcast" else {})})
                sent += int(ok)
                if not ok:
                    errors.append("firebase send failed")
        s = await push_settings()
        async for sub in db.webpush_subscriptions.find({"customer_id": alert["customer_id"]}, {"_id": 0}):
            r = await asyncio.to_thread(_webpush_send, sub["subscription"], payload, s["vapid_private_pem"])
            if r == "ok":
                sent += 1
            elif r == "gone":
                await db.webpush_subscriptions.delete_one({"endpoint": sub["endpoint"]})
            else:
                errors.append(r[:120])
    except _SkipPhone:
        pass
    except Exception as e:  # noqa: BLE001
        errors.append(str(e)[:120])
    try:
        from whatsapp_gateway import send_alert_whatsapp
        if alert.get("push", {}).get("attempts", 0) == 0 and not alert.get("no_whatsapp"):  # only on the first delivery, never on push retries
            await send_alert_whatsapp(alert)
    except Exception as e:  # noqa: BLE001
        log.warning("whatsapp alert skipped: %s", e)
    status = "skipped" if not allowed else "sent" if sent else ("failed" if errors else "no_device")
    await db.customer_alerts.update_one({"id": alert["id"]}, {
        "$set": {"push.status": status, "push.sent_count": sent, "push.last_error": errors[0] if errors else None,
                 "push.last_try_at": now_iso(), **({"push.sent_at": now_iso()} if sent else {})},
        "$inc": {"push.attempts": 1}})


# ─── Watcher: snapshot diff over the real records ───
def _ctx_common(doc: dict) -> dict:
    return {"who": doc.get("assigned_staff_name") or doc.get("partner_name") or doc.get("nurse_name"),
            "when": _d(doc.get("scheduled_date") or doc.get("scheduled_at") or (doc.get("details") or {}).get("slot_date")
                       or doc.get("preferred_date") or doc.get("date"))}


def _status_events(old: dict, new: dict, mapping: dict, key="status") -> list:
    s = new.get(key)
    if old.get(key) == s or not s:
        return []
    ev = mapping.get(s) or mapping.get(str(s).lower())
    return [(ev, str(s))] if ev else []


def _sr_events(old, new, doc):
    out = _status_events(old, new, SR_STATUS_EVENT)
    if new.get("assigned_staff_id") and new.get("assigned_staff_id") != old.get("assigned_staff_id"):
        out.append(("partner_assigned", new["assigned_staff_id"]))
    o, n = old.get("scheduled_date"), new.get("scheduled_date")
    if o and n and o != n and new.get("status") not in ("CANCELLED", "COMPLETED"):
        out.append(("schedule_postponed" if str(n) > str(o) else "service_rescheduled", str(n)))
    elif o and n == o and old.get("scheduled_slot") and new.get("scheduled_slot") != old.get("scheduled_slot"):
        out.append(("schedule_changed", f"{n}:{new.get('scheduled_slot')}"))
    out += _status_events(old, new, GIG_EVENT, "gig_dispatch_state")
    if len(new.get("extra_charge_ids") or []) > len(old.get("extra_charge_ids") or []):
        out.append(("action_required", f"extra{len(new['extra_charge_ids'])}"))
    return out


def _generic_events(old, new, doc):
    out = _status_events(old, new, GENERIC_STATUS_EVENT)
    if new.get("payment_status") != old.get("payment_status") and new.get("payment_status") == "paid":
        out.append(("payment_successful", "paid"))
    for f in ("scheduled_at", "slot"):
        if old.get(f) and new.get(f) and old[f] != new[f]:
            out.append(("schedule_changed", str(new[f])))
    if new.get("assignee") and new.get("assignee") != old.get("assignee"):
        out.append(("partner_assigned", str(new["assignee"])))
    return out


def _invoice_events(old, new, doc):
    out, ps, ops = [], new.get("payment_status"), old.get("payment_status")
    if ps != ops:
        if ps in ("unpaid", "partial") and ops in (None, "draft"):
            out.append(("invoice_generated", "issued"))
        elif ps == "paid":
            out.append(("receipt_generated", "paid"))
    elif ps in ("unpaid", "partial") and (new.get("total") or 0) > (old.get("total") or 0) + 0.5:
        out.append(("additional_charges", f"{new.get('total')}|{round((new.get('total') or 0) - (old.get('total') or 0), 2)}"))
    if (new.get("due_reminder_count") or 0) > (old.get("due_reminder_count") or 0) and ps != "paid":
        out.append(("payment_due_reminder", str(new["due_reminder_count"])))
    return out


PAY_MAP = {"created": "payment_initiated", "pending": "payment_pending", "captured": "payment_successful",
           "paid": "payment_successful", "success": "payment_successful", "failed": "payment_failed",
           "refunded": "refund_processed", "pending_verification": "payment_verification",
           "approved": "payment_successful", "verified": "payment_successful", "rejected": "payment_failed"}
REFUND_MAP = {"pending": "refund_initiated", "requested": "refund_initiated", "initiated": "refund_initiated",
              "approved": "refund_initiated", "processed": "refund_processed", "paid": "refund_processed",
              "completed": "refund_processed", "refunded": "refund_processed", "rejected": "refund_rejected"}


def _sr_link(d):
    return f"/me/tracking/{d['id']}"


SOURCES = [
    {"coll": "service_requests", "ref_type": "service_request", "no": "request_no", "terminal": ["COMPLETED", "CANCELLED", "DELETED"],
     "fields": ["status", "scheduled_date", "scheduled_slot", "assigned_staff_id", "gig_dispatch_state", "extra_charge_ids"],
     "events": _sr_events, "create": "request_submitted", "link": _sr_link},
    {"coll": "health_service_requests", "ref_type": "health_request", "no": "hsr_no", "terminal": ["completed", "cancelled"],
     "fields": ["status", "scheduled_at", "assignee"], "events": _generic_events, "create": "request_submitted",
     "link": lambda d: "/me/my-bookings"},
    {"coll": "health_bookings", "ref_type": "health_booking", "no": "no", "terminal": ["completed", "cancelled"],
     "fields": ["status", "slot", "payment_status"], "events": _generic_events, "create": "request_submitted",
     "link": lambda d: "/me/health/bookings"},
    {"coll": "partner_orders", "ref_type": "order", "no": "order_no", "terminal": ["delivered", "cancelled"],
     "fields": ["status", "payment_status"], "events": _generic_events, "create": "request_submitted",
     "link": lambda d: "/me/orders"},
    {"coll": "bag_requests", "ref_type": "bag_request", "no": "request_no", "terminal": ["delivered", "cancelled", "rejected"],
     "fields": ["status", "payment_status"], "events": _generic_events, "create": "request_submitted",
     "link": lambda d: f"/me/requests?focus={d['id']}"},
    {"coll": "nurse_visits", "ref_type": "visit", "no": "visit_no", "terminal": ["completed", "cancelled"],
     "fields": ["status", "planned_time", "assignee"], "events": _generic_events, "create": "partner_assigned",
     "link": lambda d: "/me/my-bookings"},
    {"coll": "tasks", "ref_type": "service_request", "no": "service_request_no", "terminal": ["completed", "skipped"],
     "fields": ["status"], "events": lambda o, n, d: _status_events(o, n, TASK_EVENT), "create": None,
     "link": lambda d: f"/me/tracking/{d.get('service_request_id')}"},
    {"coll": "invoices", "ref_type": "invoice", "no": "invoice_no", "terminal": ["paid", "cancelled", "void"], "status_key": "payment_status",
     "fields": ["payment_status", "total", "due_reminder_count"], "events": _invoice_events, "create": None,
     "link": lambda d: "/me/dues"},
    {"coll": "payments", "ref_type": "payment", "no": None, "terminal": ["captured", "failed", "refunded", "orphan"],
     "fields": ["status"], "events": lambda o, n, d: _status_events(o, n, PAY_MAP), "create": "status",
     "status_map": PAY_MAP, "link": lambda d: "/me/dues"},
    {"coll": "manual_payments", "ref_type": "payment", "no": None, "terminal": ["approved", "verified", "rejected"],
     "fields": ["status"], "events": lambda o, n, d: _status_events(o, n, PAY_MAP), "create": "status",
     "status_map": PAY_MAP, "link": lambda d: "/me/dues"},
    {"coll": "customer_wallet_txns", "ref_type": "wallet", "no": None, "terminal": None,
     "fields": ["status"], "events": lambda o, n, d: [], "create": "wallet", "link": lambda d: "/me/wallet"},
    {"coll": "wallet_refund_requests", "ref_type": "refund", "no": "request_no", "terminal": ["paid", "processed", "completed", "rejected"],
     "fields": ["status"], "events": lambda o, n, d: _status_events(o, n, REFUND_MAP), "create": "status",
     "status_map": REFUND_MAP, "link": lambda d: "/me/wallet"},
    {"coll": "refunds", "ref_type": "refund", "no": "refund_no", "terminal": ["processed", "refunded", "rejected"],
     "fields": ["status"], "events": lambda o, n, d: _status_events(o, n, REFUND_MAP), "create": "status",
     "status_map": REFUND_MAP, "link": lambda d: "/me/wallet"},
]


_PROJ = ["id", "customer_id", "tenant_id", "created_at", "status", "payment_status", "invoice_no", "request_no", "total",
         "total_amount", "amount", "amount_paise", "quote_amount", "assigned_staff_name", "partner_name", "nurse_name",
         "scheduled_date", "scheduled_at", "details", "preferred_date", "date", "invoice_nos", "sr_nos", "razorpay_payment_id",
         "upi_txn_id", "txn_ref", "utr", "balance_after", "kind", "cancel_reason", "skip_reason", "reject_reason", "reason",
         "service_request_id", "assigned_to", "nurse_id", "provider_id", "partner_staff_id"]


def _fp(doc: dict, fields: list) -> dict:
    fp = {}
    for f in fields:
        if f == "assignee":
            fp[f] = doc.get("assigned_to") or doc.get("nurse_id") or doc.get("provider_id") or doc.get("partner_staff_id")
        elif f == "slot":
            det = doc.get("details") or {}
            fp[f] = f"{det.get('slot_date') or ''} {det.get('slot_time') or ''}".strip() or None
        elif f == "extra_charge_ids":
            fp[f] = list(doc.get(f) or [])
        else:
            fp[f] = doc.get(f)
    return fp


def _ctx_for(src: dict, doc: dict) -> dict:
    ctx = _ctx_common(doc)
    no = doc.get(src["no"]) if src["no"] else None
    ctx["ref_no"] = no or doc.get("invoice_no") or doc.get("request_no") or ""
    ctx["amount"] = doc.get("total") or doc.get("total_amount") or doc.get("amount") or doc.get("quote_amount")
    if src["coll"] == "payments" and doc.get("amount_paise") and not doc.get("amount"):
        ctx["amount"] = doc["amount_paise"] / 100
    nos = doc.get("invoice_nos") or doc.get("sr_nos") or ([doc["invoice_no"]] if doc.get("invoice_no") else [])
    if src["ref_type"] in ("payment", "wallet", "refund"):
        ctx["for_ref"] = ", ".join(nos[:3]) if nos else (doc.get("request_no") or "")
        ctx["txn_ref"] = doc.get("razorpay_payment_id") or doc.get("upi_txn_id") or doc.get("txn_ref") or doc.get("utr")
        ctx["ref_no"] = ctx["for_ref"] or ctx["txn_ref"] or ""
    if src["coll"] == "customer_wallet_txns":
        ctx["balance"] = doc.get("balance_after")
    ctx["why"] = doc.get("cancel_reason") or doc.get("skip_reason") or doc.get("reject_reason") or doc.get("reason")
    return ctx


WC_LEGACY = {"partner_assigned", "schedule_confirmed", "service_started", "service_completed", "partner_on_the_way",
             "partner_arrived", "service_skipped"}


async def _emit(src, doc, event, value):
    cid = doc.get("customer_id")
    if not cid or not event:
        return
    if src["coll"] in ("service_requests", "tasks") and event in WC_LEGACY:
        import wc_notify
        if (await wc_notify.get_config(doc.get("tenant_id")))["enabled"]:
            if src["coll"] == "service_requests" and event in ("partner_assigned", "schedule_confirmed"):
                await wc_notify.on_sr_assigned(doc.get("tenant_id"), doc.get("id"))
            elif src["coll"] == "service_requests" and event == "service_completed":
                await wc_notify.on_completed(doc.get("tenant_id"), doc.get("id"))
            return
    ctx = _ctx_for(src, doc)
    ctx["status_text"] = value
    if event == "additional_charges":
        ctx["amount"] = float(value.split("|")[1])
    ref_id = doc.get("service_request_id") if src["coll"] == "tasks" else doc.get("id")
    await notify_customer(tenant_id=doc.get("tenant_id"), customer_id=cid, event=event,
                          dedupe_key=f"{src['coll']}:{doc.get('id')}:{event}:{value}",
                          link=src["link"](doc), ref_type=src["ref_type"], ref_id=ref_id, **ctx)


async def _create_events(src, doc):
    c = src["create"]
    if c == "status":
        ev = src["status_map"].get(str(doc.get("status") or "").lower())
        return [(ev, f"new:{doc.get('status')}")] if ev else []
    if c == "wallet":
        amt = float(doc.get("amount") or 0)
        debit = amt < 0 or str(doc.get("kind") or "").startswith("debit")
        return [("wallet_debited" if debit else "wallet_credited", "new")]
    out = [(c, "new")] if c else []
    # Already beyond the first step when created (e.g. office books it as SCHEDULED)
    out += src["events"]({k: None for k in src["fields"]}, _fp(doc, src["fields"]), doc)
    # a new booking already carries its base charge rows; that isn't a customer action
    return [e for e in out if e[0] != "service_rescheduled" and not str(e[1]).startswith("extra")]


async def scan_once(seed: bool = False) -> int:
    emitted = 0
    cut = (datetime.now(timezone.utc) - timedelta(days=120)).isoformat()
    fresh = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
    for src in SOURCES:
        sk = src.get("status_key", "status")
        q = {"customer_id": {"$nin": [None, ""]}, "deleted_at": {"$in": [None]}}
        if src["terminal"]:
            q["$or"] = [{"created_at": {"$gte": cut}}, {sk: {"$nin": src["terminal"]}}]
        else:
            q["created_at"] = {"$gte": cut}
        proj = {"_id": 0, **{f: 1 for f in _PROJ}, **{f: 1 for f in src["fields"]}, **({src["no"]: 1} if src["no"] else {})}
        docs = await db[src["coll"]].find(q, proj).to_list(20000)
        if not docs:
            continue
        keys = [f"{src['coll']}:{d.get('id')}" for d in docs if d.get("id")]
        snaps = {}
        for i in range(0, len(keys), 2000):
            async for s in db.customer_alert_snaps.find({"_id": {"$in": keys[i:i + 2000]}}):
                snaps[s["_id"]] = s["fp"]
        ops = []
        for d in docs:
            if not d.get("id"):
                continue
            k = f"{src['coll']}:{d['id']}"
            fp = _fp(d, src["fields"])
            old = snaps.get(k)
            if old == fp:
                continue
            ops.append(UpdateOne({"_id": k}, {"$set": {"fp": fp, "at": now_iso()}}, upsert=True))
            if seed:
                continue
            if old is None:
                if str(d.get("created_at") or "") < fresh:
                    continue
                events = await _create_events(src, d)
            else:
                events = src["events"](old, fp, d)
            for ev, val in events:
                await _emit(src, d, ev, val)
                emitted += 1
        for i in range(0, len(ops), 1000):
            await db.customer_alert_snaps.bulk_write(ops[i:i + 1000], ordered=False)
    return emitted


async def outstanding_reminders() -> None:
    """Weekly nudge per customer with unpaid invoices."""
    week = datetime.now(timezone.utc).strftime("%G-W%V")
    rows = await db.invoices.aggregate([
        {"$match": {"payment_status": {"$in": ["unpaid", "partial"]}, "customer_id": {"$nin": [None, ""]}}},
        {"$group": {"_id": "$customer_id", "tenant_id": {"$first": "$tenant_id"},
                    "amt": {"$sum": {"$ifNull": ["$balance_due", "$total"]}}, "n": {"$sum": 1}}},
    ]).to_list(20000)
    for r in rows:
        if (r["amt"] or 0) <= 0:
            continue
        await notify_customer(tenant_id=r["tenant_id"], customer_id=r["_id"], event="outstanding_reminder",
                              dedupe_key=f"outstanding:{r['_id']}:{week}", link="/me/dues", ref_type="dues",
                              amount=round(r["amt"], 2), n=r["n"])


async def retry_failed_pushes() -> None:
    since = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    async for a in db.customer_alerts.find({"push.status": "failed", "push.attempts": {"$lt": 3},
                                            "created_at": {"$gte": since}}, {"_id": 0}).limit(100):
        await deliver_push(a)


async def _lock(name: str, seconds: int) -> bool:
    now = datetime.now(timezone.utc)
    try:  # someone else holding an unexpired lock makes the upsert collide
        await db.job_locks.find_one_and_update(
            {"_id": name, "until": {"$lt": now.isoformat()}},
            {"$set": {"until": (now + timedelta(seconds=seconds)).isoformat()}}, upsert=True)
        return True
    except DuplicateKeyError:
        return False


async def _loop():
    await db.customer_alerts.create_index("dedupe_key", unique=True)
    await db.customer_alerts.create_index([("customer_id", 1), ("created_at", -1)])
    await db.webpush_subscriptions.create_index("endpoint", unique=True)
    seeded = await db.migrations.find_one({"key": "customer_alerts_seeded"})
    if not seeded and await _lock("customer_alerts_scan", 120):
        await scan_once(seed=True)
        await db.migrations.update_one({"key": "customer_alerts_seeded"}, {"$set": {"at": now_iso()}}, upsert=True)
        await db.job_locks.update_one({"_id": "customer_alerts_scan"}, {"$set": {"until": now_iso()}})
    tick = 0
    while True:
        try:
            if await _lock("customer_alerts_scan", 12):
                await scan_once()
                if tick % 20 == 0:
                    await retry_failed_pushes()
                if tick % 240 == 0:
                    await outstanding_reminders()
                tick += 1
        except Exception as e:  # noqa: BLE001
            log.warning("customer alert scan failed: %s", e)
        await asyncio.sleep(15)


def start_watcher():
    asyncio.get_event_loop().create_task(_loop())
