"""WhatsApp broadcasts: audience filters, approval flow, scheduled sending, delivery reports."""
import asyncio
import re
from datetime import datetime, timezone
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from core import db, require_roles, now_iso, new_id, audit
import whatsapp_core as W

router = APIRouter(prefix="/crm/whatsapp/broadcasts", tags=["whatsapp-broadcasts"])
STAFF = require_roles("superadmin", "admin", "manager", "office_staff", "office")
SUPER = require_roles("superadmin")
PARTNER_TYPES = ["doctor", "pharmacy", "lab", "ambulance", "equipment_rental"]


class Filters(BaseModel):
    package_ids: List[str] = Field(default_factory=list)
    plan_status: Optional[Literal["active", "expired"]] = None
    state_id: Optional[str] = None
    district_id: Optional[str] = None
    lsgd_id: Optional[str] = None
    zone_id: Optional[str] = None
    ward_ids: List[str] = Field(default_factory=list)
    has_dues: bool = False
    due_min: Optional[float] = Field(None, ge=0)
    overdue_days: Optional[int] = Field(None, ge=1, le=3650)


class Audience(BaseModel):
    kind: Literal["customers", "partners", "picked"] = "customers"
    partner_types: List[str] = Field(default_factory=list)
    picked: List[dict] = Field(default_factory=list, max_length=2000)  # [{kind, id}]
    filters: Filters = Field(default_factory=Filters)


async def _dues(tid: str) -> dict:
    from customer_due_link_routes import _UNPAID, _DEAD
    out = {}
    async for g in db.invoices.aggregate([
            {"$match": {"tenant_id": tid, "payment_status": {"$in": _UNPAID}, "status": {"$nin": _DEAD}, "customer_id": {"$ne": None}}},
            {"$group": {"_id": "$customer_id", "due": {"$sum": {"$ifNull": ["$balance_due", "$total"]}},
                        "oldest": {"$min": {"$ifNull": ["$due_date", "$date"]}}, "n": {"$sum": 1}}}]):
        if (g.get("due") or 0) > 0:
            out[g["_id"]] = g
    return out


def _cust_row(c: dict, dues: dict) -> dict:
    g = dues.get(c["id"]) or {}
    nm = c.get("name") or "Customer"
    return {"kind": "customer", "id": c["id"], "name": nm, "phone": W.wa_phone(c.get("phone")),
            "fields": {"customer_name": nm, "first_name": nm.split(" ")[0], "phone": c.get("phone") or "",
                       "customer_id": c.get("customer_code") or c["id"][:8], "mr_no": c.get("mr_no") or "-", "company": "Rescigo Health",
                       "due_amount": f"{float(g.get('due') or 0):,.2f}", "bill_count": str(g.get("n") or 0)}}


def _partner_row(p: dict) -> dict:
    nm = p.get("name") or "Partner"
    return {"kind": "partner", "id": p["id"], "name": nm, "phone": W.wa_phone(p.get("phone")),
            "fields": {"customer_name": nm, "first_name": nm.split(" ")[0], "phone": p.get("phone") or "", "company": "Rescigo Health"}}


CUST_PROJ = {"_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1, "mr_no": 1}


async def resolve(tid: str, a: Audience) -> list:
    rows = []
    if a.kind == "picked":
        cids = [x.get("id") for x in a.picked if x.get("kind") == "customer"]
        pids = [x.get("id") for x in a.picked if x.get("kind") == "partner"]
        dues = await _dues(tid) if cids else {}
        rows += [_cust_row(c, dues) async for c in db.customers.find({"tenant_id": tid, "id": {"$in": cids}}, CUST_PROJ)]
        rows += [_partner_row(p) async for p in db.service_partners.find({"tenant_id": tid, "id": {"$in": pids}}, {"_id": 0, "id": 1, "name": 1, "phone": 1})]
    elif a.kind == "partners":
        q = {"tenant_id": tid, "status": {"$nin": ["deleted", "rejected", "suspended"]}}
        if a.partner_types:
            q["subcategory"] = {"$in": a.partner_types}
        rows = [_partner_row(p) async for p in db.service_partners.find(q, {"_id": 0, "id": 1, "name": 1, "phone": 1})]
    else:
        f = a.filters
        q = {"tenant_id": tid, "status": {"$nin": ["deleted", "rejected"]}}
        if f.package_ids:
            q["package_id"] = {"$in": f.package_ids}
        if f.plan_status == "active":
            q["service_status"] = "active"
        elif f.plan_status == "expired":
            q["service_status"] = {"$in": ["inactive", None]}
        for k in ("state_id", "district_id", "lsgd_id", "zone_id"):
            if getattr(f, k):
                q[k] = getattr(f, k)
        if f.ward_ids:
            q["ward_id"] = {"$in": f.ward_ids}
        dues = await _dues(tid)
        if f.has_dues or f.due_min is not None or f.overdue_days:
            today = datetime.now(W.IST).date()
            keep = set()
            for cid, g in dues.items():
                if f.due_min is not None and float(g["due"]) <= f.due_min:
                    continue
                if f.overdue_days:
                    try:
                        if (today - datetime.fromisoformat(str(g["oldest"])[:10]).date()).days <= f.overdue_days:
                            continue
                    except (TypeError, ValueError):
                        continue
                keep.add(cid)
            q["id"] = {"$in": list(keep)}
        rows = [_cust_row(c, dues) async for c in db.customers.find(q, CUST_PROJ)]
    stop = {o["phone"] async for o in db.wa_optouts.find({"tenant_id": tid}, {"_id": 0, "phone": 1})}
    seen, out = set(), []
    for r in rows:
        if r["phone"] and r["phone"] not in seen and r["phone"] not in stop:
            seen.add(r["phone"])
            out.append(r)
    return out


@router.get("/options")
async def options(user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    locs = await db.locations.find({"tenant_id": tid}, {"_id": 0, "id": 1, "name": 1, "type": 1, "parent_id": 1}).sort("name", 1).to_list(20000)
    return {"packages": await db.packages.find({"tenant_id": tid}, {"_id": 0, "id": 1, "name": 1}).sort("name", 1).to_list(500),
            "locations": locs, "health_zones": await db.health_zones.find({"tenant_id": tid}, {"_id": 0, "id": 1, "name": 1}).sort("name", 1).to_list(500),
            "partner_types": PARTNER_TYPES}


@router.post("/audience")
async def audience_preview(a: Audience, user: dict = Depends(STAFF)):
    rows = await resolve(user["tenant_id"], a)
    return {"count": len(rows), "sample": [{k: r[k] for k in ("kind", "name", "phone")} for r in rows[:8]]}


@router.post("/upload")
async def upload(file: UploadFile = File(...), user: dict = Depends(STAFF)):
    from storage import APP_NAME, put_object
    data = await file.read()
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(400, "File must be under 15 MB")
    ct = file.content_type or "application/octet-stream"
    if not (ct == "application/pdf" or ct.startswith("image/")):
        raise HTTPException(400, "Attach a PDF or an image")
    fid = new_id()
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", file.filename or "attachment")[:80]
    path = f"{APP_NAME}/whatsapp/{user['tenant_id']}/{fid}-{name}"
    await asyncio.to_thread(put_object, path, data, ct)
    await db.wa_files.insert_one({"id": fid, "tenant_id": user["tenant_id"], "path": path, "name": name, "content_type": ct,
                                  "size": len(data), "by": user["id"], "at": now_iso()})
    return {"url": W.doc_link("file", fid, days=90), "name": name, "content_type": ct}


class BroadcastIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    audience: Audience
    template_id: str
    mapping: List[str] = Field(default_factory=list, max_length=20)
    doc_url: Optional[str] = Field(None, max_length=600, pattern=r"^https://")
    doc_name: Optional[str] = Field(None, max_length=120)
    schedule_at: Optional[str] = None


def _when(v: Optional[str]) -> Optional[str]:
    if not v:
        return None
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(400, "Invalid schedule time") from None
    d = d if d.tzinfo else d.replace(tzinfo=W.IST)
    return d.astimezone(timezone.utc).isoformat()


@router.post("")
async def create(body: BroadcastIn, user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    tpl = await db.wa_templates.find_one({"id": body.template_id, "tenant_id": tid}, {"_id": 0})
    if not tpl:
        raise HTTPException(404, "Template not found")
    if len(body.mapping) < tpl.get("var_count", 0):
        raise HTTPException(400, f"Fill all {tpl['var_count']} blanks in the template")
    count = len(await resolve(tid, body.audience))
    if not count:
        raise HTTPException(400, "No one matches this audience")
    sched = _when(body.schedule_at)
    is_super = user.get("role") == "superadmin"
    doc = {"id": new_id(), "tenant_id": tid, **body.model_dump(exclude={"schedule_at"}), "schedule_at": sched,
           "template_name": tpl["name"], "template_body": tpl["body"], "estimated": count,
           "status": ("scheduled" if sched and sched > datetime.now(timezone.utc).isoformat() else "approved") if is_super else "pending_approval",
           "created_by": user["id"], "created_by_name": user.get("name") or user.get("email"), "created_at": now_iso(),
           **({"approved_by_name": user.get("name") or user.get("email"), "approved_at": now_iso()} if is_super else {})}
    await db.wa_broadcasts.insert_one(dict(doc))
    await audit(tid, user["id"], "whatsapp.broadcast.create", doc["id"], meta={"name": body.name, "count": count, "status": doc["status"]})
    if doc["status"] == "approved":
        W.spawn(run_broadcast(doc["id"]))
    doc.pop("_id", None)
    return doc


@router.get("")
async def list_broadcasts(user: dict = Depends(STAFF)):
    return await db.wa_broadcasts.find({"tenant_id": user["tenant_id"]}, {"_id": 0}).sort("created_at", -1).to_list(200)


@router.get("/{bid}")
async def get_broadcast(bid: str, user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    b = await db.wa_broadcasts.find_one({"id": bid, "tenant_id": tid}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Broadcast not found")
    msgs = await db.wa_messages.find({"tenant_id": tid, "broadcast_id": bid}, {"_id": 0, "id": 1, "phone": 1, "status": 1, "error": 1,
                                                                             "replied": 1, "conversation_id": 1, "created_at": 1}).to_list(20000)
    names = {c["id"]: c.get("name") async for c in db.wa_conversations.find(
        {"id": {"$in": list({m.get("conversation_id") for m in msgs})}}, {"_id": 0, "id": 1, "name": 1})}
    counts = {k: 0 for k in ("sent", "delivered", "read", "failed", "replied")}
    for m in msgs:
        st = m.get("status")
        if st in ("sent", "delivered", "read"):
            counts["sent"] += 1
            counts["delivered"] += st in ("delivered", "read")
            counts["read"] += st == "read"
        elif st == "failed":
            counts["failed"] += 1
        counts["replied"] += bool(m.get("replied"))
        m["name"] = names.get(m.get("conversation_id"))
    return {**b, "report": counts, "recipients": msgs}


class RejectIn(BaseModel):
    reason: str = Field(min_length=2, max_length=500)


async def _pending(tid: str, bid: str) -> dict:
    b = await db.wa_broadcasts.find_one({"id": bid, "tenant_id": tid}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Broadcast not found")
    if b["status"] != "pending_approval":
        raise HTTPException(400, "This broadcast is not waiting for approval")
    return b


@router.post("/{bid}/approve")
async def approve(bid: str, user: dict = Depends(SUPER)):
    tid = user["tenant_id"]
    b = await _pending(tid, bid)
    future = b.get("schedule_at") and b["schedule_at"] > datetime.now(timezone.utc).isoformat()
    st = "scheduled" if future else "approved"
    await db.wa_broadcasts.update_one({"id": bid}, {"$set": {"status": st, "approved_by": user["id"], "approved_by_name": user.get("name") or user.get("email"),
                                                            "approved_at": now_iso()}})
    await audit(tid, user["id"], "whatsapp.broadcast.approve", bid)
    if st == "approved":
        W.spawn(run_broadcast(bid))
    return {"status": st}


@router.post("/{bid}/reject")
async def reject(bid: str, body: RejectIn, user: dict = Depends(SUPER)):
    tid = user["tenant_id"]
    await _pending(tid, bid)
    await db.wa_broadcasts.update_one({"id": bid}, {"$set": {"status": "rejected", "reject_reason": body.reason,
                                                            "rejected_by_name": user.get("name") or user.get("email"), "rejected_at": now_iso()}})
    await audit(tid, user["id"], "whatsapp.broadcast.reject", bid, meta={"reason": body.reason})
    return {"status": "rejected"}


@router.post("/{bid}/cancel")
async def cancel(bid: str, user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    b = await db.wa_broadcasts.find_one({"id": bid, "tenant_id": tid}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Broadcast not found")
    if b["status"] not in ("pending_approval", "scheduled"):
        raise HTTPException(400, "Only waiting or scheduled broadcasts can be cancelled")
    if user.get("role") != "superadmin" and b["created_by"] != user["id"]:
        raise HTTPException(403, "Only the creator or the superadmin can cancel this")
    await db.wa_broadcasts.update_one({"id": bid}, {"$set": {"status": "cancelled", "cancelled_at": now_iso()}})
    await audit(tid, user["id"], "whatsapp.broadcast.cancel", bid)
    return {"status": "cancelled"}


async def run_broadcast(bid: str):
    r = await db.wa_broadcasts.find_one_and_update({"id": bid, "status": {"$in": ["approved", "scheduled"]}},
                                                  {"$set": {"status": "sending", "started_at": now_iso()}})
    if not r:
        return
    tid = r["tenant_id"]
    try:
        tpl = await db.wa_templates.find_one({"id": r["template_id"], "tenant_id": tid}, {"_id": 0}) or \
            {"name": r["template_name"], "body": r["template_body"], "header_type": "document" if r.get("doc_url") else "none"}
        rows = await resolve(tid, Audience(**r["audience"]))
        doc = {"url": r["doc_url"], "name": r.get("doc_name") or "attachment.pdf"} if r.get("doc_url") else None
        sent = failed = 0
        for row in rows:
            m = await W.send_message(tid, row["phone"], template=tpl, values=W.build_vars(r.get("mapping"), row["fields"], tpl),
                                     doc=doc if tpl.get("header_type") in ("document", "image") else None,
                                     broadcast_id=bid, dedupe=f"bc:{bid}:{row['phone']}", name=row["name"])
            if m:
                sent += m.get("status") == "sent"
                failed += m.get("status") == "failed"
            await asyncio.sleep(0.15)
        final = "failed" if rows and not sent else "sent"
        await db.wa_broadcasts.update_one({"id": bid}, {"$set": {"status": final, "finished_at": now_iso(), "total": len(rows),
                                                                **({"error": "Every send failed — see each recipient's reason"} if final == "failed" else {}),
                                                                "sent_count": sent, "failed_count": failed}})
    except Exception as e:  # noqa: BLE001
        W.log.warning("broadcast %s failed: %s", bid, e)
        await db.wa_broadcasts.update_one({"id": bid}, {"$set": {"status": "failed", "error": str(e)[:200]}})


async def run_due_broadcasts():
    now = datetime.now(timezone.utc).isoformat()
    async for b in db.wa_broadcasts.find({"status": "scheduled", "schedule_at": {"$lte": now}}, {"_id": 0, "id": 1}):
        await run_broadcast(b["id"])
