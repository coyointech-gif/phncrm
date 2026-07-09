"""Module 4: CRM & Lead Management — leads pipeline, follow-ups, tickets."""
from fastapi import APIRouter, Depends, HTTPException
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
    leads = await db.leads.find(q, {"_id": 0}).sort("created_at", -1).to_list(2000)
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
@router.post("/tickets")
async def create_ticket(body: TicketIn,
                         user: dict = Depends(require_roles(*_CRM_EDIT_ROLES))):
    if body.status not in TICKET_STATUSES:
        raise HTTPException(400, "Invalid status")
    if not body.customer_id and not body.customer_name:
        raise HTTPException(400, "customer_id or customer_name required")
    # generate ticket number
    seq_doc = await db.ticket_sequence.find_one_and_update(
        {"tenant_id": user["tenant_id"]},
        {"$inc": {"seq": 1}},
        upsert=True, return_document=True,
    )
    seq = seq_doc.get("seq", 1)
    doc = {
        "id": new_id(), "tenant_id": user["tenant_id"],
        "ticket_no": f"TKT-{seq:06d}",
        **body.model_dump(),
        "created_by": user["id"], "created_at": now_iso(),
    }
    await db.tickets.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "crm.ticket.create", doc["ticket_no"])
    doc.pop("_id", None)
    return doc


@router.get("/tickets")
async def list_tickets(status: Optional[str] = None, priority: Optional[str] = None,
                        user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if status:
        q["status"] = status
    if priority:
        q["priority"] = priority
    return await db.tickets.find(q, {"_id": 0}).sort("created_at", -1).to_list(1000)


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
