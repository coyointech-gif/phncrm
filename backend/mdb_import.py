"""CSV Import Centre: templates, staged validation, preview, approval and import reports."""
import csv
import io
import zipfile
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import StreamingResponse
from core import db, new_id, now_iso, require_roles, csv_safe_row
import mdb_catalog as C
import mdb_compliance as K
import mdb_stock as ST
from mdb_seed import STAKEHOLDER_CATEGORIES

router = APIRouter(tags=["master-db"])
WRITE = Depends(require_roles("superadmin", "admin"))
APPROVE = Depends(require_roles("superadmin"))
MAX_ROWS = 5000

SH_COLS = ["category", "legal_name", "brand_name", "contact_person", "mobile", "email", "pan", "gst_applicable", "gstin", "district", "address", "lat", "lng", "website"]
SPECIAL = {
    "stakeholders": {"label": "Stakeholders", "cols": SH_COLS, "sample": ["healthcare_establishment", "MOCK Sunrise Clinic Pvt Ltd", "MOCK Sunrise Clinic", "Anil Kumar", "9000000001", "mock.clinic@example.com",
                                                                     "ABCDE1234F", "yes", "32ABCDE1234F1Z5", "Thiruvananthapuram", "MOCK address, Pattom", "8.5241", "76.9366", ""]},
    "doctors": {"label": "Doctors", "cols": ["legal_name", "contact_person", "mobile", "email", "pan", "district", "address", "qualification_codes", "speciality_codes", "licence_type_code", "licence_no", "licence_valid_to"],
                "sample": ["MOCK Dr. Asha Menon", "Dr. Asha Menon", "9000000002", "mock.doctor@example.com", "", "Ernakulam", "MOCK clinic address", "MBBS|MD", "CARD", "LIC-SMC", "TCMC-00000", "2029-03-31"]},
    "documents": {"label": "Stakeholder documents", "cols": ["stakeholder_mobile", "doc_type_code", "licence_no", "issuing_authority", "issue_date", "expiry_date"],
                  "sample": ["9000000001", "DOC-CEA", "MOCK-CEA-001", "Kerala Clinical Establishments Council", "2024-04-01", "2029-03-31"]},
    "pharmacy_stock": {"label": "Pharmacy stock batches", "cols": ["partner_email", "medicine_code", "barcode", "batch", "mfg_date", "exp_date", "qty", "purchase_rate", "selling_rate", "mrp", "location", "supplier", "invoice_ref", "reorder_level"],
                       "sample": ["pharmacy@example.com", "MED-DOLO-650", "", "MOCKB001", "2025-01-01", "2027-12-31", "100", "18", "28", "30.91", "Rack A2", "MOCK Distributors", "INV-001", "20"]},
    "partner_equipment": {"label": "Partner equipment units", "cols": ["partner_email", "model_code", "serial_no", "condition", "availability", "mode", "rent_day", "rent_week", "rent_month", "deposit", "delivery_charge", "installation_charge", "service_area_km", "sale_price", "calibration_due"],
                          "sample": ["rental@example.com", "EQ-MODEL-CODE", "MOCK-SN-0001", "good", "available", "rent", "150", "900", "3000", "2000", "200", "0", "15", "", ""]},
    "hospitals": {"label": "Hospitals & clinics (phase 2)", "phase2": True, "cols": ["name", "type", "ownership", "district", "lsgd", "address", "lat", "lng", "phone", "cea_reg_no", "beds", "facilities"],
                  "sample": ["MOCK General Hospital", "hospital", "government", "Kollam", "Kollam Corporation", "MOCK address", "8.88", "76.59", "", "", "120", "ICU|OT|Dialysis"]},
    "pharmacies": {"label": "Pharmacies directory (phase 2)", "phase2": True, "cols": ["name", "drug_licence_no", "district", "lsgd", "address", "lat", "lng", "phone", "open_24x7"],
                   "sample": ["MOCK Medicals", "MOCK-DL-20-001", "Kottayam", "", "MOCK address", "9.59", "76.52", "", "no"]},
}
SAMPLES = {
    "departments": {"name": "MOCK Sports Medicine Unit", "system": "modern_medicine"},
    "specialities": {"name": "MOCK Speciality", "department_ids": "ORTHO"},
    "subspecialities": {"name": "MOCK Subspeciality", "speciality_id": "ORTHOS"},
    "services": {"name": "MOCK Service", "department_ids": "GENMED"},
    "qualifications": {"code": "MOCK-Q", "name": "MOCK Qualification", "level": "diploma", "system": "modern_medicine", "professions": "doctor"},
    "licence_types": {"name": "MOCK Licence", "authority": "MOCK Council"},
    "doc_types": {"name": "MOCK Document", "stakeholder_categories": "other_service", "required": "no"},
    "therapeutic_categories": {"name": "MOCK Category"},
    "generics": {"name": "MOCK Generic", "therapeutic_category_id": "TC01"},
    "medicines": {"name": "MOCK Brand 500", "generic_ids": "GEN-PARACETAMOL", "manufacturer": "MOCK Pharma", "form": "tablet", "strength": "500 mg", "route": "oral", "pack": "15 tablets",
                  "schedule": "OTC", "rx_required": "no", "mrp": "25", "gst_pct": "12", "barcode": "8900000000000"},
    "equipment_categories": {"name": "MOCK Category", "parent_id": "EQ-MOBILITY-AIDS"},
    "equipment": {"name": "MOCK Wheelchair Model X", "category_id": "EQ-MOBILITY-AIDS", "brand": "MOCK", "risk_class": "A", "ref_rental_day": "120"},
}


def template_cols(cat):
    if cat in SPECIAL:
        return SPECIAL[cat]["cols"]
    return [f["k"] for f in C.CATALOGS[cat]["fields"]]


def template_csv(cat) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    cols = template_cols(cat)
    w.writerow(cols)
    if cat in SPECIAL:
        w.writerow(SPECIAL[cat]["sample"])
    else:
        w.writerow([SAMPLES.get(cat, {}).get(c, "") for c in cols])
    return buf.getvalue()


GUIDE = """# Rescigo Master Database - CSV import guide

* One file per catalog. Keep the header row exactly as given.
* Rows whose name starts with MOCK are samples. Delete them before importing (the importer rejects them).
* Lists (several values in one cell) are separated with | e.g. MBBS|MD.
* Links to other catalogs use the record CODE (e.g. department code ORTHO, generic code GEN-PARACETAMOL).
* Dates are YYYY-MM-DD. Yes/no columns accept yes/no, true/false or 1/0.
* Locations use the district name exactly as in the Location Hierarchy.
* Modes: insert (new rows only), update (existing rows matched by code / mobile / batch), upsert (both, after you review the changes).
* Medicines and equipment always arrive as Pending; regulatory field changes (schedule, prescription required, CDSCO reference, risk class, licence) need a second approval.
* Hospitals/clinics and pharmacy directory templates are ready now; their import opens in phase 2.
* Nothing here is an official government classification or a complete Indian medicine catalog. Imported data stays marked as needing verification until checked.
"""


def catalogs_for_import():
    return {**{k: {"label": v["label"], "group": v["group"]} for k, v in C.CATALOGS.items()}, **{k: {"label": v["label"], "group": "Registry & stock", "phase2": v.get("phase2", False)} for k, v in SPECIAL.items()}}


@router.get("/mdb/import/catalogs")
async def import_catalogs(user=WRITE):
    return catalogs_for_import()


@router.get("/mdb/import/templates/{cat}.csv")
async def template(cat: str, user=WRITE):
    if cat not in C.CATALOGS and cat not in SPECIAL:
        raise HTTPException(404, "Unknown catalog")
    return StreamingResponse(iter([template_csv(cat)]), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename=rescigo-{cat}-template.csv"})


@router.get("/mdb/import/template-pack.zip")
async def template_pack(user=WRITE):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README-import-guide.md", GUIDE)
        for cat in list(C.CATALOGS) + list(SPECIAL):
            z.writestr(f"rescigo-{cat}-template.csv", template_csv(cat))
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/zip", headers={"Content-Disposition": "attachment; filename=rescigo-master-templates.zip"})


async def _codes_to_ids(tid, cat, raw):
    codes = [c.strip() for c in str(raw or "").split("|") if c.strip()]
    if not codes:
        return [], []
    rows = await db[f"mdb_{cat}"].find({"tenant_id": tid, "code": {"$in": codes}}, {"_id": 0, "id": 1, "code": 1}).to_list(len(codes) * 2)
    found = {r["code"]: r["id"] for r in rows}
    return [found[c] for c in codes if c in found], [c for c in codes if c not in found]


async def _district(tid, name):
    if not name:
        return None
    d = await db.locations.find_one({"tenant_id": tid, "type": "district", "name": {"$regex": f"^{name.strip()}$", "$options": "i"}}, {"id": 1})
    return d["id"] if d else False


async def _stage_catalog(tid, cat, row, mode):
    data, errs = {}, []
    for f in C.CATALOGS[cat]["fields"]:
        v = (row.get(f["k"]) or "").strip()
        if f["type"] in ("ref", "refs") and v:
            ids, miss = await _codes_to_ids(tid, f["ref"], v)
            if miss:
                errs.append(f"{f['label']}: unknown code {', '.join(miss)}")
            v = ids if f["type"] == "refs" else (ids[0] if ids else None)
        if v not in ("", None, []):
            data[f["k"]] = v
    try:
        data = C.clean(cat, data, partial=mode == "update")
    except HTTPException as e:
        errs.append(e.detail)
    existing = None
    if data.get("code"):
        existing = await C.col(cat).find_one({"tenant_id": tid, "code": data["code"]}, {"_id": 0})
    if not existing and data.get("name"):
        existing = await C.col(cat).find_one(C.dup_query(cat, tid, data), {"_id": 0})
    action = "update" if existing else "insert"
    if action == "insert" and mode == "update":
        errs.append("No existing record matches this code")
    if action == "update" and mode == "insert":
        errs.append(f"Duplicate of existing record '{existing['name']}' ({existing['code']})")
    diff = {k: {"from": existing.get(k), "to": v} for k, v in data.items() if existing and existing.get(k) != v} if existing else None
    reg = sorted(set(diff or {}) & set(C.CATALOGS[cat].get("regulatory", [])))
    return {"data": data, "errors": errs, "action": action, "record_id": (existing or {}).get("id"), "diff": diff, "regulatory_changes": reg, "key": data.get("code") or (data.get("name") or "").lower()}


async def _stage_special(tid, cat, row, mode):
    errs, data = [], {k: (row.get(k) or "").strip() for k in SPECIAL[cat]["cols"]}
    existing = None
    if cat in ("stakeholders", "doctors"):
        if cat == "doctors":
            data["category"] = "medical_professional"
        if data.get("category") not in STAKEHOLDER_CATEGORIES:
            errs.append("category must be one of " + ", ".join(STAKEHOLDER_CATEGORIES))
        if not data.get("legal_name"):
            errs.append("legal_name is required")
        if not (data.get("mobile") or data.get("email")):
            errs.append("mobile or email is required")
        d = await _district(tid, data.get("district"))
        if d is False:
            errs.append(f"District '{data['district']}' is not in the location hierarchy")
        rec = {"stakeholder_category": data["category"], "legal_name": data.get("legal_name"), "brand_name": data.get("brand_name") or None, "contact_person": data.get("contact_person") or None,
               "mobile": data.get("mobile") or None, "email": (data.get("email") or "").lower() or None, "pan": data.get("pan") or None, "address": data.get("address") or None,
               "district_id": d or None, "website": data.get("website") or None, "gst_applicable": data.get("gst_applicable", "").lower() in ("yes", "true", "1"), "gstin": data.get("gstin") or None}
        if data.get("lat") and data.get("lng"):
            rec["gps"] = {"lat": data["lat"], "lng": data["lng"]}
        if cat == "doctors":
            rec["qualification_ids"], m1 = await _codes_to_ids(tid, "qualifications", data.get("qualification_codes"))
            rec["speciality_ids"], m2 = await _codes_to_ids(tid, "specialities", data.get("speciality_codes"))
            if m1 or m2:
                errs.append("Unknown codes: " + ", ".join(m1 + m2))
            if data.get("licence_type_code"):
                lt, m3 = await _codes_to_ids(tid, "licence_types", data["licence_type_code"])
                if m3:
                    errs.append(f"Unknown licence type {data['licence_type_code']}")
                else:
                    rec["licences"] = [{"licence_type_id": lt[0], "number": data.get("licence_no"), "valid_to": data.get("licence_valid_to") or None}]
        try:
            rec = K._validate({k: v for k, v in rec.items() if v is not None})
        except (HTTPException, ValueError) as e:
            errs.append(getattr(e, "detail", None) or str(e))
        ors = [x for x in ([{"mobile": rec.get("mobile")}] if rec.get("mobile") else []) + ([{"email": rec.get("email")}] if rec.get("email") else [])]
        existing = await db.mdb_stakeholders.find_one({"tenant_id": tid, "$or": ors}, {"_id": 0}) if ors else None
        key = rec.get("mobile") or rec.get("email")
    elif cat == "documents":
        sh = await db.mdb_stakeholders.find_one({"tenant_id": tid, "mobile": data.get("stakeholder_mobile")}, {"_id": 0, "id": 1, "partner_id": 1, "stakeholder_category": 1})
        dt = await db.mdb_doc_types.find_one({"tenant_id": tid, "code": data.get("doc_type_code"), "status": "active"}, {"_id": 0})
        if not sh:
            errs.append("No stakeholder with this mobile")
        if not dt:
            errs.append("Unknown document type code")
        rec = {"stakeholder_id": (sh or {}).get("id"), "partner_id": (sh or {}).get("partner_id"), "doc_type_id": (dt or {}).get("id"), "doc_type_code": data.get("doc_type_code"),
               "doc_type_name": (dt or {}).get("name"), "sensitive": bool((dt or {}).get("sensitive")), "licence_no": data.get("licence_no") or None,
               "issuing_authority": data.get("issuing_authority") or None, "issue_date": data.get("issue_date") or None, "expiry_date": data.get("expiry_date") or None}
        if dt and dt.get("has_expiry") and not rec["expiry_date"]:
            errs.append("expiry_date is required for this document")
        key = f"{data.get('stakeholder_mobile')}:{data.get('doc_type_code')}"
    elif cat == "pharmacy_stock":
        p = await db.service_partners.find_one({"tenant_id": tid, "email": (data.get("partner_email") or "").lower()}, {"_id": 0})
        if not p or p.get("subcategory") not in ST.MED_KINDS:
            errs.append("partner_email must belong to a pharmacy partner")
        q = {"tenant_id": tid, "status": "active", **({"code": data["medicine_code"]} if data.get("medicine_code") else {"barcode": data.get("barcode")})}
        med = await db.mdb_medicines.find_one(q, {"_id": 0, "id": 1})
        if not med:
            errs.append("Medicine not found among active master records (code or barcode)")
        rec = {"partner_id": (p or {}).get("id"), "medicine_id": (med or {}).get("id"), "batch": data.get("batch"), "mfg_date": data.get("mfg_date") or None, "exp_date": data.get("exp_date"),
               "location": data.get("location") or None, "supplier": data.get("supplier") or None, "invoice_ref": data.get("invoice_ref") or None}
        try:
            for k in ("qty", "reorder_level"):
                rec[k] = int(data[k]) if data.get(k) else (0 if k == "qty" else None)
            for k in ("purchase_rate", "selling_rate", "mrp"):
                rec[k] = float(data[k]) if data.get(k) else None
        except ValueError:
            errs.append("Numbers are not valid")
        if rec.get("selling_rate") is None or rec.get("mrp") is None or not rec.get("batch") or not rec.get("exp_date"):
            errs.append("batch, exp_date, selling_rate and mrp are required")
        elif not errs:
            try:
                ST.check_batch(rec)
            except HTTPException as e:
                errs.append(e.detail)
        if p and med and rec.get("batch"):
            existing = await db.mdb_pharmacy_stock.find_one({"partner_id": p["id"], "medicine_id": med["id"], "batch": rec["batch"].upper()}, {"_id": 0})
        key = f"{data.get('partner_email')}:{data.get('medicine_code') or data.get('barcode')}:{(data.get('batch') or '').upper()}"
    else:
        p = await db.service_partners.find_one({"tenant_id": tid, "email": (data.get("partner_email") or "").lower()}, {"_id": 0})
        if not p or p.get("subcategory") not in ST.EQ_KINDS:
            errs.append("partner_email must belong to an equipment partner")
        m = await db.mdb_equipment.find_one({"tenant_id": tid, "code": data.get("model_code"), "status": "active"}, {"_id": 0, "id": 1, "calibration_required": 1})
        if m and m.get("calibration_required") and not data.get("calibration_due"):
            errs.append("This model needs calibration_due")
        if not m:
            errs.append("Equipment model code not found among active master records")
        rec = {"partner_id": (p or {}).get("id"), "model_id": (m or {}).get("id"), **{k: data[k] for k in ("serial_no", "condition", "availability", "mode", "calibration_due") if data.get(k)}}
        try:
            for k in ("rent_day", "rent_week", "rent_month", "deposit", "delivery_charge", "installation_charge", "service_area_km", "sale_price"):
                if data.get(k):
                    rec[k] = float(data[k])
            ST._check_unit({"condition": "good", "maintenance_status": "ok", "availability": "available", "mode": "rent", **rec})
        except (ValueError, HTTPException) as e:
            errs.append(getattr(e, "detail", None) or "Numbers are not valid")
        if p and m and rec.get("serial_no"):
            existing = await db.mdb_partner_equipment.find_one({"partner_id": p["id"], "model_id": m["id"], "serial_no": rec["serial_no"].upper()}, {"_id": 0})
        key = f"{data.get('partner_email')}:{data.get('model_code')}:{(data.get('serial_no') or '').upper()}"
    action = "update" if existing else "insert"
    if action == "insert" and mode == "update":
        errs.append("No existing record matches")
    if action == "update" and mode == "insert":
        errs.append("Duplicate of an existing record")
    diff = {k: {"from": existing.get(k), "to": v} for k, v in rec.items() if existing and existing.get(k) != v and k not in ("pan", "bank")} if existing else None
    return {"data": rec, "errors": errs, "action": action, "record_id": (existing or {}).get("id"), "diff": diff, "regulatory_changes": [], "key": key}


@router.post("/mdb/import/{cat}")
async def upload_import(cat: str, mode: str = "insert", file: UploadFile = File(...), user=WRITE):
    tid = user["tenant_id"]
    if cat not in C.CATALOGS and cat not in SPECIAL:
        raise HTTPException(404, "Unknown catalog")
    if SPECIAL.get(cat, {}).get("phase2"):
        raise HTTPException(400, "This template is ready, but its import opens in phase 2")
    if mode not in ("insert", "update", "upsert"):
        raise HTTPException(400, "Mode must be insert, update or upsert")
    raw = await file.read()
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(413, "CSV must be under 5 MB")
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        rows = list(reader)
    except UnicodeDecodeError:
        raise HTTPException(400, "Save the file as UTF-8 CSV")
    cols = template_cols(cat)
    headers = [h.strip() for h in (reader.fieldnames or [])]
    missing, extra = [c for c in cols if c not in headers], [h for h in headers if h not in cols]
    if missing:
        raise HTTPException(400, f"Header mismatch. Missing columns: {', '.join(missing)}" + (f". Unknown columns: {', '.join(extra)}" if extra else ""))
    if not rows:
        raise HTTPException(400, "The file has no data rows")
    if len(rows) > MAX_ROWS:
        raise HTTPException(400, f"Import at most {MAX_ROWS} rows per file")
    iid, seen, staged = new_id(), {}, []
    for i, r in enumerate(rows, start=2):
        r = {(k or "").strip(): (v or "") for k, v in r.items()}
        st = await (_stage_catalog(tid, cat, r, mode) if cat in C.CATALOGS else _stage_special(tid, cat, r, mode))
        name = r.get("name") or r.get("legal_name") or r.get("batch") or r.get("serial_no") or r.get("licence_no") or ""
        if str(name).upper().startswith("MOCK"):
            st["errors"].append("Sample MOCK row - remove it before importing")
        if st["key"] and st["key"] in seen:
            st["errors"].append(f"Duplicate of row {seen[st['key']]} in this file")
        seen.setdefault(st["key"], i)
        staged.append({"id": new_id(), "import_id": iid, "tenant_id": tid, "row_no": i, "raw": r, **st, "accepted": not st["errors"], "result": None})
    await db.mdb_import_rows.insert_many(staged)
    summary = {"rows": len(staged), "accepted": sum(s["accepted"] for s in staged), "rejected": sum(not s["accepted"] for s in staged),
               "inserts": sum(s["accepted"] and s["action"] == "insert" for s in staged), "updates": sum(s["accepted"] and s["action"] == "update" for s in staged),
               "regulatory_changes": sum(bool(s["regulatory_changes"]) for s in staged if s["accepted"])}
    await db.mdb_imports.insert_one({"id": iid, "tenant_id": tid, "catalog": cat, "mode": mode, "filename": file.filename, "status": "preview", "summary": summary,
                                     "uploaded_by": user.get("email"), "created_at": now_iso()})
    return {"id": iid, "summary": summary}


@router.get("/mdb/imports")
async def list_imports(user=WRITE):
    return await db.mdb_imports.find({"tenant_id": user["tenant_id"]}, {"_id": 0}).sort("created_at", -1).to_list(200)


@router.get("/mdb/import/{iid}")
async def get_import(iid: str, user=WRITE):
    imp = await db.mdb_imports.find_one({"id": iid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not imp:
        raise HTTPException(404, "Import not found")
    rows = await db.mdb_import_rows.find({"import_id": iid}, {"_id": 0, "raw": 0, "tenant_id": 0}).sort("row_no", 1).to_list(MAX_ROWS)
    return {**imp, "rows": rows}


async def _commit_row(tid, cat, r, user):
    d = r["data"]
    if cat in C.CATALOGS:
        if r["action"] == "insert":
            status = "pending" if cat in ("medicines", "equipment") else "active"
            rec = await C.create_record(tid, cat, d, user, source="import", status=status)
            return f"created {rec['code']} ({status})"
        res = await C.update_record(tid, cat, r["record_id"], d, user, note="CSV import")
        return "change request raised (needs second approval)" if res.get("change_request_id") else f"updated ({res['changed']} fields)"
    if cat in ("stakeholders", "doctors"):
        if r["action"] == "insert":
            sh = K.new_stakeholder(tid, source="import", **d)
            await db.mdb_stakeholders.insert_one(sh)
            return "created"
        sh = await db.mdb_stakeholders.find_one({"id": r["record_id"]}, {"_id": 0})
        await K.save_registry(tid, sh, d, user.get("email"), privileged=True)
        return "updated"
    if cat == "documents":
        prev = await db.mdb_stakeholder_docs.find_one({"stakeholder_id": d["stakeholder_id"], "doc_type_id": d["doc_type_id"], "superseded": {"$ne": True}}, {"_id": 0, "id": 1, "version": 1})
        if prev:
            await db.mdb_stakeholder_docs.update_one({"id": prev["id"]}, {"$set": {"superseded": True, "superseded_at": now_iso()}})
        await db.mdb_stakeholder_docs.insert_one({"id": new_id(), "tenant_id": tid, **d, "path": None, "file_missing": True, "version": (prev or {}).get("version", 0) + 1,
                                                  "status": "under_review", "uploaded_by": f"import:{user.get('email')}", "created_at": now_iso()})
        return "document record created (file still to be uploaded)"
    p = await db.service_partners.find_one({"id": d["partner_id"]}, {"_id": 0})
    if cat == "pharmacy_stock":
        if r["action"] == "insert":
            await ST.add_batch(p, {**d, "list_for_sale": True}, f"import:{user.get('email')}")
            return "batch added"
        upd = {k: d[k] for k in ("qty", "purchase_rate", "selling_rate", "mrp", "location", "supplier", "invoice_ref", "reorder_level") if d.get(k) is not None}
        b = await db.mdb_pharmacy_stock.find_one({"id": r["record_id"]}, {"_id": 0})
        if upd.get("selling_rate", b["selling_rate"]) > upd.get("mrp", b["mrp"]):
            raise HTTPException(400, "Selling rate cannot be above MRP")
        if "qty" in upd and upd["qty"] != b["qty"]:
            await db.mdb_stock_moves.insert_one({"id": new_id(), "partner_id": b["partner_id"], "stock_id": b["id"], "medicine_id": b["medicine_id"], "qty": upd["qty"] - b["qty"], "kind": "adjust",
                                                 "reason": "CSV import", "by": user.get("email"), "at": now_iso()})
        await db.mdb_pharmacy_stock.update_one({"id": r["record_id"]}, {"$set": {**upd, "updated_at": now_iso()}})
        await ST.sync_listing(p["id"], d["medicine_id"])
        return "batch updated"
    if r["action"] == "insert":
        await ST.add_unit(p, {"condition": "good", "maintenance_status": "ok", "availability": "available", "mode": "rent", **d}, f"import:{user.get('email')}")
        return "unit added"
    await db.mdb_partner_equipment.update_one({"id": r["record_id"]}, {"$set": {**{k: v for k, v in d.items() if k not in ("partner_id", "model_id", "serial_no")}, "updated_at": now_iso()}})
    return "unit updated"


@router.post("/mdb/import/{iid}/approve")
async def approve_import(iid: str, user=APPROVE):
    tid = user["tenant_id"]
    imp = await db.mdb_imports.find_one({"id": iid, "tenant_id": tid}, {"_id": 0})
    if not imp:
        raise HTTPException(404, "Import not found")
    if imp["status"] != "preview":
        raise HTTPException(409, "This import was already processed")
    await db.mdb_imports.update_one({"id": iid}, {"$set": {"status": "processing"}})
    ok = failed = 0
    for r in await db.mdb_import_rows.find({"import_id": iid, "accepted": True}, {"_id": 0}).sort("row_no", 1).to_list(MAX_ROWS):
        try:
            res, state = await _commit_row(tid, imp["catalog"], r, user), "saved"
            ok += 1
        except HTTPException as e:
            res, state = str(e.detail), "failed"
            failed += 1
        await db.mdb_import_rows.update_one({"id": r["id"]}, {"$set": {"result": res, "state": state}})
    summary = {**imp["summary"], "saved": ok, "failed": failed}
    await db.mdb_imports.update_one({"id": iid}, {"$set": {"status": "completed", "summary": summary, "approved_by": user.get("email"), "approved_at": now_iso()}})
    return {"ok": True, "summary": summary}


@router.post("/mdb/import/{iid}/discard")
async def discard_import(iid: str, user=WRITE):
    r = await db.mdb_imports.update_one({"id": iid, "tenant_id": user["tenant_id"], "status": "preview"}, {"$set": {"status": "discarded", "discarded_by": user.get("email")}})
    if not r.modified_count:
        raise HTTPException(409, "Only previews can be discarded")
    return {"ok": True}


@router.get("/mdb/import/{iid}/report.csv")
async def import_report(iid: str, user=WRITE):
    imp = await db.mdb_imports.find_one({"id": iid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not imp:
        raise HTTPException(404, "Import not found")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Row", "Action", "Accepted", "Errors", "Result"])
    for r in await db.mdb_import_rows.find({"import_id": iid}, {"_id": 0}).sort("row_no", 1).to_list(MAX_ROWS):
        w.writerow(csv_safe_row([r["row_no"], r["action"], "yes" if r["accepted"] else "no", "; ".join(r["errors"]), r.get("result") or ""]))
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename=import-report-{iid[:8]}.csv"})
