"""Module 4: CRM & Lead Management — leads pipeline, follow-ups, tickets."""
import csv
import io
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import Optional, List
from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR,
    ROLE_OFFICE, ROLE_OFFICE_NEW,
)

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


class TicketUpdateIn(BaseModel):
    status: Optional[str] = None
    assigned_to: Optional[str] = None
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
    res = await db.leads.update_one(
        {"id": lid, "tenant_id": user["tenant_id"]},
        {"$set": body.model_dump()},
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
    }
    await db.tickets.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "crm.ticket.create", doc["ticket_no"])
    doc.pop("_id", None)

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
    return await db.tickets.find(q, {"_id": 0}).sort("created_at", -1).to_list(100000)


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
        w = csv.writer(buf)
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
    if update.get("status") in ("resolved", "closed"):
        update[f"{update['status']}_at"] = now_iso()
    update["updated_at"] = now_iso()
    res = await db.tickets.update_one(
        {"id": tid, "tenant_id": user["tenant_id"]},
        {"$set": update},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "crm.ticket.update", tid, meta=update)
    return {"success": True}
