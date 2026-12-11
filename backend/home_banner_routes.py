"""Customer app Home banner slides — admins edit text, picture and link; customers read enabled ones."""
import uuid
from datetime import datetime, timezone
from typing import Optional

import requests
from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field, field_validator
from starlette.concurrency import run_in_threadpool

from core import db, get_current_customer, get_current_user
from storage import APP_NAME, get_object, put_object

router = APIRouter(tags=["home-banners"])
IMG_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
MAX_BYTES = 5 * 1024 * 1024

DEFAULT_BANNERS = [
    {"id": "default-1", "title": "Complete Healthcare\n& Waste Management", "highlight": "in One Platform",
     "subtitle": "Safe. Compliant. Reliable.", "image_url": "/app-art/home_banner.webp", "link": "/me/health", "enabled": True},
    {"id": "default-2", "title": "Medicines Delivered", "highlight": "to Your Door",
     "subtitle": "Genuine medicines & health essentials.", "image_url": "/app-art/hero_pharmacy.webp", "link": "/me/pharmacy", "enabled": True},
    {"id": "default-3", "title": "Medical Equipment", "highlight": "on Rent",
     "subtitle": "Beds, wheelchairs, oxygen & more.", "image_url": "/app-art/hero_rentals.webp", "link": "/me/rentals", "enabled": True},
    {"id": "default-4", "title": "Hygiene & Safety", "highlight": "Supplies Store",
     "subtitle": "Biohazard bags, PPE & disposables.", "image_url": "/app-art/hero_store.webp", "link": "/me/care-store", "enabled": True},
]


class Banner(BaseModel):
    id: Optional[str] = None
    title: str = Field(min_length=1, max_length=80)
    highlight: str = Field(default="", max_length=60)
    subtitle: str = Field(default="", max_length=120)
    image_url: str = Field(default="", max_length=300)
    link: str = Field(default="/me", max_length=300)
    enabled: bool = True

    @field_validator("link")
    @classmethod
    def _link(cls, v: str) -> str:
        v = (v or "/me").strip()
        if not (v.startswith("/me") or (v.startswith("https://") and len(v) > len("https://") + 3)):
            raise ValueError("Link must be an app page (starting with /me) or an https:// address")
        return v

    @field_validator("image_url")
    @classmethod
    def _img(cls, v: str) -> str:
        v = (v or "").strip()
        if v and not (v.startswith("/app-art/") or v.startswith("/api/public/cms-files/") or v.startswith("https://")):
            raise ValueError("Use an uploaded picture, a built-in picture or an https:// image address")
        return v


class BannersIn(BaseModel):
    banners: list[Banner] = Field(max_length=8)


def _admin(user: dict):
    if (user.get("role") or "").lower() not in {"superadmin", "admin", "manager"}:
        raise HTTPException(403, "Admins only")


async def _banners(tid: str) -> list:
    doc = await db.customer_app_cms.find_one({"tenant_id": tid}, {"_id": 0, "home_banners": 1}) or {}
    rows = doc.get("home_banners")
    return DEFAULT_BANNERS if rows is None else rows


@router.get("/crm/cms/home-banners")
async def admin_list(user: dict = Depends(get_current_user)):
    _admin(user)
    return {"banners": await _banners(user["tenant_id"]), "defaults": DEFAULT_BANNERS}


@router.put("/crm/cms/home-banners")
async def admin_save(body: BannersIn, user: dict = Depends(get_current_user)):
    _admin(user)
    rows = [{**b.model_dump(), "id": b.id or str(uuid.uuid4())} for b in body.banners]
    await db.customer_app_cms.update_one(
        {"tenant_id": user["tenant_id"]},
        {"$set": {"home_banners": rows, "home_banners_updated_at": datetime.now(timezone.utc).isoformat(),
                  "home_banners_updated_by": user.get("name") or user.get("email")}},
        upsert=True)
    return {"banners": rows}


@router.post("/crm/cms/home-banners/image")
async def admin_upload(file: UploadFile = File(...), user: dict = Depends(get_current_user)):
    _admin(user)
    ext = IMG_TYPES.get(file.content_type or "")
    if not ext:
        raise HTTPException(400, "Upload a JPG, PNG or WEBP picture")
    data = await file.read()
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "Picture is larger than 5 MB")
    magic = {"jpg": data[:3] == b"\xff\xd8\xff", "png": data[:8] == b"\x89PNG\r\n\x1a\n", "webp": data[:4] == b"RIFF" and data[8:12] == b"WEBP"}
    if not magic[ext]:
        raise HTTPException(400, "The file is not a valid picture")
    fid = str(uuid.uuid4())
    path = f"{APP_NAME}/banners/{user['tenant_id']}/{fid}.{ext}"
    try:
        res = await run_in_threadpool(put_object, path, data, file.content_type)
    except (requests.RequestException, RuntimeError) as e:
        code = getattr(getattr(e, "response", None), "status_code", None)
        raise HTTPException(503, "Picture storage is unavailable right now — try again shortly"
                            if code not in (402, 439) else "Picture storage is full or paused — contact support")
    await db.files.insert_one({"id": fid, "tenant_id": user["tenant_id"], "owner_id": user["id"], "kind": "home_banner",
                               "storage_path": res["path"], "original_filename": file.filename,
                               "content_type": file.content_type, "size": res.get("size", len(data)),
                               "is_deleted": False, "created_at": datetime.now(timezone.utc).isoformat()})
    return {"id": fid, "url": f"/api/public/cms-files/{fid}"}


@router.get("/public/cms-files/{fid}")
async def public_file(fid: str):
    rec = await db.files.find_one({"id": fid, "kind": "home_banner", "is_deleted": False}, {"_id": 0})
    if not rec:
        raise HTTPException(404, "Picture not found")
    try:
        data, ctype = await run_in_threadpool(get_object, rec["storage_path"])
    except (requests.RequestException, RuntimeError):
        raise HTTPException(503, "Picture temporarily unavailable")
    return Response(content=data, media_type=rec.get("content_type") or ctype,
                    headers={"Cache-Control": "public, max-age=86400"})


@router.get("/me/cms/home-banners")
async def customer_list(cust: dict = Depends(get_current_customer)):
    return {"banners": [b for b in await _banners(cust["tenant_id"]) if b.get("enabled")]}
