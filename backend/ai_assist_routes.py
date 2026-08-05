"""Iter 141 · AI Handoff Queue · AI Coverage Metrics · Skill-Based Auto-Assign.

Backend surface (all under /api/…):
- GET  /crm/handoff-queue                     — list every safety-flagged conversation
- POST /crm/handoff-queue/{cid}/reactivate    — clear the safety flag + re-activate customer
- POST /crm/handoff-queue/{cid}/dismiss       — dismiss (keeps flag off but leaves customer inactive)
- GET  /analytics/ai-coverage                 — 7-day AI vs staff reply breakdown
- POST /crm/tickets/{tid}/auto-assign         — pick the best agent by skills + workload
"""
from __future__ import annotations
import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from core import (
    db, now_iso, get_current_user, require_roles, audit,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR,
    ROLE_OFFICE, ROLE_OFFICE_NEW, ROLE_HR,
)

log = logging.getLogger("rescigo.ai_assist")

router = APIRouter()

_STAFF_ROLES = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR,
                ROLE_OFFICE, ROLE_OFFICE_NEW, ROLE_HR)
_MANAGE_ROLES = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)


# ────────────────────────── AI Handoff Queue ──────────────────────────

@router.get("/crm/handoff-queue")
async def list_handoff_queue(
    limit: int = 100,
    user: dict = Depends(require_roles(*_STAFF_ROLES)),
):
    """Return every conversation with safety_flag=true, newest first.
    Each row is enriched with the last offending message text + a
    minimal customer snapshot for the queue UI."""
    tid = user["tenant_id"]
    convs = await db.chat_conversations.find(
        {"tenant_id": tid, "safety_flag": True},
        {"_id": 0},
    ).sort("safety_flagged_at", -1).to_list(max(1, min(limit, 500)))

    out: list[dict] = []
    for conv in convs:
        cust = None
        if conv.get("customer_id"):
            cust = await db.customers.find_one(
                {"id": conv["customer_id"], "tenant_id": tid},
                {"_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1,
                 "service_status": 1, "security_flag_reason": 1},
            )
        # Fetch the last customer message BEFORE the safety event fired.
        # In practice the flagged event is the most recent customer msg;
        # the immediate handoff bot message follows it.
        offender = None
        async for m in db.chat_messages.find(
            {"conversation_id": conv["id"], "sender": "customer"},
            {"_id": 0, "text": 1, "created_at": 1},
        ).sort("created_at", -1).limit(1):
            offender = m
        out.append({
            "conversation_id": conv["id"],
            "customer_id": conv.get("customer_id"),
            "customer_name": (cust or {}).get("name") or conv.get("customer_name"),
            "customer_phone": (cust or {}).get("phone") or conv.get("customer_phone"),
            "customer_code": (cust or {}).get("customer_code"),
            "customer_status": (cust or {}).get("service_status"),
            "safety_reason": conv.get("safety_reason"),
            "safety_matched": conv.get("safety_matched"),
            "safety_flagged_at": conv.get("safety_flagged_at"),
            "offending_message": offender,
            "status": conv.get("status"),
        })
    return out


@router.get("/crm/handoff-queue/count")
async def handoff_queue_count(
    user: dict = Depends(require_roles(*_STAFF_ROLES)),
):
    """Lightweight counter for the CRM nav badge."""
    n = await db.chat_conversations.count_documents(
        {"tenant_id": user["tenant_id"], "safety_flag": True},
    )
    return {"count": n}


@router.post("/crm/handoff-queue/{cid}/reactivate")
async def reactivate_handoff(
    cid: str,
    user: dict = Depends(require_roles(*_MANAGE_ROLES)),
):
    """Senior-staff action — clears the conversation's safety_flag and
    resets the customer to `service_status=active`."""
    tid = user["tenant_id"]
    conv = await db.chat_conversations.find_one(
        {"id": cid, "tenant_id": tid}, {"_id": 0},
    )
    if not conv:
        raise HTTPException(404, "Conversation not found")
    await db.chat_conversations.update_one(
        {"id": cid, "tenant_id": tid},
        {"$set": {
            "safety_flag": False,
            "safety_cleared_at": now_iso(),
            "safety_cleared_by": user["id"],
            "status": "open",
        }},
    )
    if conv.get("customer_id"):
        await db.customers.update_one(
            {"id": conv["customer_id"], "tenant_id": tid},
            {"$set": {
                "service_status": "active",
                "security_flag_reason": None,
                "security_reactivated_at": now_iso(),
                "security_reactivated_by": user["id"],
                "updated_at": now_iso(),
            }},
        )
    await audit(tid, user["id"], "chat.handoff.reactivate", cid,
                 meta={"reason": conv.get("safety_reason")})
    return {"success": True}


@router.post("/crm/handoff-queue/{cid}/dismiss")
async def dismiss_handoff(
    cid: str,
    user: dict = Depends(require_roles(*_MANAGE_ROLES)),
):
    """Dismiss the handoff (clears the flag off the queue) WITHOUT
    reactivating the customer. Use when the flag was a false positive
    but the customer is being deliberately kept inactive by ops."""
    tid = user["tenant_id"]
    r = await db.chat_conversations.update_one(
        {"id": cid, "tenant_id": tid, "safety_flag": True},
        {"$set": {
            "safety_flag": False,
            "safety_dismissed_at": now_iso(),
            "safety_dismissed_by": user["id"],
        }},
    )
    if not r.matched_count:
        raise HTTPException(404, "Not found or already cleared")
    await audit(tid, user["id"], "chat.handoff.dismiss", cid)
    return {"success": True}


# ────────────────────────── AI Coverage Metrics ──────────────────────────

@router.get("/analytics/ai-coverage")
async def ai_coverage(
    days: int = 7,
    user: dict = Depends(require_roles(*_STAFF_ROLES)),
):
    """Return last-N-day counts of customer messages, AI replies, and
    staff replies. `resolution_rate` = ai / (ai + staff)."""
    tid = user["tenant_id"]
    days = max(1, min(days, 90))
    # Align the aggregation start with the beginning of the earliest
    # calendar bucket in the series so the totals equal the sum of the
    # visible daily buckets.
    today = datetime.now(timezone.utc).date()
    start_day = today - timedelta(days=days - 1)
    since = datetime(start_day.year, start_day.month, start_day.day,
                       tzinfo=timezone.utc).isoformat()

    # Group per-day + per-role using a single aggregation.
    pipeline = [
        {"$match": {"tenant_id": tid, "created_at": {"$gte": since}}},
        {"$group": {
            "_id": {
                "day": {"$substrBytes": ["$created_at", 0, 10]},
                "sender": "$sender",
                "kind": "$kind",
            },
            "n": {"$sum": 1},
        }},
    ]
    per_day: dict = defaultdict(lambda: {"ai": 0, "staff": 0, "customer": 0, "bot": 0})
    total = {"ai": 0, "staff": 0, "customer": 0, "bot": 0}
    async for g in db.chat_messages.aggregate(pipeline):
        day = g["_id"].get("day")
        sender = g["_id"].get("sender") or ""
        kind = g["_id"].get("kind") or ""
        n = int(g.get("n") or 0)
        # An AI reply is either sender="bot" with kind starting "auto_ai",
        # OR sender="staff" with sender_id="ai" (silent mode).
        if kind.startswith("auto_ai"):
            per_day[day]["ai"] += n; total["ai"] += n
        elif sender == "staff":
            per_day[day]["staff"] += n; total["staff"] += n
        elif sender == "customer":
            per_day[day]["customer"] += n; total["customer"] += n
        elif sender == "bot":
            per_day[day]["bot"] += n; total["bot"] += n

    ai = total["ai"]; staff = total["staff"]
    resolution_rate = round((ai / (ai + staff)) * 100, 1) if (ai + staff) else 0.0
    # Fill missing days with zeros so the sparkline is continuous.
    series: list[dict] = []
    for i in range(days - 1, -1, -1):
        d = (today - timedelta(days=i)).isoformat()
        series.append({
            "day": d,
            "ai": per_day.get(d, {}).get("ai", 0),
            "staff": per_day.get(d, {}).get("staff", 0),
            "customer": per_day.get(d, {}).get("customer", 0),
        })
    return {
        "days": days,
        "total_customer_msgs": total["customer"],
        "ai_replies": ai,
        "staff_replies": staff,
        "bot_replies": total["bot"],
        "resolution_rate": resolution_rate,
        "series": series,
    }


# ─────────────────── Skill-Based Ticket Auto-Assign ───────────────────

async def _infer_skills_from_history(
    tid: str, user_id: str, limit: int = 200,
) -> list[str]:
    """Infer the top 3 categories/tags this agent has recently touched."""
    counts: dict[str, int] = defaultdict(int)
    async for t in db.tickets.find(
        {"tenant_id": tid, "assigned_to": user_id,
         "status": {"$in": ["resolved", "closed"]}},
        {"_id": 0, "tags": 1, "category": 1},
    ).sort("created_at", -1).limit(limit):
        if t.get("category"):
            counts[str(t["category"]).lower()] += 2
        for tag in t.get("tags") or []:
            counts[str(tag).lower()] += 1
    return [k for k, _ in sorted(counts.items(), key=lambda x: -x[1])[:3]]


def _tokens_from_ticket(ticket: dict) -> list[str]:
    toks: set[str] = set()
    for k in ("category", "type"):
        v = ticket.get(k)
        if v:
            toks.add(str(v).lower())
    for tag in ticket.get("tags") or []:
        toks.add(str(tag).lower())
    subj = (ticket.get("subject") or "") + " " + (ticket.get("issue") or "")
    for w in subj.lower().split():
        w = w.strip(".,!?;:'\"()[]{}")
        if len(w) >= 4:
            toks.add(w)
    return list(toks)


async def pick_agent_for_ticket(tenant_id: str, ticket: dict) -> Optional[dict]:
    """Score every active agent by:
      * skill_score = len(skills ∩ ticket_tokens) * 10
      * workload_penalty = -active_ticket_count
      * inferred_bonus = len(inferred ∩ tokens)
    Returns {id, name, score, skills, workload} of the winner.
    """
    tokens = set(_tokens_from_ticket(ticket))
    # Candidate agents — office staff + regular users that can take tickets
    agents = await db.users.find(
        {"tenant_id": tenant_id,
         "status": {"$ne": "inactive"},
         "role": {"$in": [ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
                            ROLE_COORDINATOR, ROLE_OFFICE, ROLE_OFFICE_NEW,
                            ROLE_HR]}},
        {"_id": 0, "id": 1, "name": 1, "email": 1, "skills": 1, "role": 1},
    ).to_list(500)
    if not agents:
        return None
    ids = [a["id"] for a in agents]
    # Current workload (open + in_progress tickets per agent)
    workload: dict[str, int] = defaultdict(int)
    async for t in db.tickets.find(
        {"tenant_id": tenant_id, "assigned_to": {"$in": ids},
         "status": {"$in": ["open", "in_progress", "pending"]}},
        {"_id": 0, "assigned_to": 1},
    ):
        for aid in (t.get("assigned_to") or []):
            if aid in ids:
                workload[aid] += 1

    best = None
    best_score = -1e9
    for a in agents:
        explicit = set([s.lower() for s in (a.get("skills") or []) if s])
        inferred = set(await _infer_skills_from_history(tenant_id, a["id"]))
        skill_hits = len(explicit & tokens)
        infer_hits = len(inferred & tokens)
        score = skill_hits * 10 + infer_hits * 3 - workload.get(a["id"], 0)
        if score > best_score:
            best_score = score
            best = {
                "id": a["id"], "name": a.get("name") or a.get("email"),
                "score": score, "skills": list(explicit),
                "inferred_skills": list(inferred),
                "workload": workload.get(a["id"], 0),
            }
    return best


@router.post("/crm/tickets/{tid}/auto-assign")
async def auto_assign_ticket(
    tid: str,
    user: dict = Depends(require_roles(*_STAFF_ROLES)),
):
    tenant = user["tenant_id"]
    ticket = await db.tickets.find_one(
        {"id": tid, "tenant_id": tenant}, {"_id": 0},
    )
    if not ticket:
        raise HTTPException(404, "Ticket not found")
    pick = await pick_agent_for_ticket(tenant, ticket)
    if not pick:
        raise HTTPException(400, "No candidate agents in this tenant")
    await db.tickets.update_one(
        {"id": tid, "tenant_id": tenant},
        {"$set": {
            "assigned_to": [pick["id"]],
            "assigned_to_names": [pick["name"]],
            "assigned_at": now_iso(),
            "auto_assigned": True,
            "auto_assign_score": pick["score"],
        }, "$push": {"activity_log": {
            "at": now_iso(),
            "by": user["id"],
            "by_name": user.get("name") or user.get("email"),
            "kind": "auto_assign",
            "to": pick["name"],
            "note": f"AI matched with score {pick['score']} · "
                     f"skills {', '.join(pick['skills']) or '—'} · "
                     f"open tickets {pick['workload']}",
        }}},
    )
    await audit(tenant, user["id"], "ticket.auto_assign", tid,
                 meta={"agent_id": pick["id"], "score": pick["score"]})
    return {"success": True, "assigned_to": pick}


class SkillsIn(BaseModel):
    skills: list[str]


@router.put("/office-staff/{sid}/skills")
async def set_staff_skills(
    sid: str, body: SkillsIn,
    user: dict = Depends(require_roles(*_MANAGE_ROLES)),
):
    """Admin-editable skills list for a staff user. Skills feed the
    ticket auto-assign scorer (explicit skills weight 10x higher than
    inferred history)."""
    tenant = user["tenant_id"]
    cleaned = list({(s or "").strip().lower() for s in body.skills if s and s.strip()})
    r = await db.users.update_one(
        {"id": sid, "tenant_id": tenant},
        {"$set": {"skills": cleaned, "updated_at": now_iso()}},
    )
    if not r.matched_count:
        raise HTTPException(404, "Staff not found")
    await audit(tenant, user["id"], "office_staff.skills", sid,
                 meta={"skills": cleaned})
    return {"success": True, "skills": cleaned}
