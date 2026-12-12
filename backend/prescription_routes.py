"""Pharmacy prescriptions: customer upload (file / camera), patient + doctor, upload-only requests
the pharmacy prepares, or attached to a cart order (shown on the pharmacy invoice).
Superadmin settings live in Health Operations."""
import asyncio
import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, get_current_customer, require_roles
from service_partners_routes import get_current_partner
from storage import APP_NAME, get_object, put_object

customer_router = APIRouter(prefix="/me/prescriptions", tags=["prescriptions"])
admin_router = APIRouter(prefix="/crm/prescriptions", tags=["prescriptions"])
partner_router = APIRouter(prefix="/service-partners/me/prescriptions", tags=["prescriptions"])

OPS = require_roles("superadmin", "admin", "manager")
ALLOWED = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/heic": "heic", "application/pdf": "pdf"}
MAX_BYTES = 10 * 1024 * 1024
STATUSES = ["draft", "submitted", "reviewing", "quoted", "ordered", "fulfilled", "rejected", "cancelled"]
DEFAULTS = {"enabled": True, "required_for_rx_items": False}


async def rx_settings(tid: str) -> dict:
    d = await db.health_ops_settings.find_one({"tenant_id": tid}, {"_id": 0}) or {}
    return {**DEFAULTS, **(d.get("prescriptions") or {})}


class RxFile(BaseModel):
    path: str
    name: Optional[str] = None
    content_type: str
    size: int = 0


class RxIn(BaseModel):
    files: List[RxFile] = Field(..., min_length=1, max_length=5)
    patient_name: str = Field(..., min_length=2, max_length=80)
    loved_one_id: Optional[str] = None
    patient_age: Optional[int] = Field(None, ge=0, le=120)
    doctor_name: str = Field(..., min_length=2, max_length=80)
    notes: Optional[str] = Field(None, max_length=500)
    mode: str = "upload_only"          # upload_only | order
    partner_id: Optional[str] = None   # pharmacy that should prepare it
    delivery_address: Optional[str] = Field(None, max_length=300)


def _public(rx: dict) -> dict:
    rx.pop("_id", None)
    return rx


@customer_router.get("/settings")
async def cust_rx_settings(cust: dict = Depends(get_current_customer)):
    return await rx_settings(cust["tenant_id"])


@customer_router.post("/upload")
async def cust_rx_upload(file: UploadFile = File(...), cust: dict = Depends(get_current_customer)):
    if not (await rx_settings(cust["tenant_id"]))["enabled"]:
        raise HTTPException(403, "Prescription upload is switched off")
    ctype = (file.content_type or "").lower()
    if ctype not in ALLOWED:
        raise HTTPException(400, "Upload a photo (JPG, PNG, WEBP, HEIC) or a PDF")
    data = await file.read()
    if not data:
        raise HTTPException(400, "The file is empty")
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File is larger than 10 MB")
    path = f"{APP_NAME}/prescriptions/{cust['tenant_id']}/{cust['id']}/{uuid.uuid4().hex}.{ALLOWED[ctype]}"
    await asyncio.to_thread(put_object, path, data, ctype)
    return {"path": path, "name": (file.filename or "prescription")[:120], "content_type": ctype, "size": len(data)}


@customer_router.post("")
async def cust_rx_create(body: RxIn, cust: dict = Depends(get_current_customer)):
    if not (await rx_settings(cust["tenant_id"]))["enabled"]:
        raise HTTPException(403, "Prescription upload is switched off")
    prefix = f"{APP_NAME}/prescriptions/{cust['tenant_id']}/{cust['id']}/"
    if any(not f.path.startswith(prefix) for f in body.files):
        raise HTTPException(400, "Upload the prescription files first")
    if body.mode not in ("upload_only", "order"):
        raise HTTPException(400, "mode must be upload_only or order")
    partner = None
    if body.partner_id:
        partner = await db.service_partners.find_one({"id": body.partner_id, "tenant_id": cust["tenant_id"], "is_active": True},
                                                     {"_id": 0, "id": 1, "name": 1})
        if not partner:
            raise HTTPException(404, "Pharmacy not found")
    seq = await db.counters.find_one_and_update({"_id": f"rx:{cust['tenant_id']}"}, {"$inc": {"n": 1}}, upsert=True, return_document=True)
    doc = {
        "id": new_id(), "rx_no": f"RX-{seq['n']:05d}", "tenant_id": cust["tenant_id"],
        "customer_id": cust["id"], "customer_name": cust.get("name") or cust.get("phone"), "customer_phone": cust.get("phone"),
        "files": [f.model_dump() for f in body.files],
        "patient_name": body.patient_name.strip(), "loved_one_id": body.loved_one_id, "patient_age": body.patient_age,
        "doctor_name": body.doctor_name.strip(), "notes": (body.notes or "").strip() or None,
        "mode": body.mode, "partner_id": partner and partner["id"], "partner_name": partner and partner["name"],
        "delivery_address": body.delivery_address, "status": "submitted", "order_id": None, "order_no": None,
        "reply_note": None, "quote_amount": None,
        "history": [{"status": "submitted", "at": now_iso(), "by": "customer"}],
        "created_at": now_iso(), "updated_at": now_iso(),
    }
    await db.prescriptions.insert_one(doc)
    return _public(doc)


@customer_router.get("")
async def cust_rx_list(cust: dict = Depends(get_current_customer)):
    rows = await db.prescriptions.find({"customer_id": cust["id"]}, {"_id": 0, "history": 0}).sort("created_at", -1).to_list(100)
    return {"prescriptions": rows}


async def _file(rx: Optional[dict], idx: int):
    if not rx:
        raise HTTPException(404, "Prescription not found")
    if idx < 0 or idx >= len(rx.get("files") or []):
        raise HTTPException(404, "File not found")
    data, ctype = await asyncio.to_thread(get_object, rx["files"][idx]["path"])
    return Response(content=data, media_type=rx["files"][idx].get("content_type") or ctype,
                    headers={"Cache-Control": "private, max-age=300"})


@customer_router.get("/{rid}/file/{idx}")
async def cust_rx_file(rid: str, idx: int, cust: dict = Depends(get_current_customer)):
    return await _file(await db.prescriptions.find_one({"id": rid, "customer_id": cust["id"]}, {"_id": 0}), idx)


@customer_router.post("/{rid}/cancel")
async def cust_rx_cancel(rid: str, cust: dict = Depends(get_current_customer)):
    r = await db.prescriptions.update_one(
        {"id": rid, "customer_id": cust["id"], "status": {"$in": ["submitted", "reviewing", "quoted"]}},
        {"$set": {"status": "cancelled", "updated_at": now_iso()},
         "$push": {"history": {"status": "cancelled", "at": now_iso(), "by": "customer"}}})
    if not r.matched_count:
        raise HTTPException(400, "This prescription can no longer be cancelled")
    return {"ok": True}


# ───────────── Health Operations (superadmin / admin / manager)
class RxSettingsIn(BaseModel):
    enabled: bool
    required_for_rx_items: bool


@admin_router.get("/settings")
async def admin_rx_settings(user: dict = Depends(OPS)):
    return await rx_settings(user["tenant_id"])


@admin_router.put("/settings")
async def admin_rx_settings_save(body: RxSettingsIn, user: dict = Depends(require_roles("superadmin", "admin"))):
    await db.health_ops_settings.update_one({"tenant_id": user["tenant_id"]},
                                            {"$set": {"prescriptions": body.model_dump(), "updated_at": now_iso()}}, upsert=True)
    return body.model_dump()


@admin_router.get("")
async def admin_rx_list(status: Optional[str] = None, q: Optional[str] = None, user: dict = Depends(OPS)):
    qd = {"tenant_id": user["tenant_id"]}
    if status:
        qd["status"] = status
    if q:
        import re
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        qd["$or"] = [{"rx_no": rx}, {"patient_name": rx}, {"doctor_name": rx}, {"customer_name": rx}, {"customer_phone": rx}, {"order_no": rx}]
    rows = await db.prescriptions.find(qd, {"_id": 0}).sort("created_at", -1).to_list(300)
    counts = {s: 0 for s in STATUSES}
    async for r in db.prescriptions.find({"tenant_id": user["tenant_id"]}, {"_id": 0, "status": 1}):
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {"prescriptions": rows, "counts": counts}


class RxStatusIn(BaseModel):
    status: str
    reply_note: Optional[str] = Field(None, max_length=500)
    quote_amount: Optional[float] = Field(None, ge=0)


@admin_router.patch("/{rid}")
async def admin_rx_update(rid: str, body: RxStatusIn, user: dict = Depends(OPS)):
    if body.status not in STATUSES:
        raise HTTPException(400, "Unknown status")
    rx = await db.prescriptions.find_one({"id": rid, "tenant_id": user["tenant_id"]}, {"_id": 0, "id": 1})
    if not rx:
        raise HTTPException(404, "Prescription not found")
    upd = {"status": body.status, "updated_at": now_iso()}
    if body.reply_note is not None:
        upd["reply_note"] = body.reply_note.strip() or None
    if body.quote_amount is not None:
        upd["quote_amount"] = round(body.quote_amount, 2)
    await db.prescriptions.update_one({"id": rid}, {"$set": upd, "$push": {"history": {
        "status": body.status, "at": now_iso(), "by": user.get("name") or user.get("email"), "note": body.reply_note}}})
    return await db.prescriptions.find_one({"id": rid}, {"_id": 0})


@admin_router.get("/{rid}/file/{idx}")
async def admin_rx_file(rid: str, idx: int, user: dict = Depends(OPS)):
    return await _file(await db.prescriptions.find_one({"id": rid, "tenant_id": user["tenant_id"]}, {"_id": 0}), idx)


# ───────────── Pharmacy partner: files for its own orders / requests
@partner_router.get("/{rid}/file/{idx}")
async def partner_rx_file(rid: str, idx: int, ctx: dict = Depends(get_current_partner)):
    pid = ctx["partner"]["id"]
    rx = await db.prescriptions.find_one({"id": rid, "tenant_id": ctx["partner"]["tenant_id"]}, {"_id": 0})
    if rx and rx.get("partner_id") != pid and not await db.partner_orders.find_one({"prescription.id": rid, "partner_id": pid}, {"_id": 1}):
        rx = None
    return await _file(rx, idx)
