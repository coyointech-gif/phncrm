"""Read-only live data API for a private Custom GPT, protected by revocable access keys."""
import hashlib
import re
import secrets
import time
import uuid
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from core import ROLE_SUPERADMIN, audit, db, now_iso, require_roles
from sheets_sync_routes import IST, SUMMARY_HEAD, _summary_row

router = APIRouter(tags=["gpt-access"])
_hash = lambda k: hashlib.sha256(k.encode()).hexdigest()  # noqa: E731
MAX = 50
_FAILS: dict = {}


class KeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)


# ---------------- admin key management ----------------
@router.get("/admin/gpt-keys")
async def list_keys(user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    return await db.gpt_access_keys.find(
        {"tenant_id": user["tenant_id"]}, {"_id": 0, "key_hash": 0}).sort("created_at", -1).to_list(100)


@router.post("/admin/gpt-keys")
async def create_key(body: KeyIn, user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    raw = "rsg_gpt_" + secrets.token_urlsafe(32)
    doc = {"id": str(uuid.uuid4()), "tenant_id": user["tenant_id"], "name": body.name.strip(),
           "prefix": raw[:14], "key_hash": _hash(raw), "created_at": now_iso(),
           "created_by": user.get("name") or user["id"], "revoked_at": None,
           "last_used_at": None, "use_count": 0}
    await db.gpt_access_keys.insert_one(dict(doc))
    await audit(user["tenant_id"], user["id"], "gpt.key.create", doc["name"], meta={"prefix": doc["prefix"]})
    doc.pop("key_hash")
    return doc | {"key": raw}


@router.delete("/admin/gpt-keys/{kid}")
async def revoke_key(kid: str, user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    r = await db.gpt_access_keys.update_one(
        {"id": kid, "tenant_id": user["tenant_id"], "revoked_at": None}, {"$set": {"revoked_at": now_iso()}})
    if not r.matched_count:
        raise HTTPException(404, "Key not found or already revoked")
    await audit(user["tenant_id"], user["id"], "gpt.key.revoke", kid)
    return {"revoked": True}


# ---------------- GPT auth ----------------
async def gpt_key(request: Request) -> dict:
    ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "")).split(",")[0].strip()
    now = time.time()
    fails = [t for t in _FAILS.get(ip, []) if now - t < 600]
    if len(fails) >= 10:
        raise HTTPException(429, "Too many invalid key attempts. Try again in 10 minutes.")
    hdr = request.headers.get("Authorization", "")
    raw = hdr[7:].strip() if hdr.startswith("Bearer ") else ""
    k = await db.gpt_access_keys.find_one({"key_hash": _hash(raw), "revoked_at": None},
                                          {"_id": 0, "key_hash": 0}) if raw else None
    if not k:
        _FAILS[ip] = fails + [now]
        raise HTTPException(401, "Invalid or revoked access key" if raw else "Missing access key")
    _FAILS.pop(ip, None)
    await db.gpt_access_keys.update_one({"id": k["id"]}, {"$set": {"last_used_at": now_iso()}, "$inc": {"use_count": 1}})
    await audit(k["tenant_id"], f"gpt:{k['name']}", "gpt.read", request.url.path,
                meta={"query": dict(request.query_params)})
    return k


def _day(date: Optional[str]) -> datetime:
    if not date:
        return datetime.now(IST)
    try:
        return datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=IST, hour=12)
    except ValueError:
        raise HTTPException(400, "date must be YYYY-MM-DD")


def _utc_range(d: datetime) -> dict:
    from datetime import timezone
    d0 = d.replace(hour=0, minute=0, second=0, microsecond=0)
    return {"$gte": d0.astimezone(timezone.utc).isoformat(),
            "$lt": (d0 + timedelta(days=1)).astimezone(timezone.utc).isoformat()}


async def _dues(tid: str, cids: list) -> dict:
    out = {}
    async for r in db.invoices.aggregate([
        {"$match": {"tenant_id": tid, "customer_id": {"$in": cids}, "payment_status": {"$ne": "paid"},
                    "status": {"$nin": ["draft", "cancelled"]}}},
        {"$group": {"_id": "$customer_id", "due": {"$sum": {"$subtract": [
            {"$ifNull": ["$total", 0]}, {"$ifNull": ["$amount_paid", 0]}]}}, "n": {"$sum": 1}}}]):
        out[r["_id"]] = {"outstanding": round(float(r["due"] or 0), 2), "unpaid_invoices": r["n"]}
    return out


# ---------------- read-only data ----------------
@router.get("/gpt/v1/summary", operation_id="getDailySummary")
async def gpt_summary(date: Optional[str] = None, k: dict = Depends(gpt_key)):
    """Day totals: SRs created/completed, invoices, billed, collected, open tickets, new customers."""
    tid = k["tenant_id"]
    row = await _summary_row(tid, _day(date))
    out = dict(zip([h.replace(" (₹)", "_inr").replace(" ", "_").lower() for h in SUMMARY_HEAD], row))
    out["as_of"] = out.pop("synced_at")
    out["srs_pending_now"] = await db.service_requests.count_documents(
        {"tenant_id": tid, "status": {"$in": ["NEW", "SCHEDULED"]}})
    out["drafts_waiting_verification"] = await db.invoices.count_documents({"tenant_id": tid, "status": "draft"})
    return out


@router.get("/gpt/v1/customers", operation_id="searchCustomers")
async def gpt_customers(q: str = Query(min_length=2), k: dict = Depends(gpt_key)):
    """Find customers by name, phone or customer code."""
    tid = k["tenant_id"]
    rx = {"$regex": re.escape(q), "$options": "i"}
    rows = await db.customers.find(
        {"tenant_id": tid, "$or": [{"name": rx}, {"phone": rx}, {"customer_code": rx}]},
        {"_id": 0, "id": 1, "customer_code": 1, "name": 1, "phone": 1, "status": 1, "address": 1,
         "created_at": 1}).limit(20).to_list(20)
    dues = await _dues(tid, [r["id"] for r in rows])
    return [r | dues.get(r["id"], {"outstanding": 0, "unpaid_invoices": 0}) for r in rows]


@router.get("/gpt/v1/customers/{cid}/history", operation_id="getCustomerHistory")
async def gpt_customer_history(cid: str, k: dict = Depends(gpt_key)):
    """Customer profile, outstanding dues, last 20 invoices, service requests and payments."""
    tid = k["tenant_id"]
    c = await db.customers.find_one({"tenant_id": tid, "$or": [{"id": cid}, {"customer_code": cid}]},
                                    {"_id": 0, "id": 1, "customer_code": 1, "name": 1, "phone": 1,
                                     "email": 1, "address": 1, "status": 1, "package_id": 1, "created_at": 1})
    if not c:
        raise HTTPException(404, "Customer not found")
    inv = await db.invoices.find({"tenant_id": tid, "customer_id": c["id"]}, {
        "_id": 0, "invoice_no": 1, "date": 1, "service_date": 1, "total": 1, "amount_paid": 1,
        "payment_status": 1, "status": 1, "field_staff_name": 1}).sort("created_at", -1).limit(20).to_list(20)
    srs = await db.service_requests.find({"tenant_id": tid, "customer_id": c["id"]}, {
        "_id": 0, "request_no": 1, "status": 1, "priority": 1, "scheduled_date": 1, "created_at": 1,
        "completed_at": 1}).sort("created_at", -1).limit(20).to_list(20)
    pays = await db.payments.find({"tenant_id": tid, "customer_id": c["id"]}, {
        "_id": 0, "amount": 1, "status": 1, "method": 1, "invoice_no": 1, "created_at": 1}
    ).sort("created_at", -1).limit(20).to_list(20)
    return {"customer": c, **(await _dues(tid, [c["id"]])).get(c["id"], {"outstanding": 0, "unpaid_invoices": 0}),
            "invoices": inv, "service_requests": srs, "payments": pays}


@router.get("/gpt/v1/dues", operation_id="listOutstandingDues")
async def gpt_dues(min_amount: float = 1, limit: int = Query(20, ge=1, le=MAX), k: dict = Depends(gpt_key)):
    """Customers with the highest unpaid balance."""
    tid = k["tenant_id"]
    rows = await db.invoices.aggregate([
        {"$match": {"tenant_id": tid, "payment_status": {"$ne": "paid"}, "status": {"$nin": ["draft", "cancelled"]}}},
        {"$group": {"_id": "$customer_id", "outstanding": {"$sum": {"$subtract": [
            {"$ifNull": ["$total", 0]}, {"$ifNull": ["$amount_paid", 0]}]}},
            "unpaid_invoices": {"$sum": 1}, "oldest_invoice_date": {"$min": "$date"}}},
        {"$match": {"outstanding": {"$gte": min_amount}}},
        {"$sort": {"outstanding": -1}}, {"$limit": limit}]).to_list(limit)
    names = {c["id"]: c async for c in db.customers.find(
        {"tenant_id": tid, "id": {"$in": [r["_id"] for r in rows]}},
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1})}
    return [{"customer_id": r["_id"], **{k2: v for k2, v in (names.get(r["_id"]) or {}).items() if k2 != "id"},
             "outstanding": round(float(r["outstanding"]), 2), "unpaid_invoices": r["unpaid_invoices"],
             "oldest_invoice_date": r.get("oldest_invoice_date")} for r in rows]


@router.get("/gpt/v1/service-requests", operation_id="listServiceRequests")
async def gpt_srs(status: Optional[str] = None, priority: Optional[str] = None,
                  date: Optional[str] = None, request_no: Optional[str] = None,
                  limit: int = Query(20, ge=1, le=MAX), k: dict = Depends(gpt_key)):
    """Service requests filtered by status (NEW, SCHEDULED, COMPLETED, CANCELLED), priority, created date or SR number."""
    tid = k["tenant_id"]
    q: dict = {"tenant_id": tid, "status": {"$ne": "DELETED"}}
    if status:
        q["status"] = status.upper()
    if priority:
        q["priority"] = priority.upper()
    if request_no:
        q["request_no"] = request_no.upper()
    if date:
        q["created_at"] = _utc_range(_day(date))
    rows = await db.service_requests.find(q, {
        "_id": 0, "request_no": 1, "status": 1, "priority": 1, "source": 1, "scheduled_date": 1,
        "scheduled_slot": 1, "customer_id": 1, "assigned_staff_id": 1, "amount": 1, "invoice_id": 1,
        "created_at": 1, "completed_at": 1}).sort("created_at", -1).limit(limit).to_list(limit)
    cids = list({r.get("customer_id") for r in rows if r.get("customer_id")})
    sids = list({r.get("assigned_staff_id") for r in rows if r.get("assigned_staff_id")})
    cn = {c["id"]: c async for c in db.customers.find({"tenant_id": tid, "id": {"$in": cids}}, {"_id": 0, "id": 1, "name": 1, "phone": 1})}
    sn = {s["id"]: s["name"] async for s in db.field_staff.find({"tenant_id": tid, "id": {"$in": sids}}, {"_id": 0, "id": 1, "name": 1})}
    for r in rows:
        c = cn.get(r.get("customer_id")) or {}
        r["customer_name"], r["customer_phone"] = c.get("name"), c.get("phone")
        r["assigned_staff_name"] = sn.get(r.get("assigned_staff_id"))
    return {"total_matching": await db.service_requests.count_documents(q), "items": rows}


@router.get("/gpt/v1/staff-performance", operation_id="getStaffPerformance")
async def gpt_staff(date_from: Optional[str] = None, date_to: Optional[str] = None, k: dict = Depends(gpt_key)):
    """Per field staff: invoices, amount billed and collected by service date (defaults to today)."""
    tid = k["tenant_id"]
    d1 = _day(date_from).strftime("%Y-%m-%d")
    d2 = _day(date_to).strftime("%Y-%m-%d") if date_to else d1
    rows = await db.invoices.aggregate([
        {"$match": {"tenant_id": tid, "service_date": {"$gte": d1, "$lte": d2},
                    "status": {"$nin": ["draft", "cancelled"]}}},
        {"$group": {"_id": {"$ifNull": ["$field_staff_name", "Office"]}, "invoices": {"$sum": 1},
                    "billed": {"$sum": {"$ifNull": ["$total", 0]}},
                    "collected": {"$sum": {"$ifNull": ["$amount_paid", 0]}}}},
        {"$sort": {"billed": -1}}]).to_list(200)
    return {"service_date_from": d1, "service_date_to": d2, "staff": [
        {"staff": r["_id"] or "Office", "invoices": r["invoices"], "billed": round(float(r["billed"]), 2),
         "collected": round(float(r["collected"]), 2)} for r in rows]}


@router.get("/gpt/v1/tickets", operation_id="listOpenTickets")
async def gpt_tickets(older_than_days: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=MAX),
                      k: dict = Depends(gpt_key)):
    """Open tickets, optionally only those older than N days."""
    from datetime import timezone
    tid = k["tenant_id"]
    q: dict = {"tenant_id": tid, "status": {"$nin": ["closed", "resolved"]}}
    if older_than_days:
        q["created_at"] = {"$lt": (datetime.now(timezone.utc) - timedelta(days=older_than_days)).isoformat()}
    rows = await db.tickets.find(q, {"_id": 0, "ticket_no": 1, "customer_name": 1, "phone": 1, "issue": 1,
                                     "priority": 1, "status": 1, "assigned_to_names": 1, "created_at": 1}
                                 ).sort("created_at", 1).limit(limit).to_list(limit)
    return {"total_matching": await db.tickets.count_documents(q), "items": rows}


@router.get("/gpt/v1/openapi.json", include_in_schema=False)
async def gpt_openapi(request: Request):
    from finance_routes import _public_base_url
    from public_urls import PRODUCTION_BASE_URL, _is_safe
    base = _public_base_url(request)
    base = base if _is_safe(base) else PRODUCTION_BASE_URL
    paths = {}
    for r in router.routes:
        if not getattr(r, "path", "").startswith("/gpt/v1/") or r.path.endswith("openapi.json"):
            continue
        params = []
        for p in r.dependant.query_params + r.dependant.path_params:
            params.append({"name": p.name, "in": "path" if p in r.dependant.path_params else "query",
                           "required": p in r.dependant.path_params or p.required,
                           "schema": {"type": {float: "number", int: "integer"}.get(
                               getattr(p.field_info, "annotation", str), "string")}})
        paths["/api" + r.path] = {"get": {"operationId": r.operation_id, "summary": (r.endpoint.__doc__ or "").strip(),
                                          "parameters": params,
                                          "responses": {"200": {"description": "OK"}}}}
    return {"openapi": "3.1.0",
            "info": {"title": "Rescigo Data (read-only)", "version": "1.0.0",
                     "description": "Live read-only Rescigo Health operations data."},
            "servers": [{"url": base}], "paths": paths,
            "components": {"schemas": {}, "securitySchemes": {"bearerAuth": {"type": "http", "scheme": "bearer"}}},
            "security": [{"bearerAuth": []}]}
