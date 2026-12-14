"""Automated Management Reports · engine (snapshots, revisions, idempotent schedule, delivery queue) + API."""
from __future__ import annotations

import asyncio
import hmac
import logging
import os
from datetime import datetime, time, timedelta, timezone
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, EmailStr, Field
from pymongo.errors import DuplicateKeyError

import mgmt_report_metrics2  # noqa: F401  — registers the remaining modules
from core import audit, db, new_id, require_roles
from mgmt_email import EmailError, send_email
from mgmt_report_ai import analyse
from mgmt_report_core import DEFINITIONS, DEFINITIONS_VERSION, REGISTRY, build_periods, section
from mgmt_report_metrics import load_ctx
from mgmt_report_metrics2 import alerts as build_alerts
from mgmt_report_render import EXEC, all_kpis, render_csv, render_html, render_pdf
from payment_summary import IST

log = logging.getLogger(__name__)
router = APIRouter(prefix="/mgmt-reports", tags=["mgmt-reports"])
cron_router = APIRouter(tags=["mgmt-reports"])
VIEW = require_roles("superadmin", "admin")
ADMIN = require_roles("superadmin")
Kind = Literal["morning", "evening"]
BACKOFF = [2, 10, 30]
MAX_ATTEMPTS = 4
_BG: set = set()


def _bg(coro):
    t = asyncio.create_task(coro)
    _BG.add(t)
    t.add_done_callback(_BG.discard)


def _now():
    return datetime.now(IST)


def _iso(d=None):
    return (d or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()


# ───────────── settings ─────────────
def _defaults(tid):
    return {"tenant_id": tid, "morning_enabled": True, "evening_enabled": True, "morning_time": "08:00", "evening_time": "18:00",
            "recipients": ["hello.reactdm@gmail.com", "mankelofficial@gmail.com"], "modules": {k: True for k, _, _ in REGISTRY},
            "ai_enabled": True, "ai_focus": "", "attach_pdf": True, "attach_csv": False,
            "base_url": (os.environ.get("PUBLIC_APP_URL") or "").rstrip("/")}


async def get_settings(tid):
    s = await db.mgmt_report_settings.find_one({"tenant_id": tid}, {"_id": 0})
    if not s:
        s = _defaults(tid)
        await db.mgmt_report_settings.update_one({"tenant_id": tid}, {"$setOnInsert": s}, upsert=True)
    return {**_defaults(tid), **s, "modules": {**_defaults(tid)["modules"], **(s.get("modules") or {})}}


class SettingsIn(BaseModel):
    morning_enabled: bool
    evening_enabled: bool
    morning_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    evening_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    recipients: List[EmailStr] = Field(min_length=1, max_length=10)
    modules: dict
    ai_enabled: bool
    ai_focus: str = Field("", max_length=300)
    attach_pdf: bool
    attach_csv: bool
    base_url: str = Field(pattern=r"^https://[A-Za-z0-9.-]+(:\d+)?/?$")


# ───────────── generation ─────────────
def _cutoff(kind, now, s):
    hh, mm = map(int, s[f"{kind}_time"].split(":"))
    sched = datetime.combine(now.date(), time(hh, mm), tzinfo=IST)
    cutoff = datetime.combine(now.date(), time(0), tzinfo=IST) if kind == "morning" else sched
    return sched, cutoff


async def generate(tid, kind, trigger, actor=None, preview=False, now=None, settings=None):
    s = settings or await get_settings(tid)
    now = (now or _now()).astimezone(IST)
    extracted = _now()
    P = build_periods(kind, now)
    c = await load_ctx(tid, P, now, s["base_url"])
    sections, disabled = [], []
    for key, title, fn in REGISTRY:
        if not s["modules"].get(key, True):
            disabled.append(title)
            continue
        try:
            sec = await fn(c)
        except Exception as ex:  # noqa: BLE001
            log.exception("mgmt module %s failed", key)
            sec = section(key, title, warnings=[f"Section could not be computed: {str(ex)[:160]}"])
        c.warnings += [f"{title}: {w}" for w in sec["warnings"]]
        sections.append(sec)
        await asyncio.sleep(0)
    period_date = P["day"].lo
    sched, cutoff = _cutoff(kind, now, s)
    rep = {"id": new_id(), "tenant_id": tid, "kind": kind, "period_date": period_date, "trigger": trigger, "preview": preview,
           "provisional": kind == "evening", "scheduled_for": sched.isoformat(), "scheduled_cutoff": cutoff.isoformat(),
           "period_end": P["day"].end.isoformat(), "extracted_at": extracted.isoformat(), "generated_at": None,
           "definitions_version": DEFINITIONS_VERSION, "definitions": DEFINITIONS, "periods": {k: p.as_dict() for k, p in P.items()},
           "sections": sections, "alerts": build_alerts(c), "warnings": c.warnings, "disabled_modules": disabled,
           "base_url": s["base_url"], "actor": actor, "status": "ready"}
    head = {k: v.get("now", v.get("day")) for k, v in all_kpis(rep).items() if k in EXEC}
    rep["headline"] = head
    prev = None if preview else await db.mgmt_reports.find_one({"tenant_id": tid, "kind": kind, "period_date": period_date, "preview": False},
                                                                {"_id": 0, "id": 1, "revision": 1, "headline": 1}, sort=[("revision", -1)])
    changes = [{"metric": k, "before": (prev or {}).get("headline", {}).get(k), "after": v}
               for k, v in head.items() if prev and prev.get("headline", {}).get(k) != v]
    if trigger == "revision_check" and (not prev or not changes):
        return None
    rep.update(revision=(prev["revision"] + 1) if prev else 1, revised=bool(prev), supersedes=(prev or {}).get("id"), changes=changes)
    rep["ai"] = await analyse(rep, s.get("ai_focus", "")) if s.get("ai_enabled") else {"status": "disabled", "reason": "AI insights are switched off"}
    rep["generated_at"] = _now().isoformat()
    if preview:
        rep["expire_at"] = datetime.now(timezone.utc) + timedelta(days=7)
    rep["html"] = render_html(rep)
    for _ in range(3):
        try:
            await db.mgmt_reports.insert_one({**rep})
            break
        except DuplicateKeyError:
            if preview:
                raise
            rep["revision"] += 1
    await audit(tid, (actor or {}).get("id", "system"), f"mgmt_report.generated.{kind}", rep["id"],
                {"period_date": period_date, "revision": rep["revision"], "trigger": trigger, "preview": preview})
    return rep


# ───────────── delivery queue ─────────────
async def enqueue(rep, recipients, tag=""):
    for r in recipients:
        try:
            await db.mgmt_report_deliveries.insert_one({
                "_id": f"{rep['id']}:{r.lower()}{tag}", "id": new_id(), "tenant_id": rep["tenant_id"], "report_id": rep["id"],
                "recipient": r.lower(), "status": "queued", "attempts": 0, "next_at": _iso(), "created_at": _iso(), "log": []})
        except DuplicateKeyError:
            pass  # idempotent — already queued for this report + recipient
    _bg(process_queue())


def _subject(rep):
    name = "Morning Management Report" if rep["kind"] == "morning" else "Evening Management Debrief (provisional)"
    return f"Rescigo Health · {name} · {rep['period_date']}" + (f" · revision {rep['revision']}" if rep.get("revision", 1) > 1 else "")


_QLOCK = asyncio.Lock()


async def process_queue():
    if _QLOCK.locked():
        return
    async with _QLOCK:
        stale = _iso(datetime.now(timezone.utc) - timedelta(minutes=10))
        await db.mgmt_report_deliveries.update_many({"status": "sending", "claimed_at": {"$lt": stale}},
                                                    {"$set": {"status": "retrying", "next_at": _iso()}})
        while True:
            d = await db.mgmt_report_deliveries.find_one_and_update(
                {"status": {"$in": ["queued", "retrying"]}, "next_at": {"$lte": _iso()}},
                {"$set": {"status": "sending", "claimed_at": _iso()}}, sort=[("next_at", 1)])
            if not d:
                return
            await _deliver(d)


async def _deliver(d):
    rep = await db.mgmt_reports.find_one({"id": d["report_id"]}, {"_id": 0})
    s = await get_settings(d["tenant_id"])
    att = []
    try:
        if s.get("attach_pdf"):
            att.append((f"rescigo_{rep['kind']}_{rep['period_date']}_r{rep['revision']}.pdf", await asyncio.to_thread(render_pdf, rep)))
        if s.get("attach_csv"):
            att.append((f"rescigo_{rep['kind']}_{rep['period_date']}_r{rep['revision']}.csv", render_csv(rep).encode()))
        res = await send_email(to=d["recipient"], subject=_subject(rep), html=rep["html"], attachments=att)
        await db.mgmt_report_deliveries.update_one({"_id": d["_id"]}, {
            "$set": {"status": "sent", "sent_at": _iso(), "message_id": res.get("id"), "attachments_sent": res.get("attachments_sent")},
            "$inc": {"attempts": 1}, "$push": {"log": {"at": _iso(), "ok": True, "attachments": res.get("attachments_sent")}}})
    except (EmailError, ValueError, Exception) as ex:  # noqa: BLE001
        n = d.get("attempts", 0) + 1
        retry = getattr(ex, "retry", True) and n < MAX_ATTEMPTS
        await db.mgmt_report_deliveries.update_one({"_id": d["_id"]}, {
            "$set": {"status": "retrying" if retry else "failed", "error": str(ex)[:300], "error_code": getattr(ex, "code", ""),
                     "next_at": _iso(datetime.now(timezone.utc) + timedelta(minutes=BACKOFF[min(n - 1, 2)]))},
            "$inc": {"attempts": 1}, "$push": {"log": {"at": _iso(), "ok": False, "error": str(ex)[:300]}}})
        log.warning("mgmt report delivery %s failed (attempt %s): %s", d["_id"], n, ex)


# ───────────── schedule (idempotent) ─────────────
async def run_scheduled(tid, kind, now):
    s = await get_settings(tid)
    period_date = build_periods(kind, now)["day"].lo
    key = f"{tid}:{kind}:{period_date}"
    try:
        await db.mgmt_report_runs.insert_one({"_id": key, "status": "running", "attempts": 1, "started_at": _iso()})
    except DuplicateKeyError:
        run = await db.mgmt_report_runs.find_one({"_id": key})
        if run.get("status") != "failed" or run.get("attempts", 1) >= 3:
            return
        got = await db.mgmt_report_runs.update_one({"_id": key, "status": "failed", "attempts": run["attempts"]},
                                                   {"$set": {"status": "running", "started_at": _iso()}, "$inc": {"attempts": 1}})
        if not got.modified_count:
            return
    try:
        rep = await generate(tid, kind, "scheduled", now=now, settings=s)
        await enqueue(rep, s["recipients"])
        await db.mgmt_report_runs.update_one({"_id": key}, {"$set": {"status": "done", "report_id": rep["id"], "done_at": _iso()}})
    except Exception as ex:  # noqa: BLE001
        log.exception("scheduled %s report failed", kind)
        await db.mgmt_report_runs.update_one({"_id": key}, {"$set": {"status": "failed", "error": str(ex)[:300]}})


async def revision_check(tid, now):
    key = f"{tid}:revcheck:{now.date().isoformat()}"
    try:
        await db.mgmt_report_runs.insert_one({"_id": key, "status": "running", "started_at": _iso()})
    except DuplicateKeyError:
        return
    prev_morning = datetime.combine(now.date() - timedelta(days=1), time(8), tzinfo=IST)
    try:
        rep = await generate(tid, "morning", "revision_check", now=prev_morning)
        await db.mgmt_report_runs.update_one({"_id": key}, {"$set": {"status": "done", "revised": bool(rep), "report_id": (rep or {}).get("id")}})
    except Exception as ex:  # noqa: BLE001
        await db.mgmt_report_runs.update_one({"_id": key}, {"$set": {"status": "failed", "error": str(ex)[:300]}})


async def tick():
    now = _now()
    tids = await db.mgmt_report_settings.distinct("tenant_id") or [os.environ["DEFAULT_TENANT_ID"]]
    for tid in tids:
        s = await get_settings(tid)
        hm = now.strftime("%H:%M")
        if s["morning_enabled"] and hm >= s["morning_time"]:
            await run_scheduled(tid, "morning", now)
            await revision_check(tid, now)
        if s["evening_enabled"] and hm >= s["evening_time"]:
            await run_scheduled(tid, "evening", now)
    await process_queue()


@cron_router.post("/cron/mgmt-reports")
async def cron_mgmt_reports(request: Request):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    secret = os.environ.get("WEBHOOK_CRON_SECRET") or ""
    hdr = request.headers.get("Authorization", "")
    if not secret or not hdr.startswith("Bearer ") or not hmac.compare_digest(hdr[7:], secret):
        raise HTTPException(401, "Unauthorized")
    try:
        env = await request.json()
    except Exception:  # noqa: BLE001
        env = None
    if env is not None and not isinstance(env, dict):
        raise HTTPException(400, "Invalid body")
    run_id = request.headers.get("X-Webhook-Id") or (env or {}).get("run_id") or _iso()
    try:
        await db.mgmt_report_ticks.insert_one({"_id": run_id, "at": _iso(), "exp": datetime.now(timezone.utc) + timedelta(days=3)})
    except DuplicateKeyError:
        return {"accepted": True, "duplicate": True}
    from care7_routes import eod_sweep
    _bg(eod_sweep())  # 9 PM IST partner takings alert (runs once per day after 21:00)
    if (request.headers.get("host") or request.url.hostname or "").endswith(".preview.emergentagent.com"):
        _bg(process_queue())  # preview pod: never send scheduled reports (production does) — only drain manual queue
        return {"accepted": True, "scheduled": False}
    _bg(tick())
    return {"accepted": True}


# ───────────── API ─────────────
@router.get("/settings")
async def read_settings(user: dict = Depends(VIEW)):
    return {**(await get_settings(user["tenant_id"])), "modules_registry": [{"key": k, "title": t} for k, t, _ in REGISTRY]}


@router.put("/settings")
async def write_settings(body: SettingsIn, user: dict = Depends(ADMIN)):
    data = body.model_dump()
    data["recipients"] = sorted({str(r).lower() for r in data["recipients"]})
    data["modules"] = {k: bool(data["modules"].get(k, True)) for k, _, _ in REGISTRY}
    data["base_url"] = data["base_url"].rstrip("/")
    await db.mgmt_report_settings.update_one({"tenant_id": user["tenant_id"]}, {"$set": data}, upsert=True)
    await audit(user["tenant_id"], user["id"], "mgmt_report.settings_updated", "", {"recipients": data["recipients"]})
    return await get_settings(user["tenant_id"])


class GenIn(BaseModel):
    kind: Kind
    send: bool = False
    preview: bool = False


@router.post("/generate")
async def generate_now(body: GenIn, user: dict = Depends(ADMIN)):
    job = {"id": new_id(), "tenant_id": user["tenant_id"], "status": "running", "kind": body.kind, "created_at": _iso()}
    await db.mgmt_report_jobs.insert_one({**job, "expire_at": datetime.now(timezone.utc) + timedelta(days=7)})

    async def work():
        try:
            rep = await generate(user["tenant_id"], body.kind, "manual", {"id": user["id"], "name": user.get("name")}, preview=body.preview)
            if body.send and not body.preview:
                await enqueue(rep, (await get_settings(user["tenant_id"]))["recipients"], f":manual:{job['id']}")
            await db.mgmt_report_jobs.update_one({"id": job["id"]}, {"$set": {"status": "done", "report_id": rep["id"]}})
        except Exception as ex:  # noqa: BLE001
            log.exception("manual mgmt report failed")
            await db.mgmt_report_jobs.update_one({"id": job["id"]}, {"$set": {"status": "failed", "error": str(ex)[:300]}})
    _bg(work())
    return {"job_id": job["id"]}


@router.get("/jobs/{jid}")
async def job_status(jid: str, user: dict = Depends(VIEW)):
    j = await db.mgmt_report_jobs.find_one({"id": jid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not j:
        raise HTTPException(404, "Job not found")
    return j


@router.get("")
async def history(kind: Optional[Kind] = None, include_previews: bool = False, limit: int = 60, user: dict = Depends(VIEW)):
    q = {"tenant_id": user["tenant_id"], **({"kind": kind} if kind else {}), **({} if include_previews else {"preview": False})}
    reps = await db.mgmt_reports.find(q, {"_id": 0, "html": 0, "sections": 0, "definitions": 0, "periods": 0}).sort(
        "generated_at", -1).limit(max(1, min(limit, 200))).to_list(200)
    ids = [r["id"] for r in reps]
    agg = await db.mgmt_report_deliveries.aggregate([{"$match": {"report_id": {"$in": ids}}},
                                                     {"$group": {"_id": {"r": "$report_id", "s": "$status"}, "n": {"$sum": 1}}}]).to_list(2000)
    by = {}
    for a in agg:
        by.setdefault(a["_id"]["r"], {})[a["_id"]["s"]] = a["n"]
    for r in reps:
        r["delivery"] = by.get(r["id"], {})
        r["ai_status"] = (r.pop("ai", None) or {}).get("status")
        r["warning_count"] = len(r.pop("warnings", []) or [])
    return {"reports": reps}


@router.get("/definitions")
async def definitions(user: dict = Depends(VIEW)):
    last = await db.mgmt_reports.find_one({"tenant_id": user["tenant_id"], "preview": False}, {"_id": 0, "id": 1, "warnings": 1, "kind": 1,
                                                                                               "period_date": 1, "generated_at": 1}, sort=[("generated_at", -1)])
    return {"version": DEFINITIONS_VERSION, "definitions": DEFINITIONS, "modules": [{"key": k, "title": t} for k, t, _ in REGISTRY],
            "reconciliation": {"report": last, "status": "ok" if last and not last.get("warnings") else ("warnings" if last else "no reports yet")}}


@router.get("/deliveries")
async def deliveries(report_id: Optional[str] = None, status: Optional[str] = None, user: dict = Depends(VIEW)):
    q = {"tenant_id": user["tenant_id"], **({"report_id": report_id} if report_id else {}), **({"status": status} if status else {})}
    return {"deliveries": await db.mgmt_report_deliveries.find(q, {"_id": 0}).sort("created_at", -1).limit(300).to_list(300)}


async def _report(rid, user):
    r = await db.mgmt_reports.find_one({"id": rid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not r:
        raise HTTPException(404, "Report not found")
    return r


@router.get("/{rid}")
async def report(rid: str, user: dict = Depends(VIEW)):
    return await _report(rid, user)


@router.post("/{rid}/resend")
async def resend(rid: str, user: dict = Depends(ADMIN)):
    r = await _report(rid, user)
    if r.get("preview"):
        raise HTTPException(400, "Previews cannot be emailed — generate a report instead")
    await enqueue(r, (await get_settings(user["tenant_id"]))["recipients"], f":resend:{new_id()[:8]}")
    await audit(user["tenant_id"], user["id"], "mgmt_report.resent", rid)
    return {"queued": True}


@router.get("/{rid}/pdf")
async def pdf(rid: str, user: dict = Depends(VIEW)):
    r = await _report(rid, user)
    data = await asyncio.to_thread(render_pdf, r)
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="rescigo_{r["kind"]}_{r["period_date"]}_r{r["revision"]}.pdf"'})


@router.get("/{rid}/csv")
async def csv_export(rid: str, user: dict = Depends(VIEW)):
    r = await _report(rid, user)
    return Response(render_csv(r), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="rescigo_{r["kind"]}_{r["period_date"]}_r{r["revision"]}.csv"'})


async def ensure_indexes():
    await db.mgmt_reports.create_index([("tenant_id", 1), ("kind", 1), ("period_date", 1), ("revision", 1)], unique=True,
                                       partialFilterExpression={"preview": False})
    await db.mgmt_reports.create_index([("tenant_id", 1), ("generated_at", -1)])
    await db.mgmt_report_deliveries.create_index([("status", 1), ("next_at", 1)])
    await db.mgmt_report_deliveries.create_index([("report_id", 1)])
    await db.mgmt_reports.create_index("expire_at", expireAfterSeconds=0)
    await db.mgmt_report_jobs.create_index("expire_at", expireAfterSeconds=0)
    await db.mgmt_report_ticks.create_index("exp", expireAfterSeconds=0)
