"""Nearby map: verified partner pins for customers and a full coverage map for Super Admin."""
import math
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from core import db, get_current_customer, require_roles
from customer_app_cms_routes import _load, _merge_menus

router = APIRouter(tags=["master-db"])
KINDS = {
    "pharmacy": {"subs": ["pharmacy", "medicine_delivery"], "section": "health", "link": "/me/pharmacy", "label": "Pharmacy"},
    "lab": {"subs": ["lab", "home_diagnosis"], "section": "health", "link": "/me/health", "label": "Lab"},
    "equipment": {"subs": ["equipment_sale", "equipment_rental", "rental_delivery"], "section": "rentals", "link": "/me/rentals", "label": "Equipment"},
}
SUB_KIND = {s: k for k, v in KINDS.items() for s in v["subs"]}


def _km(a_lat, a_lng, b_lat, b_lng):
    p = math.pi / 180
    h = math.sin((b_lat - a_lat) * p / 2) ** 2 + math.cos(a_lat * p) * math.cos(b_lat * p) * math.sin((b_lng - a_lng) * p / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


async def _pins(tid, verified_only=True):
    parts = {p["id"]: p for p in await db.service_partners.find({"tenant_id": tid, "subcategory": {"$in": list(SUB_KIND)}},
                                                                {"_id": 0, "id": 1, "name": 1, "business_name": 1, "subcategory": 1, "phone": 1, "address": 1, "lat": 1, "lng": 1, "is_active": 1}).to_list(5000)}
    shs = {s["partner_id"]: s for s in await db.mdb_stakeholders.find({"tenant_id": tid, "partner_id": {"$in": list(parts)}},
                                                                      {"_id": 0, "partner_id": 1, "gps": 1, "brand_name": 1, "legal_name": 1, "compliance_status": 1, "district_id": 1, "address": 1, "mobile": 1}).to_list(5000)}
    out = []
    for pid, p in parts.items():
        sh = shs.get(pid) or {}
        gps = sh.get("gps") or ({"lat": p["lat"], "lng": p["lng"]} if p.get("lat") is not None and p.get("lng") is not None else None)
        verified = sh.get("compliance_status") == "verified"
        if verified_only and (not verified or p.get("is_active") is False or not gps):
            continue
        out.append({"id": pid, "name": sh.get("brand_name") or p.get("business_name") or p["name"], "kind": SUB_KIND[p["subcategory"]], "subcategory": p["subcategory"],
                    "lat": gps and float(gps["lat"]), "lng": gps and float(gps["lng"]), "verified": verified, "active": p.get("is_active") is not False,
                    "status": sh.get("compliance_status") or "incomplete", "address": sh.get("address") or p.get("address"), "phone": sh.get("mobile") or p.get("phone"),
                    "district_id": sh.get("district_id")})
    return out


async def open_kinds(tid):
    menus = _merge_menus((await _load(tid)).get("menus"))
    state = {m["key"]: m.get("state", "on") for m in menus.get("top", [])}
    return [k for k, v in KINDS.items() if state.get(v["section"], "on") == "on"]


@router.get("/me/nearby")
async def nearby(lat: Optional[float] = None, lng: Optional[float] = None, radius_km: float = 10, kind: Optional[str] = None, cust=Depends(get_current_customer)):
    tid = cust["tenant_id"]
    lat = lat if lat is not None else cust.get("latitude")
    lng = lng if lng is not None else cust.get("longitude")
    allowed = await open_kinds(tid)
    if lat is None or lng is None:
        return {"center": None, "kinds": allowed, "items": [], "need_location": True}
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise HTTPException(400, "Invalid location")
    radius_km = max(1.0, min(radius_km, 50.0))
    want = [k for k in allowed if not kind or k == kind]
    items = []
    for p in await _pins(tid):
        if p["kind"] not in want:
            continue
        d = _km(lat, lng, p["lat"], p["lng"])
        if d <= radius_km:
            items.append({k: p[k] for k in ("id", "name", "kind", "lat", "lng", "address", "phone")} | {"distance_km": round(d, 2), "link": KINDS[p["kind"]]["link"]})
    items.sort(key=lambda x: x["distance_km"])
    return {"center": {"lat": lat, "lng": lng}, "kinds": allowed, "items": items[:100], "radius_km": radius_km}


@router.get("/mdb/map")
async def admin_map(user=Depends(require_roles("superadmin", "admin", "manager", "compliance_officer"))):
    tid = user["tenant_id"]
    pins = await _pins(tid, verified_only=False)
    names = {loc["id"]: loc["name"] for loc in await db.locations.find({"tenant_id": tid, "type": "district"}, {"_id": 0, "id": 1, "name": 1}).to_list(500)}
    cov = {}
    for p in pins:
        c = cov.setdefault(names.get(p["district_id"], "No district"), {k: 0 for k in KINDS})
        if p["verified"] and p["active"] and p["lat"] is not None:
            c[p["kind"]] += 1
    return {"pins": [p for p in pins if p["lat"] is not None], "missing_gps": [p for p in pins if p["lat"] is None],
            "coverage": [{"district": d, **v} for d, v in sorted(cov.items())], "open_kinds": await open_kinds(tid)}
