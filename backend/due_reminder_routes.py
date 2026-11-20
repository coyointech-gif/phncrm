"""Bulk due reminders for unpaid invoices — WhatsApp (pre-filled chat queue), email, customer-app popup."""
from __future__ import annotations

import logging
import urllib.parse
from collections import defaultdict
from html import escape
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import audit, db, get_current_customer, new_id, now_iso, require_roles
from finance_routes import FINANCE_OPERATORS, _build_ebill_url, _public_base_url_for_tenant
from mgmt_email import EmailError, send_email
from pdf_service import fmt_dmy

log = logging.getLogger(__name__)
router = APIRouter(tags=["due-reminders"])
Channel = Literal["whatsapp", "email", "popup"]


class ReminderIn(BaseModel):
    invoice_ids: List[str] = Field(min_length=1, max_length=200)
    channels: List[Channel] = Field(min_length=1)
    note: str = Field("", max_length=300)


def _due(inv) -> float:
    if inv.get("payment_status") == "paid":
        return 0.0
    bd = inv.get("balance_due")
    return round(float(bd if bd is not None else inv.get("total") or 0), 2)


def _text(name, brand, lines, total, links, note):
    bills = "\n".join(f"• {no} dated {d}: ₹{amt:,.2f}" for no, d, amt in lines)
    pay = "\n".join(links)
    return (f"Dear {name},\n\nThis is a gentle reminder from {brand}. The following bill(s) are pending:\n{bills}\n"
            f"Total due: ₹{total:,.2f}\n\nView & pay online:\n{pay}\n" + (f"\n{note}\n" if note else "") +
            "\nIf you have already paid, please ignore this message. Thank you!")


def _html(name, brand, lines, total, links, note):
    rows = "".join(f'<tr><td style="padding:6px 8px;border-bottom:1px solid #eee">{escape(no)}</td><td style="padding:6px 8px;border-bottom:1px solid #eee">'
                   f'{escape(d)}</td><td style="padding:6px 8px;border-bottom:1px solid #eee;text-align:right">₹{amt:,.2f}</td></tr>' for no, d, amt in lines)
    btns = "".join(f'<a href="{escape(u)}" style="display:inline-block;margin:4px 6px 4px 0;padding:10px 18px;background:#D71920;color:#fff;'
                   f'border-radius:999px;text-decoration:none;font-weight:700">View &amp; pay {escape(no)}</a>' for (no, _, _), u in zip(lines, links))
    return (f'<!doctype html><html><body style="margin:0;background:#F7F8FA;font-family:Arial,sans-serif;color:#171A21">'
            f'<table role="presentation" width="100%"><tr><td align="center"><table role="presentation" width="100%" style="max-width:560px;background:#fff">'
            f'<tr><td style="background:#D71920;color:#fff;padding:18px 20px;font-weight:800;font-size:18px">{escape(brand)} · Payment reminder</td></tr>'
            f'<tr><td style="padding:20px"><p>Dear {escape(name)},</p><p>This is a gentle reminder that the following bill(s) are pending:</p>'
            f'<table role="presentation" width="100%" style="border-collapse:collapse;font-size:14px">{rows}'
            f'<tr><td colspan="2" style="padding:8px;font-weight:700">Total due</td><td style="padding:8px;text-align:right;font-weight:700">₹{total:,.2f}</td></tr></table>'
            f'<p style="margin-top:16px">{btns}</p>' + (f'<p>{escape(note)}</p>' if note else "") +
            '<p style="color:#717782;font-size:12px">If you have already paid, please ignore this email. Thank you!</p></td></tr></table></td></tr></table></body></html>')


@router.post("/finance/invoices/due-reminders")
async def send_due_reminders(body: ReminderIn, request: Request, user: dict = Depends(require_roles(*FINANCE_OPERATORS))):
    tid = user["tenant_id"]
    invs = await db.invoices.find({"tenant_id": tid, "id": {"$in": body.invoice_ids}},
                                  {"_id": 0, "id": 1, "invoice_no": 1, "date": 1, "total": 1, "balance_due": 1, "payment_status": 1,
                                   "status": 1, "customer_id": 1, "customer": 1}).to_list(200)
    skipped = [{"invoice_no": i["invoice_no"], "reason": "paid" if i.get("payment_status") == "paid" else "draft"}
               for i in invs if _due(i) <= 0 or "draft" in (i.get("status"), i.get("payment_status"))]
    found = {i["id"] for i in invs}
    skipped += [{"invoice_no": x, "reason": "not found"} for x in body.invoice_ids if x not in found]
    invs = [i for i in invs if _due(i) > 0 and "draft" not in (i.get("status"), i.get("payment_status"))]
    base = await _public_base_url_for_tenant(request, tid)
    brand = ((await db.tenants.find_one({"id": tid}, {"_id": 0, "name": 1})) or {}).get("name") or "Rescigo Health"
    groups = defaultdict(list)
    for i in invs:
        groups[i.get("customer_id") or f"inv:{i['id']}"].append(i)
    custs = {c["id"]: c for c in await db.customers.find({"tenant_id": tid, "id": {"$in": [k for k in groups if not k.startswith("inv:")]}},
                                                          {"_id": 0, "id": 1, "name": 1, "phone": 1, "email": 1, "customer_code": 1}).to_list(500)}
    results, now = [], now_iso()
    for cid, its in groups.items():
        c = {**(its[0].get("customer") or {}), **{k: v for k, v in (custs.get(cid) or {}).items() if v}}
        name = c.get("name") or "Customer"
        lines = [(i["invoice_no"], fmt_dmy(i.get("date")) if i.get("date") else "", _due(i)) for i in its]
        links = [_build_ebill_url(base, i["invoice_no"]) for i in its]
        total = round(sum(x[2] for x in lines), 2)
        r = {"customer_id": None if cid.startswith("inv:") else cid, "customer_name": name, "customer_code": c.get("customer_code"),
             "invoices": [x[0] for x in lines], "due": total, "channels": {}}
        msg = _text(name, brand, lines, total, links, body.note.strip())
        if "whatsapp" in body.channels:
            phone = "".join(ch for ch in (c.get("phone") or "") if ch.isdigit())
            if len(phone) == 10:
                phone = "91" + phone
            r["whatsapp_url"] = f"https://wa.me/{phone}?text={urllib.parse.quote(msg)}" if phone else None
            r["channels"]["whatsapp"] = "ready" if phone else "no phone"
        if "email" in body.channels:
            to = (c.get("email") or "").strip()
            if not to:
                r["channels"]["email"] = "no email"
            else:
                try:
                    await send_email(to=to, subject=f"{brand} · Payment reminder · ₹{total:,.2f} due",
                                     html=_html(name, brand, lines, total, links, body.note.strip()))
                    r["channels"]["email"] = "sent"
                except (EmailError, ValueError) as ex:
                    log.warning("due reminder email failed for %s: %s", cid, ex)
                    r["channels"]["email"] = f"failed: {str(ex)[:80]}"
        if "popup" in body.channels:
            if r["customer_id"]:
                await db.customer_popups.update_many({"tenant_id": tid, "customer_id": cid, "kind": "payment_due", "dismissed_at": None},
                                                     {"$set": {"dismissed_at": now, "superseded": True}})
                await db.customer_popups.insert_one({
                    "id": new_id(), "tenant_id": tid, "customer_id": cid, "kind": "payment_due", "title": "Payment reminder",
                    "body": f"₹{total:,.2f} is pending on {len(lines)} bill(s)." + (f" {body.note.strip()}" if body.note.strip() else ""),
                    "invoices": [{"invoice_no": no, "date": d, "due": amt, "ebill_url": u} for (no, d, amt), u in zip(lines, links)],
                    "amount": total, "created_at": now, "created_by": user["id"], "seen_at": None, "dismissed_at": None})
                r["channels"]["popup"] = "queued"
            else:
                r["channels"]["popup"] = "no customer account"
        sent = [k for k, v in r["channels"].items() if v in ("sent", "queued", "ready")]
        await db.invoices.update_many({"tenant_id": tid, "id": {"$in": [i["id"] for i in its]}}, {
            "$set": {"last_due_reminder_at": now}, "$inc": {"due_reminder_count": 1},
            "$push": {"due_reminders": {"$each": [{"at": now, "by": user.get("name") or user["id"], "channels": sent}], "$slice": -20}}})
        results.append(r)
    await audit(tid, user["id"], "finance.invoice.due_reminders", "", {"invoices": len(invs), "customers": len(results), "channels": body.channels})
    summary = {ch: sum(1 for r in results if r["channels"].get(ch) in ("sent", "queued", "ready")) for ch in body.channels}
    return {"customers": len(results), "invoices": len(invs), "skipped": skipped, "summary": summary, "results": results}


@router.get("/me/popups")
async def my_popups(c: dict = Depends(get_current_customer)):
    rows = await db.customer_popups.find({"tenant_id": c["tenant_id"], "customer_id": c["id"], "dismissed_at": None},
                                         {"_id": 0, "created_by": 0}).sort("created_at", -1).to_list(5)
    nos = [i["invoice_no"] for r in rows for i in r.get("invoices") or []]
    live = {i["invoice_no"]: _due(i) for i in await db.invoices.find(
        {"tenant_id": c["tenant_id"], "invoice_no": {"$in": nos}}, {"_id": 0, "invoice_no": 1, "payment_status": 1, "balance_due": 1, "total": 1}).to_list(100)}
    out, gone = [], []
    for r in rows:
        if r.get("kind") == "sr_scheduled":
            out.append(r)
            continue
        if r.get("kind") == "wallet_debit":
            due = round(sum(live.get(i["invoice_no"], 0) for i in r.get("invoices") or []), 2)
            r["balance_due"] = due
            r["invoices"] = [{**i, "due": live.get(i["invoice_no"], 0)} for i in r.get("invoices") or []]
            out.append(r)
            continue
        r["invoices"] = [{**i, "due": live[i["invoice_no"]]} for i in r.get("invoices") or [] if live.get(i["invoice_no"], 0) > 0]
        if not r["invoices"]:
            gone.append(r["id"])
            continue
        amt = round(sum(i["due"] for i in r["invoices"]), 2)
        if amt != r.get("amount"):
            r["amount"], r["body"] = amt, f"₹{amt:,.2f} is pending on {len(r['invoices'])} bill(s)."
        out.append(r)
    if gone:
        await db.customer_popups.update_many({"id": {"$in": gone}}, {"$set": {"dismissed_at": now_iso(), "action": "auto_paid"}})
    rows = out
    if rows:
        await db.customer_popups.update_many({"id": {"$in": [r["id"] for r in rows]}, "seen_at": None}, {"$set": {"seen_at": now_iso()}})
    return {"popups": rows}


class DismissIn(BaseModel):
    action: Optional[Literal["pay", "later"]] = "later"


@router.post("/me/popups/{pid}/dismiss")
async def dismiss_popup(pid: str, body: DismissIn, c: dict = Depends(get_current_customer)):
    r = await db.customer_popups.update_one({"id": pid, "tenant_id": c["tenant_id"], "customer_id": c["id"]},
                                            {"$set": {"dismissed_at": now_iso(), "action": body.action}})
    if not r.matched_count:
        raise HTTPException(404, "Not found")
    return {"ok": True}
