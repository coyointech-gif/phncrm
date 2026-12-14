"""Partner-owned stock on top of the master: pharmacy batches with expiry control and serialised equipment units."""
import csv
import io
import re
from datetime import date
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from core import db, new_id, now_iso, require_roles, csv_safe_row
from service_partners_routes import get_current_partner

router = APIRouter(tags=["master-db"])
WRITE = Depends(require_roles("superadmin", "admin"))
READ = Depends(require_roles("superadmin", "admin", "manager", "compliance_officer"))
MED_KINDS = {"pharmacy", "medicine_delivery"}
EQ_KINDS = {"equipment_sale", "equipment_rental", "rental_delivery"}


def _today():
    return date.today().isoformat()


def _owner(ctx, kinds):
    p = ctx["partner"]
    if p.get("subcategory") not in kinds:
        raise HTTPException(403, "This section is not available for your partner type")
    if (ctx["user"].get("role") or "") == "op_desk":
        raise HTTPException(403, "Not allowed for reception staff")
    return p


def saleable_q(partner_id, medicine_id=None):
    q = {"partner_id": partner_id, "status": "active", "exp_date": {"$gte": _today()}, "qty": {"$gt": 0}}
    if medicine_id:
        q["medicine_id"] = medicine_id
    return q


async def saleable_qty(partner_id, medicine_id) -> int:
    med = await db.mdb_medicines.find_one({"id": medicine_id}, {"market_status": 1, "status": 1})
    if not med or med.get("market_status") == "recalled" or med.get("status") == "inactive":
        return 0
    agg = await db.mdb_pharmacy_stock.aggregate([{"$match": saleable_q(partner_id, medicine_id)}, {"$group": {"_id": None, "n": {"$sum": "$qty"}}}]).to_list(1)
    return int(agg[0]["n"]) if agg else 0


async def sync_listing(partner_id, medicine_id):
    qty = await saleable_qty(partner_id, medicine_id)
    await db.partner_products.update_many({"partner_id": partner_id, "mdb_medicine_id": medicine_id}, {"$set": {"stock": qty, "updated_at": now_iso()}})


async def consume_fefo(partner_id, medicine_id, qty, order_id):
    left = qty
    for b in await db.mdb_pharmacy_stock.find(saleable_q(partner_id, medicine_id), {"_id": 0}).sort("exp_date", 1).to_list(200):
        take = min(left, b["qty"])
        await db.mdb_pharmacy_stock.update_one({"id": b["id"]}, {"$inc": {"qty": -take}})
        await db.mdb_stock_moves.insert_one({"id": new_id(), "partner_id": partner_id, "stock_id": b["id"], "medicine_id": medicine_id, "qty": -take, "order_id": order_id, "kind": "sale", "at": now_iso()})
        left -= take
        if not left:
            break
    await sync_listing(partner_id, medicine_id)


async def restore_order(order_id):
    for m in await db.mdb_stock_moves.find({"order_id": order_id, "kind": "sale"}, {"_id": 0}).to_list(100):
        await db.mdb_pharmacy_stock.update_one({"id": m["stock_id"]}, {"$inc": {"qty": -m["qty"]}})
        await db.mdb_stock_moves.update_one({"id": m["id"]}, {"$set": {"kind": "sale_reversed"}})
        await sync_listing(m["partner_id"], m["medicine_id"])


async def quarantine_medicine(tid, medicine_id, reason, batches=None):
    q = {"tenant_id": tid, "medicine_id": medicine_id, "status": {"$in": ["active", "quarantine"]}}
    if batches:
        q["batch"] = {"$in": batches}
    rows = await db.mdb_pharmacy_stock.find(q, {"_id": 0, "id": 1, "partner_id": 1, "batch": 1}).to_list(5000)
    await db.mdb_pharmacy_stock.update_many(q, {"$set": {"status": "recalled", "status_reason": reason, "status_at": now_iso()}})
    from mdb_compliance import partner_alert
    med = await db.mdb_medicines.find_one({"id": medicine_id}, {"name": 1, "strength": 1}) or {}
    for pid in {r["partner_id"] for r in rows}:
        await sync_listing(pid, medicine_id)
        await partner_alert(tid, pid, "recall", f"RECALL: {med.get('name')} {med.get('strength') or ''} — batches {', '.join(r['batch'] for r in rows if r['partner_id'] == pid)} are blocked from sale", medicine_id)
    return len(rows)


async def stock_sweep(tid, st):
    today = date.today()
    await db.mdb_pharmacy_stock.update_many({"tenant_id": tid, "status": "quarantine", "exp_date": {"$lt": _today()}}, {"$set": {"status": "expired", "status_at": now_iso()}})
    for b in await db.mdb_pharmacy_stock.find({"tenant_id": tid, "status": "active", "qty": {"$gt": 0}}, {"_id": 0}).to_list(50000):
        left = (date.fromisoformat(b["exp_date"]) - today).days
        from mdb_compliance import partner_alert
        if left < 0:
            await db.mdb_pharmacy_stock.update_one({"id": b["id"]}, {"$set": {"status": "expired", "status_at": now_iso()}})
            await sync_listing(b["partner_id"], b["medicine_id"])
            await partner_alert(tid, b["partner_id"], "batch_expired", f"Batch {b['batch']} of {b.get('medicine_name')} has expired and is blocked from sale", b["id"], dedupe=f"bexp:{b['id']}")
            continue
        for th in sorted(st["expiry_alert_days"]):
            if left <= th:
                await partner_alert(tid, b["partner_id"], "batch_expiry", f"Batch {b['batch']} of {b.get('medicine_name')} expires in {left} days", b["id"], dedupe=f"bwarn:{b['id']}:{th}")
                break


# ---------------- Pharmacy stock ----------------
class StockIn(BaseModel):
    medicine_id: str
    batch: str = Field(min_length=1, max_length=40)
    mfg_date: Optional[str] = None
    exp_date: str
    qty: int = Field(ge=0)
    purchase_rate: Optional[float] = Field(default=None, ge=0)
    selling_rate: float = Field(ge=0)
    mrp: float = Field(ge=0)
    location: Optional[str] = None
    supplier: Optional[str] = None
    invoice_ref: Optional[str] = None
    reorder_level: Optional[int] = Field(default=None, ge=0)
    list_for_sale: bool = True


class StockUpd(BaseModel):
    qty: Optional[int] = Field(default=None, ge=0)
    purchase_rate: Optional[float] = Field(default=None, ge=0)
    selling_rate: Optional[float] = Field(default=None, ge=0)
    mrp: Optional[float] = Field(default=None, ge=0)
    location: Optional[str] = None
    supplier: Optional[str] = None
    invoice_ref: Optional[str] = None
    reorder_level: Optional[int] = Field(default=None, ge=0)
    reason: Optional[str] = None


def check_batch(body: dict):
    try:
        exp = date.fromisoformat(body["exp_date"])
        mfg = date.fromisoformat(body["mfg_date"]) if body.get("mfg_date") else None
    except (ValueError, TypeError):
        raise HTTPException(400, "Dates must be YYYY-MM-DD")
    if exp <= date.today():
        raise HTTPException(400, "This batch has already expired")
    if mfg and (mfg >= exp or mfg > date.today()):
        raise HTTPException(400, "Manufacture date must be before expiry and not in the future")
    if body.get("selling_rate") is not None and body.get("mrp") is not None and body["selling_rate"] > body["mrp"]:
        raise HTTPException(400, "Selling rate cannot be above MRP")


async def add_batch(p, body: dict, by):
    tid = p["tenant_id"]
    med = await db.mdb_medicines.find_one({"tenant_id": tid, "id": body["medicine_id"], "status": "active"}, {"_id": 0})
    if not med:
        raise HTTPException(400, "Pick an active medicine from the master (new medicines must be approved first)")
    if med.get("market_status") in ("recalled", "discontinued"):
        raise HTTPException(400, f"This medicine is {med['market_status']} and cannot be stocked")
    check_batch(body)
    if await db.mdb_pharmacy_stock.find_one({"partner_id": p["id"], "medicine_id": med["id"], "batch": body["batch"].strip().upper()}, {"_id": 1}):
        raise HTTPException(409, "This batch is already in your stock. Update its quantity instead.")
    doc = {"id": new_id(), "tenant_id": tid, "partner_id": p["id"], "medicine_id": med["id"], "medicine_name": med["name"], "strength": med.get("strength"), "form": med.get("form"),
           "rx_required": bool(med.get("rx_required")), "schedule": med.get("schedule"), **{k: v for k, v in body.items() if k not in ("medicine_id", "list_for_sale")},
           "batch": body["batch"].strip().upper(), "status": "active", "created_by": by, "created_at": now_iso(), "updated_at": now_iso()}
    await db.mdb_pharmacy_stock.insert_one(doc)
    doc.pop("_id", None)
    await db.mdb_stock_moves.insert_one({"id": new_id(), "partner_id": p["id"], "stock_id": doc["id"], "medicine_id": med["id"], "qty": doc["qty"], "kind": "receive", "by": by, "at": now_iso()})
    if body.get("list_for_sale", True) and not await db.partner_products.find_one({"partner_id": p["id"], "mdb_medicine_id": med["id"]}, {"_id": 1}):
        await db.partner_products.insert_one({"id": new_id(), "tenant_id": tid, "partner_id": p["id"], "category": p.get("category"), "subcategory": p.get("subcategory"),
                                              "name": f"{med['name']} {med.get('strength') or ''}".strip(), "description": med.get("pack"), "sku": med.get("barcode") or med.get("code"),
                                              "type": "sale", "unit": "pack", "image_url": med.get("image_url"), "product_category": "prescription" if med.get("rx_required") else "otc",
                                              "pack_info": med.get("pack"), "price": body["selling_rate"], "stock": 0, "is_active": True, "mdb_medicine_id": med["id"],
                                              "created_at": now_iso(), "updated_at": now_iso()})
    await sync_listing(p["id"], med["id"])
    return doc


def _with_flags(b):
    left = (date.fromisoformat(b["exp_date"]) - date.today()).days
    return {**b, "days_left": left, "saleable": b["status"] == "active" and left >= 0 and b["qty"] > 0, "low": b.get("reorder_level") is not None and b["qty"] <= b["reorder_level"]}


@router.get("/service-partners/me/mdb/stock")
async def my_stock(q: Optional[str] = None, status: Optional[str] = None, ctx=Depends(get_current_partner)):
    p = _owner(ctx, MED_KINDS)
    flt = {"partner_id": p["id"]}
    if status:
        flt["status"] = status
    if q:
        flt["$or"] = [{"medicine_name": {"$regex": re.escape(q), "$options": "i"}}, {"batch": {"$regex": re.escape(q.upper())}}]
    return [_with_flags(b) for b in await db.mdb_pharmacy_stock.find(flt, {"_id": 0}).sort("exp_date", 1).to_list(2000)]


@router.post("/service-partners/me/mdb/stock")
async def add_my_stock(body: StockIn, ctx=Depends(get_current_partner)):
    p = _owner(ctx, MED_KINDS)
    return _with_flags(await add_batch(p, body.model_dump(), ctx["user"].get("email")))


@router.put("/service-partners/me/mdb/stock/{sid}")
async def upd_my_stock(sid: str, body: StockUpd, ctx=Depends(get_current_partner)):
    p = _owner(ctx, MED_KINDS)
    b = await db.mdb_pharmacy_stock.find_one({"id": sid, "partner_id": p["id"]}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Batch not found")
    upd = body.model_dump(exclude_none=True, exclude={"reason"})
    if (upd.get("selling_rate", b["selling_rate"])) > upd.get("mrp", b["mrp"]):
        raise HTTPException(400, "Selling rate cannot be above MRP")
    if "qty" in upd and upd["qty"] != b["qty"]:
        await db.mdb_stock_moves.insert_one({"id": new_id(), "partner_id": p["id"], "stock_id": sid, "medicine_id": b["medicine_id"], "qty": upd["qty"] - b["qty"], "kind": "adjust",
                                             "reason": body.reason, "by": ctx["user"].get("email"), "at": now_iso()})
    await db.mdb_pharmacy_stock.update_one({"id": sid}, {"$set": {**upd, "updated_at": now_iso()}})
    await sync_listing(p["id"], b["medicine_id"])
    return _with_flags(await db.mdb_pharmacy_stock.find_one({"id": sid}, {"_id": 0}))


class DispenseIn(BaseModel):
    qty: int = Field(gt=0)
    note: Optional[str] = None


@router.post("/service-partners/me/mdb/stock/{sid}/dispense")
async def dispense(sid: str, body: DispenseIn, ctx=Depends(get_current_partner)):
    p = _owner(ctx, MED_KINDS)
    b = await db.mdb_pharmacy_stock.find_one({"id": sid, "partner_id": p["id"]}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Batch not found")
    if not _with_flags(b)["saleable"] or await saleable_qty(p["id"], b["medicine_id"]) == 0:
        raise HTTPException(409, f"Batch {b['batch']} is {b['status'] if b['status'] != 'active' else 'expired'} and blocked from sale")
    if body.qty > b["qty"]:
        raise HTTPException(409, f"Only {b['qty']} left in this batch")
    await db.mdb_pharmacy_stock.update_one({"id": sid}, {"$inc": {"qty": -body.qty}})
    await db.mdb_stock_moves.insert_one({"id": new_id(), "partner_id": p["id"], "stock_id": sid, "medicine_id": b["medicine_id"], "qty": -body.qty, "kind": "dispense", "note": body.note,
                                         "by": ctx["user"].get("email"), "at": now_iso()})
    await sync_listing(p["id"], b["medicine_id"])
    return {"ok": True, "qty": b["qty"] - body.qty}


class QuarIn(BaseModel):
    action: str
    reason: Optional[str] = None


@router.post("/service-partners/me/mdb/stock/{sid}/quarantine")
async def quarantine(sid: str, body: QuarIn, ctx=Depends(get_current_partner)):
    p = _owner(ctx, MED_KINDS)
    b = await db.mdb_pharmacy_stock.find_one({"id": sid, "partner_id": p["id"]}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Batch not found")
    if body.action == "quarantine":
        if not (body.reason or "").strip():
            raise HTTPException(400, "Give a reason")
        st = "quarantine"
    elif body.action == "release":
        if b["status"] != "quarantine":
            raise HTTPException(409, "Only quarantined batches can be released; recalled or expired batches stay blocked")
        if b["exp_date"] < _today():
            await db.mdb_pharmacy_stock.update_one({"id": sid}, {"$set": {"status": "expired", "status_at": now_iso()}})
            raise HTTPException(409, "This batch has expired and stays blocked")
        st = "active"
    else:
        raise HTTPException(400, "Unknown action")
    await db.mdb_pharmacy_stock.update_one({"id": sid}, {"$set": {"status": st, "status_reason": body.reason, "status_at": now_iso()}})
    await sync_listing(p["id"], b["medicine_id"])
    return {"ok": True, "status": st}


@router.get("/service-partners/me/mdb/stock/report")
async def stock_report(days: int = 90, fmt: str = "json", ctx=Depends(get_current_partner)):
    p = _owner(ctx, MED_KINDS)
    rows = [_with_flags(b) for b in await db.mdb_pharmacy_stock.find({"partner_id": p["id"]}, {"_id": 0}).sort("exp_date", 1).to_list(5000)]
    near = [r for r in rows if r["status"] == "active" and 0 <= r["days_left"] <= days and r["qty"] > 0]
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Medicine", "Strength", "Batch", "Mfg", "Expiry", "Days left", "Qty", "MRP", "Selling", "Status", "Location", "Supplier"])
        for r in rows:
            w.writerow(csv_safe_row([r["medicine_name"], r.get("strength"), r["batch"], r.get("mfg_date"), r["exp_date"], r["days_left"], r["qty"], r["mrp"], r["selling_rate"], r["status"], r.get("location"), r.get("supplier")]))
        return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=batch-stock.csv"})
    return {"near_expiry": near, "low_stock": [r for r in rows if r["low"] and r["status"] == "active"], "blocked": [r for r in rows if r["status"] != "active" or r["days_left"] < 0],
            "summary": {"batches": len(rows), "saleable_units": sum(r["qty"] for r in rows if r["saleable"]), "near_expiry": len(near),
                        "stock_value": round(sum(r["qty"] * (r.get("purchase_rate") or 0) for r in rows if r["saleable"]), 2)}}


# ---------------- Admin recall ----------------
class RecallIn(BaseModel):
    medicine_id: str
    batches: Optional[list] = None
    reason: str = Field(min_length=3)


@router.post("/mdb/recalls")
async def recall(body: RecallIn, user=WRITE):
    tid = user["tenant_id"]
    med = await db.mdb_medicines.find_one({"tenant_id": tid, "id": body.medicine_id}, {"_id": 0})
    if not med:
        raise HTTPException(404, "Medicine not found")
    batches = [b.strip().upper() for b in (body.batches or []) if b.strip()]
    if not batches:
        from mdb_catalog import apply_update
        await apply_update(tid, "medicines", med, {"market_status": "recalled"}, user, note=body.reason)
        n = await db.mdb_pharmacy_stock.count_documents({"tenant_id": tid, "medicine_id": med["id"], "status": "recalled"})
    else:
        n = await quarantine_medicine(tid, med["id"], body.reason, batches)
    await db.mdb_recalls.insert_one({"id": new_id(), "tenant_id": tid, "medicine_id": med["id"], "medicine_name": med["name"], "batches": batches, "reason": body.reason,
                                     "by": user.get("email"), "at": now_iso(), "batches_blocked": n})
    return {"ok": True, "batches_blocked": n}


@router.get("/mdb/recalls")
async def list_recalls(user=READ):
    return await db.mdb_recalls.find({"tenant_id": user["tenant_id"]}, {"_id": 0}).sort("at", -1).to_list(200)


@router.get("/mdb/stock-overview")
async def stock_overview(user=READ):
    tid = user["tenant_id"]
    soon = date.fromordinal(date.today().toordinal() + 90).isoformat()
    return {"batches": await db.mdb_pharmacy_stock.count_documents({"tenant_id": tid}),
            "near_expiry": await db.mdb_pharmacy_stock.count_documents({"tenant_id": tid, "status": "active", "exp_date": {"$gte": _today(), "$lte": soon}}),
            "blocked": await db.mdb_pharmacy_stock.count_documents({"tenant_id": tid, "status": {"$in": ["expired", "recalled", "quarantine"]}}),
            "equipment_units": await db.mdb_partner_equipment.count_documents({"tenant_id": tid})}


# ---------------- Partner equipment ----------------
class UnitIn(BaseModel):
    model_id: str
    serial_no: str = Field(min_length=1, max_length=60)
    condition: str = "good"
    maintenance_status: str = "ok"
    last_service_date: Optional[str] = None
    calibration_due: Optional[str] = None
    availability: str = "available"
    mode: str = "rent"
    rent_day: Optional[float] = Field(default=None, ge=0)
    rent_week: Optional[float] = Field(default=None, ge=0)
    rent_month: Optional[float] = Field(default=None, ge=0)
    deposit: Optional[float] = Field(default=None, ge=0)
    delivery_charge: Optional[float] = Field(default=None, ge=0)
    installation_charge: Optional[float] = Field(default=None, ge=0)
    service_area_km: Optional[float] = Field(default=None, ge=0)
    sale_price: Optional[float] = Field(default=None, ge=0)
    notes: Optional[str] = None


UNIT_ENUMS = {"condition": {"new", "good", "fair", "refurbished"}, "maintenance_status": {"ok", "due", "overdue"}, "availability": {"available", "rented", "repair"}, "mode": {"rent", "sale", "both"}}


def _check_unit(d: dict):
    for k, ok in UNIT_ENUMS.items():
        if k in d and d[k] not in ok:
            raise HTTPException(400, f"{k} must be one of {sorted(ok)}")
    mode = d.get("mode")
    if mode in ("rent", "both") and not any(d.get(k) for k in ("rent_day", "rent_week", "rent_month")):
        raise HTTPException(400, "Add at least one rental rate")
    if mode in ("sale", "both") and not d.get("sale_price"):
        raise HTTPException(400, "Add a sale price")


@router.get("/service-partners/me/mdb/equipment")
async def my_units(ctx=Depends(get_current_partner)):
    p = _owner(ctx, EQ_KINDS)
    return await db.mdb_partner_equipment.find({"partner_id": p["id"]}, {"_id": 0}).sort("created_at", -1).to_list(2000)


async def add_unit(p, d: dict, by):
    tid = p["tenant_id"]
    m = await db.mdb_equipment.find_one({"tenant_id": tid, "id": d["model_id"], "status": "active"}, {"_id": 0})
    if not m:
        raise HTTPException(400, "Pick an approved equipment model from the master")
    _check_unit(d)
    if m.get("calibration_required") and not d.get("calibration_due"):
        raise HTTPException(400, "This model needs calibration. Add the next calibration due date.")
    if await db.mdb_partner_equipment.find_one({"partner_id": p["id"], "model_id": m["id"], "serial_no": d["serial_no"].strip().upper()}, {"_id": 1}):
        raise HTTPException(409, "This serial number is already listed")
    doc = {"id": new_id(), "tenant_id": tid, "partner_id": p["id"], **d, "serial_no": d["serial_no"].strip().upper(), "model_name": m["name"], "brand": m.get("brand"),
           "category_id": m.get("category_id"), "created_by": by, "created_at": now_iso(), "updated_at": now_iso()}
    await db.mdb_partner_equipment.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.post("/service-partners/me/mdb/equipment")
async def add_my_unit(body: UnitIn, ctx=Depends(get_current_partner)):
    p = _owner(ctx, EQ_KINDS)
    return await add_unit(p, body.model_dump(), ctx["user"].get("email"))


class UnitUpd(BaseModel):
    condition: Optional[str] = None
    maintenance_status: Optional[str] = None
    last_service_date: Optional[str] = None
    calibration_due: Optional[str] = None
    availability: Optional[str] = None
    mode: Optional[str] = None
    rent_day: Optional[float] = Field(default=None, ge=0)
    rent_week: Optional[float] = Field(default=None, ge=0)
    rent_month: Optional[float] = Field(default=None, ge=0)
    deposit: Optional[float] = Field(default=None, ge=0)
    delivery_charge: Optional[float] = Field(default=None, ge=0)
    installation_charge: Optional[float] = Field(default=None, ge=0)
    service_area_km: Optional[float] = Field(default=None, ge=0)
    sale_price: Optional[float] = Field(default=None, ge=0)
    notes: Optional[str] = None


@router.put("/service-partners/me/mdb/equipment/{uid}")
async def upd_my_unit(uid: str, body: UnitUpd, ctx=Depends(get_current_partner)):
    p = _owner(ctx, EQ_KINDS)
    u = await db.mdb_partner_equipment.find_one({"id": uid, "partner_id": p["id"]}, {"_id": 0})
    if not u:
        raise HTTPException(404, "Unit not found")
    upd = body.model_dump(exclude_none=True)
    _check_unit({**u, **upd})
    await db.mdb_partner_equipment.update_one({"id": uid}, {"$set": {**upd, "updated_at": now_iso()}})
    return await db.mdb_partner_equipment.find_one({"id": uid}, {"_id": 0})
