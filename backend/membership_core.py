"""Rescigo Happiness Club — membership plans, eligibility, lifecycle, payments, notifications and member collection schedules."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from core import db, new_id, now_iso, audit

log = logging.getLogger("rescigo.membership")
IST = timezone(timedelta(hours=5, minutes=30))
LIVE = ("pending_payment", "active", "grace", "suspended")
ACTIVE = ("active", "grace")

NOTIFY = {
    "plan_published": ("New membership published", "Introducing {plan}!", "Exclusive member benefits are now available for you. Explore Rescigo Happiness Club."),
    "enrolled": ("Enrollment successful", "Welcome to {plan}!", "Your membership {member_no} is active until {expiry}. Enjoy your benefits."),
    "autopay_ok": ("AutoPay authorised", "AutoPay is set up", "Your {plan} membership will renew automatically on {renewal}."),
    "renewal_upcoming": ("Upcoming renewal", "Your membership renews soon", "{plan} renews on {renewal} for ₹{amount}."),
    "payment_ok": ("Payment successful", "Payment received — ₹{amount}", "Thank you! {plan} is active until {expiry}."),
    "payment_failed": ("Payment failed", "Membership payment failed", "We couldn't collect ₹{amount} for {plan}. Please pay to keep your benefits."),
    "expired": ("Membership expired", "Your membership has expired", "{plan} expired on {expiry}. Renew to continue your benefits."),
    "upgraded": ("Membership upgraded", "Upgraded to {plan}!", "Your new benefits are active until {expiry}."),
    "cancelled": ("Membership cancelled", "Membership cancelled", "{plan} has been cancelled. You can rejoin any time."),
    "benefits_added": ("New benefits added", "New benefits in {plan}", "{message}"),
    "schedule_assigned": ("Collection schedule assigned", "Your member collection day is set", "{message}"),
    "collection_reminder": ("Collection reminder", "Collection tomorrow", "Your member collection is on {date}. Please keep your waste ready."),
    "collection_rescheduled": ("Collection rescheduled", "Collection day changed", "{message}"),
}

SETTINGS_DEFAULT = {
    "billing_cycle_days": 30, "billing_mode": "days", "activation": "on_payment", "reminder_days": 3, "retry_count": 3,
    "grace_days": 5, "expiry_action": "expire", "auto_renew_enabled": True, "manual_renew_enabled": True,
    "allow_downgrade": False, "proration": "credit_remaining", "benefit_policy": "new_members_only",
    "cancellation_policy": "You can cancel any time. Benefits continue until the end of the paid period.",
    "refund_policy": "Membership fees are non-refundable once the period has started, unless required by law.",
    "popup": {"enabled": True, "mode": "every_n_days", "every_days": 7, "start": None, "end": None,
              "title": "Introducing Rescigo Happiness Club!",
              "body": "Make everyday healthcare and hygiene services more convenient. Enjoy exclusive membership benefits starting at ₹{min_fee}.",
              "by_waste": {}},
    "notifications": {k: {"enabled": True, "whatsapp": False, "title": v[1], "body": v[2]} for k, v in NOTIFY.items()},
    "schedule_lookahead_days": 7,
}


class _Safe(dict):
    def __missing__(self, k):
        return ""


async def get_settings(tid: str) -> dict:
    doc = await db.membership_settings.find_one({"tenant_id": tid}, {"_id": 0}) or {}
    out = {**SETTINGS_DEFAULT, **{k: v for k, v in doc.items() if k in SETTINGS_DEFAULT}}
    out["popup"] = {**SETTINGS_DEFAULT["popup"], **(doc.get("popup") or {})}
    out["notifications"] = {k: {**SETTINGS_DEFAULT["notifications"][k], **((doc.get("notifications") or {}).get(k) or {})}
                            for k in NOTIFY}
    return out


def ist_now() -> datetime:
    return datetime.now(IST)


def period_end(start: datetime, s: dict, days: Optional[int] = None) -> datetime:
    """30-day default: activation 19 Dec → valid through 17 Jan, renews 18 Jan (day 30)."""
    if days:
        return start + timedelta(days=int(days))
    if s["billing_mode"] == "calendar_month":
        m, y = start.month + 1, start.year
        if m > 12:
            m, y = 1, y + 1
        day = min(start.day, [31, 29 if y % 4 == 0 else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1])
        return start.replace(year=y, month=m, day=day)
    return start + timedelta(days=int(s["billing_cycle_days"]))


async def next_seq(tid: str, key: str, prefix: str, width: int = 5) -> str:
    r = await db.counters.find_one_and_update({"_id": f"{key}_{tid}"}, {"$inc": {"seq": 1}}, upsert=True, return_document=True)
    return f"{prefix}{int(r['seq']):0{width}d}"


# ─── eligibility ───
async def _zone_wards(tid: str, zone_ids: list) -> set:
    if not zone_ids:
        return set()
    return {w["ward_id"] async for w in db.health_zone_wards.find({"tenant_id": tid, "zone_id": {"$in": zone_ids}}, {"_id": 0, "ward_id": 1})}


async def eligible(plan: dict, cust: dict, override: Optional[bool] = None) -> tuple:
    """(ok, reason). Admin per-customer override wins; exclusions next; then every configured filter must match."""
    if override is not None:
        return (override, "Admin override")
    t = plan.get("targeting") or {}
    cid = cust.get("id")
    if cid in (t.get("exclude_customer_ids") or []):
        return (False, "Excluded by admin")
    if cid in (t.get("include_customer_ids") or []):
        return (True, "Selected customer")
    if t.get("only_selected"):
        return (False, "Only selected customers")
    wt = t.get("waste_type_ids") or []
    if wt:
        mine = set(cust.get("primary_waste_types") or [])
        hit = mine.issuperset(wt) if t.get("waste_match") == "all" else bool(mine & set(wt))
        if not hit:
            return (False, "Primary waste category not included")
    for key, field in (("ward_ids", "ward_id"), ("lsgd_ids", "lsgd_id"), ("district_ids", "district_id"), ("state_ids", "state_id"), ("package_ids", "package_id")):
        if t.get(key) and cust.get(field) not in t[key]:
            return (False, f"{key.split('_')[0].title()} not included")
    if t.get("zone_ids"):
        if cust.get("zone_id") not in t["zone_ids"] and cust.get("ward_id") not in await _zone_wards(cust["tenant_id"], t["zone_ids"]):
            return (False, "Health zone not included")
    if t.get("customer_types") and (cust.get("customer_type") or "").lower() not in [x.lower() for x in t["customer_types"]]:
        return (False, "Customer type not included")
    kind = t.get("customer_kind") or "all"
    if kind != "all":
        try:
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(cust.get("created_at") or cust.get("registered_at"))).days
        except (TypeError, ValueError):
            age = 9999
        new = age <= int(t.get("new_within_days") or 30)
        if (kind == "new") != new:
            return (False, "Only for new customers" if kind == "new" else "Only for existing customers")
    return (True, "Eligible")


async def overrides_for(tid: str, cid: str) -> dict:
    return {o["plan_id"]: o["allow"] async for o in db.membership_eligibility_overrides.find(
        {"tenant_id": tid, "customer_id": cid, "allow": {"$ne": None}}, {"_id": 0})}


async def eligibility_query(plan: dict) -> dict:
    """Mongo prefilter for counting/bulk (exact check still runs per customer)."""
    t = plan.get("targeting") or {}
    q = {"tenant_id": plan["tenant_id"], "deleted_at": None, "status": {"$nin": ["deleted", "rejected"]}}
    if t.get("only_selected"):
        q["id"] = {"$in": t.get("include_customer_ids") or []}
        return q
    if t.get("waste_type_ids"):
        q["primary_waste_types"] = {"$all" if t.get("waste_match") == "all" else "$in": t["waste_type_ids"]}
    for key, field in (("ward_ids", "ward_id"), ("lsgd_ids", "lsgd_id"), ("district_ids", "district_id"), ("state_ids", "state_id"), ("package_ids", "package_id")):
        if t.get(key):
            q[field] = {"$in": t[key]}
    if t.get("zone_ids"):
        q["$or"] = [{"zone_id": {"$in": t["zone_ids"]}}, {"ward_id": {"$in": list(await _zone_wards(plan["tenant_id"], t["zone_ids"]))}}]
    if t.get("exclude_customer_ids"):
        q["id"] = {"$nin": t["exclude_customer_ids"]}
    return q


# ─── lifecycle ───
def snapshot(plan: dict) -> dict:
    return {k: plan.get(k) for k in ("id", "code", "name", "fee", "discounted_fee", "duration_days", "benefits", "services", "terms",
                                     "tier", "image_url", "color", "short_desc", "version", "tagline", "card_label", "coverage",
                                     "badge", "theme", "transferable", "highlights")}


def is_published(plan: dict) -> bool:
    return plan.get("published", True) is not False


def list_fee(plan: dict) -> float:
    d = plan.get("discounted_fee")
    return float(d if d not in (None, "") and float(d) > 0 else plan.get("fee") or 0)


async def live_membership(tid: str, cid: str) -> Optional[dict]:
    return await db.customer_memberships.find_one({"tenant_id": tid, "customer_id": cid, "status": {"$in": list(LIVE)}}, {"_id": 0},
                                                  sort=[("created_at", -1)])


async def log_hist(m: dict, action: str, actor: Optional[dict], note: str = "", **extra):
    entry = {"at": now_iso(), "action": action, "by": (actor or {}).get("id"), "by_name": (actor or {}).get("name") or "system",
             "note": note, **extra}
    await db.customer_memberships.update_one({"id": m["id"]}, {"$push": {"history": entry}})
    await db.membership_audit_logs.insert_one({"id": new_id(), "tenant_id": m["tenant_id"], "membership_id": m["id"],
                                               "customer_id": m["customer_id"], **entry})
    if actor and actor.get("role"):
        await audit(m["tenant_id"], actor["id"], f"membership.{action}", m["id"], meta={"note": note, **extra})


async def record_payment(m: dict, amount: float, method: str, ref: str, kind: str, actor: Optional[dict] = None,
                         status: str = "paid", note: str = "", period_start=None, period_end_=None) -> Optional[dict]:
    """Insert-only payment row; gateway ref is unique so retries/webhooks never double-count."""
    from pymongo.errors import DuplicateKeyError
    doc = {"id": new_id(), "tenant_id": m["tenant_id"], "membership_id": m["id"], "member_no": m.get("member_no"),
           "customer_id": m["customer_id"], "customer_name": m.get("customer_name"), "plan_id": m.get("plan_id"),
           "plan_name": (m.get("plan_snapshot") or {}).get("name"), "standard_amount": m.get("standard_fee"),
           "amount": round(float(amount), 2), "discount": round(max(0.0, float(m.get("standard_fee") or 0) - float(amount)), 2),
           "method": method, "gateway_ref": ref, "status": status, "kind": kind, "note": note,
           "period_start": period_start, "period_end": period_end_, "recorded_by": (actor or {}).get("id"),
           "recorded_by_name": (actor or {}).get("name"), "created_at": now_iso()}
    try:
        await db.membership_payments.insert_one(dict(doc))
    except DuplicateKeyError:
        return None
    return doc


async def activate(m: dict, actor: Optional[dict], start: Optional[datetime] = None, days: Optional[int] = None, note: str = "") -> dict:
    s = await get_settings(m["tenant_id"])
    start = start or ist_now()
    end = period_end(start, s, days or (m.get("plan_snapshot") or {}).get("duration_days"))
    patch = {"status": "active", "start_at": m.get("start_at") or start.isoformat(), "period_start": start.isoformat(),
             "expiry_at": end.isoformat(), "next_renewal_at": end.isoformat(), "activated_at": m.get("activated_at") or now_iso(),
             "updated_at": now_iso(), "reminded_for": None, "retries": 0}
    await db.customer_memberships.update_one({"id": m["id"]}, {"$set": patch})
    m.update(patch)
    await log_hist(m, "activated", actor, note, expiry=end.isoformat())
    return m


async def extend_period(m: dict, actor: Optional[dict], note: str = "renewed", days: Optional[int] = None) -> dict:
    s = await get_settings(m["tenant_id"])
    now = ist_now()
    base = max(now, datetime.fromisoformat(m["expiry_at"])) if m.get("expiry_at") else now
    end = period_end(base, s, days or (None if m.get("status") else None))
    patch = {"status": "active", "expiry_at": end.isoformat(), "next_renewal_at": end.isoformat(), "period_start": base.isoformat(),
             "updated_at": now_iso(), "reminded_for": None, "retries": 0}
    await db.customer_memberships.update_one({"id": m["id"]}, {"$set": patch})
    m.update(patch)
    await log_hist(m, note, actor, expiry=end.isoformat())
    return m


def upgrade_quote(m: dict, new_fee: float) -> dict:
    """Credit the unused part of the current paid period against the new plan's fee."""
    now = ist_now()
    try:
        start, end = datetime.fromisoformat(m["period_start"]), datetime.fromisoformat(m["expiry_at"])
        total = max(1.0, (end - start).total_seconds())
        left = max(0.0, (end - now).total_seconds())
    except (KeyError, TypeError, ValueError):
        total, left = 1.0, 0.0
    paid = float(m.get("fee") or 0) if m.get("payment_method") != "complimentary" else 0.0
    credit = round(paid * left / total, 2)
    return {"new_fee": round(new_fee, 2), "credit": credit, "payable": round(max(0.0, new_fee - credit), 2)}


async def notify(tid: str, m_or_cust: dict, key: str, **v):
    from customer_alerts import notify_customer
    s = await get_settings(tid)
    ev = s["notifications"].get(key)
    cid = m_or_cust.get("customer_id") or m_or_cust.get("id")
    if not ev or not ev["enabled"] or not cid:
        return
    snap = m_or_cust.get("plan_snapshot") or {}
    vals = _Safe(**{**v, "plan": snap.get("name") or v.get("plan", "Happiness Club"), "member_no": m_or_cust.get("member_no", ""),
                    "expiry": _d(m_or_cust.get("expiry_at")), "renewal": _d(m_or_cust.get("next_renewal_at")),
                    "amount": v.get("amount", m_or_cust.get("fee", ""))})
    title, body = ev["title"].format_map(vals), ev["body"].format_map(vals)
    try:
        await notify_customer(tenant_id=tid, customer_id=cid, event="membership_update",
                              dedupe_key=f"mem:{key}:{m_or_cust.get('id')}:{v.get('dedupe', now_iso()[:16])}",
                              link="/me/membership", ref_type="membership", ref_id=m_or_cust.get("id"),
                              custom_title=title, custom_body=body, important=key in ("payment_failed", "expired"))
    except Exception as e:  # noqa: BLE001
        log.warning("membership notify %s: %s", key, e)
    if ev.get("whatsapp"):
        from whatsapp_core import fire_event
        cust = await db.customers.find_one({"id": cid, "tenant_id": tid}, {"_id": 0}) or {}
        await fire_event(tid, "membership", cust, {"membership_event": ev["title"].format_map(vals), "plan_name": vals["plan"],
                                                   "member_no": vals["member_no"], "amount": str(vals["amount"]),
                                                   "expiry_date": vals["expiry"], "message": body}, dedupe=f"mem:{key}:{m_or_cust.get('id')}")


def _d(iso) -> str:
    try:
        return datetime.fromisoformat(str(iso)).astimezone(IST).strftime("%d %b %Y")
    except (TypeError, ValueError):
        return ""


# ─── daily jobs: reminders, grace/expiry, member schedules ───
async def lifecycle_tick():
    now = ist_now()
    for tid in await db.customer_memberships.distinct("tenant_id", {"status": {"$in": list(ACTIVE)}}):
        s = await get_settings(tid)
        async for m in db.customer_memberships.find({"tenant_id": tid, "status": {"$in": list(ACTIVE)}}, {"_id": 0}):
            try:
                exp = datetime.fromisoformat(m["expiry_at"])
            except (KeyError, TypeError, ValueError):
                continue
            days_left = (exp - now).total_seconds() / 86400
            if 0 < days_left <= s["reminder_days"] and m.get("reminded_for") != m["expiry_at"]:
                await db.customer_memberships.update_one({"id": m["id"]}, {"$set": {"reminded_for": m["expiry_at"]}})
                await notify(tid, m, "renewal_upcoming", amount=m.get("fee"), dedupe=m["expiry_at"])
            if days_left <= 0 and m["status"] == "active" and not (m.get("autopay") or {}).get("status") == "active":
                if s["grace_days"] > 0 and not m.get("cancel_at_period_end"):
                    await db.customer_memberships.update_one({"id": m["id"]}, {"$set": {"status": "grace", "grace_until": (exp + timedelta(days=s["grace_days"])).isoformat()}})
                    await log_hist(m, "grace_started", None)
                else:
                    await _expire(m)
            elif m["status"] == "grace" and now >= datetime.fromisoformat(m.get("grace_until") or m["expiry_at"]):
                await _expire(m)
            elif days_left <= -max(1, s["grace_days"]) and m["status"] == "active":
                await _expire(m)


async def _expire(m: dict):
    st = "cancelled" if m.get("cancel_at_period_end") else "expired"
    await db.customer_memberships.update_one({"id": m["id"]}, {"$set": {"status": st, f"{st}_at": now_iso()}})
    await db.customers.update_one({"id": m["customer_id"]}, {"$unset": {"membership": ""}})
    await log_hist(m, st, None)
    if st == "expired":
        await notify(m["tenant_id"], m, "expired", dedupe=m.get("expiry_at"))


async def sync_customer_badge(m: dict):
    """Denormalised chip on the customer for lists/route planning; source of truth stays customer_memberships."""
    if m.get("status") in LIVE:
        await db.customers.update_one({"id": m["customer_id"]}, {"$set": {"membership": {
            "id": m["id"], "plan_id": m.get("plan_id"), "plan_name": (m.get("plan_snapshot") or {}).get("name"),
            "status": m["status"], "expiry_at": m.get("expiry_at")}}})
    else:
        await db.customers.update_one({"id": m["customer_id"]}, {"$unset": {"membership": ""}})


async def _loop():
    from customer_alerts import _lock
    await asyncio.sleep(60)
    while True:
        try:
            if await _lock("membership_tick", 3000):
                await lifecycle_tick()
                from membership_schedule import generate_all
                await generate_all()
        except Exception as e:  # noqa: BLE001
            log.warning("membership tick failed: %s", e)
        await asyncio.sleep(3600)


async def ensure_indexes():
    await db.membership_payments.create_index("gateway_ref", unique=True, partialFilterExpression={"gateway_ref": {"$type": "string"}})
    await db.customer_memberships.create_index([("tenant_id", 1), ("customer_id", 1), ("status", 1)])
    await db.membership_plans.create_index([("tenant_id", 1), ("code", 1)], unique=True)


def start():
    loop = asyncio.get_event_loop()
    loop.create_task(ensure_indexes())
    loop.create_task(_loop())
