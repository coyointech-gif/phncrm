"""Iter 142 · CRM Phone submodule — call log sync + summary + manual log.

Companion Android app reads the phone's CallLog and POSTs batches to
`/api/crm/phone/sync`. Staff can also self-log calls from the web UI
via `/api/crm/phone/log`. Every call row is enriched with the matched
customer (by normalised phone number) so the CRM feed shows the saved
customer name automatically.
"""
from __future__ import annotations
import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import (
    db, now_iso, get_current_user, require_roles, audit,
    hash_password, verify_password,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR,
    ROLE_OFFICE, ROLE_OFFICE_NEW, ROLE_HR,
)
from datetime import timedelta as _td
import jwt as _jwt
import os as _os

log = logging.getLogger("rescigo.crm.phone")

router = APIRouter()

_STAFF_ROLES = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR,
                ROLE_OFFICE, ROLE_OFFICE_NEW, ROLE_HR)

# Call types coming from Android's CallLog.Calls.TYPE:
#   1 INCOMING (attended), 2 OUTGOING, 3 MISSED, 4 VOICEMAIL,
#   5 REJECTED, 6 BLOCKED, 7 ANSWERED_EXTERNALLY
_TYPE_MAP = {
    "1": "incoming", "incoming": "incoming",
    "2": "outgoing", "outgoing": "outgoing",
    "3": "missed", "missed": "missed",
    "5": "rejected", "rejected": "rejected",
    "4": "voicemail", "6": "blocked", "7": "answered_externally",
}


def _normalize_phone(raw: str) -> Optional[str]:
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return None
    # Strip common country prefixes to standardise to 10-digit Indian numbers
    if len(digits) >= 12 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits[-10:] if len(digits) >= 10 else digits


class PhoneCallIn(BaseModel):
    """A single call log entry emitted by the companion app."""
    external_id: Optional[str] = Field(default=None, max_length=120)
    number: str = Field(..., min_length=3, max_length=32)
    type: str = Field(..., description="incoming|outgoing|missed|rejected|voicemail|1..7")
    started_at: str = Field(..., description="ISO-8601")
    duration_sec: int = Field(default=0, ge=0)
    display_name: Optional[str] = Field(default=None, max_length=120)
    device_id: Optional[str] = Field(default=None, max_length=120)


class PhoneCallSyncIn(BaseModel):
    calls: list[PhoneCallIn] = Field(default_factory=list, max_length=500)
    device_id: Optional[str] = Field(default=None, max_length=120)


def _dedup_key(uid: str, call: PhoneCallIn) -> str:
    if call.external_id:
        return f"ext:{uid}:{call.external_id}"
    seed = f"{uid}|{_normalize_phone(call.number) or call.number}|{call.started_at}|{call.duration_sec}|{call.type}"
    return "hash:" + hashlib.sha1(seed.encode()).hexdigest()


async def _match_customer(tid: str, phone: str) -> Optional[dict]:
    norm = _normalize_phone(phone)
    if not norm:
        return None
    # customers.phone can be stored raw ("+91 98765…") — match on the
    # last-10-digit slice.
    cust = await db.customers.find_one(
        {"tenant_id": tid,
         "$or": [
             {"phone": {"$regex": norm + "$"}},
             {"phone_normalized": norm},
         ]},
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1},
    )
    return cust


@router.get("/crm/phone/lookup")
async def phone_lookup(
    number: str,
    user: dict = Depends(require_roles(*_STAFF_ROLES)),
):
    """Companion overlay + in-app search resolves an incoming/outgoing
    number to a Rescigo identity (customer, staff, ticket) so the on-
    screen caller-ID card can show something useful."""
    tid = user["tenant_id"]
    norm = _normalize_phone(number)
    if not norm:
        return {"number": number, "match": None}
    cust = await db.customers.find_one(
        {"tenant_id": tid,
         "$or": [{"phone": {"$regex": norm + "$"}},
                 {"phone_normalized": norm}]},
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1,
         "address": 1, "type": 1, "lsgd": 1, "ward": 1},
    )
    if cust:
        # Attach the most recent open ticket / invoice, if any.
        ticket = await db.crm_tickets.find_one(
            {"tenant_id": tid, "customer_id": cust["id"],
             "status": {"$in": ["open", "in_progress", "pending"]}},
            {"_id": 0, "id": 1, "title": 1, "status": 1, "priority": 1,
             "created_at": 1},
            sort=[("created_at", -1)],
        )
        due = await db.invoices.count_documents({
            "tenant_id": tid, "customer_id": cust["id"],
            "status": {"$in": ["due", "overdue", "unpaid"]},
        })
        return {
            "number": number,
            "match": {
                "kind": "customer",
                "id": cust["id"],
                "name": cust.get("name") or "Customer",
                "customer_code": cust.get("customer_code"),
                "phone": cust.get("phone"),
                "address": cust.get("address"),
                "type": cust.get("type"),
                "lsgd": cust.get("lsgd"),
                "ward": cust.get("ward"),
                "open_ticket": ticket,
                "invoices_due": due,
            },
        }
    # Fallback — is it a Rescigo staff phone?
    staff = await db.field_staff.find_one(
        {"tenant_id": tid, "phone": {"$regex": norm + "$"}},
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "role": 1},
    )
    if staff:
        return {"number": number,
                "match": {"kind": "staff", **staff}}
    return {"number": number, "match": None}


@router.get("/crm/phone/search")
async def phone_search(
    q: str = "",
    limit: int = 15,
    user: dict = Depends(require_roles(*_STAFF_ROLES)),
):
    """In-app dialer search — free-text over customers by name / phone /
    customer_code. Used by the companion app's search screen."""
    tid = user["tenant_id"]
    q = (q or "").strip()
    if len(q) < 2:
        return {"results": []}
    limit = max(1, min(int(limit or 15), 50))
    # Two OR branches — numeric substring on phone, or case-insensitive
    # regex on name / code.
    digits = re.sub(r"\D", "", q)
    ors: list[dict] = [
        {"name": {"$regex": re.escape(q), "$options": "i"}},
        {"customer_code": {"$regex": re.escape(q), "$options": "i"}},
    ]
    if digits:
        ors.append({"phone_normalized": {"$regex": digits}})
        ors.append({"phone": {"$regex": digits}})
    rows = await db.customers.find(
        {"tenant_id": tid, "$or": ors},
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1,
         "address": 1, "type": 1},
    ).sort("name", 1).to_list(limit)
    return {"results": rows}


@router.post("/crm/phone/sync")
async def phone_sync(body: PhoneCallSyncIn,
                      user: dict = Depends(require_roles(*_STAFF_ROLES))):
    """Companion app posts a batch of call log entries. Duplicates are
    upserted using a per-user dedup key. Returns per-call outcome."""
    tid = user["tenant_id"]
    uid = user["id"]
    inserted = 0
    updated = 0
    matched = 0
    skipped_invalid = 0
    auto_tickets = 0
    setting = await db.tenant_settings.find_one(
        {"tenant_id": tid, "key": "phone_auto_ticket_enabled"},
        {"_id": 0, "value": 1},
    )
    auto_ticket_enabled = (setting is None) or (setting.get("value") is not False)
    for c in body.calls or []:
        ctype = _TYPE_MAP.get(str(c.type).lower())
        if not ctype:
            skipped_invalid += 1
            continue
        cust = await _match_customer(tid, c.number)
        if cust:
            matched += 1
        try:
            _st = datetime.fromisoformat(c.started_at.replace("Z", "+00:00"))
            c.started_at = (_st if _st.tzinfo else _st.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()
        except ValueError:
            pass
        dedup = _dedup_key(uid, c)
        doc = {
            "tenant_id": tid,
            "staff_id": uid,
            "staff_name": user.get("name") or user.get("email"),
            "device_id": c.device_id or body.device_id,
            "dedup_key": dedup,
            "external_id": c.external_id,
            "phone_raw": c.number,
            "phone_normalized": _normalize_phone(c.number),
            "type": ctype,
            "started_at": c.started_at,
            "duration_sec": int(c.duration_sec or 0),
            "display_name": c.display_name,
            "source": "companion",
            "updated_at": now_iso(),
        }
        # One record per call: if the Rescigo Phone app already reported this call live,
        # enrich that row instead of inserting a duplicate from the call log.
        live = await db.phone_calls.find_one({"tenant_id": tid, "alt_keys": dedup}, {"_id": 0, "id": 1})
        if not live and not await db.phone_calls.find_one({"tenant_id": tid, "dedup_key": dedup}, {"_id": 0, "id": 1}):
            norm = _normalize_phone(c.number)
            try:
                st = datetime.fromisoformat(c.started_at.replace("Z", "+00:00"))
                st = st if st.tzinfo else st.replace(tzinfo=timezone.utc)
                lo, hi = (st - timedelta(seconds=120)).isoformat(), (st + timedelta(seconds=120)).isoformat()
                live = await db.phone_calls.find_one({"tenant_id": tid, "staff_id": uid, "source": "app_live", "phone_normalized": norm,
                                                      "started_at": {"$gte": lo, "$lte": hi}}, {"_id": 0, "id": 1})
            except ValueError:
                live = None
        if live:
            await db.phone_calls.update_one({"id": live["id"]}, {"$addToSet": {"alt_keys": dedup},
                                                                  "$set": {"external_id": c.external_id, "calllog_duration_sec": int(c.duration_sec or 0)}})
            updated += 1
            continue
        result = await db.phone_calls.update_one(
            {"tenant_id": tid, "dedup_key": dedup},
            {"$set": doc, "$setOnInsert": {"created_at": now_iso(), "outcome": None, "id": __import__("uuid").uuid4().hex,
                              "customer_id": (cust or {}).get("id"), "customer_name": (cust or {}).get("name"),
                              "customer_code": (cust or {}).get("customer_code")}},
            upsert=True,
        )
        if result.upserted_id:
            inserted += 1
            # Iter 143 · Missed-call auto-ticket. Only for freshly-inserted
            # rows so re-sync is idempotent. Skips when the call was not
            # missed, when we couldn't match a customer, or when that
            # customer already has an open/pending ticket.
            if auto_ticket_enabled and ctype == "missed" and cust:
                existing = await db.tickets.find_one(
                    {"tenant_id": tid, "customer_id": cust["id"],
                     "status": {"$nin": ["closed", "resolved"]}},
                    {"_id": 0, "id": 1, "ticket_no": 1},
                )
                if not existing:
                    ticket_id = await _open_missed_call_ticket(
                        tid, user, cust, c.number, doc.get("started_at"),
                    )
                    if ticket_id:
                        auto_tickets += 1
                        await db.phone_calls.update_one(
                            {"tenant_id": tid, "dedup_key": dedup},
                            {"$set": {"auto_ticket_id": ticket_id}},
                        )
        elif result.modified_count:
            updated += 1
    await audit(tid, uid, "crm.phone.sync", uid,
                 meta={"batch": len(body.calls or []),
                        "inserted": inserted, "updated": updated})
    return {"success": True, "inserted": inserted, "updated": updated,
            "matched": matched, "skipped_invalid": skipped_invalid,
            "auto_tickets": auto_tickets,
            "total": len(body.calls or [])}


async def _open_missed_call_ticket(
    tid: str, user: dict, customer: dict,
    phone_raw: str, started_at: str,
) -> Optional[str]:
    """Create a low-priority CRM ticket flagged as auto-generated by
    the missed-call sync. Never raises — returns the ticket id on
    success or None on any failure."""
    try:
        import uuid as _uuid
        now = now_iso()
        # Ticket number generation matches the rest of the CRM
        seq = await db.tickets.count_documents({"tenant_id": tid})
        ticket_no = f"TKT-M-{seq + 1:05d}"
        ticket = {
            "id": _uuid.uuid4().hex,
            "tenant_id": tid,
            "ticket_no": ticket_no,
            "subject": f"Missed call from {customer.get('name') or phone_raw}",
            "issue": (f"Auto-generated from missed call at {started_at}. "
                       f"Customer {customer.get('name') or ''} "
                       f"({phone_raw}) rang and was not answered. "
                       "Please call them back."),
            "category": "phone_missed_call",
            "priority": "normal",
            "status": "open",
            "customer_id": customer.get("id"),
            "customer_name": customer.get("name"),
            "customer_phone": phone_raw,
            "channel": "phone",
            "source": "phone_missed_call_auto",
            "auto_generated": True,
            "created_at": now,
            "updated_at": now,
            "created_by": user["id"],
            "created_by_name": user.get("name") or user.get("email"),
            "assigned_to": [],
            "assigned_to_names": [],
            "activity_log": [{
                "at": now, "by": "system",
                "by_name": "Missed-call auto-ticket",
                "kind": "create",
                "note": f"Auto-created because {phone_raw} rang and was missed.",
            }],
        }
        await db.tickets.insert_one(ticket)
        # Fire skill-based auto-assign if the tenant has it enabled
        try:
            assign_setting = await db.tenant_settings.find_one(
                {"tenant_id": tid, "key": "tickets_auto_assign_enabled"},
                {"_id": 0, "value": 1},
            )
            if assign_setting and assign_setting.get("value") is True:
                from ai_assist_routes import pick_agent_for_ticket
                pick = await pick_agent_for_ticket(tid, ticket)
                if pick:
                    await db.tickets.update_one(
                        {"id": ticket["id"], "tenant_id": tid},
                        {"$set": {
                            "assigned_to": [pick["id"]],
                            "assigned_to_names": [pick["name"]],
                            "assigned_at": now_iso(),
                            "auto_assigned": True,
                            "auto_assign_score": pick["score"],
                        }},
                    )
        except Exception as e:
            log.warning("auto-assign for missed-call ticket %s failed: %s",
                          ticket["id"], e)
        await audit(tid, user["id"], "crm.ticket.auto_create_missed",
                     ticket["id"], meta={"phone": phone_raw})
        return ticket["id"]
    except Exception as e:
        log.warning("failed to auto-open missed-call ticket for %s: %s",
                     phone_raw, e)
        return None


class AutoTicketToggleIn(BaseModel):
    enabled: bool


@router.get("/crm/phone/settings")
async def get_phone_settings(user: dict = Depends(require_roles(*_STAFF_ROLES))):
    """Iter 143 — tenant-wide toggle for missed-call → auto-ticket."""
    row = await db.tenant_settings.find_one(
        {"tenant_id": user["tenant_id"], "key": "phone_auto_ticket_enabled"},
        {"_id": 0, "value": 1, "updated_at": 1, "updated_by_name": 1},
    )
    return {
        "auto_ticket_enabled": (row is None) or (row.get("value") is not False),
        "updated_at": (row or {}).get("updated_at"),
        "updated_by_name": (row or {}).get("updated_by_name"),
    }


@router.put("/crm/phone/settings")
async def put_phone_settings(
    body: AutoTicketToggleIn,
    user: dict = Depends(require_roles(
        ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)),
):
    tid = user["tenant_id"]
    now = now_iso()
    await db.tenant_settings.update_one(
        {"tenant_id": tid, "key": "phone_auto_ticket_enabled"},
        {"$set": {"value": bool(body.enabled),
                    "updated_at": now, "updated_by": user["id"],
                    "updated_by_name": user.get("name") or user.get("email")}},
        upsert=True,
    )
    await audit(tid, user["id"], "crm.phone.auto_ticket_toggle",
                 meta={"enabled": bool(body.enabled)})
    return {"success": True, "auto_ticket_enabled": bool(body.enabled)}


class PhoneCallLogIn(BaseModel):
    """Manual staff-side call log (used from the web UI when the
    companion app isn't around)."""
    number: str = Field(..., min_length=3, max_length=32)
    type: str = Field(default="outgoing")
    duration_sec: int = Field(default=0, ge=0)
    outcome: Optional[str] = Field(default=None,
        description="attended|missed|callback_needed|voicemail|no_answer")
    notes: Optional[str] = Field(default=None, max_length=600)


@router.post("/crm/phone/log")
async def phone_manual_log(body: PhoneCallLogIn,
                            user: dict = Depends(require_roles(*_STAFF_ROLES))):
    """Staff logs a call outcome manually from the web UI."""
    tid = user["tenant_id"]
    ctype = _TYPE_MAP.get(str(body.type).lower(), "outgoing")
    cust = await _match_customer(tid, body.number)
    doc = {
        "tenant_id": tid,
        "staff_id": user["id"],
        "staff_name": user.get("name") or user.get("email"),
        "phone_raw": body.number,
        "phone_normalized": _normalize_phone(body.number),
        "type": ctype,
        "started_at": now_iso(),
        "duration_sec": int(body.duration_sec or 0),
        "customer_id": (cust or {}).get("id"),
        "customer_name": (cust or {}).get("name"),
        "customer_code": (cust or {}).get("customer_code"),
        "outcome": body.outcome,
        "notes": body.notes,
        "source": "manual",
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    import uuid as _uuid
    doc["id"] = _uuid.uuid4().hex
    doc["dedup_key"] = f"manual:{doc['id']}"
    await db.phone_calls.insert_one(doc)
    await audit(tid, user["id"], "crm.phone.log", doc["id"],
                 meta={"outcome": body.outcome, "type": ctype})
    doc.pop("_id", None)
    return doc


class OutcomeIn(BaseModel):
    outcome: str = Field(..., description="attended|missed|callback_needed|resolved|no_answer")
    notes: Optional[str] = Field(default=None, max_length=600)


@router.patch("/crm/phone/calls/{cid}")
async def set_call_outcome(cid: str, body: OutcomeIn,
                            user: dict = Depends(require_roles(*_STAFF_ROLES))):
    """Attach an outcome + notes to a specific call row (e.g. after
    staff rings the customer back)."""
    tid = user["tenant_id"]
    r = await db.phone_calls.update_one(
        {"$or": [{"id": cid}, {"dedup_key": cid}], "tenant_id": tid},
        {"$set": {"outcome": body.outcome, "notes": body.notes,
                    "updated_at": now_iso(),
                    "outcome_by": user["id"],
                    "outcome_by_name": user.get("name") or user.get("email")}},
    )
    if not r.matched_count:
        raise HTTPException(404, "Call not found")
    await audit(tid, user["id"], "crm.phone.outcome", cid,
                 meta={"outcome": body.outcome})
    return {"success": True}


@router.get("/crm/phone/calls")
async def list_calls(
    type: Optional[str] = None,          # incoming|outgoing|missed|rejected
    outcome: Optional[str] = None,
    customer_id: Optional[str] = None,
    number: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    unmatched_only: bool = False,
    limit: int = 200,
    user: dict = Depends(require_roles(*_STAFF_ROLES)),
):
    tid = user["tenant_id"]
    q: dict = {"tenant_id": tid}
    if type:
        q["type"] = type
    if outcome:
        q["outcome"] = outcome
    if customer_id:
        q["customer_id"] = customer_id
    if number:
        q["phone_normalized"] = _normalize_phone(number)
    if unmatched_only:
        q["customer_id"] = {"$in": [None, ""]}
    if date_from or date_to:
        rng: dict = {}
        if date_from:
            rng["$gte"] = date_from
        if date_to:
            rng["$lte"] = date_to + "T23:59:59"
        q["started_at"] = rng
    rows = await db.phone_calls.find(q, {"_id": 0}) \
        .sort("started_at", -1).to_list(max(1, min(limit, 1000)))
    return rows


@router.get("/crm/phone/summary")
async def call_summary(
    days: int = 7,
    user: dict = Depends(require_roles(*_STAFF_ROLES)),
):
    """Totals for the summary strip. Returns overall + last-N-day
    breakdowns of incoming / attended / missed / callback."""
    tid = user["tenant_id"]
    days = max(1, min(days, 90))
    today = datetime.now(timezone.utc).date()
    start_day = today - timedelta(days=days - 1)
    since = datetime(start_day.year, start_day.month, start_day.day,
                      tzinfo=timezone.utc).isoformat()

    async def _count(match: dict) -> int:
        return await db.phone_calls.count_documents({"tenant_id": tid, **match})

    total = await _count({})
    total_period = await _count({"started_at": {"$gte": since}})
    incoming = await _count({"type": "incoming",
                              "started_at": {"$gte": since}})
    outgoing = await _count({"type": "outgoing",
                              "started_at": {"$gte": since}})
    missed = await _count({"type": "missed",
                            "started_at": {"$gte": since}})
    rejected = await _count({"type": "rejected",
                              "started_at": {"$gte": since}})
    # An "attended" incoming call has a real duration.
    attended = await db.phone_calls.count_documents({
        "tenant_id": tid, "type": "incoming",
        "duration_sec": {"$gt": 0},
        "started_at": {"$gte": since},
    })
    called_back = await _count({"outcome": "attended",
                                 "type": "outgoing",
                                 "started_at": {"$gte": since}})
    pending_callback = await _count({
        "outcome": "callback_needed",
        "started_at": {"$gte": since},
    })
    unmatched = await _count({
        "customer_id": {"$in": [None, ""]},
        "started_at": {"$gte": since},
    })
    return {
        "days": days,
        "total": total,
        "total_period": total_period,
        "incoming": incoming,
        "outgoing": outgoing,
        "attended": attended,
        "missed": missed,
        "rejected": rejected,
        "called_back": called_back,
        "pending_callback": pending_callback,
        "unmatched": unmatched,
    }


@router.get("/crm/phone/report")
async def phone_report(
    days: int = 7,
    user: dict = Depends(require_roles(*_STAFF_ROLES)),
):
    """Iter 144 · weekly call-analytics report.

    Returns two breakdowns for the given window:
      - by_staff — missed / attended / outgoing / total per staff member
      - by_lsgd  — same, grouped by the matched customer's LSGD
    Plus a per-day series for the header sparkline.
    """
    tid = user["tenant_id"]
    days = max(1, min(days, 90))
    today = datetime.now(timezone.utc).date()
    start_day = today - timedelta(days=days - 1)
    since = datetime(start_day.year, start_day.month, start_day.day,
                      tzinfo=timezone.utc).isoformat()

    # --- Per-staff aggregation ------------------------------------------
    staff_agg: dict[str, dict] = {}
    async for c in db.phone_calls.find(
        {"tenant_id": tid, "started_at": {"$gte": since}},
        {"_id": 0, "staff_id": 1, "staff_name": 1, "type": 1,
         "duration_sec": 1, "outcome": 1, "customer_id": 1},
    ):
        sid = c.get("staff_id") or "__none__"
        row = staff_agg.setdefault(sid, {
            "staff_id": sid, "staff_name": c.get("staff_name") or "—",
            "total": 0, "incoming": 0, "outgoing": 0,
            "attended": 0, "missed": 0, "callback_pending": 0,
        })
        row["total"] += 1
        t = c.get("type")
        if t == "incoming":
            row["incoming"] += 1
            if (c.get("duration_sec") or 0) > 0:
                row["attended"] += 1
        elif t == "outgoing":
            row["outgoing"] += 1
        elif t == "missed":
            row["missed"] += 1
        if c.get("outcome") == "callback_needed":
            row["callback_pending"] += 1

    by_staff = sorted(staff_agg.values(),
                       key=lambda r: (-r["total"], r["staff_name"]))

    # --- Per-LSGD aggregation via customer join -------------------------
    # Pull the phones for matched calls and their customer.lsgd
    cust_ids = set()
    async for c in db.phone_calls.find(
        {"tenant_id": tid, "started_at": {"$gte": since},
         "customer_id": {"$nin": [None, ""]}},
        {"_id": 0, "customer_id": 1},
    ):
        cust_ids.add(c["customer_id"])
    cust_map: dict[str, dict] = {}
    if cust_ids:
        async for cu in db.customers.find(
            {"tenant_id": tid, "id": {"$in": list(cust_ids)}},
            {"_id": 0, "id": 1, "lsgd_id": 1},
        ):
            cust_map[cu["id"]] = cu
    lsgd_ids = list({(c.get("lsgd_id") or "").strip() for c in cust_map.values()
                     if c.get("lsgd_id")})
    lsgd_name: dict[str, str] = {}
    if lsgd_ids:
        async for loc in db.locations.find(
            {"tenant_id": tid, "id": {"$in": lsgd_ids}},
            {"_id": 0, "id": 1, "name": 1},
        ):
            lsgd_name[loc["id"]] = loc.get("name") or loc["id"]

    lsgd_agg: dict[str, dict] = {}
    async for c in db.phone_calls.find(
        {"tenant_id": tid, "started_at": {"$gte": since}},
        {"_id": 0, "customer_id": 1, "type": 1, "duration_sec": 1},
    ):
        cu = cust_map.get(c.get("customer_id") or "")
        key = (cu or {}).get("lsgd_id") or "__unmatched__"
        row = lsgd_agg.setdefault(key, {
            "lsgd_id": key,
            "lsgd_name": lsgd_name.get(key) or (
                "— No customer matched —" if key == "__unmatched__"
                else "Unknown LSGD"
            ),
            "total": 0, "incoming": 0, "outgoing": 0,
            "attended": 0, "missed": 0,
        })
        row["total"] += 1
        t = c.get("type")
        if t == "incoming":
            row["incoming"] += 1
            if (c.get("duration_sec") or 0) > 0:
                row["attended"] += 1
        elif t == "outgoing":
            row["outgoing"] += 1
        elif t == "missed":
            row["missed"] += 1

    by_lsgd = sorted(lsgd_agg.values(),
                     key=lambda r: (-r["total"], r["lsgd_name"]))

    # --- Daily series --------------------------------------------------
    daily = {}
    async for c in db.phone_calls.find(
        {"tenant_id": tid, "started_at": {"$gte": since}},
        {"_id": 0, "type": 1, "started_at": 1, "duration_sec": 1},
    ):
        day = str(c.get("started_at") or "")[:10]
        row = daily.setdefault(day, {"day": day, "missed": 0, "attended": 0, "outgoing": 0})
        t = c.get("type")
        if t == "missed":
            row["missed"] += 1
        elif t == "incoming" and (c.get("duration_sec") or 0) > 0:
            row["attended"] += 1
        elif t == "outgoing":
            row["outgoing"] += 1
    series: list[dict] = []
    for i in range(days - 1, -1, -1):
        d = (today - timedelta(days=i)).isoformat()
        series.append(daily.get(d, {"day": d, "missed": 0, "attended": 0, "outgoing": 0}))

    total_missed = sum(r["missed"] for r in series)
    total_attended = sum(r["attended"] for r in series)
    response_rate = round(
        (total_attended / (total_attended + total_missed)) * 100, 1,
    ) if (total_attended + total_missed) else 0.0

    return {
        "days": days,
        "since": since,
        "total_missed": total_missed,
        "total_attended": total_attended,
        "response_rate": response_rate,
        "by_staff": by_staff,
        "by_lsgd": by_lsgd,
        "series": series,
    }


# ═════════════════════════════════════════════════════════════════════
# Iter 145 · Phone CRM companion-app 6-digit passcode
# ═════════════════════════════════════════════════════════════════════
#
# Admin selects a Phone-CRM operator on the web (roles: admin / manager
# / office / coordinator / hr) and sets a 6-digit passcode stored
# (bcrypt-hashed) on the user document. The Android companion app
# authenticates with `identifier (phone OR email) + passcode` and
# receives an admin-panel `access` JWT so every existing
# `/api/crm/phone/*` endpoint keeps working unchanged.
#
# Rate limit: 5 wrong attempts on the same identifier → 15-min lockout.

_PASSCODE_RE = re.compile(r"^\d{6}$")
_PASSCODE_ADMIN_ROLES = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)
_PASSCODE_OPERATOR_ROLES = _STAFF_ROLES   # who is *allowed* to have a passcode
_PASSCODE_MAX_ATTEMPTS = 5
_PASSCODE_LOCK_MINUTES = 15
_PASSCODE_TOKEN_DAYS = 30


def _issue_passcode_token(user: dict, device_id: str = "") -> str:
    """Mint an admin-panel `access` JWT with a longer 30-day life so the
    companion app doesn't have to re-authenticate every 12 hours."""
    payload = {
        "sub": user["id"],
        "email": user.get("email", ""),
        "role": user.get("role", ""),
        "tenant_id": user["tenant_id"],
        "device_id": device_id,
        "type": "access",
        "src": "phone_crm_passcode",
        "exp": datetime.now(timezone.utc) + _td(days=_PASSCODE_TOKEN_DAYS),
    }
    return _jwt.encode(payload, _os.environ["JWT_SECRET"], algorithm="HS256")


class PasscodeSetIn(BaseModel):
    staff_id: str = Field(..., min_length=1, max_length=64)
    passcode: str = Field(..., description="Exactly 6 digits")


@router.post("/crm/phone/passcode/set")
async def phone_passcode_set(
    body: PasscodeSetIn,
    user: dict = Depends(require_roles(*_PASSCODE_ADMIN_ROLES)),
):
    """Admin sets/updates a Phone-CRM operator's 6-digit passcode."""
    if not _PASSCODE_RE.match(body.passcode):
        raise HTTPException(400, "Passcode must be exactly 6 digits")
    tid = user["tenant_id"]
    target = await db.users.find_one(
        {"id": body.staff_id, "tenant_id": tid},
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "email": 1, "role": 1},
    )
    if not target:
        raise HTTPException(404, "Staff not found")
    if target.get("role") not in _PASSCODE_OPERATOR_ROLES:
        raise HTTPException(400,
            f"Role '{target.get('role')}' is not allowed to use Phone CRM. "
            "Allowed: admin / manager / office / coordinator / hr.")
    now = now_iso()
    await db.users.update_one(
        {"id": body.staff_id, "tenant_id": tid},
        {"$set": {
            "phone_crm_passcode_hash": hash_password(body.passcode),
            "phone_crm_passcode_set_at": now,
            "phone_crm_passcode_set_by": user["id"],
            "phone_crm_passcode_set_by_name": user.get("name") or user.get("email"),
            "phone_crm_passcode_failed_attempts": 0,
            "phone_crm_passcode_locked_until": None,
        }},
    )
    await audit(tid, user["id"], "crm.phone.passcode_set", body.staff_id,
                meta={"staff_name": target.get("name")})
    return {"success": True,
            "staff": {"id": target["id"], "name": target.get("name"),
                       "phone": target.get("phone"), "email": target.get("email"),
                       "role": target.get("role")},
            "set_at": now}


class PasscodeClearIn(BaseModel):
    staff_id: str = Field(..., min_length=1, max_length=64)


@router.post("/crm/phone/passcode/clear")
async def phone_passcode_clear(
    body: PasscodeClearIn,
    user: dict = Depends(require_roles(*_PASSCODE_ADMIN_ROLES)),
):
    tid = user["tenant_id"]
    r = await db.users.update_one(
        {"id": body.staff_id, "tenant_id": tid},
        {"$unset": {
            "phone_crm_passcode_hash": "",
            "phone_crm_passcode_set_at": "",
            "phone_crm_passcode_set_by": "",
            "phone_crm_passcode_set_by_name": "",
            "phone_crm_passcode_failed_attempts": "",
            "phone_crm_passcode_locked_until": "",
        }},
    )
    if not r.matched_count:
        raise HTTPException(404, "Staff not found")
    await audit(tid, user["id"], "crm.phone.passcode_clear", body.staff_id)
    return {"success": True}


@router.get("/crm/phone/passcode/staff")
async def phone_passcode_staff_list(
    user: dict = Depends(require_roles(*_PASSCODE_ADMIN_ROLES)),
):
    """List all Phone-CRM-capable users with a `has_passcode` flag."""
    tid = user["tenant_id"]
    rows = await db.users.find(
        {"tenant_id": tid,
         "role": {"$in": list(_PASSCODE_OPERATOR_ROLES)},
         "$or": [{"active": {"$ne": False}}, {"is_active": {"$ne": False}}]},
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "email": 1, "role": 1,
         "phone_crm_passcode_hash": 1, "phone_crm_passcode_set_at": 1,
         "phone_crm_passcode_set_by_name": 1},
    ).sort("name", 1).to_list(2000)
    out = []
    for s in rows:
        out.append({
            "id": s["id"],
            "name": s.get("name") or "—",
            "phone": s.get("phone"),
            "email": s.get("email"),
            "role": s.get("role"),
            "has_passcode": bool(s.get("phone_crm_passcode_hash")),
            "set_at": s.get("phone_crm_passcode_set_at"),
            "set_by_name": s.get("phone_crm_passcode_set_by_name"),
        })
    return {"staff": out, "total": len(out)}


class PasscodeLoginIn(BaseModel):
    identifier: str = Field(..., min_length=3, max_length=120,
                             description="Operator phone OR email")
    passcode: str = Field(..., description="6-digit passcode")
    device_id: str = Field(default="", max_length=128)


def _match_identifier_query(identifier: str) -> dict:
    ident = identifier.strip()
    if not ident:
        return {"_never": True}
    ors: list[dict] = []
    if "@" in ident:
        ors.append({"email": {"$regex": f"^{re.escape(ident)}$",
                                "$options": "i"}})
    norm = _normalize_phone(ident)
    if norm:
        ors.append({"phone": {"$regex": norm + "$"}})
    if not ors:
        return {"_never": True}
    return {"$or": ors}


@router.post("/crm/phone/passcode/login")
async def phone_passcode_login(body: PasscodeLoginIn):
    """Public — companion app authenticates with identifier + 6-digit
    passcode and receives an admin-panel access JWT valid for 30 days."""
    if not _PASSCODE_RE.match(body.passcode):
        raise HTTPException(400, "Passcode must be exactly 6 digits")
    q = _match_identifier_query(body.identifier)
    if q.get("_never"):
        raise HTTPException(401, "Invalid credentials")
    target = await db.users.find_one(q, {"_id": 0})
    if not target:
        raise HTTPException(401, "Invalid credentials")
    if target.get("role") not in _PASSCODE_OPERATOR_ROLES:
        raise HTTPException(403,
            "This account is not allowed to use Phone CRM.")
    pw_hash = target.get("phone_crm_passcode_hash")
    if not pw_hash:
        raise HTTPException(401, {
            "code": "no_passcode_set",
            "message": "No Phone-CRM passcode set for this operator. "
                         "Ask your admin to set one from Phone CRM → Passcodes.",
        })
    # Lockout check
    locked_until = target.get("phone_crm_passcode_locked_until")
    now_dt = datetime.now(timezone.utc)
    if locked_until:
        try:
            lu = datetime.fromisoformat(
                str(locked_until).replace("Z", "+00:00"))
            if lu > now_dt:
                mins = max(1, int((lu - now_dt).total_seconds() // 60) + 1)
                raise HTTPException(429, {
                    "code": "locked",
                    "message": f"Too many wrong attempts. Try again in {mins} min.",
                })
        except (ValueError, TypeError):
            pass
    if not verify_password(body.passcode, pw_hash):
        attempts = int(target.get("phone_crm_passcode_failed_attempts") or 0) + 1
        upd: dict = {"phone_crm_passcode_failed_attempts": attempts}
        if attempts >= _PASSCODE_MAX_ATTEMPTS:
            upd["phone_crm_passcode_locked_until"] = (
                now_dt + timedelta(minutes=_PASSCODE_LOCK_MINUTES)
            ).isoformat()
            upd["phone_crm_passcode_failed_attempts"] = 0
        await db.users.update_one(
            {"id": target["id"], "tenant_id": target["tenant_id"]},
            {"$set": upd},
        )
        raise HTTPException(401, "Invalid passcode")
    await db.users.update_one(
        {"id": target["id"], "tenant_id": target["tenant_id"]},
        {"$set": {"phone_crm_passcode_failed_attempts": 0,
                    "phone_crm_passcode_locked_until": None,
                    "phone_crm_last_login_at": now_iso()}},
    )
    token = _issue_passcode_token(target, device_id=body.device_id)
    await audit(target["tenant_id"], target["id"],
                 "crm.phone.passcode_login", body.device_id or "",
                 meta={"identifier": body.identifier})
    return {
        "token": token,
        "user_type": "phone_crm",
        "user": {
            "id": target["id"],
            "name": target.get("name"),
            "phone": target.get("phone"),
            "email": target.get("email"),
            "role": target.get("role"),
        },
    }

