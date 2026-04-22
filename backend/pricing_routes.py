"""Service & Pricing Engine: service types, waste types, distance, charges, products, calculator."""
import io
import csv
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import List, Optional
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
    rate_per_kg: float = Field(ge=0)
    co2_factor: float = Field(ge=0, default=0)


class DistancePricingIn(BaseModel):
    base_distance: float = Field(ge=0)
    price_per_km: float = Field(ge=0)


class ExtraChargeIn(BaseModel):
    type: str  # emergency, instant, extra_bag, etc.
    amount: float = Field(ge=0)
    description: str = ""


class ProductIn(BaseModel):
    name: str
    price: float = Field(ge=0)
    stock: int = Field(ge=0, default=0)
    gst_enabled: bool = False
    gst_percent: float = Field(ge=0, default=0)
    gst_inclusive: bool = True  # true: price already includes GST; false: add on top


class PackageItem(BaseModel):
    kind: str  # product | waste | service
    ref_id: str
    name: str = ""
    allowed_quantity: float = Field(ge=0, default=0)
    excess_rate: float = Field(ge=0, default=0)  # charged per unit above allowance


class PackageIn(BaseModel):
    name: str
    price: float = Field(ge=0)
    gst_percent: float = Field(ge=0, default=0)
    gst_inclusive: bool = True
    items: List[PackageItem] = []
    description: str = ""
    status: str = "active"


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
    async def list_all(user: dict = Depends(get_current_user)):
        return await db[collection_name].find({"tenant_id": user["tenant_id"]}, {"_id": 0}).to_list(1000)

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
    w = csv.writer(buf)
    w.writerow(["category", "subcategory", "waste_name", "rate_per_kg", "co2_factor"])
    w.writerow(["Plastic", "PET", "PET Bottles", 18.0, 2.5])
    w.writerow(["Plastic", "HDPE", "HDPE Containers", 16.0, 2.2])
    w.writerow(["Paper", "", "Mixed Paper", 8.0, 1.1])
    w.writerow(["Metal", "Aluminium", "Aluminium Cans", 80.0, 9.0])
    w.writerow(["E-Waste", "", "Small Electronics", 50.0, 3.5])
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
    expected = ["category", "waste_name", "rate_per_kg"]
    missing = [c for c in expected if c not in (reader.fieldnames or [])]
    if missing:
        raise HTTPException(400, f"CSV missing required columns: {missing}")
    tid = user["tenant_id"]
    created = 0
    updated = 0
    errors: list = []
    for i, row in enumerate(reader, start=2):
        try:
            category = (row.get("category") or "").strip()
            subcategory = (row.get("subcategory") or "").strip()
            waste_name = (row.get("waste_name") or "").strip()
            if not category:
                raise ValueError("category empty")
            if not waste_name:
                raise ValueError("waste_name empty")
            try:
                rate = float((row.get("rate_per_kg") or "0").strip())
            except ValueError:
                raise ValueError("rate_per_kg must be a number")
            co2_raw = (row.get("co2_factor") or "").strip()
            try:
                co2 = float(co2_raw) if co2_raw else 0.0
            except ValueError:
                raise ValueError("co2_factor must be a number")
            if rate < 0 or co2 < 0:
                raise ValueError("negative values not allowed")

            existing = await db.waste_types.find_one(
                {"tenant_id": tid, "waste_name": waste_name,
                 "category": category, "subcategory": subcategory},
                {"_id": 0},
            )
            if existing:
                await db.waste_types.update_one(
                    {"id": existing["id"], "tenant_id": tid},
                    {"$set": {"rate_per_kg": rate, "co2_factor": co2,
                              "updated_at": now_iso()}},
                )
                updated += 1
            else:
                await db.waste_types.insert_one({
                    "id": new_id(), "tenant_id": tid,
                    "category": category, "subcategory": subcategory,
                    "waste_name": waste_name,
                    "rate_per_kg": rate, "co2_factor": co2,
                    "created_at": now_iso(),
                })
                created += 1
        except Exception as e:
            errors.append({"row": i, "error": str(e)})
    await audit(tid, user["id"], "pricing.waste.import",
                meta={"created": created, "updated": updated, "errors": len(errors)})
    return {"created": created, "updated": updated, "errors": errors}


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
