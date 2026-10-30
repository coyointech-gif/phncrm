"""
Publications CMS — unified content management for all public-facing long-form
content: Newsroom, White Papers, Research Reports, CSR Publications, Security
Docs. Single collection `db.publications` with a `kind` discriminator so the
admin UI, public listings, and download-gate flow can share one pipeline.

Also hosts an admin-only AI image generation endpoint (Nano Banana) for hero
images, covers, and infographics.
"""

import base64
import os
import re
import secrets
from pathlib import Path
from typing import List, Optional

from dotenv import load_dotenv
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, EmailStr, Field

from core import db, require_roles, new_id, now_iso, audit

load_dotenv()

public_router = APIRouter(prefix="/publications", tags=["publications-public"])
admin_router = APIRouter(prefix="/admin/publications", tags=["publications-admin"])
media_router = APIRouter(prefix="/admin/media", tags=["media-admin"])

ADMIN_DEP = require_roles("superadmin", "admin")

KINDS = ("newsroom", "white_paper", "research", "csr_report", "security_doc")
STATUSES = ("draft", "review", "published", "archived")
AUDIENCES = ("public", "government", "partner")

MEDIA_DIR = Path("/app/backend/_media")
MEDIA_DIR.mkdir(exist_ok=True)


# ---------- Models ----------
class PublicationIn(BaseModel):
    kind: str = "newsroom"
    title: str
    subtitle: Optional[str] = ""
    category: Optional[str] = ""
    cover_url: Optional[str] = ""
    pdf_url: Optional[str] = ""
    author: Optional[str] = ""
    summary: Optional[str] = ""
    body_html: Optional[str] = ""
    highlights: List[str] = Field(default_factory=list)
    cta_label: Optional[str] = ""
    cta_url: Optional[str] = ""
    seo_title: Optional[str] = ""
    seo_description: Optional[str] = ""
    seo_keywords: Optional[str] = ""
    status: str = "draft"
    audience: str = "public"
    download_gate: bool = False
    featured: bool = False


class DownloadGateIn(BaseModel):
    name: str
    email: EmailStr
    organization: Optional[str] = ""
    phone: Optional[str] = ""


class ImageGenIn(BaseModel):
    prompt: str
    aspect: Optional[str] = "16:9"   # hint only — gemini decides
    session_id: Optional[str] = None


# ---------- Helpers ----------
def _slugify(s: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", (s or "").lower()).strip("-")
    return s[:80] or secrets.token_hex(4)


async def _unique_slug(title: str, tenant_id: str,
                       exclude_id: Optional[str] = None) -> str:
    base = _slugify(title)
    candidate = base
    n = 2
    while True:
        q = {"tenant_id": tenant_id, "slug": candidate}
        if exclude_id:
            q["id"] = {"$ne": exclude_id}
        if not await db.publications.find_one(q, {"_id": 0, "id": 1}):
            return candidate
        candidate = f"{base}-{n}"
        n += 1


def _validate(body: PublicationIn) -> None:
    if body.kind not in KINDS:
        raise HTTPException(400, f"kind must be one of {KINDS}")
    if body.status not in STATUSES:
        raise HTTPException(400, f"status must be one of {STATUSES}")
    if body.audience not in AUDIENCES:
        raise HTTPException(400, f"audience must be one of {AUDIENCES}")


# =============================================================================
# ADMIN — CRUD
# =============================================================================
@admin_router.get("")
async def list_admin(
    kind: Optional[str] = None,
    status: Optional[str] = None,
    search: Optional[str] = None,
    user: dict = Depends(ADMIN_DEP),
):
    q: dict = {"tenant_id": user["tenant_id"]}
    if kind:
        q["kind"] = kind
    if status:
        q["status"] = status
    if search:
        q["$or"] = [
            {"title": {"$regex": re.escape(search), "$options": "i"}},
            {"summary": {"$regex": re.escape(search), "$options": "i"}},
            {"category": {"$regex": re.escape(search), "$options": "i"}},
        ]
    rows = await db.publications.find(q, {"_id": 0}).sort("created_at", -1).to_list(500)
    return rows


@admin_router.get("/{pid}")
async def get_admin(pid: str, user: dict = Depends(ADMIN_DEP)):
    p = await db.publications.find_one(
        {"id": pid, "tenant_id": user["tenant_id"]}, {"_id": 0}
    )
    if not p:
        raise HTTPException(404, "Publication not found")
    return p


@admin_router.post("")
async def create_admin(body: PublicationIn, user: dict = Depends(ADMIN_DEP)):
    _validate(body)
    pid = new_id()
    slug = await _unique_slug(body.title, user["tenant_id"])
    doc = {
        "id": pid,
        "tenant_id": user["tenant_id"],
        "slug": slug,
        "created_at": now_iso(),
        "created_by_id": user["id"],
        "created_by_name": user.get("name") or user.get("email", ""),
        "updated_at": now_iso(),
        "view_count": 0,
        "download_count": 0,
        "published_at": now_iso() if body.status == "published" else None,
        **body.dict(),
    }
    await db.publications.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "publication.create", pid,
                meta={"slug": slug, "kind": body.kind, "status": body.status})
    return await db.publications.find_one({"id": pid}, {"_id": 0})


@admin_router.put("/{pid}")
async def update_admin(pid: str, body: PublicationIn,
                        user: dict = Depends(ADMIN_DEP)):
    _validate(body)
    existing = await db.publications.find_one(
        {"id": pid, "tenant_id": user["tenant_id"]}, {"_id": 0}
    )
    if not existing:
        raise HTTPException(404, "Publication not found")
    slug = existing["slug"]
    if existing["title"] != body.title:
        slug = await _unique_slug(body.title, user["tenant_id"], exclude_id=pid)
    patch = {**body.dict(), "slug": slug, "updated_at": now_iso()}
    if body.status == "published" and existing.get("status") != "published":
        patch["published_at"] = now_iso()
    await db.publications.update_one({"id": pid}, {"$set": patch})
    await audit(user["tenant_id"], user["id"], "publication.update", pid,
                meta={"slug": slug, "status": body.status})
    return await db.publications.find_one({"id": pid}, {"_id": 0})


@admin_router.delete("/{pid}")
async def delete_admin(pid: str, user: dict = Depends(ADMIN_DEP)):
    r = await db.publications.delete_one(
        {"id": pid, "tenant_id": user["tenant_id"]}
    )
    if r.deleted_count == 0:
        raise HTTPException(404, "Publication not found")
    await audit(user["tenant_id"], user["id"], "publication.delete", pid)
    return {"ok": True}


# =============================================================================
# PUBLIC
# =============================================================================
@public_router.get("")
async def list_public(kind: Optional[str] = None,
                       category: Optional[str] = None,
                       featured: Optional[bool] = None,
                       limit: int = Query(50, le=200)):
    tid = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
    q: dict = {"tenant_id": tid, "status": "published", "audience": "public"}
    if kind:
        q["kind"] = kind
    if category:
        q["category"] = category
    if featured is not None:
        q["featured"] = featured
    rows = await db.publications.find(q, {
        "_id": 0, "body_html": 0,
    }).sort("published_at", -1).to_list(limit)
    return rows


@public_router.get("/{slug}")
async def get_public(slug: str):
    tid = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
    p = await db.publications.find_one(
        {"tenant_id": tid, "slug": slug, "status": "published"}, {"_id": 0}
    )
    if not p:
        raise HTTPException(404, "Not found")
    await db.publications.update_one({"id": p["id"]}, {"$inc": {"view_count": 1}})
    return p


@public_router.post("/{slug}/download")
async def download_gate(slug: str, body: DownloadGateIn, request: Request):
    """Capture email → save CRM lead → return PDF url immediately."""
    tid = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
    p = await db.publications.find_one(
        {"tenant_id": tid, "slug": slug, "status": "published"}, {"_id": 0}
    )
    if not p:
        raise HTTPException(404, "Not found")
    if not p.get("pdf_url"):
        raise HTTPException(400, "No PDF available for this publication")
    ip = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() \
         or (request.client.host if request.client else "")
    # Write CRM lead (idempotent on phone/email — not erroring on dup)
    lead_id = new_id()
    await db.leads.insert_one({
        "id": lead_id,
        "tenant_id": tid,
        "name": body.name,
        "email": body.email.lower(),
        "phone": body.phone or "",
        "organization": body.organization or "",
        "message": f"Downloaded: {p['title']}",
        "status": "new",
        "source": "white_paper_download",
        "lead_source": "publication_download",
        "related_publication_id": p["id"],
        "related_publication_slug": p["slug"],
        "related_publication_title": p["title"],
        "ip": ip,
        "user_agent": request.headers.get("user-agent", "")[:400],
        "created_at": now_iso(),
    })
    await db.publications.update_one({"id": p["id"]}, {"$inc": {"download_count": 1}})
    return {"ok": True, "pdf_url": p["pdf_url"], "lead_id": lead_id}


# =============================================================================
# ADMIN — AI IMAGE GENERATION (Nano Banana)
# =============================================================================
@media_router.post("/generate")
async def generate_image(body: ImageGenIn, user: dict = Depends(ADMIN_DEP)):
    """Generate an image via Gemini Nano Banana, persist to disk, return URL."""
    try:
        from emergentintegrations.llm.chat import LlmChat, UserMessage
    except ImportError:
        raise HTTPException(500, "emergentintegrations not installed")
    api_key = os.environ.get("EMERGENT_LLM_KEY")
    if not api_key:
        raise HTTPException(500, "EMERGENT_LLM_KEY not configured")
    session_id = body.session_id or f"media-{secrets.token_hex(8)}"
    chat = LlmChat(api_key=api_key, session_id=session_id,
                   system_message="You are a world-class visual designer creating premium, corporate, government-grade imagery for an enterprise waste-management and public-health SaaS brand named Rescigo Health.")
    chat.with_model("gemini", "gemini-3.1-flash-image-preview") \
        .with_params(modalities=["image", "text"])
    msg = UserMessage(text=f"{body.prompt}\n\nStyle: premium enterprise SaaS, corporate authority, government trust, ESG, clean composition, {body.aspect} aspect, subtle green + navy palette with white space.")
    try:
        _text, images = await chat.send_message_multimodal_response(msg)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Image generation failed: {e}")
    if not images:
        raise HTTPException(502, "No image returned")
    img = images[0]
    mime = img.get("mime_type", "image/png")
    ext = "png" if "png" in mime else ("jpg" if "jpeg" in mime or "jpg" in mime else "bin")
    fname = f"{new_id()}.{ext}"
    path = MEDIA_DIR / fname
    path.write_bytes(base64.b64decode(img["data"]))
    # URL served by the public media endpoint
    url = f"/api/media/{fname}"
    await db.media_assets.insert_one({
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "filename": fname,
        "url": url,
        "mime_type": mime,
        "source": "nano_banana",
        "prompt": body.prompt,
        "created_at": now_iso(),
        "created_by_id": user["id"],
    })
    return {"ok": True, "url": url, "mime_type": mime}


@media_router.get("")
async def list_media(limit: int = Query(60, le=200),
                      source: Optional[str] = None,
                      user: dict = Depends(ADMIN_DEP)):
    q: dict = {"tenant_id": user["tenant_id"]}
    if source:
        q["source"] = source
    rows = await db.media_assets.find(q, {"_id": 0}).sort("created_at", -1).to_list(limit)
    return rows


@media_router.post("/upload")
async def upload_media(file: UploadFile = File(...),
                        user: dict = Depends(ADMIN_DEP)):
    """Accept an uploaded image/document, save to disk, return URL."""
    ext_map = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp",
               "image/gif": "gif", "application/pdf": "pdf"}
    mime = file.content_type or "application/octet-stream"
    ext = ext_map.get(mime)
    if not ext:
        raise HTTPException(400, "Only JPG, PNG, WEBP, GIF images or PDF files are allowed")
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(400, "File exceeds 10MB limit")
    magic = {"jpg": (b"\xff\xd8",), "png": (b"\x89PNG",), "gif": (b"GIF8",), "pdf": (b"%PDF",), "webp": (b"RIFF",)}
    if not data.startswith(magic[ext]):
        raise HTTPException(400, "File content does not match its type")
    fname = f"{new_id()}.{ext}"
    (MEDIA_DIR / fname).write_bytes(data)
    url = f"/api/media/{fname}"
    asset_id = new_id()
    await db.media_assets.insert_one({
        "id": asset_id,
        "tenant_id": user["tenant_id"],
        "filename": fname,
        "original_filename": file.filename or fname,
        "url": url,
        "mime_type": mime,
        "size_bytes": len(data),
        "source": "upload",
        "created_at": now_iso(),
        "created_by_id": user["id"],
    })
    return {"ok": True, "id": asset_id, "url": url, "mime_type": mime,
            "filename": fname, "size_bytes": len(data)}


@media_router.delete("/{asset_id}")
async def delete_media(asset_id: str, user: dict = Depends(ADMIN_DEP)):
    asset = await db.media_assets.find_one(
        {"id": asset_id, "tenant_id": user["tenant_id"]}, {"_id": 0}
    )
    if not asset:
        raise HTTPException(404, "Asset not found")
    # Delete file on disk (best-effort — never block on missing file)
    try:
        path = MEDIA_DIR / asset["filename"]
        if path.exists():
            path.unlink()
    except OSError:
        pass
    await db.media_assets.delete_one({"id": asset_id})
    await audit(user["tenant_id"], user["id"], "media.delete", asset_id,
                meta={"filename": asset["filename"], "source": asset.get("source")})
    return {"ok": True}
