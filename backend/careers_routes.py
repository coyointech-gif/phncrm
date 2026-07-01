"""Careers module — job postings CRUD + public listing.

Public endpoints (no auth):
  GET  /api/public/careers                — list active jobs
  GET  /api/public/careers/{jid}          — one job (must be active)

Admin endpoints (super-admin / admin):
  GET    /api/admin/careers               — list all (incl. inactive)
  POST   /api/admin/careers               — create
  PUT    /api/admin/careers/{jid}         — update
  DELETE /api/admin/careers/{jid}         — delete
"""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import (
    db, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN,
)

public_router = APIRouter(prefix="/public/careers", tags=["careers-public"])
admin_router = APIRouter(prefix="/admin/careers", tags=["careers-admin"])

ADMIN_DEP = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN)

EMPLOYMENT_TYPES = ["full_time", "part_time", "internship", "contract", "freelance"]
EXPERIENCE_LEVELS = ["entry", "mid", "senior", "lead", "any"]


class JobIn(BaseModel):
    title: str = Field(..., min_length=2, max_length=120)
    department: str = Field("Operations", max_length=60)
    location: str = Field(..., max_length=80)
    employment_type: str = Field("full_time")
    experience_level: str = Field("mid")
    summary: str = Field("", max_length=280)
    description: str = Field("", max_length=8000)
    responsibilities: List[str] = Field(default_factory=list)
    requirements: List[str] = Field(default_factory=list)
    compensation_range: str = Field("", max_length=60)
    active: bool = True

    def normalise(self) -> dict:
        if self.employment_type not in EMPLOYMENT_TYPES:
            raise HTTPException(400, f"employment_type must be one of {EMPLOYMENT_TYPES}")
        if self.experience_level not in EXPERIENCE_LEVELS:
            raise HTTPException(400, f"experience_level must be one of {EXPERIENCE_LEVELS}")
        return {
            "title": self.title.strip(),
            "department": self.department.strip(),
            "location": self.location.strip(),
            "employment_type": self.employment_type,
            "experience_level": self.experience_level,
            "summary": self.summary.strip(),
            "description": self.description.strip(),
            "responsibilities": [r.strip() for r in self.responsibilities if r.strip()],
            "requirements": [r.strip() for r in self.requirements if r.strip()],
            "compensation_range": self.compensation_range.strip(),
            "active": self.active,
        }


def _default_tenant(request: Request) -> str:
    import os
    return (request.headers.get("X-Tenant-Id")
            or os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default"))


# ─────────────── PUBLIC ───────────────
@public_router.get("")
async def list_public_jobs(request: Request):
    rows = await db.careers.find(
        {"tenant_id": _default_tenant(request), "active": True}, {"_id": 0},
    ).sort("created_at", -1).to_list(200)
    return rows


@public_router.get("/{jid}")
async def get_public_job(jid: str, request: Request):
    doc = await db.careers.find_one(
        {"id": jid, "tenant_id": _default_tenant(request), "active": True},
        {"_id": 0},
    )
    if not doc:
        raise HTTPException(404, "Job not found or no longer active")
    return doc


# ─────────────── ADMIN ───────────────
@admin_router.get("")
async def list_admin_jobs(user: dict = Depends(ADMIN_DEP)):
    return await db.careers.find(
        {"tenant_id": user["tenant_id"]}, {"_id": 0},
    ).sort("created_at", -1).to_list(500)


@admin_router.post("")
async def create_job(body: JobIn, user: dict = Depends(ADMIN_DEP)):
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        **body.normalise(),
        "created_at": now_iso(),
        "created_by": user["id"],
    }
    await db.careers.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "careers.create", doc["id"])
    doc.pop("_id", None)
    return doc


@admin_router.put("/{jid}")
async def update_job(jid: str, body: JobIn, user: dict = Depends(ADMIN_DEP)):
    payload = body.normalise()
    payload["updated_at"] = now_iso()
    payload["updated_by"] = user["id"]
    res = await db.careers.update_one(
        {"id": jid, "tenant_id": user["tenant_id"]}, {"$set": payload},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "careers.update", jid)
    return {"success": True}


@admin_router.delete("/{jid}")
async def delete_job(jid: str, user: dict = Depends(ADMIN_DEP)):
    res = await db.careers.delete_one(
        {"id": jid, "tenant_id": user["tenant_id"]},
    )
    if res.deleted_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "careers.delete", jid)
    return {"success": True}


@admin_router.post("/{jid}/toggle")
async def toggle_active(jid: str, user: dict = Depends(ADMIN_DEP)):
    doc = await db.careers.find_one(
        {"id": jid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not doc:
        raise HTTPException(404, "Not found")
    new_state = not bool(doc.get("active"))
    await db.careers.update_one(
        {"id": jid, "tenant_id": user["tenant_id"]},
        {"$set": {"active": new_state, "updated_at": now_iso()}},
    )
    await audit(user["tenant_id"], user["id"], "careers.toggle", jid,
                meta={"active": new_state})
    return {"success": True, "active": new_state}


# Optional: seed a couple of demo openings so the page isn't blank on first
# run.  Called from server startup after `create_indexes()`.
async def seed_defaults():
    import os
    tid = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
    if await db.careers.count_documents({"tenant_id": tid}) > 0:
        return
    samples = [
        {
            "title": "Field Collection Executive",
            "department": "Operations", "location": "Trivandrum",
            "employment_type": "full_time", "experience_level": "entry",
            "summary": "Doorstep biomedical waste collection across Trivandrum wards.",
            "description": "Join our field operations team. You will handle scheduled pickups from households, clinics and small hospitals — following BMW-2016 protocols end to end.",
            "responsibilities": [
                "Complete scheduled pickups within assigned zones",
                "Follow colour-code segregation & PPE protocols",
                "Update the Rescigo app after every pickup",
                "Report incidents to the supervisor within 30 minutes",
            ],
            "requirements": [
                "Two-wheeler license + own vehicle",
                "Malayalam + basic English",
                "Physically fit; willingness to wear full PPE",
                "Prior field experience preferred but not required",
            ],
            "compensation_range": "\u20B9 18,000 – 24,000 / month + fuel",
            "active": True,
        },
        {
            "title": "Government Liaison Officer",
            "department": "Public Affairs", "location": "Trivandrum / Kochi",
            "employment_type": "full_time", "experience_level": "mid",
            "summary": "Own our LSGD and Kerala Health Department engagements.",
            "description": "You will represent Rescigo at LSGD and Kerala Health Department meetings, drive tender participation and manage renewal timelines.",
            "responsibilities": [
                "Track LSGD tenders and MoU renewals",
                "Attend departmental review meetings",
                "Draft compliance reports for KSPCB / DHS",
                "Coordinate with district health officers",
            ],
            "requirements": [
                "3+ years in Kerala civic / govt liaison roles",
                "Fluent Malayalam and English",
                "Understanding of Panchayati Raj / Municipality Acts",
                "Existing rapport with Kerala LSGD network is a plus",
            ],
            "compensation_range": "\u20B9 45,000 – 65,000 / month",
            "active": True,
        },
        {
            "title": "Full-Stack Engineer",
            "department": "Product", "location": "Remote / Trivandrum",
            "employment_type": "full_time", "experience_level": "senior",
            "summary": "React + FastAPI on our multi-tenant civic-tech platform.",
            "description": "You will build features across our Waste, Health and Commerce modules — from partner portals to CRM billing to public marketing pages.",
            "responsibilities": [
                "Ship features end-to-end (React + Tailwind + FastAPI + MongoDB)",
                "Design multi-tenant DB schemas and safe cascade flows",
                "Own release quality with unit and integration tests",
                "Mentor 1–2 junior engineers",
            ],
            "requirements": [
                "4+ years across React and a Python framework",
                "MongoDB / Postgres experience",
                "Strong product taste — you can argue about UX",
                "Bonus: prior work in healthcare or civic tech",
            ],
            "compensation_range": "\u20B9 15 – 24 LPA + ESOPs",
            "active": True,
        },
    ]
    for s in samples:
        await db.careers.insert_one({
            "id": new_id(), "tenant_id": tid,
            **s, "created_at": now_iso(),
        })
