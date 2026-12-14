"""Stakeholder registry, documents, compliance workflow, expiry automation and partner checklist."""
import asyncio
import logging
import re
from datetime import date, datetime, timezone
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from core import db, new_id, now_iso, require_roles
from service_partners_routes import get_current_partner
from storage import put_object, get_object
import mdb_seed as S

router = APIRouter(tags=["master-db"])
log = logging.getLogger("mdb")
READ = Depends(require_roles("superadmin", "admin", "manager", "compliance_officer"))
COMPLIANCE = Depends(require_roles("superadmin", "compliance_officer"))
PRIVILEGED = {"superadmin", "compliance_officer"}
SENSITIVE_KEYS = ("legal_name", "pan", "gstin", "bank", "licences")
PROFILE_FIELDS = ["stakeholder_category", "legal_name", "brand_name", "contact_person", "mobile", "email", "pan", "gst_applicable", "gstin", "state_id", "district_id",
                  "lsgd_id", "ward_id", "address", "gps", "website", "socials", "bank", "speciality_ids", "subspeciality_ids", "department_ids", "qualification_ids", "licences"]


def _mask(v: Optional[str]) -> Optional[str]:
    v = v or ""
    return ("•" * max(len(v) - 4, 0) + v[-4:]) if v else None


def present(sh: dict, role: Optional[str]) -> dict:
    sh = {k: v for k, v in sh.items() if k != "_id"}
    if role not in PRIVILEGED:
        sh["pan"] = _mask(sh.get("pan"))
        if sh.get("bank"):
            sh["bank"] = {**sh["bank"], "account_no": _mask(sh["bank"].get("account_no"))}
        sh["sensitive_masked"] = True
    return sh


async def partner_alert(tid, partner_id, kind, text, ref_id=None, dedupe=None):
    if not partner_id:
        return
    if dedupe and await db.mdb_partner_alerts.find_one({"partner_id": partner_id, "dedupe": dedupe}, {"_id": 1}):
        return
    await db.mdb_partner_alerts.insert_one({"id": new_id(), "tenant_id": tid, "partner_id": partner_id, "kind": kind, "text": text, "ref_id": ref_id,
                                            "dedupe": dedupe, "read": False, "created_at": now_iso()})


async def required_doc_types(tid, sh) -> List[dict]:
    types = await db.mdb_doc_types.find({"tenant_id": tid, "status": "active", "stakeholder_categories": sh.get("stakeholder_category")}, {"_id": 0}).to_list(200)
    return [t for t in types if t.get("required") or (t["code"] == "DOC-GST" and sh.get("gst_applicable"))]


async def current_docs(tid, sid) -> List[dict]:
    return await db.mdb_stakeholder_docs.find({"tenant_id": tid, "stakeholder_id": sid, "superseded": {"$ne": True}}, {"_id": 0}).sort("created_at", -1).to_list(200)


def _missing_fields(sh) -> List[str]:
    need = [("legal_name", "Legal name"), ("contact_person", "Contact person"), ("mobile", "Mobile"), ("email", "Email"), ("pan", "PAN"), ("address", "Address"), ("district_id", "District (location)")]
    out = [label for k, label in need if not sh.get(k)]
    b = sh.get("bank") or {}
    if not (b.get("account_no") and b.get("ifsc")):
        out.append("Bank account and IFSC")
    if sh.get("gst_applicable") and not sh.get("gstin"):
        out.append("GSTIN")
    if sh.get("stakeholder_category") == "medical_professional":
        out += [label for k, label in [("qualification_ids", "Qualifications from master"), ("speciality_ids", "Specialities from master"), ("licences", "Council registration")] if not sh.get(k)]
    if sh.get("stakeholder_category") == "healthcare_establishment" and not sh.get("department_ids"):
        out.append("Departments from master")
    return out


async def checklist(tid, sh) -> dict:
    docs = await current_docs(tid, sh["id"])
    by_type = {d["doc_type_id"]: d for d in docs}
    items = [{"key": f"field:{m}", "label": m, "done": False, "kind": "field"} for m in _missing_fields(sh)]
    for t in await required_doc_types(tid, sh):
        d = by_type.get(t["id"])
        items.append({"key": f"doc:{t['code']}", "label": t["name"], "kind": "document", "doc_type_id": t["id"], "done": bool(d and d["status"] in ("verified", "under_review")),
                      "status": d["status"] if d else "missing"})
    if sh.get("partner_id"):
        if sh.get("stakeholder_category") == "medicine_business":
            n = await db.mdb_pharmacy_stock.count_documents({"partner_id": sh["partner_id"]}, limit=1)
            items.append({"key": "stock", "label": "Add stock from the medicine master", "kind": "master", "done": bool(n), "optional": True})
        if sh.get("stakeholder_category") == "equipment_business":
            n = await db.mdb_partner_equipment.count_documents({"partner_id": sh["partner_id"]}, limit=1)
            items.append({"key": "equipment", "label": "Add equipment units from the master", "kind": "master", "done": bool(n), "optional": True})
    blocking = [i for i in items if not i["done"] and not i.get("optional")]
    return {"items": items, "complete": not blocking, "done": sum(i["done"] for i in items), "total": len(items), "status": sh.get("compliance_status") or "incomplete"}


async def _check_refs(tid, data):
    for k, cat in (("speciality_ids", "specialities"), ("subspeciality_ids", "subspecialities"), ("department_ids", "departments"), ("qualification_ids", "qualifications")):
        ids = data.get(k) or []
        if ids and await db[f"mdb_{cat}"].count_documents({"tenant_id": tid, "id": {"$in": ids}, "status": "active"}) != len(set(ids)):
            raise HTTPException(400, f"Pick {cat} from the active master list")
    for lic in data.get("licences") or []:
        if not await db.mdb_licence_types.find_one({"tenant_id": tid, "id": lic.get("licence_type_id"), "status": "active"}, {"_id": 1}):
            raise HTTPException(400, "Pick the licence type from the master")
    for k in ("state_id", "district_id", "lsgd_id", "ward_id"):
        if data.get(k) and not await db.locations.find_one({"tenant_id": tid, "id": data[k]}, {"_id": 1}):
            raise HTTPException(400, "Location must come from the location hierarchy")


class RegistryIn(BaseModel):
    stakeholder_category: Optional[str] = None
    legal_name: Optional[str] = None
    brand_name: Optional[str] = None
    contact_person: Optional[str] = None
    mobile: Optional[str] = None
    email: Optional[str] = None
    pan: Optional[str] = None
    gst_applicable: Optional[bool] = None
    gstin: Optional[str] = None
    state_id: Optional[str] = None
    district_id: Optional[str] = None
    lsgd_id: Optional[str] = None
    ward_id: Optional[str] = None
    address: Optional[str] = None
    gps: Optional[dict] = None
    website: Optional[str] = None
    socials: Optional[dict] = None
    bank: Optional[dict] = None
    speciality_ids: Optional[List[str]] = None
    subspeciality_ids: Optional[List[str]] = None
    department_ids: Optional[List[str]] = None
    qualification_ids: Optional[List[str]] = None
    licences: Optional[List[dict]] = None
    mobile_verified: Optional[bool] = None
    email_verified: Optional[bool] = None


def _validate(data: dict):
    if data.get("stakeholder_category") and data["stakeholder_category"] not in S.STAKEHOLDER_CATEGORIES:
        raise HTTPException(400, "Unknown stakeholder category")
    if data.get("pan"):
        data["pan"] = data["pan"].strip().upper()
        if not re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", data["pan"]):
            raise HTTPException(400, "PAN must look like ABCDE1234F")
    if data.get("gstin"):
        data["gstin"] = data["gstin"].strip().upper()
        if not re.fullmatch(r"[0-9]{2}[A-Z0-9]{10}[0-9A-Z]{3}", data["gstin"]):
            raise HTTPException(400, "GSTIN must be 15 characters")
    if data.get("gst_applicable") is False:
        data["gstin"] = None
    if data.get("bank"):
        b = {k: (str(v).strip() if v is not None else None) for k, v in data["bank"].items() if k in ("holder", "account_no", "ifsc", "bank_name")}
        if b.get("ifsc") and not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", b["ifsc"].upper()):
            raise HTTPException(400, "IFSC must look like SBIN0001234")
        data["bank"] = b
    if data.get("gps"):
        data["gps"] = {"lat": float(data["gps"].get("lat")), "lng": float(data["gps"].get("lng"))}
    for lic in data.get("licences") or []:
        for k in ("valid_to", "valid_from"):
            if lic.get(k):
                date.fromisoformat(lic[k])
    return data


async def save_registry(tid, sh, data, by, privileged=False):
    data = {k: v for k, v in data.items() if v is not None and (privileged or k not in ("mobile_verified", "email_verified"))}
    if str(data.get("pan") or "").startswith("•"):
        data.pop("pan")
    if str((data.get("bank") or {}).get("account_no") or "").startswith("•"):
        data["bank"] = {**data["bank"], "account_no": (sh.get("bank") or {}).get("account_no")}
    data = _validate(data)
    await _check_refs(tid, data)
    changes = {k: v for k, v in data.items() if sh.get(k) != v}
    if not changes:
        return sh
    upd = {**changes, "updated_at": now_iso(), "updated_by": by}
    if not privileged and sh.get("compliance_status") == "verified" and any(k in changes for k in SENSITIVE_KEYS):
        upd["compliance_status"] = "under_review"
    await db.mdb_stakeholders.update_one({"id": sh["id"]}, {"$set": upd})
    await db.mdb_history.insert_one({"id": new_id(), "tenant_id": tid, "catalog": "stakeholders", "record_id": sh["id"], "action": "update", "by": by, "at": now_iso(),
                                     "before": {k: ("[restricted]" if k in ("pan", "bank") else sh.get(k)) for k in changes},
                                     "after": {k: ("[restricted]" if k in ("pan", "bank") else v) for k, v in changes.items()}})
    return await db.mdb_stakeholders.find_one({"id": sh["id"]}, {"_id": 0})


def new_stakeholder(tid, **kw):
    return {"id": new_id(), "tenant_id": tid, "partner_id": None, "compliance_status": "incomplete", "mobile_verified": False, "email_verified": False,
            "speciality_ids": [], "subspeciality_ids": [], "department_ids": [], "qualification_ids": [], "licences": [], "gst_applicable": False,
            "created_at": now_iso(), "updated_at": now_iso(), **kw}


async def link_partners(tid: str) -> dict:
    n = 0
    for p in await db.service_partners.find({"tenant_id": tid}, {"_id": 0}).to_list(5000):
        if await db.mdb_stakeholders.find_one({"partner_id": p["id"]}, {"_id": 1}):
            continue
        sh = new_stakeholder(tid, partner_id=p["id"], source="existing_partner", stakeholder_category=S.SUBCATEGORY_TO_STAKEHOLDER.get(p.get("subcategory"), "other_service"),
                             legal_name=p.get("business_name") or p.get("name"), brand_name=p.get("business_name"), contact_person=p.get("name"), mobile=p.get("phone"),
                             email=p.get("email"), email_verified=bool(p.get("email")), address=p.get("address"), gstin=p.get("gst_no"), gst_applicable=bool(p.get("gst_no")),
                             gps={"lat": p["lat"], "lng": p["lng"]} if p.get("lat") and p.get("lng") else None)
        if p.get("subcategory") == "doctor":
            dp = await db.doctor_profiles.find_one({"partner_id": p["id"]}, {"_id": 0}) or {}
            names = [x for x in [dp.get("specialty"), *(dp.get("secondary_specialties") or [])] if x]
            for nm in names:
                s = await db.mdb_specialities.find_one({"tenant_id": tid, "name": {"$regex": f"^{re.escape(nm)}$", "$options": "i"}}, {"_id": 0, "id": 1, "department_ids": 1})
                if s:
                    sh["speciality_ids"].append(s["id"])
                    sh["department_ids"] += [d for d in s.get("department_ids", []) if d not in sh["department_ids"]]
            for q in dp.get("qualifications") or []:
                code = re.sub(r"[^A-Z]", "", str(q.get("degree") or "").upper())
                qq = await db.mdb_qualifications.find_one({"tenant_id": tid, "$or": [{"code": code}, {"name": {"$regex": f"^{re.escape(str(q.get('degree') or ''))}$", "$options": "i"}}]}, {"id": 1})
                if qq and qq["id"] not in sh["qualification_ids"]:
                    sh["qualification_ids"].append(qq["id"])
            if dp.get("registration_no"):
                lt = await db.mdb_licence_types.find_one({"tenant_id": tid, "code": "LIC-SMC"}, {"id": 1})
                if lt:
                    sh["licences"].append({"licence_type_id": lt["id"], "number": dp["registration_no"], "authority": (dp.get("licence") or {}).get("council")})
        await db.mdb_stakeholders.insert_one(sh)
        n += 1
    return {"linked": n}


async def stakeholder_for(ctx) -> dict:
    p = ctx["partner"]
    sh = await db.mdb_stakeholders.find_one({"partner_id": p["id"]}, {"_id": 0})
    if not sh:
        await link_partners(p["tenant_id"])
        sh = await db.mdb_stakeholders.find_one({"partner_id": p["id"]}, {"_id": 0})
    return sh


async def store_doc(tid, sh, doc_type_id, file: UploadFile, meta: dict, by: str):
    dt = await db.mdb_doc_types.find_one({"tenant_id": tid, "id": doc_type_id, "status": "active"}, {"_id": 0})
    if not dt:
        raise HTTPException(400, "Unknown document type")
    if dt.get("has_expiry") and not meta.get("expiry_date"):
        raise HTTPException(400, f"{dt['name']} needs an expiry date")
    for k in ("issue_date", "expiry_date"):
        if meta.get(k):
            try:
                date.fromisoformat(meta[k])
            except ValueError:
                raise HTTPException(400, "Dates must be YYYY-MM-DD")
    if meta.get("issue_date") and meta.get("expiry_date") and meta["expiry_date"] <= meta["issue_date"]:
        raise HTTPException(400, "Expiry date must be after the issue date")
    if meta.get("expiry_date") and meta["expiry_date"] < date.today().isoformat():
        raise HTTPException(400, "This document has already expired. Upload the renewed one.")
    data = await file.read()
    if not data:
        raise HTTPException(400, "Empty file")
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "File must be under 10 MB")
    if (file.content_type or "") not in ("application/pdf", "image/jpeg", "image/png", "image/webp"):
        raise HTTPException(400, "Upload a PDF, JPG, PNG or WEBP file")
    ext = (file.filename or "doc").rsplit(".", 1)[-1][:5].lower()
    path = f"rescigo-health/stakeholder-docs/{sh['id']}/{new_id()}.{ext}"
    await run_in_threadpool(put_object, path, data, file.content_type)
    prev = await db.mdb_stakeholder_docs.find_one({"stakeholder_id": sh["id"], "doc_type_id": doc_type_id, "superseded": {"$ne": True}}, {"_id": 0, "id": 1, "version": 1})
    if prev:
        await db.mdb_stakeholder_docs.update_one({"id": prev["id"]}, {"$set": {"superseded": True, "superseded_at": now_iso()}})
    reminder = None
    if meta.get("expiry_date"):
        reminder = (date.fromisoformat(meta["expiry_date"]).toordinal() - 30)
        reminder = date.fromordinal(reminder).isoformat()
    doc = {"id": new_id(), "tenant_id": tid, "stakeholder_id": sh["id"], "partner_id": sh.get("partner_id"), "doc_type_id": doc_type_id, "doc_type_code": dt["code"],
           "doc_type_name": dt["name"], "category": sh.get("stakeholder_category"), "sensitive": bool(dt.get("sensitive")), "issuing_authority": meta.get("issuing_authority") or dt.get("issuing_authority"),
           "licence_no": meta.get("licence_no"), "issue_date": meta.get("issue_date"), "expiry_date": meta.get("expiry_date"), "reminder_date": reminder, "path": path,
           "filename": file.filename, "content_type": file.content_type, "size": len(data), "version": (prev or {}).get("version", 0) + 1, "status": "under_review",
           "verified_by": None, "verified_at": None, "rejection_reason": None, "uploaded_by": by, "created_at": now_iso()}
    await db.mdb_stakeholder_docs.insert_one(doc)
    doc.pop("_id", None)
    doc.pop("path")
    if sh.get("compliance_status") in ("verified", "expired"):
        await db.mdb_stakeholders.update_one({"id": sh["id"]}, {"$set": {"compliance_status": "under_review"}})
    return doc


def _doc_out(d):
    return {k: v for k, v in d.items() if k not in ("_id", "path")}


# ---------------- Partner routes ----------------
@router.get("/service-partners/me/mdb/registry")
async def my_registry(ctx=Depends(get_current_partner)):
    sh = await stakeholder_for(ctx)
    return {"stakeholder": present(sh, None), "checklist": await checklist(sh["tenant_id"], sh), "categories": S.STAKEHOLDER_CATEGORIES,
            "documents": [_doc_out(d) for d in await current_docs(sh["tenant_id"], sh["id"])],
            "doc_types": await db.mdb_doc_types.find({"tenant_id": sh["tenant_id"], "status": "active", "stakeholder_categories": sh.get("stakeholder_category")}, {"_id": 0}).to_list(100)}


@router.put("/service-partners/me/mdb/registry")
async def put_my_registry(body: RegistryIn, ctx=Depends(get_current_partner)):
    if (ctx["user"].get("role") or "") == "op_desk":
        raise HTTPException(403, "Reception staff cannot change the business registry")
    sh = await stakeholder_for(ctx)
    data = body.model_dump(exclude={"mobile_verified", "email_verified"})
    sh = await save_registry(sh["tenant_id"], sh, data, ctx["user"].get("email"))
    return {"stakeholder": present(sh, None), "checklist": await checklist(sh["tenant_id"], sh)}


@router.post("/service-partners/me/mdb/documents")
async def upload_my_doc(doc_type_id: str = Form(...), licence_no: Optional[str] = Form(None), issuing_authority: Optional[str] = Form(None),
                        issue_date: Optional[str] = Form(None), expiry_date: Optional[str] = Form(None), file: UploadFile = File(...), ctx=Depends(get_current_partner)):
    if (ctx["user"].get("role") or "") == "op_desk":
        raise HTTPException(403, "Reception staff cannot upload compliance documents")
    sh = await stakeholder_for(ctx)
    return await store_doc(sh["tenant_id"], sh, doc_type_id, file, {"licence_no": licence_no, "issuing_authority": issuing_authority, "issue_date": issue_date or None,
                                                                    "expiry_date": expiry_date or None}, ctx["user"].get("email"))


@router.get("/service-partners/me/mdb/documents/{did}/file")
async def my_doc_file(did: str, ctx=Depends(get_current_partner)):
    d = await db.mdb_stakeholder_docs.find_one({"id": did, "partner_id": ctx["partner"]["id"]}, {"_id": 0})
    if not d or (ctx["user"].get("role") or "") == "op_desk":
        raise HTTPException(404, "Document not found")
    data, ct = await run_in_threadpool(get_object, d["path"])
    return Response(data, media_type=d.get("content_type") or ct)


@router.post("/service-partners/me/mdb/submit")
async def submit_my_registry(ctx=Depends(get_current_partner)):
    sh = await stakeholder_for(ctx)
    ck = await checklist(sh["tenant_id"], sh)
    if not ck["complete"]:
        raise HTTPException(400, "Complete these first: " + ", ".join(i["label"] for i in ck["items"] if not i["done"] and not i.get("optional")))
    if sh.get("compliance_status") in ("under_review", "verified"):
        raise HTTPException(409, "Already submitted")
    await db.mdb_stakeholders.update_one({"id": sh["id"]}, {"$set": {"compliance_status": "under_review", "submitted_at": now_iso()}})
    return {"ok": True, "status": "under_review"}


@router.get("/service-partners/me/mdb/alerts")
async def my_alerts(ctx=Depends(get_current_partner)):
    return await db.mdb_partner_alerts.find({"partner_id": ctx["partner"]["id"]}, {"_id": 0}).sort("created_at", -1).to_list(50)


@router.post("/service-partners/me/mdb/alerts/read")
async def read_alerts(ctx=Depends(get_current_partner)):
    await db.mdb_partner_alerts.update_many({"partner_id": ctx["partner"]["id"], "read": False}, {"$set": {"read": True}})
    return {"ok": True}


# ---------------- Admin / compliance routes ----------------
@router.get("/mdb/stakeholders")
async def list_stakeholders(status: Optional[str] = None, category: Optional[str] = None, q: Optional[str] = None, user=READ):
    flt = {"tenant_id": user["tenant_id"]}
    if status:
        flt["compliance_status"] = status
    if category:
        flt["stakeholder_category"] = category
    if q:
        rx = {"$regex": re.escape(q), "$options": "i"}
        flt["$or"] = [{"legal_name": rx}, {"brand_name": rx}, {"mobile": rx}, {"email": rx}]
    rows = await db.mdb_stakeholders.find(flt, {"_id": 0}).sort("updated_at", -1).to_list(1000)
    return [present(r, user.get("role")) for r in rows]


@router.post("/mdb/stakeholders")
async def create_stakeholder(body: RegistryIn, user=Depends(require_roles("superadmin"))):
    data = _validate(body.model_dump(exclude_none=True))
    if not data.get("legal_name") or not data.get("stakeholder_category"):
        raise HTTPException(400, "Legal name and category are required")
    await _check_refs(user["tenant_id"], data)
    sh = new_stakeholder(user["tenant_id"], source="manual", **data)
    await db.mdb_stakeholders.insert_one(sh)
    return present(sh, user.get("role"))


@router.get("/mdb/stakeholders/{sid}")
async def get_stakeholder(sid: str, user=READ):
    sh = await db.mdb_stakeholders.find_one({"id": sid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not sh:
        raise HTTPException(404, "Stakeholder not found")
    docs = await db.mdb_stakeholder_docs.find({"tenant_id": user["tenant_id"], "stakeholder_id": sid}, {"_id": 0, "path": 0}).sort("created_at", -1).to_list(200)
    hist = await db.mdb_history.find({"tenant_id": user["tenant_id"], "catalog": "stakeholders", "record_id": sid}, {"_id": 0}).sort("at", -1).to_list(100)
    return {"stakeholder": present(sh, user.get("role")), "documents": docs, "checklist": await checklist(user["tenant_id"], sh), "history": hist,
            "can_decide": user.get("role") in PRIVILEGED}


@router.put("/mdb/stakeholders/{sid}")
async def edit_stakeholder(sid: str, body: RegistryIn, user=COMPLIANCE):
    sh = await db.mdb_stakeholders.find_one({"id": sid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not sh:
        raise HTTPException(404, "Stakeholder not found")
    data = body.model_dump()
    if user.get("role") != "superadmin":
        data = {k: v for k, v in data.items() if k in ("mobile_verified", "email_verified")}
    sh = await save_registry(user["tenant_id"], sh, data, user.get("email"), privileged=True)
    return present(sh, user.get("role"))


@router.post("/mdb/stakeholders/{sid}/documents")
async def admin_upload_doc(sid: str, doc_type_id: str = Form(...), licence_no: Optional[str] = Form(None), issuing_authority: Optional[str] = Form(None),
                           issue_date: Optional[str] = Form(None), expiry_date: Optional[str] = Form(None), file: UploadFile = File(...), user=COMPLIANCE):
    sh = await db.mdb_stakeholders.find_one({"id": sid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not sh:
        raise HTTPException(404, "Stakeholder not found")
    return await store_doc(user["tenant_id"], sh, doc_type_id, file, {"licence_no": licence_no, "issuing_authority": issuing_authority, "issue_date": issue_date or None,
                                                                      "expiry_date": expiry_date or None}, user.get("email"))


class DecisionIn(BaseModel):
    decision: str
    note: Optional[str] = None
    source_checked: Optional[str] = None


STATUS_TEXT = {"verified": "verified", "rejected": "rejected", "more_info": "needs more documents"}


@router.post("/mdb/stakeholders/{sid}/decide")
async def decide_stakeholder(sid: str, body: DecisionIn, user=COMPLIANCE):
    if body.decision not in STATUS_TEXT:
        raise HTTPException(400, "Decision must be verified, rejected or more_info")
    if body.decision != "verified" and not (body.note or "").strip():
        raise HTTPException(400, "Add a note for the partner")
    sh = await db.mdb_stakeholders.find_one({"id": sid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not sh:
        raise HTTPException(404, "Stakeholder not found")
    if body.decision == "verified":
        ck = await checklist(user["tenant_id"], sh)
        docs = await current_docs(user["tenant_id"], sid)
        req = {t["id"] for t in await required_doc_types(user["tenant_id"], sh)}
        unverified = [d["doc_type_name"] for d in docs if d["doc_type_id"] in req and d["status"] != "verified"]
        if not ck["complete"] or unverified:
            raise HTTPException(400, "Verify every required document first" + (": " + ", ".join(unverified) if unverified else ""))
    await db.mdb_stakeholders.update_one({"id": sid}, {"$set": {"compliance_status": body.decision, "decided_by": user.get("email"), "decided_at": now_iso(), "decision_note": body.note,
                                                                 "source_checked": body.source_checked}})
    await db.mdb_history.insert_one({"id": new_id(), "tenant_id": user["tenant_id"], "catalog": "stakeholders", "record_id": sid, "action": f"decision:{body.decision}", "by": user.get("email"),
                                     "at": now_iso(), "before": {"compliance_status": sh.get("compliance_status")}, "after": {"compliance_status": body.decision}, "note": body.note})
    await partner_alert(user["tenant_id"], sh.get("partner_id"), "compliance", f"Your registration was {STATUS_TEXT[body.decision]}" + (f": {body.note}" if body.note else ""), sid)
    return {"ok": True}


class DocDecisionIn(BaseModel):
    status: str
    reason: Optional[str] = None
    source_checked: Optional[str] = None


@router.post("/mdb/docs/{did}/decide")
async def decide_doc(did: str, body: DocDecisionIn, user=COMPLIANCE):
    if body.status not in ("verified", "rejected"):
        raise HTTPException(400, "Status must be verified or rejected")
    if body.status == "rejected" and not (body.reason or "").strip():
        raise HTTPException(400, "Give a rejection reason")
    if body.status == "verified" and not (body.source_checked or "").strip():
        raise HTTPException(400, "Record where you checked this document")
    d = await db.mdb_stakeholder_docs.find_one({"id": did, "tenant_id": user["tenant_id"], "superseded": {"$ne": True}}, {"_id": 0})
    if not d:
        raise HTTPException(404, "Document not found")
    if body.status == "verified" and d.get("expiry_date") and d["expiry_date"] < date.today().isoformat():
        raise HTTPException(400, "This document has expired")
    await db.mdb_stakeholder_docs.update_one({"id": did}, {"$set": {"status": body.status, "verified_by": user.get("email"), "verified_at": now_iso(),
                                                                     "rejection_reason": body.reason if body.status == "rejected" else None, "source_checked": body.source_checked}})
    await partner_alert(user["tenant_id"], d.get("partner_id"), "document", f"{d['doc_type_name']} was {body.status}" + (f": {body.reason}" if body.reason else ""), did)
    return {"ok": True}


@router.get("/mdb/docs/{did}/file")
async def doc_file(did: str, user=READ):
    d = await db.mdb_stakeholder_docs.find_one({"id": did, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not d:
        raise HTTPException(404, "Document not found")
    if d.get("sensitive") and user.get("role") not in PRIVILEGED:
        raise HTTPException(403, "Only Super Admin and Compliance Officers can open this document")
    await db.audit_logs.insert_one({"id": new_id(), "tenant_id": user["tenant_id"], "user_id": user["id"], "action": "mdb.doc.view", "target": did, "meta": {}, "ip": "", "timestamp": now_iso()})
    data, ct = await run_in_threadpool(get_object, d["path"])
    return Response(data, media_type=d.get("content_type") or ct)


@router.get("/mdb/compliance/queue")
async def compliance_queue(user=READ):
    tid = user["tenant_id"]
    soon = date.fromordinal(date.today().toordinal() + 60).isoformat()
    return {"stakeholders": [present(s, user.get("role")) for s in await db.mdb_stakeholders.find({"tenant_id": tid, "compliance_status": "under_review"}, {"_id": 0}).sort("submitted_at", 1).to_list(500)],
            "documents": await db.mdb_stakeholder_docs.find({"tenant_id": tid, "status": "under_review", "superseded": {"$ne": True}}, {"_id": 0, "path": 0}).sort("created_at", 1).to_list(500),
            "expiring": await db.mdb_stakeholder_docs.find({"tenant_id": tid, "superseded": {"$ne": True}, "expiry_date": {"$ne": None, "$lte": soon}}, {"_id": 0, "path": 0}).sort("expiry_date", 1).to_list(500)}


@router.post("/mdb/link-partners")
async def link_route(user=Depends(require_roles("superadmin"))):
    return await link_partners(user["tenant_id"])


# ---------------- Expiry automation ----------------
async def expiry_sweep():
    from mdb_catalog import mdb_settings
    from mdb_stock import stock_sweep
    today = date.today()
    for t in await db.tenants.find({}, {"_id": 0, "id": 1}).to_list(50):
        tid = t["id"]
        st = await mdb_settings(tid)
        docs = await db.mdb_stakeholder_docs.find({"tenant_id": tid, "superseded": {"$ne": True}, "expiry_date": {"$ne": None}, "status": {"$in": ["verified", "under_review"]}}, {"_id": 0}).to_list(10000)
        for d in docs:
            left = (date.fromisoformat(d["expiry_date"]) - today).days
            if left < 0:
                await db.mdb_stakeholder_docs.update_one({"id": d["id"]}, {"$set": {"status": "expired"}})
                sh = await db.mdb_stakeholders.find_one({"id": d["stakeholder_id"]}, {"_id": 0})
                req = {x["id"] for x in await required_doc_types(tid, sh)} if sh else set()
                if sh and d["doc_type_id"] in req:
                    await db.mdb_stakeholders.update_one({"id": sh["id"]}, {"$set": {"compliance_status": "expired"}})
                    if st.get("suspend_on_licence_expiry") and sh.get("partner_id"):
                        await db.service_partners.update_one({"id": sh["partner_id"]}, {"$set": {"is_active": False, "suspended_reason": f"{d['doc_type_name']} expired", "suspended_at": now_iso()}})
                await partner_alert(tid, d.get("partner_id"), "document_expired", f"{d['doc_type_name']} has expired. Upload the renewed document.", d["id"], dedupe=f"docexp:{d['id']}")
                continue
            for th in sorted(st["doc_reminder_days"]):
                if left <= th:
                    await partner_alert(tid, d.get("partner_id"), "document_expiry", f"{d['doc_type_name']} expires in {left} days ({d['expiry_date']})", d["id"], dedupe=f"docrem:{d['id']}:{th}")
                    break
        await stock_sweep(tid, st)


async def mdb_loop():
    from mdb_catalog import seed_all_tenants
    try:
        await seed_all_tenants()
    except Exception:
        log.exception("mdb seed failed")
    while True:
        try:
            await expiry_sweep()
        except Exception:
            log.exception("mdb expiry sweep failed")
        await asyncio.sleep(6 * 3600)


def today_iso():
    return datetime.now(timezone.utc).date().isoformat()
