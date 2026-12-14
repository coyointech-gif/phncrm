"""Rescigo Master Database: catalog engine, versions, change history and second approvals."""
import re
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from core import db, new_id, now_iso, require_roles
from service_partners_routes import get_current_partner
import mdb_seed as S

router = APIRouter(tags=["master-db"])
WRITE = Depends(require_roles("superadmin", "admin"))
READ = Depends(require_roles("superadmin", "admin", "manager", "compliance_officer"))

SYSTEMS = ["modern_medicine", "dental", "ayurveda", "homoeopathy", "siddha", "unani", "naturopathy_yoga", "nursing", "pharmacy", "allied"]
F = lambda k, label, t="text", **kw: {"k": k, "label": label, "type": t, **kw}  # noqa: E731
CODE, NAME = F("code", "Code"), F("name", "Name", required=True)

CATALOGS = {
    "departments": {"label": "Departments", "group": "Medical structure", "fields": [CODE, NAME, F("system", "Medical system", "select", options=SYSTEMS, required=True), F("description", "Description", "textarea")]},
    "specialities": {"label": "Specialities", "group": "Medical structure", "fields": [CODE, NAME, F("system", "Medical system", "select", options=SYSTEMS), F("department_ids", "Departments", "refs", ref="departments", required=True), F("description", "Description", "textarea")]},
    "subspecialities": {"label": "Subspecialities", "group": "Medical structure", "fields": [CODE, NAME, F("speciality_id", "Speciality", "ref", ref="specialities", required=True)]},
    "services": {"label": "Medical services", "group": "Medical structure", "fields": [CODE, NAME, F("speciality_ids", "Specialities", "refs", ref="specialities"), F("department_ids", "Departments", "refs", ref="departments"), F("description", "Description", "textarea")]},
    "qualifications": {"label": "Qualifications", "group": "Medical structure", "fields": [CODE, F("name", "Full name", required=True), F("level", "Level", "select", options=["ug", "pg", "super_speciality", "diploma", "fellowship", "nursing", "pharmacy", "allied"]),
                       F("system", "Medical system", "select", options=SYSTEMS), F("authority", "Recognising authority"), F("professions", "Applies to professions", "tags"), F("speciality_ids", "Linked specialities", "refs", ref="specialities"),
                       F("effective_from", "Effective from", "date"), F("effective_to", "Effective to", "date")]},
    "licence_types": {"label": "Professional licences", "group": "Medical structure", "fields": [CODE, NAME, F("profession", "Profession"), F("authority", "Issuing authority", required=True), F("jurisdiction", "Jurisdiction"),
                      F("validity_years", "Validity (years)", "number"), F("renewal_rule", "Renewal rule"), F("allows_independent_practice", "Allows independent practice", "bool")]},
    "doc_types": {"label": "Document types", "group": "Compliance", "fields": [CODE, NAME, F("stakeholder_categories", "Required for categories", "multiselect", options=list(S.STAKEHOLDER_CATEGORIES), required=True),
                  F("required", "Mandatory", "bool"), F("has_expiry", "Has expiry date", "bool"), F("has_number", "Has licence number", "bool"), F("sensitive", "Sensitive (restricted)", "bool"), F("issuing_authority", "Issuing authority")]},
    "therapeutic_categories": {"label": "Therapeutic categories", "group": "Medicines", "fields": [CODE, NAME, F("description", "Description", "textarea")]},
    "generics": {"label": "Generics (active ingredients)", "group": "Medicines", "fields": [CODE, NAME, F("therapeutic_category_id", "Therapeutic category", "ref", ref="therapeutic_categories"), F("atc_code", "ATC code"), F("description", "Description", "textarea")]},
    "medicines": {"label": "Medicine products", "group": "Medicines", "regulatory": ["schedule", "rx_required", "cdsco_ref"], "fields": [
        CODE, F("name", "Brand name", required=True), F("generic_ids", "Generics", "refs", ref="generics", required=True), F("manufacturer", "Manufacturer", required=True),
        F("form", "Form", "select", options=["tablet", "capsule", "syrup", "suspension", "injection", "drops", "ointment", "cream", "gel", "inhaler", "powder", "sachet", "other"], required=True),
        F("strength", "Strength", required=True), F("route", "Route", "select", options=["oral", "iv", "im", "sc", "topical", "ophthalmic", "otic", "nasal", "inhalation", "rectal", "vaginal", "other"]),
        F("pack", "Pack size"), F("schedule", "Schedule", "select", options=["H", "H1", "X", "G", "NRx", "OTC", "none"]), F("rx_required", "Prescription required", "bool"), F("cold_chain", "Cold chain", "bool"),
        F("cdsco_ref", "CDSCO / approval reference"), F("mrp", "MRP (₹)", "number"), F("nppa_price", "NPPA ceiling price (₹)", "number"), F("gst_pct", "GST %", "number"),
        F("therapeutic_category_id", "Therapeutic category", "ref", ref="therapeutic_categories"), F("atc_code", "ATC code"), F("barcode", "Barcode"), F("image_url", "Image URL"), F("insert_url", "Package insert URL"),
        F("market_status", "Market status", "select", options=["active", "discontinued", "recalled"])]},
    "equipment_categories": {"label": "Equipment categories", "group": "Equipment", "fields": [CODE, NAME, F("parent_id", "Parent category", "ref", ref="equipment_categories")]},
    "equipment": {"label": "Equipment models", "group": "Equipment", "regulatory": ["risk_class", "cdsco_licence"], "fields": [
        CODE, F("name", "Model name", required=True), F("category_id", "Category", "ref", ref="equipment_categories", required=True), F("manufacturer", "Manufacturer"), F("brand", "Brand"), F("model", "Model no."),
        F("intended_use", "Intended use", "textarea"), F("specs", "Specifications", "textarea"), F("risk_class", "CDSCO risk class", "select", options=["A", "B", "C", "D", "not_notified"]), F("cdsco_licence", "CDSCO licence"),
        F("power", "Power"), F("dimensions", "Size"), F("weight", "Weight"), F("accessories", "Accessories", "tags"), F("warranty", "Warranty"), F("maintenance", "Maintenance"),
        F("calibration_required", "Calibration required", "bool"), F("sterilisation_required", "Sterilisation required", "bool"), F("manual_url", "User manual URL"), F("image_url", "Image URL"),
        F("image_rights", "Image rights"), F("ref_price", "Reference purchase price (₹)", "number"), F("ref_rental_day", "Reference rental per day (₹)", "number")]},
}
STATUSES = ["draft", "pending", "active", "inactive"]
PARTNER_SUGGEST = {"medicines", "equipment", "generics"}
SYS_FIELDS = {"id", "tenant_id", "status", "version", "source", "last_verified_at", "verified_by", "needs_verification", "created_at", "created_by", "updated_at", "updated_by", "submitted_by_partner", "note"}


def col(cat: str):
    if cat not in CATALOGS:
        raise HTTPException(404, "Unknown catalog")
    return db[f"mdb_{cat}"]


def _slug(s: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "-", (s or "").upper()).strip("-")[:24]


async def history(tid, cat, rid, action, user, before=None, after=None, version=None, note=None):
    await db.mdb_history.insert_one({"id": new_id(), "tenant_id": tid, "catalog": cat, "record_id": rid, "action": action, "by": user.get("email") or user.get("id"),
                                     "by_name": user.get("name"), "at": now_iso(), "before": before, "after": after, "version": version, "note": note})


def clean(cat: str, data: dict, partial=False) -> dict:
    out = {}
    for f in CATALOGS[cat]["fields"]:
        k = f["k"]
        if k not in data:
            continue
        v = data[k]
        t = f["type"]
        if t == "number":
            v = None if v in (None, "") else float(v)
        elif t == "bool":
            v = v if isinstance(v, bool) else str(v).strip().lower() in ("1", "true", "yes", "y")
        elif t in ("refs", "tags", "multiselect"):
            v = [x.strip() for x in (v if isinstance(v, list) else str(v or "").split("|")) if str(x).strip()]
        else:
            v = (str(v).strip() or None) if v is not None else None
        if t in ("select",) and v and v not in f["options"]:
            raise HTTPException(400, f"{f['label']}: '{v}' is not an allowed value")
        if t == "multiselect" and any(x not in f["options"] for x in v):
            raise HTTPException(400, f"{f['label']}: unknown value")
        out[k] = v
    if not partial:
        miss = [f["label"] for f in CATALOGS[cat]["fields"] if f.get("required") and out.get(f["k"]) in (None, "", [])]
        if miss:
            raise HTTPException(400, "Required: " + ", ".join(miss))
    return out


async def check_refs(tid, cat, data):
    for f in CATALOGS[cat]["fields"]:
        if f["type"] in ("ref", "refs") and data.get(f["k"]):
            ids = data[f["k"]] if f["type"] == "refs" else [data[f["k"]]]
            n = await col(f["ref"]).count_documents({"tenant_id": tid, "id": {"$in": ids}, "status": {"$ne": "inactive"}})
            if n != len(set(ids)):
                raise HTTPException(400, f"{f['label']}: linked record not found or inactive")


def dup_query(cat, tid, data, exclude=None):
    q = {"tenant_id": tid, "name": {"$regex": f"^{re.escape(data.get('name') or '')}$", "$options": "i"}}
    if cat == "medicines":
        q.update({"strength": data.get("strength"), "form": data.get("form")})
    if exclude:
        q["id"] = {"$ne": exclude}
    return q


async def find_duplicate(cat, tid, data, exclude=None):
    q = dup_query(cat, tid, data, exclude)
    d = await col(cat).find_one(q, {"_id": 0, "id": 1, "name": 1, "status": 1})
    if not d and data.get("code"):
        d = await col(cat).find_one({"tenant_id": tid, "code": data["code"], **({"id": {"$ne": exclude}} if exclude else {})}, {"_id": 0, "id": 1, "name": 1, "status": 1})
    if not d and cat == "medicines" and data.get("barcode"):
        d = await col(cat).find_one({"tenant_id": tid, "barcode": data["barcode"], **({"id": {"$ne": exclude}} if exclude else {})}, {"_id": 0, "id": 1, "name": 1, "status": 1})
    return d


async def create_record(tid, cat, data, user, source="manual", status="draft", extra=None):
    data = clean(cat, data)
    await check_refs(tid, cat, data)
    if await find_duplicate(cat, tid, data):
        raise HTTPException(409, "A matching record already exists in the master")
    data["code"] = data.get("code") or f"{_slug(data['name'])}-{new_id()[:4].upper()}"
    doc = {"id": new_id(), "tenant_id": tid, **data, "status": status, "version": 1, "source": source, "needs_verification": source != "manual",
           "last_verified_at": None, "created_at": now_iso(), "created_by": user.get("email"), "updated_at": now_iso(), **(extra or {})}
    await col(cat).insert_one(doc)
    doc.pop("_id", None)
    await history(tid, cat, doc["id"], "create", user, after=data, version=1)
    return doc


async def apply_update(tid, cat, rec, changes, user, note=None):
    before = {k: rec.get(k) for k in changes}
    ver = rec.get("version", 1) + 1
    await col(cat).update_one({"id": rec["id"], "tenant_id": tid}, {"$set": {**changes, "version": ver, "updated_at": now_iso(), "updated_by": user.get("email")}})
    await history(tid, cat, rec["id"], "update", user, before=before, after=changes, version=ver, note=note)
    if cat == "medicines" and changes.get("market_status") == "recalled":
        from mdb_stock import quarantine_medicine
        await quarantine_medicine(tid, rec["id"], "Medicine recalled in master")
    return ver


async def update_record(tid, cat, rid, data, user, note=None):
    rec = await col(cat).find_one({"id": rid, "tenant_id": tid}, {"_id": 0})
    if not rec:
        raise HTTPException(404, "Record not found")
    data = clean(cat, data, partial=True)
    merged = {**{f["k"]: rec.get(f["k"]) for f in CATALOGS[cat]["fields"]}, **data}
    clean(cat, merged)
    await check_refs(tid, cat, data)
    if await find_duplicate(cat, tid, merged, exclude=rid):
        raise HTTPException(409, "Another record already has this name/code")
    changes = {k: v for k, v in data.items() if rec.get(k) != v}
    if not changes:
        return {"ok": True, "changed": 0}
    reg = {k: v for k, v in changes.items() if k in CATALOGS[cat].get("regulatory", [])}
    plain = {k: v for k, v in changes.items() if k not in reg}
    out = {"ok": True, "changed": len(changes)}
    if reg and rec["status"] in ("active", "inactive"):
        if await db.mdb_change_requests.find_one({"tenant_id": tid, "record_id": rid, "status": "pending"}, {"_id": 1}):
            raise HTTPException(409, "A regulatory change for this record is already waiting for approval. Decide it first.")
        cr = {"id": new_id(), "tenant_id": tid, "catalog": cat, "record_id": rid, "record_name": rec.get("name"), "before": {k: rec.get(k) for k in reg},
              "after": reg, "status": "pending", "requested_by": user.get("email"), "requested_at": now_iso(), "note": note}
        await db.mdb_change_requests.insert_one(cr)
        await history(tid, cat, rid, "change_requested", user, before=cr["before"], after=reg, note="Regulatory change waits for a second approval")
        out["change_request_id"] = cr["id"]
    else:
        plain = changes
    if plain:
        out["version"] = await apply_update(tid, cat, rec, plain, user, note)
    return out


async def in_use(tid, cat, rid) -> bool:
    checks = {
        "departments": [("mdb_specialities", "department_ids"), ("mdb_services", "department_ids"), ("mdb_stakeholders", "department_ids")],
        "specialities": [("mdb_subspecialities", "speciality_id"), ("mdb_services", "speciality_ids"), ("mdb_qualifications", "speciality_ids"), ("mdb_stakeholders", "speciality_ids")],
        "qualifications": [("mdb_stakeholders", "qualification_ids")],
        "doc_types": [("mdb_stakeholder_docs", "doc_type_id")],
        "therapeutic_categories": [("mdb_generics", "therapeutic_category_id"), ("mdb_medicines", "therapeutic_category_id")],
        "generics": [("mdb_medicines", "generic_ids")],
        "medicines": [("mdb_pharmacy_stock", "medicine_id")],
        "equipment_categories": [("mdb_equipment_categories", "parent_id"), ("mdb_equipment", "category_id")],
        "equipment": [("mdb_partner_equipment", "model_id")],
        "licence_types": [("mdb_stakeholders", "licences.licence_type_id")],
    }
    for c, k in checks.get(cat, []):
        if await db[c].count_documents({"tenant_id": tid, k: rid}, limit=1):
            return True
    return False


# ---------------- Admin routes ----------------
@router.get("/mdb/schema")
async def schema(user=READ):
    return {"catalogs": CATALOGS, "statuses": STATUSES, "stakeholder_categories": S.STAKEHOLDER_CATEGORIES, "role": user.get("role")}


@router.get("/mdb/dashboard")
async def dashboard(user=READ):
    tid = user["tenant_id"]
    cards = []
    for k, c in CATALOGS.items():
        agg = await col(k).aggregate([{"$match": {"tenant_id": tid}}, {"$group": {"_id": "$status", "n": {"$sum": 1}}}]).to_list(10)
        by = {a["_id"]: a["n"] for a in agg}
        cards.append({"key": k, "label": c["label"], "group": c["group"], "total": sum(by.values()), "by_status": by,
                      "needs_verification": await col(k).count_documents({"tenant_id": tid, "needs_verification": True})})
    missing = {
        "medicines_without_schedule": await db.mdb_medicines.count_documents({"tenant_id": tid, "schedule": {"$in": [None, ""]}}),
        "medicines_without_barcode": await db.mdb_medicines.count_documents({"tenant_id": tid, "barcode": {"$in": [None, ""]}}),
        "specialities_without_department": await db.mdb_specialities.count_documents({"tenant_id": tid, "department_ids": {"$in": [None, []]}}),
        "equipment_without_risk_class": await db.mdb_equipment.count_documents({"tenant_id": tid, "risk_class": {"$in": [None, ""]}}),
        "stakeholders_incomplete": await db.mdb_stakeholders.count_documents({"tenant_id": tid, "compliance_status": {"$in": ["incomplete", "more_info", None]}}),
    }
    sh = await db.mdb_stakeholders.aggregate([{"$match": {"tenant_id": tid}}, {"$group": {"_id": "$compliance_status", "n": {"$sum": 1}}}]).to_list(20)
    return {"cards": cards, "missing": missing, "stakeholders": {a["_id"] or "incomplete": a["n"] for a in sh},
            "pending_changes": await db.mdb_change_requests.count_documents({"tenant_id": tid, "status": "pending"}),
            "partner_submissions": sum([await col(k).count_documents({"tenant_id": tid, "status": "pending", "submitted_by_partner": {"$ne": None}}) for k in PARTNER_SUGGEST]),
            "docs_under_review": await db.mdb_stakeholder_docs.count_documents({"tenant_id": tid, "status": "under_review", "superseded": {"$ne": True}}),
            "recent_imports": await db.mdb_imports.find({"tenant_id": tid}, {"_id": 0, "id": 1, "catalog": 1, "status": 1, "filename": 1, "created_at": 1, "summary": 1}).sort("created_at", -1).to_list(5)}


@router.get("/mdb/settings")
async def get_settings(user=READ):
    return await mdb_settings(user["tenant_id"])


class SettingsIn(BaseModel):
    expiry_alert_days: Optional[List[int]] = None
    doc_reminder_days: Optional[List[int]] = None
    suspend_on_licence_expiry: Optional[bool] = None


async def mdb_settings(tid):
    s = await db.mdb_settings.find_one({"tenant_id": tid}, {"_id": 0}) or {}
    return {"expiry_alert_days": [180, 90, 60, 30], "doc_reminder_days": [60, 30, 15, 7], "suspend_on_licence_expiry": False, **s}


@router.put("/mdb/settings")
async def put_settings(body: SettingsIn, user=Depends(require_roles("superadmin"))):
    upd = {k: (sorted({int(x) for x in v if 0 < int(x) <= 730}, reverse=True) if isinstance(v, list) else v) for k, v in body.model_dump().items() if v is not None}
    await db.mdb_settings.update_one({"tenant_id": user["tenant_id"]}, {"$set": {**upd, "tenant_id": user["tenant_id"]}}, upsert=True)
    return await mdb_settings(user["tenant_id"])


@router.get("/mdb/changes")
async def list_changes(status: str = "pending", user=READ):
    return await db.mdb_change_requests.find({"tenant_id": user["tenant_id"], "status": status}, {"_id": 0}).sort("requested_at", -1).to_list(300)


class DecideIn(BaseModel):
    approve: bool
    note: Optional[str] = None


@router.post("/mdb/changes/{cid}/decide")
async def decide_change(cid: str, body: DecideIn, user=WRITE):
    tid = user["tenant_id"]
    cr = await db.mdb_change_requests.find_one({"id": cid, "tenant_id": tid, "status": "pending"}, {"_id": 0})
    if not cr:
        raise HTTPException(404, "Change request not found")
    if cr["requested_by"] == user.get("email") and body.approve:
        raise HTTPException(403, "A different person must approve a regulatory change")
    await db.mdb_change_requests.update_one({"id": cid}, {"$set": {"status": "approved" if body.approve else "rejected", "decided_by": user.get("email"), "decided_at": now_iso(), "decision_note": body.note}})
    if body.approve:
        rec = await col(cr["catalog"]).find_one({"id": cr["record_id"], "tenant_id": tid}, {"_id": 0})
        await apply_update(tid, cr["catalog"], rec, cr["after"], user, note=f"Second approval of change {cid[:8]}")
    else:
        await history(tid, cr["catalog"], cr["record_id"], "change_rejected", user, before=cr["before"], after=cr["after"], note=body.note)
    return {"ok": True}


@router.get("/mdb/history")
async def all_history(catalog: Optional[str] = None, limit: int = 100, user=READ):
    q = {"tenant_id": user["tenant_id"], **({"catalog": catalog} if catalog else {})}
    return await db.mdb_history.find(q, {"_id": 0}).sort("at", -1).to_list(min(limit, 500))


@router.get("/mdb/c/{cat}")
async def list_records(cat: str, q: Optional[str] = None, status: Optional[str] = None, filter_key: Optional[str] = None, filter_val: Optional[str] = None,
                       page: int = 1, size: int = 50, user=READ):
    flt = {"tenant_id": user["tenant_id"]}
    if status:
        flt["status"] = status
    if q:
        rx = {"$regex": re.escape(q), "$options": "i"}
        flt["$or"] = [{"name": rx}, {"code": rx}, {"barcode": rx}, {"manufacturer": rx}]
    if filter_key and filter_val and any(f["k"] == filter_key for f in CATALOGS[cat]["fields"]):
        flt[filter_key] = filter_val
    size = max(1, min(size, 200))
    total = await col(cat).count_documents(flt)
    items = await col(cat).find(flt, {"_id": 0}).sort("name", 1).skip((max(page, 1) - 1) * size).limit(size).to_list(size)
    return {"items": items, "total": total, "page": page, "size": size}


@router.get("/mdb/c/{cat}/options")
async def ref_options(cat: str, user=READ):
    return await col(cat).find({"tenant_id": user["tenant_id"], "status": {"$ne": "inactive"}}, {"_id": 0, "id": 1, "name": 1, "code": 1, "status": 1}).sort("name", 1).to_list(5000)


@router.post("/mdb/c/{cat}")
async def create(cat: str, body: dict, user=WRITE):
    return await create_record(user["tenant_id"], cat, body, user)


@router.put("/mdb/c/{cat}/{rid}")
async def update(cat: str, rid: str, body: dict, user=WRITE):
    return await update_record(user["tenant_id"], cat, rid, body, user, note=body.get("_note"))


class StatusIn(BaseModel):
    status: Optional[str] = None
    verify: Optional[bool] = None
    note: Optional[str] = None


@router.post("/mdb/c/{cat}/{rid}/status")
async def set_status(cat: str, rid: str, body: StatusIn, user=WRITE):
    tid = user["tenant_id"]
    rec = await col(cat).find_one({"id": rid, "tenant_id": tid}, {"_id": 0})
    if not rec:
        raise HTTPException(404, "Record not found")
    upd = {"updated_at": now_iso(), "updated_by": user.get("email")}
    if body.status:
        if body.status not in STATUSES:
            raise HTTPException(400, "Unknown status")
        upd["status"] = body.status
    if body.verify:
        upd.update({"needs_verification": False, "last_verified_at": now_iso(), "verified_by": user.get("email")})
    await col(cat).update_one({"id": rid}, {"$set": upd})
    await history(tid, cat, rid, "verify" if body.verify and not body.status else f"status:{body.status}", user, before={"status": rec["status"]}, after={k: v for k, v in upd.items() if k in ("status", "needs_verification")}, note=body.note)
    if body.status in ("active", "inactive") and rec.get("submitted_by_partner"):
        from mdb_compliance import partner_alert
        await partner_alert(tid, rec["submitted_by_partner"], "mdb_submission", f"Your {CATALOGS[cat]['label'].lower()} entry '{rec['name']}' was {'approved' if body.status == 'active' else 'not approved'}", rid)
    return {"ok": True}


@router.delete("/mdb/c/{cat}/{rid}")
async def delete(cat: str, rid: str, user=WRITE):
    tid = user["tenant_id"]
    rec = await col(cat).find_one({"id": rid, "tenant_id": tid}, {"_id": 0})
    if not rec:
        raise HTTPException(404, "Record not found")
    if rec["status"] not in ("draft", "pending") or await in_use(tid, cat, rid):
        raise HTTPException(409, "This record is in use or already published. Deactivate it instead.")
    await col(cat).delete_one({"id": rid})
    await history(tid, cat, rid, "delete", user, before={"name": rec.get("name")})
    return {"ok": True}


@router.get("/mdb/c/{cat}/{rid}/history")
async def record_history(cat: str, rid: str, user=READ):
    col(cat)
    return await db.mdb_history.find({"tenant_id": user["tenant_id"], "catalog": cat, "record_id": rid}, {"_id": 0}).sort("at", -1).to_list(200)


@router.post("/mdb/seed")
async def reseed(user=Depends(require_roles("superadmin"))):
    return await seed(user["tenant_id"])


# ---------------- Partner routes ----------------
@router.get("/service-partners/me/mdb/c/{cat}")
async def partner_search(cat: str, q: Optional[str] = None, filter_key: Optional[str] = None, filter_val: Optional[str] = None, ctx=Depends(get_current_partner)):
    p = ctx["partner"]
    flt = {"tenant_id": p["tenant_id"], "$or": [{"status": "active"}, {"status": "pending", "submitted_by_partner": p["id"]}]}
    if q:
        rx = {"$regex": re.escape(q), "$options": "i"}
        flt["$and"] = [{"$or": [{"name": rx}, {"code": rx}, {"barcode": rx}]}]
        if cat == "medicines":
            gids = [g["id"] for g in await db.mdb_generics.find({"tenant_id": p["tenant_id"], "name": rx}, {"id": 1}).to_list(200)]
            flt["$and"][0]["$or"].append({"generic_ids": {"$in": gids}})
    if filter_key and filter_val and any(f["k"] == filter_key for f in CATALOGS[cat]["fields"]):
        flt[filter_key] = filter_val
    return await col(cat).find(flt, {"_id": 0, "created_by": 0, "updated_by": 0}).sort("name", 1).to_list(100)


@router.post("/service-partners/me/mdb/c/{cat}/suggest")
async def partner_suggest(cat: str, body: dict, ctx=Depends(get_current_partner)):
    if cat not in PARTNER_SUGGEST:
        raise HTTPException(403, "Suggestions are not accepted for this catalog")
    p = ctx["partner"]
    dup = await find_duplicate(cat, p["tenant_id"], clean(cat, body, partial=True) | {"name": body.get("name")})
    if dup:
        raise HTTPException(409, f"Already in the master as '{dup['name']}'. Please pick it instead.")
    u = {"email": ctx["user"].get("email"), "name": p.get("business_name") or p.get("name")}
    return await create_record(p["tenant_id"], cat, body, u, source=f"partner:{p['id']}", status="pending", extra={"submitted_by_partner": p["id"], "needs_verification": True})


# ---------------- Seed ----------------
async def _ensure(tid, cat, code, data, status="active", nv=False):
    c = col(cat)
    ex = await c.find_one({"tenant_id": tid, "code": code}, {"_id": 0, "id": 1})
    if ex:
        return ex["id"], False
    doc = {"id": new_id(), "tenant_id": tid, "code": code, **data, "status": status, "version": 1, "source": "rescigo_seed",
           "note": "Rescigo working structure - not an official government classification", "needs_verification": nv,
           "last_verified_at": None, "created_at": now_iso(), "created_by": "system", "updated_at": now_iso()}
    await c.insert_one(doc)
    return doc["id"], True


async def seed(tid: str):
    n = 0
    for dcode, dname, system, specs in S.DEPARTMENTS:
        did, c = await _ensure(tid, "departments", dcode, {"name": dname, "system": system})
        n += c
        for scode, sname, subs in specs:
            sid, c = await _ensure(tid, "specialities", scode, {"name": sname, "system": system, "department_ids": [did]})
            n += c
            for sub in subs:
                n += (await _ensure(tid, "subspecialities", f"{scode}-{_slug(sub)}", {"name": sub, "speciality_id": sid}))[1]
    for code, name, dcode in S.SERVICES:
        d = await db.mdb_departments.find_one({"tenant_id": tid, "code": dcode}, {"id": 1})
        n += (await _ensure(tid, "services", code, {"name": name, "department_ids": [d["id"]] if d else [], "speciality_ids": []}))[1]
    for code, name, level, system, auth, prof in S.QUALIFICATIONS:
        n += (await _ensure(tid, "qualifications", code, {"name": name, "level": level, "system": system, "authority": auth, "professions": [prof], "speciality_ids": []}))[1]
    for code, name, prof, auth, yrs, rule, indep in S.LICENCES:
        n += (await _ensure(tid, "licence_types", code, {"name": name, "profession": prof, "authority": auth, "jurisdiction": "Kerala", "validity_years": yrs, "renewal_rule": rule, "allows_independent_practice": indep}))[1]
    tcat = {}
    for i, name in enumerate(S.THERAPEUTIC, 1):
        tcat[name], c = await _ensure(tid, "therapeutic_categories", f"TC{i:02d}", {"name": name})
        n += c
    for brand, gen, mfr, form, strength, tc, sch in S.EXAMPLE_MEDICINES:
        gid, c = await _ensure(tid, "generics", f"GEN-{_slug(gen)}", {"name": gen, "therapeutic_category_id": tcat.get(tc)}, status="draft", nv=True)
        n += c
        n += (await _ensure(tid, "medicines", f"MED-{_slug(brand)}", {"name": brand, "generic_ids": [gid], "manufacturer": mfr, "form": form, "strength": strength, "route": "oral",
                                                                      "schedule": sch, "rx_required": sch not in ("OTC", "none"), "therapeutic_category_id": tcat.get(tc), "market_status": "active"}, status="draft", nv=True))[1]
    for parent, kids in S.EQUIPMENT_CATEGORIES.items():
        pid, c = await _ensure(tid, "equipment_categories", f"EQ-{_slug(parent)}", {"name": parent, "parent_id": None})
        n += c
        for k in kids:
            n += (await _ensure(tid, "equipment_categories", f"EQ-{_slug(parent)[:8]}-{_slug(k)}", {"name": k, "parent_id": pid}))[1]
    for code, name, cats, req, exp, sens in S.DOC_TYPES:
        n += (await _ensure(tid, "doc_types", code, {"name": name, "stakeholder_categories": cats, "required": req, "has_expiry": exp, "has_number": exp, "sensitive": sens}))[1]
    return {"created": n}


async def seed_all_tenants():
    for t in await db.tenants.find({}, {"_id": 0, "id": 1}).to_list(50):
        await seed(t["id"])
        from mdb_compliance import link_partners
        await link_partners(t["id"])
