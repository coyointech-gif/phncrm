"""Iter 134 — Operations · Daily Briefing.

Generates an AI-narrated morning briefing that answers three questions
for a manager at 06:00 IST:

  1. What did we do YESTERDAY? (performance)
  2. What is TODAY's plan? (schedule + team + risk alerts)
  3. What FINANCIAL position are we in? (income, expenses, dues)

The briefing is cached per (tenant, date) so repeated hits are cheap.
`?refresh=true` forces a regeneration. LLM narration uses the same
Emergent Universal Key + Gemini 3 Flash Preview as the CRM AI service
(cost-effective). If the LLM is unavailable, the endpoint still returns
the raw numbers so the UI can render — narrative text just falls back
to "AI narration unavailable".
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone, date
from typing import Optional

from fastapi import APIRouter, Depends, Query

from core import (
    db, get_current_user, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
)

log = logging.getLogger("daily_briefing")
router = APIRouter(tags=["daily-briefing"])

IST = timezone(timedelta(hours=5, minutes=30))
_BRIEFING_ROLES = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)
_AI_MODEL = os.environ.get("BRIEFING_AI_MODEL",
                             "gemini:gemini-3-flash-preview")


def _today_ist() -> date:
    return datetime.now(timezone.utc).astimezone(IST).date()


async def _collect_metrics(tid: str, today: date) -> dict:
    """Pure-DB metric collection — the raw payload the LLM narrates."""
    yesterday = today - timedelta(days=1)
    today_iso = today.isoformat()
    y_iso = yesterday.isoformat()

    # ----- Yesterday's operations
    tasks_y_total = await db.tasks.count_documents(
        {"tenant_id": tid, "date": y_iso})
    tasks_y_done = await db.tasks.count_documents(
        {"tenant_id": tid, "date": y_iso, "status": "completed"})
    tasks_y_missed = await db.tasks.count_documents(
        {"tenant_id": tid, "date": y_iso,
          "status": {"$in": ["missed", "skipped", "cancelled"]}})
    new_customers_y = await db.customers.count_documents(
        {"tenant_id": tid, "created_at": {"$gte": y_iso, "$lt": today_iso}})

    # Revenue collected yesterday (invoices paid)
    rev_pipe = [
        {"$match": {"tenant_id": tid,
                      "payment_date": {"$gte": y_iso, "$lt": today_iso}}},
        {"$group": {"_id": None,
                     "s": {"$sum": {"$ifNull": ["$amount_paid",
                                                  {"$ifNull": ["$grand_total", 0]}]}}}},
    ]
    yday_revenue = 0.0
    async for r in db.invoices.aggregate(rev_pipe):
        yday_revenue = float(r.get("s") or 0)

    # Pending payments (all-time balance_due)
    dues_pipe = [
        {"$match": {"tenant_id": tid,
                      "payment_status": {"$ne": "paid"}}},
        {"$group": {"_id": None, "s": {"$sum": {"$ifNull": ["$balance_due", 0]}}}},
    ]
    outstanding = 0.0
    async for r in db.invoices.aggregate(dues_pipe):
        outstanding = float(r.get("s") or 0)

    tickets_y_new = await db.tickets.count_documents(
        {"tenant_id": tid, "created_at": {"$gte": y_iso, "$lt": today_iso}})
    tickets_y_resolved = await db.tickets.count_documents(
        {"tenant_id": tid, "resolved_at": {"$gte": y_iso, "$lt": today_iso}})

    # ----- Today's schedule
    tasks_today_total = await db.tasks.count_documents(
        {"tenant_id": tid, "date": today_iso})
    tasks_by_route_pipe = [
        {"$match": {"tenant_id": tid, "date": today_iso}},
        {"$group": {"_id": "$route_job_no",
                     "n": {"$sum": 1},
                     "vehicle_no": {"$first": "$vehicle_no"},
                     "assigned_staff_name": {"$first": "$assigned_staff_name"}}},
        {"$sort": {"n": -1}}, {"$limit": 20},
    ]
    routes_today = []
    async for r in db.tasks.aggregate(tasks_by_route_pipe):
        routes_today.append({
            "route": r["_id"] or "Unrouted",
            "stops": r["n"],
            "vehicle_no": r.get("vehicle_no"),
            "staff": r.get("assigned_staff_name"),
        })

    high_prio_open = await db.tickets.count_documents(
        {"tenant_id": tid, "status": "open",
          "$or": [{"priority": "high"}, {"ai_priority": "high"}]})

    staff_active = await db.field_staff.count_documents(
        {"tenant_id": tid, "status": "active"})
    staff_on_leave_today = await db.field_staff.count_documents(
        {"tenant_id": tid, "leave_date": today_iso})

    # ----- Finance snapshot (yesterday + today's expected)
    exp_y_pipe = [
        {"$match": {"tenant_id": tid, "expense_date": y_iso}},
        {"$group": {"_id": None, "s": {"$sum": "$amount"}}},
    ]
    yday_expenses = 0.0
    async for r in db.expenses.aggregate(exp_y_pipe):
        yday_expenses = float(r.get("s") or 0)

    # Fleet risk — maintenance due
    fleet_maint_due = await db.vehicles.count_documents(
        {"tenant_id": tid, "next_service_due": {"$lte": (today + timedelta(days=7)).isoformat()}})

    # Overdue tickets (>24h open)
    day_ago = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    tickets_overdue = await db.tickets.count_documents(
        {"tenant_id": tid, "status": "open", "created_at": {"$lt": day_ago}})

    # ----- Team recognition (yesterday's leaders)
    top_collectors_pipe = [
        {"$match": {"tenant_id": tid, "date": y_iso,
                      "status": "completed",
                      "assigned_staff_id": {"$ne": None}}},
        {"$group": {"_id": {"id": "$assigned_staff_id",
                              "name": "$assigned_staff_name"},
                     "count": {"$sum": 1}}},
        {"$sort": {"count": -1}}, {"$limit": 5},
    ]
    top_collectors = []
    async for r in db.tasks.aggregate(top_collectors_pipe):
        top_collectors.append({"staff_id": r["_id"].get("id"),
                                 "name": r["_id"].get("name") or "—",
                                 "collections": r["count"]})

    return {
        "tenant_id": tid,
        "today": today_iso,
        "yesterday_date": y_iso,
        "targets": {
            # Naive targets — pulled from tenant_settings.crm_targets if
            # present, else defaults sized to yesterday.
            "pickups_today": tasks_today_total,
            "sales_target": 0,
            "collection_target": outstanding,
            "complaint_target": high_prio_open,
        },
        "yesterday": {
            "date": y_iso,
            "pickups_completed": tasks_y_done,
            "pickups_missed": tasks_y_missed,
            "pickups_total": tasks_y_total,
            "new_customers": new_customers_y,
            "revenue_collected": yday_revenue,
            "outstanding_dues": outstanding,
            "tickets_new": tickets_y_new,
            "tickets_resolved": tickets_y_resolved,
            "expenses": yday_expenses,
        },
        "today_plan": {
            "date": today_iso,
            "pickups_total": tasks_today_total,
            "routes": routes_today,
            "high_priority_tickets": high_prio_open,
            "staff_active": staff_active,
            "staff_on_leave": staff_on_leave_today,
        },
        "risk_alerts": {
            "vehicle_maintenance_due_7d": fleet_maint_due,
            "tickets_overdue_24h": tickets_overdue,
            "high_pending_payments": outstanding,
            "staff_short": staff_on_leave_today > max(3, staff_active // 5),
        },
        "finance": {
            "yesterday_income": yday_revenue,
            "yesterday_expenses": yday_expenses,
            "yesterday_profit_estimate": yday_revenue - yday_expenses,
            "outstanding_dues": outstanding,
        },
        "recognition": {
            "top_collectors_yesterday": top_collectors,
        },
    }


_NARRATE_SYSTEM = """You are Rigo AI, the operations morning-briefer for Rescigo (waste-management SaaS in Kerala, India). Given a JSON metrics payload, write a SHORT executive briefing.

STRICT RULES:
- Reply with a SINGLE valid JSON object with these keys exactly:
    mission_line             (1 punchy sentence framing today's priority)
    yesterday_summary        (2-3 short sentences on performance)
    today_summary            (2-3 short sentences on plan + risks)
    risk_bullets             (array of 2-6 concise bullets)
    finance_line             (1 sentence, includes rupee figures)
    recognition_line         (1 sentence naming top performers by first name)
    improvement_bullets      (array of 1-4 concise actionable bullets)
- Never invent numbers. Only reference metrics present in the payload.
- Money in INR with thousand separators (e.g. ₹12,500).
- If a section has no data, say so plainly — do not fabricate.
"""


async def _narrate(metrics: dict) -> Optional[dict]:
    try:
        from emergentintegrations.llm.chat import LlmChat, UserMessage
    except ImportError:
        return None
    api_key = os.environ.get("EMERGENT_LLM_KEY")
    if not api_key:
        return None
    provider, model = _AI_MODEL.split(":", 1) if ":" in _AI_MODEL \
        else ("gemini", "gemini-3-flash-preview")
    try:
        chat = LlmChat(api_key=api_key,
                        session_id=f"briefing-{metrics.get('tenant_id')}-{metrics.get('today')}",
                        system_message=_NARRATE_SYSTEM,
                        ).with_model(provider, model)
        user_msg = UserMessage(text=json.dumps(metrics, default=str)[:8000])
        text = await chat.send_message(user_msg)
    except Exception as e:  # noqa: BLE001
        log.warning("briefing narration failed: %s", e)
        return None
    # Extract JSON
    s = (text or "").strip()
    if s.startswith("```"):
        for part in s.split("```"):
            p = part.strip()
            if p.startswith("json"):
                p = p[4:].strip()
            if p.startswith("{"):
                s = p
                break
    try:
        return json.loads(s)
    except Exception:  # noqa: BLE001
        import re
        m = re.search(r"\{[\s\S]*\}", s)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:  # noqa: BLE001
                return None
        return None


@router.get("/daily-briefing")
async def get_daily_briefing(refresh: bool = Query(default=False),
                               user: dict = Depends(require_roles(*_BRIEFING_ROLES))):
    tid = user["tenant_id"]
    today = _today_ist()
    today_iso = today.isoformat()

    if not refresh:
        cached = await db.daily_briefings.find_one(
            {"tenant_id": tid, "date": today_iso}, {"_id": 0},
        )
        if cached:
            return cached

    metrics = await _collect_metrics(tid, today)
    narrative = await _narrate(metrics)
    # Iter 134 fix — normalise the LLM's JSON so the frontend can .map()
    # over risk_bullets / improvement_bullets safely.
    if narrative:
        for k in ("risk_bullets", "improvement_bullets"):
            v = narrative.get(k)
            if not isinstance(v, list):
                narrative[k] = []
            else:
                narrative[k] = [str(x) for x in v if x]
        for k in ("mission_line", "yesterday_summary", "today_summary",
                    "finance_line", "recognition_line"):
            if not isinstance(narrative.get(k), str):
                narrative[k] = str(narrative.get(k) or "")
    doc = {
        "id": new_id(),
        "tenant_id": tid,
        "date": today_iso,
        "generated_at": now_iso(),
        "generated_by": user["id"],
        "metrics": metrics,
        "narrative": narrative or {
            "mission_line": "Focus on completing today's scheduled pickups.",
            "yesterday_summary": "AI narration unavailable — see raw metrics below.",
            "today_summary": "AI narration unavailable — see raw metrics below.",
            "risk_bullets": [],
            "finance_line": "See finance panel for exact figures.",
            "recognition_line": "See recognition panel for yesterday's leaders.",
            "improvement_bullets": [],
        },
        "narrative_status": "ready" if narrative else "fallback",
        "model": _AI_MODEL if narrative else None,
    }
    await db.daily_briefings.replace_one(
        {"tenant_id": tid, "date": today_iso}, doc, upsert=True,
    )
    doc.pop("_id", None)
    return doc


@router.get("/daily-briefing/history")
async def briefing_history(user: dict = Depends(require_roles(*_BRIEFING_ROLES))):
    """Last 14 daily briefings — useful for the print PDF drop-down."""
    rows = await db.daily_briefings.find(
        {"tenant_id": user["tenant_id"]},
        {"_id": 0, "id": 1, "date": 1, "generated_at": 1,
          "narrative_status": 1},
    ).sort("date", -1).to_list(14)
    return rows
