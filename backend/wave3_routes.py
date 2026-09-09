"""Iter 226 · Wave 3 kickoff.

4 sub-modules in one router file:
  1. ABDM / ABHA linkage — attach a patient's ABHA (Health ID) to
     their profile, push consult notes / lab reports / prescriptions
     to their PHR with consent.
  2. Provider payouts (Razorpay Route stub) — daily / weekly runs,
     commission + TDS + GST, downloadable statement.
  3. Adverse-event register — provider-side reporting of any near-miss
     / harm event, root-cause, corrective action, closure.
  4. Reviews, ratings & NPS — post-service rating capture,
     low-rating auto-tickets, provider leaderboard.

Deliberately compact — this is the plumbing layer, deeper flows land
in a later iteration.
"""
import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional, List, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, audit, require_roles

logger = logging.getLogger("wave3")

router     = APIRouter(prefix="/health-services",  tags=["health-wave3"])
me_router  = APIRouter(prefix="/me",                tags=["health-wave3-customer"])

ADMIN_DEP = require_roles("superadmin", "admin", "manager",
                             "service_coordinator", "finance")


# ==================================================================
# 1. ABDM / ABHA linkage
# ==================================================================
_ABHA_REGEX = re.compile(r"^\d{2}-\d{4}-\d{4}-\d{4}$|^\d{14}$")


class AbhaLinkIn(BaseModel):
    customer_id: str
    abha_id: str             # 14-digit or "xx-xxxx-xxxx-xxxx"
    abha_address: Optional[str] = None   # e.g. "priya@abdm"
    consent_purpose: Literal["care_mgmt", "self_read", "billing"] = "care_mgmt"
    consent_hi_types: Optional[List[str]] = None   # OPConsultation / Prescription / DiagnosticReport
    consent_expires_on: Optional[str] = None       # ISO date


class AbhaPushIn(BaseModel):
    customer_id: str
    doc_type: Literal["OPConsultation", "Prescription", "DiagnosticReport",
                       "DischargeSummary", "HealthDocumentRecord"]
    fhir_bundle_ref: Optional[str] = None    # opaque payload ref
    hsr_id: Optional[str] = None
    display: Optional[str] = None
    encounter_date: Optional[str] = None


def _validate_abha(abha: str) -> str:
    """Normalise + light-validate an ABHA ID."""
    if not _ABHA_REGEX.match(abha or ""):
        raise HTTPException(400, "Invalid ABHA format · expected 14 digits or xx-xxxx-xxxx-xxxx")
    return abha.replace("-", "")


@router.post("/abdm/link")
async def abha_link(body: AbhaLinkIn, user: dict = Depends(ADMIN_DEP)):
    norm = _validate_abha(body.abha_id)
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "customer_id": body.customer_id,
        "abha_id": body.abha_id,
        "abha_id_norm": norm,
        "abha_address": body.abha_address,
        "consent_purpose": body.consent_purpose,
        "consent_hi_types": body.consent_hi_types or [
            "OPConsultation","Prescription","DiagnosticReport"],
        "consent_expires_on": body.consent_expires_on,
        "linked_at": now_iso(),
        "linked_by": user["id"],
        "status": "active",
    }
    # Upsert on customer_id — one ABHA per customer
    await db.abha_links.update_one(
        {"tenant_id": user["tenant_id"], "customer_id": body.customer_id},
        {"$set": doc}, upsert=True)
    await audit(user["tenant_id"], user["id"], "abdm.link",
                body.customer_id, meta={"abha": body.abha_id})
    return doc


@router.get("/abdm/links")
async def list_abha_links(user: dict = Depends(ADMIN_DEP)):
    rows = await db.abha_links.find(
        {"tenant_id": user["tenant_id"]}, {"_id": 0}).sort(
        "linked_at", -1).to_list(500)
    return {"links": rows, "count": len(rows)}


@router.post("/abdm/push")
async def abha_push(body: AbhaPushIn, user: dict = Depends(ADMIN_DEP)):
    """Queue a PHR push. In production this hits the ABDM Gateway;
    in this env we write a queued row that the health-locker adapter
    consumes async."""
    link = await db.abha_links.find_one(
        {"tenant_id": user["tenant_id"], "customer_id": body.customer_id,
          "status": "active"}, {"_id": 0})
    if not link:
        raise HTTPException(400, "Customer has no active ABHA link")
    if body.doc_type not in (link.get("consent_hi_types") or []):
        raise HTTPException(403, "Consent does not cover this doc_type")
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "customer_id": body.customer_id,
        "abha_id_norm": link["abha_id_norm"],
        "doc_type": body.doc_type,
        "hsr_id": body.hsr_id,
        "fhir_bundle_ref": body.fhir_bundle_ref,
        "display": body.display,
        "encounter_date": body.encounter_date or now_iso(),
        "status": "queued",
        "created_at": now_iso(),
    }
    await db.abha_pushes.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.get("/abdm/pushes")
async def list_pushes(days: int = 30, user: dict = Depends(ADMIN_DEP)):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows = await db.abha_pushes.find(
        {"tenant_id": user["tenant_id"], "created_at": {"$gte": since}},
        {"_id": 0}).sort("created_at", -1).to_list(500)
    return {"pushes": rows, "count": len(rows)}


# ==================================================================
# 2. Provider Payouts (Razorpay Route stub)
# ==================================================================
class PayoutRunIn(BaseModel):
    from_date: str    # YYYY-MM-DD
    to_date: str
    commission_pct: float = 12.0
    tds_pct: float = 2.0     # section 194J
    gst_pct: float = 18.0    # reverse-charge if applicable
    partner_ids: Optional[List[str]] = None


class PayoutMarkIn(BaseModel):
    payout_id: str
    razorpay_transfer_id: Optional[str] = None
    status: Literal["queued", "processed", "failed"] = "processed"
    note: Optional[str] = None


@router.post("/payouts/preview")
async def preview_payouts(body: PayoutRunIn, user: dict = Depends(ADMIN_DEP)):
    """Aggregate completed HSRs into a per-partner payout run.
    Uses the seeded catalogue's `base_price` as the gross for now —
    later this reads from a real revenue ledger."""
    q = {"tenant_id": user["tenant_id"], "status": "completed",
          "completed_at": {"$gte": f"{body.from_date}",
                              "$lte": f"{body.to_date}T23:59:59"}}
    if body.partner_ids:
        q["provider_id"] = {"$in": body.partner_ids}
    # Sum by provider via aggregation
    pipeline = [
        {"$match": q},
        {"$lookup": {"from": "services_catalogue",
                       "localField": "service_code",
                       "foreignField": "code", "as": "svc"}},
        {"$unwind": {"path": "$svc", "preserveNullAndEmptyArrays": True}},
        {"$group": {
            "_id": "$provider_id",
            "provider_name": {"$first": "$provider_name"},
            "hsr_count": {"$sum": 1},
            "gross": {"$sum": {"$ifNull": ["$svc.base_price", 0]}},
        }},
        {"$sort": {"gross": -1}},
    ]
    rows = [r async for r in db.health_service_requests.aggregate(pipeline)]
    out = []
    for r in rows:
        if not r.get("_id"): continue
        gross = float(r.get("gross") or 0)
        commission = round(gross * body.commission_pct / 100, 2)
        tds = round(commission * body.tds_pct / 100, 2)
        gst = round(commission * body.gst_pct / 100, 2)
        net = round(gross - commission - tds, 2)
        out.append({
            "provider_id": r["_id"],
            "provider_name": r.get("provider_name"),
            "hsr_count": r.get("hsr_count", 0),
            "gross": gross,
            "commission": commission,
            "tds": tds,
            "gst": gst,
            "net_payable": net,
        })
    return {"rows": out, "total_gross": sum(r["gross"] for r in out),
             "total_net": sum(r["net_payable"] for r in out),
             "from_date": body.from_date, "to_date": body.to_date}


@router.post("/payouts/run")
async def run_payouts(body: PayoutRunIn, user: dict = Depends(ADMIN_DEP)):
    """Materialise a payout run — creates one `provider_payouts` row per
    provider with `status=queued`. Finance ops marks each processed after
    Razorpay Route transfer succeeds."""
    preview = await preview_payouts(body, user)
    run_id = new_id()
    docs = []
    for r in preview["rows"]:
        docs.append({
            "id": new_id(),
            "run_id": run_id,
            "tenant_id": user["tenant_id"],
            **r,
            "from_date": body.from_date,
            "to_date": body.to_date,
            "status": "queued",
            "created_at": now_iso(),
            "created_by": user["id"],
        })
    if docs:
        await db.provider_payouts.insert_many(docs)
    await audit(user["tenant_id"], user["id"], "payouts.run",
                run_id, meta={"rows": len(docs),
                                 "gross": preview["total_gross"]})
    return {"run_id": run_id, "rows": len(docs),
             "total_gross": preview["total_gross"],
             "total_net": preview["total_net"]}


@router.get("/payouts/runs")
async def list_payout_runs(days: int = 90, user: dict = Depends(ADMIN_DEP)):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    pipeline = [
        {"$match": {"tenant_id": user["tenant_id"],
                      "created_at": {"$gte": since}}},
        {"$group": {
            "_id": "$run_id",
            "from_date": {"$first": "$from_date"},
            "to_date":   {"$first": "$to_date"},
            "rows":      {"$sum": 1},
            "total_gross": {"$sum": "$gross"},
            "total_net":   {"$sum": "$net_payable"},
            "queued":     {"$sum": {"$cond":[{"$eq":["$status","queued"]},1,0]}},
            "processed":  {"$sum": {"$cond":[{"$eq":["$status","processed"]},1,0]}},
            "failed":     {"$sum": {"$cond":[{"$eq":["$status","failed"]},1,0]}},
            "created_at": {"$first": "$created_at"},
        }},
        {"$sort": {"created_at": -1}},
    ]
    rows = [r async for r in db.provider_payouts.aggregate(pipeline)]
    return {"runs": rows, "count": len(rows)}


@router.get("/payouts/runs/{run_id}")
async def get_payout_run(run_id: str, user: dict = Depends(ADMIN_DEP)):
    rows = await db.provider_payouts.find(
        {"run_id": run_id, "tenant_id": user["tenant_id"]},
        {"_id": 0}).to_list(500)
    if not rows: raise HTTPException(404, "Run not found")
    return {"run_id": run_id, "rows": rows,
             "total_gross": sum(r["gross"] for r in rows),
             "total_net":   sum(r["net_payable"] for r in rows)}


@router.post("/payouts/mark")
async def mark_payout(body: PayoutMarkIn, user: dict = Depends(ADMIN_DEP)):
    upd = {"status": body.status, "updated_at": now_iso(),
             "updated_by": user["id"]}
    if body.razorpay_transfer_id:
        upd["razorpay_transfer_id"] = body.razorpay_transfer_id
    if body.note: upd["note"] = body.note
    r = await db.provider_payouts.update_one(
        {"id": body.payout_id, "tenant_id": user["tenant_id"]},
        {"$set": upd})
    if not r.matched_count:
        raise HTTPException(404, "Payout row not found")
    return await db.provider_payouts.find_one(
        {"id": body.payout_id}, {"_id": 0})


# ==================================================================
# 3. Adverse-event register
# ==================================================================
_AE_SEVERITY = ["near_miss", "no_harm", "minor", "moderate", "severe", "sentinel"]
_AE_STATUS   = ["reported", "under_review", "rca_done", "action_taken", "closed"]


class AdverseEventIn(BaseModel):
    provider_id: Optional[str] = None
    hsr_id: Optional[str] = None
    reported_by: Optional[str] = None
    reported_by_role: Optional[str] = None
    event_at: str
    severity: Literal["near_miss","no_harm","minor","moderate","severe","sentinel"] = "near_miss"
    category: Optional[str] = None
    description: str = Field(..., min_length=5)
    patient_name: Optional[str] = None
    patient_phone: Optional[str] = None


class AdverseEventUpdate(BaseModel):
    status: Optional[Literal["reported","under_review","rca_done","action_taken","closed"]] = None
    root_cause: Optional[str] = None
    corrective_action: Optional[str] = None
    medical_officer_note: Optional[str] = None


@router.post("/adverse-events")
async def report_ae(body: AdverseEventIn, user: dict = Depends(ADMIN_DEP)):
    doc = body.model_dump()
    doc.update({
        "id": new_id(),
        "ae_no": "AE" + datetime.now(timezone.utc).strftime("%y%m%d")
                    + new_id().replace("-", "")[:5].upper(),
        "tenant_id": user["tenant_id"],
        "status": "reported",
        "created_at": now_iso(),
        "created_by": user["id"],
        "history": [{"at": now_iso(), "status": "reported",
                      "by": user["id"]}],
    })
    await db.adverse_events.insert_one(doc)
    doc.pop("_id", None)
    await audit(user["tenant_id"], user["id"], "adverse_event.report",
                doc["id"], meta={"severity": body.severity})
    return doc


@router.get("/adverse-events")
async def list_ae(status: Optional[str] = None,
                    severity: Optional[str] = None,
                    days: int = 90,
                    user: dict = Depends(ADMIN_DEP)):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"tenant_id": user["tenant_id"], "created_at": {"$gte": since}}
    if status: q["status"] = status
    if severity: q["severity"] = severity
    rows = await db.adverse_events.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(500)
    buckets = {"by_status": {}, "by_severity": {}}
    for r in rows:
        buckets["by_status"][r["status"]] = buckets["by_status"].get(r["status"], 0) + 1
        buckets["by_severity"][r["severity"]] = buckets["by_severity"].get(r["severity"], 0) + 1
    return {"events": rows, "count": len(rows), **buckets,
             "flow": _AE_STATUS, "severities": _AE_SEVERITY}


@router.patch("/adverse-events/{aid}")
async def update_ae(aid: str, body: AdverseEventUpdate,
                       user: dict = Depends(ADMIN_DEP)):
    p = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    if not p: raise HTTPException(400, "No fields")
    p["updated_at"] = now_iso()
    push = {"at": now_iso(), "by": user["id"], "fields": list(p.keys())}
    if body.status: push["status"] = body.status
    await db.adverse_events.update_one(
        {"id": aid, "tenant_id": user["tenant_id"]},
        {"$set": p, "$push": {"history": push}})
    return await db.adverse_events.find_one({"id": aid}, {"_id": 0})


# ==================================================================
# 4. Reviews, Ratings & NPS
# ==================================================================
class ReviewIn(BaseModel):
    hsr_id: Optional[str] = None
    booking_id: Optional[str] = None
    provider_id: Optional[str] = None
    customer_id: Optional[str] = None
    customer_name: Optional[str] = None
    rating: int = Field(..., ge=1, le=5)
    nps: Optional[int] = Field(default=None, ge=0, le=10)
    comment: Optional[str] = None
    tags: Optional[List[str]] = None


@me_router.post("/reviews")
async def submit_review(body: ReviewIn, request: Request):
    """Customer posts a review after service. Ratings ≤ 2 auto-open a
    grievance ticket for CRM to follow up."""
    tid = "tenant_rescigo_default"
    doc = body.model_dump()
    doc.update({
        "id": new_id(),
        "review_no": "RV" + datetime.now(timezone.utc).strftime("%y%m%d")
                        + new_id().replace("-", "")[:5].upper(),
        "tenant_id": tid,
        "created_at": now_iso(),
    })
    await db.reviews.insert_one(doc)
    # Auto-ticket on low rating
    ticket_id = None
    if body.rating <= 2:
        ticket_id = new_id()
        await db.review_tickets.insert_one({
            "id": ticket_id,
            "tenant_id": tid,
            "review_id": doc["id"],
            "provider_id": body.provider_id,
            "hsr_id": body.hsr_id,
            "reason": "low_rating",
            "status": "open",
            "created_at": now_iso(),
        })
    doc.pop("_id", None)
    doc["auto_ticket_id"] = ticket_id
    return doc


@router.get("/reviews")
async def list_reviews(days: int = 30, min_rating: Optional[int] = None,
                          provider_id: Optional[str] = None,
                          user: dict = Depends(ADMIN_DEP)):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"tenant_id": user["tenant_id"], "created_at": {"$gte": since}}
    if min_rating is not None: q["rating"] = {"$gte": min_rating}
    if provider_id: q["provider_id"] = provider_id
    rows = await db.reviews.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(500)
    # Distribution + NPS
    dist = {i: 0 for i in range(1, 6)}
    nps_scores = []
    for r in rows:
        dist[r["rating"]] = dist.get(r["rating"], 0) + 1
        if r.get("nps") is not None: nps_scores.append(r["nps"])
    nps = None
    if nps_scores:
        promoters = sum(1 for n in nps_scores if n >= 9)
        detractors = sum(1 for n in nps_scores if n <= 6)
        nps = round((promoters - detractors) / len(nps_scores) * 100, 1)
    return {"reviews": rows, "count": len(rows),
             "distribution": dist,
             "avg_rating": round(sum(r["rating"] for r in rows)/len(rows), 2) if rows else 0,
             "nps": nps, "nps_responses": len(nps_scores)}


@router.get("/reviews/leaderboard")
async def provider_leaderboard(days: int = 30,
                                  user: dict = Depends(ADMIN_DEP)):
    """Per-provider avg rating + review count over N days."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    pipeline = [
        {"$match": {"tenant_id": user["tenant_id"],
                      "created_at": {"$gte": since},
                      "provider_id": {"$ne": None}}},
        {"$group": {"_id": "$provider_id",
                      "n": {"$sum": 1},
                      "avg": {"$avg": "$rating"},
                      "low_ratings": {"$sum": {"$cond":[{"$lte":["$rating",2]},1,0]}}}},
        {"$sort": {"avg": -1, "n": -1}},
        {"$limit": 50},
    ]
    rows = [{"provider_id": r["_id"], "reviews": r["n"],
              "avg_rating": round(r["avg"], 2),
              "low_ratings": r["low_ratings"]}
             async for r in db.reviews.aggregate(pipeline)]
    return {"leaderboard": rows, "count": len(rows)}


@router.get("/reviews/tickets")
async def list_review_tickets(status: str = "open",
                                 user: dict = Depends(ADMIN_DEP)):
    q = {"tenant_id": user["tenant_id"]}
    if status and status != "all": q["status"] = status
    rows = await db.review_tickets.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(200)
    return {"tickets": rows, "count": len(rows)}


@router.patch("/reviews/tickets/{tid}")
async def close_review_ticket(tid: str, note: Optional[str] = None,
                                 user: dict = Depends(ADMIN_DEP)):
    r = await db.review_tickets.update_one(
        {"id": tid, "tenant_id": user["tenant_id"]},
        {"$set": {"status":"closed", "closed_at": now_iso(),
                    "closed_by": user["id"], "resolution_note": note}})
    if not r.matched_count: raise HTTPException(404, "Ticket not found")
    return {"closed": True}


async def seed_and_backfill() -> None:
    try:
        await db.abha_links.create_index(
            [("tenant_id",1),("customer_id",1)], unique=True)
        await db.abha_pushes.create_index([("tenant_id",1),("created_at",-1)])
        await db.provider_payouts.create_index([("run_id",1)])
        await db.provider_payouts.create_index([("tenant_id",1),("created_at",-1)])
        await db.adverse_events.create_index([("tenant_id",1),("created_at",-1)])
        await db.reviews.create_index([("tenant_id",1),("provider_id",1)])
        await db.reviews.create_index([("tenant_id",1),("created_at",-1)])
    except Exception as e:
        logger.warning(f"wave3 index setup skipped: {e}")


# ==================================================================
# Iter 227 · Payout PDF Statement
# ==================================================================
from fastapi.responses import Response  # noqa: E402
import io  # noqa: E402


@router.get("/payouts/runs/{run_id}/partner/{provider_id}/pdf")
async def payout_pdf_statement(run_id: str, provider_id: str,
                                  user: dict = Depends(ADMIN_DEP)):
    """Per-partner PDF statement — gross · commission · TDS · GST · net."""
    row = await db.provider_payouts.find_one(
        {"run_id": run_id, "provider_id": provider_id,
          "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not row: raise HTTPException(404, "Payout not found")
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    from reportlab.lib import colors
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    W, H = A4
    c.setFillColor(colors.HexColor("#B91C1C"))
    c.rect(0, H-60, W, 60, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(40, H-38, "Rescigo · Payout statement")
    c.setFont("Helvetica", 10)
    c.drawRightString(W-40, H-38, f"Run · {run_id[:8]}")
    y = H-100
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(40, y, row.get("provider_name") or row["provider_id"])
    c.setFont("Helvetica", 9)
    c.setFillColor(colors.HexColor("#5C5A55"))
    c.drawString(40, y-14, f"Period {row.get('from_date','?')} to {row.get('to_date','?')}   ·   "
                             f"{row.get('hsr_count',0)} completed HSRs")
    y -= 50
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(40,  y, "Line item")
    c.drawRightString(W-40, y, "Amount (INR)")
    c.setStrokeColor(colors.HexColor("#E5E2D9"))
    c.line(40, y-4, W-40, y-4)
    c.setFont("Helvetica", 11)
    lines = [
        ("Gross revenue",        row["gross"]),
        ("Platform commission",  -row["commission"]),
        ("TDS · Sec 194J",       -row["tds"]),
        ("GST (info only)",       row["gst"]),
        ("Net payable",           row["net_payable"]),
    ]
    y -= 20
    for label, amt in lines:
        is_total = label == "Net payable"
        if is_total:
            c.setFillColor(colors.HexColor("#F5F3EE"))
            c.rect(35, y-6, W-70, 22, fill=1, stroke=0)
            c.setFillColor(colors.black)
            c.setFont("Helvetica-Bold", 12)
        c.drawString(40, y, label)
        c.drawRightString(W-40, y, f"INR {amt:,.2f}")
        if is_total: c.setFont("Helvetica", 11)
        y -= 22
    y -= 20
    c.setFillColor(colors.HexColor("#5C5A55"))
    c.setFont("Helvetica-Oblique", 9)
    status_line = f"Status: {row.get('status','queued').upper()}"
    if row.get("razorpay_transfer_id"):
        status_line += f"  ·  Razorpay transfer {row['razorpay_transfer_id']}"
    c.drawString(40, y, status_line)
    y -= 14
    c.drawString(40, y, f"Generated: {datetime.now(timezone.utc).strftime('%d %b %Y %H:%M UTC')}")
    c.drawString(40, y-14, "Rescigo Ecosystem reconciliation copy. Any discrepancy must be raised within 7 days.")
    c.showPage(); c.save()
    pdf = buf.getvalue()
    return Response(content=pdf, media_type="application/pdf",
                     headers={"Content-Disposition":
                               f"attachment; filename=payout_{provider_id[:6]}_{run_id[:6]}.pdf"})


# ==================================================================
# Iter 227 · Review-request WhatsApp nudge cron
# ==================================================================
import asyncio as _asyncio  # noqa: E402

_REVIEW_TASK: Optional["_asyncio.Task"] = None
_REVIEW_LINK_TMPL = "/me/reviews?hsr={hsr_id}"


async def queue_review_prompts() -> int:
    """Queue WhatsApp review prompts for HSRs completed 2-4h ago."""
    now = datetime.now(timezone.utc)
    lo = (now - timedelta(hours=4)).isoformat()
    hi = (now - timedelta(hours=2)).isoformat()
    q = {"status": "completed",
          "completed_at": {"$gte": lo, "$lte": hi},
          "review_prompt_sent_at": {"$exists": False},
          "customer_phone": {"$nin": [None, ""]}}
    rows = [r async for r in db.health_service_requests.find(
        q, {"_id":0, "id":1, "customer_phone":1, "customer_name":1,
             "service_name":1, "tenant_id":1, "provider_id":1}).limit(100)]
    sent = 0
    for r in rows:
        link = _REVIEW_LINK_TMPL.format(hsr_id=r["id"])
        body = (f"Hi {r.get('customer_name') or ''}! How was your "
                 f"{r.get('service_name','service')} with Rescigo today? "
                 f"Tap to rate in 2 seconds: {link}")
        await db.outbound_messages.insert_one({
            "id": new_id(),
            "to_phone": r["customer_phone"],
            "channel": "whatsapp",
            "template": "review_prompt",
            "body": body,
            "meta": {"hsr_id": r["id"],
                       "provider_id": r.get("provider_id"),
                       "one_tap_url": link},
            "status": "queued",
            "at": now.isoformat(),
        })
        await db.health_service_requests.update_one(
            {"id": r["id"]},
            {"$set": {"review_prompt_sent_at": now.isoformat()}})
        sent += 1
    return sent


async def _review_prompt_loop():
    while True:
        try:
            n = await queue_review_prompts()
            if n:
                logger.info(f"Review prompt cron queued {n} WhatsApp msg(s)")
        except Exception as e:  # noqa: BLE001
            logger.warning(f"Review prompt cron error: {e}")
        await _asyncio.sleep(900)


def start_review_prompt_loop() -> None:
    global _REVIEW_TASK
    if _REVIEW_TASK and not _REVIEW_TASK.done(): return
    try:
        _REVIEW_TASK = _asyncio.get_event_loop().create_task(_review_prompt_loop())
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Review prompt loop not started: {e}")


def stop_review_prompt_loop() -> None:
    global _REVIEW_TASK
    if _REVIEW_TASK: _REVIEW_TASK.cancel()
    _REVIEW_TASK = None


@router.post("/reviews/prompts/run-now")
async def review_prompts_run_now(user: dict = Depends(ADMIN_DEP)):
    """Admin-triggered pass — useful for tests + demos."""
    n = await queue_review_prompts()
    return {"queued": n}


@router.get("/reviews/prompts/log")
async def review_prompts_log(days: int = 3, user: dict = Depends(ADMIN_DEP)):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows = await db.outbound_messages.find(
        {"template":"review_prompt","at": {"$gte": since}},
        {"_id": 0}).sort("at", -1).to_list(200)
    return {"log": rows, "count": len(rows)}

# ==================================================================
# Iter 228 · Bulk PDF zip · AE photos · Partner review dashboard
# ==================================================================
import zipfile   # noqa: E402


def _render_payout_pdf(row: dict, run_id: str) -> bytes:
    """Isolated helper so bulk-zip can reuse the same rendering."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    from reportlab.lib import colors
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    W, H = A4
    c.setFillColor(colors.HexColor("#B91C1C"))
    c.rect(0, H-60, W, 60, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(40, H-38, "Rescigo · Payout statement")
    c.setFont("Helvetica", 10)
    c.drawRightString(W-40, H-38, f"Run · {run_id[:8]}")
    y = H-100
    c.setFillColor(colors.black); c.setFont("Helvetica-Bold", 12)
    c.drawString(40, y, row.get("provider_name") or row["provider_id"])
    c.setFont("Helvetica", 9); c.setFillColor(colors.HexColor("#5C5A55"))
    c.drawString(40, y-14, f"Period {row.get('from_date','?')} to {row.get('to_date','?')} · {row.get('hsr_count',0)} HSRs")
    y -= 50
    c.setFillColor(colors.black); c.setFont("Helvetica-Bold", 10)
    c.drawString(40, y, "Line item"); c.drawRightString(W-40, y, "Amount (INR)")
    c.setStrokeColor(colors.HexColor("#E5E2D9")); c.line(40, y-4, W-40, y-4)
    c.setFont("Helvetica", 11)
    lines = [("Gross revenue", row["gross"]),
              ("Platform commission", -row["commission"]),
              ("TDS · Sec 194J", -row["tds"]),
              ("GST (info only)", row["gst"]),
              ("Net payable", row["net_payable"])]
    y -= 20
    for label, amt in lines:
        is_total = label == "Net payable"
        if is_total:
            c.setFillColor(colors.HexColor("#F5F3EE"))
            c.rect(35, y-6, W-70, 22, fill=1, stroke=0)
            c.setFillColor(colors.black); c.setFont("Helvetica-Bold", 12)
        c.drawString(40, y, label); c.drawRightString(W-40, y, f"INR {amt:,.2f}")
        if is_total: c.setFont("Helvetica", 11)
        y -= 22
    c.showPage(); c.save()
    return buf.getvalue()


@router.get("/payouts/runs/{run_id}/statements.zip")
async def bulk_pdf_zip(run_id: str, user: dict = Depends(ADMIN_DEP)):
    """Return a zip of every partner's payout PDF for the run.
    Finance can email each partner their statement in one shot."""
    rows = await db.provider_payouts.find(
        {"run_id": run_id, "tenant_id": user["tenant_id"]},
        {"_id": 0}).to_list(1000)
    if not rows: raise HTTPException(404, "Run not found or empty")
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for r in rows:
            pdf_bytes = _render_payout_pdf(r, run_id)
            fname = f"payout_{(r.get('provider_name') or r['provider_id'])[:30].replace('/', '_')}.pdf"
            zf.writestr(fname, pdf_bytes)
    zip_buf.seek(0)
    return Response(
        content=zip_buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition":
                   f'attachment; filename="payouts_{run_id[:8]}.zip"',
                   "X-Rescigo-Statements-Count": str(len(rows))})


# ---- AE photo attachment -----------------------------------------
class AePhotoIn(BaseModel):
    photo_urls: List[str]    # accepts either raw URLs or data: URIs
    caption: Optional[str] = None


@router.post("/adverse-events/{aid}/photos")
async def attach_ae_photo(aid: str, body: AePhotoIn,
                             user: dict = Depends(ADMIN_DEP)):
    """Attach evidence photos to an AE. Accepts URLs the caller has
    already uploaded to Emergent Object Storage. In production the
    frontend will upload the file first, then call this endpoint
    with the returned URL; we keep it URL-based so this API stays
    thin and platform-agnostic."""
    ae = await db.adverse_events.find_one(
        {"id": aid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not ae: raise HTTPException(404, "Adverse event not found")
    # Basic sanity check on URLs
    for u in body.photo_urls:
        if not (u.startswith("http") or u.startswith("data:") or u.startswith("s3://") or u.startswith("gs://")):
            raise HTTPException(400, f"Invalid photo URL: {u[:40]}")
    entry = {"at": now_iso(), "by": user["id"],
              "photo_urls": body.photo_urls,
              "caption": body.caption}
    await db.adverse_events.update_one(
        {"id": aid},
        {"$push": {"photos": {"$each": [{"url": u, "caption": body.caption,
                                              "added_at": now_iso(),
                                              "added_by": user["id"]}
                                             for u in body.photo_urls]},
                     "history": entry},
          "$set": {"updated_at": now_iso()}})
    fresh = await db.adverse_events.find_one({"id": aid}, {"_id": 0})
    return {"ae_no": fresh.get("ae_no"),
             "photo_count": len(fresh.get("photos", [])),
             "photos": fresh.get("photos", [])}


@router.delete("/adverse-events/{aid}/photos")
async def remove_ae_photo(aid: str, url: str,
                             user: dict = Depends(ADMIN_DEP)):
    r = await db.adverse_events.update_one(
        {"id": aid, "tenant_id": user["tenant_id"]},
        {"$pull": {"photos": {"url": url}}})
    if not r.matched_count: raise HTTPException(404, "AE not found")
    return {"removed": True}


# ---- Partner review dashboard ------------------------------------
# Provider-side auth: partner logs in with their existing
# `service_partners.email` + password (already provisioned in the
# Service Partners CRUD). We mint a scoped JWT `type=partner_app`.
import jwt as _jwt  # noqa: E402
from core import _secret as _jwt_secret, JWT_ALGORITHM  # noqa: E402


class PartnerLoginIn(BaseModel):
    email: str
    password: str


class PartnerTicketReplyIn(BaseModel):
    reply: str = Field(..., min_length=3, max_length=2000)


async def _get_partner(authorization: str) -> dict:
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "Not authenticated")
    try:
        p = _jwt.decode(authorization[7:], _jwt_secret(),
                          algorithms=[JWT_ALGORITHM])
    except Exception:
        raise HTTPException(401, "Invalid token")
    if p.get("type") != "partner_app":
        raise HTTPException(401, "Invalid token type")
    partner = await db.service_partners.find_one(
        {"id": p["sub"]}, {"_id": 0})
    if not partner: raise HTTPException(401, "Partner not found")
    return partner


@router.post("/partner/login")
async def partner_login(body: PartnerLoginIn, request: Request):
    """Partner logs in with their service_partners email + password."""
    from core import verify_password
    p = await db.service_partners.find_one(
        {"email": body.email.lower()}, {"_id": 0})
    if not p or not verify_password(body.password, p.get("password_hash", "")):
        raise HTTPException(401, "Invalid credentials")
    payload = {"sub": p["id"], "email": p["email"],
                 "tenant_id": p.get("tenant_id"),
                 "type": "partner_app",
                 "exp": datetime.now(timezone.utc) + timedelta(days=7)}
    tok = _jwt.encode(payload, _jwt_secret(), algorithm=JWT_ALGORITHM)
    return {"token": tok,
             "partner": {"id": p["id"], "name": p.get("name"),
                          "email": p["email"],
                          "arm": p.get("arm"),
                          "instabook_paused": p.get("instabook_paused", False)}}


@router.get("/partner/me/reviews")
async def partner_my_reviews(request: Request):
    partner = await _get_partner(request.headers.get("authorization",""))
    rows = await db.reviews.find(
        {"provider_id": partner["id"]},
        {"_id": 0}).sort("created_at", -1).to_list(500)
    dist = {i: 0 for i in range(1, 6)}
    nps_scores = []
    for r in rows:
        dist[r.get("rating", 0)] = dist.get(r.get("rating", 0), 0) + 1
        if r.get("nps") is not None: nps_scores.append(r["nps"])
    avg = round(sum(r["rating"] for r in rows)/len(rows), 2) if rows else 0
    nps = None
    if nps_scores:
        promoters = sum(1 for n in nps_scores if n >= 9)
        detractors = sum(1 for n in nps_scores if n <= 6)
        nps = round((promoters - detractors)/len(nps_scores)*100, 1)
    return {"reviews": rows, "count": len(rows),
             "avg_rating": avg, "distribution": dist,
             "nps": nps, "nps_responses": len(nps_scores)}


@router.get("/partner/me/tickets")
async def partner_my_tickets(request: Request, status: str = "open"):
    partner = await _get_partner(request.headers.get("authorization",""))
    q = {"provider_id": partner["id"]}
    if status and status != "all": q["status"] = status
    rows = await db.review_tickets.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(200)
    # Attach the review body for each ticket
    for t in rows:
        if t.get("review_id"):
            rv = await db.reviews.find_one(
                {"id": t["review_id"]},
                {"_id":0,"rating":1,"comment":1,"tags":1,"customer_name":1,"created_at":1})
            t["review"] = rv
    return {"tickets": rows, "count": len(rows)}


@router.post("/partner/me/tickets/{tid}/reply")
async def partner_reply_ticket(tid: str, body: PartnerTicketReplyIn,
                                  request: Request):
    """Partner posts a reply to a low-rating ticket. Ops can review
    before closing the ticket."""
    partner = await _get_partner(request.headers.get("authorization",""))
    t = await db.review_tickets.find_one(
        {"id": tid, "provider_id": partner["id"]}, {"_id": 0})
    if not t: raise HTTPException(404, "Ticket not found or not yours")
    reply = {"at": now_iso(), "by_partner_id": partner["id"],
              "partner_name": partner.get("name"),
              "text": body.reply}
    await db.review_tickets.update_one(
        {"id": tid},
        {"$push": {"replies": reply},
          "$set": {"partner_replied_at": now_iso(),
                    "status": "partner_replied" if t["status"] == "open" else t["status"]}})
    return {"ok": True, "reply": reply}


# ==================================================================
# Iter 229 · AE Cluster alerts · Zip email helper
# ==================================================================
async def check_ae_clusters() -> int:
    """When >=3 sentinel/severe AEs from the same provider hit the log
    in 30 days, auto-open a P0 ticket to the medical officer.
    Idempotent — de-dupes by (provider_id, month) via `cluster_key`."""
    since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    pipeline = [
        {"$match": {"created_at": {"$gte": since},
                       "severity": {"$in": ["severe","sentinel"]},
                       "provider_id": {"$ne": None}}},
        {"$group": {"_id": {"tenant": "$tenant_id",
                                "provider": "$provider_id"},
                      "n": {"$sum": 1},
                      "ae_ids": {"$push": "$id"},
                      "ae_nos": {"$push": "$ae_no"}}},
        {"$match": {"n": {"$gte": 3}}},
    ]
    opened = 0
    async for row in db.adverse_events.aggregate(pipeline):
        tenant_id = row["_id"]["tenant"]
        pid = row["_id"]["provider"]
        month_key = datetime.now(timezone.utc).strftime("%Y%m")
        cluster_key = f"{pid}·{month_key}"
        if await db.ae_cluster_alerts.find_one({"cluster_key": cluster_key}):
            continue   # already alerted this month
        alert = {
            "id": new_id(),
            "cluster_key": cluster_key,
            "tenant_id": tenant_id,
            "provider_id": pid,
            "severity_count": row["n"],
            "ae_ids": row["ae_ids"],
            "ae_nos": row["ae_nos"],
            "priority": "P0",
            "status": "open",
            "at": now_iso(),
        }
        await db.ae_cluster_alerts.insert_one(alert)
        # In-app notification to Medical Officer
        await db.notifications.insert_one({
            "id": new_id(),
            "tenant_id": tenant_id,
            "recipient_type": "role",
            "recipient_id": "medical_officer",
            "kind": "ae.cluster.p0",
            "at": now_iso(),
            "title": f"P0 · AE cluster · {row['n']} severe events at provider {pid[:8]}",
            "body": f"Provider {pid} has {row['n']} severe/sentinel adverse events "
                     f"in the last 30 days: {', '.join(row['ae_nos'][:5])}. "
                     f"Please review immediately.",
            "meta": {"cluster_key": cluster_key, "provider_id": pid,
                       "ae_ids": row["ae_ids"]},
        })
        opened += 1
    return opened


@router.get("/adverse-events/cluster-alerts")
async def list_cluster_alerts(status: str = "open",
                                 user: dict = Depends(ADMIN_DEP)):
    q = {"tenant_id": user["tenant_id"]}
    if status != "all": q["status"] = status
    rows = await db.ae_cluster_alerts.find(q, {"_id": 0}).sort(
        "at", -1).to_list(200)
    return {"alerts": rows, "count": len(rows)}


@router.post("/adverse-events/cluster-alerts/run-now")
async def run_cluster_check(user: dict = Depends(ADMIN_DEP)):
    n = await check_ae_clusters()
    return {"opened": n}


@router.post("/adverse-events/cluster-alerts/{cid}/close")
async def close_cluster_alert(cid: str, user: dict = Depends(ADMIN_DEP)):
    r = await db.ae_cluster_alerts.update_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"$set": {"status":"closed", "closed_at": now_iso(),
                    "closed_by": user["id"]}})
    if not r.matched_count: raise HTTPException(404, "Alert not found")
    return {"closed": True}


# ---- Zip Email Helper ---------------------------------------------
class ZipEmailIn(BaseModel):
    subject: Optional[str] = None
    body_template: Optional[str] = None


@router.post("/payouts/runs/{run_id}/email-statements")
async def email_statements(run_id: str, body: ZipEmailIn,
                              user: dict = Depends(ADMIN_DEP)):
    """Queue an outbound email per partner with their PDF as attachment.
    Writes `outbound_messages` rows with `channel=email`,
    `template=payout_statement`, and `pdf_b64` attached in `meta`.
    The Resend adapter reads these and sends. Idempotent per run:
    once emailed for a partner, subsequent calls skip that partner."""
    import base64 as _b64
    rows = await db.provider_payouts.find(
        {"run_id": run_id, "tenant_id": user["tenant_id"]},
        {"_id": 0}).to_list(1000)
    if not rows: raise HTTPException(404, "Run not found or empty")
    subject = body.subject or f"Rescigo payout statement · run {run_id[:8]}"
    template = body.body_template or (
        "Hi {name},\n\nPlease find your Rescigo payout statement attached.\n"
        "Net payable: INR {net} · Period {frm} to {to}.\n\n"
        "Reconcile within 7 days and reach out at ops@rescigo for any query.\n\n"
        "— Rescigo Finance")
    queued = 0; skipped = 0
    for r in rows:
        pid = r["provider_id"]
        p = await db.service_partners.find_one(
            {"id": pid}, {"_id": 0, "name": 1, "email": 1})
        if not p or not p.get("email"):
            skipped += 1; continue
        # Idempotency check
        if await db.outbound_messages.find_one({
            "template": "payout_statement",
            "meta.run_id": run_id,
            "meta.provider_id": pid,
        }):
            skipped += 1; continue
        pdf_bytes = _render_payout_pdf(r, run_id)
        pdf_b64 = _b64.b64encode(pdf_bytes).decode()
        body_text = template.format(
            name=p.get("name") or pid[:8],
            net=f"{r['net_payable']:,.2f}",
            frm=r.get("from_date","?"), to=r.get("to_date","?"))
        await db.outbound_messages.insert_one({
            "id": new_id(),
            "to_email": p["email"],
            "channel": "email",
            "template": "payout_statement",
            "subject": subject,
            "body": body_text,
            "attachments": [{"filename": f"payout_{pid[:6]}.pdf",
                              "content_type": "application/pdf",
                              "pdf_b64_len": len(pdf_b64)}],   # size hint only
            "meta": {"run_id": run_id, "provider_id": pid,
                       "pdf_b64": pdf_b64},
            "status": "queued",
            "at": now_iso(),
        })
        queued += 1
    return {"queued": queued, "skipped": skipped, "total_partners": len(rows)}

