"""WhatsApp CRM core: settings, 2Factor/Cloud sending, conversations, auto events, signed document links."""
import asyncio
import base64
import hashlib
import hmac
import logging
import os
import re
import secrets
import time
from datetime import datetime, timedelta, timezone

import httpx

from core import db, now_iso, new_id

log = logging.getLogger("whatsapp_crm")
logging.getLogger("httpx").setLevel(logging.WARNING)  # 2Factor's path carries the key
TWOF_URL = "https://2factor.in/API/V1/{key}/ADDON_SERVICES/SEND/WHATSAPP"
DEFAULT_CLOUD = "https://api.2factor.in"
IST = timezone(timedelta(hours=5, minutes=30))
SESSION_MSG = ("Free-text replies and files need 2Factor's session-message access. Switch the connection type to "
               "'Cloud API compatible' in WhatsApp Settings once 2Factor enables it — approved templates still work.")

FIELD_LABELS = {
    "customer_name": "Customer name", "first_name": "First name", "phone": "Phone", "customer_id": "Customer ID",
    "mr_no": "MR number", "company": "Rescigo Health",
    "invoice_no": "Invoice number", "amount": "Invoice amount (₹)", "due_date": "Due date", "service_date": "Service date",
    "pay_link": "Payment link", "invoice_pdf": "Invoice PDF link",
    "request_no": "Pickup request no.", "pickup_date": "Pickup date", "pickup_slot": "Time slot", "staff_name": "Staff name",
    "address": "Address",
    "due_amount": "Total due (₹)", "bill_count": "Unpaid bills", "oldest_due_date": "Oldest due date", "days_overdue": "Days overdue",
    "document_type": "Document type", "ref_no": "Document number", "provider_name": "Doctor / lab name", "document_link": "Document link",
}
COMMON = ["customer_name", "first_name", "phone", "customer_id", "mr_no", "company"]
EVENTS = {
    "invoice": {"label": "New invoice", "hint": "Invoice PDF, amount and pay link when an invoice is created",
                "fields": COMMON + ["invoice_no", "amount", "due_date", "service_date", "pay_link", "invoice_pdf"]},
    "pickup": {"label": "Pickup / collection scheduled", "hint": "Date, slot, staff and address when a pickup is scheduled or changed",
               "fields": COMMON + ["request_no", "pickup_date", "pickup_slot", "staff_name", "address"]},
    "due": {"label": "Payment due reminders", "hint": "Before the due date, on the day, and every few days after",
            "fields": COMMON + ["due_amount", "bill_count", "oldest_due_date", "days_overdue", "pay_link"]},
    "membership": {"label": "Happiness Club membership", "hint": "Enrollment, renewal, payment and collection-day updates (turn each on in Membership settings)",
                   "fields": COMMON + ["membership_event", "plan_name", "member_no", "amount", "expiry_date", "message"]},
    "report": {"label": "Prescription / lab report ready", "hint": "Document link when a doctor finalises an Rx or a lab uploads a report",
               "fields": COMMON + ["document_type", "ref_no", "provider_name", "document_link"]},
}
SAMPLE = {"customer_name": "Anitha Kumar", "first_name": "Anitha", "phone": "9876543210", "customer_id": "RSG-C-00123",
          "mr_no": "MR0001234", "company": "Rescigo Health", "invoice_no": "RSG-INV-2026-000123", "amount": "1,180.00",
          "due_date": "20 Dec 2026", "service_date": "13 Dec 2026", "pay_link": "https://rzp.io/l/sample",
          "invoice_pdf": "https://rescigo.in/api/ebill/RSG-INV-2026-000123/pdf", "request_no": "SR-000456",
          "pickup_date": "15 Dec 2026", "pickup_slot": "9 AM – 12 PM", "staff_name": "Rahul", "address": "TC 12/345, Kowdiar",
          "due_amount": "2,360.00", "bill_count": "2", "oldest_due_date": "01 Dec 2026", "days_overdue": "12",
          "document_type": "Prescription", "ref_no": "ERX-00042", "provider_name": "Dr. Meera Nair",
          "document_link": "https://rescigo.in/api/public/wa-doc/sample"}
_bg: set = set()
_indexed = False


def spawn(coro):
    t = asyncio.create_task(coro)
    _bg.add(t)
    t.add_done_callback(_bg.discard)
    return t


def wa_phone(p) -> str:
    d = re.sub(r"\D", "", str(p or ""))
    return "91" + d[-10:] if len(d) >= 10 else ""


def auth_headers(s: dict, key: str) -> dict:
    # 2Factor's Cloud-API proxy takes the key in an `apikey` header; Meta's Graph API uses a bearer token
    return {"apikey": key} if "2factor.in" in (s.get("cloud_base") or DEFAULT_CLOUD) else {"Authorization": f"Bearer {key}"}


def creds() -> dict:
    return {"key": os.environ.get("TWOFACTOR_WA_API_KEY", ""), "waba": os.environ.get("TWOFACTOR_WA_WABA_ID", ""),
            "phone_id": os.environ.get("TWOFACTOR_WA_PHONE_NUMBER_ID", "")}


def _default_auto() -> dict:
    return {"master": False, "events": {k: {"on": False, "template_id": None, "mapping": []} for k in EVENTS},
            "due": {"before_days": 3, "after_every_days": 7, "hour": 10}}


async def _ensure_indexes():
    global _indexed
    if _indexed:
        return
    _indexed = True
    await db.wa_messages.create_index([("tenant_id", 1), ("dedupe", 1)], unique=True,
                                      partialFilterExpression={"dedupe": {"$type": "string"}})
    await db.wa_messages.create_index([("conversation_id", 1), ("created_at", 1)])
    await db.wa_messages.create_index("provider_ref")
    await db.wa_conversations.create_index([("tenant_id", 1), ("phone", 1)], unique=True)


async def get_settings(tid: str) -> dict:
    await _ensure_indexes()
    s = await db.wa_settings.find_one({"tenant_id": tid}, {"_id": 0}) or {}
    if not s.get("webhook_token"):
        s["webhook_token"] = secrets.token_urlsafe(24)
        await db.wa_settings.update_one({"tenant_id": tid}, {"$set": {"tenant_id": tid, "webhook_token": s["webhook_token"]}}, upsert=True)
    auto = _default_auto()
    saved = s.get("auto") or {}
    auto["master"] = bool(saved.get("master"))
    for k in EVENTS:
        auto["events"][k].update((saved.get("events") or {}).get(k) or {})
    auto["due"].update(saved.get("due") or {})
    return {"mode": "cloud", "sender": "", "cloud_base": DEFAULT_CLOUD, **s, "auto": auto}


def session_supported(s: dict) -> bool:
    return s.get("mode") == "cloud"


def session_open(conv: dict) -> bool:
    li = (conv or {}).get("last_inbound_at")
    return bool(li) and datetime.fromisoformat(li) > datetime.now(timezone.utc) - timedelta(hours=24)


class WaError(Exception):
    pass


def render(body: str, values: list) -> str:
    return re.sub(r"\{\{\s*(\d+)\s*\}\}", lambda m: str(values[int(m.group(1)) - 1]) if 0 < int(m.group(1)) <= len(values) else m.group(0), body or "")


def build_vars(mapping: list, data: dict, tpl: dict = None) -> list:
    out = []
    for k in mapping or []:
        k = str(k or "")
        out.append(k[5:] if k.startswith("text:") else str(data.get(k, "") or "-"))
    if tpl:
        n = int(tpl.get("var_count") or 0)
        out = (out + ["-"] * n)[:n] if len(out) < n else out
        for i, x in enumerate(tpl.get("extras") or []):
            if len(out) <= n + i or out[n + i] in ("", "-"):
                if x["kind"] == "button":
                    links = [data.get(k) for k in ("pay_link", "document_link", "invoice_pdf") if data.get(k)]
                    links += [v for v in data.values() if isinstance(v, str) and v.startswith("http") and v not in links]
                    dflt = next((v for v in links if x.get("base") and v.startswith(x["base"])), links[0] if links else None)
                else:
                    dflt = data.get("first_name") or data.get("name")
                out = (out + [""] * (n + i + 1))[:max(len(out), n + i + 1)]
                out[n + i] = str(dflt or "-")
    return out


def parse_components(components: list) -> dict:
    """Header-text blank, link-button blanks and unsupported buttons from a Meta template definition."""
    extras, unsupported = [], None
    for c in components or []:
        t = str(c.get("type") or "").upper()
        if t == "HEADER" and str(c.get("format") or "").upper() == "TEXT" and "{{" in (c.get("text") or ""):
            extras.append({"kind": "header", "label": "Header blank {{1}}"})
        if t == "BUTTONS":
            for i, b in enumerate(c.get("buttons") or []):
                bt = str(b.get("type") or "").upper()
                if bt == "URL" and "{{" in (b.get("url") or ""):
                    extras.append({"kind": "button", "index": i, "base": b["url"].split("{{")[0], "label": f"Button '{b.get('text') or 'link'}' link"})
                elif bt == "COPY_CODE":
                    extras.append({"kind": "copy_code", "index": i, "label": f"Button '{b.get('text') or 'code'}' code"})
                elif bt in ("ORDER_DETAILS", "FLOW", "CATALOG", "MPM", "OTP"):
                    unsupported = bt
    return {"extras": extras, "unsupported_button": unsupported}


def _json(r):
    try:
        return r.json() if r.content else {}
    except ValueError:
        return {}


async def ensure_parsed(s: dict, template: dict) -> dict:
    """Templates synced before button support: read their components from Meta once and store the blanks."""
    c = creds()
    if not template or "extras" in template or s.get("mode") != "cloud" or not (c["key"] and c["waba"]):
        return template
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=6.0)) as hx:
            r = await hx.get(f"{(s.get('cloud_base') or DEFAULT_CLOUD).rstrip('/')}/{c['waba']}/message_templates",
                             params={"name": template["name"], "limit": 20}, headers=auth_headers(s, c["key"]))
        row = next((t for t in _json(r).get("data") or [] if t.get("name") == template["name"]
                    and (t.get("language") or "en") == (template.get("language") or "en")), None)
    except httpx.HTTPError:
        return template
    parsed = parse_components(row.get("components")) if row else {"extras": [], "unsupported_button": None}
    if template.get("id"):
        await db.wa_templates.update_one({"id": template["id"]}, {"$set": parsed})
    return {**template, **parsed}


async def provider_send(s: dict, to: str, *, template=None, values=None, text=None, doc=None) -> str:
    c = creds()
    if not c["key"]:
        raise WaError("WhatsApp is not connected — add the 2Factor API key in WhatsApp Settings")
    if not to:
        raise WaError("No valid WhatsApp number")
    if template and template.get("status") and template["status"] != "APPROVED":
        raise WaError(f"Template '{template['name']}' is {template['status'].lower()} — only Meta-approved templates can be sent")
    values = values or []
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=6.0)) as hx:
            if s.get("mode") == "cloud":
                if not c["phone_id"]:
                    raise WaError("Phone Number ID is missing in WhatsApp Settings")
                p = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to}
                if template:
                    comps = []
                    ht = template.get("header_type")
                    if doc and ht in ("document", "image"):
                        media = {"link": doc["url"], **({"filename": doc.get("name") or "document.pdf"} if ht == "document" else {})}
                        comps.append({"type": "header", "parameters": [{"type": ht, ht: media}]})
                    if ht in ("document", "image") and not doc:
                        raise WaError(f"Template '{template['name']}' has a {ht} header — it can only be sent with a file attached")
                    if template.get("unsupported_button"):
                        raise WaError(f"Template '{template['name']}' has an unsupported '{template['unsupported_button'].replace('_', ' ').lower()}' button, which needs WhatsApp Payments set up at Meta. Recreate it with a 'Visit website' link button instead.")
                    n = int(template.get("var_count") or 0)
                    extras = template.get("extras") or []
                    ev = list(values[n:]) + [""] * len(extras)
                    for i, x in enumerate(extras):
                        if x["kind"] == "header":
                            comps.append({"type": "header", "parameters": [{"type": "text", "text": str(ev[i] or "-")[:60]}]})
                    if n:
                        comps.append({"type": "body", "parameters": [{"type": "text", "text": str(v)[:1000] or "-"} for v in (list(values[:n]) + ["-"] * n)[:n]]})
                    for i, x in enumerate(extras):
                        v = str(ev[i] or "").strip()
                        if x["kind"] == "button":
                            base = x.get("base") or ""
                            if not v or v == "-":
                                raise WaError(f"Template '{template['name']}' needs a link for its button — map it in WhatsApp CRM → Auto messages")
                            if base and not v.startswith(base) and v.startswith("http"):
                                raise WaError(f"Template '{template['name']}' button only accepts links starting with {base} — map a matching link or recreate the button as {{{{1}}}} on its own")
                            v = v[len(base):] if base and v.startswith(base) else v
                            comps.append({"type": "button", "sub_type": "url", "index": str(x["index"]), "parameters": [{"type": "text", "text": v[:2000]}]})
                        elif x["kind"] == "copy_code":
                            comps.append({"type": "button", "sub_type": "copy_code", "index": str(x["index"]), "parameters": [{"type": "coupon_code", "coupon_code": (v or "-")[:15]}]})
                    p.update(type="template", template={"name": template["name"], "language": {"code": template.get("language") or "en"}, "components": comps})
                elif doc:
                    p.update(type="document", document={"link": doc["url"], "filename": doc.get("name") or "document.pdf", **({"caption": text[:1000]} if text else {})})
                else:
                    p.update(type="text", text={"preview_url": True, "body": text[:4096]})
                base = (s.get("cloud_base") or DEFAULT_CLOUD).rstrip("/")
                r = await hx.post(f"{base}/{c['phone_id']}/messages", json=p, headers=auth_headers(s, c["key"]))
                data = _json(r)
                if r.status_code in (401, 403):
                    raise WaError("WhatsApp rejected the API key — update it in WhatsApp Settings")
                if r.status_code == 429:
                    raise WaError("WhatsApp rate limit reached — try again shortly")
                if not r.is_success:
                    err = data.get("error")
                    msg = (err.get("error_user_msg") or err.get("message")) if isinstance(err, dict) else (err or data.get("message"))
                    raise WaError(f"WhatsApp: {msg or ('HTTP %s' % r.status_code)}"[:220])
                return str(((data.get("messages") or [{}])[0]).get("id") or "")
            if not template:
                raise WaError(SESSION_MSG)
            sender = re.sub(r"\D", "", s.get("sender") or "")
            if not sender:
                raise WaError("Add the WhatsApp sender number in WhatsApp Settings")
            p = {"From": sender, "To": to, "TemplateName": template["name"]}
            p.update({f"VAR{i}": str(v)[:500] for i, v in enumerate(values, 1)})
            r = await hx.post(TWOF_URL.replace("{key}", c["key"]), json=p)
            data = _json(r)
            if not r.is_success or data.get("Status") != "Success":
                raise WaError(f"2Factor: {data.get('Details') or ('HTTP %s' % r.status_code)}"[:220])
            return str(data.get("Details") or "")
    except httpx.HTTPError:
        raise WaError("WhatsApp provider unreachable — try again shortly") from None


async def lookup_contact(tid: str, phone: str) -> dict:
    d = phone[-10:]
    rx = {"$regex": f"{d}$"}
    c = await db.customers.find_one({"tenant_id": tid, "phone": rx, "status": {"$ne": "deleted"}},
                                    {"_id": 0, "id": 1, "name": 1, "customer_code": 1, "mr_no": 1})
    if c:
        return {"contact_type": "customer", "contact_id": c["id"], "name": c.get("name"), "contact_code": c.get("customer_code"), "mr_no": c.get("mr_no")}
    p = await db.service_partners.find_one({"tenant_id": tid, "phone": rx}, {"_id": 0, "id": 1, "name": 1, "subcategory": 1})
    if p:
        return {"contact_type": "partner", "contact_id": p["id"], "name": p.get("name"), "partner_kind": p.get("subcategory")}
    lead = await db.leads.find_one({"tenant_id": tid, "phone": rx}, {"_id": 0, "id": 1, "name": 1})
    if lead:
        return {"contact_type": "lead", "contact_id": lead["id"], "name": lead.get("name")}
    return {"contact_type": "unknown", "contact_id": None}


async def upsert_conv(tid: str, phone: str, name: str = None) -> dict:
    conv = await db.wa_conversations.find_one({"tenant_id": tid, "phone": phone}, {"_id": 0})
    if conv:
        return conv
    info = await lookup_contact(tid, phone)
    conv = {"id": new_id(), "tenant_id": tid, "phone": phone, "status": "open", "unread": 0, "opted_out": False,
            "created_at": now_iso(), "last_message_at": now_iso(), **info, "name": info.get("name") or name or f"+{phone}"}
    try:
        await db.wa_conversations.insert_one(dict(conv))
    except Exception:  # noqa: BLE001 — concurrent insert
        conv = await db.wa_conversations.find_one({"tenant_id": tid, "phone": phone}, {"_id": 0})
    return conv


async def store_msg(conv: dict, direction: str, **f) -> dict:
    m = {"id": new_id(), "tenant_id": conv["tenant_id"], "conversation_id": conv["id"], "phone": conv["phone"],
         "direction": direction, "created_at": now_iso(), **f}
    await db.wa_messages.insert_one(dict(m))
    preview = (f.get("body") or f.get("doc_name") or f.get("type") or "")[:120]
    upd = {"$set": {"last_message_at": m["created_at"], "last_preview": preview, "last_direction": direction}}
    if direction == "in":
        upd["$set"].update(last_inbound_at=m["created_at"], status="open")
        upd["$inc"] = {"unread": 1}
    await db.wa_conversations.update_one({"id": conv["id"]}, upd)
    return m


async def send_message(tid: str, phone: str, *, template=None, values=None, text=None, doc=None, user=None,
                       auto=False, event=None, broadcast_id=None, dedupe=None, name=None, conv=None):
    phone = wa_phone(phone)
    if dedupe and await db.wa_messages.find_one({"tenant_id": tid, "dedupe": dedupe}, {"_id": 1}):
        return None
    s = await get_settings(tid)
    conv = conv or (await upsert_conv(tid, phone, name) if phone else None)
    body = render(template.get("body"), values or []) if template else (text or "")
    fields = {"type": "template" if template else ("document" if doc else "text"), "body": body,
              "template_name": (template or {}).get("name"), "values": values or [], "doc_url": (doc or {}).get("url"),
              "doc_name": (doc or {}).get("name"), "status": "queued", "auto": auto, "event": event,
              "broadcast_id": broadcast_id, "sent_by_id": (user or {}).get("id"),
              "sent_by_name": "Auto" if auto else (user or {}).get("name") or (user or {}).get("email") or ("Broadcast" if broadcast_id else None),
              **({"dedupe": dedupe} if dedupe else {})}
    try:
        m = await store_msg(conv, "out", **fields) if conv else None
    except Exception as e:  # noqa: BLE001 — duplicate dedupe key
        if "duplicate key" in str(e):
            return None
        raise
    if not m:
        m = {"id": new_id(), "tenant_id": tid, "conversation_id": None, "phone": phone, "direction": "out",
             "created_at": now_iso(), **fields, "status": "failed", "error": "No valid WhatsApp number"}
        await db.wa_messages.insert_one(dict(m))
        return m
    try:
        if template and "extras" not in template:
            template = await ensure_parsed(s, template)
            n = int(template.get("var_count") or 0)
            urls = [v for v in (values or []) if str(v).startswith("http")]
            for x in template.get("extras") or []:
                if x["kind"] == "button" and len(values or []) <= n and urls:
                    values = list(values or []) + [urls[0]]
        ref = await provider_send(s, phone, template=template, values=values, text=text, doc=doc)
        upd = {"status": "sent", "provider_ref": ref, "sent_at": now_iso()}
    except WaError as e:
        upd = {"status": "failed", "error": str(e)}
    await db.wa_messages.update_one({"id": m["id"]}, {"$set": upd})
    m.update(upd)
    return m


async def log_skip(tid: str, event: str, phone: str, reason: str, name: str = None, dedupe: str = None):
    doc = {"id": new_id(), "tenant_id": tid, "conversation_id": None, "phone": wa_phone(phone), "direction": "out",
           "type": "template", "auto": True, "event": event, "status": "skipped", "error": reason, "name": name,
           "sent_by_name": "Auto", "created_at": now_iso()}
    if dedupe:
        doc["dedupe"] = "skip:" + dedupe
    try:
        await db.wa_messages.insert_one(doc)
    except Exception:  # noqa: BLE001 — already logged
        pass


async def customer_fields(cust: dict) -> dict:
    nm = cust.get("name") or "Customer"
    return {"customer_name": nm, "first_name": nm.split(" ")[0], "phone": cust.get("phone") or "",
            "customer_id": cust.get("customer_code") or (cust.get("id") or "")[:8], "mr_no": cust.get("mr_no") or "-",
            "company": "Rescigo Health"}


async def fire_event(tid: str, event: str, cust: dict, data: dict, dedupe: str):
    """Sends an automatic template if the master + event switches are on. Never raises."""
    try:
        s = await get_settings(tid)
        ev = s["auto"]["events"][event]
        if not s["auto"]["master"] or not ev.get("on"):
            return
        phone, name = cust.get("phone"), cust.get("name")
        if cust.get("wa_auto_off"):
            return await log_skip(tid, event, phone, "Customer opted out of automatic WhatsApp", name, dedupe)
        if not wa_phone(phone):
            return await log_skip(tid, event, phone, "No valid phone number", name, dedupe)
        tpl = await db.wa_templates.find_one({"id": ev.get("template_id"), "tenant_id": tid}, {"_id": 0})
        if not tpl:
            return await log_skip(tid, event, phone, "No template chosen for this message", name, dedupe)
        all_data = {**await customer_fields(cust), **data}
        doc = {"url": data["_doc_url"], "name": data.get("_doc_name")} if data.get("_doc_url") and tpl.get("header_type") in ("document", "image") else None
        await send_message(tid, phone, template=tpl, values=build_vars(ev.get("mapping"), all_data, tpl), doc=doc,
                           auto=True, event=event, dedupe=dedupe, name=name)
    except Exception as e:  # noqa: BLE001
        log.warning("whatsapp auto %s failed: %s", event, e)


# ---------- signed public document links ----------
def _sig(payload: str) -> str:
    return hmac.new(os.environ["JWT_SECRET"].encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]


def sign_doc(kind: str, *parts: str, days: int = 30) -> str:
    payload = ":".join([kind, *parts, str(int(time.time()) + days * 86400)])
    return base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=") + "." + _sig(payload)


def verify_doc(token: str):
    try:
        b, sig = token.split(".", 1)
        payload = base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)).decode()
    except Exception:  # noqa: BLE001
        return None
    if not hmac.compare_digest(_sig(payload), sig):
        return None
    parts = payload.split(":")
    if int(parts[-1]) < time.time():
        return None
    return parts[:-1]


def public_base() -> str:
    return os.environ["PUBLIC_APP_URL"].rstrip("/")


def doc_link(kind: str, *parts: str, days: int = 30) -> str:
    return f"{public_base()}/api/public/wa-doc/{sign_doc(kind, *parts, days=days)}"


# ---------- event hooks (called from existing flows; never raise) ----------
def _dmy(v) -> str:
    try:
        return datetime.fromisoformat(str(v)[:10]).strftime("%d %b %Y")
    except ValueError:
        return str(v or "-")


async def invoice_data(inv: dict) -> dict:
    from invoice_prepaid import payable
    amount = round(payable(inv), 2)
    link = inv.get("payment_link_url")
    if amount > 0 and inv.get("payment_status") != "paid":
        try:
            from invoice_paylink_routes import _pay_link
            link = (await _pay_link(None, inv["tenant_id"], inv)).get("payment_link_url") or link
        except Exception as e:  # noqa: BLE001
            log.info("wa pay link fallback %s: %s", inv.get("invoice_no"), e)
    ebill = inv.get("ebill_url") or f"{public_base()}/ebill/{inv['invoice_no']}"
    pdf = f"{(inv.get('ebill_base_url') or public_base()).rstrip('/')}/api/ebill/{inv['invoice_no']}/pdf"
    return {"invoice_no": inv["invoice_no"], "amount": f"{amount:,.2f}", "due_date": _dmy(inv.get("due_date")),
            "service_date": _dmy(inv.get("service_date") or inv.get("date")), "pay_link": link or ebill,
            "invoice_pdf": pdf, "_doc_url": pdf, "_doc_name": f"{inv['invoice_no']}.pdf"}


async def _cust(tid: str, cid: str) -> dict:
    return await db.customers.find_one({"id": cid, "tenant_id": tid}, {"_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1,
                                                                        "mr_no": 1, "wa_auto_off": 1, "address": 1}) or {}


async def _on_invoice(iid: str):
    inv = await db.invoices.find_one({"id": iid}, {"_id": 0})
    if not inv or not inv.get("invoice_no") or inv.get("status") in ("draft", "cancelled", "void"):
        return
    cust = (await _cust(inv["tenant_id"], inv["customer_id"])) if inv.get("customer_id") else {}
    cust = cust or {"name": (inv.get("customer") or {}).get("name"), "phone": (inv.get("customer") or {}).get("phone")}
    await fire_event(inv["tenant_id"], "invoice", cust, await invoice_data(inv), f"inv:{iid}")


def on_invoice_created(iid: str):
    spawn(_on_invoice(iid))


async def pickup_data(sr: dict, cust: dict) -> dict:
    snap = sr.get("customer_snapshot") or {}
    return {"request_no": sr.get("request_no") or "-", "pickup_date": _dmy(sr.get("scheduled_date")),
            "pickup_slot": sr.get("scheduled_slot") or "-", "staff_name": sr.get("assigned_staff_name") or "Rescigo team",
            "address": (snap.get("address") or cust.get("address") or "-")[:200]}


async def _on_pickup(rid: str):
    sr = await db.service_requests.find_one({"id": rid}, {"_id": 0})
    if not sr or not sr.get("customer_id"):
        return
    cust = await _cust(sr["tenant_id"], sr["customer_id"])
    key = f"pickup:{rid}:{sr.get('scheduled_date')}:{sr.get('scheduled_slot')}:{sr.get('assigned_staff_id')}"
    await fire_event(sr["tenant_id"], "pickup", cust, await pickup_data(sr, cust), key)


def on_pickup_scheduled(rid: str):
    spawn(_on_pickup(rid))


async def rx_data(e: dict) -> dict:
    url = doc_link("rx", e["id"])
    return {"document_type": "Prescription", "ref_no": e.get("rx_no") or "-", "provider_name": e.get("doctor_name") or "your doctor",
            "document_link": url, "_doc_url": url, "_doc_name": f"{e.get('rx_no') or 'prescription'}.pdf"}


async def lab_data(b: dict, rid: str) -> dict:
    url = doc_link("lab", b["id"], rid)
    return {"document_type": "Lab report", "ref_no": b.get("no") or "-", "provider_name": b.get("partner_name") or "the lab",
            "document_link": url, "_doc_url": url, "_doc_name": f"{b.get('no') or 'lab'}-report.pdf"}


async def _on_rx(eid: str):
    e = await db.e_prescriptions.find_one({"id": eid}, {"_id": 0})
    if e and e.get("customer_id"):
        await fire_event(e["tenant_id"], "report", await _cust(e["tenant_id"], e["customer_id"]), await rx_data(e), f"rx:{eid}")


async def _on_lab(bid: str, rid: str):
    b = await db.health_bookings.find_one({"id": bid}, {"_id": 0})
    if b and b.get("customer_id"):
        await fire_event(b["tenant_id"], "report", await _cust(b["tenant_id"], b["customer_id"]), await lab_data(b, rid), f"lab:{bid}:{rid}")


def on_rx_final(eid: str):
    spawn(_on_rx(eid))


def on_lab_report(bid: str, rid: str):
    spawn(_on_lab(bid, rid))


async def _on_paid(tid: str, iid: str, amount: float):
    inv = await db.invoices.find_one({"id": iid, "tenant_id": tid}, {"_id": 0, "invoice_no": 1, "customer_id": 1, "customer": 1})
    if not inv:
        return
    phone = wa_phone(((await _cust(tid, inv["customer_id"])) if inv.get("customer_id") else {}).get("phone") or (inv.get("customer") or {}).get("phone"))
    conv = phone and await db.wa_conversations.find_one({"tenant_id": tid, "phone": phone}, {"_id": 0})
    if conv:
        await store_msg(conv, "note", type="system", body=f"Payment received for {inv['invoice_no']} · ₹{amount:,.2f}. Thank you!",
                        status="note", sent_by_name="System")


def on_invoice_paid(tid: str, iid: str, amount: float):
    spawn(_on_paid(tid, iid, amount))
