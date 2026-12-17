"""Block bookings and floating booking limits per area + date, with gentle urgency messages."""
from datetime import date, timedelta
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import (
    db, get_current_user, get_current_customer, audit, new_id, now_iso,
    require_roles, ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
)

router = APIRouter(tags=["booking-rules"])
EDIT = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)
LEVELS = ("state", "district", "lsgd", "zone", "ward")
DEFAULT_CAP = 20
DEFAULT_MSGS = {"m20": "Slots are filling fast", "m50": "Only limited slots left",
                "m70": "Last few slots left — book soon", "few": "Only {left} slots left",
                "full": "All slots booked for this date"}


class Scope(BaseModel):
    state_ids: List[str] = []
    district_ids: List[str] = []
    lsgd_ids: List[str] = []
    zone_ids: List[str] = []
    ward_ids: List[str] = []


class Msgs(BaseModel):
    m20: str = Field(DEFAULT_MSGS["m20"], max_length=120)
    m50: str = Field(DEFAULT_MSGS["m50"], max_length=120)
    m70: str = Field(DEFAULT_MSGS["m70"], max_length=120)
    few: str = Field(DEFAULT_MSGS["few"], max_length=120)
    full: str = Field(DEFAULT_MSGS["full"], max_length=120)


class RuleIn(BaseModel):
    kind: Literal["block", "limit"]
    scope: Scope = Scope()
    dates: List[str] = Field(min_length=1, max_length=120)
    message: str = Field("All slots booked", max_length=160)
    block_pct: int = Field(100, ge=1, le=100)
    max_bookings: int = Field(DEFAULT_CAP, ge=1, le=100000)
    messages: Msgs = Msgs()
    active: bool = True


def _clean(body: RuleIn) -> dict:
    for d in body.dates:
        try:
            date.fromisoformat(d)
        except ValueError:
            raise HTTPException(400, f"Invalid date: {d}") from None
    d = body.model_dump()
    d["dates"] = sorted(set(body.dates))
    d["message"] = (body.message or "").strip() or "All slots booked"
    return d


def _all_scope(s: dict) -> bool:
    return not any(s.get(f"{lv}_ids") for lv in LEVELS)


def matches(scope: dict, loc: dict) -> bool:
    for lv in LEVELS:
        ids = scope.get(f"{lv}_ids") or []
        if ids and loc.get(f"{lv}_id") not in ids:
            return False
    return True


async def _rules(tid: str, iso: str) -> list:
    return await db.booking_rules.find({"tenant_id": tid, "active": True, "deleted": {"$ne": True}, "dates": iso},
                                       {"_id": 0}).to_list(500)


async def count_for(tid: str, scope: dict, iso: str) -> dict:
    srs = await db.service_requests.find({"tenant_id": tid, "preferred_date": iso, "status": {"$nin": ["CANCELLED", "DELETED"]}, "deleted_at": None},
                                         {"_id": 0, "customer_id": 1, "source": 1}).to_list(20000)
    if not _all_scope(scope):
        ids = list({s.get("customer_id") for s in srs if s.get("customer_id")})
        locs = {c["id"]: c async for c in db.customers.find(
            {"tenant_id": tid, "id": {"$in": ids}}, {"_id": 0, "id": 1, "state_id": 1, "district_id": 1, "lsgd_id": 1, "zone_id": 1, "ward_id": 1})}
        srs = [s for s in srs if matches(scope, locs.get(s.get("customer_id")) or {})]
    cust = sum(1 for s in srs if s.get("source") == "customer_app")
    return {"customer": cust, "staff": len(srs) - cust, "total": len(srs)}


def _tone(msg_key: Optional[str]) -> str:
    return {"m20": "amber", "m50": "orange", "m70": "orange", "few": "deep", "full": "red", "blocked": "red"}.get(msg_key, "none")


async def evaluate(tid: str, loc: dict, iso: str) -> dict:
    """Strictest matching rule wins (lowest allowed bookings)."""
    rules = [r for r in await _rules(tid, iso) if matches(r.get("scope") or {}, loc)]
    if not rules:
        return {"date": iso, "state": "open", "message": None, "tone": "none"}
    limits = [r for r in rules if r["kind"] == "limit"]
    cap = min((r["max_bookings"] for r in limits), default=DEFAULT_CAP)
    best = None
    for r in rules:
        allowed = r["max_bookings"] if r["kind"] == "limit" else (0 if r["block_pct"] >= 100 else int(cap * (100 - r["block_pct"]) / 100 + 0.5))
        if best is None or allowed < best[0]:
            best = (allowed, r)
    allowed, r = best
    cnt = await count_for(tid, r.get("scope") or {}, iso)
    msgs = {**DEFAULT_MSGS, **(r.get("messages") or (next((x.get("messages") for x in limits), None) or {}))}
    left = max(allowed - cnt["total"], 0)
    out = {"date": iso, "rule_id": r["id"], "kind": r["kind"], "allowed": allowed, "left": left, **cnt}
    if r["kind"] == "block" and r["block_pct"] >= 100:
        return {**out, "state": "blocked", "message": r["message"], "tone": "red", "level": "blocked"}
    if left <= 0:
        return {**out, "state": "full", "message": r["message"] if r["kind"] == "block" else msgs["full"], "tone": "red", "level": "full"}
    pct = cnt["total"] * 100 / allowed if allowed else 100
    key = "few" if left <= 2 else "m70" if pct >= 70 else "m50" if pct >= 50 else "m20" if pct >= 20 else None
    text = msgs[key].replace("{left}", str(left)).replace("1 slots", "1 slot") if key else None
    return {**out, "state": "open", "message": text, "tone": _tone(key), "level": key, "pct": round(pct)}


async def _cust_loc(tid: str, cid: str) -> dict:
    c = await db.customers.find_one({"id": cid, "tenant_id": tid},
                                    {"_id": 0, "id": 1, "state_id": 1, "district_id": 1, "lsgd_id": 1, "zone_id": 1, "ward_id": 1})
    if not c:
        raise HTTPException(404, "Customer not found")
    return c


async def next_open(tid: str, c: dict, after: str, n: int = 3) -> list:
    from service_requests_routes import _norm_day, _matches_today
    from master_routes import get_holiday_dates_for_customer
    q = {"tenant_id": tid, "$or": [{"zone_id": c.get("zone_id")}, {"ward_id": c.get("ward_id")}]}
    days = {_norm_day(d) async for s in db.collection_schedules.find(q, {"_id": 0, "days": 1}) for d in s.get("days", [])}
    start = max(date.fromisoformat(after), date.today())
    hol = await get_holiday_dates_for_customer(tid, c, start.isoformat(), (start + timedelta(days=60)).isoformat())
    out = []
    for i in range(1, 60):
        d = start + timedelta(days=i)
        if (days and not _matches_today(d.weekday(), days)) or d.isoformat() in hol:
            continue
        if (await evaluate(tid, c, d.isoformat()))["state"] == "open":
            out.append(d.isoformat())
            if len(out) >= n:
                break
    return out


async def check_booking(tid: str, customer_id: str, iso: Optional[str], *, staff: bool, override: bool = False) -> bool:
    """Raises for customers on a closed day; staff need override. Returns True when this booking is an override."""
    if not iso:
        return False
    ev = await evaluate(tid, await _cust_loc(tid, customer_id), iso)
    if ev["state"] == "open":
        return False
    if not staff:
        raise HTTPException(400, f"{ev['message']} — please pick another date.")
    if not override:
        cnt = "day closed" if ev["state"] == "blocked" else f"{ev.get('total', 0)} of {ev.get('allowed', 0)} booked"
        raise HTTPException(409, f"BOOKING_FULL: {ev['message']} ({cnt}). Confirm to book anyway as an override.")
    return True


# ---------- admin CRUD ----------
@router.get("/booking-rules")
async def list_rules(user: dict = Depends(get_current_user)):
    rows = await db.booking_rules.find({"tenant_id": user["tenant_id"], "deleted": {"$ne": True}}, {"_id": 0}).sort("created_at", -1).to_list(1000)
    for r in rows:
        r["counts"] = {d: await count_for(user["tenant_id"], r.get("scope") or {}, d) for d in r["dates"][:31]}
    return rows


@router.post("/booking-rules")
async def create_rule(body: RuleIn, user: dict = Depends(EDIT)):
    doc = {"id": new_id(), "tenant_id": user["tenant_id"], **_clean(body), "created_by": user["id"], "created_at": now_iso()}
    await db.booking_rules.insert_one(dict(doc))
    await audit(user["tenant_id"], user["id"], f"master.booking_rule.create.{body.kind}", doc["id"])
    return doc


@router.put("/booking-rules/{rid}")
async def update_rule(rid: str, body: RuleIn, user: dict = Depends(EDIT)):
    res = await db.booking_rules.update_one({"id": rid, "tenant_id": user["tenant_id"], "deleted": {"$ne": True}},
                                            {"$set": {**_clean(body), "updated_at": now_iso(), "updated_by": user["id"]}})
    if not res.matched_count:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "master.booking_rule.update", rid)
    return {"ok": True}


@router.delete("/booking-rules/{rid}")
async def delete_rule(rid: str, user: dict = Depends(EDIT)):
    res = await db.booking_rules.update_one({"id": rid, "tenant_id": user["tenant_id"], "deleted": {"$ne": True}},
                                            {"$set": {"deleted": True, "active": False, "deleted_at": now_iso(), "deleted_by": user["id"]}})
    if not res.matched_count:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "master.booking_rule.delete", rid)
    return {"ok": True}


# ---------- booking status ----------
@router.get("/booking-status")
async def staff_status(customer_id: str, date: str, user: dict = Depends(get_current_user)):
    c = await _cust_loc(user["tenant_id"], customer_id)
    ev = await evaluate(user["tenant_id"], c, date)
    ev["next_open"] = await next_open(user["tenant_id"], c, date) if ev["state"] != "open" else []
    return ev


@router.get("/me/booking-status")
async def customer_status(date: str, c: dict = Depends(get_current_customer)):
    ev = await evaluate(c["tenant_id"], c, date)
    nxt = await next_open(c["tenant_id"], c, date) if ev["state"] != "open" else []
    return {k: ev.get(k) for k in ("date", "state", "message", "tone", "level")} | {"next_open": nxt}
