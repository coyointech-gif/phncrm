"""Doctor Rx documents routing (medicine Rx / lab order → patient's choice or a chosen partner), partner Rx inbox,
doctor website builder (theme, sections, publish) and health articles."""
import math
import re
from typing import List, Optional
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from core import db, new_id, now_iso
from service_partners_routes import get_current_partner
from care_routes import doctor_only

from customer_alerts import EVENTS
router = APIRouter(tags=["care"])
EVENTS.update({
    "rx_ready": ("booking", "Prescription sent", "Your doctor sent {ref} to {who}.", True, "View prescription", "They'll contact you with the price or slot."),
})
KIND_SUB = {"pharmacy": ("pharmacy", "medicine_delivery"), "lab": ("lab", "home_diagnosis")}


def _km(a, b):
    if not (a.get("lat") and a.get("lng") and b.get("lat") and b.get("lng")):
        return None
    la1, lo1, la2, lo2 = map(math.radians, (a["lat"], a["lng"], b["lat"], b["lng"]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return round(6371 * 2 * math.asin(math.sqrt(h)), 1)


def _is_doctor(ctx):
    if ctx["partner"].get("subcategory") != "doctor" or (ctx["user"].get("role") or "") == "op_desk":
        raise HTTPException(403, "Only doctors can do this")
    return ctx["partner"]


# ---------------- Rx documents routing ----------------
@router.get("/service-partners/me/care/rx-partners")
async def rx_partners(kind: str, q: str = "", ctx=Depends(doctor_only)):
    p = _is_doctor(ctx)
    if kind not in KIND_SUB:
        raise HTTPException(400, "kind must be pharmacy or lab")
    flt = {"tenant_id": p["tenant_id"], "subcategory": {"$in": list(KIND_SUB[kind])}, "is_active": True, "is_verified": {"$ne": False}}
    if q.strip():
        flt["$or"] = [{"name": {"$regex": re.escape(q.strip()), "$options": "i"}}, {"city": {"$regex": re.escape(q.strip()), "$options": "i"}}]
    rows = []
    async for x in db.service_partners.find(flt, {"_id": 0, "id": 1, "name": 1, "city": 1, "address": 1, "lat": 1, "lng": 1, "phone": 1}).limit(200):
        rows.append({"id": x["id"], "name": x["name"], "city": x.get("city"), "address": x.get("address"), "km": _km(p, x)})
    rows.sort(key=lambda r: (r["km"] is None, r["km"] or 0, r["name"]))
    return {"partners": rows[:50]}


class RouteIn(BaseModel):
    kind: str = Field(pattern="^(pharmacy|lab)$")
    mode: str = Field(pattern="^(patient|partner)$")
    partner_id: Optional[str] = None


@router.post("/service-partners/me/care/rx/{eid}/route")
async def route_rx(eid: str, body: RouteIn, ctx=Depends(doctor_only)):
    from mdb_compliance import partner_alert
    from customer_alerts import notify_customer
    p = _is_doctor(ctx)
    e = await db.e_prescriptions.find_one({"id": eid, "doctor_id": p["id"]}, {"_id": 0})
    if not e:
        raise HTTPException(404, "Prescription not found")
    if body.kind == "pharmacy" and not e.get("medicines"):
        raise HTTPException(400, "This prescription has no medicines")
    if body.kind == "lab" and not e.get("tests"):
        raise HTTPException(400, "This prescription has no lab tests")
    key = f"{body.kind}_route"
    if body.mode == "patient":
        route = {"mode": "patient", "at": now_iso()}
        if body.kind == "pharmacy" and (e.get("pharmacy_route") or {}).get("partner_id"):
            await db.prescriptions.update_one({"erx_id": eid, "reorder_of": None, "status": "submitted", "partner_id": e["pharmacy_route"]["partner_id"]},
                                              {"$set": {"partner_id": None, "partner_name": None, "status": "draft", "updated_at": now_iso()},
                                               "$push": {"history": {"status": "draft", "at": now_iso(), "by": e.get("doctor_name"), "note": "Doctor let the patient choose the pharmacy"}}})
    else:
        t = body.partner_id and await db.service_partners.find_one({"id": body.partner_id, "tenant_id": p["tenant_id"], "subcategory": {"$in": list(KIND_SUB[body.kind])},
                                                                    "is_active": True, "is_verified": {"$ne": False}}, {"_id": 0})
        if not t:
            raise HTTPException(404, f"Choose an active {body.kind}")
        if body.kind == "pharmacy":
            rx = await db.prescriptions.find_one({"erx_id": eid, "reorder_of": None}, {"_id": 0, "id": 1, "status": 1})
            if rx and rx["status"] in ("ordered", "quoted"):
                raise HTTPException(409, "A pharmacy is already handling these medicines")
            if rx:
                await db.prescriptions.update_one({"id": rx["id"]}, {"$set": {"partner_id": t["id"], "partner_name": t["name"], "status": "submitted", "updated_at": now_iso()},
                                                                     "$push": {"history": {"status": "submitted", "at": now_iso(), "by": e.get("doctor_name"), "note": f"Sent by doctor to {t['name']}"}}})
        elif e.get("lab_booking_id") and await db.health_bookings.find_one({"id": e["lab_booking_id"], "status": {"$nin": ["cancelled", "rejected", "no_show"]}}, {"_id": 1}):
            raise HTTPException(409, "These tests are already booked with a lab")
        route = {"mode": "partner", "partner_id": t["id"], "partner_name": t["name"], "at": now_iso()}
        await partner_alert(p["tenant_id"], t["id"], f"rx_sent_{body.kind}",
                            f"{e.get('doctor_name')} sent you {'a medicine prescription' if body.kind == 'pharmacy' else 'a lab test order'} {e['rx_no']} for {e.get('patient_name') or 'a patient'}. "
                            f"Open Patient Prescriptions → Sent to you.", None, dedupe=f"rxsent:{eid}:{body.kind}:{t['id']}")
        if e.get("customer_id"):
            await notify_customer(tenant_id=e["tenant_id"], customer_id=e["customer_id"], event="rx_ready", dedupe_key=f"rxroute:{eid}:{body.kind}",
                                  link=f"/me/care/rx/{eid}", ref_type="prescription", ref_id=eid, ref_no=e["rx_no"], who=t["name"])
    await db.e_prescriptions.update_one({"id": eid}, {"$set": {key: route}})
    return {key: route}


@router.get("/service-partners/me/rx-inbox")
async def rx_inbox(ctx=Depends(get_current_partner)):
    from care4_routes import rx_row
    p = ctx["partner"]
    kind = next((k for k, subs in KIND_SUB.items() if p.get("subcategory") in subs), None)
    if not kind:
        raise HTTPException(403, "Only pharmacy and lab partners have an Rx inbox")
    out = []
    for e in await db.e_prescriptions.find({f"{kind}_route.partner_id": p["id"]}, {"_id": 0}).sort("created_at", -1).to_list(100):
        cust = e.get("customer_id") and await db.customers.find_one({"id": e["customer_id"]}, {"_id": 0, "address": 1, "phone": 1, "mr_no": 1})
        row = await rx_row(p, kind, e, cust)
        if row:
            ph = (cust or {}).get("phone") or ""
            out.append({**row, "mr_no": (cust or {}).get("mr_no"), "phone": ("•" * max(len(ph) - 4, 0) + ph[-4:]) if ph else None})
    return {"kind": kind, "prescriptions": out}


# ---------------- Doctor website builder ----------------
SECTIONS = ["hero", "highlights", "about", "specialities", "qualifications", "clinic", "timings", "articles", "socials"]
PRESETS = {"professional_blue": {"primary": "#0D47A1", "secondary": "#1976D2", "button": "#E53935", "background": "#F8FAFF", "text": "#1F2937", "header": "#0D47A1"},
           "medical_green": {"primary": "#0F766E", "secondary": "#14B8A6", "button": "#0F766E", "background": "#F4FBF9", "text": "#1F2937", "header": "#0F766E"},
           "premium_violet": {"primary": "#5B21B6", "secondary": "#8B5CF6", "button": "#5B21B6", "background": "#FAF7FF", "text": "#1F2937", "header": "#5B21B6"},
           "rescigo_classic": {"primary": "#B91C1C", "secondary": "#0B2B66", "button": "#E11D2A", "background": "#FFFFFF", "text": "#111827", "header": "#0B2B66"}}
HEX = r"^#[0-9A-Fa-f]{6}$"


class Colors(BaseModel):
    primary: str = Field(pattern=HEX)
    secondary: str = Field(pattern=HEX)
    button: str = Field(pattern=HEX)
    background: str = Field(pattern=HEX)
    text: str = Field(pattern=HEX)
    header: str = Field(pattern=HEX)


class SectionIn(BaseModel):
    key: str
    visible: bool = True


class WebsiteIn(BaseModel):
    theme: str = Field(pattern="^(professional_blue|medical_green|premium_violet|rescigo_classic|custom)$")
    colors: Colors
    sections: List[SectionIn] = Field(min_length=1, max_length=len(SECTIONS))
    tagline: Optional[str] = Field(None, max_length=160)
    services: List[str] = Field(default_factory=list, max_length=20)
    published: bool = True
    template: Optional[int] = Field(None, ge=1, le=5)


def _default_site():
    return {"theme": "rescigo_classic", "colors": PRESETS["rescigo_classic"], "sections": [{"key": k, "visible": True} for k in SECTIONS],
            "tagline": "", "services": [], "published": True}


def _norm_sections(secs):
    seen, out = set(), []
    for s in secs:
        k = s["key"] if isinstance(s, dict) else s.key
        if k in SECTIONS and k not in seen:
            seen.add(k)
            out.append({"key": k, "visible": s["visible"] if isinstance(s, dict) else s.visible})
    return out + [{"key": k, "visible": True} for k in SECTIONS if k not in seen]


async def _site(pid):
    d = await db.doctor_profiles.find_one({"partner_id": pid}, {"_id": 0, "website": 1, "public": 1, "slug": 1, "updated_at": 1}) or {}
    w = {**_default_site(), **(d.get("website") or {})}
    w["sections"] = _norm_sections(w["sections"])
    w["published"] = d.get("public", True) is not False
    return w, d


@router.get("/service-partners/me/care/website")
async def get_website(ctx=Depends(doctor_only)):
    p = _is_doctor(ctx)
    w, d = await _site(p["id"])
    return {"website": w, "presets": PRESETS, "slug": d.get("slug"), "updated_at": (d.get("website") or {}).get("updated_at"),
            "verified": bool(p.get("is_verified")), "articles": await db.doctor_articles.count_documents({"partner_id": p["id"], "status": "published"})}


@router.put("/service-partners/me/care/website")
async def put_website(body: WebsiteIn, ctx=Depends(doctor_only)):
    p = _is_doctor(ctx)
    d = await db.doctor_profiles.find_one({"partner_id": p["id"]}, {"_id": 0, "slug": 1})
    if not d or not d.get("slug"):
        raise HTTPException(400, "Save your profile (with a profile link) first")
    w = body.model_dump()
    if body.theme != "custom" and w["colors"] != PRESETS[body.theme]:
        w["theme"] = "custom"
    w["sections"] = _norm_sections(w["sections"])
    w["services"] = [s.strip()[:60] for s in body.services if s.strip()][:20]
    w["updated_at"] = now_iso()
    pub = w.pop("published")
    await db.doctor_profiles.update_one({"partner_id": p["id"]}, {"$set": {"website": w, "public": pub}})
    return await get_website(ctx)


async def site_extras(p: dict, w: dict) -> dict:
    timings = []
    s = await db.doctor_schedules.find_one({"partner_id": p["id"]}, {"_id": 0, "windows": 1}) or {}
    for wd in ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]:
        ws = sorted([x for x in s.get("windows") or [] if x.get("weekday") == wd], key=lambda x: x["start_time"])
        timings.append({"day": wd, "slots": [f"{x['start_time']}–{x['end_time']}" for x in ws]})
    arts = await db.doctor_articles.find({"partner_id": p["id"], "status": "published"}, {"_id": 0, "id": 1, "title": 1, "summary": 1, "body": 1, "published_at": 1, "tags": 1}
                                         ).sort("published_at", -1).to_list(20)
    return {"website": w, "timings": timings, "articles": arts}


@router.get("/public/doctors/{slug}/site")
async def public_site(slug: str):
    d = await db.doctor_profiles.find_one({"slug": slug, "public": {"$ne": False}}, {"_id": 0, "partner_id": 1})
    p = d and await db.service_partners.find_one({"id": d["partner_id"], "is_active": True}, {"_id": 0, "id": 1})
    if not p:
        raise HTTPException(404, "Profile not found")
    w, _ = await _site(p["id"])
    return await site_extras(p, w)


@router.get("/service-partners/me/care/website/preview")
async def preview_site(ctx=Depends(doctor_only)):
    from care3_routes import doctor_public_data
    p = _is_doctor(ctx)
    d = await db.doctor_profiles.find_one({"partner_id": p["id"]}, {"_id": 0, "google_refresh_token_enc": 0, "verification_history": 0})
    if not d or not d.get("slug"):
        raise HTTPException(400, "Save your profile (with a profile link) first")
    w, _ = await _site(p["id"])
    return {**await doctor_public_data(d, p, d["slug"]), **await site_extras(p, w)}


# ---------------- Health articles ----------------
class ArticleIn(BaseModel):
    title: str = Field(min_length=4, max_length=140)
    summary: Optional[str] = Field(None, max_length=300)
    body: str = Field(min_length=20, max_length=20000)
    tags: List[str] = Field(default_factory=list, max_length=8)
    status: str = Field("draft", pattern="^(draft|published)$")


@router.get("/service-partners/me/care/articles")
async def list_articles(ctx=Depends(doctor_only)):
    p = _is_doctor(ctx)
    return {"articles": await db.doctor_articles.find({"partner_id": p["id"], "status": {"$ne": "deleted"}}, {"_id": 0}).sort("updated_at", -1).to_list(200)}


@router.post("/service-partners/me/care/articles")
async def create_article(body: ArticleIn, ctx=Depends(doctor_only)):
    p = _is_doctor(ctx)
    doc = {"id": new_id(), "tenant_id": p["tenant_id"], "partner_id": p["id"], **body.model_dump(), "tags": [t.strip()[:30] for t in body.tags if t.strip()],
           "published_at": now_iso() if body.status == "published" else None, "created_at": now_iso(), "updated_at": now_iso()}
    await db.doctor_articles.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.put("/service-partners/me/care/articles/{aid}")
async def update_article(aid: str, body: ArticleIn, ctx=Depends(doctor_only)):
    p = _is_doctor(ctx)
    cur = await db.doctor_articles.find_one({"id": aid, "partner_id": p["id"], "status": {"$ne": "deleted"}}, {"_id": 0})
    if not cur:
        raise HTTPException(404, "Article not found")
    upd = {**body.model_dump(), "tags": [t.strip()[:30] for t in body.tags if t.strip()], "updated_at": now_iso()}
    if body.status == "published" and not cur.get("published_at"):
        upd["published_at"] = now_iso()
    await db.doctor_articles.update_one({"id": aid}, {"$set": upd})
    return {**cur, **upd}


@router.delete("/service-partners/me/care/articles/{aid}")
async def delete_article(aid: str, ctx=Depends(doctor_only)):
    p = _is_doctor(ctx)
    r = await db.doctor_articles.update_one({"id": aid, "partner_id": p["id"], "status": {"$ne": "deleted"}}, {"$set": {"status": "deleted", "updated_at": now_iso()}})
    if not r.modified_count:
        raise HTTPException(404, "Article not found")
    return {"ok": True}


class PhotoUrlIn(BaseModel):
    photo_url: Optional[str] = Field(None, max_length=600, pattern=r"^(https://|/api/).*")


@router.put("/service-partners/me/care/website/photo")
async def set_photo_url(body: PhotoUrlIn, ctx=Depends(doctor_only)):
    p = _is_doctor(ctx)
    r = await db.doctor_profiles.update_one({"partner_id": p["id"]}, {"$set": {"photo_url": body.photo_url, "updated_at": now_iso()}})
    if not r.matched_count:
        raise HTTPException(400, "Save your profile first")
    return {"photo_url": body.photo_url}


@router.post("/service-partners/me/site-image")
async def upload_site_image(file: UploadFile = File(...), kind: str = "photo", ctx=Depends(get_current_partner)):
    """Doctor photo (kind=photo) or partner hero image (kind=hero) — stored in object storage, served publicly."""
    import asyncio
    from storage import APP_NAME, put_object
    p = ctx["partner"]
    if (ctx["user"].get("role") or "") == "op_desk":
        raise HTTPException(403, "Not allowed")
    data = await file.read()
    ct = file.content_type or ""
    if not ct.startswith("image/") or len(data) > 5 * 1024 * 1024:
        raise HTTPException(400, "Upload a JPG/PNG/WebP image under 5 MB")
    iid = new_id()
    path = f"{APP_NAME}/site-images/{p['id']}/{iid}"
    await asyncio.to_thread(put_object, path, data, ct)
    await db.site_images.insert_one({"id": iid, "partner_id": p["id"], "path": path, "content_type": ct, "at": now_iso()})
    url = f"/api/public/site-image/{iid}"
    if kind == "photo" and p.get("subcategory") == "doctor":
        await db.doctor_profiles.update_one({"partner_id": p["id"]}, {"$set": {"photo_url": url, "updated_at": now_iso()}})
    elif kind == "hero":
        await db.service_partners.update_one({"id": p["id"]}, {"$set": {"site.hero_image_url": url}})
    return {"url": url}


@router.get("/public/site-image/{iid}")
async def site_image(iid: str):
    import asyncio
    from fastapi import Response
    from storage import get_object
    f = await db.site_images.find_one({"id": iid}, {"_id": 0})
    if not f:
        raise HTTPException(404, "Image not found")
    data, ct = await asyncio.to_thread(get_object, f["path"])
    return Response(data, media_type=f.get("content_type") or ct, headers={"Cache-Control": "public, max-age=86400"})


# ---------- direct prescription (any patient) + doctor favourites ----------
class QuickRxIn(BaseModel):
    phone: str = Field(min_length=10, max_length=15)
    name: str = Field(min_length=1, max_length=80)
    age: Optional[int] = Field(None, ge=0, le=120)
    gender: Optional[str] = Field(None, pattern="^(male|female|other)$")


@router.post("/service-partners/me/care/quick-rx")
async def quick_rx(body: QuickRxIn, ctx=Depends(doctor_only)):
    """Opens a prescription for any patient (found or created by phone) without a booked consultation."""
    from care4_routes import create_patient_profile
    from health_booking_routes import _next_booking_no
    from care_routes import _today
    p = _is_doctor(ctx)
    d10 = re.sub(r"\D", "", body.phone)[-10:]
    if len(d10) != 10:
        raise HTTPException(400, "Enter a valid 10-digit mobile number")
    cust = await db.customers.find_one({"tenant_id": p["tenant_id"], "phone": {"$regex": f"{d10}$"}}, {"_id": 0, "id": 1, "name": 1}) \
        or await create_patient_profile(p, d10, body.name)
    now = now_iso()
    b = {"id": new_id(), "no": await _next_booking_no(p["tenant_id"], "DOC"), "tenant_id": p["tenant_id"], "partner_id": p["id"], "partner_name": p["name"],
         "customer_id": cust["id"], "customer_phone": d10, "type": "doctor", "status": "confirmed", "amount": 0.0, "currency": "INR", "payment_status": "exempt",
         "details": {"mode": "clinic", "slot_date": _today(), "patient_name": body.name.strip(), "patient_age": body.age, "patient_gender": body.gender,
                     "direct_rx": True, "op_status": "in_consult", "consult_started_at": now, "payment_method": "none"},
         "timeline": [{"status": "confirmed", "at": now, "note": "Direct prescription"}], "created_at": now, "updated_at": now}
    await db.health_bookings.insert_one(dict(b))
    return {"booking_id": b["id"], "no": b["no"], "customer_id": cust["id"]}


class FavIn(BaseModel):
    kind: str = Field(pattern="^(medicine|test)$")
    name: str = Field(min_length=1, max_length=160)
    data: dict = Field(default_factory=dict)


@router.get("/service-partners/me/care/rx-favs")
async def rx_favs(ctx=Depends(doctor_only)):
    p = _is_doctor(ctx)
    pins = await db.doctor_rx_favs.find({"partner_id": p["id"]}, {"_id": 0}).sort("name", 1).to_list(200)
    meds, tests = {}, {}
    async for e in db.e_prescriptions.find({"doctor_id": p["id"]}, {"_id": 0, "medicines": 1, "tests": 1}).sort("created_at", -1).limit(200):
        for m in e.get("medicines") or []:
            k = (m.get("name") or "").strip()
            if k:
                meds.setdefault(k, {"count": 0, "data": m})["count"] += 1
        for t in e.get("tests") or []:
            k = (t if isinstance(t, str) else t.get("name") or "").strip()
            if k:
                tests[k] = tests.get(k, 0) + 1
    top = lambda d, f: sorted(d.items(), key=lambda x: -f(x[1]))[:10]  # noqa: E731
    return {"pinned": pins,
            "frequent": {"medicine": [{"name": k, "count": v["count"], "data": {x: v["data"].get(x) for x in ("name", "strength", "generic", "medicine_id", "route", "dose", "food", "days", "qty", "category")}} for k, v in top(meds, lambda v: v["count"])],
                         "test": [{"name": k, "count": v} for k, v in top(tests, lambda v: v)]}}


@router.post("/service-partners/me/care/rx-favs")
async def pin_fav(body: FavIn, ctx=Depends(doctor_only)):
    p = _is_doctor(ctx)
    keep = {x: body.data.get(x) for x in ("name", "strength", "generic", "medicine_id", "route", "dose", "food", "days", "qty", "category") if x in body.data}
    await db.doctor_rx_favs.update_one({"partner_id": p["id"], "kind": body.kind, "name": body.name.strip()},
                                       {"$set": {"data": keep, "updated_at": now_iso()}, "$setOnInsert": {"id": new_id(), "partner_id": p["id"], "kind": body.kind, "name": body.name.strip()}}, upsert=True)
    return await rx_favs(ctx)


@router.delete("/service-partners/me/care/rx-favs/{fid}")
async def unpin_fav(fid: str, ctx=Depends(doctor_only)):
    p = _is_doctor(ctx)
    await db.doctor_rx_favs.delete_one({"id": fid, "partner_id": p["id"]})
    return await rx_favs(ctx)


@router.get("/service-partners/me/care/test-suggest")
async def test_suggest(q: str = "", ctx=Depends(doctor_only)):
    p = _is_doctor(ctx)
    q = q.strip()
    if len(q) < 2:
        return []
    rx = {"$regex": re.escape(q), "$options": "i"}
    names = []
    async for t in db.lab_tests.find({"tenant_id": p["tenant_id"], "name": rx}, {"_id": 0, "name": 1}).limit(15):
        names.append(t["name"])
    async for t in db.services_catalogue.find({"name": rx, "category": {"$in": ["lab", "lab_test", "diagnostics"]}}, {"_id": 0, "name": 1}).limit(15):
        names.append(t["name"])
    async for e in db.e_prescriptions.find({"doctor_id": p["id"], "tests": rx}, {"_id": 0, "tests": 1}).limit(30):
        names += [t for t in e.get("tests") or [] if isinstance(t, str) and q.lower() in t.lower()]
    seen, out = set(), []
    for n in names:
        if n.lower() not in seen:
            seen.add(n.lower())
            out.append(n)
    return out[:12]
