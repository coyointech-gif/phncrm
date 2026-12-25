"""Phone CRM v2 — live call events (Rescigo Phone default-dialer app), caller identification,
customer quick profile, structured call logs, callbacks and history. Same `phone_calls`
collection as the call-log sync so web + app always share one record per call."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, now_iso, new_id, audit, require_roles, ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER
from phone_crm_routes import _STAFF_ROLES, _normalize_phone
from membership_core import next_seq

router = APIRouter()
STAFF = require_roles(*_STAFF_ROLES)
LEADS = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)
IST = timezone(timedelta(hours=5, minutes=30))
LIVE_STATES = ("ringing", "dialing", "active", "holding")
CALL_TYPES = ("general", "hygiene", "health", "happiness", "payment", "complaint", "support", "service_request", "other")
OUTCOMES = ("resolved", "spoke", "no_answer", "callback", "escalated", "wrong_number")


@router.on_event("startup")
async def _indexes():
    await db.phone_call_events.create_index("event_id", unique=True)
    await db.phone_calls.create_index([("tenant_id", 1), ("dedup_key", 1)])
    await db.phone_calls.create_index([("tenant_id", 1), ("alt_keys", 1)])
    await db.phone_callbacks.create_index([("tenant_id", 1), ("status", 1), ("due_at", 1)])


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse(iso: Optional[str]) -> Optional[datetime]:
    if not iso:
        return None
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    except ValueError:
        return None


def _today_start_utc() -> str:
    d = _now().astimezone(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    return d.astimezone(timezone.utc).isoformat()


async def _call_no(tid: str) -> str:
    day = _now().astimezone(IST).strftime("%Y%m%d")
    return await next_seq(tid, f"phone_call_{day}", f"CALL-{day}-", 5)


async def _matches(tid: str, number: str, limit: int = 6) -> list[dict]:
    norm = _normalize_phone(number)
    if not norm or len(norm) < 6:
        return []
    rows = await db.customers.find(
        {"tenant_id": tid, "is_deleted": {"$ne": True},
         "$or": [{"phone_normalized": norm}, {"phone": {"$regex": re.escape(norm) + "$"}},
                 {"alternate_phone": {"$regex": re.escape(norm) + "$"}}]},
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "alternate_phone": 1, "customer_code": 1, "address": 1, "ward_id": 1,
         "ward_name": 1, "lsgd_name": 1, "zone_name": 1, "package_name": 1, "customer_type": 1, "status": 1},
    ).to_list(limit)
    if not rows:
        return []
    ids = [r["id"] for r in rows]
    mems = {m["customer_id"]: m async for m in db.customer_memberships.find(
        {"tenant_id": tid, "customer_id": {"$in": ids}, "status": {"$in": ["active", "grace"]}},
        {"_id": 0, "customer_id": 1, "status": 1, "plan_snapshot.name": 1, "expiry_at": 1})}
    ward_ids = [r["ward_id"] for r in rows if r.get("ward_id") and not r.get("ward_name")]
    wards = {w["id"]: w.get("name") async for w in db.locations.find({"id": {"$in": ward_ids}}, {"_id": 0, "id": 1, "name": 1})} if ward_ids else {}
    for r in rows:
        m = mems.get(r["id"])
        r["ward_name"] = r.get("ward_name") or wards.get(r.get("ward_id"))
        r["membership"] = {"plan": m["plan_snapshot"]["name"], "status": m["status"], "expiry_at": m.get("expiry_at")} if m else None
    return rows


def _pub(doc: dict) -> dict:
    doc.pop("_id", None)
    doc.pop("dedup_key", None)
    return doc


# ═════════ live events from the Rescigo Phone app ═════════
class EventIn(BaseModel):
    event_id: str = Field(..., min_length=8, max_length=80)
    call_key: str = Field(..., min_length=4, max_length=80)
    number: str = Field("", max_length=32)
    direction: Literal["incoming", "outgoing"]
    state: Literal["ringing", "dialing", "active", "holding", "muted", "unmuted", "ended", "missed", "rejected"]
    at: Optional[str] = None
    device_id: Optional[str] = Field(None, max_length=120)
    controls: List[str] = Field([], max_length=10)


@router.post("/crm/phone/events")
async def call_event(body: EventIn, user: dict = Depends(STAFF)):
    """Idempotent per event_id; one phone_calls row per (staff, call_key)."""
    tid, uid = user["tenant_id"], user["id"]
    try:
        await db.phone_call_events.insert_one({"tenant_id": tid, "event_id": f"{uid}:{body.event_id}", "call_key": body.call_key,
                                               "state": body.state, "at": body.at or now_iso(), "received_at": now_iso()})
    except Exception:  # duplicate event_id (retry from offline queue)
        row = await db.phone_calls.find_one({"tenant_id": tid, "dedup_key": f"live:{uid}:{body.call_key}"}, {"_id": 0})
        return {"duplicate": True, "call": _pub(row) if row else None}
    at = (_parse(body.at) or _now()).isoformat()
    key = f"live:{uid}:{body.call_key}"
    row = await db.phone_calls.find_one({"tenant_id": tid, "dedup_key": key}, {"_id": 0})
    patch: dict = {"updated_at": now_iso(), "live_state": body.state}
    if not row:
        ms = await _matches(tid, body.number) if body.number else []
        one = ms[0] if len(ms) == 1 else None
        row = {"id": new_id(), "tenant_id": tid, "dedup_key": key, "call_no": await _call_no(tid), "call_key": body.call_key,
               "staff_id": uid, "staff_name": user.get("name") or user.get("email"), "device_id": body.device_id,
               "phone_raw": body.number, "phone_normalized": _normalize_phone(body.number), "direction": body.direction,
               "type": body.direction, "started_at": at, "answered_at": None, "ended_at": None, "duration_sec": 0,
               "customer_id": (one or {}).get("id"), "customer_name": (one or {}).get("name"), "customer_code": (one or {}).get("customer_code"),
               "match_count": len(ms), "match_ids": [m["id"] for m in ms], "source": "app_live", "live": True, "muted": False,
               "controls": body.controls, "outcome": None, "created_at": now_iso()}
        await db.phone_calls.insert_one(dict(row))
    if body.state == "active" and not row.get("answered_at"):
        patch["answered_at"] = at
    if body.state in ("muted", "unmuted"):
        patch["muted"] = body.state == "muted"
        patch.pop("live_state")
    if body.controls:
        patch["controls"] = body.controls
    if body.state in ("ended", "missed", "rejected"):
        ans = _parse(row.get("answered_at") or patch.get("answered_at"))
        patch.update({"live": False, "ended_at": at,
                      "duration_sec": max(0, int((_parse(at) - ans).total_seconds())) if ans else 0})
        if body.direction == "incoming" and not ans:
            patch["type"] = "rejected" if body.state == "rejected" else "missed"
    await db.phone_calls.update_one({"tenant_id": tid, "dedup_key": key}, {"$set": patch})
    row.update(patch)
    return {"call": _pub(row)}


@router.get("/crm/phone/live")
async def live_calls(all: bool = False, user: dict = Depends(STAFF)):
    """Active calls for the web incoming-call bar (own calls; managers can see everyone's)."""
    since = (_now() - timedelta(hours=3)).isoformat()
    q = {"tenant_id": user["tenant_id"], "live": True, "updated_at": {"$gte": since}}
    if not (all and user.get("role") in LEADS):
        q["staff_id"] = user["id"]
    rows = await db.phone_calls.find(q, {"_id": 0, "dedup_key": 0}).sort("started_at", -1).to_list(20)
    return {"calls": rows, "server_time": now_iso()}


# ═════════ identification + quick profile ═════════
@router.get("/crm/phone/identify")
async def identify(number: str, user: dict = Depends(STAFF)):
    ms = await _matches(user["tenant_id"], number)
    return {"number": number, "normalized": _normalize_phone(number), "matches": ms, "status": "matched" if ms else "unknown"}


@router.get("/crm/phone/customer/{cid}/quick")
async def quick_profile(cid: str, user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    c = await db.customers.find_one({"tenant_id": tid, "id": cid}, {"_id": 0, "id": 1, "name": 1, "phone": 1, "alternate_phone": 1,
                                                                   "email": 1, "customer_code": 1, "address": 1, "house_name": 1, "ward_id": 1,
                                                                   "ward_name": 1, "lsgd_name": 1, "zone_name": 1, "package_name": 1,
                                                                   "customer_type": 1, "status": 1})
    if not c:
        raise HTTPException(404, "Customer not found")
    if c.get("ward_id") and not c.get("ward_name"):
        w = await db.locations.find_one({"id": c["ward_id"]}, {"_id": 0, "name": 1})
        c["ward_name"] = (w or {}).get("name")
    today = _now().astimezone(IST).strftime("%Y-%m-%d")
    mem = await db.customer_memberships.find_one({"tenant_id": tid, "customer_id": cid, "status": {"$in": ["active", "grace", "pending_payment", "suspended"]}},
                                                 {"_id": 0, "member_no": 1, "status": 1, "plan_snapshot.name": 1, "expiry_at": 1, "next_renewal_at": 1})
    srq = {"tenant_id": tid, "customer_id": cid, "status": {"$nin": ["DELETED"]}}
    nxt = await db.service_requests.find_one({**srq, "status": {"$in": ["NEW", "SCHEDULED"]}, "scheduled_date": {"$gte": today}},
                                             {"_id": 0, "request_no": 1, "scheduled_date": 1, "service_type": 1}, sort=[("scheduled_date", 1)])
    last = await db.service_requests.find_one({**srq, "status": "COMPLETED"}, {"_id": 0, "request_no": 1, "scheduled_date": 1, "service_type": 1, "completed_at": 1},
                                              sort=[("scheduled_date", -1)])
    recent = await db.service_requests.find(srq, {"_id": 0, "id": 1, "request_no": 1, "scheduled_date": 1, "service_type": 1, "status": 1}) \
        .sort("created_at", -1).to_list(5)
    counts = {"pending": await db.service_requests.count_documents({**srq, "status": {"$in": ["NEW", "SCHEDULED"]}}),
              "completed": await db.service_requests.count_documents({**srq, "status": "COMPLETED"})}
    invs = await db.invoices.find({"tenant_id": tid, "customer_id": cid, "payment_status": {"$nin": ["paid", "draft", "cancelled", "void"]}},
                                  {"_id": 0, "total": 1, "balance_due": 1}).to_list(300)
    due = round(sum(float(i["balance_due"]) if i.get("balance_due") is not None else float(i.get("total") or 0) for i in invs), 2)
    tickets = await db.tickets.find({"tenant_id": tid, "customer_id": cid, "status": {"$nin": ["closed", "resolved"]}},
                                    {"_id": 0, "id": 1, "ticket_no": 1, "subject": 1, "status": 1, "priority": 1, "created_at": 1}) \
        .sort("created_at", -1).to_list(5)
    calls = await db.phone_calls.find({"tenant_id": tid, "customer_id": cid}, {"_id": 0, "id": 1, "call_no": 1, "type": 1, "started_at": 1,
                                                                             "call_type": 1, "outcome": 1, "notes": 1}).sort("started_at", -1).to_list(5)
    return {"customer": c, "membership": mem, "next_pickup": nxt, "last_service": last, "recent_requests": recent, "sr_counts": counts,
            "outstanding": due, "unpaid_invoices": len(invs), "pending_tickets": tickets, "recent_calls": calls}


# ═════════ structured call log (one record per call, offline-safe) ═════════
class FollowUpIn(BaseModel):
    date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    time: str = Field("10:00", pattern=r"^\d{2}:\d{2}$")
    assign_to: Optional[str] = Field(None, max_length=80)
    priority: Literal["low", "medium", "high", "urgent"] = "medium"
    reason: Optional[str] = Field(None, max_length=300)


class CallLogIn(BaseModel):
    client_ref: Optional[str] = Field(None, min_length=8, max_length=80)
    call_id: Optional[str] = Field(None, max_length=80)
    number: Optional[str] = Field(None, max_length=32)
    direction: Literal["incoming", "outgoing", "missed", "callback"] = "incoming"
    customer_id: Optional[str] = Field(None, max_length=80)
    unmatched: bool = False
    call_type: Literal[CALL_TYPES]  # type: ignore[valid-type]
    purpose: Optional[str] = Field(None, max_length=60)
    outcome: Literal[OUTCOMES]  # type: ignore[valid-type]
    notes: str = Field("", max_length=1000)
    started_at: Optional[str] = None
    duration_sec: Optional[int] = Field(None, ge=0, le=86400)
    follow_up: Optional[FollowUpIn] = None


async def _staff_name(tid: str, sid: Optional[str]) -> Optional[str]:
    if not sid:
        return None
    u = await db.users.find_one({"tenant_id": tid, "id": sid}, {"_id": 0, "name": 1, "email": 1})
    return (u or {}).get("name") or (u or {}).get("email")


@router.post("/crm/phone/calls/save")
async def save_call_log(body: CallLogIn, user: dict = Depends(STAFF)):
    tid, uid = user["tenant_id"], user["id"]
    if body.client_ref:
        dup = await db.phone_calls.find_one({"tenant_id": tid, "client_refs": body.client_ref}, {"_id": 0})
        if dup:
            return {"duplicate": True, "call": _pub(dup)}
    row = None
    if body.call_id:
        row = await db.phone_calls.find_one({"tenant_id": tid, "$or": [{"id": body.call_id}, {"call_no": body.call_id}, {"dedup_key": body.call_id}]}, {"_id": 0})
        if row and not row.get("id"):
            row["id"] = new_id()
            await db.phone_calls.update_one({"tenant_id": tid, "dedup_key": body.call_id}, {"$set": {"id": row["id"]}})
        if not row:
            raise HTTPException(404, "Call not found")
    if not row and not body.number:
        raise HTTPException(400, "Phone number is required")
    cust = None
    if body.customer_id:
        cust = await db.customers.find_one({"tenant_id": tid, "id": body.customer_id}, {"_id": 0, "id": 1, "name": 1, "customer_code": 1})
        if not cust:
            raise HTTPException(400, "Customer not found")
    elif not body.unmatched and not (row or {}).get("customer_id"):
        ms = await _matches(tid, body.number or (row or {}).get("phone_raw") or "")
        cust = ms[0] if len(ms) == 1 else None
    now = now_iso()
    patch = {"call_type": body.call_type, "purpose": body.purpose, "outcome": body.outcome, "notes": body.notes.strip(),
             "logged_at": now, "logged_by": uid, "logged_by_name": user.get("name") or user.get("email"), "updated_at": now,
             "unmatched_saved": body.unmatched}
    if cust:
        patch.update({"customer_id": cust["id"], "customer_name": cust["name"], "customer_code": cust.get("customer_code")})
    if not row:
        start = (_parse(body.started_at) or _now()).isoformat()
        ctype = {"callback": "outgoing"}.get(body.direction, body.direction)
        row = {"id": new_id(), "tenant_id": tid, "call_no": await _call_no(tid), "dedup_key": f"manual:{new_id()}", "staff_id": uid,
               "staff_name": user.get("name") or user.get("email"), "phone_raw": body.number, "phone_normalized": _normalize_phone(body.number),
               "direction": "outgoing" if ctype == "outgoing" else "incoming", "type": ctype, "started_at": start,
               "duration_sec": int(body.duration_sec or 0), "source": "manual", "live": False, "created_at": now,
               "customer_id": None, "customer_name": None, "customer_code": None, "is_callback": body.direction == "callback"}
        await db.phone_calls.insert_one(dict(row))
    elif body.duration_sec is not None and not row.get("answered_at"):
        patch["duration_sec"] = body.duration_sec
    upd: dict = {"$set": patch}
    if body.client_ref:
        upd["$addToSet"] = {"client_refs": body.client_ref}
    await db.phone_calls.update_one({"tenant_id": tid, "id": row["id"]}, upd)
    row.update(patch)
    cb = None
    if body.follow_up or body.outcome == "callback":
        f = body.follow_up or FollowUpIn(date=(_now().astimezone(IST) + timedelta(days=1)).strftime("%Y-%m-%d"))
        due = datetime.fromisoformat(f"{f.date}T{f.time}:00").replace(tzinfo=IST).astimezone(timezone.utc).isoformat()
        assignee = f.assign_to or uid
        cb = {"id": new_id(), "tenant_id": tid, "call_id": row["id"], "call_no": row.get("call_no"), "customer_id": row.get("customer_id"),
              "customer_name": row.get("customer_name"), "phone": row.get("phone_raw"), "reason": f.reason or body.notes[:300] or body.call_type,
              "previous_call_at": row.get("started_at"), "due_at": due, "priority": f.priority, "assigned_to": assignee,
              "assigned_to_name": await _staff_name(tid, assignee) or (user.get("name") if assignee == uid else None),
              "status": "open", "created_by": uid, "created_at": now, "history": [{"at": now, "by": uid, "action": "created"}]}
        await db.phone_callbacks.insert_one(dict(cb))
        await db.phone_calls.update_one({"tenant_id": tid, "id": row["id"]}, {"$set": {"callback_id": cb["id"], "callback_due_at": due}})
        row.update({"callback_id": cb["id"], "callback_due_at": due})
    if row.get("is_callback") or body.direction == "callback":
        cbq = {"tenant_id": tid, "phone": {"$regex": re.escape(_normalize_phone(row.get("phone_raw") or "") or "x") + "$"},
               "status": "open", "id": {"$ne": (cb or {}).get("id")}}
        done_calls = [x["call_id"] async for x in db.phone_callbacks.find(cbq, {"_id": 0, "call_id": 1})]
        await db.phone_callbacks.update_many(cbq, {"$set": {"status": "done", "completed_at": now, "completed_by": uid, "completed_call_id": row["id"]}})
        if done_calls:
            await db.phone_calls.update_many({"tenant_id": tid, "id": {"$in": done_calls}}, {"$set": {"callback_done_at": now}})
    await audit(tid, uid, "crm.phone.call_log", row["id"], meta={"outcome": body.outcome, "type": body.call_type})
    return {"call": _pub(row), "callback": cb}


class LinkIn(BaseModel):
    customer_id: str = Field(..., max_length=80)


@router.post("/crm/phone/calls/{cid}/link")
async def link_customer(cid: str, body: LinkIn, user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    c = await db.customers.find_one({"tenant_id": tid, "id": body.customer_id}, {"_id": 0, "id": 1, "name": 1, "customer_code": 1})
    if not c:
        raise HTTPException(404, "Customer not found")
    r = await db.phone_calls.update_one({"tenant_id": tid, "id": cid}, {"$set": {"customer_id": c["id"], "customer_name": c["name"],
                                                                                "customer_code": c.get("customer_code"), "updated_at": now_iso()}})
    if not r.matched_count:
        raise HTTPException(404, "Call not found")
    return {"ok": True, "customer": c}


@router.get("/crm/phone/calls/{cid}/detail")
async def call_detail(cid: str, user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    row = await db.phone_calls.find_one({"tenant_id": tid, "$or": [{"id": cid}, {"call_no": cid}, {"dedup_key": cid}]}, {"_id": 0, "dedup_key": 0})
    if not row:
        raise HTTPException(404, "Call not found")
    cb = await db.phone_callbacks.find_one({"tenant_id": tid, "call_id": row["id"]}, {"_id": 0}) if row.get("callback_id") else None
    return {"call": row, "callback": cb}


# ═════════ history + dashboard ═════════
def _tab_filter(tab: str) -> dict:
    return {"incoming": {"type": "incoming"}, "outgoing": {"type": "outgoing"}, "missed": {"type": {"$in": ["missed", "rejected"]}},
            "callback": {"callback_id": {"$exists": True}, "callback_done_at": {"$exists": False}},
            "unmatched": {"customer_id": {"$in": [None, ""]}}}.get(tab, {})


@router.get("/crm/phone/history")
async def history(tab: str = "all", days: int = 7, q: str = "", mine: bool = False, limit: int = 200, user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    days = max(1, min(days, 365))
    since = (datetime.fromisoformat(_today_start_utc()) - timedelta(days=days - 1)).isoformat()
    base = {"tenant_id": tid, "started_at": {"$gte": since}}
    if mine:
        base["staff_id"] = user["id"]
    if q.strip():
        d = re.sub(r"\D", "", q)
        ors = [{"customer_name": {"$regex": re.escape(q.strip()), "$options": "i"}}, {"call_no": {"$regex": re.escape(q.strip()), "$options": "i"}}]
        if len(d) >= 3:
            ors.append({"phone_normalized": {"$regex": d}})
        base["$or"] = ors
    rows = await db.phone_calls.find({**base, **_tab_filter(tab)}, {"_id": 0, "alt_keys": 0}).sort("started_at", -1).to_list(max(1, min(limit, 1000)))
    for r in rows:
        r["id"] = r.get("id") or r.get("dedup_key")
        r.pop("dedup_key", None)
    counts = {t: await db.phone_calls.count_documents({**base, **_tab_filter(t)}) for t in ("all", "incoming", "outgoing", "missed", "callback", "unmatched")}
    return {"rows": rows, "counts": counts}


@router.get("/crm/phone/dashboard")
async def dashboard(mine: bool = False, user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    base = {"tenant_id": tid, "started_at": {"$gte": _today_start_utc()}}
    if mine:
        base["staff_id"] = user["id"]
    cnt = db.phone_calls.count_documents
    cbq = {"tenant_id": tid, "status": "open", "due_at": {"$lte": (_now() + timedelta(hours=24)).isoformat()}}
    if mine:
        cbq["assigned_to"] = user["id"]
    return {"today": await cnt(base), "incoming": await cnt({**base, "type": "incoming"}), "outgoing": await cnt({**base, "type": "outgoing"}),
            "attended": await cnt({**base, "type": "incoming", "$or": [{"answered_at": {"$ne": None}}, {"duration_sec": {"$gt": 0}}]}),
            "missed": await cnt({**base, "type": {"$in": ["missed", "rejected"]}}),
            "callback_due": await db.phone_callbacks.count_documents(cbq),
            "unmatched": await cnt({**base, "customer_id": {"$in": [None, ""]}}),
            "live": await cnt({"tenant_id": tid, "live": True, "staff_id": user["id"], "updated_at": {"$gte": (_now() - timedelta(hours=3)).isoformat()}})}


# ═════════ callbacks ═════════
@router.get("/crm/phone/callbacks")
async def callbacks(status: str = "open", mine: bool = False, user: dict = Depends(STAFF)):
    q = {"tenant_id": user["tenant_id"], "status": status}
    if mine:
        q["assigned_to"] = user["id"]
    rows = await db.phone_callbacks.find(q, {"_id": 0}).sort("due_at", 1 if status == "open" else -1).to_list(300)
    now = now_iso()
    for r in rows:
        r["overdue"] = r["status"] == "open" and r["due_at"] < now
    return {"rows": rows}


class CallbackActIn(BaseModel):
    action: Literal["complete", "reschedule", "assign"]
    date: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    time: Optional[str] = Field(None, pattern=r"^\d{2}:\d{2}$")
    assign_to: Optional[str] = Field(None, max_length=80)
    note: Optional[str] = Field(None, max_length=300)


@router.post("/crm/phone/callbacks/{cbid}")
async def callback_action(cbid: str, body: CallbackActIn, user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    cb = await db.phone_callbacks.find_one({"tenant_id": tid, "id": cbid}, {"_id": 0})
    if not cb:
        raise HTTPException(404, "Callback not found")
    now = now_iso()
    patch: dict = {"updated_at": now}
    if body.action == "complete":
        patch.update({"status": "done", "completed_at": now, "completed_by": user["id"], "completed_note": body.note})
    elif body.action == "reschedule":
        if not body.date:
            raise HTTPException(400, "Pick a new date")
        patch["due_at"] = datetime.fromisoformat(f"{body.date}T{body.time or '10:00'}:00").replace(tzinfo=IST).astimezone(timezone.utc).isoformat()
    else:
        if not body.assign_to:
            raise HTTPException(400, "Pick a staff member")
        patch.update({"assigned_to": body.assign_to, "assigned_to_name": await _staff_name(tid, body.assign_to)})
    await db.phone_callbacks.update_one({"tenant_id": tid, "id": cbid}, {"$set": patch, "$push": {"history": {"at": now, "by": user["id"], "action": body.action, "note": body.note}}})
    if body.action == "reschedule":
        await db.phone_calls.update_one({"tenant_id": tid, "id": cb["call_id"]}, {"$set": {"callback_due_at": patch["due_at"]}})
    if body.action == "complete":
        await db.phone_calls.update_one({"tenant_id": tid, "id": cb["call_id"]}, {"$set": {"callback_done_at": now}})
    return {"ok": True, **patch}


@router.get("/crm/phone/assignees")
async def assignees(user: dict = Depends(STAFF)):
    rows = await db.users.find({"tenant_id": user["tenant_id"], "role": {"$in": list(_STAFF_ROLES)}, "is_active": {"$ne": False}},
                               {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1}).sort("name", 1).to_list(300)
    return [{"id": r["id"], "name": r.get("name") or r.get("email"), "role": r.get("role")} for r in rows]


# ═════════ web → phone call controls (the app polls while a call is live) ═════════
class CommandIn(BaseModel):
    action: Literal["answer", "end", "mute", "unmute", "hold", "unhold"]


@router.post("/crm/phone/live/{cid}/command")
async def send_command(cid: str, body: CommandIn, user: dict = Depends(STAFF)):
    tid = user["tenant_id"]
    row = await db.phone_calls.find_one({"tenant_id": tid, "id": cid, "live": True}, {"_id": 0, "staff_id": 1, "call_key": 1, "controls": 1})
    if not row:
        raise HTTPException(404, "This call has already ended")
    if row["staff_id"] != user["id"] and user.get("role") not in LEADS:
        raise HTTPException(403, "Only the staff member on this call can control it")
    base = body.action.replace("un", "") if body.action in ("unmute", "unhold") else body.action
    if row.get("controls") and base not in row["controls"]:
        raise HTTPException(400, f"'{base}' isn't supported on this phone")
    cmd = {"id": new_id(), "tenant_id": tid, "call_id": cid, "call_key": row["call_key"], "staff_id": row["staff_id"],
           "action": body.action, "status": "pending", "by": user["id"], "created_at": now_iso()}
    await db.phone_call_commands.insert_one(dict(cmd))
    return {"ok": True, "command": cmd}


@router.get("/crm/phone/commands")
async def pending_commands(user: dict = Depends(STAFF)):
    since = (_now() - timedelta(seconds=60)).isoformat()
    rows = await db.phone_call_commands.find({"tenant_id": user["tenant_id"], "staff_id": user["id"], "status": "pending",
                                              "created_at": {"$gte": since}}, {"_id": 0}).sort("created_at", 1).to_list(20)
    return {"commands": rows}


class AckIn(BaseModel):
    ok: bool = True
    error: Optional[str] = Field(None, max_length=200)


@router.post("/crm/phone/commands/{cmd_id}/ack")
async def ack_command(cmd_id: str, body: AckIn, user: dict = Depends(STAFF)):
    await db.phone_call_commands.update_one({"tenant_id": user["tenant_id"], "id": cmd_id, "staff_id": user["id"]},
                                            {"$set": {"status": "done" if body.ok else "failed", "error": body.error, "acked_at": now_iso()}})
    return {"ok": True}


# ─── Android app crash reports (sent by the app on its next launch) ───
class CrashBody(BaseModel):
    device_id: Optional[str] = Field(None, max_length=80)
    crash: str = Field(max_length=12000)
    at: Optional[int] = None
    version: Optional[str] = Field(None, max_length=40)
    android: Optional[int] = None
    device: Optional[str] = Field(None, max_length=120)


@router.post("/public/companion/crash-report")
async def crash_report(body: CrashBody):
    since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    if body.device_id and await db.companion_crash_reports.count_documents({"device_id": body.device_id, "created_at": {"$gte": since}}) >= 10:
        return {"ok": True}
    await db.companion_crash_reports.insert_one({"id": new_id(), **body.model_dump(), "created_at": now_iso()})
    return {"ok": True}


@router.get("/crm/phone/crash-reports")
async def crash_reports(user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    rows = await db.companion_crash_reports.find({}, {"_id": 0}).sort("created_at", -1).limit(30).to_list(30)
    return {"items": rows}
