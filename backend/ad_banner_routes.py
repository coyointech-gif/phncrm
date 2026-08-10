"""
Ad Banner Manager
=================
Home-page promotional banners with geo + date targeting.

Collections:
    ad_banners        — the banner definitions
    ad_banner_clicks  — click log (append-only, small)

Admin endpoints  (require admin/superadmin):
    GET    /crm/ads
    POST   /crm/ads
    PUT    /crm/ads/{id}
    DELETE /crm/ads/{id}
    POST   /crm/ads/{id}/toggle

Customer endpoints:
    GET  /me/ads/home           — active banners matching this customer's geo + today
    POST /me/ads/{id}/click     — record a click (best-effort analytics)
"""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, get_current_customer, get_current_user


router = APIRouter(tags=["ad-banners"])


def _today_str() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _require_admin(user: dict):
    role = (user.get("role") or "").lower()
    if role not in {"superadmin", "admin", "manager"}:
        raise HTTPException(403, "Admins only")


# ─── Pydantic ───────────────────────────────────────────────
class BannerImage(BaseModel):
    url: str
    alt: Optional[str] = None
    link_url: Optional[str] = None  # per-image override for click-through


class BannerTargets(BaseModel):
    district_ids: List[str] = Field(default_factory=list)
    lsgd_ids: List[str] = Field(default_factory=list)
    ward_ids: List[str] = Field(default_factory=list)
    health_zone_ids: List[str] = Field(default_factory=list)


class BannerIn(BaseModel):
    title: str
    subtitle: Optional[str] = None
    images: List[BannerImage] = Field(default_factory=list)
    link_url: Optional[str] = None          # global click-through (fallback)
    targets: BannerTargets = Field(default_factory=BannerTargets)
    start_date: Optional[str] = None        # YYYY-MM-DD (inclusive)
    end_date: Optional[str] = None          # YYYY-MM-DD (inclusive)
    active: bool = True
    order: int = 0
    layout: Optional[str] = "single"        # "single" | "carousel"


# ─── Admin endpoints ────────────────────────────────────────
@router.get("/crm/ads")
async def list_ads(user: dict = Depends(get_current_user)):
    _require_admin(user)
    rows = await db.ad_banners.find(
        {"tenant_id": user["tenant_id"]},
        {"_id": 0},
    ).sort([("order", 1), ("created_at", -1)]).to_list(500)

    # Compute basic click counts
    ids = [r["id"] for r in rows]
    if ids:
        agg = db.ad_banner_clicks.aggregate([
            {"$match": {"tenant_id": user["tenant_id"], "banner_id": {"$in": ids}}},
            {"$group": {"_id": "$banner_id", "clicks": {"$sum": 1}}},
        ])
        counts = {g["_id"]: g["clicks"] async for g in agg}
        for r in rows:
            r["click_count"] = counts.get(r["id"], 0)
    return rows


@router.post("/crm/ads")
async def create_ad(body: BannerIn, user: dict = Depends(get_current_user)):
    _require_admin(user)
    if not body.title.strip():
        raise HTTPException(422, "Title is required")
    if not body.images:
        raise HTTPException(422, "Add at least one image")
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "title": body.title.strip(),
        "subtitle": (body.subtitle or "").strip() or None,
        "images": [i.model_dump() for i in body.images],
        "link_url": (body.link_url or "").strip() or None,
        "targets": body.targets.model_dump(),
        "start_date": body.start_date or None,
        "end_date": body.end_date or None,
        "active": bool(body.active),
        "order": int(body.order or 0),
        "layout": body.layout or "single",
        "created_at": now_iso(),
        "created_by": user["id"],
        "created_by_name": user.get("name") or user.get("email"),
        "click_count": 0,
    }
    await db.ad_banners.insert_one(dict(doc))
    return doc


@router.put("/crm/ads/{ad_id}")
async def update_ad(ad_id: str, body: BannerIn, user: dict = Depends(get_current_user)):
    _require_admin(user)
    if not body.images:
        raise HTTPException(422, "Add at least one image")
    r = await db.ad_banners.update_one(
        {"id": ad_id, "tenant_id": user["tenant_id"]},
        {"$set": {
            "title": body.title.strip(),
            "subtitle": (body.subtitle or "").strip() or None,
            "images": [i.model_dump() for i in body.images],
            "link_url": (body.link_url or "").strip() or None,
            "targets": body.targets.model_dump(),
            "start_date": body.start_date or None,
            "end_date": body.end_date or None,
            "active": bool(body.active),
            "order": int(body.order or 0),
            "layout": body.layout or "single",
            "updated_at": now_iso(),
            "updated_by": user["id"],
            "updated_by_name": user.get("name") or user.get("email"),
        }},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Banner not found")
    return {"updated": True}


@router.delete("/crm/ads/{ad_id}")
async def delete_ad(ad_id: str, user: dict = Depends(get_current_user)):
    _require_admin(user)
    r = await db.ad_banners.delete_one({"id": ad_id, "tenant_id": user["tenant_id"]})
    if r.deleted_count == 0:
        raise HTTPException(404, "Banner not found")
    return {"deleted": True}


@router.post("/crm/ads/{ad_id}/toggle")
async def toggle_ad(ad_id: str, user: dict = Depends(get_current_user)):
    _require_admin(user)
    doc = await db.ad_banners.find_one({"id": ad_id, "tenant_id": user["tenant_id"]}, {"_id": 0, "active": 1})
    if not doc:
        raise HTTPException(404, "Banner not found")
    new_state = not doc.get("active", True)
    await db.ad_banners.update_one(
        {"id": ad_id, "tenant_id": user["tenant_id"]},
        {"$set": {"active": new_state, "updated_at": now_iso(), "updated_by": user["id"]}},
    )
    return {"active": new_state}


# ─── Customer-facing ────────────────────────────────────────
async def _customer_health_zone_id(tenant_id: str, ward_id: Optional[str]) -> Optional[str]:
    if not ward_id:
        return None
    link = await db.health_zone_wards.find_one(
        {"tenant_id": tenant_id, "ward_id": ward_id}, {"_id": 0, "zone_id": 1},
    )
    return (link or {}).get("zone_id")


def _banner_matches(banner: dict, geo: dict, today: str) -> bool:
    # Date window
    sd = banner.get("start_date")
    ed = banner.get("end_date")
    if sd and today < sd:
        return False
    if ed and today > ed:
        return False

    # Targeting — an empty list means "all"
    t = banner.get("targets") or {}
    for cust_key, tgt_key in [("district_id", "district_ids"),
                                ("lsgd_id", "lsgd_ids"),
                                ("ward_id", "ward_ids"),
                                ("health_zone_id", "health_zone_ids")]:
        ids = t.get(tgt_key) or []
        if ids and geo.get(cust_key) not in ids:
            return False
    return True


@router.get("/me/ads/home")
async def me_home_ads(cust: dict = Depends(get_current_customer), debug: int = 0):
    """Return active banners matching this customer's geo + today's date.

    Pass ?debug=1 to also see excluded banners with the reason (useful when
    testing why a banner isn't showing for a specific customer).
    """
    tid = cust["tenant_id"]
    hz_id = await _customer_health_zone_id(tid, cust.get("ward_id"))
    geo = {
        "district_id":     cust.get("district_id"),
        "lsgd_id":         cust.get("lsgd_id"),
        "ward_id":         cust.get("ward_id"),
        "health_zone_id":  hz_id,
    }
    today = _today_str()

    rows = await db.ad_banners.find(
        {"tenant_id": tid, "active": True},
        {"_id": 0, "created_by": 0, "created_by_name": 0,
         "updated_by": 0, "updated_by_name": 0, "click_count": 0},
    ).sort([("order", 1), ("created_at", -1)]).to_list(200)

    matched = [b for b in rows if _banner_matches(b, geo, today)]

    if debug:
        # Enrich rejected banners with a human reason
        def reason(b):
            sd, ed = b.get("start_date"), b.get("end_date")
            if sd and today < sd: return f"Starts on {sd} (today {today})"
            if ed and today > ed: return f"Ended on {ed} (today {today})"
            t = b.get("targets") or {}
            for cust_key, tgt_key in [("district_id","district_ids"),
                                        ("lsgd_id","lsgd_ids"),
                                        ("ward_id","ward_ids"),
                                        ("health_zone_id","health_zone_ids")]:
                ids = t.get(tgt_key) or []
                if ids and geo.get(cust_key) not in ids:
                    return (f"Geo mismatch on {cust_key}: customer={geo.get(cust_key)}, "
                             f"banner_targets={ids}")
            return None
        excluded = [{"id": b["id"], "title": b.get("title"),
                     "reason": reason(b)} for b in rows if reason(b)]
        return {
            "banners": matched,
            "geo": geo,
            "today": today,
            "total_active": len(rows),
            "shown": len(matched),
            "excluded": excluded,
        }
    return {"banners": matched, "geo": geo}


@router.post("/me/ads/{ad_id}/click")
async def record_click(ad_id: str, cust: dict = Depends(get_current_customer)):
    """Best-effort click log. Never blocks the customer journey."""
    exists = await db.ad_banners.find_one(
        {"id": ad_id, "tenant_id": cust["tenant_id"]}, {"_id": 0, "id": 1},
    )
    if not exists:
        raise HTTPException(404, "Banner not found")
    await db.ad_banner_clicks.insert_one({
        "id": new_id(),
        "tenant_id": cust["tenant_id"],
        "banner_id": ad_id,
        "customer_id": cust["id"],
        "clicked_at": now_iso(),
    })
    return {"ok": True}
