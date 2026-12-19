"""Happiness Club API — admin plans/targeting/benefits/settings/members/payments/schedules/analytics + customer discovery, join, pay, upgrade."""
import asyncio
import csv
import io
import re
from datetime import datetime, timedelta, timezone
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

import membership_core as mc
from core import db, new_id, now_iso, get_current_customer, require_roles, ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER

router = APIRouter(tags=["membership"])
SUPER = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN)
OFFICE = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, "office_staff", "office", "service_coordinator", "accountant", "finance")
STATUSES = ("draft", "active", "paused", "archived")


# ═════════ plans ═════════
class Targeting(BaseModel):
    mode: Literal["all", "rules"] = "all"
    waste_type_ids: List[str] = []
    waste_match: Literal["any", "all"] = "any"
    ward_ids: List[str] = []
    zone_ids: List[str] = []
    lsgd_ids: List[str] = []
    district_ids: List[str] = []
    state_ids: List[str] = []
    customer_types: List[str] = []
    package_ids: List[str] = []
    customer_kind: Literal["all", "new", "existing"] = "all"
    new_within_days: int = Field(30, ge=1, le=365)
    include_customer_ids: List[str] = []
    exclude_customer_ids: List[str] = []
    only_selected: bool = False


class ServiceItem(BaseModel):
    kind: Literal["service_category", "package", "waste_type", "health_service", "category"]
    ref_id: str
    name: str
    vertical: Literal["hygiene", "health", "happiness"] = "hygiene"


class Benefit(BaseModel):
    id: Optional[str] = None
    kind: Literal["percent", "fixed", "member_price", "free", "free_pickup", "priority", "member_only", "limited", "custom"]
    label: str = Field(min_length=2, max_length=120)
    item_ref: Optional[str] = None
    value: Optional[float] = Field(None, ge=0)
    monthly_limit: Optional[int] = Field(None, ge=1, le=1000)
    description: Optional[str] = Field(None, max_length=400)
    icon: Optional[str] = Field(None, max_length=30)


class PlanIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    image_url: Optional[str] = None
    banner_url: Optional[str] = None
    short_desc: Optional[str] = Field(None, max_length=200)
    description: Optional[str] = Field(None, max_length=4000)
    fee: float = Field(ge=0, le=100000)
    discounted_fee: Optional[float] = Field(None, ge=0, le=100000)
    duration_days: Optional[int] = Field(None, ge=1, le=3660)
    capacity: Optional[int] = Field(None, ge=1)
    terms: Optional[str] = Field(None, max_length=6000)
    tier: int = Field(1, ge=1, le=20)
    color: Optional[str] = None
    autopay_enabled: bool = True
    manual_enabled: bool = True
    targeting: Targeting = Targeting()
    services: List[ServiceItem] = []
    benefits: List[Benefit] = []
    popup_message: Optional[str] = Field(None, max_length=300)
    tagline: Optional[str] = Field(None, max_length=60)
    card_label: Optional[str] = Field(None, max_length=20)
    coverage: Optional[str] = Field(None, max_length=60)
    badge: Optional[str] = Field(None, max_length=30)
    theme: Literal["green", "gold"] = "green"
    transferable: bool = False
    highlights: List[str] = Field([], max_length=6)


async def _plan(tid: str, pid: str) -> dict:
    p = await db.membership_plans.find_one({"id": pid, "tenant_id": tid, "is_deleted": {"$ne": True}}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Plan not found")
    return p


def _clean(body: PlanIn, prev: Optional[dict]) -> dict:
    d = body.model_dump()
    if d["discounted_fee"] is not None and d["discounted_fee"] > d["fee"]:
        raise HTTPException(400, "Discounted amount can't be more than the monthly fee")
    old_ids = {b["id"] for b in (prev or {}).get("benefits") or []}
    ver = ((prev or {}).get("version") or 0) + 1
    for b in d["benefits"]:
        if b["kind"] in ("percent",) and (b["value"] is None or b["value"] > 100):
            raise HTTPException(400, f"'{b['label']}': percentage must be 0–100")
        if b["kind"] not in ("percent", "fixed", "member_price"):
            b["value"] = None
        if b["kind"] == "custom" and not (b.get("description") or "").strip():
            raise HTTPException(400, f"'{b['label']}': write the benefit description")
        if b["kind"] in ("fixed", "member_price") and b["value"] is None:
            raise HTTPException(400, f"'{b['label']}': enter an amount")
        if not b.get("id") or b["id"] not in old_ids:
            b["id"] = b.get("id") or new_id()
            b["added_version"] = ver
        else:
            b["added_version"] = next((x.get("added_version") for x in prev["benefits"] if x["id"] == b["id"]), 1)
    if d["targeting"]["mode"] == "all":
        d["targeting"] = {**Targeting().model_dump(), "mode": "all", "exclude_customer_ids": d["targeting"]["exclude_customer_ids"]}
    d["version"] = ver
    return d


@router.get("/membership/plans")
async def list_plans(user: dict = Depends(OFFICE)):
    tid = user["tenant_id"]
    plans = await db.membership_plans.find({"tenant_id": tid, "is_deleted": {"$ne": True}}, {"_id": 0}).sort([("tier", 1), ("created_at", 1)]).to_list(200)
    counts = {r["_id"]: r["n"] async for r in db.customer_memberships.aggregate([
        {"$match": {"tenant_id": tid, "status": {"$in": list(mc.ACTIVE)}}}, {"$group": {"_id": "$plan_id", "n": {"$sum": 1}}}])}
    for p in plans:
        p["active_members"] = counts.get(p["id"], 0)
    return plans


@router.post("/membership/plans")
async def create_plan(body: PlanIn, user: dict = Depends(SUPER)):
    tid = user["tenant_id"]
    d = _clean(body, None)
    doc = {"id": new_id(), "tenant_id": tid, "code": await mc.next_seq(tid, "membership_plan", "HC-", 3), **d, "status": "draft", "published": False,
           "created_at": now_iso(), "created_by": user["id"], "updated_at": now_iso()}
    await db.membership_plans.insert_one(dict(doc))
    await db.membership_plan_versions.insert_one({"id": new_id(), "tenant_id": tid, "plan_id": doc["id"], "version": 1,
                                                  "snapshot": mc.snapshot(doc), "at": now_iso(), "by": user["id"]})
    await mc.audit(tid, user["id"], "membership.plan.create", doc["id"], meta={"name": doc["name"]})
    return doc


@router.put("/membership/plans/{pid}")
async def update_plan(pid: str, body: PlanIn, user: dict = Depends(SUPER)):
    """Edits create a new version; members keep the snapshot they bought (see benefit policy for new benefits)."""
    tid = user["tenant_id"]
    prev = await _plan(tid, pid)
    d = _clean(body, prev)
    await db.membership_plans.update_one({"id": pid}, {"$set": {**d, "updated_at": now_iso(), "updated_by": user["id"]}})
    new = {**prev, **d}
    await db.membership_plan_versions.insert_one({"id": new_id(), "tenant_id": tid, "plan_id": pid, "version": d["version"],
                                                  "snapshot": mc.snapshot(new), "at": now_iso(), "by": user["id"]})
    added = [b for b in d["benefits"] if b["added_version"] == d["version"]]
    s = await mc.get_settings(tid)
    if added and prev.get("status") == "active":
        async for m in db.customer_memberships.find({"tenant_id": tid, "plan_id": pid, "status": {"$in": list(mc.ACTIVE)}}, {"_id": 0}):
            if s["benefit_policy"] == "all_members":
                await db.customer_memberships.update_one({"id": m["id"]}, {"$push": {"plan_snapshot.benefits": {"$each": added}}})
                await mc.notify(tid, m, "benefits_added", message="New: " + ", ".join(b["label"] for b in added), dedupe=str(d["version"]))
    await mc.audit(tid, user["id"], "membership.plan.update", pid, meta={"version": d["version"]})
    return new


class StatusIn(BaseModel):
    status: Optional[Literal["draft", "active", "paused", "archived"]] = None
    published: Optional[bool] = None


@router.post("/membership/plans/{pid}/status")
async def set_status(pid: str, body: StatusIn, user: dict = Depends(SUPER)):
    """status = Active/Inactive(paused)/Archived; published = visible in the customer app. Publishing also activates."""
    tid = user["tenant_id"]
    p = await _plan(tid, pid)
    _need(body.status or body.published is not None, "Nothing to change")
    status = body.status or ("active" if body.published else p["status"])
    _need(not (p["status"] == "archived" and body.published), "Archived plans can't be published")
    published = (body.published if body.published is not None else mc.is_published(p)) and status not in ("archived", "draft")
    patch = {"status": status, "published": published, "updated_at": now_iso()}
    was_live = p["status"] == "active" and mc.is_published(p)
    if published and status == "active" and not was_live:
        patch["published_at"] = now_iso()
    await db.membership_plans.update_one({"id": pid}, {"$set": patch})
    await mc.audit(tid, user["id"], f"membership.plan.{'publish' if body.published else 'unpublish' if body.published is False else status}", pid)
    if published and status == "active" and not was_live:
        asyncio.create_task(_announce_plan(tid, {**p, **patch}))
    return {"ok": True, "status": status, "published": published}


async def _announce_plan(tid: str, p: dict):
    async for c in db.customers.find(await mc.eligibility_query(p), {"_id": 0}).limit(20000):
        if (await mc.eligible(p, c))[0] and not await mc.live_membership(tid, c["id"]):
            await mc.notify(tid, {"id": p["id"], "customer_id": c["id"], "plan_snapshot": {"name": p["name"]}}, "plan_published",
                            dedupe=f"{p['id']}:{p['version']}")


@router.get("/membership/plans/{pid}/eligible")
async def eligible_preview(pid: str, user: dict = Depends(OFFICE)):
    p = await _plan(user["tenant_id"], pid)
    q = await mc.eligibility_query(p)
    total = await db.customers.count_documents(q)
    sample = []
    async for c in db.customers.find(q, {"_id": 0}).limit(400):
        if (await mc.eligible(p, c))[0]:
            sample.append({k: c.get(k) for k in ("id", "name", "phone", "customer_code")})
    return {"approx_total": total, "sample": sample[:25], "sample_eligible": len(sample)}


@router.get("/membership/catalogue")
async def catalogue(user: dict = Depends(OFFICE)):
    tid = user["tenant_id"]
    return {
        "waste_types": await db.waste_types.find({"tenant_id": tid, "status": {"$ne": "inactive"}, "waste_name": {"$ne": None}},
                                                 {"_id": 0, "id": 1, "name": "$waste_name", "category": 1}).to_list(500),
        "service_categories": await db.service_categories.find({}, {"_id": 0, "id": 1, "name": 1}).to_list(100),
        "packages": await db.packages.find({"tenant_id": tid, "deleted_at": None, "is_deleted": {"$ne": True}}, {"_id": 0, "id": 1, "name": 1, "price": 1}).to_list(500),
        "health_services": await db.services_catalogue.find({"active": {"$ne": False}}, {"_id": 0, "id": 1, "name": 1, "category": 1}).to_list(300),
        "wards": await db.locations.find({"tenant_id": tid, "type": "ward"}, {"_id": 0, "id": 1, "name": 1}).to_list(5000),
        "zones": await db.health_zones.find({"tenant_id": tid}, {"_id": 0, "id": 1, "name": 1}).to_list(300),
        "lsgds": await db.locations.find({"tenant_id": tid, "type": "lsgd"}, {"_id": 0, "id": 1, "name": 1}).to_list(2000),
        "staff": await db.field_staff.find({"tenant_id": tid, "status": {"$ne": "inactive"}}, {"_id": 0, "id": 1, "name": 1}).to_list(1000),
    }


# ═════════ settings ═════════
@router.get("/membership/settings")
async def get_settings(user: dict = Depends(OFFICE)):
    return {**await mc.get_settings(user["tenant_id"]), "notify_labels": {k: v[0] for k, v in mc.NOTIFY.items()}}


@router.put("/membership/settings")
async def put_settings(body: dict, user: dict = Depends(SUPER)):
    d = {k: v for k, v in body.items() if k in mc.SETTINGS_DEFAULT}
    if "billing_cycle_days" in d and not (1 <= int(d["billing_cycle_days"]) <= 366):
        raise HTTPException(400, "Billing cycle must be 1–366 days")
    if d.get("billing_mode") not in (None, "days", "calendar_month"):
        raise HTTPException(400, "Unknown billing mode")
    if d.get("benefit_policy") not in (None, "new_members_only", "all_members"):
        raise HTTPException(400, "Unknown benefit policy")
    await db.membership_settings.update_one({"tenant_id": user["tenant_id"]}, {"$set": {**d, "tenant_id": user["tenant_id"],
                                                                                    "updated_at": now_iso(), "updated_by": user["id"]}}, upsert=True)
    await mc.audit(user["tenant_id"], user["id"], "membership.settings.update", None)
    return {"ok": True}


# ═════════ admin: members ═════════
@router.get("/membership/members")
async def members(status: Optional[str] = None, plan_id: Optional[str] = None, q: Optional[str] = None,
                  page: int = Query(1, ge=1), user: dict = Depends(OFFICE)):
    f = {"tenant_id": user["tenant_id"], "note": {"$ne": "replaced before payment"}}
    if status:
        f["status"] = {"$in": status.split(",")}
    if plan_id:
        f["plan_id"] = plan_id
    if q:
        q = re.escape(q.strip())
        f["$or"] = [{"customer_name": {"$regex": q, "$options": "i"}}, {"member_no": {"$regex": q, "$options": "i"}},
                    {"customer_phone": {"$regex": q}}]
    total = await db.customer_memberships.count_documents(f)
    rows = await db.customer_memberships.find(f, {"_id": 0, "history": 0}).sort("created_at", -1).skip((page - 1) * 50).limit(50).to_list(50)
    return {"total": total, "items": rows}


async def _customer(tid: str, cid: str) -> dict:
    c = await db.customers.find_one({"id": cid, "tenant_id": tid}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Customer not found")
    return c


@router.get("/membership/customers/{cid}")
async def customer_membership(cid: str, user: dict = Depends(OFFICE)):
    tid = user["tenant_id"]
    c = await _customer(tid, cid)
    live = await mc.live_membership(tid, cid)
    hist = await db.customer_memberships.find({"tenant_id": tid, "customer_id": cid}, {"_id": 0}).sort("created_at", -1).to_list(50)
    pays = await db.membership_payments.find({"tenant_id": tid, "customer_id": cid}, {"_id": 0}).sort("created_at", -1).to_list(100)
    usage = await db.membership_benefit_usage.find({"tenant_id": tid, "customer_id": cid}, {"_id": 0}).sort("at", -1).to_list(100)
    ov = await mc.overrides_for(tid, cid)
    plans = []
    for p in await db.membership_plans.find({"tenant_id": tid, "is_deleted": {"$ne": True}, "status": {"$in": ["active", "paused"]}}, {"_id": 0}).to_list(100):
        ok, why = await mc.eligible(p, c, ov.get(p["id"]))
        plans.append({"id": p["id"], "name": p["name"], "fee": mc.list_fee(p), "tier": p.get("tier"), "status": p["status"],
                      "eligible": ok, "reason": why, "override": ov.get(p["id"])})
    return {"live": live, "history": hist, "payments": pays, "usage": usage, "plans": plans}


class AdminAction(BaseModel):
    action: Literal["assign", "change", "renew", "extend", "special_price", "record_payment", "complimentary", "suspend",
                    "resume", "cancel", "override", "redeem"]
    plan_id: Optional[str] = None
    fee: Optional[float] = Field(None, ge=0, le=100000)
    days: Optional[int] = Field(None, ge=1, le=3660)
    start_date: Optional[str] = None
    method: Optional[Literal["cash", "upi", "card", "bank", "cheque", "other"]] = None
    reference: Optional[str] = Field(None, max_length=120)
    amount: Optional[float] = Field(None, ge=0, le=1000000)
    allow: Optional[bool] = None
    benefit_id: Optional[str] = None
    note: Optional[str] = Field(None, max_length=500)


def _need(cond, msg):
    if not cond:
        raise HTTPException(400, msg)


async def _new_membership(tid: str, c: dict, p: dict, fee: float, method: str, actor: dict, status: str = "pending_payment") -> dict:
    snap = mc.snapshot(p)
    m = {"id": new_id(), "tenant_id": tid, "member_no": await mc.next_seq(tid, "membership_no", f"HCM{datetime.now(timezone.utc):%y}"),
         "customer_id": c["id"], "customer_name": c.get("name"), "customer_phone": c.get("phone"), "customer_code": c.get("customer_code"),
         "plan_id": p["id"], "plan_version": p.get("version", 1), "plan_snapshot": snap, "standard_fee": mc.list_fee(p),
         "fee": round(fee, 2), "discount": round(max(0, mc.list_fee(p) - fee), 2), "status": status, "payment_method": method,
         "auto_renew": False, "autopay": None, "history": [], "created_at": now_iso(), "created_by": actor.get("id"),
         "waste_types": c.get("primary_waste_types") or [], "ward_id": c.get("ward_id"), "zone_id": c.get("zone_id")}
    if fee != mc.list_fee(p):
        m.update({"fee_override_by": actor.get("id"), "fee_override_by_name": actor.get("name"), "fee_override_at": now_iso()})
    await db.customer_memberships.insert_one(dict(m))
    return m


async def _capacity_ok(tid: str, p: dict):
    if p.get("capacity"):
        n = await db.customer_memberships.count_documents({"tenant_id": tid, "plan_id": p["id"], "status": {"$in": list(mc.LIVE)}})
        _need(n < int(p["capacity"]), "This plan is full")


@router.post("/membership/customers/{cid}/action")
async def admin_action(cid: str, body: AdminAction, user: dict = Depends(SUPER)):
    tid = user["tenant_id"]
    c = await _customer(tid, cid)
    live = await mc.live_membership(tid, cid)
    a = body.action
    note = body.note or ""
    if a == "override":
        _need(body.plan_id, "Pick a plan")
        if body.allow is None:
            await db.membership_eligibility_overrides.update_one({"tenant_id": tid, "customer_id": cid, "plan_id": body.plan_id},
                                                                 {"$set": {"allow": None, "by": user["id"], "at": now_iso()}})
        else:
            await db.membership_eligibility_overrides.update_one({"tenant_id": tid, "customer_id": cid, "plan_id": body.plan_id},
                                                                 {"$set": {"allow": body.allow, "by": user["id"], "at": now_iso()}}, upsert=True)
        await mc.audit(tid, user["id"], "membership.eligibility_override", cid, meta={"plan": body.plan_id, "allow": body.allow})
        return {"ok": True}
    if a in ("assign", "complimentary"):
        _need(not live or live["status"] == "pending_payment", "Customer already has a membership — use Change instead")
        p = await _plan(tid, body.plan_id or "")
        _need(p["status"] in ("active", "paused"), "Only active plans can be assigned")
        await _capacity_ok(tid, p)
        if live:
            await _cancel_autopay(live)
            await db.customer_memberships.update_one({"id": live["id"]}, {"$set": {"status": "cancelled", "cancelled_at": now_iso(), "note": "replaced before payment"}})
        fee = 0.0 if a == "complimentary" else (body.fee if body.fee is not None else mc.list_fee(p))
        m = await _new_membership(tid, c, p, fee, "complimentary" if a == "complimentary" else ("offline" if body.method else "manual"), user)
        await mc.log_hist(m, a, user, note, fee=fee)
        if a == "complimentary" or body.method:
            start = datetime.fromisoformat(body.start_date).replace(tzinfo=mc.IST) if body.start_date else None
            if body.method:
                await mc.record_payment(m, body.amount if body.amount is not None else fee, body.method,
                                        f"manual:{body.reference or new_id()}", "initial", user, note=note)
            m = await mc.activate(m, user, start, body.days, note)
            await mc.notify(tid, m, "enrolled", dedupe=m["id"])
        await mc.sync_customer_badge(m)
        return m
    _need(live, "Customer has no membership")
    m = live
    if a == "change":
        p = await _plan(tid, body.plan_id or "")
        _need(p["id"] != m["plan_id"], "Already on this plan")
        await _capacity_ok(tid, p)
        fee = body.fee if body.fee is not None else mc.list_fee(p)
        snap = mc.snapshot(p)
        await db.customer_memberships.update_one({"id": m["id"]}, {"$set": {"plan_id": p["id"], "plan_version": p.get("version", 1),
                                                                         "plan_snapshot": snap, "standard_fee": mc.list_fee(p), "fee": fee,
                                                                         "discount": round(max(0, mc.list_fee(p) - fee), 2)}})
        m.update({"plan_snapshot": snap})
        await mc.log_hist(m, "changed", user, note, plan=p["name"], fee=fee)
        await mc.notify(tid, m, "upgraded", dedupe=f"{m['id']}:{p['id']}")
    elif a == "renew":
        _need(m["status"] in ("active", "grace", "suspended"), "Only active memberships can be renewed")
        amt = body.amount if body.amount is not None else m["fee"]
        if body.method:
            await mc.record_payment(m, amt, body.method, f"manual:{body.reference or new_id()}", "renewal", user, note=note)
        m = await mc.extend_period(m, user, "renewed")
        await mc.notify(tid, m, "payment_ok", amount=amt, dedupe=m["expiry_at"])
    elif a == "extend":
        _need(body.days, "Enter the number of days")
        exp = datetime.fromisoformat(m.get("expiry_at") or mc.ist_now().isoformat()) + timedelta(days=body.days)
        await db.customer_memberships.update_one({"id": m["id"]}, {"$set": {"expiry_at": exp.isoformat(), "next_renewal_at": exp.isoformat(),
                                                                         **({"status": "active"} if m["status"] == "grace" else {})}})
        await mc.log_hist(m, "extended", user, note, days=body.days)
    elif a == "special_price":
        _need(body.fee is not None, "Enter the special fee")
        await db.customer_memberships.update_one({"id": m["id"]}, {"$set": {"fee": body.fee, "discount": round(max(0, m["standard_fee"] - body.fee), 2),
                                                                         "fee_override_by": user["id"], "fee_override_by_name": user.get("name"),
                                                                         "fee_override_at": now_iso()}})
        await mc.log_hist(m, "special_price", user, note, fee=body.fee)
    elif a == "record_payment":
        _need(body.method and body.amount, "Enter amount and method")
        pay = await mc.record_payment(m, body.amount, body.method, f"manual:{body.reference or new_id()}",
                                      "initial" if m["status"] == "pending_payment" else "renewal", user, note=note)
        _need(pay, "This payment reference is already recorded")
        if m["status"] == "pending_payment":
            m = await mc.activate(m, user, None, body.days, note)
            await mc.notify(tid, m, "enrolled", dedupe=m["id"])
        else:
            m = await mc.extend_period(m, user, "renewed")
            await mc.notify(tid, m, "payment_ok", amount=body.amount, dedupe=pay["id"])
    elif a == "suspend":
        _need(m["status"] in mc.ACTIVE, "Only active memberships can be suspended")
        await db.customer_memberships.update_one({"id": m["id"]}, {"$set": {"status": "suspended", "suspended_at": now_iso()}})
        await mc.log_hist(m, "suspended", user, note)
    elif a == "resume":
        _need(m["status"] == "suspended", "Membership isn't suspended")
        await db.customer_memberships.update_one({"id": m["id"]}, {"$set": {"status": "active"}})
        await mc.log_hist(m, "resumed", user, note)
    elif a == "cancel":
        await _cancel_autopay(m)
        await db.customer_memberships.update_one({"id": m["id"]}, {"$set": {"status": "cancelled", "cancelled_at": now_iso(), "auto_renew": False}})
        await mc.log_hist(m, "cancelled", user, note)
        await mc.notify(tid, m, "cancelled", dedupe=m["id"])
    elif a == "redeem":
        b = next((x for x in (m["plan_snapshot"].get("benefits") or []) if x["id"] == body.benefit_id), None)
        _need(b, "Benefit not in this membership")
        if b.get("monthly_limit"):
            since = (mc.ist_now() - timedelta(days=30)).isoformat()
            used = await db.membership_benefit_usage.count_documents({"membership_id": m["id"], "benefit_id": b["id"], "at": {"$gte": since}})
            _need(used < b["monthly_limit"], f"Monthly limit of {b['monthly_limit']} reached")
        await db.membership_benefit_usage.insert_one({"id": new_id(), "tenant_id": tid, "membership_id": m["id"], "customer_id": cid,
                                                      "benefit_id": b["id"], "label": b["label"], "note": note, "at": mc.ist_now().isoformat(),
                                                      "by": user["id"], "by_name": user.get("name")})
        await mc.log_hist(m, "benefit_redeemed", user, note, benefit=b["label"])
    m = await db.customer_memberships.find_one({"id": m["id"]}, {"_id": 0})
    await mc.sync_customer_badge(m)
    return m


@router.get("/membership/payments")
async def payments(status: Optional[str] = None, method: Optional[str] = None, user: dict = Depends(OFFICE)):
    f = {"tenant_id": user["tenant_id"], **({"status": status} if status else {}), **({"method": method} if method else {})}
    return await db.membership_payments.find(f, {"_id": 0}).sort("created_at", -1).to_list(500)


# ═════════ dashboard / reports ═════════
@router.get("/membership/dashboard")
async def dashboard(start: Optional[str] = None, end: Optional[str] = None, plan_id: Optional[str] = None,
                    method: Optional[str] = None, ward_id: Optional[str] = None, zone_id: Optional[str] = None, user: dict = Depends(OFFICE)):
    tid = user["tenant_id"]
    now = mc.ist_now()
    start = start or now.replace(day=1).strftime("%Y-%m-%d")
    end = end or now.strftime("%Y-%m-%d")
    mf = {"tenant_id": tid, **({"plan_id": plan_id} if plan_id else {}), **({"ward_id": ward_id} if ward_id else {}),
          **({"zone_id": zone_id} if zone_id else {}), "note": {"$ne": "replaced before payment"},
          **({"payment_method": ({"$in": ["offline", "manual"]} if method == "offline" else method)} if method else {})}
    by_status = {r["_id"]: r["n"] async for r in db.customer_memberships.aggregate([{"$match": mf}, {"$group": {"_id": "$status", "n": {"$sum": 1}}}])}
    pf = {"tenant_id": tid, "created_at": {"$gte": start, "$lte": end + "T23:59:59"}, **({"plan_id": plan_id} if plan_id else {}),
          **({"method": ({"$nin": ["razorpay", "razorpay_autopay", "complimentary"]} if method == "offline" else method)} if method else {})}
    pays = await db.membership_payments.find(pf, {"_id": 0}).to_list(20000)
    paid = [p for p in pays if p["status"] == "paid"]
    auto = [p for p in pays if p["method"] == "razorpay_autopay"]
    renew = [p for p in pays if p["kind"] == "renewal"]
    mrr = sum([float(m.get("fee") or 0) * 30 / max(1, int((m.get("plan_snapshot") or {}).get("duration_days") or 30))
               async for m in db.customer_memberships.find({**mf, "status": {"$in": list(mc.ACTIVE)}}, {"_id": 0, "fee": 1, "plan_snapshot.duration_days": 1})])
    plans = {p["id"]: p["name"] async for p in db.membership_plans.find({"tenant_id": tid}, {"_id": 0, "id": 1, "name": 1})}
    by_plan = [{"plan": plans.get(r["_id"], "—"), "members": r["n"]} async for r in db.customer_memberships.aggregate([
        {"$match": {**mf, "status": {"$in": list(mc.ACTIVE)}}}, {"$group": {"_id": "$plan_id", "n": {"$sum": 1}}}])]
    wt = {w["id"]: w.get("waste_name") async for w in db.waste_types.find({"tenant_id": tid}, {"_id": 0, "id": 1, "waste_name": 1})}
    by_waste = [{"category": wt.get(r["_id"], "Other"), "members": r["n"]} async for r in db.customer_memberships.aggregate([
        {"$match": {**mf, "status": {"$in": list(mc.ACTIVE)}}}, {"$unwind": "$waste_types"}, {"$group": {"_id": "$waste_types", "n": {"$sum": 1}}}])]
    sched = {r["_id"]: r["n"] async for r in db.service_requests.aggregate([
        {"$match": {"tenant_id": tid, "source": "membership_schedule", "scheduled_date": {"$gte": start, "$lte": end}}},
        {"$group": {"_id": "$status", "n": {"$sum": 1}}}])}
    return {
        "range": {"start": start, "end": end},
        "total": sum(by_status.values()), "active": by_status.get("active", 0) + by_status.get("grace", 0),
        "expired": by_status.get("expired", 0), "cancelled": by_status.get("cancelled", 0), "suspended": by_status.get("suspended", 0),
        "pending": by_status.get("pending_payment", 0),
        "new_this_period": await db.customer_memberships.count_documents({**mf, "activated_at": {"$gte": start, "$lte": end + "T23:59:59"}}),
        "revenue": round(sum(p["amount"] for p in paid), 2), "mrr": round(mrr, 2),
        "autopay_success_rate": round(100 * len([p for p in auto if p["status"] == "paid"]) / len(auto), 1) if auto else None,
        "failed_payments": len([p for p in pays if p["status"] == "failed"]),
        "renewal_success_rate": round(100 * len([p for p in renew if p["status"] == "paid"]) / len(renew), 1) if renew else None,
        "benefits_redeemed": await db.membership_benefit_usage.count_documents({"tenant_id": tid, "at": {"$gte": start, "$lte": end + "T23:59:59"}}),
        "by_plan": by_plan, "by_waste": by_waste,
        "collections": {"total": sum(sched.values()), "completed": sched.get("COMPLETED", 0), "by_status": sched},
    }


@router.get("/membership/export")
async def export(kind: Literal["members", "payments"] = "members", fmt: Literal["csv", "xlsx"] = "csv", user: dict = Depends(OFFICE)):
    tid = user["tenant_id"]
    if kind == "members":
        cols = ["member_no", "customer_name", "customer_phone", "customer_code", "plan_snapshot.name", "status", "standard_fee", "fee",
                "payment_method", "start_at", "expiry_at", "next_renewal_at"]
        rows = await db.customer_memberships.find({"tenant_id": tid}, {"_id": 0, "history": 0}).sort("created_at", -1).to_list(50000)
    else:
        cols = ["created_at", "member_no", "customer_name", "plan_name", "kind", "method", "standard_amount", "amount", "discount",
                "status", "gateway_ref", "recorded_by_name"]
        rows = await db.membership_payments.find({"tenant_id": tid}, {"_id": 0}).sort("created_at", -1).to_list(50000)

    def val(r, c):
        for part in c.split("."):
            r = (r or {}).get(part) if isinstance(r, dict) else None
        return "" if r is None else r
    data = [[val(r, c) for c in cols] for r in rows]
    if fmt == "xlsx":
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.append(cols)
        for row in data:
            ws.append(row)
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                 headers={"Content-Disposition": f'attachment; filename="happiness-club-{kind}.xlsx"'})
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(cols)
    w.writerows(data)
    return StreamingResponse(iter([out.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="happiness-club-{kind}.csv"'})


# ═════════ member collection schedules ═════════
class ScheduleIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    plan_ids: List[str] = []
    customer_ids: List[str] = []
    frequency: Literal["weekly", "biweekly", "monthly"] = "weekly"
    weekdays: List[int] = Field(min_length=1)
    service_category_id: Optional[str] = None
    package_id: Optional[str] = None
    waste_type_ids: List[str] = []
    ward_ids: List[str] = []
    zone_ids: List[str] = []
    route_id: Optional[str] = None
    staff_id: Optional[str] = None
    max_pickups: Optional[int] = Field(None, ge=1, le=5000)
    effective_from: str
    end_date: Optional[str] = None
    status: Literal["active", "paused"] = "active"


@router.get("/membership/schedules")
async def list_schedules(user: dict = Depends(OFFICE)):
    return await db.subscription_collection_schedules.find({"tenant_id": user["tenant_id"], "is_deleted": {"$ne": True}}, {"_id": 0}).sort("created_at", -1).to_list(200)


def _check_sched(b: ScheduleIn):
    _need(all(0 <= d <= 6 for d in b.weekdays), "Pick valid collection days")
    _need(b.plan_ids or b.customer_ids, "Pick at least one plan or customer")
    _need(not b.end_date or b.end_date >= b.effective_from, "End date must be after the effective date")


@router.post("/membership/schedules")
async def create_schedule(body: ScheduleIn, user: dict = Depends(SUPER)):
    from membership_schedule import announce
    _check_sched(body)
    doc = {"id": new_id(), "tenant_id": user["tenant_id"], **body.model_dump(), "version": 1, "created_at": now_iso(), "created_by": user["id"]}
    await db.subscription_collection_schedules.insert_one(dict(doc))
    await mc.audit(user["tenant_id"], user["id"], "membership.schedule.create", doc["id"])
    asyncio.create_task(announce(user["tenant_id"], doc))
    return doc


@router.put("/membership/schedules/{sid}")
async def update_schedule(sid: str, body: ScheduleIn, user: dict = Depends(SUPER)):
    from membership_schedule import announce
    _check_sched(body)
    prev = await db.subscription_collection_schedules.find_one({"id": sid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not prev:
        raise HTTPException(404, "Schedule not found")
    new = {**prev, **body.model_dump(), "version": int(prev.get("version") or 1) + 1, "updated_at": now_iso()}
    await db.subscription_collection_schedules.update_one({"id": sid}, {"$set": new})
    await mc.audit(user["tenant_id"], user["id"], "membership.schedule.update", sid)
    if sorted(prev.get("weekdays") or []) != sorted(body.weekdays) or prev.get("frequency") != body.frequency:
        asyncio.create_task(announce(user["tenant_id"], new, change=True))
    return new


@router.delete("/membership/schedules/{sid}")
async def delete_schedule(sid: str, user: dict = Depends(SUPER)):
    await db.subscription_collection_schedules.update_one({"id": sid, "tenant_id": user["tenant_id"]},
                                                          {"$set": {"is_deleted": True, "status": "paused", "deleted_at": now_iso()}})
    await mc.audit(user["tenant_id"], user["id"], "membership.schedule.delete", sid)
    return {"ok": True}


@router.post("/membership/schedules/{sid}/run")
async def run_schedule(sid: str, days: int = Query(7, ge=1, le=31), user: dict = Depends(SUPER)):
    from membership_schedule import generate
    sch = await db.subscription_collection_schedules.find_one({"id": sid, "tenant_id": user["tenant_id"], "is_deleted": {"$ne": True}}, {"_id": 0})
    if not sch:
        raise HTTPException(404, "Schedule not found")
    _need(sch["status"] == "active", "Schedule is paused")
    return await generate(user["tenant_id"], sch, days)


@router.get("/membership/schedule-customers")
async def schedule_customers(plan_id: Optional[str] = None, q: Optional[str] = None, user: dict = Depends(OFFICE)):
    tid = user["tenant_id"]
    f = {"tenant_id": tid, "status": {"$in": list(mc.LIVE)}, **({"plan_id": plan_id} if plan_id else {})}
    if q:
        q = re.escape(q.strip())
        f["$or"] = [{"customer_name": {"$regex": q, "$options": "i"}}, {"customer_phone": {"$regex": q}}, {"member_no": {"$regex": q, "$options": "i"}}]
    mems = await db.customer_memberships.find(f, {"_id": 0, "history": 0}).to_list(5000)
    cust = {c["id"]: c async for c in db.customers.find({"id": {"$in": [m["customer_id"] for m in mems]}},
                                                        {"_id": 0, "id": 1, "address": 1, "ward_id": 1, "zone_id": 1, "primary_waste_types": 1, "service_days": 1})}
    scheds = await db.subscription_collection_schedules.find({"tenant_id": tid, "is_deleted": {"$ne": True}}, {"_id": 0}).to_list(200)
    wards = {w["id"]: w["name"] async for w in db.locations.find({"tenant_id": tid, "type": "ward"}, {"_id": 0, "id": 1, "name": 1})}
    zones = {z["id"]: z["name"] async for z in db.health_zones.find({"tenant_id": tid}, {"_id": 0, "id": 1, "name": 1})}
    wt = {w["id"]: w.get("waste_name") async for w in db.waste_types.find({"tenant_id": tid}, {"_id": 0, "id": 1, "waste_name": 1})}
    out = []
    for m in mems:
        c = cust.get(m["customer_id"], {})
        sc = next((s for s in scheds if s["status"] == "active" and (m["customer_id"] in (s.get("customer_ids") or []) or m["plan_id"] in (s.get("plan_ids") or []))), None)
        out.append({"membership_id": m["id"], "member_no": m["member_no"], "customer_id": m["customer_id"], "customer_name": m["customer_name"],
                    "customer_code": m.get("customer_code"), "phone": m.get("customer_phone"), "plan": m["plan_snapshot"]["name"],
                    "status": m["status"], "expiry_at": m.get("expiry_at"), "address": c.get("address"),
                    "ward": wards.get(c.get("ward_id")), "zone": zones.get(c.get("zone_id")),
                    "waste": ", ".join(filter(None, (wt.get(x) for x in c.get("primary_waste_types") or []))),
                    "schedule": sc and sc["name"], "collection_days": sc and sc["weekdays"]})
    return out


# ═════════ Razorpay (orders + AutoPay subscriptions) ═════════
async def _rzp():
    from payment_providers import _rzp_client, rzp_call
    c = _rzp_client()
    if not c:
        raise HTTPException(503, "Online payments are not configured")
    return c, rzp_call


async def _rzp_plan(tid: str, amount_paise: int, s: dict, name: str) -> str:
    period, interval = ("monthly", 1) if s["billing_mode"] == "calendar_month" else ("daily", int(s["billing_cycle_days"]))
    key = f"{amount_paise}:{period}:{interval}"
    hit = await db.membership_rzp_plans.find_one({"tenant_id": tid, "key": key}, {"_id": 0})
    if hit:
        return hit["rzp_plan_id"]
    c, call = await _rzp()
    p = await call(c.plan.create, {"period": period, "interval": interval,
                                   "item": {"name": f"Happiness Club · {name}"[:60], "amount": amount_paise, "currency": "INR"}})
    await db.membership_rzp_plans.insert_one({"tenant_id": tid, "key": key, "rzp_plan_id": p["id"], "created_at": now_iso()})
    return p["id"]


async def _start_autopay(m: dict, cust: dict, first_now: bool) -> dict:
    s = await mc.get_settings(m["tenant_id"])
    _need(s["auto_renew_enabled"], "AutoPay is switched off")
    paise = int(round(float(m["fee"]) * 100))
    _need(paise >= 100, "AutoPay needs a fee of at least ₹1")
    plan_id = await _rzp_plan(m["tenant_id"], paise, s, m["plan_snapshot"]["name"])
    c, call = await _rzp()
    body = {"plan_id": plan_id, "total_count": 120, "customer_notify": 1, "notes": {"membership_id": m["id"], "member_no": m["member_no"]}}
    if not first_now and m.get("expiry_at"):
        body["start_at"] = int(datetime.fromisoformat(m["expiry_at"]).timestamp())
    sub = await call(c.subscription.create, body)
    await db.customer_memberships.update_one({"id": m["id"]}, {"$set": {"autopay": {"rzp_subscription_id": sub["id"], "status": sub.get("status", "created"),
                                                                                 "created_at": now_iso(), "first_now": first_now}}})
    await db.payment_mandates.insert_one({"id": new_id(), "tenant_id": m["tenant_id"], "membership_id": m["id"], "customer_id": m["customer_id"],
                                          "gateway": "razorpay", "rzp_subscription_id": sub["id"], "status": "created", "amount": m["fee"],
                                          "created_at": now_iso()})
    from payment_providers import get_provider
    return {"subscription_id": sub["id"], "key_id": get_provider("razorpay").key_id,
            "prefill": {"name": cust.get("name"), "email": cust.get("email"), "contact": cust.get("phone")}}


async def _cancel_autopay(m: dict):
    sid = (m.get("autopay") or {}).get("rzp_subscription_id")
    if not sid or (m.get("autopay") or {}).get("status") == "cancelled":
        return
    try:
        c, call = await _rzp()
        await call(c.subscription.cancel, sid, {"cancel_at_cycle_end": 0})
    except Exception:  # noqa: BLE001
        pass
    await db.customer_memberships.update_one({"id": m["id"]}, {"$set": {"autopay.status": "cancelled", "auto_renew": False}})
    await db.payment_mandates.update_many({"rzp_subscription_id": sid}, {"$set": {"status": "cancelled", "updated_at": now_iso()}})


async def _order(m: dict, cust: dict, amount: float, purpose: str, extra: Optional[dict] = None) -> dict:
    from payment_providers import get_provider
    provider = get_provider("razorpay")
    if not provider:
        raise HTTPException(503, "Online payments are not configured")
    paise = int(round(amount * 100))
    o = await provider.create_order(amount=paise, currency="INR", meta={"customer_id": cust["id"], "membership_id": m["id"], "purpose": "membership"})
    if not o or not o.get("order_id"):
        raise HTTPException(503, "Couldn't start the payment")
    await db.membership_orders.insert_one({"id": new_id(), "tenant_id": m["tenant_id"], "order_id": o["order_id"], "membership_id": m["id"],
                                           "customer_id": cust["id"], "amount_paise": paise, "purpose": purpose, "extra": extra or {},
                                           "status": "created", "created_at": now_iso()})
    return {"order_id": o["order_id"], "amount": paise, "currency": "INR", "key_id": o.get("key_id"), "demo": o.get("demo", False),
            "prefill": {"name": cust.get("name"), "email": cust.get("email"), "contact": cust.get("phone")}}


async def apply_order(order: dict, payment_id: str, method: Optional[str] = None) -> bool:
    """Idempotent: marks the order paid once and applies join / renew / upgrade."""
    r = await db.membership_orders.find_one_and_update({"order_id": order["order_id"], "status": "created"},
                                                       {"$set": {"status": "paid", "payment_id": payment_id, "paid_at": now_iso()}})
    if not r:
        return False
    m = await db.customer_memberships.find_one({"id": r["membership_id"]}, {"_id": 0})
    amount = r["amount_paise"] / 100
    purpose = r["purpose"]
    kind = {"join": "initial", "renew": "renewal", "upgrade": "upgrade"}[purpose]
    if purpose == "upgrade":
        old = m
        p = await db.membership_plans.find_one({"id": r["extra"]["plan_id"]}, {"_id": 0})
        cust = await db.customers.find_one({"id": old["customer_id"]}, {"_id": 0})
        await _cancel_autopay(old)
        await db.customer_memberships.update_one({"id": old["id"]}, {"$set": {"status": "upgraded", "upgraded_at": now_iso()}})
        await mc.log_hist(old, "upgraded_out", None, plan=p["name"])
        m = await _new_membership(old["tenant_id"], cust, p, mc.list_fee(p), "razorpay", {"id": old["customer_id"], "name": cust.get("name")})
        await db.customer_memberships.update_one({"id": m["id"]}, {"$set": {"upgraded_from": old["id"], "start_at": old.get("start_at")}})
    await mc.record_payment(m, amount, "razorpay", payment_id, kind, note=method or "")
    if purpose == "renew":
        m = await mc.extend_period(m, None, "renewed")
        await mc.notify(m["tenant_id"], m, "payment_ok", amount=amount, dedupe=payment_id)
    else:
        m = await mc.activate(m, None)
        await mc.notify(m["tenant_id"], m, "upgraded" if purpose == "upgrade" else "enrolled", dedupe=m["id"])
    await mc.sync_customer_badge(m)
    return True


async def handle_webhook(event: str, payload: dict) -> bool:
    """Called from the main Razorpay webhook. Returns True when the event belonged to a membership."""
    pl = payload.get("payload") or {}
    pe = (pl.get("payment") or {}).get("entity") or {}
    if event.startswith("subscription."):
        se = (pl.get("subscription") or {}).get("entity") or {}
        m = await db.customer_memberships.find_one({"autopay.rzp_subscription_id": se.get("id")}, {"_id": 0})
        if not m:
            return False
        st = se.get("status")
        await db.customer_memberships.update_one({"id": m["id"]}, {"$set": {"autopay.status": st, "auto_renew": st in ("authenticated", "active")}})
        await db.payment_mandates.update_many({"rzp_subscription_id": se["id"]}, {"$set": {"status": st, "updated_at": now_iso()}})
        if event in ("subscription.authenticated", "subscription.activated"):
            await mc.log_hist(m, "autopay_authorised", None)
            await mc.notify(m["tenant_id"], m, "autopay_ok", dedupe=se["id"])
        if event == "subscription.charged" and pe.get("id"):
            amount = (pe.get("amount") or 0) / 100
            if await mc.record_payment(m, amount, "razorpay_autopay", pe["id"], "initial" if m["status"] == "pending_payment" else "renewal",
                                       note=pe.get("method") or ""):
                m = await (mc.activate(m, None) if m["status"] == "pending_payment" else mc.extend_period(m, None, "auto_renewed"))
                await mc.notify(m["tenant_id"], m, "enrolled" if m.get("history") == [] else "payment_ok", amount=amount, dedupe=pe["id"])
                await mc.sync_customer_badge(m)
        if event in ("subscription.halted", "subscription.pending"):
            await mc.record_payment(m, m["fee"], "razorpay_autopay", f"fail:{se['id']}:{se.get('paid_count')}:{event}", "renewal", status="failed")
            await mc.notify(m["tenant_id"], m, "payment_failed", amount=m["fee"], dedupe=f"{se['id']}:{se.get('paid_count')}")
        return True
    oid = pe.get("order_id") or ((pl.get("order") or {}).get("entity") or {}).get("id")
    if not oid:
        return False
    order = await db.membership_orders.find_one({"order_id": oid}, {"_id": 0})
    if not order:
        return False
    if event in ("payment.captured", "order.paid"):
        amt = pe.get("amount") or ((pl.get("order") or {}).get("entity") or {}).get("amount")
        if amt and int(amt) != int(order["amount_paise"]):
            return True
        await apply_order(order, pe.get("id") or f"order_paid:{oid}", pe.get("method"))
    elif event == "payment.failed":
        m = await db.customer_memberships.find_one({"id": order["membership_id"]}, {"_id": 0})
        await mc.notify(m["tenant_id"], m, "payment_failed", amount=order["amount_paise"] / 100, dedupe=pe.get("id"))
    return True


# ═════════ customer app ═════════
async def _visible_plans(cust: dict) -> list:
    tid = cust["tenant_id"]
    full = await db.customers.find_one({"id": cust["id"]}, {"_id": 0}) or cust
    ov = await mc.overrides_for(tid, cust["id"])
    out = []
    for p in await db.membership_plans.find({"tenant_id": tid, "status": "active", "published": {"$ne": False}, "is_deleted": {"$ne": True}}, {"_id": 0}).sort("tier", 1).to_list(50):
        ok, _ = await mc.eligible(p, full, ov.get(p["id"]))
        if ok:
            out.append({k: p.get(k) for k in ("id", "code", "name", "image_url", "banner_url", "short_desc", "description", "fee", "discounted_fee",
                                              "duration_days", "terms", "tier", "color", "services", "benefits", "autopay_enabled", "manual_enabled",
                                              "tagline", "card_label", "coverage", "badge", "theme", "transferable", "highlights")})
    return out


@router.get("/me/membership")
async def my_membership(cust: dict = Depends(get_current_customer)):
    tid = cust["tenant_id"]
    live = await mc.live_membership(tid, cust["id"])
    s = await mc.get_settings(tid)
    plans = await _visible_plans(cust)
    for p in plans:
        p["list_fee"] = mc.list_fee(p)
        if live and live["status"] in mc.ACTIVE and p["id"] != live["plan_id"]:
            higher = (p.get("tier") or 1) > (live["plan_snapshot"].get("tier") or 1)
            p["switch"] = "upgrade" if higher else ("downgrade" if s["allow_downgrade"] else None)
            p["quote"] = mc.upgrade_quote(live, mc.list_fee(p)) if higher else None
    pays = await db.membership_payments.find({"tenant_id": tid, "customer_id": cust["id"], "status": "paid"},
                                             {"_id": 0, "amount": 1, "created_at": 1, "kind": 1, "method": 1}).sort("created_at", -1).to_list(50)
    used = await db.membership_benefit_usage.find({"customer_id": cust["id"], **({"membership_id": live["id"]} if live else {})},
                                                  {"_id": 0, "label": 1, "at": 1}).sort("at", -1).to_list(50) if live else []
    pub = {k: (live or {}).get(k) for k in ("id", "member_no", "status", "plan_id", "plan_snapshot", "fee", "standard_fee", "start_at",
                                            "expiry_at", "next_renewal_at", "payment_method", "auto_renew", "cancel_at_period_end")} if live else None
    if pub:
        pub["autopay_status"] = ((live.get("autopay") or {}).get("status"))
    return {"membership": pub, "plans": plans, "payments": pays, "benefits_used": used,
            "policy": {k: s[k] for k in ("cancellation_policy", "refund_policy", "auto_renew_enabled", "manual_renew_enabled",
                                         "billing_cycle_days", "billing_mode", "allow_downgrade")}}


@router.get("/me/membership/popup")
async def popup(cust: dict = Depends(get_current_customer)):
    tid = cust["tenant_id"]
    s = await mc.get_settings(tid)
    pp = s["popup"]
    today = mc.ist_now().strftime("%Y-%m-%d")
    if not pp["enabled"] or (pp.get("start") and today < pp["start"]) or (pp.get("end") and today > pp["end"]):
        return {"show": False}
    if await mc.live_membership(tid, cust["id"]):
        return {"show": False}
    plans = await _visible_plans(cust)
    if not plans:
        return {"show": False}
    seen = await db.membership_popup_views.find_one({"tenant_id": tid, "customer_id": cust["id"]}, {"_id": 0}) or {}
    newest = max(p.get("code") or "" for p in plans)
    fresh_plan = newest != seen.get("last_plan_code")
    if not fresh_plan:
        if pp["mode"] == "once" and seen.get("shown_at"):
            return {"show": False}
        if pp["mode"] == "until_dismissed" and seen.get("dismissed_at"):
            return {"show": False}
        if pp["mode"] == "every_n_days" and seen.get("shown_at") and \
                datetime.fromisoformat(seen["shown_at"]) > datetime.now(timezone.utc) - timedelta(days=int(pp["every_days"])):
            return {"show": False}
    full = await db.customers.find_one({"id": cust["id"]}, {"_id": 0, "primary_waste_types": 1}) or {}
    body = next((pp["by_waste"][w] for w in full.get("primary_waste_types") or [] if (pp.get("by_waste") or {}).get(w)), None) \
        or next((p.get("popup_message") for p in plans if p.get("popup_message")), None) or pp["body"]
    min_fee = min(mc.list_fee(p) for p in plans)
    return {"show": True, "plan_code": newest, "title": pp["title"], "body": body.replace("{min_fee}", f"{min_fee:g}"), "min_fee": min_fee,
            "plan_id": plans[0]["id"], "image_url": plans[0].get("banner_url") or plans[0].get("image_url")}


class SeenIn(BaseModel):
    plan_code: str = Field("", max_length=60)


@router.post("/me/membership/popup/seen")
async def popup_seen(body: SeenIn, cust: dict = Depends(get_current_customer)):
    await db.membership_popup_views.update_one({"tenant_id": cust["tenant_id"], "customer_id": cust["id"]},
                                               {"$set": {"shown_at": now_iso(), "last_plan_code": body.plan_code}, "$inc": {"count": 1}}, upsert=True)
    return {"ok": True}


@router.post("/me/membership/popup/dismiss")
async def dismiss_popup(cust: dict = Depends(get_current_customer)):
    await db.membership_popup_views.update_one({"tenant_id": cust["tenant_id"], "customer_id": cust["id"]},
                                               {"$set": {"dismissed_at": now_iso()}}, upsert=True)
    return {"ok": True}


class JoinIn(BaseModel):
    plan_id: str
    method: Literal["autopay", "manual"]
    accept_terms: bool


@router.post("/me/membership/join")
async def join(body: JoinIn, cust: dict = Depends(get_current_customer)):
    tid = cust["tenant_id"]
    _need(body.accept_terms, "Please accept the membership terms")
    p = await _plan(tid, body.plan_id)
    _need(p["status"] == "active" and mc.is_published(p), "This plan isn't open for joining")
    full = await db.customers.find_one({"id": cust["id"]}, {"_id": 0})
    ok, why = await mc.eligible(p, full, (await mc.overrides_for(tid, cust["id"])).get(p["id"]))
    if not ok:
        raise HTTPException(403, f"This plan isn't available for your account ({why})")
    live = await mc.live_membership(tid, cust["id"])
    _need(not live or live["status"] == "pending_payment", "You already have a membership — use Upgrade instead")
    _need(p.get("autopay_enabled" if body.method == "autopay" else "manual_enabled", True), "This payment option isn't available for this plan")
    await _capacity_ok(tid, p)
    if live and (live["plan_id"] != p["id"] or live.get("payment_method") != ("razorpay_autopay" if body.method == "autopay" else "razorpay")):
        await _cancel_autopay(live)
        await db.customer_memberships.update_one({"id": live["id"]}, {"$set": {"status": "cancelled", "cancelled_at": now_iso(), "note": "replaced before payment"}})
        live = None
    m = live or await _new_membership(tid, full, p, mc.list_fee(p), "razorpay_autopay" if body.method == "autopay" else "razorpay",
                                      {"id": cust["id"], "name": cust.get("name")})
    if m["fee"] <= 0:
        m = await mc.activate(m, None)
        await mc.sync_customer_badge(m)
        return {"activated": True, "membership_id": m["id"]}
    await mc.log_hist(m, "join_started", None, method=body.method)
    if body.method == "autopay":
        return {"membership_id": m["id"], "mode": "autopay", **await _start_autopay(m, full, first_now=True)}
    return {"membership_id": m["id"], "mode": "order", **await _order(m, full, float(m["fee"]), "join")}


class VerifyIn(BaseModel):
    membership_id: str
    razorpay_payment_id: str
    razorpay_signature: str
    razorpay_order_id: Optional[str] = None
    razorpay_subscription_id: Optional[str] = None


@router.post("/me/membership/verify")
async def verify(body: VerifyIn, cust: dict = Depends(get_current_customer)):
    m = await db.customer_memberships.find_one({"id": body.membership_id, "customer_id": cust["id"], "tenant_id": cust["tenant_id"]}, {"_id": 0})
    _need(m, "Membership not found")
    c, call = await _rzp()
    if body.razorpay_subscription_id:
        _need((m.get("autopay") or {}).get("rzp_subscription_id") == body.razorpay_subscription_id, "Subscription mismatch")
        try:
            c.utility.verify_subscription_payment_signature({"razorpay_subscription_id": body.razorpay_subscription_id,
                                                             "razorpay_payment_id": body.razorpay_payment_id,
                                                             "razorpay_signature": body.razorpay_signature})
        except Exception:  # noqa: BLE001
            raise HTTPException(400, "Payment signature verification failed") from None
        pay = await call(c.payment.fetch, body.razorpay_payment_id)
        await db.customer_memberships.update_one({"id": m["id"]}, {"$set": {"autopay.status": "authenticated", "auto_renew": True}})
        await mc.log_hist(m, "autopay_authorised", None)
        await mc.notify(m["tenant_id"], m, "autopay_ok", dedupe=body.razorpay_subscription_id)
        if m["status"] == "pending_payment" and pay.get("status") in ("captured", "authorized") and int(pay.get("amount") or 0) >= int(round(m["fee"] * 100)):
            if await mc.record_payment(m, pay["amount"] / 100, "razorpay_autopay", body.razorpay_payment_id, "initial", note=pay.get("method") or ""):
                m = await mc.activate(m, None)
                await mc.notify(m["tenant_id"], m, "enrolled", dedupe=m["id"])
        await mc.sync_customer_badge(m)
        return {"ok": True, "status": m["status"]}
    order = await db.membership_orders.find_one({"order_id": body.razorpay_order_id, "membership_id": m["id"]}, {"_id": 0})
    _need(order, "Order not found")
    from payment_providers import get_provider
    from me_service_requests_routes import _cross_check_payment
    provider = get_provider("razorpay")
    _need(provider.verify_payment_signature({"razorpay_order_id": body.razorpay_order_id, "razorpay_payment_id": body.razorpay_payment_id,
                                             "razorpay_signature": body.razorpay_signature}), "Payment signature verification failed")
    pay = await _cross_check_payment(provider, body.razorpay_payment_id, body.razorpay_order_id, order["amount_paise"])
    await apply_order(order, body.razorpay_payment_id, (pay or {}).get("method"))
    fresh = await mc.live_membership(cust["tenant_id"], cust["id"])
    return {"ok": True, "status": (fresh or {}).get("status")}


class PlanPick(BaseModel):
    plan_id: str


@router.post("/me/membership/upgrade")
async def upgrade(body: PlanPick, cust: dict = Depends(get_current_customer)):
    tid = cust["tenant_id"]
    live = await mc.live_membership(tid, cust["id"])
    _need(live and live["status"] in mc.ACTIVE, "You need an active membership to upgrade")
    p = await _plan(tid, body.plan_id)
    _need(p["status"] == "active" and mc.is_published(p) and p["id"] != live["plan_id"], "Pick a different active plan")
    full = await db.customers.find_one({"id": cust["id"]}, {"_id": 0})
    ok, why = await mc.eligible(p, full, (await mc.overrides_for(tid, cust["id"])).get(p["id"]))
    if not ok:
        raise HTTPException(403, f"This plan isn't available for your account ({why})")
    s = await mc.get_settings(tid)
    higher = (p.get("tier") or 1) > (live["plan_snapshot"].get("tier") or 1)
    _need(higher or s["allow_downgrade"], "Downgrades aren't available")
    await _capacity_ok(tid, p)
    q = mc.upgrade_quote(live, mc.list_fee(p)) if higher else {"payable": 0.0, "credit": 0.0, "new_fee": mc.list_fee(p)}
    if q["payable"] <= 0:
        await db.membership_orders.insert_one({"id": new_id(), "tenant_id": tid, "order_id": f"free:{new_id()}", "membership_id": live["id"],
                                               "customer_id": cust["id"], "amount_paise": 0, "purpose": "upgrade", "extra": {"plan_id": p["id"]},
                                               "status": "created", "created_at": now_iso()})
        o = await db.membership_orders.find_one({"membership_id": live["id"], "amount_paise": 0, "status": "created"}, {"_id": 0}, sort=[("created_at", -1)])
        await apply_order(o, o["order_id"])
        return {"activated": True, "quote": q}
    return {"mode": "order", "membership_id": live["id"], "quote": q, **await _order(live, full, q["payable"], "upgrade", {"plan_id": p["id"]})}


@router.post("/me/membership/renew")
async def renew(cust: dict = Depends(get_current_customer)):
    tid = cust["tenant_id"]
    s = await mc.get_settings(tid)
    _need(s["manual_renew_enabled"], "Manual renewal is switched off")
    live = await mc.live_membership(tid, cust["id"])
    _need(live and live["status"] in mc.ACTIVE, "No active membership to renew")
    _need(not live.get("cancel_at_period_end"), "This membership is set to end at expiry")
    full = await db.customers.find_one({"id": cust["id"]}, {"_id": 0})
    return {"mode": "order", "membership_id": live["id"], **await _order(live, full, float(live["fee"]), "renew")}


class AutoPayIn(BaseModel):
    action: Literal["setup", "cancel"]


@router.post("/me/membership/autopay")
async def autopay(body: AutoPayIn, cust: dict = Depends(get_current_customer)):
    live = await mc.live_membership(cust["tenant_id"], cust["id"])
    _need(live and live["status"] in mc.ACTIVE, "No active membership")
    if body.action == "cancel":
        await _cancel_autopay(live)
        await mc.log_hist(live, "autopay_cancelled", {"id": cust["id"], "name": cust.get("name")})
        return {"ok": True}
    _need(not live.get("cancel_at_period_end"), "This membership is set to end at expiry")
    _need((live.get("autopay") or {}).get("status") not in ("authenticated", "active"), "AutoPay is already on")
    full = await db.customers.find_one({"id": cust["id"]}, {"_id": 0})
    return {"mode": "autopay", "membership_id": live["id"], **await _start_autopay(live, full, first_now=False)}


class CancelIn(BaseModel):
    reason: Optional[str] = Field(None, max_length=300)


@router.post("/me/membership/cancel")
async def cancel(body: CancelIn, cust: dict = Depends(get_current_customer)):
    live = await mc.live_membership(cust["tenant_id"], cust["id"])
    _need(live, "No membership to cancel")
    await _cancel_autopay(live)
    actor = {"id": cust["id"], "name": cust.get("name")}
    if live["status"] == "pending_payment":
        await db.customer_memberships.update_one({"id": live["id"]}, {"$set": {"status": "cancelled", "cancelled_at": now_iso()}})
    else:
        await db.customer_memberships.update_one({"id": live["id"]}, {"$set": {"cancel_at_period_end": True, "auto_renew": False,
                                                                             "cancel_reason": body.reason}})
    await mc.log_hist(live, "cancel_requested", actor, body.reason or "")
    await mc.notify(cust["tenant_id"], live, "cancelled", dedupe=live["id"])
    m = await db.customer_memberships.find_one({"id": live["id"]}, {"_id": 0})
    await mc.sync_customer_badge(m)
    return {"ok": True, "status": m["status"], "benefits_until": m.get("expiry_at")}
