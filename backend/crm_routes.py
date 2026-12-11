"""Module 4: CRM & Lead Management — leads pipeline, follow-ups, tickets."""
import re
import asyncio
import csv
from core import SafeCsvWriter
import io
import logging
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from typing import Optional, List
from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    verify_password,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR,
    ROLE_OFFICE, ROLE_OFFICE_NEW,
)
from crm_ai_service import kickoff as _ai_triage_kickoff, run_ticket_ai_triage

router = APIRouter(tags=["crm"])

# Roles allowed to create / edit CRM entities. Office-staff can now open leads
# and tickets end-to-end (previously they were view-only which blocked the
# daily desk workflow). Delete is still admin-only (see delete_lead).
_CRM_EDIT_ROLES = (
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR,
    ROLE_OFFICE, ROLE_OFFICE_NEW,
)

LEAD_STATUSES = ["new", "contacted", "interested", "converted", "lost"]
TICKET_STATUSES = ["open", "in_progress", "resolved", "closed"]

# Iter 89 — normalized ticket taxonomy so the office team can filter,
# export and quickly triage. Source = how the ticket reached us,
# mood = the caller's temperature at the moment of ticket creation.
TICKET_SOURCES = ["call", "whatsapp", "email", "contact_form", "walk_in", "other"]
TICKET_MOODS   = ["normal", "cool", "angry", "very_bad"]


class LeadIn(BaseModel):
    name: str
    phone: str = Field(min_length=6, max_length=20)
    email: Optional[str] = None
    source: str = "website"
    location: Optional[str] = None
    notes: str = ""
    status: str = "new"
    next_followup_date: Optional[str] = None
    assigned_to: Optional[str] = None


class LeadStatusIn(BaseModel):
    status: str
    note: Optional[str] = None


class FollowupIn(BaseModel):
    lead_id: str
    scheduled_for: str
    note: str = ""


class TicketIn(BaseModel):
    customer_id: Optional[str] = None
    customer_name: Optional[str] = None
    phone: Optional[str] = None
    issue: str
    priority: str = "medium"  # low, medium, high
    status: str = "open"
    # Iter 89 — new metadata
    source: str = "call"          # call | whatsapp | email | contact_form | walk_in | other
    mood: str = "normal"          # normal | cool | angry | very_bad
    email: Optional[str] = None   # captured for follow-up messaging
    # Iter 96 — allow linking a ticket to a chat conversation
    chat_conversation_id: Optional[str] = None
    # Iter 98 — multi-assignee support (office + field staff user IDs)
    assigned_to: List[str] = Field(default_factory=list)
    # Iter 133 — tags drive AI auto-ack template matching (and analysis
    # context). A before-validator drops non-strings so the endpoint can
    # normalise and persist only clean tag values.
    tags: List[str] = Field(default_factory=list)

    @field_validator("tags", mode="before")
    @classmethod
    def filter_non_string_tags(cls, value):
        if isinstance(value, list):
            return [tag for tag in value if isinstance(tag, str)]
        return value


class TicketUpdateIn(BaseModel):
    status: Optional[str] = None
    # Iter 109 — full edit support: priority, multi-assignee, issue text
    priority: Optional[str] = None
    assigned_to: Optional[List[str]] = None
    issue: Optional[str] = None
    resolution: Optional[str] = None


# ============= LEADS =============
@router.post("/leads")
async def create_lead(body: LeadIn,
                      user: dict = Depends(require_roles(*_CRM_EDIT_ROLES))):
    if body.status not in LEAD_STATUSES:
        raise HTTPException(400, "Invalid status")
    # Prevent duplicate by phone within tenant
    if await db.leads.find_one({"tenant_id": user["tenant_id"], "phone": body.phone}):
        raise HTTPException(400, "Lead with this phone already exists")
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
           **body.model_dump(), "created_by": user["id"], "created_at": now_iso()}
    await db.leads.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "crm.lead.create", doc["id"])
    doc.pop("_id", None)
    return doc


@router.get("/leads")
async def list_leads(status: Optional[str] = None, source: Optional[str] = None,
                      user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if status:
        q["status"] = status
    if source:
        q["source"] = source
    # Iter 91 — cap raised for busy tenants
    leads = await db.leads.find(q, {"_id": 0}).sort("created_at", -1).to_list(100000)
    return leads


@router.get("/leads/pipeline")
async def pipeline(user: dict = Depends(get_current_user)):
    pipeline = [
        {"$match": {"tenant_id": user["tenant_id"]}},
        {"$group": {"_id": "$status", "count": {"$sum": 1}}},
    ]
    rows = await db.leads.aggregate(pipeline).to_list(50)
    counts = {r["_id"]: r["count"] for r in rows}
    return [{"status": s, "count": counts.get(s, 0)} for s in LEAD_STATUSES]


@router.put("/leads/{lid}")
async def update_lead(lid: str, body: LeadIn,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR))):
    if body.status not in LEAD_STATUSES:
        raise HTTPException(400, "Invalid status")
    # Iter 138 — always stamp updated_at so the CRM UI can compute
    # time-in-status and blink stagnant leads.
    patch = {**body.model_dump(), "updated_at": now_iso()}
    res = await db.leads.update_one(
        {"id": lid, "tenant_id": user["tenant_id"]},
        {"$set": patch},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "crm.lead.update", lid)
    return {"success": True}


@router.post("/leads/{lid}/status")
async def update_lead_status(lid: str, body: LeadStatusIn,
                              user: dict = Depends(require_roles(*_CRM_EDIT_ROLES))):
    if body.status not in LEAD_STATUSES:
        raise HTTPException(400, "Invalid status")
    res = await db.leads.update_one(
        {"id": lid, "tenant_id": user["tenant_id"]},
        {"$set": {"status": body.status, "status_note": body.note, "updated_at": now_iso()}},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], f"crm.lead.status.{body.status}", lid)
    return {"success": True}


@router.delete("/leads/{lid}")
async def delete_lead(lid: str,
                       user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    await db.leads.delete_one({"id": lid, "tenant_id": user["tenant_id"]})
    await audit(user["tenant_id"], user["id"], "crm.lead.delete", lid)
    return {"success": True}


# ============= FOLLOWUPS =============
@router.post("/followups")
async def create_followup(body: FollowupIn,
                           user: dict = Depends(require_roles(*_CRM_EDIT_ROLES))):
    lead = await db.leads.find_one({"id": body.lead_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not lead:
        raise HTTPException(404, "Lead not found")
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
           **body.model_dump(),
           "done": False, "created_by": user["id"], "created_at": now_iso()}
    await db.followups.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "crm.followup.create", doc["id"])
    doc.pop("_id", None)
    return doc


@router.get("/followups")
async def list_followups(lead_id: Optional[str] = None, pending_only: bool = False,
                          user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if lead_id:
        q["lead_id"] = lead_id
    if pending_only:
        q["done"] = False
    return await db.followups.find(q, {"_id": 0}).sort("scheduled_for", 1).to_list(500)


@router.post("/followups/{fid}/done")
async def mark_followup_done(fid: str,
                              user: dict = Depends(require_roles(*_CRM_EDIT_ROLES))):
    res = await db.followups.update_one(
        {"id": fid, "tenant_id": user["tenant_id"]},
        {"$set": {"done": True, "done_at": now_iso()}},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "crm.followup.done", fid)
    return {"success": True}


# ============= TICKETS =============
@router.get("/tickets/lookup-customer")
async def lookup_ticket_customer(
    phone: str = Query(..., min_length=4, max_length=20),
    user: dict = Depends(get_current_user),
):
    """Iter 89 — phone-first ticket flow. Given a phone, return the matching
    customer (`{id, name, phone, email}`) so the ticket form can auto-fill.
    Returns `{"found": false}` when no match — the form then treats the
    caller as a walk-in and lets the user type a name manually."""
    p = "".join(ch for ch in (phone or "") if ch.isdigit())
    if len(p) < 4:
        return {"found": False}
    # Try exact match, then last-10-digit match (India numbers with/without +91)
    q = {"tenant_id": user["tenant_id"],
         "$or": [{"phone": phone}, {"phone_normalized": p},
                 {"phone": {"$regex": f"{p[-10:]}$"}}]}
    c = await db.customers.find_one(q, {
        "_id": 0, "id": 1, "name": 1, "phone": 1, "email": 1,
        "customer_code": 1, "address": 1, "status": 1,
    })
    if not c:
        return {"found": False, "phone": phone}
    return {"found": True, "customer": c}


@router.get("/tickets/customer-search")
async def ticket_customer_search(
    q: str = Query(..., min_length=6, max_length=40),
    limit: int = 8,
    user: dict = Depends(get_current_user),
):
    """Iter 98 — autocomplete for the New Ticket phone field. Once 6+
    digits are typed, return matching customers so the user can pick.
    Also supports partial name search (min 3 chars, alphabetic)."""
    digits = "".join(ch for ch in q if ch.isdigit())
    tid = user["tenant_id"]
    filters = []
    if len(digits) >= 6:
        filters.append({"phone": {"$regex": f"{digits}", "$options": ""}})
        filters.append({"phone_normalized": {"$regex": f"{digits}"}})
    if len(q.strip()) >= 3 and not q.strip().isdigit():
        filters.append({"name": {"$regex": re.escape(q.strip()), "$options": "i"}})
        filters.append({"customer_code": {"$regex": re.escape(q.strip()), "$options": "i"}})
    if not filters:
        return []
    cur = db.customers.find(
        {"tenant_id": tid, "$or": filters},
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1,
         "email": 1, "address": 1, "primary_waste_types": 1,
         "lsgd_name": 1, "ward_no": 1},
    ).limit(limit)
    return await cur.to_list(limit)


@router.get("/tickets/customer-facts/{customer_id}")
async def ticket_customer_facts(customer_id: str,
                                  user: dict = Depends(get_current_user)):
    """Iter 98 — bite-size customer context to render as chips on the
    ticket form once a customer is selected."""
    tid = user["tenant_id"]
    c = await db.customers.find_one(
        {"id": customer_id, "tenant_id": tid}, {"_id": 0},
    )
    if not c:
        raise HTTPException(404, "Customer not found")

    # Iter 100 — resolve waste-type IDs → human-readable names so the
    # chip row shows "Baby Diapers" instead of the raw UUID.
    waste_ids = c.get("primary_waste_types") or []
    waste_names: List[str] = []
    if waste_ids:
        wdocs = await db.waste_types.find(
            {"tenant_id": tid, "id": {"$in": waste_ids}},
            {"_id": 0, "id": 1, "waste_name": 1, "category": 1},
        ).to_list(50)
        wmap = {w["id"]: w for w in wdocs}
        for wid in waste_ids:
            w = wmap.get(wid)
            if w:
                waste_names.append(w.get("waste_name") or w.get("category") or wid)
            # skip unresolved ids (dangling refs) — we don't want to show UUIDs

    # Last invoice (any status)
    last_inv = await db.invoices.find_one(
        {"tenant_id": tid, "customer_id": customer_id},
        {"_id": 0, "invoice_no": 1, "created_at": 1, "total": 1, "status": 1},
        sort=[("created_at", -1)],
    )
    # Last completed service request
    last_sr = await db.service_requests.find_one(
        {"tenant_id": tid, "customer_id": customer_id,
         "status": {"$in": ["completed", "closed"]}},
        {"_id": 0, "sr_no": 1, "completed_at": 1, "created_at": 1, "status": 1},
        sort=[("completed_at", -1), ("created_at", -1)],
    )
    # Any open ticket
    open_ticket = await db.tickets.find_one(
        {"tenant_id": tid, "customer_id": customer_id,
         "status": {"$in": ["open", "in_progress"]}},
        {"_id": 0, "ticket_no": 1, "issue": 1, "priority": 1, "status": 1,
         "created_at": 1},
        sort=[("created_at", -1)],
    )

    # Service-pending days = today - max(last_invoice.created_at, last_sr.completed_at)
    from datetime import datetime as _dt, timezone as _tz
    ref_dates = []
    if last_inv and last_inv.get("created_at"):
        ref_dates.append(last_inv["created_at"])
    if last_sr:
        for k in ("completed_at", "created_at"):
            if last_sr.get(k):
                ref_dates.append(last_sr[k])
    pending_days = None
    if ref_dates:
        try:
            latest = max(_dt.fromisoformat(d.replace("Z", "+00:00")) for d in ref_dates)
            pending_days = (_dt.now(_tz.utc) - latest).days
        except Exception:
            pending_days = None

    # Collection schedule — best-effort look-up. Different tenants may
    # store this differently; try a couple of common fields on the
    # customer doc first, then fall back to a recurring SR pattern.
    collection_day = (
        c.get("collection_day")
        or c.get("scheduled_pickup_day")
        or None
    )
    if not collection_day:
        # Peek at the newest recurring SR for a schedule hint
        rec = await db.service_requests.find_one(
            {"tenant_id": tid, "customer_id": customer_id,
             "recurring": True},
            {"_id": 0, "recurring_day": 1, "schedule_day": 1,
             "next_run_at": 1, "created_at": 1},
            sort=[("created_at", -1)],
        )
        if rec:
            collection_day = rec.get("recurring_day") or rec.get("schedule_day")
            if not collection_day and rec.get("next_run_at"):
                try:
                    dt = _dt.fromisoformat(rec["next_run_at"].replace("Z", "+00:00"))
                    collection_day = dt.strftime("%A")
                except Exception:
                    pass

    return {
        "customer_id": customer_id,
        # Iter 100 — resolved waste names instead of raw IDs
        "primary_waste_types": waste_names,
        "primary_waste_type_ids": waste_ids,
        "customer_type": c.get("customer_type"),
        "lsgd_name": c.get("lsgd_name"),
        "ward_no": c.get("ward_no"),
        "ward_name": c.get("ward_name"),
        # Iter 100 — add health_zone (also try a few common field names
        # since tenants may name it differently)
        "health_zone": c.get("health_zone") or c.get("health_ward")
                       or c.get("phc_zone") or c.get("zone"),
        "last_invoice": last_inv,
        "last_service_request": last_sr,
        "pending_days": pending_days,
        "collection_day": collection_day,
        "open_ticket": open_ticket,
    }


@router.get("/tickets/assigned")
async def tickets_assigned(assignee_id: Optional[str] = None,
                            status: Optional[str] = None,
                            user: dict = Depends(get_current_user)):
    """Iter 98 — 'Assigned Tasks' sub-page. Returns tickets that have at
    least one user in `assigned_to`. When `assignee_id` is omitted, it
    defaults to the caller so each staff member sees their queue."""
    tid = user["tenant_id"]
    target = assignee_id or user["id"]
    q = {"tenant_id": tid, "assigned_to": target}
    if status:
        q["status"] = status
    tickets = await db.tickets.find(q, {"_id": 0, "activity_log": 0}) \
        .sort("created_at", -1).to_list(1000)
    return tickets


@router.get("/tickets/assigned/poll")
async def tickets_assigned_poll(user: dict = Depends(get_current_user)):
    """Iter 99 — the topbar TicketBell polls this every ~10s and rings
    the 'new-task' mp3 whenever the count of open assigned tickets goes
    up. `latest_assigned_at` lets the widget suppress double-rings on
    the same ticket."""
    tid = user["tenant_id"]
    q = {"tenant_id": tid, "assigned_to": user["id"],
         "status": {"$in": ["open", "in_progress"]}}
    total_open = await db.tickets.count_documents(q)
    latest = await db.tickets.find_one(
        q, {"_id": 0, "ticket_no": 1, "issue": 1, "assigned_at": 1,
             "created_at": 1, "priority": 1, "customer_name": 1},
        sort=[("assigned_at", -1), ("created_at", -1)],
    )
    return {
        "open_assigned": total_open,
        "latest": latest,
    }


@router.get("/tickets/customer-created/poll")
async def tickets_customer_created_poll(user: dict = Depends(get_current_user)):
    """Iter 119 — tenant-wide alarm feed for staff. Returns the newest
    ticket that originated from the customer surfaces (grievance from
    /me, chat handoff, WhatsApp, email) and is still open. The topbar
    CustomerTicketAlarm polls this and rings an urgent siren when a
    NEW customer ticket appears — so office staff know instantly, even
    before a manager assigns it."""
    tid = user["tenant_id"]
    # Customer-originated sources: `other` covers grievance-from-app,
    # `chat` covers Rigo handoffs, WhatsApp + email are inbound too.
    q = {
        "tenant_id": tid,
        "source": {"$in": ["other", "chat", "whatsapp", "email"]},
        "status": {"$in": ["open", "in_progress"]},
    }
    total_open = await db.tickets.count_documents(q)
    latest = await db.tickets.find_one(
        q,
        {"_id": 0, "id": 1, "ticket_no": 1, "issue": 1, "created_at": 1,
         "priority": 1, "mood": 1, "source": 1, "customer_name": 1,
         "phone": 1, "voice_id": 1},
        sort=[("created_at", -1)],
    )
    return {
        "open_customer_created": total_open,
        "latest": latest,
    }


@router.post("/tickets")
async def create_ticket(body: TicketIn,
                         user: dict = Depends(require_roles(*_CRM_EDIT_ROLES))):
    if body.status not in TICKET_STATUSES:
        raise HTTPException(400, "Invalid status")
    if body.source not in TICKET_SOURCES:
        raise HTTPException(400, f"Invalid source. Must be one of {TICKET_SOURCES}")
    if body.mood not in TICKET_MOODS:
        raise HTTPException(400, f"Invalid mood. Must be one of {TICKET_MOODS}")
    if not body.customer_id and not body.customer_name:
        raise HTTPException(400, "customer_id or customer_name required")
    # Iter 89 — if only phone was matched, hydrate name/email so the list
    # and any downstream WhatsApp/email compose has enough context.
    payload = body.model_dump()
    if body.customer_id and not body.customer_name:
        c = await db.customers.find_one(
            {"id": body.customer_id, "tenant_id": user["tenant_id"]},
            {"_id": 0, "name": 1, "phone": 1, "email": 1},
        )
        if c:
            payload["customer_name"] = c.get("name")
            payload["phone"] = payload.get("phone") or c.get("phone")
            payload["email"] = payload.get("email") or c.get("email")
    # Iter 98 — resolve assignee names so the list view + assigned-task
    # page doesn't need an extra join.
    assigned_names: List[str] = []
    if body.assigned_to:
        users = await db.users.find(
            {"tenant_id": user["tenant_id"], "id": {"$in": body.assigned_to}},
            {"_id": 0, "id": 1, "name": 1, "role": 1},
        ).to_list(50)
        umap = {u["id"]: u for u in users}
        assigned_names = [
            (umap.get(uid) or {}).get("name", "—") for uid in body.assigned_to
        ]
    payload["assigned_to_names"] = assigned_names
    # Iter 133 — normalise tags (trim, lowercase, dedupe, cap 10) so the
    # AI template matcher and future filters have a clean input.
    if payload.get("tags"):
        cleaned: list[str] = []
        seen = set()
        for t in payload["tags"]:
            if not isinstance(t, str):
                continue
            v = t.strip().lower()
            if v and v not in seen:
                seen.add(v)
                cleaned.append(v)
            if len(cleaned) >= 10:
                break
        payload["tags"] = cleaned
    else:
        payload["tags"] = []
    # generate ticket number
    seq_doc = await db.ticket_sequence.find_one_and_update(
        {"tenant_id": user["tenant_id"]},
        {"$inc": {"seq": 1}},
        upsert=True, return_document=True,
    )
    seq = seq_doc.get("seq", 1)
    # Walk-in flag = ticket without a linked customer record
    is_walkin = not body.customer_id
    doc = {
        "id": new_id(), "tenant_id": user["tenant_id"],
        "ticket_no": f"TKT-{seq:06d}",
        **payload,
        "is_walkin": is_walkin,
        "created_by": user["id"],
        "created_by_name": user.get("name") or user.get("email"),
        "created_at": now_iso(),
        # Iter 99 — bell timestamp for the assignees' notification poll
        "assigned_at": now_iso() if body.assigned_to else None,
        # Iter 110 — seed activity log so the edit-modal timeline has a
        # starting point. Assignee-add entries are pushed one per initial
        # assignee so the timeline reads like a story.
        "activity_log": [
            {"at": now_iso(), "by": user["id"],
             "by_name": user.get("name") or user.get("email"),
             "kind": "create",
             "from": None, "to": None,
             "note": f"Created · priority {body.priority} · status {body.status}"},
            *[
                {"at": now_iso(), "by": user["id"],
                 "by_name": user.get("name") or user.get("email"),
                 "kind": "assignee_add",
                 "from": None,
                 "to": assigned_names[i] if i < len(assigned_names) else uid}
                for i, uid in enumerate(body.assigned_to or [])
            ],
        ],
    }
    await db.tickets.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "crm.ticket.create", doc["ticket_no"])
    doc.pop("_id", None)

    # Iter 141 — Skill-based auto-assign when enabled AND ticket was
    # created unassigned. Runs synchronously so the response already
    # carries the assignee, but silently ignores any failure so a bad
    # AI pick can never block ticket creation.
    if not doc.get("assigned_to"):
        try:
            setting = await db.tenant_settings.find_one(
                {"tenant_id": user["tenant_id"],
                 "key": "tickets_auto_assign_enabled"},
                {"_id": 0, "value": 1},
            )
            if setting and setting.get("value") is True:
                from ai_assist_routes import pick_agent_for_ticket
                pick = await pick_agent_for_ticket(user["tenant_id"], doc)
                if pick:
                    await db.tickets.update_one(
                        {"id": doc["id"], "tenant_id": user["tenant_id"]},
                        {"$set": {
                            "assigned_to": [pick["id"]],
                            "assigned_to_names": [pick["name"]],
                            "assigned_at": now_iso(),
                            "auto_assigned": True,
                            "auto_assign_score": pick["score"],
                        }, "$push": {"activity_log": {
                            "at": now_iso(), "by": "system",
                            "by_name": "AI auto-assign",
                            "kind": "auto_assign", "to": pick["name"],
                            "note": f"AI matched with score {pick['score']}",
                        }}},
                    )
                    doc["assigned_to"] = [pick["id"]]
                    doc["assigned_to_names"] = [pick["name"]]
                    doc["auto_assigned"] = True
                    doc["auto_assign_score"] = pick["score"]
        except Exception as _e:
            logging.getLogger("rescigo.tickets").warning(
                "auto-assign failed for ticket %s: %s", doc.get("id"), _e,
            )

    # Iter 133 — kick off AI triage in the background (auto-ack + analysis).
    _ai_triage_kickoff(doc["id"], user["tenant_id"])

    # Iter 96 — if the ticket was raised FROM a chat conversation, post
    # a system note into that thread so both staff & customer see it.
    if doc.get("chat_conversation_id"):
        conv = await db.chat_conversations.find_one(
            {"id": doc["chat_conversation_id"], "tenant_id": user["tenant_id"]},
            {"_id": 0},
        )
        if conv:
            try:
                # Local import to avoid a circular dep with chat_routes.
                from chat_routes import _post_message
                await _post_message(
                    conv, sender="system", sender_id="rigo", sender_name="Rigo",
                    text=f"🎫 Ticket {doc['ticket_no']} created · priority {doc['priority'].upper()} · status {doc['status']}",
                    kind="system",
                )
            except Exception:
                pass
    return doc


@router.get("/tickets")
async def list_tickets(status: Optional[str] = None, priority: Optional[str] = None,
                        source: Optional[str] = None, mood: Optional[str] = None,
                        chat_conversation_id: Optional[str] = None,
                        date_from: Optional[str] = None, date_to: Optional[str] = None,
                        user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if status:   q["status"] = status
    if priority: q["priority"] = priority
    if source:   q["source"] = source
    if mood:     q["mood"] = mood
    if chat_conversation_id:
        q["chat_conversation_id"] = chat_conversation_id
    if date_from or date_to:
        date_q: dict = {}
        if date_from: date_q["$gte"] = date_from
        if date_to:   date_q["$lte"] = f"{date_to}T23:59:59.999+00:00"
        q["created_at"] = date_q
    rows = await db.tickets.find(q, {"_id": 0, "activity_log": 0}) \
        .sort("created_at", -1).to_list(TICKET_LIST_CAP)
    asyncio.create_task(_sla_escalate_bg(user["tenant_id"], user["id"]))
    return _attach_hours(rows)


AGE_FILTERS = {"today": ("newer", 0), "newer_2d": ("newer", 2), "newer_7d": ("newer", 7),
               "older_2d": ("older", 2), "older_7d": ("older", 7), "older_30d": ("older", 30)}


@router.get("/tickets/page")
async def list_tickets_page(page: int = Query(1, ge=1), page_size: int = Query(50, ge=10, le=100),
                            status: Optional[str] = None, source: Optional[str] = None,
                            mood: Optional[str] = None, tag: Optional[str] = None,
                            age: Optional[str] = None, q: Optional[str] = None,
                            mine: bool = False, user: dict = Depends(get_current_user)):
    """Server-side paged ticket list with filters + search (ticket no, customer, phone, issue)."""
    tid = user["tenant_id"]
    f: dict = {"tenant_id": tid}
    if mine:
        f["assigned_to"] = user["id"]
    if status == "active":
        f["status"] = {"$in": ["open", "in_progress"]}
    elif status:
        f["status"] = status
    if source:
        f["source"] = source
    if mood:
        f["mood"] = mood
    ands = []
    if tag:
        ands.append({"$or": [{"tags": tag}, {"issue": {"$regex": re.escape(tag), "$options": "i"}}]})
    term = (q or "").strip()[:80]
    if term:
        rx = {"$regex": re.escape(term), "$options": "i"}
        ors = [{"ticket_no": rx}, {"customer_name": rx}, {"phone": rx}, {"issue": rx}]
        digits = re.sub(r"\D", "", term)
        if len(digits) >= 4 and digits != term:
            ors.append({"phone": {"$regex": re.escape(digits)}})
        ands.append({"$or": ors})
    if age in AGE_FILTERS:
        kind, days = AGE_FILTERS[age]
        ist = timezone(timedelta(hours=5, minutes=30))
        start_today = datetime.now(ist).replace(hour=0, minute=0, second=0, microsecond=0)
        cut = (start_today - timedelta(days=days)).astimezone(timezone.utc).isoformat()
        f["created_at"] = {"$gte": cut} if kind == "newer" else {"$lt": cut}
    if ands:
        f["$and"] = ands
    total = await db.tickets.count_documents(f)
    rows = await db.tickets.find(f, {"_id": 0, "activity_log": 0}).sort("created_at", -1) \
        .skip((page - 1) * page_size).limit(page_size).to_list(page_size)
    asyncio.create_task(_sla_escalate_bg(tid, user["id"]))
    return {"items": _attach_hours(rows), "total": total, "page": page, "page_size": page_size,
            "pages": max(1, -(-total // page_size))}


def _attach_hours(rows: list) -> list:
    """Derived `hours_since_activity` (max of updated_at/created_at) for the 24h stagnation blink."""
    now = datetime.now(timezone.utc)
    for r in rows:
        latest = None
        for key in ("updated_at", "created_at"):
            val = r.get(key)
            if not val:
                continue
            try:
                ts = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
                if latest is None or ts > latest:
                    latest = ts
            except (ValueError, AttributeError):
                continue
        if latest:
            delta = (now - latest).total_seconds()
            r["hours_since_activity"] = round(delta / 3600, 1)
        else:
            r["hours_since_activity"] = None
    return rows


TICKET_LIST_CAP = 3000
_SLA_LAST_RUN: dict = {}


async def _sla_escalate_bg(tenant_id: str, user_id: str):
    """Grievance SLA: escalate open source=other tickets idle 48h+ to high.
    Throttled to once per 5 min per tenant, runs off the request path."""
    now = datetime.now(timezone.utc)
    last = _SLA_LAST_RUN.get(tenant_id)
    if last and (now - last).total_seconds() < 300:
        return
    _SLA_LAST_RUN[tenant_id] = now
    try:
        cutoff = (now - timedelta(hours=48)).isoformat()[:19]
        q = {"tenant_id": tenant_id, "source": "other",
             "status": {"$in": ["open", "in_progress"]},
             "priority": {"$ne": "high"},
             "sla_escalated_at": {"$in": [None, ""]},
             "created_at": {"$lt": cutoff},
             "$or": [{"updated_at": {"$in": [None, ""]}},
                     {"updated_at": {"$lt": cutoff}}]}
        ids = [d["id"] async for d in db.tickets.find(q, {"_id": 0, "id": 1}).limit(500)]
        if not ids:
            return
        await db.tickets.update_many(
            {"tenant_id": tenant_id, "id": {"$in": ids}},
            {"$set": {"priority": "high", "sla_escalated_at": now.isoformat()},
             "$push": {"activity_log": {
                 "at": now.isoformat(), "by": "system",
                 "by_name": "SLA auto-escalation", "kind": "sla_escalate",
                 "from": "medium", "to": "high",
                 "note": "Grievance unactioned for 48h+"}}},
        )
        await audit(tenant_id, user_id, "crm.ticket.sla_escalate", ",".join(ids[:20]))
    except Exception:
        logging.getLogger(__name__).exception("SLA escalation failed")


# ============= CUSTOMER-APP GRIEVANCE (source=other) =============
from customer_app_routes import get_current_customer  # noqa: E402


class GrievanceIn(BaseModel):
    # Length validation is handled inside the endpoint so we can return a
    # user-friendly HTTP 400 (matching the rest of the API) instead of the
    # Pydantic default 422 on a customer-facing surface.
    issue: str
    mood: str = "normal"
    tags: List[str] = Field(default_factory=list)
    # Iter 115 — optional voice note (uploaded separately via
    # /me/grievance/voice, then linked here by its returned voice_id).
    voice_id: Optional[str] = None


@router.post("/me/grievance")
async def submit_grievance(body: GrievanceIn,
                             cust: dict = Depends(get_current_customer)):
    """Customer-scoped ticket creation for grievances. Autofills customer
    identity from the JWT, forces source=other, defaults status=open and
    priority=medium. Assignment is left blank so admins can triage."""
    issue = (body.issue or "").strip()
    if len(issue) < 3:
        raise HTTPException(400, "Issue must be at least 3 characters")
    if len(issue) > 2000:
        raise HTTPException(400, "Issue is too long (max 2000 characters)")
    if body.mood not in TICKET_MOODS:
        raise HTTPException(400, f"Invalid mood. Must be one of {TICKET_MOODS}")
    c = await db.customers.find_one(
        {"id": cust["id"], "tenant_id": cust["tenant_id"]},
        {"_id": 0, "name": 1, "phone": 1, "email": 1},
    )
    if not c:
        raise HTTPException(404, "Customer not found")
    tags = [t.strip() for t in (body.tags or []) if t and t.strip()][:10]
    issue_text = issue
    if tags:
        issue_text = f"[{', '.join(tags)}] {issue_text}"
    seq_doc = await db.ticket_sequence.find_one_and_update(
        {"tenant_id": cust["tenant_id"]},
        {"$inc": {"seq": 1}},
        upsert=True, return_document=True,
    )
    seq = seq_doc.get("seq", 1)
    doc = {
        "id": new_id(), "tenant_id": cust["tenant_id"],
        "ticket_no": f"TKT-{seq:06d}",
        "customer_id": cust["id"],
        "customer_name": c.get("name"),
        "phone": c.get("phone"),
        "email": c.get("email"),
        "issue": issue_text,
        "priority": "medium",
        "status": "open",
        "source": "other",
        "mood": body.mood,
        "tags": tags,
        "chat_conversation_id": None,
        "assigned_to": [],
        "assigned_to_names": [],
        "is_walkin": False,
        "channel": "customer_app_grievance",
        "created_by": cust["id"],
        "created_by_name": c.get("name") or "Customer",
        "created_at": now_iso(),
        "assigned_at": None,
    }
    # Iter 115 — link a pre-uploaded voice note to the new ticket. We
    # only accept a voice_id that belongs to THIS customer within THIS
    # tenant, and that hasn't already been linked to another ticket.
    if body.voice_id:
        voice = await db.voice_notes.find_one(
            {"id": body.voice_id,
             "tenant_id": cust["tenant_id"],
             "customer_id": cust["id"]},
            {"_id": 0, "id": 1, "ticket_id": 1, "expires_at": 1},
        )
        if voice and not voice.get("ticket_id"):
            doc["voice_id"] = body.voice_id
            doc["voice_expires_at"] = voice.get("expires_at").isoformat() \
                if voice.get("expires_at") else None
            await db.voice_notes.update_one(
                {"id": body.voice_id},
                {"$set": {"ticket_id": doc["id"]}},
            )
    await db.tickets.insert_one(doc)
    await audit(cust["tenant_id"], cust["id"], "crm.grievance.create", doc["ticket_no"])
    doc.pop("_id", None)
    # Iter 133 — kick off AI triage (auto-ack + analysis).
    _ai_triage_kickoff(doc["id"], cust["tenant_id"])
    return {"success": True, "ticket_no": doc["ticket_no"], "id": doc["id"]}


# ============= CUSTOMER-FACING TICKET LIST (Iter 117) =============
# Customers see their own tickets under "Customer Care" in the /me app.
# Closed/resolved tickets are hidden from this list 10 days after they
# were closed — the ticket itself stays in the DB so CRM history is
# intact; only the customer's view is trimmed for smooth app performance.
CLIENT_HIDE_AFTER_DAYS = 10


def _is_hidden_for_client(t: dict) -> bool:
    """A closed/resolved ticket is hidden from the customer app once
    `resolved_at` (or `closed_at`) is more than N days in the past."""
    if t.get("status") not in ("closed", "resolved"):
        return False
    ref = t.get("resolved_at") or t.get("closed_at") or t.get("updated_at")
    if not ref:
        return False
    try:
        dt = datetime.fromisoformat(str(ref).replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return False
    age_days = (datetime.now(timezone.utc) - dt).days
    return age_days >= CLIENT_HIDE_AFTER_DAYS


async def _ticket_rating_enabled(tid: str) -> bool:
    from ticket_rating_routes import rating_enabled
    return await rating_enabled(tid)


@router.get("/me/tickets")
async def me_list_tickets(cust: dict = Depends(get_current_customer)):
    """Customer-side list of their own tickets. Trims tickets that were
    closed >= 10 days ago so the app stays snappy. Includes a shallow
    `replies_count` per ticket so the UI can hint "3 messages from us"."""
    rows = await db.tickets.find(
        {"tenant_id": cust["tenant_id"], "customer_id": cust["id"]},
        {"_id": 0},
    ).sort("created_at", -1).to_list(500)
    visible = [t for t in rows if not _is_hidden_for_client(t)]
    ticket_ids = [t["id"] for t in visible]
    counts: dict = {}
    if ticket_ids:
        pipeline = [
            {"$match": {"tenant_id": cust["tenant_id"],
                        "ticket_id": {"$in": ticket_ids}}},
            {"$group": {"_id": "$ticket_id", "count": {"$sum": 1}}},
        ]
        for row in await db.ticket_replies.aggregate(pipeline).to_list(500):
            counts[row["_id"]] = row["count"]
    for t in visible:
        t["replies_count"] = counts.get(t["id"], 0)
    tenant = await db.tenants.find_one({"id": cust["tenant_id"]}, {"_id": 0, "support_phone": 1}) or {}
    return {
        "hide_after_days": CLIENT_HIDE_AFTER_DAYS,
        "tickets": visible,
        "support_phone": tenant.get("support_phone") or None,
        "rating_enabled": await _ticket_rating_enabled(cust["tenant_id"]),
    }


@router.get("/me/tickets/{tid}")
async def me_ticket_detail(tid: str, cust: dict = Depends(get_current_customer)):
    """Ticket + staff reply thread for the customer. Voice metadata is
    included when present so the customer can hear back their own note.
    Same 10-day auto-hide policy — the API returns 404 to keep the
    customer's mental model consistent with the list view."""
    ticket = await db.tickets.find_one(
        {"id": tid, "tenant_id": cust["tenant_id"], "customer_id": cust["id"]},
        {"_id": 0},
    )
    if not ticket or _is_hidden_for_client(ticket):
        raise HTTPException(404, "Not found")
    replies = await db.ticket_replies.find(
        {"tenant_id": cust["tenant_id"], "ticket_id": tid},
        {"_id": 0},
    ).sort("created_at", 1).to_list(500)
    return {"ticket": ticket, "replies": replies, "rating_enabled": await _ticket_rating_enabled(cust["tenant_id"])}


# ============= TICKET EXPORT =============
def _preset_range(preset: str):
    """Iter 89 — map a preset keyword to (from, to) ISO-date strings.
    Returns (None, None) for 'all'. Preset takes precedence when given
    alongside explicit from/to in the endpoint."""
    now = datetime.now(timezone.utc)
    d = now.date()
    if preset == "today":
        return d.isoformat(), d.isoformat()
    if preset == "yesterday":
        from datetime import timedelta
        y = (d - timedelta(days=1))
        return y.isoformat(), y.isoformat()
    if preset == "week":
        from datetime import timedelta
        return (d - timedelta(days=6)).isoformat(), d.isoformat()
    if preset == "month":
        return d.replace(day=1).isoformat(), d.isoformat()
    if preset == "last_30":
        from datetime import timedelta
        return (d - timedelta(days=29)).isoformat(), d.isoformat()
    return None, None


@router.get("/tickets/export")
async def export_tickets(
    format: str = Query("csv", pattern="^(csv|pdf)$"),
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    preset: Optional[str] = None,   # today | yesterday | week | month | last_30
    status: Optional[str] = None,
    source: Optional[str] = None,
    mood: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    """Iter 89 — Ticket export (CSV or PDF) with date-range filter.
    Presets (today / yesterday / week / month / last_30) override
    explicit `date_from` / `date_to` when supplied."""
    if preset:
        pfrom, pto = _preset_range(preset)
        if pfrom: date_from = pfrom
        if pto:   date_to   = pto
    q = {"tenant_id": user["tenant_id"]}
    if status: q["status"] = status
    if source: q["source"] = source
    if mood:   q["mood"] = mood
    if date_from or date_to:
        date_q: dict = {}
        if date_from: date_q["$gte"] = date_from
        if date_to:   date_q["$lte"] = f"{date_to}T23:59:59.999+00:00"
        q["created_at"] = date_q

    rows = await db.tickets.find(q, {"_id": 0}).sort("created_at", -1).to_list(50000)

    fname_range = f"{date_from or 'all'}_{date_to or 'all'}"
    if format == "csv":
        buf = io.StringIO()
        w = SafeCsvWriter(buf)
        w.writerow(["Ticket", "Created", "Customer", "Phone", "Email",
                    "Source", "Mood", "Priority", "Status", "Walk-in",
                    "Issue", "Resolution", "Created by"])
        for t in rows:
            w.writerow([
                t.get("ticket_no", ""),
                (t.get("created_at") or "")[:19],
                t.get("customer_name") or "",
                t.get("phone") or "",
                t.get("email") or "",
                t.get("source") or "",
                t.get("mood") or "",
                t.get("priority") or "",
                t.get("status") or "",
                "Yes" if t.get("is_walkin") else "No",
                (t.get("issue") or "").replace("\n", " "),
                (t.get("resolution") or "").replace("\n", " "),
                t.get("created_by_name") or "",
            ])
        buf.seek(0)
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="tickets_{fname_range}.csv"'
            },
        )

    # PDF export
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import (
        SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer,
    )
    pdf_buf = io.BytesIO()
    doc = SimpleDocTemplate(pdf_buf, pagesize=landscape(A4),
                             topMargin=24, bottomMargin=24,
                             leftMargin=18, rightMargin=18)
    styles = getSampleStyleSheet()
    elems: list = []
    title = f"Rescigo · Tickets Report ({date_from or 'all'} → {date_to or 'all'})"
    elems.append(Paragraph(title, styles["Title"]))
    elems.append(Spacer(1, 6))
    elems.append(Paragraph(f"{len(rows)} ticket(s) · generated {now_iso()[:19]}",
                            styles["BodyText"]))
    elems.append(Spacer(1, 6))
    data = [["Ticket", "Created", "Customer", "Phone", "Source",
             "Mood", "Priority", "Status", "Issue"]]
    for t in rows:
        data.append([
            t.get("ticket_no", ""),
            (t.get("created_at") or "")[:10],
            (t.get("customer_name") or "")[:24],
            t.get("phone") or "",
            t.get("source") or "",
            t.get("mood") or "",
            t.get("priority") or "",
            t.get("status") or "",
            (t.get("issue") or "")[:60],
        ])
    tbl = Table(data, repeatRows=1, colWidths=[62, 62, 110, 78, 60, 55, 55, 60, 240])
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2D5A27")),
        ("TEXTCOLOR",  (0, 0), (-1, 0), colors.white),
        ("FONTNAME",   (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE",   (0, 0), (-1, -1), 7.5),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1),
         [colors.white, colors.HexColor("#F7F6F2")]),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#E5E2D9")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    elems.append(tbl)
    doc.build(elems)
    pdf_buf.seek(0)
    return StreamingResponse(
        iter([pdf_buf.getvalue()]),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="tickets_{fname_range}.pdf"'
        },
    )


@router.put("/tickets/{tid}")
async def update_ticket(tid: str, body: TicketUpdateIn,
                         user: dict = Depends(require_roles(*_CRM_EDIT_ROLES))):
    update = {k: v for k, v in body.model_dump().items() if v is not None}
    if "status" in update and update["status"] not in TICKET_STATUSES:
        raise HTTPException(400, "Invalid status")
    if "priority" in update and update["priority"] not in ("low", "medium", "high"):
        raise HTTPException(400, "Invalid priority")
    if "issue" in update:
        issue = str(update["issue"]).strip()
        if len(issue) < 3:
            raise HTTPException(400, "Issue must be at least 3 characters")
        if len(issue) > 2000:
            raise HTTPException(400, "Issue is too long (max 2000 characters)")
        update["issue"] = issue
    # Iter 110 — load the current doc first so we can compute deltas for
    # the activity-log timeline (status/priority/assignee changes).
    current = await db.tickets.find_one(
        {"id": tid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not current:
        raise HTTPException(404, "Not found")
    now = now_iso()
    actor = user.get("name") or user.get("email") or user["id"]
    activity: list[dict] = []
    cur_names = {u["id"]: u.get("name") or "—" for u in (
        await db.users.find(
            {"tenant_id": user["tenant_id"]},
            {"_id": 0, "id": 1, "name": 1},
        ).to_list(2000)
    )}
    # Iter 109 — when the assignee list changes, refresh the cached names
    # (used by the CRM row chips and the assignee bell notification)
    if "assigned_to" in update:
        assigned_ids: list[str] = update["assigned_to"] or []
        prev_ids: list[str] = current.get("assigned_to") or []
        added = [uid for uid in assigned_ids if uid not in prev_ids]
        removed = [uid for uid in prev_ids if uid not in assigned_ids]
        if assigned_ids:
            update["assigned_to_names"] = [
                cur_names.get(uid, "—") for uid in assigned_ids
            ]
            # Only bump `assigned_at` (the bell trigger) when NEW assignees
            # were actually added — removing someone should not ring the
            # bell for the remaining assignees.
            if added:
                update["assigned_at"] = now
        else:
            update["assigned_to_names"] = []
            update["assigned_at"] = None
        for uid in added:
            activity.append({"at": now, "by": user["id"], "by_name": actor,
                              "kind": "assignee_add", "from": None,
                              "to": cur_names.get(uid, uid)})
        for uid in removed:
            activity.append({"at": now, "by": user["id"], "by_name": actor,
                              "kind": "assignee_remove",
                              "from": cur_names.get(uid, uid), "to": None})
    if "status" in update and update["status"] != current.get("status"):
        activity.append({"at": now, "by": user["id"], "by_name": actor,
                          "kind": "status",
                          "from": current.get("status"),
                          "to": update["status"]})
        # Iter 110 — first response time: mark when the ticket first moves
        # away from `open`. Never overwritten once set.
        if not current.get("first_response_at") and current.get("status") == "open":
            update["first_response_at"] = now
    if "priority" in update and update["priority"] != current.get("priority"):
        activity.append({"at": now, "by": user["id"], "by_name": actor,
                          "kind": "priority",
                          "from": current.get("priority"),
                          "to": update["priority"]})
    if "issue" in update and update["issue"] != (current.get("issue") or ""):
        activity.append({"at": now, "by": user["id"], "by_name": actor,
                          "kind": "issue", "from": None, "to": None,
                          "note": "Issue text edited"})
    if "resolution" in update and update["resolution"] != (current.get("resolution") or ""):
        activity.append({"at": now, "by": user["id"], "by_name": actor,
                          "kind": "resolution", "from": None, "to": None,
                          "note": (update["resolution"] or "")[:120]})
    if update.get("status") in ("resolved", "closed"):
        update[f"{update['status']}_at"] = now
    update["updated_at"] = now
    ops: dict = {"$set": update}
    if activity:
        ops["$push"] = {"activity_log": {"$each": activity}}
    res = await db.tickets.update_one(
        {"id": tid, "tenant_id": user["tenant_id"]}, ops,
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "crm.ticket.update", tid, meta=update)
    return {"success": True}


# ============= ACTIVITY LOG & TIMING (Iter 110) =============
def _parse_iso(v):
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


def _fmt_duration(seconds: Optional[float]) -> Optional[str]:
    """Human-friendly '2h 14m' / '3d 4h' / '45s' string."""
    if seconds is None or seconds < 0:
        return None
    s = int(seconds)
    if s < 60:
        return f"{s}s"
    m, sec = divmod(s, 60)
    if m < 60:
        return f"{m}m"
    h, m = divmod(m, 60)
    if h < 24:
        return f"{h}h {m}m" if m else f"{h}h"
    d, h = divmod(h, 24)
    return f"{d}d {h}h" if h else f"{d}d"


@router.get("/tickets/{tid}/activity")
async def ticket_activity(tid: str, user: dict = Depends(get_current_user)):
    """Return the ticket's activity timeline plus computed timing SLAs
    (response time, resolution time, current delay). Used by the CRM
    edit-modal timeline pane."""
    doc = await db.tickets.find_one(
        {"id": tid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not doc:
        raise HTTPException(404, "Not found")
    now = datetime.now(timezone.utc)
    created = _parse_iso(doc.get("created_at"))
    first_resp = _parse_iso(doc.get("first_response_at"))
    resolved = _parse_iso(doc.get("resolved_at")) or _parse_iso(doc.get("closed_at"))
    assigned = _parse_iso(doc.get("assigned_at"))

    response_seconds = (
        (first_resp - created).total_seconds()
        if first_resp and created else None
    )
    resolution_seconds = (
        (resolved - created).total_seconds()
        if resolved and created else None
    )
    # "Delayed time" = time still open. If resolved, this is the total
    # lifetime; if open, this is how long the customer is waiting.
    ref_end = resolved or now
    delayed_seconds = (
        (ref_end - created).total_seconds() if created else None
    )
    # Assignee dormancy — how long since the last assignment change and
    # still no response. Useful to spot idle queues.
    assignee_idle_seconds = None
    if assigned and not first_resp and doc.get("status") in ("open", "in_progress"):
        assignee_idle_seconds = (now - assigned).total_seconds()

    log = doc.get("activity_log") or []
    # Return most-recent first so the frontend can render top-down.
    log = list(reversed(log))
    return {
        "ticket_id": doc["id"],
        "ticket_no": doc.get("ticket_no"),
        "activity": log,
        "timing": {
            "created_at": doc.get("created_at"),
            "first_response_at": doc.get("first_response_at"),
            "resolved_at": doc.get("resolved_at") or doc.get("closed_at"),
            "assigned_at": doc.get("assigned_at"),
            "response_seconds": response_seconds,
            "response_label": _fmt_duration(response_seconds),
            "resolution_seconds": resolution_seconds,
            "resolution_label": _fmt_duration(resolution_seconds),
            "delayed_seconds": delayed_seconds,
            "delayed_label": _fmt_duration(delayed_seconds),
            "assignee_idle_seconds": assignee_idle_seconds,
            "assignee_idle_label": _fmt_duration(assignee_idle_seconds),
            "is_resolved": bool(resolved),
        },
        "current_assignees": doc.get("assigned_to_names") or [],
    }



# ============= TICKET REPLIES (Iter 116) =============
# In-modal chat pane: staff sends replies from the ticket edit modal,
# customer sees them inside their /me app under the linked grievance.
# Stored in a dedicated `ticket_replies` collection to keep the ticket
# document itself lightweight and grep-able.

class TicketReplyIn(BaseModel):
    body: str = Field(min_length=1, max_length=4000)
    template_id: Optional[str] = None   # for usage-stats bookkeeping


@router.get("/tickets/{tid}/replies")
async def list_ticket_replies(tid: str,
                                user: dict = Depends(get_current_user)):
    """Return all staff replies on this ticket, oldest first (chat
    reading order)."""
    ticket = await db.tickets.find_one(
        {"id": tid, "tenant_id": user["tenant_id"]}, {"_id": 0, "id": 1},
    )
    if not ticket:
        raise HTTPException(404, "Not found")
    rows = await db.ticket_replies.find(
        {"tenant_id": user["tenant_id"], "ticket_id": tid},
        {"_id": 0},
    ).sort("created_at", 1).to_list(500)
    return rows


@router.post("/tickets/{tid}/reply")
async def post_ticket_reply(tid: str, body: TicketReplyIn,
                              user: dict = Depends(require_roles(*_CRM_EDIT_ROLES))):
    """Staff-side compose. Also appends to the ticket's activity log
    and bumps first_response_at if this is the first outgoing reply."""
    ticket = await db.tickets.find_one(
        {"id": tid, "tenant_id": user["tenant_id"]},
        {"_id": 0, "id": 1, "status": 1, "first_response_at": 1},
    )
    if not ticket:
        raise HTTPException(404, "Not found")
    now = now_iso()
    actor = user.get("name") or user.get("email") or user["id"]
    reply = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "ticket_id": tid,
        "author_type": "staff",
        "author_id": user["id"],
        "author_name": actor,
        "body": body.body.strip(),
        "template_id": body.template_id,
        "created_at": now,
    }
    await db.ticket_replies.insert_one(reply)
    reply.pop("_id", None)

    # Also mirror into the ticket's activity log so the timeline shows
    # replies alongside status/priority changes.
    ticket_updates: dict = {"updated_at": now}
    if not ticket.get("first_response_at") and ticket.get("status") == "open":
        ticket_updates["first_response_at"] = now
    await db.tickets.update_one(
        {"id": tid, "tenant_id": user["tenant_id"]},
        {
            "$set": ticket_updates,
            "$push": {"activity_log": {
                "at": now, "by": user["id"], "by_name": actor,
                "kind": "reply", "from": None, "to": None,
                "note": (body.body or "")[:160],
            }},
        },
    )

    # Best-effort template usage bump.
    if body.template_id:
        try:
            await db.reply_templates.update_one(
                {"id": body.template_id, "tenant_id": user["tenant_id"]},
                {"$inc": {"use_count": 1}, "$set": {"last_used_at": now}},
            )
        except Exception:
            pass

    await audit(user["tenant_id"], user["id"], "crm.ticket.reply", tid,
                 meta={"len": len(reply["body"])})
    return reply


# ============= BULK DELETE CLOSED TICKETS (Iter 120) =============
# Superadmin-only, password-confirmed hard-delete. Also purges every
# child record (replies, voice notes) so we don't leak orphaned rows.

class BulkDeleteTicketsIn(BaseModel):
    ticket_ids: List[str]
    password: str


@router.post("/tickets/bulk-delete")
async def bulk_delete_closed_tickets(body: BulkDeleteTicketsIn,
                                        user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    """Superadmin-only hard-delete for closed/resolved tickets. Requires
    the caller's password as a second-factor before touching anything.
    Returns per-ticket outcomes so the UI can show which rows were
    skipped (e.g. still open, wrong tenant, or already gone)."""
    if not body.ticket_ids:
        raise HTTPException(400, "No ticket_ids provided")
    if len(body.ticket_ids) > 500:
        raise HTTPException(400, "Cannot delete more than 500 tickets per request")

    # Re-fetch the user WITH password_hash — get_current_user strips it.
    me = await db.users.find_one(
        {"id": user["id"], "tenant_id": user["tenant_id"]},
        {"_id": 0, "password_hash": 1, "role": 1},
    )
    if not me or not me.get("password_hash"):
        raise HTTPException(401, "Account has no password set — cannot verify")
    if not verify_password(body.password, me["password_hash"]):
        # Small audit signal for security review.
        await audit(user["tenant_id"], user["id"],
                     "crm.ticket.bulk_delete.wrong_password",
                     ",".join(body.ticket_ids[:10]))
        raise HTTPException(401, "Password verification failed")

    # Fetch the requested tickets belonging to THIS tenant. Only those
    # already in a closed/resolved state are eligible — open tickets are
    # never destroyed by this endpoint even if their id is passed in.
    rows = await db.tickets.find(
        {"id": {"$in": body.ticket_ids}, "tenant_id": user["tenant_id"]},
        {"_id": 0, "id": 1, "status": 1, "ticket_no": 1, "voice_id": 1},
    ).to_list(600)
    by_id = {r["id"]: r for r in rows}

    to_delete_ids: list[str] = []
    skipped: list[dict] = []
    for tid in body.ticket_ids:
        row = by_id.get(tid)
        if not row:
            skipped.append({"id": tid, "reason": "not_found"})
            continue
        if row.get("status") not in ("closed", "resolved"):
            skipped.append({"id": tid, "reason": "not_closed",
                             "ticket_no": row.get("ticket_no")})
            continue
        to_delete_ids.append(tid)

    deleted_voice_ids: list[str] = [
        by_id[t].get("voice_id") for t in to_delete_ids if by_id[t].get("voice_id")
    ]

    if to_delete_ids:
        # Iter 121 — Snapshot the full ticket rows (incl. voice_id) BEFORE
        # moving them to the archive, then also snapshot each ticket's
        # replies so a future "restore" can rebuild the full thread.
        full_rows = await db.tickets.find(
            {"id": {"$in": to_delete_ids},
             "tenant_id": user["tenant_id"]},
            {"_id": 0},
        ).to_list(len(to_delete_ids))
        replies_map: dict = {}
        reply_rows = await db.ticket_replies.find(
            {"tenant_id": user["tenant_id"], "ticket_id": {"$in": to_delete_ids}},
            {"_id": 0},
        ).to_list(5000)
        for r in reply_rows:
            replies_map.setdefault(r["ticket_id"], []).append(r)
        archive_expiry = datetime.now(timezone.utc) + timedelta(days=30)
        archive_docs = []
        for t in full_rows:
            archive_docs.append({
                # We reuse the original ticket id as the archive id so
                # restore lookups can round-trip on a single field.
                "id": t["id"],
                "tenant_id": user["tenant_id"],
                "ticket": t,
                "replies": replies_map.get(t["id"], []),
                "archived_at": now_iso(),
                "archived_by": user["id"],
                "archived_by_name": user.get("name") or user.get("email"),
                # datetime object → MongoDB TTL index reaps automatically
                # 30 days after archive; no cron needed.
                "expires_at": archive_expiry,
            })
        if archive_docs:
            await db.tickets_archive.insert_many(archive_docs)
        await db.tickets.delete_many(
            {"id": {"$in": to_delete_ids},
             "tenant_id": user["tenant_id"]},
        )
        # Cascade — replies + voice attachments for these tickets go too.
        await db.ticket_replies.delete_many(
            {"tenant_id": user["tenant_id"], "ticket_id": {"$in": to_delete_ids}},
        )
        if deleted_voice_ids:
            await db.voice_notes.delete_many(
                {"tenant_id": user["tenant_id"], "id": {"$in": deleted_voice_ids}},
            )

    await audit(user["tenant_id"], user["id"], "crm.ticket.bulk_delete",
                 ",".join(to_delete_ids[:20]),
                 meta={"deleted": len(to_delete_ids), "skipped": len(skipped)})
    return {
        "deleted": len(to_delete_ids),
        "deleted_ids": to_delete_ids,
        "skipped": skipped,
        # Iter 121 — reference for the client-triggered PDF download; the
        # client passes these ids to GET /tickets/archive/pdf.
        "archive_expires_at": (
            datetime.now(timezone.utc) + timedelta(days=30)
        ).isoformat() if to_delete_ids else None,
    }


# ============= TICKETS ARCHIVE (Iter 121) =============
# 30-day soft-delete pool for bulk-purged tickets. Archived rows carry
# a copy of the original ticket + its full reply thread so a restore is
# a pure round-trip. A MongoDB TTL index on `expires_at` auto-purges
# past-due rows so operators don't need to sweep manually.

async def ensure_archive_indexes():
    """Idempotent index setup — safe to call every startup."""
    try:
        await db.tickets.create_index([("tenant_id", 1), ("created_at", -1)])
        await db.tickets.create_index([("tenant_id", 1), ("assigned_to", 1), ("status", 1)])
        await db.tickets.create_index([("tenant_id", 1), ("source", 1), ("status", 1), ("created_at", -1)])
        await db.tickets.create_index([("tenant_id", 1), ("id", 1)])
        await db.chat_messages.create_index([("tenant_id", 1), ("created_at", -1)])
        await db.chat_conversations.create_index([("tenant_id", 1), ("status", 1)])
    except Exception:
        pass
    try:
        await db.tickets_archive.create_index("id", unique=True)
        await db.tickets_archive.create_index("tenant_id")
        await db.tickets_archive.create_index(
            "expires_at", expireAfterSeconds=0, name="tickets_archive_ttl",
        )
    except Exception:
        pass


def _days_left(expires_at) -> Optional[int]:
    """Number of whole days until the archive TTL kicks in."""
    if not expires_at:
        return None
    try:
        if isinstance(expires_at, str):
            dt = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
        else:
            dt = expires_at
        # Motor returns Mongo BSON datetimes as tzinfo-naive UTC. Force
        # tz-awareness so the subtraction below doesn't blow up.
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = dt - datetime.now(timezone.utc)
        return max(delta.days, 0)
    except (ValueError, AttributeError, TypeError):
        return None


@router.get("/tickets/archive")
async def list_archived_tickets(user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    """List all archived tickets for this tenant, freshest first."""
    rows = await db.tickets_archive.find(
        {"tenant_id": user["tenant_id"]},
        {"_id": 0},
    ).sort("archived_at", -1).to_list(2000)
    out = []
    for r in rows:
        t = r.get("ticket") or {}
        out.append({
            "id": r["id"],
            "ticket_no": t.get("ticket_no"),
            "customer_name": t.get("customer_name"),
            "phone": t.get("phone"),
            "issue": t.get("issue"),
            "status": t.get("status"),
            "priority": t.get("priority"),
            "mood": t.get("mood"),
            "source": t.get("source"),
            "created_at": t.get("created_at"),
            "resolved_at": t.get("resolved_at") or t.get("closed_at"),
            "archived_at": r.get("archived_at"),
            "archived_by_name": r.get("archived_by_name"),
            "expires_at": r.get("expires_at").isoformat()
                if hasattr(r.get("expires_at"), "isoformat")
                else r.get("expires_at"),
            "days_left": _days_left(r.get("expires_at")),
            "replies_count": len(r.get("replies") or []),
        })
    return out


@router.post("/tickets/archive/{aid}/restore")
async def restore_archived_ticket(aid: str,
                                    user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    """Restore an archived ticket + its replies back to the live
    collections. Idempotent: no-op if the live ticket already exists."""
    arch = await db.tickets_archive.find_one(
        {"id": aid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not arch:
        raise HTTPException(404, "Not in archive")
    live = await db.tickets.find_one(
        {"id": aid, "tenant_id": user["tenant_id"]}, {"_id": 0, "id": 1},
    )
    if not live:
        ticket_doc = arch.get("ticket") or {}
        ticket_doc = {k: v for k, v in ticket_doc.items() if k != "_id"}
        # updated_at bumps so restored tickets sort above older live ones.
        ticket_doc["updated_at"] = now_iso()
        await db.tickets.insert_one(ticket_doc)
        replies = arch.get("replies") or []
        if replies:
            clean = [{k: v for k, v in r.items() if k != "_id"} for r in replies]
            await db.ticket_replies.insert_many(clean)
    await db.tickets_archive.delete_one({"id": aid, "tenant_id": user["tenant_id"]})
    await audit(user["tenant_id"], user["id"], "crm.ticket.archive_restore", aid)
    return {"success": True, "ticket_id": aid}


@router.get("/tickets/archive/pdf")
async def download_archive_pdf(ids: Optional[str] = None,
                                 user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    """Build a PDF snapshot of archived tickets. Called by the
    frontend RIGHT AFTER a successful bulk-delete so superadmins get
    a paper record of what they purged. `?ids=` is a comma-separated
    list; missing → all archived rows for the tenant."""
    from io import BytesIO
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib import colors
    from reportlab.lib.units import cm
    from reportlab.platypus import (
        SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak,
    )

    q = {"tenant_id": user["tenant_id"]}
    if ids:
        wanted = [x.strip() for x in ids.split(",") if x.strip()]
        if wanted:
            q["id"] = {"$in": wanted}
    rows = await db.tickets_archive.find(q, {"_id": 0}).sort(
        "archived_at", -1
    ).to_list(2000)
    if not rows:
        raise HTTPException(404, "Nothing to export")

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=1.5 * cm, rightMargin=1.5 * cm,
        topMargin=1.5 * cm, bottomMargin=1.5 * cm,
        title="Purged Tickets · Archive",
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "title", parent=styles["Heading1"], fontSize=16,
        textColor=colors.HexColor("#7A2E18"), spaceAfter=6,
    )
    sub_style = ParagraphStyle(
        "sub", parent=styles["Normal"], fontSize=9,
        textColor=colors.HexColor("#5C5A55"), spaceAfter=12,
    )
    story = [
        Paragraph("Purged tickets archive", title_style),
        Paragraph(
            f"Generated {datetime.now(timezone.utc).strftime('%d %b %Y %H:%M UTC')} · "
            f"{len(rows)} ticket(s) · Requested by "
            f"{user.get('name') or user.get('email')}",
            sub_style,
        ),
    ]

    header = ["Ticket #", "Customer", "Phone", "Status", "Priority",
              "Filed", "Closed", "Archived"]
    table_data = [header]
    for r in rows:
        t = r.get("ticket") or {}
        table_data.append([
            t.get("ticket_no") or "—",
            (t.get("customer_name") or "—")[:26],
            t.get("phone") or "—",
            t.get("status") or "—",
            t.get("priority") or "—",
            (t.get("created_at") or "")[:10],
            (t.get("resolved_at") or t.get("closed_at") or "")[:10],
            (r.get("archived_at") or "")[:10],
        ])
    tbl = Table(table_data, repeatRows=1, hAlign="LEFT",
                 colWidths=[2.0*cm, 3.3*cm, 2.3*cm, 1.9*cm, 1.6*cm,
                            2.0*cm, 2.0*cm, 2.0*cm])
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F0EFEA")),
        ("TEXTCOLOR",  (0, 0), (-1, 0), colors.HexColor("#5C5A55")),
        ("FONTNAME",   (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE",   (0, 0), (-1, -1), 8),
        ("ALIGN",      (0, 0), (-1, -1), "LEFT"),
        ("VALIGN",     (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW",  (0, 0), (-1, 0), 0.5, colors.HexColor("#B7B3A6")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1),
            [colors.white, colors.HexColor("#FAFAF7")]),
        ("BOX",        (0, 0), (-1, -1), 0.5, colors.HexColor("#E5E2D9")),
    ]))
    story.append(tbl)

    # Per-ticket detail pages so the issue + reply thread survive in
    # PDF form even after the TTL sweeps the archive.
    for r in rows:
        t = r.get("ticket") or {}
        story.append(PageBreak())
        story.append(Paragraph(
            f"<b>{t.get('ticket_no', '—')}</b> · {t.get('customer_name', 'Walk-in')}",
            title_style,
        ))
        story.append(Paragraph(
            f"Status <b>{t.get('status', '—')}</b> · Priority "
            f"<b>{t.get('priority', '—')}</b> · Mood "
            f"<b>{t.get('mood', 'normal')}</b> · Source "
            f"<b>{t.get('source', '—')}</b>",
            sub_style,
        ))
        story.append(Paragraph(f"<b>Issue:</b> {t.get('issue', '')}",
                                styles["Normal"]))
        if t.get("resolution"):
            story.append(Spacer(1, 6))
            story.append(Paragraph(f"<b>Resolution:</b> {t.get('resolution')}",
                                    styles["Normal"]))
        replies = r.get("replies") or []
        if replies:
            story.append(Spacer(1, 8))
            story.append(Paragraph(f"<b>Replies ({len(replies)})</b>",
                                    styles["Normal"]))
            for rep in replies:
                story.append(Paragraph(
                    f"<font size=8 color='#5C5A55'>{rep.get('author_name') or 'Staff'} · "
                    f"{(rep.get('created_at') or '')[:16]}</font><br/>"
                    f"{rep.get('body', '')}",
                    styles["Normal"],
                ))
                story.append(Spacer(1, 4))

    doc.build(story)
    from fastapi.responses import Response
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={
            "Content-Disposition":
                f'attachment; filename="ticket_purge_{datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")}.pdf"',
        },
    )


# ============= AUDIT LOG · BULK-DELETE EVENTS (Iter 121) =============
@router.get("/admin/audit/ticket-purges")
async def audit_ticket_purges(limit: int = 200,
                                 user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    """Surface every `crm.ticket.bulk_delete` audit event so ownership
    of destructive actions stays traceable. Also includes the
    `wrong_password` attempts for security review."""
    q = {
        "tenant_id": user["tenant_id"],
        "action": {"$in": [
            "crm.ticket.bulk_delete",
            "crm.ticket.bulk_delete.wrong_password",
            "crm.ticket.archive_restore",
        ]},
    }
    rows = await db.audit_logs.find(q, {"_id": 0}).sort("at", -1).to_list(max(50, min(limit, 1000)))
    # Attach the actor's name for nice rendering. One-shot dedup lookup.
    user_ids = list({r.get("user_id") for r in rows if r.get("user_id")})
    umap: dict = {}
    if user_ids:
        for u in await db.users.find(
            {"id": {"$in": user_ids}, "tenant_id": user["tenant_id"]},
            {"_id": 0, "id": 1, "name": 1, "email": 1},
        ).to_list(500):
            umap[u["id"]] = u
    for r in rows:
        actor = umap.get(r.get("user_id"))
        r["actor_name"]  = actor.get("name")  if actor else None
        r["actor_email"] = actor.get("email") if actor else None
    return rows



# =====================================================================
# Iter 133 — AI Triage endpoints
# =====================================================================
# Read-only for most CRM roles; only admin/superadmin can toggle the
# auto-reply setting or approve/edit the AI's suggested reply.
_AI_TOGGLE_ROLES = (ROLE_SUPERADMIN, ROLE_ADMIN)


@router.get("/tickets/{tid}/ai-analysis")
async def get_ticket_ai_analysis(tid: str,
                                   user: dict = Depends(require_roles(*_CRM_EDIT_ROLES))):
    """Return the AI triage payload for a ticket. Superadmin gets the
    extended 5W report; everyone else gets the trimmed version."""
    row = await db.ticket_ai_analysis.find_one(
        {"ticket_id": tid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not row:
        return {"status": "pending", "ticket_id": tid}
    if user.get("role") != ROLE_SUPERADMIN:
        row.pop("superadmin_report", None)
    return row


class AIApproveIn(BaseModel):
    body: Optional[str] = None  # allow admin to edit before sending


@router.post("/tickets/{tid}/ai-approve-reply")
async def approve_ai_reply(tid: str, body: AIApproveIn,
                             user: dict = Depends(require_roles(*_AI_TOGGLE_ROLES))):
    """Post the AI's suggested reply (optionally edited) as a normal
    staff reply. Marks the analysis as sent so the yellow box collapses.
    Iter 133 fix — restricted to admin/superadmin to prevent office
    users from sending customer-facing AI replies."""
    analysis = await db.ticket_ai_analysis.find_one(
        {"ticket_id": tid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not analysis:
        raise HTTPException(404, "No AI analysis to approve")
    text = (body.body or analysis.get("suggested_reply") or "").strip()
    if not text:
        raise HTTPException(400, "Reply body is empty")
    now = now_iso()
    actor = user.get("name") or user.get("email") or user["id"]
    reply = {
        "id": new_id(), "tenant_id": user["tenant_id"], "ticket_id": tid,
        "author_type": "staff",
        "author_id": user["id"],
        "author_name": actor,
        "body": text,
        "template_id": None,
        "from_ai_suggestion": True,
        "created_at": now,
    }
    await db.ticket_replies.insert_one(reply)
    ticket = await db.tickets.find_one(
        {"id": tid, "tenant_id": user["tenant_id"]},
        {"_id": 0, "first_response_at": 1, "status": 1},
    )
    patch: dict = {"updated_at": now}
    if ticket and not ticket.get("first_response_at") \
            and ticket.get("status") == "open":
        patch["first_response_at"] = now
    await db.tickets.update_one(
        {"id": tid, "tenant_id": user["tenant_id"]},
        {"$set": patch,
         "$push": {"activity_log": {
             "at": now, "by": user["id"], "by_name": actor,
             "kind": "ai_reply_approved", "from": None, "to": None,
             "note": text[:160],
         }}},
    )
    await db.ticket_ai_analysis.update_one(
        {"ticket_id": tid, "tenant_id": user["tenant_id"]},
        {"$set": {"sent_as_reply": True, "sent_as_reply_at": now,
                  "sent_by": user["id"], "sent_by_name": actor}},
    )
    await audit(user["tenant_id"], user["id"], "crm.ai.approve_reply", tid)
    reply.pop("_id", None)
    return reply


@router.post("/tickets/{tid}/ai-regenerate")
async def regenerate_ai_analysis(tid: str,
                                   user: dict = Depends(require_roles(*_CRM_EDIT_ROLES))):
    """Force a fresh AI pass — useful when a first attempt failed or
    after context changed (new payment, new SR)."""
    ticket = await db.tickets.find_one(
        {"id": tid, "tenant_id": user["tenant_id"]}, {"_id": 0, "id": 1},
    )
    if not ticket:
        raise HTTPException(404, "Ticket not found")
    await db.ticket_ai_analysis.update_one(
        {"ticket_id": tid, "tenant_id": user["tenant_id"]},
        {"$set": {"status": "pending", "regen_at": now_iso()}},
        upsert=True,
    )
    import asyncio as _asyncio
    _asyncio.create_task(run_ticket_ai_triage(tid, user["tenant_id"]))
    await audit(user["tenant_id"], user["id"], "crm.ai.regenerate", tid)
    return {"success": True, "status": "queued"}


class AITranslateIn(BaseModel):
    language: str  # "ml" | "both"


@router.post("/tickets/{tid}/ai-translate-reply")
async def translate_ai_reply(tid: str, body: AITranslateIn,
                               user: dict = Depends(require_roles(*_CRM_EDIT_ROLES))):
    """Iter 138 — Translate the English AI-suggested reply into
    Malayalam (`language="ml"`) or produce a bilingual English+Malayalam
    variant (`language="both"`). Cached on the analysis doc so a
    subsequent request is instant."""
    lang = (body.language or "").strip().lower()
    if lang not in ("ml", "both"):
        raise HTTPException(400, "language must be 'ml' or 'both'")
    analysis = await db.ticket_ai_analysis.find_one(
        {"ticket_id": tid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not analysis:
        raise HTTPException(404, "AI analysis not ready yet")
    en_text = (analysis.get("suggested_reply") or "").strip()
    if not en_text:
        raise HTTPException(400, "No English reply to translate")

    # Return cached if we already have it.
    cached_ml = (analysis.get("suggested_reply_ml") or "").strip()
    cached_bi = (analysis.get("suggested_reply_bilingual") or "").strip()
    if lang == "ml" and cached_ml:
        return {"language": "ml", "text": cached_ml, "cached": True}
    if lang == "both" and cached_bi:
        return {"language": "both", "text": cached_bi, "cached": True}

    # Run the LLM translation.
    from crm_ai_service import _translate_reply
    translated = await _translate_reply(en_text, lang)
    if not translated:
        raise HTTPException(502, "Translation failed — try regenerate")

    patch = {}
    if lang == "ml":
        patch["suggested_reply_ml"] = translated
    else:
        patch["suggested_reply_bilingual"] = translated
    await db.ticket_ai_analysis.update_one(
        {"ticket_id": tid, "tenant_id": user["tenant_id"]}, {"$set": patch},
    )
    await audit(user["tenant_id"], user["id"], "crm.ai.translate_reply", tid,
                meta={"language": lang})
    return {"language": lang, "text": translated, "cached": False}


class AIRewriteIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    tone: Optional[str] = "professional"  # professional|empathetic|formal_apologetic|concise|friendly


@router.post("/ai/rewrite-reply")
async def rewrite_reply(body: AIRewriteIn,
                          user: dict = Depends(require_roles(*_CRM_EDIT_ROLES))):
    """Iter 208 — Magic Rewrite. Takes a rough staff draft and returns a
    polished customer-care reply using the same Rigo LLM stack. Used by
    both the CRM Chat composer and the Ticket reply pane."""
    from crm_ai_service import _rewrite_reply
    draft = (body.text or "").strip()
    if not draft:
        raise HTTPException(400, "text is required")
    tone = (body.tone or "professional").strip().lower()
    rewritten = await _rewrite_reply(draft, tone)
    if not rewritten:
        raise HTTPException(502, "Rewrite failed — please try again")
    await audit(user["tenant_id"], user["id"], "crm.ai.rewrite_reply",
                meta={"tone": tone, "chars_in": len(draft),
                       "chars_out": len(rewritten)})
    return {"tone": tone, "rewritten": rewritten}


class AIToggleIn(BaseModel):
    enabled: bool


@router.get("/crm-ai-settings")
async def get_crm_ai_settings(user: dict = Depends(require_roles(*_CRM_EDIT_ROLES))):
    """Small settings surface used by the Tickets header toggle."""
    row = await db.tenant_settings.find_one(
        {"tenant_id": user["tenant_id"], "key": "crm_ai_auto_reply"},
        {"_id": 0, "value": 1, "updated_at": 1, "updated_by_name": 1},
    )
    return {
        "auto_reply_enabled": bool(row and row.get("value") is True),
        "updated_at": (row or {}).get("updated_at"),
        "updated_by_name": (row or {}).get("updated_by_name"),
    }


@router.put("/crm-ai-settings")
async def put_crm_ai_settings(body: AIToggleIn,
                                user: dict = Depends(require_roles(*_AI_TOGGLE_ROLES))):
    now = now_iso()
    await db.tenant_settings.update_one(
        {"tenant_id": user["tenant_id"], "key": "crm_ai_auto_reply"},
        {"$set": {"value": bool(body.enabled),
                  "updated_at": now,
                  "updated_by": user["id"],
                  "updated_by_name": user.get("name") or user.get("email")}},
        upsert=True,
    )
    await audit(user["tenant_id"], user["id"], "crm.ai.toggle_auto_reply",
                 meta={"enabled": bool(body.enabled)})
    return {"success": True, "enabled": bool(body.enabled)}


@router.get("/crm-auto-assign-settings")
async def get_auto_assign_settings(user: dict = Depends(require_roles(*_CRM_EDIT_ROLES))):
    """Iter 141 — tenant-wide toggle: fire skill-based auto-assign the
    moment a ticket is created."""
    row = await db.tenant_settings.find_one(
        {"tenant_id": user["tenant_id"], "key": "tickets_auto_assign_enabled"},
        {"_id": 0, "value": 1, "updated_at": 1, "updated_by_name": 1},
    )
    return {
        "enabled": bool(row and row.get("value") is True),
        "updated_at": (row or {}).get("updated_at"),
        "updated_by_name": (row or {}).get("updated_by_name"),
    }


@router.put("/crm-auto-assign-settings")
async def put_auto_assign_settings(body: AIToggleIn,
                                     user: dict = Depends(require_roles(*_AI_TOGGLE_ROLES))):
    now = now_iso()
    await db.tenant_settings.update_one(
        {"tenant_id": user["tenant_id"], "key": "tickets_auto_assign_enabled"},
        {"$set": {"value": bool(body.enabled),
                    "updated_at": now,
                    "updated_by": user["id"],
                    "updated_by_name": user.get("name") or user.get("email")}},
        upsert=True,
    )
    await audit(user["tenant_id"], user["id"], "crm.tickets.toggle_auto_assign",
                 meta={"enabled": bool(body.enabled)})
    return {"success": True, "enabled": bool(body.enabled)}

