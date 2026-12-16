"""WhatsApp CRM: inbox, quick actions, settings, templates, auto messages, dashboard, webhook, signed docs, cron."""
import asyncio
import hmac
import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import List, Literal, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from core import db, require_roles, now_iso, new_id, audit
import whatsapp_core as W

router = APIRouter(prefix="/crm/whatsapp", tags=["whatsapp-crm"])
public_router = APIRouter(prefix="/public", tags=["whatsapp-public"])
STAFF = require_roles("superadmin", "admin", "manager", "office_staff", "office")
SUPER = require_roles("superadmin")
_RANK = {"queued": 0, "sent": 1, "delivered": 2, "read": 3}


def _uname(u: dict) -> str:
    return u.get("name") or u.get("email") or "Staff"


async def _conv(tid: str, cid: str) -> dict:
    c = await db.wa_conversations.find_one({"id": cid, "tenant_id": tid}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Chat not found")
    return c


async def _tpl(tid: str, tpl_id: str) -> dict:
    t = await db.wa_templates.find_one({"id": tpl_id, "tenant_id": tid}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Template not found")
    return t


def _check(m):
    if m is None:
        raise HTTPException(409, "Already sent")
    if m.get("status") == "failed":
        raise HTTPException(400, m.get("error") or "Send failed")
    return m


# ================= settings =================
def _public_settings(s: dict) -> dict:
    c = W.creds()
    return {"mode": s["mode"], "sender": s.get("sender") or "", "cloud_base": s.get("cloud_base") or W.DEFAULT_CLOUD,
            "key_set": bool(c["key"]), "waba_set": bool(c["waba"]), "phone_id_set": bool(c["phone_id"]),
            "waba_hint": ("••••" + c["waba"][-4:]) if len(c["waba"]) > 4 else "",
            "phone_id_hint": ("••••" + c["phone_id"][-4:]) if len(c["phone_id"]) > 4 else "",
            "webhook_url": f"{W.public_base()}/api/public/whatsapp/webhook/{s['webhook_token']}",
            "verify_token": s["webhook_token"], "last_webhook_at": s.get("last_webhook_at"),
            "two_way_live": bool(s.get("first_inbound_at")), "first_inbound_at": s.get("first_inbound_at"),
            "session_supported": W.session_supported(s), "last_test": s.get("last_test"), "updated_at": s.get("updated_at"),
            "ai_suggest": s.get("ai_suggest", True)}


@router.get("/settings")
async def get_settings(user: dict = Depends(SUPER)):
    tid = user["tenant_id"]
    s = await W.get_settings(tid)
    events = await db.wa_webhook_events.find({"tenant_id": tid}, {"_id": 0}).sort("at", -1).to_list(10)
    return {**_public_settings(s), "recent_webhooks": events}


class SettingsIn(BaseModel):
    mode: Optional[Literal["2factor", "cloud"]] = None
    sender: Optional[str] = Field(None, max_length=20)
    cloud_base: Optional[str] = Field(None, max_length=200, pattern=r"^https://[A-Za-z0-9.\-]+(/[A-Za-z0-9._\-/]*)?$")


@router.put("/settings")
async def save_settings(body: SettingsIn, user: dict = Depends(SUPER)):
    tid = user["tenant_id"]
    patch = {k: v.strip() for k, v in body.model_dump(exclude_none=True).items()}
    patch.update(updated_at=now_iso(), updated_by=user["id"])
    await db.wa_settings.update_one({"tenant_id": tid}, {"$set": patch}, upsert=True)
    await audit(tid, user["id"], "whatsapp.settings.update", "wa_settings", meta={k: patch[k] for k in patch if k in ("mode", "sender", "cloud_base")})
    return _public_settings(await W.get_settings(tid))


@router.get("/settings/check")
async def check_connection(user: dict = Depends(SUPER)):
    s, c = await W.get_settings(user["tenant_id"]), W.creds()
    if s["mode"] != "cloud":
        raise HTTPException(400, "Switch the connection type to 'Cloud API compatible' to check the number")
    if not (c["key"] and c["phone_id"]):
        raise HTTPException(400, "Add the API key and Phone Number ID first")
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=6.0)) as hx:
            r = await hx.get(f"{(s.get('cloud_base') or W.DEFAULT_CLOUD).rstrip('/')}/{c['phone_id']}", headers=W.auth_headers(s, c["key"]))
    except httpx.HTTPError:
        raise HTTPException(502, "WhatsApp provider unreachable") from None
    d = W._json(r)
    if not r.is_success:
        return {"ok": False, "message": "The provider rejected the key or Phone Number ID" if r.status_code in (401, 403) else f"HTTP {r.status_code}"}
    return {"ok": True, "verified_name": d.get("verified_name"), "number": d.get("display_phone_number"),
            "quality": d.get("quality_rating"), "status": d.get("code_verification_status"), "platform": d.get("platform_type")}


@router.post("/templates/sync")
async def sync_templates(user: dict = Depends(SUPER)):
    tid = user["tenant_id"]
    s, c = await W.get_settings(tid), W.creds()
    if s["mode"] != "cloud" or not (c["key"] and c["waba"]):
        raise HTTPException(400, "Needs the Cloud API compatible connection, API key and WABA ID")
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=6.0)) as hx:
            r = await hx.get(f"{(s.get('cloud_base') or W.DEFAULT_CLOUD).rstrip('/')}/{c['waba']}/message_templates",
                             params={"limit": 200}, headers=W.auth_headers(s, c["key"]))
    except httpx.HTTPError:
        raise HTTPException(502, "WhatsApp provider unreachable") from None
    if not r.is_success:
        raise HTTPException(502, f"Could not read templates (HTTP {r.status_code})")
    added = updated = approved = 0
    for t in W._json(r).get("data") or []:
        if not t.get("name"):
            continue
        comps = {x.get("type"): x for x in t.get("components") or []}
        fmt = str((comps.get("HEADER") or {}).get("format") or "").upper()
        body = (comps.get("BODY") or {}).get("text") or ""
        doc = {"name": t["name"], "language": t.get("language") or "en", "category": str(t.get("category") or "utility").lower(),
               "header_type": {"DOCUMENT": "document", "IMAGE": "image"}.get(fmt, "none"), "body": body,
               "var_count": _var_count(body), "provider_id": t.get("id"), "synced_at": now_iso(),
               "status": str(t.get("status") or "").upper() or None, "rejected_reason": t.get("rejected_reason"),
               **W.parse_components(t.get("components"))}
        if doc["category"] not in ("utility", "marketing", "authentication"):
            doc["category"] = "utility"
        res = await db.wa_templates.update_one({"tenant_id": tid, "name": doc["name"], "language": doc["language"]},
                                               {"$set": doc, "$setOnInsert": {"id": new_id(), "tenant_id": tid, "created_at": now_iso(), "created_by": user["id"]}}, upsert=True)
        added += bool(res.upserted_id)
        updated += bool(res.modified_count)
        approved += doc["status"] == "APPROVED"
    await audit(tid, user["id"], "whatsapp.template.sync", "wa_templates", meta={"added": added, "updated": updated})
    return {"added": added, "updated": updated, "total_approved": approved}


@router.post("/settings/rotate-webhook")
async def rotate_webhook(user: dict = Depends(SUPER)):
    import secrets
    await db.wa_settings.update_one({"tenant_id": user["tenant_id"]}, {"$set": {"webhook_token": secrets.token_urlsafe(24)}}, upsert=True)
    await audit(user["tenant_id"], user["id"], "whatsapp.webhook.rotate", "wa_settings")
    return _public_settings(await W.get_settings(user["tenant_id"]))


class TestIn(BaseModel):
    phone: str = Field(min_length=10, max_length=20)
    template_id: str
    values: List[str] = Field(default_factory=list, max_length=20)


@router.post("/settings/test")
async def test_send(body: TestIn, user: dict = Depends(SUPER)):
    tid = user["tenant_id"]
    tpl = await _tpl(tid, body.template_id)
    m = await W.send_message(tid, body.phone, template=tpl, values=W.build_vars([f"text:{v}" for v in body.values] if body.values else ["first_name"] * tpl.get("var_count", 0), W.SAMPLE, tpl), user=user)
    res = {"ok": m.get("status") == "sent", "message": "Test sent — check the phone" if m.get("status") == "sent" else m.get("error"), "at": now_iso()}
    await db.wa_settings.update_one({"tenant_id": tid}, {"$set": {"last_test": res}})
    await audit(tid, user["id"], "whatsapp.test_send", tpl["name"], meta={"ok": res["ok"]})
    return res


# ================= templates =================
class TemplateIn(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9_]{1,100}$")
    language: str = Field("en", pattern=r"^[a-zA-Z_]{2,10}$")
    category: Literal["utility", "marketing", "authentication"] = "utility"
    header_type: Literal["none", "document", "image"] = "none"
    body: str = Field(min_length=1, max_length=1024)


def _var_count(body: str) -> int:
    return max([int(x) for x in re.findall(r"\{\{\s*(\d+)\s*\}\}", body)] or [0])


@router.get("/templates")
async def list_templates(user: dict = Depends(STAFF)):
    rows = await db.wa_templates.find({"tenant_id": user["tenant_id"]}, {"_id": 0}).sort("name", 1).to_list(300)
    if any("extras" not in t and t.get("provider_id") for t in rows):
        s = await W.get_settings(user["tenant_id"])
        rows = [await W.ensure_parsed(s, t) if "extras" not in t and t.get("provider_id") else t for t in rows]
    return rows


@router.post("/templates")
async def add_template(body: TemplateIn, user: dict = Depends(SUPER)):
    tid = user["tenant_id"]
    if await db.wa_templates.find_one({"tenant_id": tid, "name": body.name, "language": body.language}):
        raise HTTPException(400, "A template with this name and language already exists")
    doc = {"id": new_id(), "tenant_id": tid, **body.model_dump(), "var_count": _var_count(body.body), "created_at": now_iso(), "created_by": user["id"]}
    await db.wa_templates.insert_one(dict(doc))
    await audit(tid, user["id"], "whatsapp.template.add", body.name)
    doc.pop("_id", None)
    return doc


class ButtonIn(BaseModel):
    type: Literal["QUICK_REPLY", "URL", "PHONE_NUMBER"]
    text: str = Field(min_length=1, max_length=25)
    url: Optional[str] = Field(None, max_length=2000, pattern=r"^https://")
    phone_number: Optional[str] = Field(None, max_length=20)


class SubmitIn(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9_]{1,100}$")
    language: str = Field("en", pattern=r"^[a-zA-Z_]{2,10}$")
    category: Literal["utility", "marketing"] = "utility"
    header_text: Optional[str] = Field(None, max_length=60)
    body: str = Field(min_length=1, max_length=1024)
    examples: List[str] = Field(default_factory=list, max_length=20)
    footer: Optional[str] = Field(None, max_length=60)
    buttons: List[ButtonIn] = Field(default_factory=list, max_length=3)


@router.post("/templates/submit")
async def submit_template(body: SubmitIn, user: dict = Depends(SUPER)):
    tid = user["tenant_id"]
    s, c = await W.get_settings(tid), W.creds()
    if s["mode"] != "cloud" or not (c["key"] and c["waba"]):
        raise HTTPException(400, "Needs the 2Factor WhatsApp API connection with API key and WABA ID")
    n = _var_count(body.body)
    nums = sorted({int(x) for x in re.findall(r"\{\{\s*(\d+)\s*\}\}", body.body)})
    if nums != list(range(1, n + 1)):
        raise HTTPException(400, "Number the blanks in order: {{1}}, {{2}}, {{3}}…")
    if len(body.examples) < n or any(not e.strip() for e in body.examples[:n]):
        raise HTTPException(400, f"Give a sample value for each of the {n} blanks — Meta needs them to review")
    if await db.wa_templates.find_one({"tenant_id": tid, "name": body.name, "language": body.language}):
        raise HTTPException(400, "A template with this name and language already exists")
    comps = []
    if body.header_text and body.header_text.strip():
        comps.append({"type": "HEADER", "format": "TEXT", "text": body.header_text.strip()})
    b = {"type": "BODY", "text": body.body}
    if n:
        b["example"] = {"body_text": [[e.strip() for e in body.examples[:n]]]}
    comps.append(b)
    if body.footer and body.footer.strip():
        comps.append({"type": "FOOTER", "text": body.footer.strip()})
    if body.buttons:
        btns = []
        for x in body.buttons:
            if x.type == "URL" and not x.url:
                raise HTTPException(400, "A link button needs its https:// address")
            if x.type == "PHONE_NUMBER" and not re.fullmatch(r"\+?\d{10,15}", x.phone_number or ""):
                raise HTTPException(400, "A call button needs a phone number with country code")
            btns.append({"type": x.type, "text": x.text, **({"url": x.url} if x.type == "URL" else {}),
                         **({"phone_number": x.phone_number} if x.type == "PHONE_NUMBER" else {})})
        comps.append({"type": "BUTTONS", "buttons": btns})
    payload = {"name": body.name, "language": body.language, "category": body.category.upper(), "components": comps}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=6.0)) as hx:
            r = await hx.post(f"{(s.get('cloud_base') or W.DEFAULT_CLOUD).rstrip('/')}/{c['waba']}/message_templates",
                              json=payload, headers=W.auth_headers(s, c["key"]))
    except httpx.HTTPError:
        raise HTTPException(502, "WhatsApp provider unreachable — try again") from None
    d = W._json(r)
    if not r.is_success:
        err = d.get("error") if isinstance(d.get("error"), dict) else {}
        raise HTTPException(400, f"Meta didn't accept it: {err.get('error_user_msg') or err.get('message') or ('HTTP %s' % r.status_code)}"[:300])
    doc = {"id": new_id(), "tenant_id": tid, "name": body.name, "language": body.language, "category": body.category,
           "header_type": "none", "body": body.body, "var_count": n, "provider_id": d.get("id"),
           "status": str(d.get("status") or "PENDING").upper(), "submitted": payload, **W.parse_components(comps), "created_at": now_iso(), "created_by": user["id"]}
    await db.wa_templates.insert_one(dict(doc))
    await audit(tid, user["id"], "whatsapp.template.submit", body.name, meta={"status": doc["status"]})
    doc.pop("_id", None)
    return doc


@router.put("/templates/{tpl_id}")
async def edit_template(tpl_id: str, body: TemplateIn, user: dict = Depends(SUPER)):
    tid = user["tenant_id"]
    await _tpl(tid, tpl_id)
    await db.wa_templates.update_one({"id": tpl_id}, {"$set": {**body.model_dump(), "var_count": _var_count(body.body), "updated_at": now_iso()}})
    await audit(tid, user["id"], "whatsapp.template.edit", body.name)
    return await _tpl(tid, tpl_id)


@router.delete("/templates/{tpl_id}")
async def delete_template(tpl_id: str, user: dict = Depends(SUPER)):
    tid = user["tenant_id"]
    t = await _tpl(tid, tpl_id)
    await db.wa_templates.delete_one({"id": tpl_id})
    await audit(tid, user["id"], "whatsapp.template.delete", t["name"])
    return {"ok": True}


# ================= automatic messages =================
@router.get("/auto")
async def get_auto(user: dict = Depends(SUPER)):
    s = await W.get_settings(user["tenant_id"])
    return {"auto": s["auto"], "events": W.EVENTS, "labels": W.FIELD_LABELS}


class EventCfg(BaseModel):
    on: bool = False
    template_id: Optional[str] = None
    mapping: List[str] = Field(default_factory=list, max_length=20)


class DueCfg(BaseModel):
    before_days: int = Field(3, ge=0, le=30)
    after_every_days: int = Field(7, ge=1, le=60)
    hour: int = Field(10, ge=6, le=21)


class AutoIn(BaseModel):
    master: bool
    events: dict
    due: DueCfg


@router.put("/auto")
async def save_auto(body: AutoIn, user: dict = Depends(SUPER)):
    tid = user["tenant_id"]
    evs = {}
    for k in W.EVENTS:
        cfg = EventCfg(**(body.events.get(k) or {}))
        if cfg.on and not cfg.template_id:
            raise HTTPException(400, f"Choose a template for '{W.EVENTS[k]['label']}' before switching it on")
        evs[k] = cfg.model_dump()
    await db.wa_settings.update_one({"tenant_id": tid}, {"$set": {"auto": {"master": body.master, "events": evs, "due": body.due.model_dump()}}}, upsert=True)
    await audit(tid, user["id"], "whatsapp.auto.update", "wa_settings", meta={"master": body.master, "on": [k for k, v in evs.items() if v["on"]]})
    return await get_auto(user)


class PreviewIn(BaseModel):
    event: str
    template_id: str
    mapping: List[str] = Field(default_factory=list, max_length=20)
    phone: Optional[str] = None


@router.post("/auto/preview")
async def auto_preview(body: PreviewIn, user: dict = Depends(SUPER)):
    tpl = await _tpl(user["tenant_id"], body.template_id)
    return {"text": W.render(tpl["body"], W.build_vars(body.mapping, W.SAMPLE)), "header_type": tpl.get("header_type")}


@router.post("/auto/test")
async def auto_test(body: PreviewIn, user: dict = Depends(SUPER)):
    if not body.phone:
        raise HTTPException(400, "Enter a phone number")
    tid = user["tenant_id"]
    tpl = await _tpl(tid, body.template_id)
    m = await W.send_message(tid, body.phone, template=tpl, values=W.build_vars(body.mapping, W.SAMPLE, tpl), user=user, event=body.event)
    await audit(tid, user["id"], "whatsapp.auto.test", body.event, meta={"status": m.get("status")})
    return {"ok": m.get("status") == "sent", "message": "Test sent" if m.get("status") == "sent" else m.get("error")}


@router.get("/log")
async def auto_log(event: Optional[str] = None, status: Optional[str] = None, user: dict = Depends(STAFF)):
    q = {"tenant_id": user["tenant_id"], "auto": True}
    if event:
        q["event"] = event
    if status:
        q["status"] = status
    rows = await db.wa_messages.find(q, {"_id": 0, "values": 0}).sort("created_at", -1).to_list(300)
    names = {c["id"]: c.get("name") for c in await db.wa_conversations.find(
        {"id": {"$in": list({r.get("conversation_id") for r in rows if r.get("conversation_id")})}}, {"_id": 0, "id": 1, "name": 1}).to_list(300)}
    for r in rows:
        r["name"] = r.get("name") or names.get(r.get("conversation_id"))
    return rows


class OptOutIn(BaseModel):
    off: bool


@router.get("/customers/{cid}/auto-optout")
async def get_optout(cid: str, user: dict = Depends(STAFF)):
    c = await db.customers.find_one({"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0, "wa_auto_off": 1})
    if c is None:
        raise HTTPException(404, "Customer not found")
    return {"off": bool(c.get("wa_auto_off"))}


@router.put("/customers/{cid}/auto-optout")
async def set_optout(cid: str, body: OptOutIn, user: dict = Depends(STAFF)):
    r = await db.customers.update_one({"id": cid, "tenant_id": user["tenant_id"]}, {"$set": {"wa_auto_off": body.off}})
    if not r.matched_count:
        raise HTTPException(404, "Customer not found")
    await audit(user["tenant_id"], user["id"], "whatsapp.customer.auto_optout", cid, meta={"off": body.off})
    return {"off": body.off}


# ================= inbox =================
@router.get("/unread-count")
async def unread_count(user: dict = Depends(STAFF)):
    return {"count": await db.wa_conversations.count_documents({"tenant_id": user["tenant_id"], "unread": {"$gt": 0}})}


@router.get("/conversations")
async def conversations(status: str = "all", q: Optional[str] = None, user: dict = Depends(STAFF)):
    f = {"tenant_id": user["tenant_id"]}
    if status == "unread":
        f["unread"] = {"$gt": 0}
    elif status in ("open", "closed"):
        f["status"] = status
    if q and q.strip():
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        f["$or"] = [{"name": rx}, {"phone": rx}, {"mr_no": rx}, {"contact_code": rx}]
    return await db.wa_conversations.find(f, {"_id": 0}).sort("last_message_at", -1).to_list(300)


@router.get("/conversations/{cid}")
async def conversation(cid: str, user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    c = await _conv(tid, cid)
    msgs = await db.wa_messages.find({"conversation_id": cid, "tenant_id": tid}, {"_id": 0}).sort("created_at", -1).to_list(300)
    if c.get("unread"):
        await db.wa_conversations.update_one({"id": cid}, {"$set": {"unread": 0}})
    s = await W.get_settings(tid)
    return {"conversation": {**c, "unread": 0}, "messages": msgs[::-1], "session_open": W.session_open(c),
            "session_supported": W.session_supported(s)}


class SuggestIn(BaseModel):
    hint: Optional[str] = Field(None, max_length=300)


@router.post("/conversations/{cid}/suggest")
async def suggest_reply(cid: str, body: SuggestIn, user: dict = Depends(STAFF)):
    from whatsapp_ai import suggest
    tid = user["tenant_id"]
    await _conv(tid, cid)
    try:
        text = await suggest(tid, cid, (body.hint or "").strip() or None)
    except Exception as e:  # noqa: BLE001
        W.log.warning("wa suggest failed: %s", e)
        msg = str(e)
        raise HTTPException(402 if "budget" in msg.lower() else 503,
                            "Rigo's AI balance is used up — top up the Universal Key" if "budget" in msg.lower() else "Rigo couldn't write a suggestion right now — try again") from None
    if not text:
        raise HTTPException(400, "Nothing to reply to yet — the customer hasn't sent a text message")
    return {"text": text}


class AiToggleIn(BaseModel):
    on: bool


@router.put("/settings/ai-suggest")
async def set_ai_suggest(body: AiToggleIn, user: dict = Depends(SUPER)):
    await db.wa_settings.update_one({"tenant_id": user["tenant_id"]}, {"$set": {"ai_suggest": body.on}}, upsert=True)
    await audit(user["tenant_id"], user["id"], "whatsapp.ai_suggest", "wa_settings", meta={"on": body.on})
    return {"on": body.on}


class ReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=4096)


@router.post("/conversations/{cid}/reply")
async def reply(cid: str, body: ReplyIn, user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    c = await _conv(tid, cid)
    if not W.session_supported(await W.get_settings(tid)):
        raise HTTPException(400, W.SESSION_MSG)
    if not W.session_open(c):
        raise HTTPException(400, "More than 24 hours since the customer's last message — send an approved template instead")
    m = _check(await W.send_message(tid, c["phone"], text=body.text.strip(), user=user, conv=c))
    await audit(tid, user["id"], "whatsapp.reply", cid)
    return m


class TemplateSendIn(BaseModel):
    template_id: str
    values: List[str] = Field(default_factory=list, max_length=20)
    doc_url: Optional[str] = Field(None, max_length=600, pattern=r"^https://")


@router.post("/conversations/{cid}/template")
async def send_template(cid: str, body: TemplateSendIn, user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    c = await _conv(tid, cid)
    tpl = await _tpl(tid, body.template_id)
    if len(body.values) < tpl.get("var_count", 0):
        raise HTTPException(400, f"Fill all {tpl['var_count']} blanks")
    doc = {"url": body.doc_url, "name": "document.pdf"} if body.doc_url else None
    m = _check(await W.send_message(tid, c["phone"], template=tpl, values=body.values, doc=doc, user=user, conv=c))
    await audit(tid, user["id"], "whatsapp.template_send", cid, meta={"template": tpl["name"]})
    return m


class StatusIn(BaseModel):
    status: Literal["open", "closed"]


@router.post("/conversations/{cid}/status")
async def set_status(cid: str, body: StatusIn, user: dict = Depends(STAFF)):
    await _conv(user["tenant_id"], cid)
    await db.wa_conversations.update_one({"id": cid}, {"$set": {"status": body.status, "status_by": _uname(user), "status_at": now_iso()}})
    return {"ok": True}


class LinkIn(BaseModel):
    kind: Literal["customer", "partner"]
    id: str


@router.post("/conversations/{cid}/link")
async def link_contact(cid: str, body: LinkIn, user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    await _conv(tid, cid)
    if body.kind == "customer":
        x = await db.customers.find_one({"id": body.id, "tenant_id": tid}, {"_id": 0, "id": 1, "name": 1, "customer_code": 1, "mr_no": 1})
        info = x and {"contact_type": "customer", "contact_id": x["id"], "name": x.get("name"), "contact_code": x.get("customer_code"), "mr_no": x.get("mr_no")}
    else:
        x = await db.service_partners.find_one({"id": body.id, "tenant_id": tid}, {"_id": 0, "id": 1, "name": 1, "subcategory": 1})
        info = x and {"contact_type": "partner", "contact_id": x["id"], "name": x.get("name"), "partner_kind": x.get("subcategory")}
    if not info:
        raise HTTPException(404, "Record not found")
    await db.wa_conversations.update_one({"id": cid}, {"$set": info})
    await audit(tid, user["id"], "whatsapp.link_contact", cid, meta={"kind": body.kind, "id": body.id})
    return await _conv(tid, cid)


class LeadIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    notes: str = Field("", max_length=1000)


@router.post("/conversations/{cid}/lead")
async def save_lead(cid: str, body: LeadIn, user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    c = await _conv(tid, cid)
    phone = c["phone"][-10:]
    lead = await db.leads.find_one({"tenant_id": tid, "phone": {"$regex": f"{phone}$"}}, {"_id": 0, "id": 1, "name": 1})
    if not lead:
        lead = {"id": new_id(), "tenant_id": tid, "name": body.name.strip(), "phone": phone, "email": None, "source": "whatsapp",
                "location": None, "notes": body.notes, "status": "new", "next_followup_date": None, "assigned_to": None,
                "created_by": user["id"], "created_at": now_iso()}
        await db.leads.insert_one(dict(lead))
        await audit(tid, user["id"], "crm.lead.create", lead["id"], meta={"source": "whatsapp"})
    await db.wa_conversations.update_one({"id": cid}, {"$set": {"contact_type": "lead", "contact_id": lead["id"], "name": lead["name"]}})
    return await _conv(tid, cid)


class TicketIn(BaseModel):
    issue: str = Field(min_length=3, max_length=2000)
    priority: Literal["low", "medium", "high"] = "medium"


@router.post("/conversations/{cid}/ticket")
async def raise_ticket(cid: str, body: TicketIn, user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    c = await _conv(tid, cid)
    seq = (await db.ticket_sequence.find_one_and_update({"tenant_id": tid}, {"$inc": {"seq": 1}}, upsert=True, return_document=True)).get("seq", 1)
    cust_id = c["contact_id"] if c.get("contact_type") == "customer" else None
    doc = {"id": new_id(), "tenant_id": tid, "ticket_no": f"TKT-{seq:06d}", "customer_id": cust_id, "customer_name": c.get("name"),
           "phone": c["phone"][-10:], "issue": body.issue, "priority": body.priority, "status": "open", "source": "whatsapp",
           "mood": "normal", "email": None, "assigned_to": [], "assigned_to_names": [], "tags": [], "is_walkin": not cust_id,
           "wa_conversation_id": cid, "created_by": user["id"], "created_by_name": _uname(user), "created_at": now_iso(),
           "activity_log": [{"at": now_iso(), "by": user["id"], "by_name": _uname(user), "kind": "create", "from": None, "to": None,
                             "note": f"Created from WhatsApp chat · priority {body.priority}"}]}
    await db.tickets.insert_one(dict(doc))
    await audit(tid, user["id"], "crm.ticket.create", doc["ticket_no"], meta={"source": "whatsapp"})
    await W.store_msg(c, "note", type="system", body=f"Ticket {doc['ticket_no']} raised by {_uname(user)}", status="note", sent_by_name=_uname(user))
    return {"ticket_no": doc["ticket_no"], "id": doc["id"]}


@router.get("/contacts/search")
async def contact_search(q: str, user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    q = q.strip()
    if len(q) < 2:
        return []
    rx = {"$regex": re.escape(q), "$options": "i"}
    out = []
    async for c in db.customers.find({"tenant_id": tid, "$or": [{"name": rx}, {"phone": rx}, {"customer_code": rx}, {"mr_no": rx}]},
                                     {"_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1, "mr_no": 1}).limit(10):
        out.append({"kind": "customer", **c})
    async for p in db.service_partners.find({"tenant_id": tid, "$or": [{"name": rx}, {"phone": rx}]},
                                            {"_id": 0, "id": 1, "name": 1, "phone": 1, "subcategory": 1}).limit(8):
        out.append({"kind": "partner", **p})
    return out


# ----- side panel -----
async def _customer_panel(tid: str, cid: str) -> dict:
    from customer_due_link_routes import _unpaid
    from invoice_prepaid import payable
    c = await db.customers.find_one({"id": cid, "tenant_id": tid}, {"_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1, "mr_no": 1,
                                                                     "address": 1, "ward_id": 1, "zone_id": 1, "package_id": 1, "service_status": 1,
                                                                     "status": 1, "wa_auto_off": 1})
    if not c:
        return {}
    ward = c.get("ward_id") and await db.locations.find_one({"id": c["ward_id"]}, {"_id": 0, "name": 1})
    zone = c.get("zone_id") and await db.health_zones.find_one({"id": c["zone_id"]}, {"_id": 0, "name": 1})
    pkg = c.get("package_id") and await db.packages.find_one({"id": c["package_id"]}, {"_id": 0, "name": 1})
    unpaid = await _unpaid(tid, cid)
    invs = await db.invoices.find({"tenant_id": tid, "customer_id": cid, "status": {"$nin": ["draft", "cancelled", "void", "deleted"]}},
                                  {"_id": 0, "id": 1, "invoice_no": 1, "total": 1, "payment_status": 1, "date": 1, "balance_due": 1}).sort("created_at", -1).to_list(5)
    today = datetime.now(W.IST).date().isoformat()
    pickups = await db.service_requests.find({"tenant_id": tid, "customer_id": cid, "status": "SCHEDULED", "scheduled_date": {"$gte": today}},
                                             {"_id": 0, "id": 1, "request_no": 1, "scheduled_date": 1, "scheduled_slot": 1, "assigned_staff_name": 1}).sort("scheduled_date", 1).to_list(5)
    rx = await db.e_prescriptions.find({"tenant_id": tid, "customer_id": cid}, {"_id": 0, "id": 1, "rx_no": 1, "doctor_name": 1, "created_at": 1,
                                                                              "medicines": 1, "tests": 1}).sort("created_at", -1).to_list(5)
    labs = []
    async for b in db.health_bookings.find({"tenant_id": tid, "customer_id": cid, "type": "lab", "reports.0": {"$exists": True}},
                                           {"_id": 0, "id": 1, "no": 1, "partner_name": 1, "reports.id": 1, "reports.uploaded_at": 1}).sort("created_at", -1).limit(5):
        r = (b.get("reports") or [])[-1]
        labs.append({"booking_id": b["id"], "report_id": r["id"], "no": b.get("no"), "lab": b.get("partner_name"), "at": r.get("uploaded_at")})
    return {"kind": "customer", **{k: c.get(k) for k in ("id", "name", "phone", "customer_code", "mr_no", "address", "service_status", "status")},
            "auto_off": bool(c.get("wa_auto_off")), "ward": (ward or {}).get("name"), "health_zone": (zone or {}).get("name"),
            "plan": (pkg or {}).get("name"), "due_amount": round(sum(payable(i) for i in unpaid), 2), "unpaid_count": len(unpaid),
            "invoices": invs, "pickups": pickups,
            "prescriptions": [{"id": e["id"], "rx_no": e.get("rx_no"), "doctor": e.get("doctor_name"), "at": e.get("created_at"),
                               "has_meds": bool(e.get("medicines")), "has_tests": bool(e.get("tests"))} for e in rx],
            "lab_reports": labs}


async def _partner_panel(tid: str, pid: str, user: dict) -> dict:
    p = await db.service_partners.find_one({"id": pid, "tenant_id": tid}, {"_id": 0, "id": 1, "name": 1, "phone": 1, "subcategory": 1, "status": 1})
    if not p:
        return {}
    from care_routes import admin_settlements
    try:
        row = next((r for r in (await admin_settlements(None, None, user))["rows"] if r["partner_id"] == pid), None)
    except Exception:  # noqa: BLE001
        row = None
    orders = await db.partner_orders.find({"tenant_id": tid, "partner_id": pid}, {"_id": 0, "order_no": 1, "total": 1, "status": 1, "created_at": 1}).sort("created_at", -1).to_list(5)
    books = await db.health_bookings.find({"tenant_id": tid, "partner_id": pid}, {"_id": 0, "no": 1, "amount": 1, "status": 1, "created_at": 1}).sort("created_at", -1).to_list(5)
    return {"kind": "partner", **p, "settlement": row and {k: row.get(k) for k in ("gross", "settlement", "settled", "balance")},
            "orders": orders + [{"order_no": b.get("no"), "total": b.get("amount"), "status": b.get("status"), "created_at": b.get("created_at")} for b in books]}


@router.get("/conversations/{cid}/panel")
async def panel(cid: str, user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    c = await _conv(tid, cid)
    if c.get("contact_type") == "customer":
        return await _customer_panel(tid, c["contact_id"]) or {"kind": "unknown"}
    if c.get("contact_type") == "partner":
        return await _partner_panel(tid, c["contact_id"], user) or {"kind": "unknown"}
    if c.get("contact_type") == "lead":
        lead = await db.leads.find_one({"id": c["contact_id"], "tenant_id": tid}, {"_id": 0, "id": 1, "name": 1, "status": 1, "notes": 1})
        return {"kind": "lead", **(lead or {})}
    return {"kind": "unknown"}


# ----- quick actions -----
class ActionIn(BaseModel):
    action: Literal["invoice", "pickup", "rx", "lab", "due_link", "statement"]
    ref_id: Optional[str] = None
    ref2: Optional[str] = None
    part: Optional[Literal["medicines", "tests"]] = None


async def _send_event(tid, c, event, data, user, text, doc):
    """Inside the 24h window (cloud mode) send text + file; otherwise the event's approved template."""
    s = await W.get_settings(tid)
    if W.session_open(c) and W.session_supported(s):
        if doc:
            return await W.send_message(tid, c["phone"], text=text, doc=doc, user=user, conv=c)
        return await W.send_message(tid, c["phone"], text=text, user=user, conv=c)
    ev = s["auto"]["events"].get(event) or {}
    tpl = ev.get("template_id") and await db.wa_templates.find_one({"id": ev["template_id"], "tenant_id": tid}, {"_id": 0})
    if not tpl:
        raise HTTPException(400, f"This customer hasn't messaged in the last 24 hours, so WhatsApp only allows an approved template — none is set for '{W.EVENTS[event]['label']}' yet. Add it in WhatsApp CRM → Auto messages.")
    cust = {"name": c.get("name"), "phone": c["phone"][-10:], "customer_code": c.get("contact_code"), "mr_no": c.get("mr_no")}
    values = W.build_vars(ev.get("mapping"), {**await W.customer_fields(cust), **data}, tpl)
    return await W.send_message(tid, c["phone"], template=tpl, values=values, doc=doc if tpl.get("header_type") in ("document", "image") else None, user=user, conv=c)


@router.post("/conversations/{cid}/action")
async def quick_action(cid: str, body: ActionIn, user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    c = await _conv(tid, cid)
    who = c.get("contact_id")
    if body.action == "statement":
        if c.get("contact_type") != "partner":
            raise HTTPException(400, "Statements are for partner chats")
        month = body.ref_id or datetime.now(W.IST).strftime("%Y-%m")
        if not re.fullmatch(r"\d{4}-\d{2}", month):
            raise HTTPException(400, "Month must be YYYY-MM")
        url = W.doc_link("stmt", who, month)
        doc = {"url": url, "name": f"Rescigo-statement-{month}.pdf"}
        s = await W.get_settings(tid)
        if not (W.session_open(c) and W.session_supported(s)):
            raise HTTPException(400, "Statements can be sent once the partner has messaged in the last 24 hours")
        m = await W.send_message(tid, c["phone"], text=f"Your Rescigo settlement statement for {month}.", doc=doc, user=user, conv=c)
    else:
        if c.get("contact_type") != "customer":
            raise HTTPException(400, "Link this chat to a customer first")
        if body.action == "invoice":
            inv = await db.invoices.find_one({"id": body.ref_id, "tenant_id": tid, "customer_id": who}, {"_id": 0})
            if not inv:
                raise HTTPException(404, "Invoice not found for this customer")
            d = await W.invoice_data(inv)
            text = f"Your Rescigo bill {d['invoice_no']} for ₹{d['amount']} is ready.\nPay securely: {d['pay_link']}"
            m = await _send_event(tid, c, "invoice", d, user, text, {"url": d["_doc_url"], "name": d["_doc_name"]})
        elif body.action == "pickup":
            sr = await db.service_requests.find_one({"id": body.ref_id, "tenant_id": tid, "customer_id": who}, {"_id": 0})
            if not sr:
                raise HTTPException(404, "Pickup not found for this customer")
            d = await W.pickup_data(sr, {})
            text = f"Your pickup {d['request_no']} is on {d['pickup_date']} ({d['pickup_slot']}). Staff: {d['staff_name']}. Address: {d['address']}"
            m = await _send_event(tid, c, "pickup", d, user, text, None)
        elif body.action == "rx":
            e = await db.e_prescriptions.find_one({"id": body.ref_id, "tenant_id": tid, "customer_id": who}, {"_id": 0})
            if not e:
                raise HTTPException(404, "Prescription not found for this customer")
            d = await W.rx_data(e)
            if body.part:
                d["_doc_url"] = d["document_link"] = W.doc_link("rx", e["id"], body.part)
            m = await _send_event(tid, c, "report", d, user, f"Your prescription {d['ref_no']} from {d['provider_name']}.",
                                  {"url": d["_doc_url"], "name": d["_doc_name"]})
        elif body.action == "lab":
            b = await db.health_bookings.find_one({"id": body.ref_id, "tenant_id": tid, "customer_id": who, "type": "lab"}, {"_id": 0})
            if not b or not any(r["id"] == body.ref2 for r in b.get("reports") or []):
                raise HTTPException(404, "Lab report not found for this customer")
            d = await W.lab_data(b, body.ref2)
            m = await _send_event(tid, c, "report", d, user, f"Your lab report {d['ref_no']} from {d['provider_name']}.",
                                  {"url": d["_doc_url"], "name": d["_doc_name"]})
        else:
            from customer_due_link_routes import due_pay_link
            r = await due_pay_link(who, None, user)
            if r.get("paid"):
                raise HTTPException(400, "This customer has no dues")
            from customer_due_link_routes import _unpaid
            invs = await _unpaid(tid, who)
            oldest = invs[0].get("due_date") or invs[0].get("date") if invs else None
            d = {"due_amount": f"{r['amount']:,.2f}", "bill_count": str(len(invs)), "oldest_due_date": W._dmy(oldest),
                 "days_overdue": "-", "pay_link": r.get("payment_link_url") or "-"}
            m = await _send_event(tid, c, "due", d, user, f"Your pending amount with Rescigo Health is ₹{d['due_amount']}.\nPay securely: {d['pay_link']}", None)
    m = _check(m)
    await audit(tid, user["id"], f"whatsapp.action.{body.action}", cid, meta={"ref": body.ref_id})
    return m


# ----- quick replies -----
class QuickIn(BaseModel):
    title: str = Field(min_length=1, max_length=60)
    text: str = Field(min_length=1, max_length=1000)


@router.get("/quick-replies")
async def quick_replies(user: dict = Depends(STAFF)):
    return await db.wa_quick_replies.find({"tenant_id": user["tenant_id"]}, {"_id": 0}).sort("title", 1).to_list(200)


@router.post("/quick-replies")
async def add_quick(body: QuickIn, user: dict = Depends(STAFF)):
    doc = {"id": new_id(), "tenant_id": user["tenant_id"], **body.model_dump(), "created_by": _uname(user), "created_by_id": user["id"], "created_at": now_iso()}
    await db.wa_quick_replies.insert_one(dict(doc))
    return doc


@router.delete("/quick-replies/{qid}")
async def del_quick(qid: str, user: dict = Depends(STAFF)):
    q = {"id": qid, "tenant_id": user["tenant_id"]}
    if user.get("role") != "superadmin":
        q["created_by_id"] = user["id"]
    if not (await db.wa_quick_replies.delete_one(q)).deleted_count:
        raise HTTPException(403, "Only the person who saved this reply or the superadmin can remove it")
    return {"ok": True}


@router.get("/media/{mid}")
async def media(mid: str, user: dict = Depends(STAFF)):
    m = await db.wa_messages.find_one({"id": mid, "tenant_id": user["tenant_id"]}, {"_id": 0, "media_id": 1, "doc_url": 1, "doc_name": 1, "mime": 1})
    if not m or not (m.get("media_id") or m.get("doc_url")):
        raise HTTPException(404, "No file on this message")
    c, s = W.creds(), await W.get_settings(user["tenant_id"])
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=6.0), follow_redirects=True) as hx:
            url = m.get("doc_url")
            hdr = W.auth_headers(s, c["key"]) if c["key"] and s["mode"] == "cloud" else {}
            if m.get("media_id"):
                meta = await hx.get(f"{(s.get('cloud_base') or W.DEFAULT_CLOUD).rstrip('/')}/{m['media_id']}", headers=hdr)
                url = (meta.json() if meta.is_success else {}).get("url")
            if not url:
                raise HTTPException(502, "WhatsApp did not return the file")
            r = await hx.get(url, headers=hdr)
    except httpx.HTTPError:
        raise HTTPException(502, "Could not download the file from WhatsApp") from None
    if not r.is_success:
        raise HTTPException(502, "Could not download the file from WhatsApp")
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", m.get("doc_name") or "whatsapp-file")
    return Response(r.content, media_type=m.get("mime") or r.headers.get("content-type", "application/octet-stream"),
                    headers={"Content-Disposition": f'inline; filename="{name}"'})


# ================= dashboard =================
@router.get("/dashboard")
async def dashboard(user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    start = datetime.now(W.IST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat()
    base = {"tenant_id": tid, "created_at": {"$gte": start}}
    inbound = await db.wa_messages.count_documents({**base, "direction": "in"})
    outbound = await db.wa_messages.count_documents({**base, "direction": "out", "status": {"$in": ["sent", "delivered", "read"]}})
    per_staff = await db.wa_messages.aggregate([
        {"$match": {**base, "direction": "out", "auto": {"$ne": True}, "broadcast_id": None, "sent_by_id": {"$ne": None}, "status": {"$ne": "failed"}}},
        {"$group": {"_id": "$sent_by_name", "count": {"$sum": 1}}}, {"$sort": {"count": -1}}]).to_list(50)
    auto = {k: await db.wa_messages.count_documents({**base, "auto": True, "status": v}) for k, v in
            (("sent", {"$in": ["sent", "delivered", "read"]}), ("failed", "failed"), ("skipped", "skipped"))}
    # first-reply time: for today's inbound messages, time to the next staff reply in that chat
    waits = []
    async for m in db.wa_messages.find({**base, "direction": "in"}, {"_id": 0, "conversation_id": 1, "created_at": 1}).sort("created_at", 1).limit(500):
        r = await db.wa_messages.find_one({"conversation_id": m["conversation_id"], "direction": "out", "auto": {"$ne": True},
                                           "sent_by_id": {"$ne": None}, "status": {"$ne": "failed"}, "created_at": {"$gt": m["created_at"]}}, {"_id": 0, "created_at": 1}, sort=[("created_at", 1)])
        if r:
            waits.append((datetime.fromisoformat(r["created_at"]) - datetime.fromisoformat(m["created_at"])).total_seconds())
    return {"inbound_today": inbound, "outbound_today": outbound,
            "unread_chats": await db.wa_conversations.count_documents({"tenant_id": tid, "unread": {"$gt": 0}}),
            "open_chats": await db.wa_conversations.count_documents({"tenant_id": tid, "status": "open"}),
            "avg_first_reply_min": round(sum(waits) / len(waits) / 60, 1) if waits else None,
            "per_staff": [{"name": x["_id"] or "Staff", "count": x["count"]} for x in per_staff],
            "auto": auto, "opted_out": await db.wa_optouts.count_documents({"tenant_id": tid}),
            "auto_opt_out_customers": await db.customers.count_documents({"tenant_id": tid, "wa_auto_off": True}),
            "pending_broadcasts": await db.wa_broadcasts.count_documents({"tenant_id": tid, "status": "pending_approval"})}


# ================= webhook =================
def _iter_meta(body):
    for entry in (body.get("entry") or []) if isinstance(body, dict) else []:
        for ch in entry.get("changes") or []:
            v = ch.get("value") or {}
            names = {x.get("wa_id"): (x.get("profile") or {}).get("name") for x in v.get("contacts") or []}
            for m in v.get("messages") or []:
                t = m.get("type") or "text"
                obj = m.get(t) if isinstance(m.get(t), dict) else {}
                text = (m.get("text") or {}).get("body") or obj.get("caption") or (m.get("button") or {}).get("text") \
                    or ((m.get("interactive") or {}).get("button_reply") or {}).get("title") or ""
                yield {"kind": "in", "from": m.get("from"), "id": m.get("id"), "type": t, "text": text, "name": names.get(m.get("from")),
                       "media_id": obj.get("id"), "doc_name": obj.get("filename"), "mime": obj.get("mime_type"), "link": obj.get("link")}
            for st in v.get("statuses") or []:
                yield {"kind": "status", "id": st.get("id"), "status": st.get("status"),
                       "error": ((st.get("errors") or [{}])[0]).get("title") or ((st.get("errors") or [{}])[0]).get("message")}


def _iter_flat(body):
    for x in body if isinstance(body, list) else [body]:
        if not isinstance(x, dict):
            continue
        low = {str(k).lower(): v for k, v in x.items()}
        frm = low.get("from") or low.get("mobile") or low.get("sender") or low.get("phone") or low.get("from_number")
        text = low.get("text") or low.get("message") or low.get("body") or low.get("msg") or ""
        if isinstance(text, dict):
            text = text.get("body") or ""
        st = low.get("status")
        mid = low.get("message_id") or low.get("messageid") or low.get("id") or low.get("sessionid")
        if frm and (text or low.get("media_url") or low.get("url")):
            yield {"kind": "in", "from": str(frm), "id": str(mid or ""), "type": low.get("type") or "text", "text": str(text),
                   "name": low.get("name") or low.get("profile_name"), "link": low.get("media_url") or low.get("url"), "doc_name": low.get("filename")}
        elif st and mid:
            yield {"kind": "status", "id": str(mid), "status": str(st).lower(), "error": low.get("error") or low.get("reason")}


async def handle_webhook(tid: str, body):
    now = now_iso()
    await db.wa_webhook_events.insert_one({"tenant_id": tid, "at": now, "body": json.dumps(body)[:4000]})
    old = await db.wa_webhook_events.find({"tenant_id": tid}, {"_id": 1}).sort("at", -1).skip(50).to_list(500)
    if old:
        await db.wa_webhook_events.delete_many({"_id": {"$in": [o["_id"] for o in old]}})
    await db.wa_settings.update_one({"tenant_id": tid}, {"$set": {"last_webhook_at": now}})
    items = list(_iter_meta(body)) or list(_iter_flat(body))
    to_suggest = set()
    for it in items:
        if it["kind"] == "status":
            stt = it["status"] if it["status"] in ("sent", "delivered", "read", "failed") else None
            m = stt and await db.wa_messages.find_one({"provider_ref": it["id"], "tenant_id": tid}, {"_id": 0, "id": 1, "status": 1})
            if not m:
                continue
            if stt == "failed":
                await db.wa_messages.update_one({"id": m["id"]}, {"$set": {"status": "failed", "error": str(it.get("error") or "Not delivered")[:200]}})
            elif _RANK.get(stt, 0) > _RANK.get(m.get("status"), -1):
                await db.wa_messages.update_one({"id": m["id"]}, {"$set": {"status": stt, f"{stt}_at": now}})
            continue
        phone = W.wa_phone(it.get("from"))
        if not phone:
            continue
        if it.get("id") and await db.wa_messages.find_one({"tenant_id": tid, "direction": "in", "provider_ref": it["id"]}, {"_id": 1}):
            continue
        conv = await W.upsert_conv(tid, phone, it.get("name"))
        kw = (it.get("text") or "").strip().upper()
        await W.store_msg(conv, "in", type=it.get("type") or "text", body=it.get("text") or "", provider_ref=it.get("id") or None,
                          media_id=it.get("media_id"), doc_url=it.get("link"), doc_name=it.get("doc_name"), mime=it.get("mime"), status="received")
        await db.wa_settings.update_one({"tenant_id": tid, "first_inbound_at": None}, {"$set": {"first_inbound_at": now}})
        if kw in ("STOP", "UNSUBSCRIBE", "STOP ALL"):
            await db.wa_optouts.update_one({"tenant_id": tid, "phone": phone}, {"$set": {"tenant_id": tid, "phone": phone, "at": now}}, upsert=True)
            await db.wa_conversations.update_one({"id": conv["id"]}, {"$set": {"opted_out": True}})
            await W.store_msg(conv, "note", type="system", body="Customer replied STOP — removed from future broadcasts", status="note", sent_by_name="System")
        elif kw == "START":
            await db.wa_optouts.delete_one({"tenant_id": tid, "phone": phone})
            await db.wa_conversations.update_one({"id": conv["id"]}, {"$set": {"opted_out": False}})
        elif it.get("text"):
            to_suggest.add(conv["id"])
        since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
        last_b = await db.wa_messages.find_one({"conversation_id": conv["id"], "direction": "out", "broadcast_id": {"$ne": None},
                                                "created_at": {"$gte": since}}, {"_id": 0, "id": 1}, sort=[("created_at", -1)])
        if last_b:
            await db.wa_messages.update_one({"id": last_b["id"]}, {"$set": {"replied": True}})
    if to_suggest and (await W.get_settings(tid)).get("ai_suggest", True):
        from whatsapp_ai import suggest_bg
        for cid in to_suggest:
            await suggest_bg(tid, cid)


async def _tenant_for(token: str) -> str:
    s = await db.wa_settings.find_one({"webhook_token": token}, {"_id": 0, "tenant_id": 1})
    if not s:
        raise HTTPException(404, "Unknown webhook")
    return s["tenant_id"]


@public_router.get("/whatsapp/webhook/{token}")
async def webhook_verify(token: str, request: Request):
    await _tenant_for(token)
    qp = request.query_params
    if qp.get("hub.mode") == "subscribe" and hmac.compare_digest(qp.get("hub.verify_token") or "", token):
        return Response(qp.get("hub.challenge") or "", media_type="text/plain")
    return {"ok": True}


@public_router.post("/whatsapp/webhook/{token}")
async def webhook_receive(token: str, request: Request):
    tid = await _tenant_for(token)
    raw = await request.body()
    app_secret = os.environ.get("TWOFACTOR_WA_APP_SECRET", "")
    if app_secret:
        sig = request.headers.get("x-hub-signature-256", "")
        expected = "sha256=" + hmac.new(app_secret.encode(), raw, "sha256").hexdigest()
        if not hmac.compare_digest(sig, expected):
            raise HTTPException(401, "Invalid signature")
    try:
        body = json.loads(raw) if raw else {}
    except ValueError:
        body = dict((await request.form()).items()) if raw else {}
    W.spawn(handle_webhook(tid, body))
    return {"ok": True}


# ================= signed public documents =================
@public_router.get("/wa-doc/{token}")
async def wa_doc(token: str):
    parts = W.verify_doc(token)
    if not parts:
        raise HTTPException(404, "This link has expired")
    kind = parts[0]
    if kind == "rx":
        from care2_routes import _pdf_resp
        d = await db.e_prescriptions.find_one({"id": parts[1]}, {"_id": 0})
        if not d:
            raise HTTPException(404, "Prescription not found")
        return await _pdf_resp(d, parts[2] if len(parts) > 2 else None)
    if kind == "lab":
        from care6_routes import _report_pdf
        b = await db.health_bookings.find_one({"id": parts[1], "type": "lab"}, {"_id": 0})
        if not b:
            raise HTTPException(404, "Report not found")
        return await _report_pdf(b, parts[2])
    if kind == "stmt":
        from care7_routes import _statement, _statement_pdf
        from brand_pdf import get_brand
        p = await db.service_partners.find_one({"id": parts[1]}, {"_id": 0})
        if not p:
            raise HTTPException(404, "Partner not found")
        pdf = await asyncio.to_thread(_statement_pdf, await _statement(p, parts[2]), {**await get_brand(p["id"]), "mode": "co_brand"})
        return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="Rescigo-statement-{parts[2]}.pdf"'})
    if kind == "file":
        from storage import get_object
        f = await db.wa_files.find_one({"id": parts[1]}, {"_id": 0})
        if not f:
            raise HTTPException(404, "File not found")
        data, ct = await asyncio.to_thread(get_object, f["path"])
        return Response(data, media_type=f.get("content_type") or ct, headers={"Content-Disposition": f'inline; filename="{f["name"]}"'})
    raise HTTPException(404, "Unknown document")


# ================= due reminders (cron) =================
async def due_sweep(tid: str):
    from customer_due_link_routes import _UNPAID, _DEAD, _unpaid, due_pay_link
    from invoice_prepaid import payable
    s = await W.get_settings(tid)
    cfg = s["auto"]["due"]
    if not s["auto"]["master"] or not s["auto"]["events"]["due"].get("on"):
        return 0
    today = datetime.now(W.IST).date()
    n = 0
    agg = db.invoices.aggregate([
        {"$match": {"tenant_id": tid, "payment_status": {"$in": _UNPAID}, "status": {"$nin": _DEAD}, "customer_id": {"$ne": None}}},
        {"$group": {"_id": "$customer_id", "oldest": {"$min": {"$ifNull": ["$due_date", "$date"]}}}}])
    async for g in agg:
        try:
            due = datetime.fromisoformat(str(g["oldest"])[:10]).date()
        except (TypeError, ValueError):
            continue
        diff = (today - due).days
        if not (diff == -cfg["before_days"] or diff == 0 or (diff > 0 and diff % cfg["after_every_days"] == 0)):
            continue
        invs = await _unpaid(tid, g["_id"])
        if not invs:
            continue
        cust = await W._cust(tid, g["_id"])
        if not cust:
            continue
        link = None
        try:
            link = (await due_pay_link(g["_id"], None, {"tenant_id": tid, "id": "whatsapp-auto"})).get("payment_link_url")
        except Exception:  # noqa: BLE001
            pass
        amt = round(sum(payable(i) for i in invs), 2)
        data = {"due_amount": f"{amt:,.2f}", "bill_count": str(len(invs)), "oldest_due_date": W._dmy(due.isoformat()),
                "days_overdue": str(max(diff, 0)), "pay_link": link or f"{W.public_base()}/me"}
        await W.fire_event(tid, "due", cust, data, f"due:{g['_id']}:{today.isoformat()}")
        n += 1
        await asyncio.sleep(0.2)
    return n


async def whatsapp_tick():
    from whatsapp_broadcast_routes import run_due_broadcasts
    await run_due_broadcasts()
    now = datetime.now(W.IST)
    async for s in db.wa_settings.find({"auto.master": True, "auto.events.due.on": True}, {"_id": 0, "tenant_id": 1, "auto": 1, "due_last_run": 1}):
        if now.hour >= int(((s.get("auto") or {}).get("due") or {}).get("hour", 10)) and s.get("due_last_run") != now.date().isoformat():
            await db.wa_settings.update_one({"tenant_id": s["tenant_id"]}, {"$set": {"due_last_run": now.date().isoformat()}})
            try:
                await due_sweep(s["tenant_id"])
            except Exception as e:  # noqa: BLE001
                W.log.warning("due sweep failed: %s", e)


cron_router = APIRouter(tags=["whatsapp-cron"])


@cron_router.post("/cron/whatsapp-tick")
async def cron_tick(request: Request):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    secret = os.environ.get("WEBHOOK_CRON_SECRET") or ""
    hdr = request.headers.get("Authorization", "")
    if not secret or not hdr.startswith("Bearer ") or not hmac.compare_digest(hdr[7:], secret):
        raise HTTPException(401, "Unauthorized")
    run_id = request.headers.get("X-Webhook-Id") or f"wa-{datetime.now(W.IST).strftime('%Y%m%d%H%M')}"
    if await db.cron_runs.find_one({"_id": run_id}):
        return {"accepted": True, "duplicate": True}
    await db.cron_runs.insert_one({"_id": run_id, "job": "whatsapp-tick", "at": now_iso()})
    W.spawn(whatsapp_tick())
    return {"accepted": True}
