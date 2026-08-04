"""Iter 138 — Delivery pricing / distance settings.

Distinct from `delivery_routes` (which tracks delivery tasks). This
module owns the *pricing formula* + admin settings for calculating
partner→customer delivery distance and charges.
"""
from __future__ import annotations
from typing import Optional
import math
import os

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import (
    db, audit, get_current_user, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN,
)


router = APIRouter(tags=["delivery-pricing"])


DEFAULTS = {
    "rate_per_km": 30.0,
    "buffer_km": 5.0,
    "min_charge": 0.0,
    "use_google_matrix": False,   # off by default → free haversine
    "delivery_model": "own",       # own | hop (hop = separate delivery agent)
    "enabled": True,
}


class DeliveryPricingIn(BaseModel):
    rate_per_km: float = Field(ge=0, default=30.0)
    buffer_km: float = Field(ge=0, default=5.0)
    min_charge: float = Field(ge=0, default=0.0)
    use_google_matrix: bool = False
    delivery_model: str = "own"
    enabled: bool = True


async def _get_pricing(tenant_id: str) -> dict:
    doc = await db.delivery_pricing_settings.find_one(
        {"tenant_id": tenant_id}, {"_id": 0},
    ) or {}
    return {k: doc.get(k, v) for k, v in DEFAULTS.items()}


@router.get("/delivery-pricing/settings")
async def get_pricing(user: dict = Depends(get_current_user)):
    return await _get_pricing(user["tenant_id"])


@router.put("/delivery-pricing/settings")
async def put_pricing(
    body: DeliveryPricingIn,
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN)),
):
    if body.delivery_model not in ("own", "hop"):
        raise HTTPException(400, "delivery_model must be 'own' or 'hop'")
    await db.delivery_pricing_settings.update_one(
        {"tenant_id": user["tenant_id"]},
        {"$set": {"tenant_id": user["tenant_id"], **body.model_dump()}},
        upsert=True,
    )
    await audit(user["tenant_id"], user["id"], "delivery_pricing.settings.update")
    return {"success": True}


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


async def _maps_matrix_km(orig: tuple, dest: tuple) -> Optional[float]:
    api_key = os.environ.get("GOOGLE_MAPS_API_KEY")
    if not api_key:
        return None
    try:
        import httpx
        url = "https://maps.googleapis.com/maps/api/distancematrix/json"
        params = {
            "origins": f"{orig[0]},{orig[1]}",
            "destinations": f"{dest[0]},{dest[1]}",
            "units": "metric", "mode": "driving",
            "key": api_key,
        }
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(url, params=params)
        data = r.json()
        elem = data.get("rows", [{}])[0].get("elements", [{}])[0]
        if elem.get("status") == "OK":
            return elem["distance"]["value"] / 1000.0
    except Exception:  # noqa: BLE001
        pass
    return None


async def distance_km(lat1, lng1, lat2, lng2, settings: dict) -> float:
    if settings.get("use_google_matrix"):
        km = await _maps_matrix_km((lat1, lng1), (lat2, lng2))
        if km is not None:
            return km
    return haversine_km(float(lat1), float(lng1), float(lat2), float(lng2))


async def estimate_for_partner(
    partner: dict, customer: dict, settings: Optional[dict] = None,
) -> dict:
    """Attach `distance_km` + `delivery_charge` to a partner card."""
    tid = partner.get("tenant_id") or customer.get("tenant_id") or ""
    settings = settings or await _get_pricing(tid)
    p_lat = partner.get("location_lat") or partner.get("latitude")
    p_lng = partner.get("location_lng") or partner.get("longitude")
    c_lat = customer.get("latitude")
    c_lng = customer.get("longitude")
    if not (p_lat and p_lng and c_lat and c_lng and settings.get("enabled")):
        return {"available": False, "reason": "missing_coordinates"}
    km_pc = await distance_km(p_lat, p_lng, c_lat, c_lng, settings)
    buffer_km = float(settings.get("buffer_km", 5))
    billable = km_pc + buffer_km
    rate = float(settings.get("rate_per_km", 30))
    charge = max(float(settings.get("min_charge", 0)), round(billable * rate, 2))
    return {
        "available": True,
        "partner_to_customer_km": round(km_pc, 2),
        "buffer_km": buffer_km,
        "billable_km": round(billable, 2),
        "rate_per_km": rate,
        "delivery_charge": round(charge, 2),
        "source": "matrix" if settings.get("use_google_matrix") else "haversine",
    }
