"""Rescigo Care phase 3: doctor professional profile + verification, feature switches (global + per partner),
manual approvals with audit, partner public pages + custom domain verification."""
import re
import secrets
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from care_routes import care_settings
from core import db, new_id, now_iso, require_roles
from service_partners_routes import get_current_partner

partner_router = APIRouter(prefix="/service-partners/me/care", tags=["care3"])
admin_router = APIRouter(prefix="/crm/care", tags=["care3"])
public_router = APIRouter(prefix="/public", tags=["care3"])
SA = Depends(require_roles("superadmin", "admin"))

FEATURES = {"op_booking": "OP booking", "online_consult": "Online consultation", "walk_in": "Walk-in OP", "emergency_op": "Emergency OP",
            "fast_track_fee": "Optional fast-track fee", "instant": "Instant consultation", "video": "Video consultation",
            "e_prescriptions": "Digital prescriptions", "doctor_profile": "Doctor public profile", "custom_domain": "Partner custom domain",
            "white_label": "White-label mode", "whatsapp": "WhatsApp notifications", "online_payments": "Online payments", "multi_branch": "Multi-branch management"}
OFF_BY_DEFAULT = {"white_label", "custom_domain", "multi_branch"}
VSTATES = ("draft", "submitted", "under_review", "info_required", "verified", "rejected", "suspended", "expired")


async def effective_features(p: dict) -> dict:
    g = (await care_settings(p["tenant_id"])).get("features") or {}
    own = p.get("feature_flags") or {}
    out = {}
    for k, lbl in FEATURES.items():
        gv = g.get(k, k not in OFF_BY_DEFAULT)
        pv = own.get(k)  # None = follow global; True/False = partner override
        on = (pv if pv is not None else gv) if k in OFF_BY_DEFAULT else (gv and (pv if pv is not None else True))
        out[k] = {"label": lbl, "global": gv, "partner": pv, "on": on}
    return out


async def record_approval(tid: str, kind: str, partner: dict, before, after, requested_by: str, status: str = "pending",
                          decided_by: Optional[str] = None, reason: Optional[str] = None) -> dict:
    a = {"id": new_id(), "tenant_id": tid, "type": kind, "partner_id": partner["id"], "partner_name": partner.get("name"), "before": before, "after": after,
         "status": status, "requested_by": requested_by, "requested_at": now_iso(), "decided_by": decided_by, "decided_at": now_iso() if decided_by else None, "reason": reason}
    await db.care_approvals.insert_one(a)
    a.pop("_id", None)
    return a


# ───────────────────────── doctor professional profile
class Qual(BaseModel):
    degree: str = Field(..., min_length=2, max_length=60)
    institution: Optional[str] = Field(None, max_length=120)
    year: Optional[int] = Field(None, ge=1950, le=2100)
    cert_path: Optional[str] = None


class Licence(BaseModel):
    council: Optional[str] = Field(None, max_length=120)
    reg_no: Optional[str] = Field(None, max_length=40)
    reg_date: Optional[str] = None
    valid_till: Optional[str] = None
    cert_path: Optional[str] = None


class ProfileIn(BaseModel):
    display_name: Optional[str] = Field(None, max_length=80)
    gender: Optional[str] = Field(None, max_length=12)
    specialty: Optional[str] = Field(None, max_length=60)
    secondary_specialties: List[str] = []
    department: Optional[str] = Field(None, max_length=60)
    designation: Optional[str] = Field(None, max_length=80)
    experience_years: Optional[int] = Field(None, ge=0, le=70)
    languages: List[str] = []
    bio: Optional[str] = Field(None, max_length=2000)
    previous_institutions: Optional[str] = Field(None, max_length=500)
    qualifications: List[Qual] = []
    licence: Optional[Licence] = None
    socials: dict = {}
    socials_visible: dict = {}
    slug: Optional[str] = Field(None, max_length=60)
    seo_title: Optional[str] = Field(None, max_length=80)
    seo_description: Optional[str] = Field(None, max_length=200)
    public: bool = True
    fast_track_fee: Optional[float] = Field(None, ge=0, le=10000)


def _slugify(s: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", (s or "").lower())).strip("-")[:60]


async def _doc(ctx):
    p = ctx["partner"]
    if p.get("subcategory") != "doctor" or (ctx["user"].get("role") or "") == "op_desk":
        raise HTTPException(403, "Only doctors can edit a professional profile")
    return p


@partner_router.get("/profile")
async def get_profile(ctx: dict = Depends(get_current_partner)):
    p = await _doc(ctx)
    d = await db.doctor_profiles.find_one({"partner_id": p["id"]}, {"_id": 0, "google_refresh_token_enc": 0}) or {}
    d.setdefault("slug", _slugify(p["name"]))
    d.setdefault("verification_status", "verified" if p.get("is_verified") else "draft")
    d["features"] = await effective_features(p)
    pend = await db.care_approvals.find_one({"partner_id": p["id"], "type": "fast_track_fee", "status": "pending"}, {"_id": 0, "after": 1}, sort=[("requested_at", -1)])
    d["pending_fast_track_fee"] = (pend or {}).get("after")
    return d


@partner_router.put("/profile")
async def put_profile(body: ProfileIn, ctx: dict = Depends(get_current_partner)):
    p = await _doc(ctx)
    v = body.model_dump()
    v["slug"] = _slugify(v.get("slug") or p["name"])
    if not v["slug"]:
        raise HTTPException(400, "Choose a profile link")
    if await db.doctor_profiles.find_one({"slug": v["slug"], "partner_id": {"$ne": p["id"]}}):
        raise HTTPException(409, "This profile link is taken")
    cur = await db.doctor_profiles.find_one({"partner_id": p["id"]}, {"_id": 0, "licence": 1, "qualifications": 1, "verification_status": 1, "fast_track_fee": 1}) or {}
    ft = v.pop("fast_track_fee")
    if ft is not None and ft != cur.get("fast_track_fee"):
        await record_approval(p["tenant_id"], "fast_track_fee", p, cur.get("fast_track_fee"), ft, ctx["user"].get("email"))
    upd = {k: x for k, x in v.items()}
    if cur.get("verification_status") == "verified" and (upd.get("licence") != cur.get("licence") or upd.get("qualifications") != cur.get("qualifications")):
        upd["verification_status"] = "submitted"  # credential edits need re-verification
        upd["verification_note"] = "Credentials changed — re-verification needed"
    upd["updated_at"] = now_iso()
    await db.doctor_profiles.update_one({"partner_id": p["id"]}, {"$set": upd}, upsert=True)
    if upd.get("verification_status") == "submitted":
        await db.service_partners.update_one({"id": p["id"]}, {"$set": {"is_verified": False}})
    return await get_profile(ctx)


@partner_router.post("/profile/submit")
async def submit_profile(ctx: dict = Depends(get_current_partner)):
    p = await _doc(ctx)
    d = await db.doctor_profiles.find_one({"partner_id": p["id"]}, {"_id": 0}) or {}
    lic = d.get("licence") or {}
    if not (lic.get("reg_no") and lic.get("council") and lic.get("cert_path") and d.get("qualifications")):
        raise HTTPException(400, "Add registration number, medical council, registration certificate and at least one qualification")
    await db.service_partners.update_one({"id": p["id"]}, {"$set": {"is_verified": False}})
    await db.doctor_profiles.update_one({"partner_id": p["id"]}, {"$set": {"verification_status": "submitted"},
                                                                 "$push": {"verification_history": {"status": "submitted", "by": ctx["user"].get("email"), "at": now_iso()}}})
    return {"ok": True, "status": "submitted"}


@partner_router.post("/profile/document")
async def upload_doc(file: UploadFile = File(...), ctx: dict = Depends(get_current_partner)):
    from storage import put_object
    p = await _doc(ctx)
    data = await file.read()
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(413, "File must be under 8 MB")
    if (file.content_type or "") not in ("application/pdf", "image/jpeg", "image/png", "image/webp"):
        raise HTTPException(400, "Upload a PDF or image")
    path = f"rescigo-health/doctor-docs/{p['id']}/{new_id()}-{re.sub(r'[^A-Za-z0-9._-]', '_', file.filename or 'doc')[:60]}"
    from starlette.concurrency import run_in_threadpool
    await run_in_threadpool(put_object, path, data, file.content_type)
    await db.doctor_documents.insert_one({"id": new_id(), "partner_id": p["id"], "path": path, "name": file.filename, "size": len(data), "content_type": file.content_type,
                                          "uploaded_by": ctx["user"].get("email"), "created_at": now_iso()})
    return {"path": path}


@partner_router.get("/profile/document")
async def get_doc(path: str, ctx: dict = Depends(get_current_partner)):
    from storage import get_object
    if not path.startswith((f"rescigo/doctor-docs/{ctx['partner']['id']}/", f"rescigo-health/doctor-docs/{ctx['partner']['id']}/")):
        raise HTTPException(404, "Not found")
    from starlette.concurrency import run_in_threadpool
    data, ct = await run_in_threadpool(get_object, path)
    return Response(data, media_type=ct)


@public_router.get("/doctors/{slug}")
async def public_doctor(slug: str):
    d = await db.doctor_profiles.find_one({"slug": slug, "public": {"$ne": False}}, {"_id": 0, "google_refresh_token_enc": 0, "verification_history": 0})
    p = d and await db.service_partners.find_one({"id": d["partner_id"], "is_active": True}, {"_id": 0})
    if not p or not (await effective_features(p))["doctor_profile"]["on"]:
        raise HTTPException(404, "Profile not found")
    return await doctor_public_data(d, p, slug)


async def doctor_public_data(d: dict, p: dict, slug: str) -> dict:
    vis = d.get("socials_visible") or {}
    rat = await db.health_bookings.aggregate([{"$match": {"partner_id": p["id"], "rating": {"$gt": 0}}}, {"$group": {"_id": None, "a": {"$avg": "$rating"}, "n": {"$sum": 1}}}]).to_list(1)
    done = await db.health_bookings.count_documents({"partner_id": p["id"], "type": "doctor", "status": "completed"})
    lic = d.get("licence") or {}
    return {"partner_id": p["id"], "name": d.get("display_name") or p["name"], "photo_url": d.get("photo_url") or p.get("logo_url"), "gender": d.get("gender"),
            "specialty": d.get("specialty"), "secondary_specialties": d.get("secondary_specialties"), "department": d.get("department"), "designation": d.get("designation"),
            "experience_years": d.get("experience_years"), "languages": d.get("languages"), "bio": d.get("bio"),
            "qualifications": [{"degree": q.get("degree"), "institution": q.get("institution"), "year": q.get("year")} for q in d.get("qualifications") or []],
            "verified": bool(d.get("verification_status") == "verified" or (p.get("is_verified") and not d.get("verification_status"))),
            "council": lic.get("council"), "reg_no": lic.get("reg_no") if d.get("verification_status") == "verified" else None,
            "clinic": {"name": p.get("business_name") or p["name"], "address": p.get("address"), "city": p.get("city")},
            "fees": {"clinic": d.get("fee_clinic"), "video": d.get("fee_teleconsult") or d.get("fee_video"), "home": d.get("fee_home")},
            "modes": {"clinic": bool(d.get("fee_clinic")), "video": bool(d.get("fee_teleconsult") or d.get("fee_video")), "home": bool(d.get("fee_home"))},
            "rating": round(rat[0]["a"], 1) if rat else None, "ratings": rat[0]["n"] if rat else 0, "consultations": done,
            "socials": {k: v for k, v in (d.get("socials") or {}).items() if v and vis.get(k, True)},
            "seo_title": d.get("seo_title"), "seo_description": d.get("seo_description"), "slug": slug}


# ───────────────────────── Super Admin: verification, features, approvals
class VerifyIn(BaseModel):
    status: str
    reason: Optional[str] = Field(None, max_length=500)


@admin_router.get("/doctors")
async def admin_doctors(status: Optional[str] = None, user: dict = SA):
    q = {"tenant_id": user["tenant_id"], "subcategory": "doctor"}
    out = []
    async for p in db.service_partners.find(q, {"_id": 0, "id": 1, "name": 1, "is_verified": 1, "city": 1}).limit(500):
        d = await db.doctor_profiles.find_one({"partner_id": p["id"]}, {"_id": 0, "specialty": 1, "licence": 1, "qualifications": 1, "verification_status": 1,
                                                                        "verification_history": 1, "slug": 1, "experience_years": 1}) or {}
        st = d.get("verification_status") or ("verified" if p.get("is_verified") else "draft")
        if status and st != status:
            continue
        out.append({**p, **d, "verification_status": st})
    return {"doctors": out}


@admin_router.get("/doctors/{pid}/document")
async def admin_doc(pid: str, path: str, user: dict = SA):
    from storage import get_object
    if not path.startswith((f"rescigo/doctor-docs/{pid}/", f"rescigo-health/doctor-docs/{pid}/")) or not await db.service_partners.find_one({"id": pid, "tenant_id": user["tenant_id"]}):
        raise HTTPException(404, "Not found")
    from starlette.concurrency import run_in_threadpool
    data, ct = await run_in_threadpool(get_object, path)
    return Response(data, media_type=ct)


@admin_router.post("/doctors/{pid}/verify")
async def admin_verify(pid: str, body: VerifyIn, user: dict = SA):
    if body.status not in VSTATES:
        raise HTTPException(400, "Unknown status")
    if body.status in ("rejected", "suspended", "info_required") and not (body.reason or "").strip():
        raise HTTPException(400, "Add a reason")
    p = await db.service_partners.find_one({"id": pid, "tenant_id": user["tenant_id"], "subcategory": "doctor"}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Doctor not found")
    d = await db.doctor_profiles.find_one({"partner_id": pid}, {"_id": 0, "verification_status": 1}) or {}
    await db.doctor_profiles.update_one({"partner_id": pid}, {"$set": {"verification_status": body.status, "verification_note": body.reason},
                                                             "$push": {"verification_history": {"status": body.status, "by": user.get("email"), "reason": body.reason, "at": now_iso()}}}, upsert=True)
    await db.service_partners.update_one({"id": pid}, {"$set": {"is_verified": body.status == "verified"}})
    await record_approval(user["tenant_id"], "doctor_verification", p, d.get("verification_status"), body.status, user.get("email"), "approved" if body.status == "verified" else body.status,
                          user.get("email"), body.reason)
    return {"ok": True}


class FlagsIn(BaseModel):
    flags: dict
    reason: Optional[str] = Field(None, max_length=300)


@admin_router.get("/features")
async def admin_features(partner_id: Optional[str] = None, user: dict = SA):
    g = (await care_settings(user["tenant_id"])).get("features") or {}
    out = {"global": {k: {"label": lbl, "on": g.get(k, k not in OFF_BY_DEFAULT)} for k, lbl in FEATURES.items()}}
    if partner_id:
        p = await db.service_partners.find_one({"id": partner_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
        if not p:
            raise HTTPException(404, "Partner not found")
        out["partner"] = await effective_features(p)
    return out


@admin_router.put("/features")
async def admin_set_features(body: FlagsIn, partner_id: Optional[str] = None, user: dict = SA):
    flags = {k: bool(v) for k, v in body.flags.items() if k in FEATURES and v is not None}
    if partner_id:
        p = await db.service_partners.find_one({"id": partner_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
        if not p:
            raise HTTPException(404, "Partner not found")
        before = p.get("feature_flags") or {}
        await db.service_partners.update_one({"id": partner_id}, {"$set": {f"feature_flags.{k}": v for k, v in flags.items()}})
        reset = [k for k, v in body.flags.items() if k in FEATURES and v is None]
        if reset:
            await db.service_partners.update_one({"id": partner_id}, {"$unset": {f"feature_flags.{k}": "" for k in reset}})
        await record_approval(user["tenant_id"], "partner_features", p, before, {**before, **flags}, user.get("email"), "approved", user.get("email"), body.reason)
    else:
        cur = (await care_settings(user["tenant_id"])).get("features") or {}
        await db.health_ops_settings.update_one({"tenant_id": user["tenant_id"]}, {"$set": {"care.features": {**cur, **flags}}}, upsert=True)
        await db.care_approvals.insert_one({"id": new_id(), "tenant_id": user["tenant_id"], "type": "global_features", "partner_id": None, "partner_name": "All partners",
                                            "before": cur, "after": {**cur, **flags}, "status": "approved", "requested_by": user.get("email"), "requested_at": now_iso(),
                                            "decided_by": user.get("email"), "decided_at": now_iso(), "reason": body.reason})
    return await admin_features(partner_id, user)


@admin_router.get("/approvals")
async def admin_approvals(status: Optional[str] = None, user: dict = SA):
    q = {"tenant_id": user["tenant_id"], **({"status": status} if status else {})}
    return {"approvals": await db.care_approvals.find(q, {"_id": 0}).sort("requested_at", -1).limit(200).to_list(200)}


class DecideIn(BaseModel):
    approve: bool
    reason: Optional[str] = Field(None, max_length=300)


@admin_router.post("/approvals/{aid}")
async def admin_decide(aid: str, body: DecideIn, user: dict = SA):
    if not body.approve and not (body.reason or "").strip():
        raise HTTPException(400, "Add a reason for rejecting")
    a = await db.care_approvals.find_one_and_update({"id": aid, "tenant_id": user["tenant_id"], "status": "pending"},
                                                    {"$set": {"status": "approved" if body.approve else "rejected", "decided_by": user.get("email"),
                                                              "decided_at": now_iso(), "reason": body.reason}})
    if not a:
        raise HTTPException(404, "Approval not found or already decided")
    if body.approve and a["type"] == "fast_track_fee":
        await db.doctor_profiles.update_one({"partner_id": a["partner_id"]}, {"$set": {"fast_track_fee": a["after"]}})
    if a["type"] == "custom_domain":
        await db.service_partners.update_one({"id": a["partner_id"]}, {"$set": {"site.domain_status": "live" if body.approve else "rejected"}})
    return {"ok": True}


# ───────────────────────── partner website + custom domain
class SiteIn(BaseModel):
    slug: Optional[str] = Field(None, max_length=60)
    about: Optional[str] = Field(None, max_length=3000)
    brand_color: Optional[str] = Field(None, pattern=r"^#[0-9A-Fa-f]{6}$")
    banner_text: Optional[str] = Field(None, max_length=120)
    socials: dict = {}
    branding: str = Field("co_branded", pattern="^(rescigo|co_branded|white_label)$")
    seo_title: Optional[str] = Field(None, max_length=80)
    seo_description: Optional[str] = Field(None, max_length=200)
    template: int = Field(1, ge=1, le=5)
    hero_image_url: Optional[str] = Field(None, max_length=600, pattern=r"^(https://|/api/).*")
    tagline: Optional[str] = Field(None, max_length=160)
    services: List[str] = Field(default_factory=list, max_length=12)


@partner_router.get("/site")
async def get_site(ctx: dict = Depends(get_current_partner)):
    p = ctx["partner"]
    s = p.get("site") or {}
    if not s.get("slug"):
        base = _slugify(p.get("business_name") or p["name"]) or p["id"][:8]
        slug = base if not await db.service_partners.find_one({"site.slug": base, "id": {"$ne": p["id"]}}) else f"{base}-{p['id'][:4]}"
        await db.service_partners.update_one({"id": p["id"]}, {"$set": {"site.slug": slug}})
        s["slug"] = slug
    return {**s, "kind": p.get("subcategory") or p.get("category"), "name": p.get("business_name") or p["name"],
            "address": p.get("address"), "phone": p.get("phone"), "logo_url": p.get("logo_url"), "features": await effective_features(p)}


@partner_router.put("/site")
async def put_site(body: SiteIn, ctx: dict = Depends(get_current_partner)):
    p = ctx["partner"]
    if (ctx["user"].get("role") or "") == "op_desk":
        raise HTTPException(403, "Not allowed")
    v = body.model_dump()
    v["slug"] = _slugify(v.get("slug") or p["name"])
    if await db.service_partners.find_one({"site.slug": v["slug"], "id": {"$ne": p["id"]}}):
        raise HTTPException(409, "This page link is taken")
    if v["branding"] == "white_label" and not (await effective_features(p))["white_label"]["on"]:
        raise HTTPException(400, "White-label mode isn't enabled for your account")
    await db.service_partners.update_one({"id": p["id"]}, {"$set": {f"site.{k}": x for k, x in v.items()}})
    p = await db.service_partners.find_one({"id": p["id"]}, {"_id": 0})
    return await get_site({**ctx, "partner": p})


class DomainIn(BaseModel):
    domain: str = Field(..., max_length=120)


@partner_router.post("/site/domain")
async def set_domain(body: DomainIn, ctx: dict = Depends(get_current_partner)):
    p = ctx["partner"]
    if not (await effective_features(p))["custom_domain"]["on"]:
        raise HTTPException(400, "Custom domains aren't enabled for your account yet — ask Rescigo to switch them on")
    dom = body.domain.strip().lower().removeprefix("https://").removeprefix("http://").strip("/")
    if not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,}", dom) or dom.endswith("rescigo.in"):
        raise HTTPException(400, "Enter a valid domain like booking.yourclinic.in")
    if await db.service_partners.find_one({"site.domain": dom, "id": {"$ne": p["id"]}}):
        raise HTTPException(409, "This domain is already connected to another partner")
    tok = f"rescigo-verify={secrets.token_hex(12)}"
    await db.service_partners.update_one({"id": p["id"]}, {"$set": {"site.domain": dom, "site.domain_token": tok, "site.domain_status": "pending_dns"}})
    return {"domain": dom, "status": "pending_dns", "txt_name": f"_rescigo.{dom}", "txt_value": tok, "cname_target": "rescigo.in"}


@partner_router.post("/site/domain/verify")
async def verify_domain(ctx: dict = Depends(get_current_partner)):
    import dns.resolver
    p = ctx["partner"]
    s = p.get("site") or {}
    if not s.get("domain"):
        raise HTTPException(400, "Add a domain first")
    try:
        ans = dns.resolver.resolve(f"_rescigo.{s['domain']}", "TXT", lifetime=6)
        found = any(s["domain_token"] in b"".join(r.strings).decode() for r in ans)
    except Exception:  # noqa: BLE001
        found = False
    if not found:
        return {"verified": False, "status": "pending_dns", "message": "We couldn't find the TXT record yet. DNS changes can take up to a few hours."}
    await db.service_partners.update_one({"id": p["id"]}, {"$set": {"site.domain_status": "verified_pending_live", "site.domain_verified_at": now_iso()}})
    await record_approval(p["tenant_id"], "custom_domain", p, None, s["domain"], ctx["user"].get("email"))
    return {"verified": True, "status": "verified_pending_live", "message": "Domain ownership verified. Rescigo will connect it and switch on SSL."}


@public_router.get("/partner-site/{slug}")
async def public_site(slug: str):
    p = await db.service_partners.find_one({"$or": [{"site.slug": slug}, {"site.domain": slug, "site.domain_status": "live"}], "is_active": True}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Page not found")
    s = p.get("site") or {}
    docs = []
    async for d in db.doctor_profiles.find({"partner_id": p["id"], "public": {"$ne": False}}, {"_id": 0, "slug": 1, "display_name": 1, "specialty": 1, "verification_status": 1, "experience_years": 1, "photo_url": 1}):
        docs.append({**d, "name": d.get("display_name") or p["name"], "verified": d.get("verification_status") == "verified"})
    return {"name": p.get("business_name") or p["name"], "kind": p.get("subcategory") or p.get("category"), "address": p.get("address"), "city": p.get("city"),
            "phone": p.get("phone"), "logo_url": p.get("logo_url"), "about": s.get("about"), "brand_color": s.get("brand_color") or "#E11D2A",
            "banner_text": s.get("banner_text"), "socials": s.get("socials") or {}, "branding": s.get("branding") or "co_branded", "doctors": docs,
            "seo_title": s.get("seo_title"), "seo_description": s.get("seo_description"), "slug": s.get("slug"), "partner_id": p["id"],
            "template": s.get("template") or 1, "hero_image_url": s.get("hero_image_url"), "tagline": s.get("tagline"), "services": s.get("services") or []}
