"""Service & Pricing Engine: service types, waste types, distance, charges, products, calculator."""
import io
import csv
from core import SafeCsvWriter
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import List, Literal, Optional
from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
)

router = APIRouter(tags=["pricing"])


class ServiceCategoryIn(BaseModel):
    name: str
    kind: str = "home_service"  # drop | home_service
    description: str = ""
    status: str = "active"


class ServiceTypeIn(BaseModel):
    name: str
    type: str  # regular, emergency, drop
    category_id: Optional[str] = None
    base_charge: float = Field(ge=0)
    status: str = "active"


class WasteTypeIn(BaseModel):
    category: str
    subcategory: str = ""
    waste_name: str
    # Transaction model (iter-12)
    transaction_type: str = "CHARGE"  # PAY (we pay customer) | CHARGE (customer pays us)
    customer_rate: float = Field(ge=0, default=0)  # rate vs customer
    vendor_rate: float = Field(ge=0, default=0)    # rate vs vendor/disposal partner
    type: str = "recyclable"  # recyclable | disposal | hazardous
    field_purpose: str = ""
    # Auto-computed unless explicitly overridden via CSV/form
    profit_per_kg: Optional[float] = None
    # Legacy — kept as alias of customer_rate for backward compat with older data & invoices
    rate_per_kg: Optional[float] = Field(ge=0, default=None)
    co2_factor: float = Field(ge=0, default=0)
    status: Literal["active", "inactive"] = "active"

    @staticmethod
    def compute_profit(transaction_type: str, customer_rate: float, vendor_rate: float) -> float:
        t = (transaction_type or "").upper()
        if t == "PAY":
            return round(vendor_rate - customer_rate, 4)
        # CHARGE (default)
        return round(customer_rate - vendor_rate, 4)

    def model_post_init(self, __context) -> None:
        # Validate enums
        if self.transaction_type.upper() not in ("PAY", "CHARGE"):
            raise ValueError("transaction_type must be PAY or CHARGE")
        if self.type not in ("recyclable", "disposal", "hazardous", "medical", "industrial", "organic"):
            raise ValueError("type must be one of recyclable | disposal | hazardous | medical | industrial | organic")
        # Normalise
        object.__setattr__(self, "transaction_type", self.transaction_type.upper())
        # Mirror customer_rate <-> legacy rate_per_kg
        if (self.rate_per_kg is None) or self.rate_per_kg == 0:
            object.__setattr__(self, "rate_per_kg", self.customer_rate)
        elif self.customer_rate == 0:
            object.__setattr__(self, "customer_rate", self.rate_per_kg)
        # Auto-compute profit unless caller supplied an explicit override
        if self.profit_per_kg is None:
            object.__setattr__(
                self, "profit_per_kg",
                WasteTypeIn.compute_profit(self.transaction_type,
                                             self.customer_rate, self.vendor_rate),
            )


class DistancePricingIn(BaseModel):
    base_distance: float = Field(ge=0)
    price_per_km: float = Field(ge=0)


class ExtraChargeIn(BaseModel):
    type: str  # emergency, instant, extra_bag, etc.
    amount: float = Field(ge=0)
    description: str = ""
    # Priority mapping — drives Customer SR auto-charge selection.
    # NORMAL → routine charge | HIGH → emergency | URGENT → instant
    priority: Optional[Literal["NORMAL", "HIGH", "URGENT"]] = None


class ProductIn(BaseModel):
    name: str
    price: float = Field(ge=0)
    stock: int = Field(ge=0, default=0)
    gst_enabled: bool = False
    gst_percent: float = Field(ge=0, default=0)
    gst_inclusive: bool = True  # true: price already includes GST; false: add on top


class PackageItem(BaseModel):
    kind: str  # product | waste | service
    ref_id: Optional[str] = None  # waste/product/service id; empty when kind==waste uses category
    category: Optional[str] = None  # used when kind=="waste" to allow bulk-by-category
    name: str = ""
    allowed_quantity: float = Field(ge=0, default=0)
    excess_rate: float = Field(ge=0, default=0)  # charged per unit above allowance
    # Per-item GST — applied to the excess line billed for THIS item.
    # Defaults preserve legacy behaviour (0% → falls back to tenant default in
    # the invoice engine).
    gst_percent: float = Field(ge=0, default=0)
    gst_inclusive: bool = False

    def model_post_init(self, __context) -> None:
        if self.kind == "waste":
            if not self.category and not self.ref_id:
                raise ValueError("For waste items, either category or ref_id is required")
        else:
            if not self.ref_id:
                raise ValueError(f"ref_id is required for kind={self.kind}")


class PackageIn(BaseModel):
    name: str
    # Mandatory linkage — drives "what service this package fulfils".
    # `service_category_id` references a row from /service-categories.
    # `service_category_type` is the kind of fulfilment (drop / home_service)
    # — usually copied from the category but can be overridden per package.
    service_category_id: Optional[str] = None
    service_category_type: Literal["drop", "home_service"] = "home_service"
    price: float = Field(ge=0)
    gst_percent: float = Field(ge=0, default=0)
    gst_inclusive: bool = True
    items: List[PackageItem] = []
    description: str = ""
    status: str = "active"
    # LSGD scoping — empty list means the package is available in all LSGDs
    # (default, backward-compat). When populated, the package is only visible
    # to customers whose customers.lsgd_id ∈ lsgd_ids.
    lsgd_ids: List[str] = Field(default_factory=list)


class WasteLine(BaseModel):
    waste_type_id: str
    quantity_kg: float = Field(ge=0)


class ProductLine(BaseModel):
    product_id: str
    quantity: int = Field(ge=0)


class PriceRequest(BaseModel):
    service_type_id: Optional[str] = None
    waste_lines: List[WasteLine] = []
    products: List[ProductLine] = []
    extra_charge_ids: List[str] = []
    distance_km: float = 0


ACTIVE_ONLY = {"status": {"$ne": "inactive"}}


class StatusIn(BaseModel):
    status: Literal["active", "inactive"]


def _crud_router(collection_name: str, model_cls, audit_prefix: str):
    """Creates a small CRUD for a pricing table."""
    sub = APIRouter()

    @sub.post("")
    async def create(body: model_cls,
                     user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
        doc = {"id": new_id(), "tenant_id": user["tenant_id"],
               **body.model_dump(), "created_at": now_iso()}
        await db[collection_name].insert_one(doc)
        await audit(user["tenant_id"], user["id"], f"{audit_prefix}.create", doc["id"])
        doc.pop("_id", None)
        return doc

    @sub.get("")
    async def list_all(active_only: bool = False, user: dict = Depends(get_current_user)):
        q = {"tenant_id": user["tenant_id"]}
        if active_only:
            q.update(ACTIVE_ONLY)
        return await db[collection_name].find(q, {"_id": 0}).to_list(1000)

    @sub.patch("/{item_id}/status")
    async def set_status(item_id: str, body: StatusIn,
                         user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
        res = await db[collection_name].update_one(
            {"id": item_id, "tenant_id": user["tenant_id"]},
            {"$set": {"status": body.status, "status_changed_at": now_iso(), "status_changed_by": user["id"]}})
        if res.matched_count == 0:
            raise HTTPException(404, "Not found")
        await audit(user["tenant_id"], user["id"], f"{audit_prefix}.status.{body.status}", item_id)
        return {"success": True, "status": body.status}

    @sub.put("/{item_id}")
    async def update(item_id: str, body: model_cls,
                     user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
        res = await db[collection_name].update_one(
            {"id": item_id, "tenant_id": user["tenant_id"]},
            {"$set": body.model_dump()},
        )
        if res.matched_count == 0:
            raise HTTPException(404, "Not found")
        await audit(user["tenant_id"], user["id"], f"{audit_prefix}.update", item_id)
        return {"success": True}

    @sub.delete("/{item_id}")
    async def delete(item_id: str,
                     user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
        await db[collection_name].delete_one({"id": item_id, "tenant_id": user["tenant_id"]})
        await audit(user["tenant_id"], user["id"], f"{audit_prefix}.delete", item_id)
        return {"success": True}

    return sub


router.include_router(_crud_router("service_categories", ServiceCategoryIn, "pricing.service_category"), prefix="/service-categories")
router.include_router(_crud_router("service_types", ServiceTypeIn, "pricing.service"), prefix="/services")
router.include_router(_crud_router("waste_types", WasteTypeIn, "pricing.waste"), prefix="/waste-types")

# ---- Waste Types CSV import / template ----
_waste_extras = APIRouter()


@_waste_extras.get("/template")
async def waste_types_template(
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)),
):
    buf = io.StringIO()
    w = SafeCsvWriter(buf)
    w.writerow([
        "category", "subcategory", "transaction_type", "waste_name",
        "customer_rate", "vendor_rate", "type", "profit_per_kg",
        "field_purpose", "co2_factor",
    ])
    # Examples showing both directions of the transaction
    w.writerow(["Paper", "", "PAY", "Mixed Paper", 7, 10, "recyclable", "",
                "Sold to recycling plant", 1.1])
    w.writerow(["Plastic", "PET", "PAY", "PET Bottles", 15, 18, "recyclable", "",
                "Sold to PET recycler", 2.5])
    w.writerow(["Sanitary", "", "CHARGE", "Diapers", 50, 34, "disposal", "",
                "Landfill / incinerator", 0.2])
    w.writerow(["E-Waste", "", "CHARGE", "Small Electronics", 30, 18, "hazardous", "",
                "Certified e-waste handler", 3.5])
    return StreamingResponse(
        io.BytesIO(buf.getvalue().encode("utf-8")),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="waste_types_template.csv"'},
    )


@_waste_extras.post("/import")
async def import_waste_types(
    file: UploadFile = File(...),
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)),
):
    raw = (await file.read()).decode("utf-8", errors="replace")
    reader = csv.DictReader(io.StringIO(raw))
    expected = ["category", "transaction_type", "waste_name", "customer_rate", "vendor_rate"]
    missing = [c for c in expected if c not in (reader.fieldnames or [])]
    if missing:
        raise HTTPException(400, f"CSV missing required columns: {missing}")
    tid = user["tenant_id"]
    created = 0
    updated = 0
    errors: list = []

    def _num(v, default=0.0, field=""):
        s = (v or "").strip()
        if s == "":
            return default
        try:
            return float(s)
        except ValueError:
            raise ValueError(f"{field} must be a number")

    for i, row in enumerate(reader, start=2):
        try:
            category = (row.get("category") or "").strip()
            subcategory = (row.get("subcategory") or "").strip()
            waste_name = (row.get("waste_name") or "").strip()
            txn = (row.get("transaction_type") or "").strip().upper()
            wtype = (row.get("type") or "recyclable").strip().lower() or "recyclable"
            field_purpose = (row.get("field_purpose") or "").strip()

            if not category:
                raise ValueError("category empty")
            if not waste_name:
                raise ValueError("waste_name empty")
            if txn not in ("PAY", "CHARGE"):
                raise ValueError("transaction_type must be PAY or CHARGE")
            if wtype not in ("recyclable", "disposal", "hazardous", "medical", "industrial", "organic"):
                raise ValueError("type must be recyclable | disposal | hazardous | medical | industrial | organic")

            cust_rate = _num(row.get("customer_rate"), 0.0, "customer_rate")
            vend_rate = _num(row.get("vendor_rate"), 0.0, "vendor_rate")
            co2 = _num(row.get("co2_factor"), 0.0, "co2_factor")
            # Optional explicit profit override; else auto-compute
            explicit_profit = (row.get("profit_per_kg") or "").strip()
            if explicit_profit:
                profit = _num(explicit_profit, 0.0, "profit_per_kg")
            else:
                profit = WasteTypeIn.compute_profit(txn, cust_rate, vend_rate)

            if cust_rate < 0 or vend_rate < 0 or co2 < 0:
                raise ValueError("negative values not allowed")

            existing = await db.waste_types.find_one(
                {"tenant_id": tid, "waste_name": waste_name,
                 "category": category, "subcategory": subcategory},
                {"_id": 0},
            )
            doc = {
                "category": category, "subcategory": subcategory,
                "waste_name": waste_name,
                "transaction_type": txn,
                "customer_rate": cust_rate, "vendor_rate": vend_rate,
                "rate_per_kg": cust_rate,   # legacy alias
                "type": wtype, "field_purpose": field_purpose,
                "profit_per_kg": profit, "co2_factor": co2,
            }
            if existing:
                doc["updated_at"] = now_iso()
                await db.waste_types.update_one(
                    {"id": existing["id"], "tenant_id": tid}, {"$set": doc},
                )
                updated += 1
            else:
                doc.update({"id": new_id(), "tenant_id": tid, "created_at": now_iso()})
                await db.waste_types.insert_one(doc)
                created += 1
        except Exception as e:
            errors.append({"row": i, "error": str(e)})
    await audit(tid, user["id"], "pricing.waste.import",
                meta={"created": created, "updated": updated, "errors": len(errors)})
    return {"created": created, "updated": updated, "errors": errors}


# ---- Waste Types Report ----
from datetime import datetime, timedelta  # noqa: E402


def _date_bounds(period: str, from_s: Optional[str], to_s: Optional[str]) -> tuple:
    """(from_day, to_day) as IST YYYY-MM-DD — matched against the invoice date, like Invoice Analytics."""
    from payment_summary import IST, ist_date
    if from_s and to_s:
        return (ist_date(from_s) if "T" in from_s else from_s[:10]), (ist_date(to_s) if "T" in to_s else to_s[:10])
    today = datetime.now(IST).date()
    if period == "daily":
        start = today
    elif period == "weekly":
        start = today - timedelta(days=7)
    elif period == "yearly":
        start = today.replace(month=1, day=1)
    else:  # monthly default
        start = today.replace(day=1)
    return start.isoformat(), today.isoformat()


_INV_DAY = {"$let": {"vars": {"v": {"$toString": {"$ifNull": ["$date", "$created_at"]}}}, "in": {"$cond": [
    {"$gt": [{"$indexOfCP": ["$$v", "T"]}, 0]},
    {"$dateToString": {"format": "%Y-%m-%d", "timezone": "+05:30",
                       "date": {"$dateFromString": {"dateString": "$$v", "onError": None}}}},
    {"$substrCP": ["$$v", 0, 10]}]}}}


_SVC_DAY = {"$let": {"vars": {"v": {"$toString": {"$ifNull": ["$service_date", "$service_completed_at"]}}}, "in": {"$cond": [
    {"$gt": [{"$indexOfCP": ["$$v", "T"]}, 0]},
    {"$dateToString": {"format": "%Y-%m-%d", "timezone": "+05:30",
                       "date": {"$dateFromString": {"dateString": "$$v", "onError": None}}}},
    {"$substrCP": ["$$v", 0, 10]}]}}}


def waste_inv_match(tid: str, f: str, t: str, date_basis: str = "invoice", extra: Optional[dict] = None) -> list:
    return [
        {"$match": {"tenant_id": tid, "payment_status": {"$ne": "draft"}, "status": {"$ne": "draft"}, **(extra or {})}},
        {"$addFields": {"_day": _SVC_DAY if date_basis == "service" else _INV_DAY}},
        {"$match": {"_day": {"$gte": f, "$lte": t}}},
    ]


async def _build_waste_report(tid: str, period: str,
                                from_s: Optional[str], to_s: Optional[str],
                                date_basis: str = "invoice", extra: Optional[dict] = None) -> dict:
    """Aggregate waste movement from invoices.items (the source of truth for
    what's been billed — covers manual invoices, staff app, office/admin).
    Revenue/cost/profit derive from actual billed amounts combined with
    master `vendor_rate` for the disposal/resale side.
    """
    f, t = _date_bounds(period, from_s, to_s)
    inv_match = waste_inv_match(tid, f, t, date_basis, extra)
    pipeline = inv_match + [
        {"$unwind": "$items"},
        {"$match": {"items.waste_type_id": {"$ne": None}}},
        {"$group": {
            "_id": {
                "waste_type_id": "$items.waste_type_id",
                "txn": {"$ifNull": ["$items.transaction_type", "CHARGE"]},
            },
            "qty_kg": {"$sum": {"$ifNull": ["$items.qty_kg", 0]}},
            "amount": {"$sum": "$items.amount"},
            "invoices": {"$addToSet": "$id"},
        }},
    ]
    agg = await db.invoices.aggregate(pipeline).to_list(1000)
    inv_tot = (await db.invoices.aggregate(inv_match + [{"$group": {
        "_id": None, "n": {"$sum": 1}, "amount": {"$sum": {"$ifNull": ["$total", 0]}}}}]).to_list(1)) or [{}]
    waste_inv_ids: set = set()

    # Regroup per waste_type_id with charge/pay split
    by_wt: dict = {}
    for row in agg:
        wid = row["_id"]["waste_type_id"]
        if not wid:
            continue
        txn = (row["_id"]["txn"] or "CHARGE").upper()
        b = by_wt.setdefault(wid, {
            "charge_kg": 0.0, "charge_amount": 0.0,
            "pay_kg": 0.0, "pay_amount": 0.0,
            "invoice_ids": set(),
        })
        if txn == "PAY":
            b["pay_kg"] += float(row.get("qty_kg") or 0)
            b["pay_amount"] += abs(float(row.get("amount") or 0))
        else:
            b["charge_kg"] += float(row.get("qty_kg") or 0)
            b["charge_amount"] += float(row.get("amount") or 0)
        for iid in (row.get("invoices") or []):
            if iid:
                b["invoice_ids"].add(iid)
                waste_inv_ids.add(iid)

    # Load every waste type for labels + master rates (so zero-movement types
    # still show up in the catalogue snapshot)
    all_wts = await db.waste_types.find({"tenant_id": tid}, {"_id": 0}).to_list(1000)
    wt_by = {w["id"]: w for w in all_wts}
    for wid in by_wt.keys():
        wt_by.setdefault(wid, {"id": wid})

    rows = []
    totals = {"billed_kg": 0.0, "charge_kg": 0.0, "pay_kg": 0.0,
              "revenue": 0.0, "cost": 0.0, "profit": 0.0,
              "co2_saved_kg": 0.0, "invoices": 0}
    for wid, wt in wt_by.items():
        b = by_wt.get(wid, {
            "charge_kg": 0.0, "charge_amount": 0.0,
            "pay_kg": 0.0, "pay_amount": 0.0, "invoice_ids": set(),
        })
        txn_master = (wt.get("transaction_type") or "CHARGE").upper()
        cust_rate = float(wt.get("customer_rate") or wt.get("rate_per_kg") or 0)
        vend_rate = float(wt.get("vendor_rate") or 0)
        profit_rate = float(wt.get("profit_per_kg") or
                            WasteTypeIn.compute_profit(txn_master, cust_rate, vend_rate))
        billed_kg = b["charge_kg"] + b["pay_kg"]

        # Revenue / cost derive from actual billed amounts + master vendor rate
        # for the other side (disposal cost or vendor resale).
        revenue = b["charge_amount"] + (b["pay_kg"] * vend_rate)
        cost = b["pay_amount"] + (b["charge_kg"] * vend_rate)
        profit = round(revenue - cost, 2)
        co2_saved = round(billed_kg * float(wt.get("co2_factor") or 0), 2)
        rows.append({
            "waste_type_id": wid,
            "waste_name": wt.get("waste_name", ""),
            "category": wt.get("category", ""),
            "subcategory": wt.get("subcategory", ""),
            "type": wt.get("type", ""),
            "transaction_type": txn_master,
            "customer_rate": cust_rate,
            "vendor_rate": vend_rate,
            "profit_per_kg": profit_rate,
            "billed_kg": round(billed_kg, 2),
            "charge_kg": round(b["charge_kg"], 2),
            "charge_amount": round(b["charge_amount"], 2),
            "pay_kg": round(b["pay_kg"], 2),
            "pay_amount": round(b["pay_amount"], 2),
            "invoice_count": len(b["invoice_ids"]),
            # Keep legacy keys for backward-compat on existing consumers
            "incoming_kg": round(billed_kg, 2),
            "outgoing_kg": round(billed_kg, 2),
            "incoming_bags": len(b["invoice_ids"]),
            "outgoing_bags": len(b["invoice_ids"]),
            "revenue": round(revenue, 2),
            "cost": round(cost, 2),
            "profit": profit,
            "co2_saved_kg": co2_saved,
        })
        totals["billed_kg"] += billed_kg
        totals["charge_kg"] += b["charge_kg"]
        totals["pay_kg"] += b["pay_kg"]
        totals["revenue"] += revenue
        totals["cost"] += cost
        totals["profit"] += profit
        totals["co2_saved_kg"] += co2_saved
    totals["invoices"] = len(waste_inv_ids)
    totals["all_invoices"] = inv_tot[0].get("n", 0)
    totals["invoiced_amount"] = float(inv_tot[0].get("amount") or 0)
    # Also expose legacy totals for back-compat
    totals["incoming_kg"] = totals["billed_kg"]
    totals["outgoing_kg"] = totals["billed_kg"]
    for k in totals:
        totals[k] = round(totals[k], 2) if isinstance(totals[k], float) else totals[k]
    rows.sort(key=lambda r: (-r["profit"], r["waste_name"]))
    return {"from": f, "to": t, "period": period,
            "source": "invoices",
            "date_basis": f"{'service' if date_basis == 'service' else 'invoice'} date (IST), drafts excluded",
            "rows": rows, "totals": totals}


def _csv_ids(v: Optional[str]) -> list:
    return [x for x in (v or "").split(",") if x.strip()][:500]


def waste_filters(date_basis: str = "invoice", states: Optional[str] = None, districts: Optional[str] = None,
                  lsgds: Optional[str] = None, zones: Optional[str] = None, wards: Optional[str] = None,
                  field_staff: Optional[str] = None) -> dict:
    if date_basis not in ("invoice", "service"):
        raise HTTPException(400, "invalid date_basis")
    return {"date_basis": date_basis, "states": _csv_ids(states), "districts": _csv_ids(districts),
            "lsgds": _csv_ids(lsgds), "zones": _csv_ids(zones), "wards": _csv_ids(wards),
            "field_staff": _csv_ids(field_staff)}


async def waste_scope_match(tid: str, flt: dict) -> dict:
    """Invoice match for location (via customer) + bill field-staff filters."""
    m: dict = {}
    cq: dict = {}
    for k, fld in (("states", "state_id"), ("districts", "district_id"), ("lsgds", "lsgd_id"), ("wards", "ward_id")):
        if flt[k]:
            cq[fld] = {"$in": flt[k]}
    if flt["zones"]:
        zw = [z["ward_id"] async for z in db.health_zone_wards.find(
            {"tenant_id": tid, "zone_id": {"$in": flt["zones"]}}, {"_id": 0, "ward_id": 1})]
        cq["$or"] = [{"zone_id": {"$in": flt["zones"]}}, {"ward_id": {"$in": zw}}]
    if cq:
        ids = [c["id"] async for c in db.customers.find({"tenant_id": tid, **cq}, {"_id": 0, "id": 1})]
        m["customer_id"] = {"$in": ids}
    if flt["field_staff"]:
        ids = [x for x in flt["field_staff"] if x != "__none__" and not x.startswith("name:")]
        names = [x[5:] for x in flt["field_staff"] if x.startswith("name:")]
        ors: list = []
        if ids:
            ors.append({"field_staff_id": {"$in": ids}})
        no_id = {"field_staff_id": {"$in": [None, ""]}}
        if names:
            ors.append({**no_id, "$or": [{"field_staff_name": {"$in": names}},
                                         {"service_assigned_staff_name": {"$in": names}}]})
        if names:
            ors[-1] = {**no_id, "$or": [{"field_staff_name": {"$in": names}},
                                        {"field_staff_name": {"$in": [None, ""]},
                                         "service_assigned_staff_name": {"$in": names}}]}
        if "__none__" in flt["field_staff"]:
            ors.append({**no_id, "field_staff_name": {"$in": [None, ""]},
                        "service_assigned_staff_name": {"$in": [None, ""]}})
        m["$or"] = ors
    return m


@router.get("/waste-types/report")
async def waste_types_report(
    period: str = "monthly",
    from_: Optional[str] = None,
    to: Optional[str] = None,
    flt: dict = Depends(waste_filters),
    user: dict = Depends(get_current_user),
):
    if period not in ("daily", "weekly", "monthly", "yearly", "custom"):
        raise HTTPException(400, "invalid period")
    return await _build_waste_report(user["tenant_id"], period, from_, to, flt["date_basis"],
                                     await waste_scope_match(user["tenant_id"], flt))


@router.get("/waste-types/report.csv")
async def waste_types_report_csv(
    period: str = "monthly",
    from_: Optional[str] = None,
    to: Optional[str] = None,
    flt: dict = Depends(waste_filters),
    user: dict = Depends(get_current_user),
):
    data = await _build_waste_report(user["tenant_id"], period, from_, to, flt["date_basis"],
                                     await waste_scope_match(user["tenant_id"], flt))
    buf = io.StringIO()
    w = SafeCsvWriter(buf)
    w.writerow(["Waste Report (from invoices)",
                f"{data['from']} to {data['to']}", f"period={period}"])
    w.writerow([])
    w.writerow([
        "Waste name", "Category", "Subcategory", "Type", "Transaction",
        "Customer rate", "Vendor rate", "Profit / kg",
        "Billed kg", "Invoices",
        "Charge kg", "Charge amount",
        "Pay kg", "Pay amount",
        "Revenue", "Cost", "Profit", "CO2 saved kg",
    ])
    for r in data["rows"]:
        w.writerow([
            r["waste_name"], r["category"], r["subcategory"],
            r["type"], r["transaction_type"],
            r["customer_rate"], r["vendor_rate"], r["profit_per_kg"],
            r.get("billed_kg", 0), r.get("invoice_count", 0),
            r.get("charge_kg", 0), r.get("charge_amount", 0),
            r.get("pay_kg", 0), r.get("pay_amount", 0),
            r["revenue"], r["cost"], r["profit"], r["co2_saved_kg"],
        ])
    tt = data["totals"]
    w.writerow([])
    w.writerow(["TOTALS", "", "", "", "", "", "", "",
                tt.get("billed_kg", 0), tt.get("invoices", 0),
                tt.get("charge_kg", 0), "", tt.get("pay_kg", 0), "",
                tt["revenue"], tt["cost"], tt["profit"], tt["co2_saved_kg"]])
    filename = f"waste_report_{period}_{data['from'][:10]}.csv"
    return StreamingResponse(
        io.BytesIO(buf.getvalue().encode("utf-8")),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/waste-types/report.pdf")
async def waste_types_report_pdf(
    period: str = "monthly",
    from_: Optional[str] = None,
    to: Optional[str] = None,
    flt: dict = Depends(waste_filters),
    user: dict = Depends(get_current_user),
):
    data = await _build_waste_report(user["tenant_id"], period, from_, to, flt["date_basis"],
                                     await waste_scope_match(user["tenant_id"], flt))
    tenant = await db.tenants.find_one({"id": user["tenant_id"]}, {"_id": 0}) or {}
    from pdf_service import generate_waste_report_pdf  # lazy import
    pdf = generate_waste_report_pdf(data, tenant, period)
    filename = f"waste_report_{period}_{data['from'][:10]}.pdf"
    return StreamingResponse(
        io.BytesIO(pdf), media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


router.include_router(_waste_extras, prefix="/waste-types")
router.include_router(_crud_router("extra_charges", ExtraChargeIn, "pricing.charge"), prefix="/charges")
router.include_router(_crud_router("products", ProductIn, "pricing.product"), prefix="/products")
router.include_router(_crud_router("packages", PackageIn, "pricing.package"), prefix="/packages")


# Distance pricing - singleton per tenant
@router.get("/pricing/distance")
async def get_distance(user: dict = Depends(get_current_user)):
    doc = await db.distance_pricing.find_one({"tenant_id": user["tenant_id"]}, {"_id": 0})
    if not doc:
        return {"base_distance": 0, "price_per_km": 0}
    return doc


@router.post("/pricing/distance")
async def set_distance(body: DistancePricingIn,
                       user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    existing = await db.distance_pricing.find_one({"tenant_id": user["tenant_id"]}, {"_id": 0})
    if existing:
        await db.distance_pricing.update_one(
            {"tenant_id": user["tenant_id"]},
            {"$set": body.model_dump()},
        )
    else:
        await db.distance_pricing.insert_one({
            "id": new_id(), "tenant_id": user["tenant_id"],
            **body.model_dump(), "created_at": now_iso(),
        })
    await audit(user["tenant_id"], user["id"], "pricing.distance.set")
    return {"success": True}


@router.post("/calculate-price")
async def calculate_price(body: PriceRequest, user: dict = Depends(get_current_user)):
    """
    Server-side only. All rates fetched from DB; no manual override.
    Total = waste_cost + service_charge + distance_cost + extras + products
    """
    tid = user["tenant_id"]
    breakdown = {"waste": 0.0, "service": 0.0, "distance": 0.0,
                 "extras": 0.0, "products": 0.0, "total": 0.0, "items": []}

    # Service charge
    if body.service_type_id:
        st = await db.service_types.find_one(
            {"id": body.service_type_id, "tenant_id": tid}, {"_id": 0}
        )
        if not st:
            raise HTTPException(400, "Invalid service_type_id")
        breakdown["service"] = float(st.get("base_charge", 0))
        breakdown["items"].append({"label": f"Service: {st['name']}", "amount": breakdown["service"]})

    # Waste cost
    for line in body.waste_lines:
        wt = await db.waste_types.find_one(
            {"id": line.waste_type_id, "tenant_id": tid}, {"_id": 0}
        )
        if not wt:
            raise HTTPException(400, f"Invalid waste_type_id {line.waste_type_id}")
        amt = float(wt["rate_per_kg"]) * line.quantity_kg
        breakdown["waste"] += amt
        breakdown["items"].append(
            {"label": f"{wt['waste_name']} × {line.quantity_kg}kg", "amount": amt}
        )

    # Distance
    if body.distance_km > 0:
        dp = await db.distance_pricing.find_one({"tenant_id": tid}, {"_id": 0})
        if dp:
            billable = max(0.0, body.distance_km - float(dp.get("base_distance", 0)))
            amt = billable * float(dp.get("price_per_km", 0))
            breakdown["distance"] = amt
            breakdown["items"].append({"label": f"Distance ({body.distance_km}km)", "amount": amt})

    # Extras
    for eid in body.extra_charge_ids:
        ec = await db.extra_charges.find_one({"id": eid, "tenant_id": tid}, {"_id": 0})
        if not ec:
            raise HTTPException(400, f"Invalid extra_charge {eid}")
        amt = float(ec["amount"])
        breakdown["extras"] += amt
        breakdown["items"].append({"label": f"Extra: {ec['type']}", "amount": amt})

    # Products
    for pl in body.products:
        p = await db.products.find_one({"id": pl.product_id, "tenant_id": tid}, {"_id": 0})
        if not p:
            raise HTTPException(400, f"Invalid product_id {pl.product_id}")
        amt = float(p["price"]) * pl.quantity
        breakdown["products"] += amt
        breakdown["items"].append({"label": f"{p['name']} × {pl.quantity}", "amount": amt})

    breakdown["total"] = round(
        breakdown["waste"] + breakdown["service"] + breakdown["distance"]
        + breakdown["extras"] + breakdown["products"], 2
    )
    for k in ("waste", "service", "distance", "extras", "products"):
        breakdown[k] = round(breakdown[k], 2)
    return breakdown
