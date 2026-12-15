"""Rescigo Care (Phase 1): clinic OP tokens + live queue + TV display, teleconsult (browser WebRTC signalling over
polling, chat), Consult-now instant pool with auto-refund, e-prescriptions, prescription quotes → orders,
refill reminders, commission/GST, live board and settlements."""
import asyncio
import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field

from storage import APP_NAME, get_object, put_object

from core import db, new_id, now_iso, get_current_customer, require_roles
from service_partners_routes import get_current_partner
from customer_alerts import EVENTS, notify_customer

log = logging.getLogger("rescigo.care")
cust_router = APIRouter(prefix="/me/care", tags=["care"])
partner_router = APIRouter(prefix="/service-partners/me/care", tags=["care"])
admin_router = APIRouter(prefix="/crm/care", tags=["care"])
public_router = APIRouter(prefix="/public/op", tags=["care"])
OPS = require_roles("superadmin", "admin", "manager")

EVENTS.update({
    "op_three_ahead": ("booking", "Almost your turn", "3 patients before you · token {ref}.", True, "View token", "Please be at the clinic."),
    "op_next": ("booking", "You're next", "You're next at the clinic · token {ref}.", True, "View token", "Please be ready near the doctor's room."),
    "op_called": ("booking", "Doctor is calling you", "Token {ref} — please go in now.", True, "View token", ""),
    "consult_accepted": ("booking", "Doctor is joining", "{ref} accepted your consult.", True, "Join call", "Open the waiting room."),
    "consult_refunded": ("payment", "Consult refunded", "No doctor was free for {ref}. {amt} was refunded to your wallet.", True, "View wallet", "You can book a scheduled slot."),
    "erx_ready": ("booking", "Prescription ready", "Your prescription {ref} is ready.", True, "View prescription", "Order medicines or book tests in one tap."),
    "rx_quoted": ("payment", "Price ready", "The pharmacy quoted {amt} for {ref}.", True, "Review & pay", "Accept to place the order."),
    "refill_due": ("booking", "Medicine running out", "{ref}", True, "Reorder", "Reorder in one tap or book a follow-up."),
})

DEFAULTS = {
    "op_enabled": True, "tele_enabled": True, "instant_enabled": True, "pay_at_clinic": True,
    "instant_specialties": ["General Physician", "Paediatrics", "Dermatology", "Gynaecology", "ENT"],
    "instant_wait_min": 5, "followup_days": 3, "call_limit_min": 30,
    "refill_enabled": True, "refill_days_before": 2, "op_whatsapp": True,
    "blocked_tele_categories": ["narcotic", "psychotropic"], "video_provider": "builtin",
    "commission": {"pharmacy": 5.0, "lab": 5.0, "doctor": 0.0}, "gst_enabled": True, "gst_rate": 18.0, "gateway_fee_pct": 2.0,
    "fee_bands": {}, "tv_enabled": True,
    "walkin_enabled": True, "emergency_enabled": True, "emergency_fee_enabled": False, "emergency_fee": 0, "clinical_override": True, "emergency_limit": 0,
    "features": {}
}


async def care_settings(tid: str) -> dict:
    d = await db.health_ops_settings.find_one({"tenant_id": tid}, {"_id": 0, "care": 1}) or {}
    return {**DEFAULTS, **(d.get("care") or {})}


def _today() -> str:
    return datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d")


# ───────────────────────── commission / GST (used by order + booking flows)
async def money_split(tid: str, partner: dict, amount: float, online: bool = False) -> dict:
    s = await care_settings(tid)
    kind = partner.get("subcategory")
    pct = partner.get("care_commission_pct")
    pct = float(pct if pct is not None else s["commission"].get(kind, 0) if kind in ("doctor", "lab", "pharmacy") else 0)
    comm = round(amount * pct / 100, 2)
    gst = round(comm * float(s["gst_rate"]) / 100, 2) if s["gst_enabled"] and not partner.get("gst_not_applicable") else 0.0
    gw = round(amount * float(s.get("gateway_fee_pct") or 0) / 100, 2) if online else 0.0
    return {"gross": round(amount, 2), "commission_pct": pct, "commission": comm, "gst": gst, "gateway_fee": gw, "partner_net": round(amount - comm - gst - gw, 2)}


# ───────────────────────── OP queue
async def _queue(pid: str, date: str) -> tuple[list, dict]:
    rows = await db.health_bookings.find({"partner_id": pid, "type": "doctor", "details.direct_rx": {"$ne": True}, "details.mode": "clinic", "details.slot_date": date,
                                          "status": {"$nin": ["cancelled"]}}, {"_id": 0}).to_list(500)
    rows.sort(key=lambda b: (b["details"].get("token_no") or 999))
    st = await db.op_queue_state.find_one({"partner_id": pid, "date": date}, {"_id": 0}) or {"now_serving": 0, "status": "not_started"}
    return rows, st


async def assign_token(b: dict) -> int:
    """Clinic booking → next token for that doctor/day (called after booking insert)."""
    d = b["details"]
    seq = await db.counters.find_one_and_update({"_id": f"op_token:{b['partner_id']}:{d['slot_date']}"}, {"$inc": {"n": 1}},
                                                upsert=True, return_document=True)
    await db.health_bookings.update_one({"id": b["id"]}, {"$set": {"details.token_no": seq["n"], "details.op_status": "booked"}})
    return seq["n"]


def _eta(st: dict, token: int, per_min: int) -> int:
    return max(0, (token - max(st.get("now_serving") or 0, 0) - 1)) * per_min


@cust_router.get("/token/{bid}")
async def cust_token(bid: str, cust: dict = Depends(get_current_customer)):
    b = await db.health_bookings.find_one({"id": bid, "customer_id": cust["id"]}, {"_id": 0})
    if not b or b["details"].get("mode") != "clinic":
        raise HTTPException(404, "Clinic booking not found")
    if not b["details"].get("token_no"):
        await assign_token(b)
        b = await db.health_bookings.find_one({"id": bid}, {"_id": 0})
    rows, st = await _queue(b["partner_id"], b["details"]["slot_date"])
    prof = await db.doctor_profiles.find_one({"partner_id": b["partner_id"]}, {"_id": 0, "slot_minutes": 1}) or {}
    tok = b["details"]["token_no"]
    ahead = sum(1 for r in rows if (r["details"].get("token_no") or 0) < tok and r["details"].get("op_status") not in ("done", "no_show", "skipped"))
    return {"booking_no": b["no"], "doctor": b.get("partner_name"), "date": b["details"]["slot_date"], "token_no": tok,
            "now_serving": st.get("now_serving") or 0, "queue_status": st.get("status"), "ahead": ahead,
            "eta_min": ahead * int(prof.get("slot_minutes") or 10), "my_status": b["details"].get("op_status") or "booked"}


class QueueAct(BaseModel):
    action: str                     # call_next | recall | status | state | walk_in
    booking_id: Optional[str] = None
    status: Optional[str] = None    # checked_in | in_consult | done | no_show | skipped ; state: in_session | break | ended
    name: Optional[str] = Field(None, max_length=80)
    phone: Optional[str] = Field(None, max_length=20)
    date: Optional[str] = None
    kind: Optional[str] = None       # walk_in | emergency
    pay_method: Optional[str] = None  # cash | upi | card | exempt | later
    fast_track: bool = False
    age: Optional[int] = Field(None, ge=0, le=120)
    gender: Optional[str] = Field(None, max_length=12)
    reason: Optional[str] = Field(None, max_length=300)
    to_partner_id: Optional[str] = None


OP_STATUSES = ("booked", "checked_in", "called", "in_consult", "done", "no_show", "skipped", "cancelled", "priority", "referred")


async def _doctor(ctx: dict) -> dict:
    p = ctx["partner"]
    if p.get("subcategory") != "doctor":
        raise HTTPException(403, "Only doctor partners can use the clinic queue")
    return p


async def _alert_queue(p: dict, rows: list, serving: int):
    for r in rows:
        t = r["details"].get("token_no") or 0
        ev = "op_called" if t == serving else "op_next" if t == serving + 1 else "op_three_ahead" if t == serving + 3 else None
        if ev and r.get("customer_id"):
            await notify_customer(tenant_id=p["tenant_id"], customer_id=r["customer_id"], event=ev, dedupe_key=f"{ev}:{r['id']}",
                                  link=f"/me/care/token/{r['id']}", ref_type="health_booking", ref_id=r["id"], ref_no=f"#{t}")


@partner_router.get("/queue")
async def partner_queue(date: Optional[str] = None, ctx: dict = Depends(get_current_partner)):
    p = await _doctor(ctx)
    rows, st = await _queue(p["id"], date or _today())
    for r in rows:
        if not r["details"].get("token_no"):
            r["details"]["token_no"] = await assign_token(r)
    rows.sort(key=lambda b: (not b["details"].get("emergency"), b["details"]["token_no"]))
    prof = await db.doctor_profiles.find_one({"partner_id": p["id"]}, {"_id": 0, "consult_duration_min": 1}) or {}
    durs = [e["mins"] async for e in db.op_queue_events.find({"partner_id": p["id"], "mins": {"$gt": 0}}, {"_id": 0, "mins": 1}).sort("at", -1).limit(30)]
    per = round(sum(durs) / len(durs), 1) if len(durs) >= 3 else float(prof.get("consult_duration_min") or 10)
    pos = 0
    for r in rows:
        if r["details"].get("op_status") in (None, "booked", "checked_in", "priority", "called"):
            r["_eta"] = round(pos * per)
            pos += 1
    return {"date": date or _today(), "state": st, "avg_consult_min": per, "tokens": [{
        "emergency": r["details"].get("emergency", False), "fast_track": r["details"].get("fast_track", False), "eta_min": r.get("_eta"),
        "age": r["details"].get("patient_age"), "gender": r["details"].get("patient_gender"), "pay_method": r["details"].get("payment_method"),
        "id": r["id"], "no": r["no"], "token_no": r["details"]["token_no"], "op_status": r["details"].get("op_status") or "booked",
        "patient": r["details"].get("patient_name") or r.get("customer_name"), "phone": r.get("customer_phone"),
        "walk_in": r["details"].get("walk_in", False), "payment_status": r.get("payment_status"), "slot_time": r["details"].get("slot_time"),
        "checked_in_at": r["details"].get("checked_in_at"), "amount": r.get("amount")} for r in rows]}


async def _log_op(p: dict, date: str, action: str, ctx: dict, booking_id: Optional[str] = None, **extra):
    await db.op_queue_events.insert_one({"id": new_id(), "tenant_id": p["tenant_id"], "partner_id": p["id"], "date": date, "action": action,
                                         "booking_id": booking_id, "by": ctx["user"].get("name") or ctx["user"].get("email"),
                                         "by_role": ctx["user"].get("role") or "owner", "at": now_iso(), **extra})


@partner_router.get("/queue/patient")
async def desk_find_patient(phone: str, ctx: dict = Depends(get_current_partner)):
    d10 = re.sub(r"\D", "", phone)[-10:]
    if len(d10) != 10:
        return {"patients": []}
    tid = ctx["partner"]["tenant_id"]
    out = []
    c = await db.customers.find_one({"tenant_id": tid, "phone": {"$regex": f"{d10}$"}}, {"_id": 0, "id": 1, "name": 1, "phone": 1})
    if c:
        out.append({"name": c["name"], "phone": c["phone"], "customer_id": c["id"], "source": "Rescigo account"})
        async for m in db.customer_health_profiles.find({"customer_id": c["id"]}, {"_id": 0, "family": 1}).limit(1):
            for f in m.get("family") or []:
                out.append({"name": f.get("name"), "phone": c["phone"], "customer_id": c["id"], "age": f.get("age"), "gender": f.get("gender"), "source": f"Family · {f.get('relation') or ''}"})
    async for b in db.health_bookings.find({"partner_id": ctx["partner"]["id"], "customer_phone": {"$regex": f"{d10}$"}}, {"_id": 0, "details.patient_name": 1, "details.patient_age": 1, "details.patient_gender": 1, "customer_phone": 1}).sort("created_at", -1).limit(10):
        n = (b.get("details") or {}).get("patient_name")
        if n and not any(x["name"] == n for x in out):
            out.append({"name": n, "phone": b["customer_phone"], "age": b["details"].get("patient_age"), "gender": b["details"].get("patient_gender"), "source": "Previous visit"})
    return {"patients": out}


@partner_router.get("/queue/cash")
async def desk_cash(date: Optional[str] = None, ctx: dict = Depends(get_current_partner)):
    d = date or _today()
    tot, rows = {}, []
    async for b in db.health_bookings.find({"partner_id": ctx["partner"]["id"], "details.slot_date": d, "details.mode": "clinic", "payment_status": "paid"},
                                           {"_id": 0, "no": 1, "amount": 1, "details.payment_method": 1, "details.collected_by": 1, "details.token_no": 1}):
        m = (b.get("details") or {}).get("payment_method") or "online"
        tot[m] = round(tot.get(m, 0) + float(b.get("amount") or 0), 2)
        rows.append({"no": b["no"], "token_no": b["details"].get("token_no"), "amount": b.get("amount"), "method": m, "by": b["details"].get("collected_by")})
    return {"date": d, "by_method": tot, "total": round(sum(tot.values()), 2), "rows": rows}


@partner_router.get("/queue/events")
async def queue_events(date: Optional[str] = None, ctx: dict = Depends(get_current_partner)):
    rows = await db.op_queue_events.find({"partner_id": ctx["partner"]["id"], "date": date or _today(), "action": {"$ne": "consult_time"}}, {"_id": 0}).sort("at", -1).limit(100).to_list(100)
    return {"events": rows}


@partner_router.post("/queue")
async def partner_queue_act(body: QueueAct, ctx: dict = Depends(get_current_partner)):
    p = await _doctor(ctx)
    date = body.date or _today()
    key = {"partner_id": p["id"], "date": date}
    rows, st = await _queue(p["id"], date)
    if body.action == "state":
        if body.status not in ("in_session", "break", "ended"):
            raise HTTPException(400, "state must be in_session, break or ended")
        await db.op_queue_state.update_one(key, {"$set": {"status": body.status, "updated_at": now_iso()}}, upsert=True)
    elif body.action == "call_next":
        cs = await care_settings(p["tenant_id"])
        waiting = [r for r in rows if r["details"].get("op_status") in (None, "booked", "checked_in", "priority")]
        pri = [r for r in waiting if r["details"].get("emergency")] if cs.get("clinical_override", True) else []
        pending = pri or [r for r in waiting if not r["details"].get("emergency") and (r["details"].get("token_no") or 0) > (st.get("now_serving") or 0)] \
            or [r for r in waiting if not r["details"].get("emergency")]
        if not pending:
            raise HTTPException(400, "No more patients waiting")
        nxt = pending[0]
        cur = [r for r in rows if r["details"].get("op_status") == "in_consult"]
        for c in cur:
            await db.health_bookings.update_one({"id": c["id"]}, {"$set": {"details.op_status": "done"}})
            if c["details"].get("consult_started_at"):
                mins = (datetime.now(timezone.utc) - datetime.fromisoformat(c["details"]["consult_started_at"])).total_seconds() / 60
                if 0.5 < mins < 120:
                    await db.op_queue_events.insert_one({"id": new_id(), "partner_id": p["id"], "date": date, "action": "consult_time", "mins": round(mins, 1), "at": now_iso()})
        await db.health_bookings.update_one({"id": nxt["id"]}, {"$set": {"details.op_status": "in_consult", "details.consult_started_at": now_iso()}})
        serving = nxt["details"]["token_no"]
        await db.op_queue_state.update_one(key, {"$set": {"now_serving": serving, "status": "in_session", "called_at": now_iso()}}, upsert=True)
        await _alert_queue(p, rows, serving)
    elif body.action == "recall":
        await db.op_queue_state.update_one(key, {"$set": {"called_at": now_iso()}}, upsert=True)
    elif body.action == "status":
        if body.status not in OP_STATUSES:
            raise HTTPException(400, "Unknown token status")
        extra = {"details.checked_in_at": now_iso()} if body.status == "checked_in" else {"details.consult_started_at": now_iso()} if body.status == "in_consult" else {}
        if body.status in ("referred", "cancelled", "priority") and not (body.reason or "").strip():
            raise HTTPException(400, "Add a reason for this change")
        if body.status == "priority":
            extra["details.emergency"] = True
        if body.reason:
            extra["details.op_note"] = body.reason
        r = await db.health_bookings.find_one_and_update({"id": body.booking_id, "partner_id": p["id"]}, {"$set": {"details.op_status": body.status, **extra}})
        if not r:
            raise HTTPException(404, "Token not found")
        if body.status == "in_consult":  # "Call now" on a specific token
            await db.op_queue_state.update_one(key, {"$set": {"now_serving": r["details"].get("token_no"), "called_at": now_iso(), "status": "in_session"}}, upsert=True)
        if body.status == "done":
            await db.health_bookings.update_one({"id": body.booking_id}, {"$set": {"status": "completed", "updated_at": now_iso()}})
    elif body.action == "collect":  # pay-at-clinic fee collected at the desk
        r = await db.health_bookings.update_one({"id": body.booking_id, "partner_id": p["id"], "payment_status": {"$nin": ["paid", "exempt"]}},
                                                {"$set": {"payment_status": "paid", "paid_at": now_iso(), "details.payment_method": body.pay_method if body.pay_method in ("cash", "upi", "card") else "cash",
                                                          "details.collected_by": ctx["user"].get("name")}})
        if not r.matched_count:
            raise HTTPException(400, "Already paid or token not found")
    elif body.action == "transfer":
        to = await db.service_partners.find_one({"id": body.to_partner_id, "tenant_id": p["tenant_id"], "subcategory": "doctor", "is_active": True}, {"_id": 0, "id": 1, "name": 1})
        if not to or to["id"] == p["id"] or not (body.reason or "").strip():
            raise HTTPException(400, "Pick another doctor and add a reason")
        r = await db.health_bookings.find_one_and_update({"id": body.booking_id, "partner_id": p["id"]},
                                                         {"$set": {"partner_id": to["id"], "partner_name": to["name"], "details.op_status": "booked", "details.token_no": None,
                                                                   "details.transferred_from": p["id"], "details.op_note": body.reason}}, return_document=True)
        if not r:
            raise HTTPException(404, "Token not found")
        r.pop("_id", None)
        await assign_token(r)
    elif body.action == "walk_in":
        if not (body.name or "").strip():
            raise HTTPException(400, "Enter the patient's name")
        if body.kind not in (None, "walk_in", "emergency") or body.pay_method not in (None, "cash", "upi", "card", "later", "exempt"):
            raise HTTPException(400, "Unknown OP type or payment method")
        if body.kind == "emergency" and not (body.reason or "").strip():
            raise HTTPException(400, "Add the presenting complaint for triage")
        cs = await care_settings(p["tenant_id"])
        from care3_routes import effective_features
        ff = await effective_features(p)
        cs = {**cs, "walkin_enabled": cs.get("walkin_enabled", True) and ff["walk_in"]["on"], "emergency_enabled": cs.get("emergency_enabled", True) and ff["emergency_op"]["on"],
              "emergency_fee_enabled": cs.get("emergency_fee_enabled") and ff["fast_track_fee"]["on"]}
        emergency = body.kind == "emergency"
        if emergency and not cs.get("emergency_enabled", True):
            raise HTTPException(400, "Emergency OP is switched off")
        if not emergency and not cs.get("walkin_enabled", True):
            raise HTTPException(400, "Walk-in OP is switched off")
        if emergency and cs.get("emergency_limit"):
            n = sum(1 for r in rows if r["details"].get("emergency"))
            if n >= int(cs["emergency_limit"]):
                raise HTTPException(400, "Today's emergency ticket limit is reached — refer the patient to emergency care")
        prof = await db.doctor_profiles.find_one({"partner_id": p["id"]}, {"_id": 0}) or {}
        fee = float(prof.get("fee_clinic") or 0)
        ft = bool(body.fast_track and cs.get("emergency_fee_enabled") and not emergency)
        if ft:
            fee += float(prof.get("fast_track_fee") or cs.get("emergency_fee") or 0)
        pm = body.pay_method or "later"
        if emergency and not body.pay_method:
            pm = "exempt"
        paid = pm in ("cash", "upi", "card")
        cust = None
        if body.phone:
            d10 = re.sub(r"\D", "", body.phone)[-10:]
            cust = await db.customers.find_one({"tenant_id": p["tenant_id"], "phone": {"$regex": f"{d10}$"}}, {"_id": 0, "id": 1, "name": 1}) if len(d10) == 10 else None
            if not cust and len(d10) == 10:
                from care4_routes import create_patient_profile
                cust = await create_patient_profile(p, d10, body.name)
        from health_booking_routes import _next_booking_no
        b = {"id": new_id(), "no": await _next_booking_no(p["tenant_id"], "DOC"), "tenant_id": p["tenant_id"], "partner_id": p["id"],
             "partner_name": p["name"], "customer_id": (cust or {}).get("id"), "customer_phone": body.phone, "type": "doctor", "status": "confirmed",
             "amount": 0.0 if pm == "exempt" else fee, "fee_waived": fee if pm == "exempt" else None, "currency": "INR", "payment_status": "paid" if paid else "exempt" if pm == "exempt" else "pending",
             "paid_at": now_iso() if paid else None,
             "details": {"mode": "clinic", "slot_date": date, "patient_name": body.name.strip(), "patient_age": body.age, "patient_gender": body.gender,
                         "walk_in": True, "emergency": emergency, "fast_track": ft, "reason": body.reason,
                         "payment_method": pm if paid else "clinic", "collected_by": ctx["user"].get("name") if paid else None,
                         "op_status": "priority" if emergency else "checked_in", "checked_in_at": now_iso()},
             "timeline": [{"status": "confirmed", "at": now_iso(), "note": "Emergency OP" if emergency else "Walk-in"}], "created_at": now_iso(), "updated_at": now_iso()}
        await db.health_bookings.insert_one(b)
        b.pop("_id", None)
        tok = await assign_token(b)
        await db.health_bookings.update_one({"id": b["id"]}, {"$set": {"details.op_status": "priority" if emergency else "checked_in"}})
        out = await partner_queue(date, ctx)
        out["ticket"] = {"booking_id": b["id"], "no": b["no"], "token_no": tok, "patient": b["details"]["patient_name"], "doctor": p["name"],
                         "date": date, "amount": b["amount"], "payment": b["payment_status"], "method": pm, "emergency": emergency, "fast_track": ft}
        await _log_op(p, date, "emergency" if emergency else "walk_in", ctx, b["id"], reason=body.reason)
        return out
    else:
        raise HTTPException(400, "Unknown action")
    await _log_op(p, date, body.action, ctx, body.booking_id, status=body.status, reason=body.reason, to=body.to_partner_id)
    return await partner_queue(date, ctx)


@partner_router.get("/queue/doctors")
async def queue_doctors(ctx: dict = Depends(get_current_partner)):
    rows = await db.service_partners.find({"tenant_id": ctx["partner"]["tenant_id"], "subcategory": "doctor", "is_active": True, "id": {"$ne": ctx["partner"]["id"]}},
                                          {"_id": 0, "id": 1, "name": 1, "city": 1}).limit(200).to_list(200)
    return {"doctors": rows}


@public_router.get("/{slug}")
async def public_tv(slug: str):
    p = await db.service_partners.find_one({"$or": [{"op_tv_slug": slug}, {"id": slug}], "subcategory": "doctor", "is_active": True},
                                           {"_id": 0, "id": 1, "name": 1, "tenant_id": 1, "op_tv_off": 1})
    if not p or p.get("op_tv_off") or not (await care_settings(p["tenant_id"]))["tv_enabled"]:
        raise HTTPException(404, "Display not available")
    prof = await db.doctor_profiles.find_one({"partner_id": p["id"]}, {"_id": 0, "photo_url": 1, "specialty": 1}) or {}
    rows, st = await _queue(p["id"], _today())
    nxt = [r["details"].get("token_no") for r in rows if r["details"].get("op_status") in (None, "booked", "checked_in")
           and (r["details"].get("token_no") or 0) > (st.get("now_serving") or 0)][:5]
    return {"doctor": p["name"], "specialty": prof.get("specialty"), "photo_url": prof.get("photo_url"),
            "now_serving": st.get("now_serving") or 0, "status": st.get("status"), "called_at": st.get("called_at"), "next": nxt}


# ───────────────────────── Teleconsult call: signalling + chat (polling)
class Signal(BaseModel):
    kind: str                       # offer | answer | ice | end | mode
    data: dict = Field(default_factory=dict)


class ChatIn(BaseModel):
    text: Optional[str] = Field(None, max_length=1000)
    file_path: Optional[str] = None
    file_type: Optional[str] = None


async def doctor_only(ctx: dict = Depends(get_current_partner)) -> dict:
    if (ctx["user"].get("role") or "") == "op_desk":
        raise HTTPException(403, "OP desk staff can't open consultations or prescriptions")
    return ctx


async def _call_booking(bid: str, *, cust=None, partner=None) -> dict:
    q = {"id": bid, "type": "doctor"}
    q.update({"customer_id": cust["id"]} if cust else {"partner_id": partner["id"]})
    b = await db.health_bookings.find_one(q, {"_id": 0})
    if not b:
        raise HTTPException(404, "Consultation not found")
    return b


async def _signal(bid: str, role: str, body: Signal):
    if body.kind not in ("offer", "answer", "ice", "end", "mode", "hello"):
        raise HTTPException(400, "Unknown signal")
    await db.care_signals.insert_one({"booking_id": bid, "from": role, "kind": body.kind, "data": body.data, "at": now_iso(),
                                      "seq": datetime.now(timezone.utc).timestamp()})
    if body.kind == "offer":
        await db.health_bookings.update_one({"id": bid}, {"$set": {"details.call_started_at": now_iso(), "status": "in_progress"}})
    if body.kind == "end":
        await db.health_bookings.update_one({"id": bid}, {"$set": {"details.call_ended_at": now_iso()}})
    return {"ok": True}


async def _poll(bid: str, role: str, since: float):
    rows = await db.care_signals.find({"booking_id": bid, "from": {"$ne": role}, "seq": {"$gt": since}}, {"_id": 0}).sort("seq", 1).to_list(200)
    msgs = await db.care_chat.find({"booking_id": bid, "seq": {"$gt": since}}, {"_id": 0}).sort("seq", 1).to_list(200)
    return {"signals": rows, "chat": msgs, "now": datetime.now(timezone.utc).timestamp()}


async def _chat(b: dict, role: str, who: str, body: ChatIn):
    s = await care_settings(b["tenant_id"])
    ended = b["details"].get("completed_at") or b["details"].get("call_ended_at")
    if ended and datetime.fromisoformat(ended) + timedelta(days=int(s["followup_days"])) < datetime.now(timezone.utc):
        raise HTTPException(403, "The free follow-up chat window has ended — please book a follow-up")
    if not (body.text or body.file_path):
        raise HTTPException(400, "Type a message or attach a file")
    doc = {"id": new_id(), "booking_id": b["id"], "from": role, "name": who, "text": (body.text or "").strip() or None,
           "file_path": body.file_path, "file_type": body.file_type, "at": now_iso(), "seq": datetime.now(timezone.utc).timestamp()}
    await db.care_chat.insert_one(doc)
    doc.pop("_id", None)
    return doc


@cust_router.post("/calls/{bid}/signal")
async def cust_signal(bid: str, body: Signal, cust: dict = Depends(get_current_customer)):
    await _call_booking(bid, cust=cust)
    return await _signal(bid, "patient", body)


@cust_router.get("/calls/{bid}")
async def cust_call(bid: str, since: float = 0, cust: dict = Depends(get_current_customer)):
    b = await _call_booking(bid, cust=cust)
    out = await _poll(bid, "patient", since)
    out["booking"] = {"id": b["id"], "no": b["no"], "doctor": b.get("partner_name"), "status": b["status"], "mode": b["details"].get("mode"),
                      "slot_date": b["details"].get("slot_date"), "slot_time": b["details"].get("slot_time"),
                      "instant": b["details"].get("instant", False), "erx_id": b["details"].get("erx_id"), "meet_link": b["details"].get("meet_link"),
                      "call_started_at": b["details"].get("call_started_at"), "payment_status": b.get("payment_status")}
    return out


@cust_router.post("/calls/{bid}/chat")
async def cust_chat(bid: str, body: ChatIn, cust: dict = Depends(get_current_customer)):
    return await _chat(await _call_booking(bid, cust=cust), "patient", cust.get("name") or "Patient", body)


@partner_router.post("/calls/{bid}/signal")
async def doc_signal(bid: str, body: Signal, ctx: dict = Depends(doctor_only)):
    await _call_booking(bid, partner=ctx["partner"])
    return await _signal(bid, "doctor", body)


@partner_router.get("/calls/{bid}")
async def doc_call(bid: str, since: float = 0, ctx: dict = Depends(doctor_only)):
    b = await _call_booking(bid, partner=ctx["partner"])
    out = await _poll(bid, "doctor", since)
    hp = await db.customer_health_profiles.find_one({"customer_id": b.get("customer_id")}, {"_id": 0}) or {}
    past = await db.e_prescriptions.find({"customer_id": b.get("customer_id"), "customer_id_present": {"$ne": False}},
                                         {"_id": 0, "id": 1, "rx_no": 1, "created_at": 1, "diagnosis": 1, "doctor_name": 1}).sort("created_at", -1).to_list(5) if b.get("customer_id") else []
    out["booking"] = {**{k: b.get(k) for k in ("id", "no", "status", "customer_phone", "amount", "payment_status")}, "details": b["details"]}
    out["summary"] = {"allergies": hp.get("allergies"), "conditions": hp.get("conditions") or hp.get("chronic_conditions"),
                      "medications": hp.get("current_medications") or hp.get("medications"), "blood_group": hp.get("blood_group"), "past_rx": past}
    return out


@partner_router.post("/calls/{bid}/chat")
async def doc_chat(bid: str, body: ChatIn, ctx: dict = Depends(doctor_only)):
    return await _chat(await _call_booking(bid, partner=ctx["partner"]), "doctor", ctx["partner"]["name"], body)


async def _upload(b: dict, role: str, who: str, file: UploadFile):
    ctype = file.content_type or ""
    if not (ctype.startswith("image/") or ctype == "application/pdf"):
        raise HTTPException(400, "Only images or PDF files can be shared")
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(400, "File is larger than 10 MB")
    ext = (file.filename or "f").rsplit(".", 1)[-1][:5] if "." in (file.filename or "") else "bin"
    path = f"{APP_NAME}/care/{b['tenant_id']}/{b['id']}/{new_id()}.{ext}"
    await asyncio.to_thread(put_object, path, data, ctype)
    return await _chat(b, role, who, ChatIn(text=file.filename, file_path=path, file_type=ctype))


async def _download(b: dict, msg_id: str):
    m = await db.care_chat.find_one({"id": msg_id, "booking_id": b["id"]}, {"_id": 0})
    if not m or not m.get("file_path"):
        raise HTTPException(404, "File not found")
    data, ctype = await asyncio.to_thread(get_object, m["file_path"])
    return Response(content=data, media_type=m.get("file_type") or ctype)


@cust_router.post("/calls/{bid}/file")
async def cust_file(bid: str, file: UploadFile = File(...), cust: dict = Depends(get_current_customer)):
    return await _upload(await _call_booking(bid, cust=cust), "patient", cust.get("name") or "Patient", file)


@cust_router.get("/calls/{bid}/file/{mid}")
async def cust_file_get(bid: str, mid: str, cust: dict = Depends(get_current_customer)):
    return await _download(await _call_booking(bid, cust=cust), mid)


@partner_router.post("/calls/{bid}/file")
async def doc_file(bid: str, file: UploadFile = File(...), ctx: dict = Depends(doctor_only)):
    return await _upload(await _call_booking(bid, partner=ctx["partner"]), "doctor", ctx["partner"]["name"], file)


@partner_router.get("/calls/{bid}/file/{mid}")
async def doc_file_get(bid: str, mid: str, ctx: dict = Depends(doctor_only)):
    return await _download(await _call_booking(bid, partner=ctx["partner"]), mid)


# ───────────────────────── Consult now (instant pool)
class InstantIn(BaseModel):
    specialty: str
    symptoms: str = Field(..., min_length=3, max_length=600)
    patient_name: Optional[str] = None
    patient_age: Optional[int] = None
    loved_one_id: Optional[str] = None


@cust_router.get("/instant/meta")
async def instant_meta(cust: dict = Depends(get_current_customer)):
    s = await care_settings(cust["tenant_id"])
    fresh = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
    online = await db.doctor_profiles.find({"partner_id": {"$in": await _tenant_doctors(cust["tenant_id"])}, "instant_online": True, "instant_seen_at": {"$gte": fresh}}, {"_id": 0, "specialty": 1, "fee_instant": 1, "fee_teleconsult": 1}).to_list(500)
    by = {sp: [o for o in online if (o.get("specialty") or "").lower() == sp.lower()] for sp in s["instant_specialties"]}
    band = s.get("fee_bands", {})
    return {"enabled": s["instant_enabled"] and s["tele_enabled"], "wait_min": s["instant_wait_min"], "online_total": len(online),
            "specialties": [{"name": sp, "online": len(v), "fee": float((band.get(sp) or {}).get("instant") or (min([x.get("fee_instant") or x.get("fee_teleconsult") or 299 for x in v]) if v else 299))}
                            for sp, v in by.items()]}


@cust_router.post("/instant")
async def instant_create(body: InstantIn, cust: dict = Depends(get_current_customer)):
    meta = await instant_meta(cust)
    if not meta["enabled"]:
        raise HTTPException(403, "Consult now is switched off")
    sp = next((x for x in meta["specialties"] if x["name"] == body.specialty), None)
    if not sp:
        raise HTTPException(400, "Pick a specialty from the list")
    from health_booking_routes import _next_booking_no
    b = {"id": new_id(), "no": await _next_booking_no(cust["tenant_id"], "DOC"), "tenant_id": cust["tenant_id"], "partner_id": None,
         "partner_name": "Finding a doctor…", "customer_id": cust["id"], "customer_phone": cust.get("phone"), "type": "doctor",
         "status": "searching", "amount": sp["fee"], "currency": "INR", "payment_status": "pending",
         "details": {"mode": "teleconsult", "instant": True, "specialty": body.specialty, "reason": body.symptoms,
                     "patient_name": body.patient_name or cust.get("name"), "patient_age": body.patient_age, "loved_one_id": body.loved_one_id},
         "timeline": [{"status": "searching", "at": now_iso()}], "created_at": now_iso(), "updated_at": now_iso()}
    await db.health_bookings.insert_one(b)
    b.pop("_id", None)
    return b


async def _refund_instant(b: dict, why: str):
    r = await db.health_bookings.find_one_and_update({"id": b["id"], "status": "searching"},
                                                     {"$set": {"status": "cancelled", "partner_name": None, "details.cancel_reason": why, "updated_at": now_iso()}})
    if not r or r.get("payment_status") != "paid":
        return
    from customer_wallet_routes import _credit
    amt = int(round(float(r.get("amount") or 0)))
    if amt > 0:
        await _credit({"tenant_id": r["tenant_id"], "customer_id": r["customer_id"]}, amt, "health_booking_refund",
                      {"booking_id": r["id"], "notes": f"Auto refund: {why}"})
        await db.health_bookings.update_one({"id": r["id"]}, {"$set": {"payment_status": "refunded", "refund": {"amount": amt, "to": "wallet", "reason": why, "at": now_iso()}}})
        await notify_customer(tenant_id=r["tenant_id"], customer_id=r["customer_id"], event="consult_refunded", dedupe_key=f"crf:{r['id']}",
                              link="/me/wallet", ref_type="health_booking", ref_id=r["id"], ref_no=r["no"], amount=amt)


async def _tenant_doctors(tid: str) -> list:
    return [x["id"] async for x in db.service_partners.find({"tenant_id": tid, "subcategory": "doctor", "is_active": True}, {"_id": 0, "id": 1})]


def _paid_at(b: dict) -> str:
    return b.get("paid_at") or next((t["at"] for t in b.get("timeline", []) if t.get("status") == "paid"), None) or b["created_at"]


@cust_router.get("/instant/{bid}")
async def instant_status(bid: str, cust: dict = Depends(get_current_customer)):
    b = await db.health_bookings.find_one({"id": bid, "customer_id": cust["id"]}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Consult not found")
    s = await care_settings(cust["tenant_id"])
    if b["status"] == "searching" and b.get("payment_status") == "paid":
        left = int(s["instant_wait_min"]) * 60 - (datetime.now(timezone.utc) - datetime.fromisoformat(_paid_at(b))).total_seconds()
        if left <= 0:
            await _refund_instant(b, "No doctor accepted in time")
            b = await db.health_bookings.find_one({"id": bid}, {"_id": 0})
        b["seconds_left"] = max(0, int(left))
    return b


@cust_router.post("/instant/{bid}/cancel")
async def instant_cancel(bid: str, cust: dict = Depends(get_current_customer)):
    b = await db.health_bookings.find_one({"id": bid, "customer_id": cust["id"], "status": "searching"}, {"_id": 0})
    if not b:
        raise HTTPException(400, "This consult can no longer be cancelled")
    await _refund_instant(b, "Cancelled by patient while searching")
    return {"ok": True}


class OnlineIn(BaseModel):
    online: bool


@partner_router.post("/online")
async def doc_online(body: OnlineIn, ctx: dict = Depends(doctor_only)):
    p = await _doctor(ctx)
    prof = await db.doctor_profiles.find_one({"partner_id": p["id"]}, {"_id": 0})
    if body.online and (not prof or not prof.get("registration_no")):
        raise HTTPException(400, "Add your registration number in your profile before going online")
    if body.online and not p.get("is_verified", True):
        raise HTTPException(403, "Your doctor account is waiting for verification")
    await db.doctor_profiles.update_one({"partner_id": p["id"]}, {"$set": {"instant_online": body.online, "instant_seen_at": now_iso()}})
    return {"online": body.online}


@partner_router.get("/instant/incoming")
async def doc_incoming(ctx: dict = Depends(doctor_only)):
    p = await _doctor(ctx)
    prof = await db.doctor_profiles.find_one({"partner_id": p["id"]}, {"_id": 0}) or {}
    await db.doctor_profiles.update_one({"partner_id": p["id"]}, {"$set": {"instant_seen_at": now_iso()}})
    if not prof.get("instant_online"):
        return {"online": False, "incoming": []}
    s = await care_settings(p["tenant_id"])
    rows = await db.health_bookings.find({"tenant_id": p["tenant_id"], "status": "searching", "payment_status": "paid",
                                          "details.specialty": {"$regex": f"^{re.escape(prof.get('specialty') or '')}$", "$options": "i"},
                                          "details.passed_by": {"$ne": p["id"]}}, {"_id": 0}).to_list(20)
    live = []
    for b in rows:
        if (datetime.now(timezone.utc) - datetime.fromisoformat(_paid_at(b))).total_seconds() > int(s["instant_wait_min"]) * 60:
            await _refund_instant(b, "No doctor accepted in time")
        else:
            live.append({"id": b["id"], "no": b["no"], "specialty": b["details"]["specialty"], "reason": b["details"].get("reason"),
                         "patient": b["details"].get("patient_name"), "age": b["details"].get("patient_age"), "fee": b.get("amount")})
    return {"online": True, "incoming": live}


@partner_router.post("/instant/{bid}/{act}")
async def doc_instant_act(bid: str, act: str, ctx: dict = Depends(doctor_only)):
    p = await _doctor(ctx)
    if act == "pass":
        await db.health_bookings.update_one({"id": bid}, {"$addToSet": {"details.passed_by": p["id"]}})
        return {"ok": True}
    if act != "accept":
        raise HTTPException(400, "Unknown action")
    prof = await db.doctor_profiles.find_one({"partner_id": p["id"]}, {"_id": 0, "instant_online": 1, "specialty": 1}) or {}
    if not prof.get("instant_online"):
        raise HTTPException(400, "Go online to accept instant consults")
    r = await db.health_bookings.find_one_and_update(
        {"id": bid, "tenant_id": p["tenant_id"], "status": "searching", "payment_status": "paid",
         "details.specialty": {"$regex": f"^{re.escape(prof.get('specialty') or '')}$", "$options": "i"}},
        {"$set": {"status": "confirmed", "partner_id": p["id"], "partner_name": p["name"], "details.accepted_at": now_iso(), "updated_at": now_iso()},
         "$push": {"timeline": {"status": "confirmed", "at": now_iso(), "note": f"Accepted by {p['name']}"}}}, return_document=True)
    if not r:
        raise HTTPException(409, "This consult is no longer available to you")
    await notify_customer(tenant_id=p["tenant_id"], customer_id=r["customer_id"], event="consult_accepted", dedupe_key=f"cacc:{bid}",
                          link=f"/me/care/call/{bid}", ref_type="health_booking", ref_id=bid, ref_no=p["name"])
    return {"ok": True, "booking_id": bid}


@partner_router.get("/today")
async def doc_today(ctx: dict = Depends(doctor_only)):
    p = await _doctor(ctx)
    rows = await db.health_bookings.find({"partner_id": p["id"], "type": "doctor", "details.direct_rx": {"$ne": True}, "status": {"$nin": ["cancelled"]},
                                          "$or": [{"details.slot_date": _today()}, {"details.instant": True, "status": {"$in": ["confirmed", "in_progress"]}}]},
                                         {"_id": 0}).to_list(300)
    prof = await db.doctor_profiles.find_one({"partner_id": p["id"]}, {"_id": 0, "instant_online": 1, "specialty": 1, "registration_no": 1}) or {}
    return {"profile": prof, "bookings": sorted(rows, key=lambda b: (b["details"].get("slot_time") or "00:00"))}


# ───────────────────────── E-prescription
class Med(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    strength: Optional[str] = Field(None, max_length=40)
    dose: Optional[str] = Field(None, max_length=20)          # 1-0-1
    food: Optional[str] = Field(None, max_length=20)          # before | after
    days: Optional[int] = Field(None, ge=0, le=365)
    qty: Optional[int] = Field(None, ge=0, le=1000)
    category: Optional[str] = None
    product_id: Optional[str] = None
    route: Optional[str] = Field(None, max_length=20)
    generic: Optional[str] = Field(None, max_length=160)
    medicine_id: Optional[str] = None


class ERxIn(BaseModel):
    complaints: Optional[str] = Field(None, max_length=1000)
    findings: Optional[str] = Field(None, max_length=1000)
    diagnosis: Optional[str] = Field(None, max_length=500)
    medicines: List[Med] = Field(default_factory=list, max_length=30)
    tests: List[str] = Field(default_factory=list, max_length=30)
    advice: Optional[str] = Field(None, max_length=1000)
    followup_date: Optional[str] = None
    symptoms: List[str] = Field(default_factory=list, max_length=20)
    allergies: List[str] = Field(default_factory=list, max_length=20)
    history: Optional[str] = Field(None, max_length=1000)
    lifestyle: Optional[str] = Field(None, max_length=1000)
    diet: Optional[str] = Field(None, max_length=1000)
    precautions: Optional[str] = Field(None, max_length=1000)
    request_pharmacy: bool = True
    request_lab: bool = True


@partner_router.get("/medicines")
async def doc_med_search(q: str = "", ctx: dict = Depends(doctor_only)):
    import re
    rows = await db.partner_products.find({"tenant_id": ctx["partner"]["tenant_id"], "subcategory": "pharmacy", "is_active": True,
                                           "name": {"$regex": re.escape(q.strip()), "$options": "i"}},
                                          {"_id": 0, "id": 1, "name": 1, "pack_info": 1, "product_category": 1}).limit(15).to_list(15)
    seen, out = set(), []
    for r in rows:
        if r["name"].lower() not in seen:
            seen.add(r["name"].lower()); out.append(r)
    return {"medicines": out}


@partner_router.post("/consults/{bid}/prescription")
async def doc_erx(bid: str, body: ERxIn, ctx: dict = Depends(doctor_only)):
    p = await _doctor(ctx)
    b = await _call_booking(bid, partner=p)
    if not body.medicines and not body.tests and not body.advice:
        raise HTTPException(400, "Add at least one medicine, test or advice")
    if b["details"].get("erx_id"):
        raise HTTPException(409, "A prescription is already signed for this consultation")
    if body.followup_date:
        try:
            if date.fromisoformat(body.followup_date) < datetime.now(timezone(timedelta(hours=5, minutes=30))).date():
                raise HTTPException(400, "Follow-up date can't be in the past")
        except ValueError:
            raise HTTPException(400, "Follow-up date must be YYYY-MM-DD")
    if not b.get("customer_id") and b.get("customer_phone"):
        from care4_routes import create_patient_profile
        d10 = re.sub(r"\D", "", b["customer_phone"])[-10:]
        if len(d10) == 10:
            c = await db.customers.find_one({"tenant_id": p["tenant_id"], "phone": {"$regex": f"{d10}$"}}, {"_id": 0, "id": 1}) or await create_patient_profile(p, d10, b["details"].get("patient_name") or "Patient")
            b["customer_id"] = c["id"]
            await db.health_bookings.update_one({"id": bid}, {"$set": {"customer_id": c["id"]}})
    s = await care_settings(p["tenant_id"])
    tele = b["details"].get("mode") == "teleconsult"
    if tele:
        blocked = {c.lower() for c in s["blocked_tele_categories"]}
        bad = [m.name for m in body.medicines if (m.category or "").lower() in blocked]
        if bad:
            raise HTTPException(400, f"These can't be prescribed in a teleconsultation: {', '.join(bad)}")
    prof = await db.doctor_profiles.find_one({"partner_id": p["id"]}, {"_id": 0}) or {}
    seq = await db.counters.find_one_and_update({"_id": f"erx:{p['tenant_id']}"}, {"$inc": {"n": 1}}, upsert=True, return_document=True)
    doc = {"id": new_id(), "rx_no": f"ERX-{seq['n']:05d}", "tenant_id": p["tenant_id"], "booking_id": bid, "booking_no": b["no"],
           "customer_id": b.get("customer_id"), "patient_name": b["details"].get("patient_name"), "patient_age": b["details"].get("patient_age"),
           "loved_one_id": b["details"].get("loved_one_id"), "doctor_id": p["id"], "doctor_name": p["name"],
           "doctor_qualifications": prof.get("qualifications"), "registration_no": prof.get("registration_no"), "specialty": prof.get("specialty"),
           "clinic": {"name": prof.get("clinic_name") or p["name"], "address": prof.get("clinic_address") or p.get("address"), "phone": p.get("phone")},
           "teleconsult": tele, "vitals": b["details"].get("vitals"), "notes": b["details"].get("clinical_notes"), **body.model_dump(), "medicines": [m.model_dump() for m in body.medicines], "created_at": now_iso(),
           "status": "final", "audit": (b["details"].get("rx_versions") or []) + [{"version": "final", "at": now_iso(), "by": p["name"], "action": "Finalised & digitally signed"}]}
    await db.e_prescriptions.insert_one(doc)
    doc.pop("_id", None)
    from whatsapp_core import on_rx_final
    on_rx_final(doc["id"])
    await db.health_bookings.update_one({"id": bid}, {"$set": {"status": "completed", "details.erx_id": doc["id"], "details.completed_at": now_iso(),
                                                              "details.op_status": "done", "updated_at": now_iso()}})
    if b.get("customer_id"):
        # Mirror into the customer's prescriptions so pharmacy ordering / quotes reuse one flow.
        await db.prescriptions.insert_one({
            "id": new_id(), "rx_no": doc["rx_no"], "tenant_id": p["tenant_id"], "customer_id": b["customer_id"], "customer_name": doc["patient_name"],
            "customer_phone": b.get("customer_phone"), "files": [], "erx_id": doc["id"], "patient_name": doc["patient_name"] or "Patient",
            "patient_age": doc["patient_age"], "loved_one_id": doc["loved_one_id"], "doctor_name": p["name"], "notes": body.diagnosis,
            "mode": "upload_only", "partner_id": None, "partner_name": None, "status": "draft", "order_id": None, "order_no": None,
            "items": [{"name": m.name if not m.strength or m.strength.split()[0].lower() in m.name.lower() else f"{m.name} {m.strength}", "qty": m.qty or 1, "days": m.days, "dose": m.dose} for m in body.medicines],
            "tests": body.tests, "reply_note": None, "quote_amount": None, "history": [{"status": "draft", "at": now_iso(), "by": "doctor"}],
            "created_at": now_iso(), "updated_at": now_iso()})
        if body.followup_date:
            from care4_routes import create_followup
            await create_followup(p, customer_id=b["customer_id"], patient_name=doc["patient_name"] or "Patient", reason=body.diagnosis or "Follow-up",
                                  due=body.followup_date, booking_id=bid, erx_id=doc["id"], phone=b.get("customer_phone"))
        await notify_customer(tenant_id=p["tenant_id"], customer_id=b["customer_id"], event="erx_ready", dedupe_key=f"erx:{doc['id']}",
                              link=f"/me/care/rx/{doc['id']}", ref_type="health_booking", ref_id=bid, ref_no=doc["rx_no"])
    return doc


@cust_router.get("/rx/{eid}")
async def cust_erx(eid: str, cust: dict = Depends(get_current_customer)):
    d = await db.e_prescriptions.find_one({"id": eid, "customer_id": cust["id"]}, {"_id": 0})
    if not d:
        raise HTTPException(404, "Prescription not found")
    rx = await db.prescriptions.find_one({"erx_id": eid}, {"_id": 0, "id": 1, "status": 1})
    d["prescription_id"] = rx and rx["id"]
    d["reorders"] = await db.prescriptions.count_documents({"reorder_of": eid})
    d["rx_status"] = rx and rx["status"]
    return d


@cust_router.get("/consults")
async def cust_consults(cust: dict = Depends(get_current_customer)):
    rows = await db.health_bookings.find({"customer_id": cust["id"], "type": "doctor"}, {"_id": 0, "timeline": 0}).sort("created_at", -1).to_list(100)
    return {"consults": rows}


# ───────────────────────── Prescription → nearby pharmacy → quote → accept & pay
class SendIn(BaseModel):
    partner_id: str
    fulfilment: str = "delivery"      # delivery | pickup
    address: Optional[str] = Field(None, max_length=300)


@cust_router.post("/prescriptions/{rid}/send")
async def rx_send(rid: str, body: SendIn, cust: dict = Depends(get_current_customer)):
    if body.fulfilment not in ("delivery", "pickup"):
        raise HTTPException(400, "Choose pickup or delivery")
    if body.fulfilment == "delivery" and not (body.address or "").strip():
        raise HTTPException(400, "Add the delivery address")
    p = await db.service_partners.find_one({"id": body.partner_id, "tenant_id": cust["tenant_id"], "is_active": True, "subcategory": "pharmacy"},
                                           {"_id": 0, "id": 1, "name": 1})
    if not p:
        raise HTTPException(404, "Pharmacy not found")
    cur = await db.prescriptions.find_one({"id": rid, "customer_id": cust["id"]}, {"_id": 0, "status": 1, "partner_id": 1})
    keep = bool(cur and cur["status"] == "quoted" and not cur.get("partner_id"))  # Health Ops quote: just pick where to collect
    r = await db.prescriptions.update_one({"id": rid, "customer_id": cust["id"], "$or": [{"status": {"$in": ["draft", "submitted", "rejected"]}},
                                                                                        {"status": "quoted", "partner_id": None}]},
                                          {"$set": {"partner_id": p["id"], "partner_name": p["name"], "fulfilment": body.fulfilment,
                                                    "delivery_address": body.address, "status": "quoted" if keep else "submitted", "updated_at": now_iso()},
                                           "$push": {"history": {"status": "submitted", "at": now_iso(), "by": "customer", "note": f"Sent to {p['name']}"}}})
    if not r.matched_count:
        raise HTTPException(400, "This prescription is already with a pharmacy")
    return {"ok": True}


def _ensure_quote(rx: dict) -> dict:
    # Health Ops may quote just an amount from the Prescriptions tab — show it as one line.
    if rx and rx.get("status") == "quoted" and not rx.get("quote") and rx.get("quote_amount"):
        amt = float(rx["quote_amount"])
        rx["quote"] = {"items": [{"name": "Medicines as per prescription", "qty": 1, "unit_price": amt, "state": "ok"}],
                       "delivery_fee": 0, "note": rx.get("reply_note"), "total": amt, "by": "Health Ops"}
    return rx


@cust_router.get("/prescriptions/{rid}")
async def cust_rx_get(rid: str, cust: dict = Depends(get_current_customer)):
    rx = await db.prescriptions.find_one({"id": rid, "customer_id": cust["id"]}, {"_id": 0})
    if not rx:
        raise HTTPException(404, "Prescription not found")
    return _ensure_quote(rx)


@cust_router.post("/rx/{eid}/reorder")
async def erx_reorder(eid: str, cust: dict = Depends(get_current_customer)):
    src = await db.prescriptions.find_one({"erx_id": eid, "customer_id": cust["id"], "reorder_of": None}, {"_id": 0})
    if not src:
        raise HTTPException(404, "Prescription not found")
    seq = await db.counters.find_one_and_update({"_id": f"rxre:{src['tenant_id']}"}, {"$inc": {"n": 1}}, upsert=True, return_document=True)
    st = "submitted" if src.get("partner_id") else "draft"
    doc = {**src, "id": new_id(), "rx_no": f"{src['rx_no']}-R{seq['n']}", "reorder_of": eid, "erx_id": None, "status": st, "quote": None,
           "quote_amount": None, "reply_note": None, "order_id": None, "order_no": None, "history": [{"status": st, "at": now_iso(), "by": "customer", "note": "Refill reorder"}],
           "created_at": now_iso(), "updated_at": now_iso()}
    await db.prescriptions.insert_one(doc)
    return {"id": doc["id"], "status": st}


@cust_router.get("/pharmacies")
async def nearby_pharmacies(lat: Optional[float] = None, lng: Optional[float] = None, q: str = "", cust: dict = Depends(get_current_customer)):
    import math, re
    qd = {"tenant_id": cust["tenant_id"], "is_active": True, "subcategory": "pharmacy"}
    if q.strip():
        qd["name"] = {"$regex": re.escape(q.strip()), "$options": "i"}
    out = []
    for p in await db.service_partners.find(qd, {"_id": 0, "id": 1, "name": 1, "address": 1, "lat": 1, "lng": 1, "rating_avg": 1, "service_mode": 1}).to_list(200):
        km = None
        if lat is not None and p.get("lat") is not None:
            dl, dg = math.radians(p["lat"] - lat), math.radians(p["lng"] - lng)
            h = math.sin(dl / 2) ** 2 + math.cos(math.radians(lat)) * math.cos(math.radians(p["lat"])) * math.sin(dg / 2) ** 2
            km = round(6371 * 2 * math.asin(math.sqrt(h)), 1)
        out.append({**p, "distance_km": km})
    out.sort(key=lambda x: x["distance_km"] if x["distance_km"] is not None else 9999)
    return {"pharmacies": out[:30]}


class QuoteLine(BaseModel):
    name: str = Field(..., min_length=1, max_length=140)
    medicine_id: Optional[str] = None
    qty: int = Field(1, ge=0, le=1000)
    unit_price: float = Field(0, ge=0)
    state: str = "ok"                   # ok | substituted | unavailable
    original: Optional[str] = None


class QuoteIn(BaseModel):
    items: List[QuoteLine] = Field(..., min_length=1, max_length=40)
    delivery_fee: float = Field(0, ge=0)
    note: Optional[str] = Field(None, max_length=500)


def _quote_total(body: QuoteIn) -> float:
    return round(sum(i.qty * i.unit_price for i in body.items if i.state != "unavailable") + body.delivery_fee, 2)


async def _save_quote(rx: dict, body: QuoteIn, by: str):
    if rx.get("fulfilment") == "pickup":
        body.delivery_fee = 0
    total = _quote_total(body)
    await db.prescriptions.update_one({"id": rx["id"]}, {"$set": {"quote": {**body.model_dump(), "total": total, "by": by, "at": now_iso()},
                                                                 "quote_amount": total, "reply_note": body.note, "status": "quoted", "updated_at": now_iso()},
                                                        "$push": {"history": {"status": "quoted", "at": now_iso(), "by": by}}})
    await notify_customer(tenant_id=rx["tenant_id"], customer_id=rx["customer_id"], event="rx_quoted", dedupe_key=f"rxq:{rx['id']}:{total}",
                          link=f"/me/care/prescription/{rx['id']}", ref_type="prescription", ref_id=rx["id"], ref_no=rx["rx_no"], amount=total)
    return {"ok": True, "total": total}


@partner_router.get("/prescriptions")
async def partner_rx_list(ctx: dict = Depends(doctor_only)):
    rows = await db.prescriptions.find({"partner_id": ctx["partner"]["id"], "status": {"$nin": ["draft"]}}, {"_id": 0, "history": 0}).sort("created_at", -1).to_list(200)
    return {"prescriptions": rows}


@partner_router.post("/prescriptions/{rid}/quote")
async def partner_rx_quote(rid: str, body: QuoteIn, ctx: dict = Depends(doctor_only)):
    rx = await db.prescriptions.find_one({"id": rid, "partner_id": ctx["partner"]["id"], "status": {"$in": ["submitted", "reviewing", "quoted"]}}, {"_id": 0})
    if not rx:
        raise HTTPException(404, "Prescription not found or already ordered")
    return await _save_quote(rx, body, ctx["partner"]["name"])


@admin_router.post("/prescriptions/{rid}/quote")
async def admin_rx_quote(rid: str, body: QuoteIn, user: dict = Depends(OPS)):
    rx = await db.prescriptions.find_one({"id": rid, "tenant_id": user["tenant_id"], "status": {"$in": ["submitted", "reviewing", "quoted"]}}, {"_id": 0})
    if not rx:
        raise HTTPException(404, "Prescription not found or already ordered")
    return await _save_quote(rx, body, user.get("name") or "Health Ops")


class AcceptIn(BaseModel):
    payment_method: str = "online"     # online | cod (pay at store / on delivery)


@cust_router.post("/prescriptions/{rid}/accept")
async def rx_accept(rid: str, body: AcceptIn, cust: dict = Depends(get_current_customer)):
    rx = _ensure_quote(await db.prescriptions.find_one({"id": rid, "customer_id": cust["id"], "status": "quoted"}, {"_id": 0}))
    if not rx or not rx.get("quote"):
        raise HTTPException(400, "There is no price to accept yet")
    pid = rx.get("partner_id")
    partner = pid and await db.service_partners.find_one({"id": pid}, {"_id": 0})
    if not partner:
        raise HTTPException(400, "Choose a pharmacy for this prescription first")
    from commerce_routes import _next_order_no
    q = rx["quote"]
    items = [{"product_id": None, "medicine_id": i.get("medicine_id"), "name": i["name"], "type": "sale", "qty": i["qty"], "unit_price": i["unit_price"],
              "line_total": round(i["qty"] * i["unit_price"], 2), "quote_state": i["state"], "original": i.get("original")}
             for i in q["items"] if i["state"] != "unavailable" and i["qty"] > 0]
    sub = round(sum(i["line_total"] for i in items), 2)
    total = round(sub + float(q.get("delivery_fee") or 0), 2)
    oid, no = new_id(), await _next_order_no(cust["tenant_id"])
    order = {"id": oid, "order_no": no, "tenant_id": cust["tenant_id"], "partner_id": pid, "partner_name": partner["name"],
             "partner_category": partner.get("category"), "partner_subcategory": partner.get("subcategory"), "customer_id": cust["id"],
             "customer_name": cust.get("name") or cust.get("phone"), "customer_phone": cust.get("phone"),
             "delivery_address": rx.get("delivery_address") or ("Pickup at store" if rx.get("fulfilment") == "pickup" else ""),
             "delivery_phone": cust.get("phone"), "customer_notes": q.get("note"), "items": items, "subtotal": sub,
             "delivery_fee": float(q.get("delivery_fee") or 0), "deposit_total": 0.0, "total": total,
             "payment_method": "online" if body.payment_method == "online" else "cod", "payment_status": "pending", "status": "confirmed",
             "fulfilment": rx.get("fulfilment") or "delivery", "money": await money_split(cust["tenant_id"], partner, total, body.payment_method == "online"),
             "events": [{"status": "confirmed", "at": now_iso(), "by": cust["id"], "by_kind": "customer", "note": "Quote accepted"}],
             "has_rental": False, "prescription": {"id": rx["id"], "rx_no": rx["rx_no"], "patient_name": rx["patient_name"],
                                                    "patient_age": rx.get("patient_age"), "doctor_name": rx["doctor_name"], "files": len(rx.get("files") or [])},
             "created_at": now_iso(), "updated_at": now_iso()}
    r = await db.prescriptions.update_one({"id": rid, "status": "quoted"}, {"$set": {"status": "ordered", "order_id": oid, "order_no": no, "updated_at": now_iso()},
                                                                       "$push": {"history": {"status": "ordered", "at": now_iso(), "by": "customer", "note": no}}})
    if not r.modified_count:
        raise HTTPException(409, "This prescription was already ordered")
    await db.partner_orders.insert_one(order)
    order.pop("_id", None)
    await db.customer_alerts.update_many({"customer_id": cust["id"], "event": "rx_quoted", "ref_id": rid, "read_at": None},
                                         {"$set": {"read_at": now_iso(), "popup_shown_at": now_iso()}})
    from mdb_stock import consume_fefo
    for i in items:
        if i.get("medicine_id"):
            await consume_fefo(pid, i["medicine_id"], i["qty"], oid)
    return order


# ───────────────────────── Refill reminders (sweep)
async def refill_sweep():
    today = datetime.now(timezone.utc).date()
    async for e in db.e_prescriptions.find({"customer_id": {"$ne": None}, "medicines.days": {"$gt": 0}}, {"_id": 0}):
        s = await care_settings(e["tenant_id"])
        if not s["refill_enabled"]:
            continue
        start = datetime.fromisoformat(e["created_at"]).date()
        for m in e["medicines"]:
            if not m.get("days") or m["name"].lower() in [x.lower() for x in e.get("refill_stopped", [])]:
                continue
            end = start + timedelta(days=int(m["days"]))
            if end - timedelta(days=int(s["refill_days_before"])) <= today <= end:
                await notify_customer(tenant_id=e["tenant_id"], customer_id=e["customer_id"], event="refill_due",
                                      dedupe_key=f"refill:{e['id']}:{m['name']}", link=f"/me/care/rx/{e['id']}", ref_type="prescription",
                                      ref_id=e["id"], ref_no=f"Your {m['name']} runs out on {end.strftime('%d %b')}.")


@cust_router.post("/rx/{eid}/stop-refill")
async def stop_refill(eid: str, medicine: str, cust: dict = Depends(get_current_customer)):
    r = await db.e_prescriptions.update_one({"id": eid, "customer_id": cust["id"]}, {"$addToSet": {"refill_stopped": medicine}})
    if not r.matched_count:
        raise HTTPException(404, "Prescription not found")
    return {"ok": True}


async def care_loop():
    while True:
        try:
            await refill_sweep()
        except Exception:  # noqa: BLE001
            log.exception("refill sweep failed")
        await asyncio.sleep(1800)


# ───────────────────────── Health Operations
@admin_router.get("/settings")
async def admin_care_settings(user: dict = Depends(OPS)):
    return await care_settings(user["tenant_id"])


@admin_router.put("/settings")
async def admin_care_settings_save(body: dict, user: dict = Depends(require_roles("superadmin", "admin"))):
    clean = {k: body[k] for k in DEFAULTS if k in body}
    try:
        for k in ("instant_wait_min", "followup_days", "call_limit_min", "refill_days_before"):
            if k in clean:
                clean[k] = int(clean[k])
                if not 0 <= clean[k] <= 60:
                    raise HTTPException(400, f"{k} must be between 0 and 60")
        if "gateway_fee_pct" in clean:
            clean["gateway_fee_pct"] = float(clean["gateway_fee_pct"])
            if not 0 <= clean["gateway_fee_pct"] <= 5:
                raise HTTPException(400, "Payment gateway fee must be between 0 and 5%")
        if "gst_rate" in clean:
            clean["gst_rate"] = float(clean["gst_rate"])
            if not 0 <= clean["gst_rate"] <= 28:
                raise HTTPException(400, "GST rate must be between 0 and 28")
        if "commission" in clean:
            cur_c = (await care_settings(user["tenant_id"]))["commission"]
            clean["commission"] = {**cur_c, **{k: float(v) for k, v in dict(clean["commission"]).items() if k in ("pharmacy", "lab", "doctor")}}
            if any(not 0 <= v <= 100 for v in clean["commission"].values()):
                raise HTTPException(400, "Commission must be between 0 and 100")
        for k in ("instant_specialties", "blocked_tele_categories"):
            if k in clean:
                clean[k] = [str(x).strip()[:60] for x in list(clean[k]) if str(x).strip()][:40]
        for k in ("emergency_fee", "emergency_limit"):
            if k in clean:
                clean[k] = max(0, int(float(clean[k])))
        for k in ("op_enabled", "tele_enabled", "instant_enabled", "pay_at_clinic", "refill_enabled", "op_whatsapp", "gst_enabled", "tv_enabled",
                  "walkin_enabled", "emergency_enabled", "emergency_fee_enabled", "clinical_override"):
            if k in clean:
                clean[k] = bool(clean[k])
    except (TypeError, ValueError):
        raise HTTPException(400, "Settings contain an invalid value")
    if "video_provider" in clean and clean["video_provider"] not in ("builtin", "paid"):
        raise HTTPException(400, "video_provider must be builtin or paid")
    cur = await care_settings(user["tenant_id"])
    await db.health_ops_settings.update_one({"tenant_id": user["tenant_id"]}, {"$set": {"care": {**cur, **clean}, "updated_at": now_iso()}}, upsert=True)
    return await care_settings(user["tenant_id"])


@admin_router.get("/board")
async def admin_board(user: dict = Depends(OPS)):
    tid = user["tenant_id"]
    fresh = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
    online = await db.doctor_profiles.find({"partner_id": {"$in": await _tenant_doctors(tid)}, "instant_online": True, "instant_seen_at": {"$gte": fresh}}, {"_id": 0, "partner_id": 1, "specialty": 1}).to_list(300)
    q = {"tenant_id": tid, "type": "doctor"}
    searching = await db.health_bookings.find({**q, "status": "searching", "payment_status": "paid"}, {"_id": 0, "no": 1, "created_at": 1, "details.specialty": 1}).to_list(50)
    return {
        "doctors_online": len(online), "instant_waiting": searching,
        "calls_in_progress": await db.health_bookings.count_documents({**q, "status": "in_progress"}),
        "clinic_sessions": await db.op_queue_state.count_documents({"date": _today(), "status": "in_session"}),
        "no_shows_today": await db.health_bookings.count_documents({**q, "details.slot_date": _today(), "details.op_status": "no_show"}),
        "pending_quotes": await db.prescriptions.count_documents({"tenant_id": tid, "status": {"$in": ["submitted", "reviewing"]}}),
        "erx_total": await db.e_prescriptions.count_documents({"tenant_id": tid}),
        "erx_ordered": await db.prescriptions.count_documents({"tenant_id": tid, "erx_id": {"$exists": True}, "status": {"$in": ["ordered", "fulfilled"]}}),
        "refunds": await db.health_bookings.count_documents({**q, "payment_status": "refunded"}),
    }


async def _paid_txns(match: dict, frm: Optional[str] = None, to: Optional[str] = None):
    """Paid orders + bookings with the same counter/app classifier as partner takings."""
    from care5_routes import _txn_order, _txn_booking
    out = []
    async for o in db.partner_orders.find({**match, "payment_status": "paid", "status": {"$nin": ["cancelled", "rejected"]}},
                                         {"_id": 0, "partner_id": 1, "order_no": 1, "total": 1, "payment_method": 1, "counter_payment": 1, "rzp_method": 1, "paid_at": 1,
                                          "created_at": 1, "updated_at": 1, "partner_subcategory": 1}):
        ch, m, at = _txn_order(o)
        out.append({"partner_id": o["partner_id"], "ref": o["order_no"], "amount": float(o.get("total") or 0), "channel": ch, "method": m, "at": at, "kind": o.get("partner_subcategory")})
    async for bk in db.health_bookings.find({**match, "payment_status": "paid", "status": {"$nin": ["cancelled"]}},
                                           {"_id": 0, "partner_id": 1, "no": 1, "amount": 1, "type": 1, "details.payment_method": 1, "payment": 1, "paid_at": 1, "created_at": 1, "updated_at": 1}):
        ch, m, at = _txn_booking(bk)
        out.append({"partner_id": bk.get("partner_id"), "ref": bk["no"], "amount": float(bk.get("amount") or 0), "channel": ch, "method": m, "at": at, "kind": bk.get("type")})
    return [t for t in out if t["amount"] > 0 and (not frm or t["at"][:10] >= frm) and (not to or t["at"][:10] <= to)]


@admin_router.get("/settlements")
async def admin_settlements(frm: Optional[str] = None, to: Optional[str] = None, user: dict = Depends(OPS)):
    tid = user["tenant_id"]
    agg: dict = {}
    partners = {p["id"]: p for p in await db.service_partners.find({"tenant_id": tid}, {"_id": 0}).to_list(2000)}
    for t in await _paid_txns({"tenant_id": tid}, frm, to):
        p = partners.get(t["partner_id"])
        if not p:
            continue
        online = t["channel"] == "app"
        m = await money_split(tid, p, t["amount"], online)
        a = agg.setdefault(p["id"], {"partner_id": p["id"], "name": p["name"], "kind": p.get("subcategory") or t["kind"], "gross": 0, "commission": 0, "gst": 0, "gateway_fee": 0,
                                     "net": 0, "owed_by_partner": 0, "owed_to_partner": 0, "count": 0})
        a["gross"] += m["gross"]; a["commission"] += m["commission"]; a["gst"] += m["gst"]; a["gateway_fee"] += m["gateway_fee"]; a["net"] += m["partner_net"]; a["count"] += 1
        if online:
            a["owed_to_partner"] += m["partner_net"]
        else:
            a["owed_by_partner"] += m["commission"] + m["gst"]
    settled: dict = {}
    last: dict = {}
    async for x in db.care_payouts.find({"tenant_id": tid}, {"_id": 0}).sort("paid_at", 1):
        settled[x["partner_id"]] = settled.get(x["partner_id"], 0) + float(x.get("amount") or 0)
        last[x["partner_id"]] = x
    rows = []
    for a in agg.values():
        st = round(a["owed_to_partner"] - a["owed_by_partner"], 2)
        done = round(settled.get(a["partner_id"], 0), 2)
        rows.append({**{k: round(v, 2) if isinstance(v, float) else v for k, v in a.items()}, "settlement": st, "settled": done,
                     "balance": round(st - done, 2), "payout": last.get(a["partner_id"])})
    return {"rows": sorted(rows, key=lambda r: -r["gross"])}


class PayoutIn(BaseModel):
    partner_id: str
    frm: Optional[str] = None
    to: Optional[str] = None
    amount: float
    ref: Optional[str] = Field(None, max_length=80)


@admin_router.post("/settlements/paid")
async def admin_mark_paid(body: PayoutIn, user: dict = Depends(require_roles("superadmin", "admin"))):
    if not body.amount:
        raise HTTPException(400, "Nothing to settle")
    doc = {"id": new_id(), "tenant_id": user["tenant_id"], "partner_id": body.partner_id, "amount": round(body.amount, 2),
           "direction": "paid_to_partner" if body.amount > 0 else "collected_from_partner", "ref": body.ref, "paid_at": now_iso(), "by": user.get("name") or user.get("email")}
    await db.care_payouts.insert_one(doc)
    doc.pop("_id", None)
    return doc


@partner_router.get("/settlement")
async def partner_settlement(ctx: dict = Depends(doctor_only)):
    p = ctx["partner"]
    rows = []
    for t in sorted(await _paid_txns({"partner_id": p["id"]}), key=lambda t: t["at"], reverse=True)[:400]:
        rows.append({"ref": t["ref"], "at": t["at"], "method": t["method"], "channel": t["channel"], **await money_split(p["tenant_id"], p, t["amount"], t["channel"] == "app")})
    tot = {k: round(sum(r[k] for r in rows), 2) for k in ("gross", "commission", "gst", "gateway_fee", "partner_net")}
    tot["owed_to_partner"] = round(sum(r["partner_net"] for r in rows if r["channel"] == "app"), 2)
    tot["owed_by_partner"] = round(sum(r["commission"] + r["gst"] for r in rows if r["channel"] == "counter"), 2)
    done = sum(float(x.get("amount") or 0) for x in await db.care_payouts.find({"partner_id": p["id"]}, {"_id": 0, "amount": 1}).to_list(1000))
    tot["settlement"] = round(tot["owed_to_partner"] - tot["owed_by_partner"], 2)
    tot["balance"] = round(tot["settlement"] - done, 2)
    return {"rows": rows, "totals": tot}


class RefundIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=300)


@admin_router.post("/bookings/{bid}/refund")
async def admin_refund(bid: str, body: RefundIn, user: dict = Depends(require_roles("superadmin", "admin", "manager"))):
    r = await db.health_bookings.find_one_and_update(
        {"$or": [{"id": bid}, {"no": bid}], "tenant_id": user["tenant_id"], "type": "doctor", "payment_status": "paid", "details.payment_method": {"$ne": "clinic"}},
        {"$set": {"payment_status": "refunding", "updated_at": now_iso()}})
    if not r:
        raise HTTPException(400, "Only paid online consults can be refunded")
    from customer_wallet_routes import _credit
    amt = int(round(float(r.get("amount") or 0)))
    if r.get("customer_id") and amt > 0:
        await _credit({"tenant_id": r["tenant_id"], "customer_id": r["customer_id"]}, amt, "health_booking_refund",
                      {"booking_id": r["id"], "notes": f"Refund: {body.reason}"})
        await notify_customer(tenant_id=r["tenant_id"], customer_id=r["customer_id"], event="consult_refunded", dedupe_key=f"crf:{r['id']}",
                              link="/me/wallet", ref_type="health_booking", ref_id=r["id"], ref_no=r["no"], amount=amt)
    await db.health_bookings.update_one({"id": r["id"]}, {"$set": {"payment_status": "refunded", "status": "cancelled" if r["status"] != "completed" else r["status"],
                                                             "refund": {"amount": amt, "to": "wallet", "reason": body.reason, "by": user.get("email"), "at": now_iso()}}})
    return {"ok": True, "amount": amt}


@admin_router.get("/reports")
async def admin_reports(user: dict = Depends(OPS)):
    q = {"tenant_id": user["tenant_id"], "type": "doctor"}
    by_type, by_spec, waits = {}, {}, []
    total = no_show = 0
    async for b in db.health_bookings.find(q, {"_id": 0, "details": 1, "status": 1, "created_at": 1, "timeline": 1, "partner_id": 1}):
        d = b.get("details") or {}
        t = "instant" if d.get("instant") else d.get("mode") or "teleconsult"
        by_type[t] = by_type.get(t, 0) + 1
        sp = d.get("specialty") or "—"
        by_spec[sp] = by_spec.get(sp, 0) + 1
        total += 1
        no_show += d.get("op_status") == "no_show" or b["status"] == "no_show"
        acc = d.get("accepted_at")
        if d.get("instant") and acc:
            waits.append((datetime.fromisoformat(acc) - datetime.fromisoformat(b["created_at"])).total_seconds() / 60)
    erx = await db.e_prescriptions.count_documents({"tenant_id": user["tenant_id"]})
    conv = await db.prescriptions.count_documents({"tenant_id": user["tenant_id"], "erx_id": {"$ne": None}, "status": "ordered"})
    ratings = await db.health_bookings.aggregate([{"$match": {**q, "rating": {"$gt": 0}}},
                                                  {"$group": {"_id": "$partner_name", "avg": {"$avg": "$rating"}, "n": {"$sum": 1}}},
                                                  {"$sort": {"avg": 1}}, {"$limit": 20}]).to_list(20)
    return {"by_type": by_type, "by_specialty": by_spec, "total": total, "no_show_rate": round(100 * no_show / total, 1) if total else 0,
            "erx_issued": erx, "erx_converted": conv, "avg_instant_wait_min": round(sum(waits) / len(waits), 1) if waits else None,
            "ratings": [{"doctor": r["_id"], "avg": round(r["avg"], 2), "count": r["n"], "low": r["avg"] < 3} for r in ratings]}
